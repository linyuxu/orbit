import UIKit
import WebKit

/// The phone's page (/m/ with its token, the link Settings → Machines → iPhone… shows) in a WKWebView. The page is the
/// app: everything but the voice call's audio, which NativeCall does (window.OrbitNative.call; web/src/voice-core.js).
final class WebViewController: UIViewController, WKScriptMessageHandler, WKUIDelegate, WKNavigationDelegate {
    static let linkKey = "orbit.link"
    private var web: WKWebView!
    private let call = NativeCall.shared

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let cfg = WKWebViewConfiguration()
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        cfg.websiteDataStore = .default()
        let ucc = WKUserContentController()
        let build = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""  // (each build its own: install.sh)
        ucc.addUserScript(WKUserScript(source: "window.OrbitNative = {call: true, dictate: true, relay: true, version: 3, app: 'ios', build: '\(build)'};",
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
        let lp = UILongPressGestureRecognizer(target: self, action: #selector(askLink))
        lp.numberOfTouchesRequired = 3
        web.addGestureRecognizer(lp)
        if let s = UserDefaults.standard.string(forKey: Self.linkKey), let u = URL(string: s) {
            web.load(URLRequest(url: u))
        } else {
            DispatchQueue.main.async { self.askLink() }
        }
    }

    func pair(_ url: URL) {
        UserDefaults.standard.set(url.absoluteString, forKey: Self.linkKey)
        web.load(URLRequest(url: url))
    }

    /// The link: pasted (the first start; a three-finger long press later, to change servers).
    @objc private func askLink() {
        guard presentedViewController == nil else { return }
        let a = UIAlertController(title: "Orbit's iPhone link",
                                  message: "On the Mac: Settings → Machines → iPhone…, copy the link (…/m/?token=…) and paste it here.",
                                  preferredStyle: .alert)
        a.addTextField { t in
            t.placeholder = "https://…/m/?token=…"
            t.text = UserDefaults.standard.string(forKey: Self.linkKey) ?? UIPasteboard.general.string.flatMap { $0.contains("/m/") ? $0 : nil }
            t.keyboardType = .URL
            t.autocapitalizationType = .none
            t.autocorrectionType = .no
        }
        a.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        a.addAction(UIAlertAction(title: "Open", style: .default) { [weak self, weak a] _ in
            let s = (a?.textFields?.first?.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if let u = URL(string: s), u.scheme?.hasPrefix("http") == true { self?.pair(u) } else { self?.askLink() }
        })
        present(a, animated: true)
    }

    // MARK: the page → the app
    func userContentController(_ ucc: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let m = message.body as? [String: Any], let op = m["op"] as? String else { return }
        let id = m["id"] as? Int
        switch op {
        case "offer":
            call.setChimes(start: m["chimeStart"] as? String, end: m["chimeEnd"] as? String, off: m["chimeOff"] as? Bool ?? false)
            call.offer(base: m["base"] as? String ?? "", token: m["token"] as? String ?? "", name: m["name"] as? String ?? "Orbit",
                       sid: m["sid"] as? String ?? "", speaker: m["speaker"] as? Bool ?? true, relay: m["relay"] as? Bool ?? false) { [weak self] r in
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
        case "speaker": call.setSpeaker(m["on"] as? Bool ?? true)
        case "phase": call.setPhase(m["phase"] as? String ?? "")
        case "ready": call.pageReady = true; call.offerAdopt()
        case "close": call.closePeer()
        case "end": call.end()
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
        let a = UIAlertController(title: "Orbit is not answering", message: error.localizedDescription, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: "Change link", style: .default) { [weak self] _ in self?.askLink() })
        a.addAction(UIAlertAction(title: "Try again", style: .cancel) { [weak self] _ in
            if let s = UserDefaults.standard.string(forKey: Self.linkKey), let u = URL(string: s) { self?.web.load(URLRequest(url: u)) }
        })
        present(a, animated: true)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { call.pageReady = false; webView.reload() }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { call.pageReady = false }
}
