import AVFoundation

/// A call's audio through Orbit's server (Gemini Live: the server holds Google's session; services/live/gemini.py),
/// the app's own, so the call goes on locked and in the background as a GPT Live call does (NativeCall: CallKit, the
/// Live Activity, the route). The microphone through iOS's voice processing (echo cancelled, as a phone call's) to
/// PCM 16-bit 24 kHz, posted every 60 ms (POST /api/live/watch/<call>/up, the watch's route); the voice from
/// GET …/down (frames: 1 byte "a" audio or "j" JSON, 4 bytes length big-endian, the payload; {"t": "flush"}: the user
/// spoke over it, what is queued goes) played through the same engine.
final class RelayAudio: NSObject, URLSessionDataDelegate {
    private let base: String, token: String, call: String
    var muted = false
    /// "connected" (the down stream answers), "closed" (it ended: the call is over), "failed" (it never opened)
    var onState: (String) -> Void = { _ in }

    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let playFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24000, channels: 1, interleaved: false)!
    private var rate = 48000.0  // (the microphone's, from the engine)
    private(set) var taps = 0, posts = 0, postFails = 0, lastStatus = 0
    private(set) var inFormatText = ""
    private let q = DispatchQueue(label: "orbit.relay")
    private var up = Data()
    private var timer: DispatchSourceTimer?
    private var session: URLSession?
    private var down: URLSessionDataTask?
    private var buf = Data()
    private var stopped = false
    private var connected = false
    private(set) var upBytes = 0, downBytes = 0

    init(base: String, token: String, call: String) {
        self.base = base; self.token = token; self.call = call
    }

    private func request(_ path: String) -> URLRequest? {
        guard let u = URL(string: base + path) else { return nil }
        var rq = URLRequest(url: u)
        if !token.isEmpty { rq.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        return rq
    }

    /// The engine (the audio session is the call's, already active) and both streams.
    func start() throws {
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)  // (echo cancellation and gain: the voice is not heard back as the user)
        let inFormat = input.outputFormat(forBus: 0)
        rate = inFormat.sampleRate > 0 ? inFormat.sampleRate : 48000
        inFormatText = "\(inFormat.sampleRate) Hz, \(inFormat.channelCount) ch, \(inFormat.commonFormat.rawValue)"
        input.installTap(onBus: 0, bufferSize: 1024, format: nil) { [weak self] b, _ in self?.capture(b) }  // (nil: the node's own)
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        engine.prepare()
        try engine.start()
        player.play()
        let t = DispatchSource.makeTimerSource(queue: q)
        t.schedule(deadline: .now() + 0.06, repeating: 0.06)
        t.setEventHandler { [weak self] in self?.post() }
        t.resume()
        timer = t
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 60  // (the server pings every 10 s)
        cfg.timeoutIntervalForResource = 24 * 3600
        let oq = OperationQueue(); oq.maxConcurrentOperationCount = 1
        session = URLSession(configuration: cfg, delegate: self, delegateQueue: oq)
        if let rq = request("/api/live/watch/\(call)/down") {
            down = session?.dataTask(with: rq)
            down?.resume()
        }
    }

    /// After an interruption (a phone call, Siri): the engine again.
    func resume() {
        guard !stopped, !engine.isRunning else { return }
        try? engine.start()
        player.play()
    }

    func stop() {
        guard !stopped else { return }
        stopped = true
        timer?.cancel(); timer = nil
        down?.cancel()
        session?.invalidateAndCancel()
        engine.inputNode.removeTap(onBus: 0)
        player.stop()
        engine.stop()
    }

    // MARK: up
    /// The first channel, as it comes (Float32 or Int16), to Int16 at 24 kHz (linear interpolation, as the page's).
    private func capture(_ b: AVAudioPCMBuffer) {
        taps += 1
        guard !stopped, !muted, b.frameLength > 0 else { return }
        let n = Int(b.frameLength), r = b.format.sampleRate > 0 ? b.format.sampleRate : rate
        var src = [Float](repeating: 0, count: n)
        if let f = b.floatChannelData {
            let stride = b.format.isInterleaved ? Int(b.format.channelCount) : 1
            for i in 0..<n { src[i] = f[0][i * stride] }
        } else if let s16 = b.int16ChannelData {
            let stride = b.format.isInterleaved ? Int(b.format.channelCount) : 1
            for i in 0..<n { src[i] = Float(s16[0][i * stride]) / 32768 }
        } else { return }
        let k = r / 24000, m = Int(Double(n) / k)
        guard m > 0 else { return }
        var out = [Int16](repeating: 0, count: m)
        for i in 0..<m {
            let x = Double(i) * k, j = Int(x), t = Float(x - Double(j))
            let v = src[j] * (1 - t) + (j + 1 < n ? src[j + 1] : src[j]) * t
            out[i] = Int16(max(-32768, min(32767, (v * 32767).rounded())))
        }
        let d = out.withUnsafeBufferPointer { Data(buffer: $0) }
        q.async { self.up.append(d) }
    }

    private func post() {  // (on q)
        guard !stopped, connected, !up.isEmpty, var rq = request("/api/live/watch/\(call)/up") else { return }
        let body = up; up = Data()
        upBytes += body.count
        rq.httpMethod = "POST"
        rq.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        rq.httpBody = body
        posts += 1
        URLSession.shared.dataTask(with: rq) { [weak self] _, resp, _ in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            self?.q.async { self?.lastStatus = code; if code != 204 { self?.postFails += 1 } }
            if code == 404 { self?.ended("closed") }  // (the call is over there)
        }.resume()
    }

    // MARK: down
    func urlSession(_ s: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        let ok = (response as? HTTPURLResponse)?.statusCode == 200
        completionHandler(ok ? .allow : .cancel)
        if ok {
            q.async { self.connected = true }
            DispatchQueue.main.async { self.onState("connected") }
        } else {
            ended("failed")
        }
    }

    func urlSession(_ s: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        buf.append(data)
        while buf.count >= 5 {
            let h = [UInt8](buf.prefix(5))
            let n = Int(h[1]) << 24 | Int(h[2]) << 16 | Int(h[3]) << 8 | Int(h[4])
            guard buf.count >= 5 + n else { break }
            let body = buf.subdata(in: buf.startIndex + 5 ..< buf.startIndex + 5 + n)
            buf = buf.subdata(in: buf.startIndex + 5 + n ..< buf.endIndex)
            if h[0] == UInt8(ascii: "a") { play(body) }
            else if h[0] == UInt8(ascii: "j"),
                    let m = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any], m["t"] as? String == "flush" {
                player.stop(); player.play()  // (spoken over: what is queued goes)
            }
        }
    }

    func urlSession(_ s: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        ended("closed")
    }

    private func play(_ pcm: Data) {
        let n = pcm.count / 2
        guard n > 0, !stopped, let b = AVAudioPCMBuffer(pcmFormat: playFormat, frameCapacity: AVAudioFrameCount(n)) else { return }
        b.frameLength = AVAudioFrameCount(n)
        let f = b.floatChannelData![0]
        pcm.withUnsafeBytes { raw in
            let s = raw.bindMemory(to: Int16.self)
            for i in 0..<n { f[i] = Float(Int16(littleEndian: s[i])) / 32768 }
        }
        downBytes += pcm.count
        player.scheduleBuffer(b, completionHandler: nil)
        if !player.isPlaying { player.play() }
    }

    private func ended(_ how: String) {
        guard !stopped else { return }
        DispatchQueue.main.async { self.onState(how) }
    }
}
