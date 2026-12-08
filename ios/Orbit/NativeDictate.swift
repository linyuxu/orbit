import AVFoundation

/// Dictation's recording (web/src/dictate.js, OrbitNative.dictate): the app records, not the page. A page's sound stops
/// the page's own recording on iOS (WebKit's audio session: a dictation kept its first second only), and the call's
/// audio, native, never had that: here the sounds and the microphone share one session, as in a call. AAC 16 kHz mono
/// to a file; stop gives it to the page, which sends it to /api/dictate as it sends its own.
final class NativeDictate: NSObject {
    static let shared = NativeDictate()
    private var rec: AVAudioRecorder?
    private var player: AVAudioPlayer?
    private var sound = true
    private let file = FileManager.default.temporaryDirectory.appendingPathComponent("dictation.m4a")

    func start(sound: Bool) throws {
        if NativeCall.shared.busy { throw CallError(name: "Busy", message: "a call has the microphone") }
        rec?.stop(); rec = nil
        self.sound = sound
        let s = AVAudioSession.sharedInstance()
        try s.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
        try s.setActive(true)
        try? FileManager.default.removeItem(at: file)
        let r = try AVAudioRecorder(url: file, settings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 16000,
                                                          AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 32000])
        guard r.record() else { throw CallError(name: "NativeError", message: "the recorder did not start") }
        rec = r
        if sound { tick(up: true) }
    }

    /// The recording (nil: cancelled, or none); the session let go after the end sound.
    func stop(cancel: Bool) -> Data? {
        guard let r = rec else { return nil }
        r.stop()
        rec = nil
        if sound { tick(up: false, soft: cancel) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard self?.rec == nil, !NativeCall.shared.busy else { return }
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
        defer { try? FileManager.default.removeItem(at: file) }
        return cancel ? nil : try? Data(contentsOf: file)
    }

    /// The page's ticks (dictate.js: A5 → E6 rising as it starts, falling as it stops), short and light.
    private func tick(up: Bool, soft: Bool = false) {
        let notes = up ? [880.0, 1318.51] : [1318.51, 880.0]
        player = try? AVAudioPlayer(data: NativeCall.tones(notes, note: 0.06, gap: 0, level: soft ? 0.12 : 0.3))
        player?.play()
    }
}
