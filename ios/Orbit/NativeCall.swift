import ActivityKit
import AVFoundation
import CallKit
import Foundation
import UIKit
import WebRTC
import WebKit

struct CallError: LocalizedError {
    let name: String
    let message: String
    var errorDescription: String? { message }
}

/// The voice call's media, the app's own: native WebRTC (the microphone, the voice, the data channel "oai-events")
/// with the audio session active, so it goes on with the screen locked or another app in front (UIBackgroundModes
/// audio). Not a CallKit call: iOS ends a CallKit call when the side button locks the phone, at the ear and on the
/// speaker alike (page.log 2026-12-04 23:58:29), and refusing that end takes the microphone away. The lock screen's
/// control is a Live Activity instead (Shared/CallActivity.swift: End, Speaker, the time). The voice comes from the
/// speaker unless the user picks the receiver. `orbit.callkit` (UserDefaults) makes it a CallKit call again. The page does the call's steps (voice-core.js: the offer goes to POST /api/live/start, the answer comes
/// back); this does the media and tells the page what happens ({t: state | dc | muted | ended}). Ended from the lock
/// screen or by the far side, it tells the server itself (POST /api/live/stop with the call), for the page may be
/// suspended then.
final class NativeCall: NSObject, CXProviderDelegate, RTCPeerConnectionDelegate, RTCDataChannelDelegate {
    /// The one call object: the page's (WebViewController sets `emit`) and the Action button's / Siri's (CallIntents).
    static let shared = NativeCall()
    var emit: ([String: Any]) -> Void = { _ in }
    private var pending: [[String: Any]] = []  // (logs from before the page ran: a call the Action button started cold)
    var pageReady = false {
        didSet { if pageReady { let p = pending; pending = []; p.forEach { emit($0) } } }
    }
    private let factory: RTCPeerConnectionFactory
    private let provider: CXProvider
    private let controller = CXCallController()
    private let rtcAudio = RTCAudioSession.sharedInstance()

    private var pc: RTCPeerConnection?
    private var dc: RTCDataChannel?
    private var track: RTCAudioTrack?
    private var uuid: UUID?          // the CallKit call (from the first offer to the end: a transfer keeps it)
    private var callKitUp = false
    private var base = "", token = "", callId = ""
    private var offerDone: ((Result<String, Error>) -> Void)?
    private var muted = false
    private var ending = false
    private var audioUp = false      // the audio session, by hand (no CallKit)
    /// A call has the audio (its peer connection, its session, its CallKit call): dictation waits (NativeDictate).
    var busy: Bool { pc != nil || audioUp || uuid != nil || relay != nil }
    /// Gemini Live: the call's audio through the server (RelayAudio), not WebRTC; the rest (CallKit, the lock screen,
    /// the route) as a GPT Live call's. relayMode: this offer is one (its answer starts the relay).
    private var relay: RelayAudio?
    private var relayMode = false
    private let useCallKit = UserDefaults.standard.bool(forKey: "orbit.callkit")
    private var activity: Activity<CallAttributes>?
    private var phase = "Connecting…"
    private var speaker = true
    private var resignedAt = Date.distantPast   // (the app left the front: when, and whether it was in front till then)
    private var wasActive = false
    private var settleBy = Date.distantPast    // (until then a route change is WebRTC's audio starting, after it the user's)

    private override init() {
        RTCInitializeSSL()
        factory = RTCPeerConnectionFactory(encoderFactory: RTCDefaultVideoEncoderFactory(), decoderFactory: RTCDefaultVideoDecoderFactory())
        let cfg = CXProviderConfiguration()
        cfg.supportsVideo = false
        cfg.maximumCallGroups = 1
        cfg.maximumCallsPerCallGroup = 1
        cfg.supportedHandleTypes = [.generic]
        cfg.includesCallsInRecents = false
        if let img = UIImage(named: "AppIcon") { cfg.iconTemplateImageData = img.pngData() }
        provider = CXProvider(configuration: cfg)
        super.init()
        provider.setDelegate(self, queue: nil)
        let born = Date()  // (a Live Activity started before this process is a dead one's: no call of ours runs it)
        DispatchQueue.main.async { [weak self] in
            self?.endActivities("left by an earlier run of the app") { $0.attributes.started < born.addingTimeInterval(-1) }
        }
        rtcAudio.useManualAudio = true   // (the audio starts when the session is active: CallKit's, or ours)
        rtcAudio.isAudioEnabled = false
        let nc = NotificationCenter.default
        nc.addObserver(self, selector: #selector(interrupted(_:)), name: AVAudioSession.interruptionNotification, object: nil)
        nc.addObserver(self, selector: #selector(routeChanged(_:)), name: AVAudioSession.routeChangeNotification, object: nil)
        nc.addObserver(forName: .orbitCallEnd, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.pc != nil || self.audioUp || self.relay != nil else { self?.activityEnd(); return }
            self.endedOutside(tellServer: true, why: "the lock screen's End")
        }
        nc.addObserver(forName: .orbitCallSpeaker, object: nil, queue: .main) { [weak self] n in
            self?.setSpeaker(n.userInfo?["on"] as? Bool ?? true)
        }
        nc.addObserver(forName: UIApplication.willResignActiveNotification, object: nil, queue: .main) { [weak self] _ in
            self?.resignedAt = Date(); self?.wasActive = true
        }
        nc.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.camTrack != nil else { return }  // (iOS stops the camera in the background: shown no more)
            self.camOff()
            self.emit(["t": "camera", "on": false])
        }
        nc.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.wasActive = false; self.resignedAt = .distantPast
            if !self.busy && self.activity == nil {  // (no call here: whatever is on the lock screen is stale)
                self.endActivities("no call (the app came to the front)") { _ in true }
            }
        }
        nc.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.pc != nil else { return }
            self.log("background", ["audio": self.audioUp || self.callKitUp, "state": self.pc?.connectionState.rawValue ?? -1])
        }
        nc.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.pc != nil else { return }
            self.log("foreground", ["state": self.pc?.connectionState.rawValue ?? -1])
        }
    }

    // MARK: the lock screen (a Live Activity)
    /// The intent's first step (iOS lets an AudioRecordingIntent start its Live Activity at the start of perform: later,
    /// after an await, it was refused "Target is not foreground" and the fallback asked for the passcode).
    func activityFirst() {
        guard activity == nil, !live else { return }
        let name = UserDefaults.standard.string(forKey: "orbit.lastName") ?? "Orbit"
        activityStart(name)
    }

    private func activityStart(_ name: String) {
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { log("live activities off (Settings → Orbit)"); return }
        do {
            activity = try Activity.request(attributes: CallAttributes(name: name, started: Date()),
                                            content: .init(state: activityState(), staleDate: nil), pushType: nil)
            log("live activity on", ["app": UIApplication.shared.applicationState.rawValue])
        } catch { log("live activity refused", ["error": error.localizedDescription]) }
    }

    private func activityState() -> CallAttributes.ContentState { .init(speaker: speaker, muted: muted, phase: phase) }

    private func activityUpdate() {
        guard let a = activity else { return }
        let st = activityState()
        Task { await a.update(.init(state: st, staleDate: nil)) }
    }

    /// The call is over: every Live Activity of Orbit's ends, not only the one this process started (one a process
    /// that died left behind went on counting on the lock screen and in the Dynamic Island: 2026-12-14, a call at
    /// 07:48 whose app process went, its activity still there at 08:38). A background task holds the app awake until
    /// iOS has it (it may suspend the app as soon as the call's audio stops).
    private func activityEnd(_ why: String = "the call ended") {
        activity = nil
        endActivities(why) { _ in true }
    }

    /// End the Live Activities `which` picks (none kept while no call runs: activityEnd, the app's start, coming to
    /// the front), logged "live activity off" (page.log) with how many.
    private func endActivities(_ why: String, which: @escaping (Activity<CallAttributes>) -> Bool) {
        let all = Activity<CallAttributes>.activities.filter(which)
        guard !all.isEmpty else { return }
        let app = UIApplication.shared
        var bg = UIBackgroundTaskIdentifier.invalid
        bg = app.beginBackgroundTask(withName: "orbit.activity.end") { app.endBackgroundTask(bg); bg = .invalid }
        log("live activity off", ["why": why, "n": all.count])
        Task {
            for a in all { await a.end(nil, dismissalPolicy: .immediate) }
            await MainActor.run { if bg != .invalid { app.endBackgroundTask(bg); bg = .invalid } }
        }
    }

    /// The page's phase ("Listening", "Speaking", …) for the lock screen.
    func setPhase(_ p: String) {
        guard !p.isEmpty, p != phase else { return }
        phase = p
        activityUpdate()
    }

    private func log(_ what: String, _ more: [String: Any] = [:]) {
        var ev: [String: Any] = ["t": "log", "what": what].merging(more) { a, _ in a }
        ev["at"] = Date().timeIntervalSince1970
        if pageReady { emit(ev) } else { pending.append(ev); if pending.count > 50 { pending.removeFirst() } }
    }

    /// The audio session by hand (no CallKit): active from the first offer to the end.
    private func audioOn() {
        guard !audioUp else { return }
        configureAudio()
        let s = AVAudioSession.sharedInstance()
        do { try s.setActive(true) } catch { log("audio session refused", ["error": error.localizedDescription]) }
        rtcAudio.audioSessionDidActivate(s)
        rtcAudio.isAudioEnabled = true
        audioUp = true
        audioGen += 1
        settleRoute()
        log("audio on", ["route": s.currentRoute.outputs.map { $0.portType.rawValue }.joined(separator: ","),
                         "input": s.currentRoute.inputs.map { $0.portType.rawValue }.joined(separator: ","),
                         "inputAvailable": s.isInputAvailable, "app": UIApplication.shared.applicationState.rawValue,
                         "mic": AVAudioApplication.shared.recordPermission.rawValue])
    }

    private func audioOff() {
        guard audioUp else { return }
        audioUp = false
        rtcAudio.isAudioEnabled = false
        let s = AVAudioSession.sharedInstance()
        rtcAudio.audioSessionDidDeactivate(s)
        try? s.setActive(false, options: .notifyOthersOnDeactivation)
    }

    /// A phone call, Siri, an alarm took the audio: back when it ends.
    @objc private func interrupted(_ n: Notification) {
        guard let v = n.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt, let type = AVAudioSession.InterruptionType(rawValue: v) else { return }
        DispatchQueue.main.async {
            guard self.pc != nil || self.relay != nil else { return }
            self.log("audio interrupted", ["ended": type == .ended])
            if type == .ended && !self.useCallKit {
                try? AVAudioSession.sharedInstance().setActive(true)
                self.rtcAudio.isAudioEnabled = self.relay == nil
            }
            if type == .ended { self.relay?.resume() }
        }
    }

    @objc private func routeChanged(_ n: Notification) {
        let reason = (n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init(rawValue:))
        DispatchQueue.main.async {
            guard self.pc != nil || self.relay != nil else { return }
            let s = AVAudioSession.sharedInstance()
            self.log("route", ["out": s.currentRoute.outputs.map { $0.portType.rawValue }.joined(separator: ",")])
            let out = s.currentRoute.outputs.first?.portType
            if Date() < self.settleBy {  // (WebRTC's audio starting reconfigures the session, whatever the reason given: the user's choice again)
                if (self.speaker && out == .builtInReceiver) || (!self.speaker && out == .builtInSpeaker) { self.applyRoute(); return }
            } else if reason == .override || reason == .categoryChange {  // (iOS's speaker button, the lock screen's: that is the choice now)
                if out == .builtInSpeaker { self.speaker = true } else if out == .builtInReceiver { self.speaker = false }
                self.activityUpdate()
            }
            self.sayRoute()
        }
    }

    // MARK: video (gpt-live-1.2)
    // The camera shown to GPT Live: its track goes in the offer's video slot (videoTx) when the page asks, out again
    // when it stops or the app leaves the front. A preview on top of the page shows what is shown; a tap flips it.
    private var videoTx: RTCRtpTransceiver?
    private var capturer: RTCCameraVideoCapturer?
    private var camSource: RTCVideoSource?
    private var camTrack: RTCVideoTrack?
    private var camFront = false
    private var preview: RTCMTLVideoView?
    weak var host: UIView?  // (the page's view: the preview goes on it)
    weak var web: WKWebView?  // (the page: full screen, the preview goes under it and it goes see-through)

    func camera(on: Bool, front: Bool, done: @escaping (Error?) -> Void) {
        guard on else { camOff(); done(nil); return }
        guard let tx = videoTx, pc != nil else { done(CallError(name: "NoVideo", message: "this call has no video")); return }
        AVCaptureDevice.requestAccess(for: .video) { ok in
            DispatchQueue.main.async {
                guard ok else { done(CallError(name: "NotAllowedError", message: "the camera is not allowed")); return }
                let devs = RTCCameraVideoCapturer.captureDevices()
                guard let dev = devs.first(where: { $0.position == (front ? .front : .back) }) ?? devs.first else {
                    done(CallError(name: "NotFoundError", message: "no camera")); return
                }
                let fmts = RTCCameraVideoCapturer.supportedFormats(for: dev)
                let width = { (f: AVCaptureDevice.Format) in Int(CMVideoFormatDescriptionGetDimensions(f.formatDescription).width) }
                guard let fmt = fmts.min(by: { abs(width($0) - 1280) < abs(width($1) - 1280) }) else {
                    done(CallError(name: "NotFoundError", message: "no camera format")); return
                }
                let fps = Int(min(15, fmt.videoSupportedFrameRateRanges.map { $0.maxFrameRate }.max() ?? 15))
                if self.camTrack == nil {
                    let src = self.factory.videoSource()
                    self.camSource = src
                    self.capturer = RTCCameraVideoCapturer(delegate: src)
                    let t = self.factory.videoTrack(with: src, trackId: "cam")
                    self.camTrack = t
                    tx.sender.track = t
                    self.showPreview(t)
                } else {
                    self.capturer?.stopCapture()
                }
                self.camFront = dev.position == .front
                self.log("camera on", ["front": self.camFront, "width": width(fmt), "fps": fps])
                self.capturer?.startCapture(with: dev, format: fmt, fps: fps) { err in DispatchQueue.main.async { done(err) } }
            }
        }
    }

    func camOff() {
        guard camTrack != nil || capturer != nil else { return }
        if previewBig { setFull(false) }
        capturer?.stopCapture()
        videoTx?.sender.track = nil
        if let t = camTrack, let p = preview { t.remove(p) }
        preview?.removeFromSuperview()
        preview = nil; capturer = nil; camTrack = nil; camSource = nil
        log("camera off", [:])
    }

    /// The self-view, as a video call app has it: 216×288 at the top right at first; dragged anywhere, it stays there
    /// (kept); a tap, or its ⤢, makes it big with the camera's flip on it; a tap again, or ⤡, small where it was.
    private var previewBig = false
    private var smallFrame: CGRect?
    private let flipBtn = UIButton(type: .system)
    private let sizeBtn = UIButton(type: .system)

    private func showPreview(_ t: RTCVideoTrack) {
        guard let host else { return }
        let v = RTCMTLVideoView(frame: .zero)
        v.videoContentMode = .scaleAspectFill
        v.backgroundColor = .black
        v.layer.cornerRadius = 14
        v.clipsToBounds = true
        host.addSubview(v)
        for (b, sym, act) in [(flipBtn, "arrow.triangle.2.circlepath.camera", #selector(flipCamera)), (sizeBtn, "arrow.up.left.and.arrow.down.right", #selector(togglePreviewSize))] {
            b.setImage(UIImage(systemName: sym), for: .normal)
            b.tintColor = .white
            b.backgroundColor = UIColor.black.withAlphaComponent(0.45)
            b.layer.cornerRadius = 18
            b.removeTarget(nil, action: nil, for: .allEvents)
            b.addTarget(self, action: act, for: .touchUpInside)
            v.addSubview(b)
        }
        v.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(togglePreviewSize)))
        v.addGestureRecognizer(UIPanGestureRecognizer(target: self, action: #selector(dragPreview(_:))))
        t.add(v)
        preview = v
        previewBig = false
        let d = UserDefaults.standard
        let safe = host.safeAreaInsets, size = CGSize(width: 216, height: 288)
        var origin = CGPoint(x: host.bounds.width - size.width - 12, y: safe.top + 56)
        if let x = d.object(forKey: "orbit.camX") as? Double, let y = d.object(forKey: "orbit.camY") as? Double {
            origin = CGPoint(x: x * host.bounds.width, y: y * host.bounds.height)
        }
        smallFrame = clamp(CGRect(origin: origin, size: size), in: host)
        layoutPreview(animated: false)
    }

    private func clamp(_ r: CGRect, in host: UIView) -> CGRect {
        let m: CGFloat = 8, safe = host.safeAreaInsets
        var r = r
        r.origin.x = max(m, min(host.bounds.width - r.width - m, r.origin.x))
        r.origin.y = max(safe.top + m, min(host.bounds.height - safe.bottom - r.height - m, r.origin.y))
        return r
    }

    private func layoutPreview(animated: Bool) {
        guard let v = preview, let host else { return }
        let safe = host.safeAreaInsets
        let w = host.bounds.width - 24
        _ = (safe, w)
        let frame = previewBig ? host.bounds : (smallFrame ?? .zero)
        let b: CGFloat = previewBig ? 44 : 36, pad: CGFloat = previewBig ? 12 : 8
        let apply = {
            v.frame = frame
            self.sizeBtn.frame = CGRect(x: frame.width - b - pad, y: frame.height - b - pad, width: b, height: b)
            self.flipBtn.frame = CGRect(x: frame.width - 2 * b - pad - 8, y: frame.height - b - pad, width: b, height: b)
            self.sizeBtn.layer.cornerRadius = b / 2
            self.flipBtn.layer.cornerRadius = b / 2
        }
        flipBtn.isHidden = true  // (full: the page's flip and shrink, over the video)
        sizeBtn.isHidden = previewBig
        sizeBtn.setImage(UIImage(systemName: previewBig ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right"), for: .normal)
        if animated { UIView.animate(withDuration: 0.22, animations: apply) } else { apply() }
    }

    @objc private func togglePreviewSize() {  // (the small view's tap or ⤢: the whole screen, the page told)
        setFull(!previewBig)
        emit(["t": "camera", "on": true, "big": previewBig])
    }

    /// The whole screen: the view under the page, which goes see-through (its call buttons float over the video);
    /// back small: on top of the page again, where it was.
    func setFull(_ on: Bool) {
        guard let v = preview, let host else { return }
        previewBig = on
        v.removeFromSuperview()
        if on, let web { host.insertSubview(v, belowSubview: web) } else { host.addSubview(v) }
        web?.isOpaque = !on
        web?.backgroundColor = on ? .clear : .systemBackground
        web?.scrollView.backgroundColor = on ? .clear : .systemBackground
        v.layer.cornerRadius = on ? 0 : 14
        layoutPreview(animated: false)
    }

    @objc private func dragPreview(_ g: UIPanGestureRecognizer) {
        guard let v = preview, let host, !previewBig else { return }
        let d = g.translation(in: host)
        g.setTranslation(.zero, in: host)
        v.frame = v.frame.offsetBy(dx: d.x, dy: d.y)
        if g.state == .ended || g.state == .cancelled {
            let r = clamp(v.frame, in: host)
            smallFrame = r
            UIView.animate(withDuration: 0.15) { v.frame = r }
            UserDefaults.standard.set(Double(r.origin.x / host.bounds.width), forKey: "orbit.camX")
            UserDefaults.standard.set(Double(r.origin.y / host.bounds.height), forKey: "orbit.camY")
        }
    }

    @objc private func flipCamera() {
        camera(on: true, front: !camFront) { [weak self] err in
            guard let self else { return }
            self.emit(["t": "camera", "on": err == nil, "front": self.camFront])
        }
    }

    // MARK: the page's steps
    /// A new peer connection and its offer (ICE gathered: the server takes one SDP). The first one starts the CallKit call.
    func offer(base: String, token: String, name: String, sid: String = "", speaker: Bool, relay: Bool = false, video: Bool = false, done: @escaping (Result<String, Error>) -> Void) {
        self.base = base; self.token = token; ending = false; self.speaker = speaker
        let d = UserDefaults.standard  // (what a call started without the page needs: the server, the session)
        if !base.isEmpty { d.set(base, forKey: "orbit.base"); d.set(token, forKey: "orbit.token") }
        if !sid.isEmpty {
            d.set(sid, forKey: "orbit.lastSid"); d.set(name, forKey: "orbit.lastName")
            var calls = d.dictionary(forKey: "orbit.calls") as? [String: Double] ?? [:]  // (each session's last call: the pick's)
            calls[sid] = Date().timeIntervalSince1970
            if calls.count > 200 { calls = Dictionary(uniqueKeysWithValues: calls.sorted { $0.value > $1.value }.prefix(200).map { ($0.key, $0.value) }) }
            d.set(calls, forKey: "orbit.calls")
        }
        d.set(speaker, forKey: "orbit.speaker")
        closePeer()
        if activity == nil && !audioUp && uuid == nil { activityStart(name) }
        if useCallKit { if uuid == nil { startCallKit(name) } } else { audioOn() }
        relayMode = relay
        if relay { done(.success("relay")); return }  // (no WebRTC: the server answers a relay call; answer starts it)
        let cfg = RTCConfiguration()
        cfg.sdpSemantics = .unifiedPlan
        cfg.continualGatheringPolicy = .gatherOnce
        let cons = RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)
        guard let pc = factory.peerConnection(with: cfg, constraints: cons, delegate: self) else {
            done(.failure(CallError(name: "NativeError", message: "no peer connection"))); return
        }
        self.pc = pc
        let src = factory.audioSource(with: RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil))
        let t = factory.audioTrack(with: src, trackId: "mic")
        t.isEnabled = !muted
        track = t
        pc.add(t, streamIds: ["mic"])
        if video {  // (gpt-live-1.2: a video slot with no camera, H.264 among its codecs; camera() fills it, no new offer)
            let ti = RTCRtpTransceiverInit()
            ti.direction = .sendOnly
            videoTx = pc.addTransceiver(of: .video, init: ti)
        }
        let dcc = RTCDataChannelConfiguration()
        dc = pc.dataChannel(forLabel: "oai-events", configuration: dcc)
        dc?.delegate = self
        offerDone = done
        pc.offer(for: cons) { [weak self, weak pc] sdp, err in
            guard let self, let pc, let sdp else { self?.finishOffer(.failure(err ?? CallError(name: "NativeError", message: "no offer"))); return }
            pc.setLocalDescription(sdp) { err in
                if let err { self.finishOffer(.failure(err)); return }
                if pc.iceGatheringState == .complete { self.finishOffer(.success(pc.localDescription?.sdp ?? sdp.sdp)) }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) {  // (whatever it has by then: host candidates come at once)
                    if self.pc === pc { self.finishOffer(.success(pc.localDescription?.sdp ?? sdp.sdp)) }
                }
            }
        }
    }

    private func finishOffer(_ r: Result<String, Error>) {
        DispatchQueue.main.async {
            guard let f = self.offerDone else { return }
            self.offerDone = nil
            f(r)
        }
    }

    func answer(sdp: String, call: String, done: @escaping (Error?) -> Void) {
        callId = call
        if relayMode { return startRelay(call: call, done: done) }
        guard let pc else { done(CallError(name: "NativeError", message: "no call")); return }
        pc.setRemoteDescription(RTCSessionDescription(type: .answer, sdp: sdp)) { err in DispatchQueue.main.async { done(err) } }
    }

    private func startRelay(call: String, done: @escaping (Error?) -> Void) {
        let r = RelayAudio(base: base, token: token, call: call)
        r.muted = muted
        r.onState = { [weak self, weak r] st in
            guard let self, let r, r === self.relay else { return }
            self.emit(["t": "state", "state": st == "closed" ? "closed" : st])
            if st == "connected" {
                if let uuid = self.uuid, self.callKitUp { self.provider.reportOutgoingCall(with: uuid, connectedAt: nil) }
                if !self.chimedStart { self.chimedStart = true; self.chime(start: true) }
            } else {
                self.log("relay \(st)", ["up": r.upBytes, "down": r.downBytes, "taps": r.taps, "posts": r.posts, "fails": r.postFails, "status": r.lastStatus])
                self.endedOutside(tellServer: st == "failed", why: st == "failed" ? "the relay did not open" : "the far side closed")
            }
        }
        relay = r
        rtcAudio.isAudioEnabled = false  // (WebRTC's audio unit stays off: one voice-processing unit has the microphone, ours)
        do {
            try r.start()
            log("relay on", ["call": call, "input": r.inFormatText])
            for secs in [3.0, 15.0] {  // (what the microphone gave and what went up: a silent call says why)
                DispatchQueue.main.asyncAfter(deadline: .now() + secs) { [weak self, weak r] in
                    guard let self, let r, r === self.relay else { return }
                    self.log("relay stats", ["at": secs, "taps": r.taps, "posts": r.posts, "fails": r.postFails, "status": r.lastStatus,
                                             "up": r.upBytes, "down": r.downBytes, "muted": r.muted])
                }
            }
            done(nil)
        }
        catch { relay = nil; r.stop(); log("relay refused", ["error": error.localizedDescription]); done(error) }
    }

    func mute(_ on: Bool) {
        muted = on
        relay?.muted = on
        track?.isEnabled = !on
        activityUpdate()
        if let uuid, callKitUp { controller.request(CXTransaction(action: CXSetMutedCallAction(call: uuid, muted: on))) { _ in } }
    }

    /// The peer connection only (a transfer: the CallKit call and the audio go on into the next offer).
    func closePeer() {
        camOff(); videoTx = nil
        relay?.stop(); relay = nil; relayMode = false
        dc?.delegate = nil
        dc?.close()
        pc?.close()
        dc = nil; pc = nil; track = nil
    }

    /// The page hung up (it has told the server): the media and the CallKit call end.
    func end() {
        guard !ending else { return }
        ending = true
        closePeer()
        if let uuid {
            controller.request(CXTransaction(action: CXEndCallAction(call: uuid))) { [weak self] err in
                if err != nil { self?.finished() }
            }
        } else { finished() }
    }

    /// Ended here (the lock screen's red button, Siri) or over there (the far side closed): the server, then the page.
    private func endedOutside(tellServer: Bool, why: String) {
        guard !ending else { return }
        ending = true
        log("ended here", ["why": why])
        if tellServer { stopOnServer() }
        closePeer()
        if let uuid, callKitUp { provider.reportCall(with: uuid, endedAt: nil, reason: tellServer ? .remoteEnded : .remoteEnded) }
        finished()
        emit(["t": "ended"])
    }

    private func finished() {
        let chimed = chimedStart
        uuid = nil; callKitUp = false; callId = ""; muted = false; phase = "Connecting…"; nativeStarted = nil; chimedStart = false
        rtcAudio.isAudioEnabled = false
        activityEnd()
        if chimed && audioUp {  // (the end sound, then the audio session goes: unless a new call has it by then)
            chime(start: false)
            let gen = audioGen
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) { [weak self] in
                guard let self, self.audioGen == gen, self.pc == nil, self.relay == nil else { return }
                self.audioOff()
            }
        } else {
            audioOff()
        }
    }

    // MARK: the call's sounds (the app's own: heard locked, in the call's route; the page's are silent here)
    private var chimedStart = false
    private var audioGen = 0
    private var player: AVAudioPlayer?

    /// The page's sounds (Settings → Voice → Sound, sent with each offer, kept for a call the Action button starts);
    /// none kept yet: Orbit's three notes, G4 B4 D5 (falling at the end). Off in Settings: none.
    func setChimes(start: String?, end: String?, off: Bool) {
        let d = UserDefaults.standard
        d.set(off, forKey: "orbit.chimeOff")
        if let s = start.flatMap({ Data(base64Encoded: $0) }), let e = end.flatMap({ Data(base64Encoded: $0) }) {
            d.set(s, forKey: "orbit.chimeStart"); d.set(e, forKey: "orbit.chimeEnd")
        }
    }

    private func chime(start: Bool) {
        let d = UserDefaults.standard
        if d.bool(forKey: "orbit.chimeOff") { return }
        let data = d.data(forKey: start ? "orbit.chimeStart" : "orbit.chimeEnd")
            ?? Self.tones(start ? [392.0, 493.88, 587.33] : [587.33, 493.88, 392.0], note: 0.45, gap: 0)  // (Orbit's, as the page makes it)
        player = try? AVAudioPlayer(data: data)
        player?.volume = 1
        player?.play()
        log(start ? "start sound" : "end sound")
    }

    static func tones(_ notes: [Double], note: Double = 0.3, gap: Double = 0.02, level: Double = 0.5) -> Data {
        let rate = 24000.0
        var pcm = [Int16]()
        for f in notes {
            let n = Int(note * rate)
            for i in 0..<n {
                let t = Double(i) / rate
                let env = min(1, t / 0.015) * exp(-3.2 * t / note)  // (a soft attack, a bell's decay)
                let v = (sin(2 * .pi * f * t) + 0.2 * sin(4 * .pi * f * t)) / 1.2 * env * level
                pcm.append(Int16(max(-1, min(1, v)) * 32767))
            }
            pcm.append(contentsOf: [Int16](repeating: 0, count: Int(gap * rate)))
        }
        var d = Data()
        func u32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
        let bytes = UInt32(pcm.count * 2)
        d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVEfmt ".data(using: .ascii)!)
        u32(16); u16(1); u16(1); u32(UInt32(rate)); u32(UInt32(rate) * 2); u16(2); u16(16)
        d.append("data".data(using: .ascii)!); u32(bytes)
        pcm.withUnsafeBufferPointer { d.append(Data(buffer: $0)) }
        return d
    }

    private func stopOnServer() {
        guard !callId.isEmpty, let u = URL(string: base + "/api/live/stop") else { return }
        var rq = URLRequest(url: u)
        rq.httpMethod = "POST"
        rq.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !token.isEmpty { rq.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        rq.httpBody = try? JSONSerialization.data(withJSONObject: ["call": callId])
        let bg = UIApplication.shared.beginBackgroundTask(withName: "orbit-hangup")
        URLSession.shared.dataTask(with: rq) { _, _, _ in UIApplication.shared.endBackgroundTask(bg) }.resume()
    }

    // MARK: CallKit
    private func startCallKit(_ name: String) {
        let id = UUID()
        uuid = id
        let start = CXStartCallAction(call: id, handle: CXHandle(type: .generic, value: name))
        start.contactIdentifier = name
        controller.request(CXTransaction(action: start)) { [weak self] err in
            guard let self, let err else { return }
            self.log("CallKit refused", ["error": err.localizedDescription])
            // (no CallKit: the audio session by hand; the call still goes on in the background, without the lock-screen controls)
            DispatchQueue.main.async {
                self.configureAudio()
                try? AVAudioSession.sharedInstance().setActive(true)
                self.rtcAudio.audioSessionDidActivate(AVAudioSession.sharedInstance())
                self.rtcAudio.isAudioEnabled = true
            }
        }
    }

    private func configureAudio() {
        // (WebRTC sets its own configuration when its audio starts: the same options there, or the voice goes to the ear)
        let c = RTCAudioSessionConfiguration.webRTC()
        c.category = AVAudioSession.Category.playAndRecord.rawValue
        c.mode = AVAudioSession.Mode.voiceChat.rawValue
        // (no .defaultToSpeaker: with it the receiver is not a route at all, and iOS's speaker button, on the lock
        // screen, could not leave the speaker; the speaker is an override instead, which that button turns off and on)
        c.categoryOptions = [.allowBluetooth]
        RTCAudioSessionConfiguration.setWebRTC(c)
        rtcAudio.lockForConfiguration()
        defer { rtcAudio.unlockForConfiguration() }
        try? rtcAudio.setCategory(.playAndRecord, mode: .voiceChat, options: c.categoryOptions)
    }

    /// The route chosen, now and while WebRTC's audio unit starts (it puts the voice at the ear, voiceChat's default):
    /// in the first 6 s a route off the choice is put back, and it is checked at 0.3, 1, 2, 4 s.
    private func settleRoute() {
        settleBy = Date().addingTimeInterval(6)
        applyRoute()
        for d in [0.3, 1.0, 2.0, 4.0] {
            DispatchQueue.main.asyncAfter(deadline: .now() + d) { [weak self] in
                guard let self, self.pc != nil || self.audioUp || self.relay != nil, Date() < self.settleBy else { return }
                let out = AVAudioSession.sharedInstance().currentRoute.outputs.first?.portType
                if (self.speaker && out == .builtInReceiver) || (!self.speaker && out == .builtInSpeaker) {
                    self.log("route put back", ["was": out?.rawValue ?? "", "at": d])
                    self.applyRoute()
                }
            }
        }
    }

    /// The speaker or the receiver; headphones and Bluetooth stay as they are (an override would take the sound off them).
    private func applyRoute() {
        let s = AVAudioSession.sharedInstance()
        let external = s.currentRoute.outputs.contains { [.headphones, .bluetoothHFP, .bluetoothA2DP, .bluetoothLE, .airPlay, .carAudio, .usbAudio].contains($0.portType) }
        if !external {
            rtcAudio.lockForConfiguration()
            try? rtcAudio.overrideOutputAudioPort(speaker ? .speaker : .none)
            rtcAudio.unlockForConfiguration()
        }
        sayRoute()
    }

    private func sayRoute() {
        let out = AVAudioSession.sharedInstance().currentRoute.outputs.first?.portType
        let name: String
        switch out {
        case .some(.builtInSpeaker): name = "Speaker"
        case .some(.builtInReceiver): name = "Receiver"
        case .some(.headphones): name = "Headphones"
        case .some(.bluetoothHFP), .some(.bluetoothA2DP), .some(.bluetoothLE): name = "Bluetooth"
        case .some(let p): name = p.rawValue
        case .none: name = ""
        }
        emit(["t": "route", "out": name, "speaker": speaker])
    }

    /// The page's Speaker button.
    func setSpeaker(_ on: Bool) {
        speaker = on
        configureAudio()
        applyRoute()
        activityUpdate()
        log("speaker", ["on": on])
    }

    func providerDidReset(_ provider: CXProvider) { endedOutside(tellServer: true, why: "CallKit reset") }

    func provider(_ provider: CXProvider, perform action: CXStartCallAction) {
        configureAudio()
        callKitUp = true
        provider.reportOutgoingCall(with: action.callUUID, startedConnectingAt: nil)
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXEndCallAction) {
        if ending { finished(); action.fulfill(); return }  // (the page asked)
        // The lock screen's End, or the side button with the call at the ear (iOS's rule for a phone call: refusing
        // that end left the call without its microphone, 2026-12-04; Settings → Accessibility → Touch → Prevent Lock
        // to End Call is the way to keep it).
        let front = UIApplication.shared.applicationState != .background || Date().timeIntervalSince(resignedAt) < 1.5
        endedOutside(tellServer: true, why: front ? "CallKit end with the app in front (the side button, at the ear)" : "CallKit end (the lock screen's End)")
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXSetMutedCallAction) {
        if muted != action.isMuted {
            muted = action.isMuted
            relay?.muted = muted
            track?.isEnabled = !muted
            activityUpdate()
            emit(["t": "muted", "on": muted])
        }
        action.fulfill()
    }

    func provider(_ provider: CXProvider, didActivate audioSession: AVAudioSession) {
        rtcAudio.audioSessionDidActivate(audioSession)
        rtcAudio.isAudioEnabled = relay == nil && !relayMode
        settleRoute()
        log("audio on", ["callkit": true, "route": audioSession.currentRoute.outputs.map { $0.portType.rawValue }.joined(separator: ",")])
    }

    func provider(_ provider: CXProvider, didDeactivate audioSession: AVAudioSession) {
        rtcAudio.audioSessionDidDeactivate(audioSession)
        rtcAudio.isAudioEnabled = false
    }

    // MARK: WebRTC
    func peerConnection(_ pc: RTCPeerConnection, didChange newState: RTCPeerConnectionState) {
        let names: [RTCPeerConnectionState: String] = [.new: "new", .connecting: "connecting", .connected: "connected",
                                                       .disconnected: "disconnected", .failed: "failed", .closed: "closed"]
        DispatchQueue.main.async {
            guard pc === self.pc else { return }
            self.emit(["t": "state", "state": names[newState] ?? "new"])
            if newState == .connected, let uuid = self.uuid, self.callKitUp { self.provider.reportOutgoingCall(with: uuid, connectedAt: nil) }
            if newState == .connected && !self.chimedStart { self.chimedStart = true; self.chime(start: true) }
            if newState == .failed { self.endedOutside(tellServer: true, why: "connection failed") }
        }
    }

    func peerConnection(_ pc: RTCPeerConnection, didChange newState: RTCIceGatheringState) {
        if newState == .complete, let sdp = pc.localDescription?.sdp {
            DispatchQueue.main.async { if pc === self.pc { self.finishOffer(.success(sdp)) } }
        }
    }

    func peerConnection(_ pc: RTCPeerConnection, didChange stateChanged: RTCSignalingState) {}
    func peerConnection(_ pc: RTCPeerConnection, didAdd stream: RTCMediaStream) {}  // (the voice plays by itself)
    func peerConnection(_ pc: RTCPeerConnection, didRemove stream: RTCMediaStream) {}
    func peerConnectionShouldNegotiate(_ pc: RTCPeerConnection) {}
    func peerConnection(_ pc: RTCPeerConnection, didChange newState: RTCIceConnectionState) {}
    func peerConnection(_ pc: RTCPeerConnection, didGenerate candidate: RTCIceCandidate) {}
    func peerConnection(_ pc: RTCPeerConnection, didRemove candidates: [RTCIceCandidate]) {}
    func peerConnection(_ pc: RTCPeerConnection, didOpen dataChannel: RTCDataChannel) {}

    func dataChannelDidChangeState(_ ch: RTCDataChannel) {
        // the far side closed the call (a goodbye, the time ran out): the server knows; the page and CallKit hear it
        if ch.readyState == .closed {
            DispatchQueue.main.async { if ch === self.dc { self.endedOutside(tellServer: false, why: "the far side closed") } }
        }
    }

    func dataChannel(_ ch: RTCDataChannel, didReceiveMessageWith buffer: RTCDataBuffer) {
        guard !buffer.isBinary, let s = String(data: buffer.data, encoding: .utf8) else { return }
        DispatchQueue.main.async { if ch === self.dc { self.emit(["t": "dc", "data": s]) } }
    }

    // MARK: a call started without the page (the Action button, Siri: CallIntents.swift)
    var live: Bool { pc != nil || audioUp || relay != nil }
    private(set) var nativeStarted: (call: String, sid: String, name: String)?

    /// Start a call with the last call's session, the app's own way: the offer, POST /api/live/start, the answer.
    /// The page, when it runs, takes the call over (`adopt`).
    func startHere() async throws {
        let d = UserDefaults.standard
        var base = d.string(forKey: "orbit.base") ?? "", token = d.string(forKey: "orbit.token") ?? ""
        if base.isEmpty, let link = d.string(forKey: WebViewController.linkKey), let c = URLComponents(string: link),
           let scheme = c.scheme, let host = c.host {  // (no call yet: the server and token of the pairing link)
            base = "\(scheme)://\(host)" + (c.port.map { ":\($0)" } ?? "")
            token = c.queryItems?.first(where: { $0.name == "token" })?.value ?? ""
        }
        guard !base.isEmpty else { throw CallError(name: "NotPaired", message: "Open Orbit and paste its iPhone link first") }
        var sid = d.string(forKey: "orbit.lastSid") ?? "", name = d.string(forKey: "orbit.lastName") ?? "Orbit"
        do { (sid, name) = try await pickSession(base: base, token: token) }
        catch where !sid.isEmpty { log("pick failed: the last call's session", ["error": error.localizedDescription]) }
        let speaker = d.object(forKey: "orbit.speaker") as? Bool ?? true
        let relay = await provider(base: base, token: token) == "gemini"  // (Gemini Live: the audio through the server)
        let sdp: String = try await withCheckedThrowingContinuation { c in
            DispatchQueue.main.async {
                self.offer(base: base, token: token, name: name, sid: sid, speaker: speaker, relay: relay) { c.resume(with: $0) }
            }
        }
        let noActivity = await MainActor.run { self.activity == nil && UIApplication.shared.applicationState != .active }
        if noActivity {  // (iOS records in the background only with the call's Live Activity: refused, the app opens instead)
            await MainActor.run { self.endedOutside(tellServer: false, why: "no Live Activity in the background") }
            throw CallError(name: "NeedsForeground", message: "Orbit opens to start the call")
        }
        guard let u = URL(string: base + "/api/live/start") else { throw CallError(name: "NativeError", message: "no server") }
        var rq = URLRequest(url: u, timeoutInterval: 20)
        rq.httpMethod = "POST"
        rq.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !token.isEmpty { rq.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        rq.httpBody = try JSONSerialization.data(withJSONObject: ["sid": sid, "sdp": sdp, "announce": true])  // (it says first which session it is: no screen)
        let r: [String: Any]
        do {
            let (data, resp) = try await URLSession.shared.data(for: rq)
            r = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            guard code == 200, let call = r["call"] as? String, let answer = r["sdp"] as? String else {
                throw CallError(name: "Refused", message: (r["error"] as? String) ?? "the server said \(code)")
            }
            try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
                DispatchQueue.main.async {
                    self.answer(sdp: answer, call: call) { err in if let err { c.resume(throwing: err) } else { c.resume() } }
                }
            }
            await MainActor.run {
                self.nativeStarted = (call, sid, name)
                self.log("started here", ["sid": sid])
                self.offerAdopt()
            }
        } catch {
            await MainActor.run {
                self.log("could not start here", ["error": error.localizedDescription])
                self.endedOutside(tellServer: false, why: "could not start")
            }
            throw error
        }
    }

    /// The server's voice provider (GET /api/live → provider): "openai" (GPT Live, WebRTC) or "gemini" (a relay call).
    private func provider(base: String, token: String) async -> String {
        guard let u = URL(string: base + "/api/live") else { return "openai" }
        var rq = URLRequest(url: u, timeoutInterval: 8)
        if !token.isEmpty { rq.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        guard let (data, _) = try? await URLSession.shared.data(for: rq),
              let st = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return "openai" }
        return st["provider"] as? String ?? "openai"
    }

    /// Whom the Action button and Siri call: the session of the last voice call, wherever it was made (the server
    /// keeps it: GET /api/live → last, the session the call ended with), while it is still open. Else the Assistant
    /// (the sessions of the group named Assistant and its subgroups, else a session named so or in a folder named
    /// so): the one last called there, else the one last at work there; no Assistant: the session last called here;
    /// else the one last at work; else any (Fleet helpers aside).
    private func pickSession(base: String, token: String) async throws -> (String, String) {
        guard let u = URL(string: base + "/api/sessions") else { throw CallError(name: "NativeError", message: "no server") }
        var rq = URLRequest(url: u, timeoutInterval: 15)
        if !token.isEmpty { rq.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        let (data, _) = try await URLSession.shared.data(for: rq)
        let top = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        let all = top["sessions"] as? [[String: Any]] ?? [], groups = top["groups"] as? [[String: Any]] ?? []
        let xs = all.filter { ($0["fleet"] as? Bool) != true && ($0["closed"] as? Bool) != true && $0["id"] is String }
        guard !xs.isEmpty else { throw CallError(name: "NoSession", message: "no session to call") }
        if let lu = URL(string: base + "/api/live") {  // the last call's session, still open: that one
            var lr = URLRequest(url: lu, timeoutInterval: 10)
            if !token.isEmpty { lr.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
            if let (ld, _) = try? await URLSession.shared.data(for: lr),
               let live = (try? JSONSerialization.jsonObject(with: ld)) as? [String: Any],
               let last = live["last"] as? [String: Any], let lsid = last["sid"] as? String,
               let hit = xs.first(where: { ($0["id"] as? String) == lsid }) {
                log("picked a session", ["sid": lsid, "why": "the last call's"])
                return (lsid, hit["name"] as? String ?? "Orbit")
            }
        }
        let calls = UserDefaults.standard.dictionary(forKey: "orbit.calls") as? [String: Double] ?? [:]
        func id(_ x: [String: Any]) -> String { x["id"] as? String ?? "" }
        func called(_ x: [String: Any]) -> Double { calls[id(x)] ?? 0 }
        func worked(_ x: [String: Any]) -> Double { ((x["last"] as? [String: Any])?["time"] as? Double) ?? (x["created"] as? Double) ?? 0 }
        // the Assistant group and its subgroups
        var inGroup = Set(groups.filter { ($0["name"] as? String ?? "").lowercased() == "assistant" }.compactMap { $0["id"] as? String })
        var grew = true
        while grew {
            let more = groups.filter { g in (g["parent"] as? String).map { inGroup.contains($0) } ?? false }.compactMap { $0["id"] as? String }
            grew = !Set(more).isSubset(of: inGroup); inGroup.formUnion(more)
        }
        var assistants = xs.filter { inGroup.contains($0["group"] as? String ?? "") }
        if assistants.isEmpty {
            assistants = xs.filter {
                ($0["name"] as? String ?? "").lowercased() == "assistant"
                    || ((($0["cwd"] as? String ?? "") as NSString).lastPathComponent.lowercased() == "assistant")
            }
        }
        let pick: [String: Any]?, why: String
        if !assistants.isEmpty {
            let c = assistants.filter { called($0) > 0 }.max { called($0) < called($1) }
            pick = c ?? assistants.max { worked($0) < worked($1) }; why = c != nil ? "assistant, last called" : "assistant, last at work"
        } else if let c = xs.filter({ called($0) > 0 }).max(by: { called($0) < called($1) }) {
            pick = c; why = "last called"
        } else if let w = xs.max(by: { worked($0) < worked($1) }), worked(w) > 0 {
            pick = w; why = "last at work"
        } else {
            pick = xs.randomElement(); why = "any"
        }
        guard let p = pick else { throw CallError(name: "NoSession", message: "no session to call") }
        log("picked a session", ["sid": id(p), "why": why])
        return (id(p), p["name"] as? String ?? "Orbit")
    }

    /// The page takes over a call it did not start (it shows it, mutes it, hangs it up as its own).
    func offerAdopt() {
        guard let n = nativeStarted, live else { return }
        emit(["t": "adopt", "call": n.call, "sid": n.sid, "speaker": speaker, "muted": muted])
    }

    /// The Action button again, or Siri "hang up": the call ends here, the server is told.
    func endHere() {
        guard live else { return }
        endedOutside(tellServer: true, why: "the Action button / Siri")
    }
}
