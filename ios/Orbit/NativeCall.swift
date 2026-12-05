import AVFoundation
import CallKit
import Foundation
import UIKit
import WebRTC

struct CallError: LocalizedError {
    let name: String
    let message: String
    var errorDescription: String? { message }
}

/// The voice call's media, the app's own: native WebRTC (the microphone, the voice, the data channel "oai-events")
/// held by CallKit as an outgoing call, so it goes on with the screen locked or another app in front (UIBackgroundModes
/// audio). The page does the call's steps (voice-core.js: the offer goes to POST /api/live/start, the answer comes
/// back); this does the media and tells the page what happens ({t: state | dc | muted | ended}). Ended from the lock
/// screen or by the far side, it tells the server itself (POST /api/live/stop with the call), for the page may be
/// suspended then.
final class NativeCall: NSObject, CXProviderDelegate, RTCPeerConnectionDelegate, RTCDataChannelDelegate {
    private let emit: ([String: Any]) -> Void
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

    init(emit: @escaping ([String: Any]) -> Void) {
        self.emit = emit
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
        rtcAudio.useManualAudio = true   // (CallKit activates the audio session: the audio starts then)
        rtcAudio.isAudioEnabled = false
    }

    // MARK: the page's steps
    /// A new peer connection and its offer (ICE gathered: the server takes one SDP). The first one starts the CallKit call.
    func offer(base: String, token: String, name: String, done: @escaping (Result<String, Error>) -> Void) {
        self.base = base; self.token = token; ending = false
        closePeer()
        if uuid == nil { startCallKit(name) }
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
        guard let pc else { done(CallError(name: "NativeError", message: "no call")); return }
        pc.setRemoteDescription(RTCSessionDescription(type: .answer, sdp: sdp)) { err in DispatchQueue.main.async { done(err) } }
    }

    func mute(_ on: Bool) {
        muted = on
        track?.isEnabled = !on
        if let uuid { controller.request(CXTransaction(action: CXSetMutedCallAction(call: uuid, muted: on))) { _ in } }
    }

    /// The peer connection only (a transfer: the CallKit call and the audio go on into the next offer).
    func closePeer() {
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
    private func endedOutside(tellServer: Bool) {
        guard !ending else { return }
        ending = true
        if tellServer { stopOnServer() }
        closePeer()
        if let uuid, callKitUp { provider.reportCall(with: uuid, endedAt: nil, reason: tellServer ? .remoteEnded : .remoteEnded) }
        finished()
        emit(["t": "ended"])
    }

    private func finished() {
        uuid = nil; callKitUp = false; callId = ""; muted = false
        rtcAudio.isAudioEnabled = false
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
            guard let self, err != nil else { return }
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
        rtcAudio.lockForConfiguration()
        defer { rtcAudio.unlockForConfiguration() }
        try? rtcAudio.setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetooth, .defaultToSpeaker])
    }

    func providerDidReset(_ provider: CXProvider) { endedOutside(tellServer: true) }

    func provider(_ provider: CXProvider, perform action: CXStartCallAction) {
        configureAudio()
        callKitUp = true
        provider.reportOutgoingCall(with: action.callUUID, startedConnectingAt: nil)
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXEndCallAction) {
        if ending { finished() } else { endedOutside(tellServer: true) }  // (ending: the page asked; else the lock screen)
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXSetMutedCallAction) {
        if muted != action.isMuted {
            muted = action.isMuted
            track?.isEnabled = !muted
            emit(["t": "muted", "on": muted])
        }
        action.fulfill()
    }

    func provider(_ provider: CXProvider, didActivate audioSession: AVAudioSession) {
        rtcAudio.audioSessionDidActivate(audioSession)
        rtcAudio.isAudioEnabled = true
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
            if newState == .failed { self.endedOutside(tellServer: true) }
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
            DispatchQueue.main.async { if ch === self.dc { self.endedOutside(tellServer: false) } }
        }
    }

    func dataChannel(_ ch: RTCDataChannel, didReceiveMessageWith buffer: RTCDataBuffer) {
        guard !buffer.isBinary, let s = String(data: buffer.data, encoding: .utf8) else { return }
        DispatchQueue.main.async { if ch === self.dc { self.emit(["t": "dc", "data": s]) } }
    }
}
