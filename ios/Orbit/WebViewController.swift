import UIKit
import WebKit

/// The phone's page (/m/ with its token, the link Settings → Machines → iPhone… shows) in a WKWebView. The page is the
/// app: everything but the voice call's audio, which NativeCall does (window.OrbitNative.call; web/src/voice-core.js).
final class WebViewController: UIViewController, WKScriptMessageHandler, WKUIDelegate, WKNavigationDelegate {
    static let linkKey = "orbit.link"
    private var web: WKWebView!
    private let call = NativeCall.shared
    private var pending: URL?       // the server being tried: the current one once its page comes
    private var trying: WKNavigation?  // (its load: the page before may still report)
    private var loaded = false      // a page is up (else `waiting` covers the empty view)
    private var servers: ServersViewController?
    private let waiting = UIStackView()
    private let waitingFor = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let cfg = WKWebViewConfiguration()
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        cfg.websiteDataStore = .default()
        let ucc = WKUserContentController()
        let build = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""  // (each build its own: install.sh)
        ucc.addUserScript(WKUserScript(source: "window.OrbitNative = {call: true, dictate: true, relay: true, servers: true, video: true, version: 4, app: 'ios', build: '\(build)'};",
                                       injectionTime: .atDocumentStart, forMainFrameOnly: true))
        ucc.add(self, name: "orbit")
        cfg.userContentController = ucc
        web = WKWebView(frame: view.bounds, configuration: cfg)
        web.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        web.uiDelegate = self
        web.navigationDelegate = self
        web.allowsBackForwardNavigationGestures = false
        web.scrollView.contentInsetAdjustmentBehavior = .never  // (the page keeps to the safe area itself)
        web.isInspectable = true  // (Safari → Develop on the Mac)
        call.emit = { [weak self] ev in self?.send(ev) }
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            self?.call.offerAdopt()  // (a call the Action button started while the page was away)
        }
        view.addSubview(web)
        let lp = UILongPressGestureRecognizer(target: self, action: #selector(threeFingers))
        lp.numberOfTouchesRequired = 3
        web.addGestureRecognizer(lp)
        addWaiting()
        if let u = Servers.current { load(u) } else { DispatchQueue.main.async { self.showServers() } }
    }

    func pair(_ url: URL) {
        if Servers.current == nil { Servers.keep(url) }  // (the first one: kept though it does not answer yet)
        load(url)
    }

    /// Open a server. The page there now stays until the new one's comes; none within 15 s: the servers, with why.
    private func load(_ url: URL) {
        pending = url
        waitingFor.text = "Connecting to \(Servers.name(url))…"
        trying = web.load(URLRequest(url: url, timeoutInterval: 15))
    }

    /// Before the first page: which server is awaited, and the way to another.
    private func addWaiting() {
        let sp = UIActivityIndicatorView(style: .medium); sp.startAnimating()
        waitingFor.textColor = .secondaryLabel
        let b = UIButton(configuration: .gray(), primaryAction: UIAction(title: "Change server…") { [weak self] _ in self?.showServers() })
        for v in [sp, waitingFor, b] { waiting.addArrangedSubview(v) }
        waiting.axis = .vertical; waiting.alignment = .center; waiting.spacing = 16
        waiting.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(waiting)
        NSLayoutConstraint.activate([waiting.centerXAnchor.constraint(equalTo: view.centerXAnchor), waiting.centerYAnchor.constraint(equalTo: view.centerYAnchor)])
    }

    @objc private func threeFingers(_ g: UIGestureRecognizer) { if g.state == .began { showServers() } }

    /// The servers (Servers.swift): asked for (the page's Change server…), or because the one tried failed: why.
    private func showServers(_ problem: String? = nil) {
        if let v = servers, v.presentingViewController != nil { v.trying = nil; v.problem = problem; return }
        let v = ServersViewController()
        v.problem = problem
        v.open = { [weak self] u in
            guard let self else { return }
            if self.call.live, let c = Servers.current, !Servers.same(c, u) { self.call.end() }  // (the call is with the server left)
            self.pair(u)
        }
        let nav = UINavigationController(rootViewController: v)
        nav.modalPresentationStyle = loaded ? .pageSheet : .fullScreen
        v.closable(loaded)
        servers = v
        var top: UIViewController = self
        while let p = top.presentedViewController, !p.isBeingDismissed { top = p }
        top.present(nav, animated: true)
    }

    // MARK: the page → the app
    func userContentController(_ ucc: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let m = message.body as? [String: Any], let op = m["op"] as? String else { return }
        let id = m["id"] as? Int
        switch op {
        case "offer":
            call.setChimes(start: m["chimeStart"] as? String, end: m["chimeEnd"] as? String, off: m["chimeOff"] as? Bool ?? false)
            call.offer(base: m["base"] as? String ?? "", token: m["token"] as? String ?? "", name: m["name"] as? String ?? "Orbit",
                       sid: m["sid"] as? String ?? "", speaker: m["speaker"] as? Bool ?? true, relay: m["relay"] as? Bool ?? false,
                       video: m["video"] as? Bool ?? false) { [weak self] r in
                switch r {
                case .success(let sdp): self?.reply(id, ["sdp": sdp])
                case .failure(let e): self?.reply(id, error: e)
                }
            }
        case "answer":
            call.answer(sdp: m["sdp"] as? String ?? "", call: m["call"] as? String ?? "") { [weak self] err in
                if let err { self?.reply(id, error: err) } else { self?.reply(id, [:]) }
            }
        case "mute": call.mute(m["on"] as? Bool ?? false)
        case "cameraView": call.setFull(m["big"] as? Bool ?? false)  // (the page's ⤡ or ⤢: the whole screen or small)
        case "camera":  // (gpt-live-1.2: the camera shown to the voice; its preview on this view)
            call.host = view
            call.web = web
            call.camera(on: m["on"] as? Bool ?? false, front: m["front"] as? Bool ?? false) { [weak self] err in
                if let err { self?.reply(id, error: err) } else { self?.reply(id, [:]) }
            }
        case "speaker": call.setSpeaker(m["on"] as? Bool ?? true)
        case "phase": call.setPhase(m["phase"] as? String ?? "")
        case "ready": call.pageReady = true; call.offerAdopt()
        case "close": call.closePeer()
        case "end": call.end()
        case "servers": showServers()
        case "dictStart":  // (dictate.js: the app records, its sounds with it)
            do { try NativeDictate.shared.start(sound: m["sound"] as? Bool ?? true); reply(id) } catch { reply(id, error: error) }
        case "dictStop":
            let d = NativeDictate.shared.stop(cancel: m["cancel"] as? Bool ?? false)
            reply(id, d.map { ["audio": $0.base64EncodedString()] } ?? [:])
        default: break
        }
    }

    private func reply(_ id: Int?, _ more: [String: Any] = [:], error: Error? = nil) {
        guard let id else { return }
        var ev: [String: Any] = ["t": "reply", "id": id, "ok": error == nil]
        if let error { ev["error"] = error.localizedDescription; ev["name"] = (error as? CallError)?.name ?? "NativeError" }
        send(ev.merging(more) { a, _ in a })
    }

    private func send(_ ev: [String: Any]) {
        guard let d = try? JSONSerialization.data(withJSONObject: ev), let s = String(data: d, encoding: .utf8) else { return }
        DispatchQueue.main.async { self.web.evaluateJavaScript("window.__orbitNative && window.__orbitNative(\(s))") }
    }

    // MARK: the page's microphone (dictation), camera, dialogs and links
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
                 type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(.grant)  // (iOS asks the user once, for the app)
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
        present(a, animated: true)
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(false) })
        a.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler(true) })
        present(a, animated: true)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let a = UIAlertController(title: nil, message: prompt, preferredStyle: .alert)
        a.addTextField { $0.text = defaultText }
        a.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(nil) })
        a.addAction(UIAlertAction(title: "OK", style: .default) { [weak a] _ in completionHandler(a?.textFields?.first?.text) })
        present(a, animated: true)
    }

    /// Another site (a link in an answer, target=_blank): Safari, not this view.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url { UIApplication.shared.open(u) }
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = action.request.url, action.targetFrame?.isMainFrame != false else { decisionHandler(.allow); return }
        let home = URL(string: UserDefaults.standard.string(forKey: Self.linkKey) ?? "")?.host
        if let scheme = u.scheme, ["http", "https"].contains(scheme), u.host != home, action.navigationType == .linkActivated {
            UIApplication.shared.open(u)
            decisionHandler(.cancel)
        } else if let scheme = u.scheme, !["http", "https", "about", "blob", "data"].contains(scheme) {
            UIApplication.shared.open(u)  // (tel:, mailto:, …)
            decisionHandler(.cancel)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let e = error as NSError
        if e.code == NSURLErrorCancelled || e.domain == "WebKitErrorDomain" { return }  // (another load took its place, or refused below)
        let u = pending ?? Servers.current, name = u.map(Servers.name) ?? "Orbit"
        pending = nil
        showServers("\(name) is not answering: \(error.localizedDescription) Is Tailscale on here, and that Mac awake? If the Mac was renamed, scan its code again.")
    }

    /// The address answers, but not with Orbit's page: it does not take this token (401), or its server is not running (502).
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard response.isForMainFrame, let h = response.response as? HTTPURLResponse, h.statusCode == 401 || h.statusCode >= 500 else { decisionHandler(.allow); return }
        decisionHandler(.cancel)
        let name = (pending ?? h.url).map(Servers.name) ?? "Orbit"
        pending = nil
        showServers(h.statusCode == 401 ? "\(name) does not take this link any more: scan its code again."
                                        : "\(name) answers, but Orbit is not running there (HTTP \(h.statusCode)).")
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if let u = pending {
            guard navigation === trying else { return }
            Servers.keep(u); pending = nil
        }
        loaded = true
        waiting.isHidden = true
        if let v = servers, v.trying != nil || v.isModalInPresentation { v.presentingViewController?.dismiss(animated: true); servers = nil }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { call.pageReady = false; webView.reload() }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { call.pageReady = false }
}
