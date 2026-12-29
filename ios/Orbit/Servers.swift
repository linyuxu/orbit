import AVFoundation
import UIKit

/// The servers this device has opened: their links (with the token), the current one first. One server is one token: a
/// link with a token known here is that server at its new address (its machine renamed), and takes the old one's place.
enum Servers {
    private static let key = "orbit.servers"
    private static var d: UserDefaults { .standard }

    static var current: URL? { d.string(forKey: WebViewController.linkKey).flatMap(URL.init(string:)) }

    static var all: [URL] {
        let kept = (d.stringArray(forKey: key) ?? []).compactMap(URL.init(string:))
        guard let c = current else { return kept }
        return [c] + kept.filter { !same($0, c) }
    }

    static func keep(_ u: URL) {
        let rest = all.filter { !same($0, u) }
        d.set(u.absoluteString, forKey: WebViewController.linkKey)
        d.set(([u] + rest).map(\.absoluteString), forKey: key)
    }

    static func remove(_ u: URL) {
        let rest = all.filter { !same($0, u) }
        if let c = current, same(c, u) { d.removeObject(forKey: WebViewController.linkKey) }
        d.set(rest.map(\.absoluteString), forKey: key)
    }

    static func same(_ a: URL, _ b: URL) -> Bool { (a.host == b.host && a.port == b.port) || (token(a) != nil && token(a) == token(b)) }

    static func token(_ u: URL) -> String? {
        URLComponents(url: u, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "token" }?.value.flatMap { $0.isEmpty ? nil : $0 }
    }

    /// An Orbit link in a text (a code scanned, a paste); nil: not one.
    static func link(_ s: String?) -> URL? {
        guard let s = s?.trimmingCharacters(in: .whitespacesAndNewlines), let u = URL(string: s),
              ["http", "https"].contains(u.scheme ?? ""), u.host != nil, token(u) != nil else { return nil }
        return u
    }

    static func name(_ u: URL) -> String {
        let h = u.host ?? "?"
        return h.contains(":") || h.allSatisfy({ $0.isNumber || $0 == "." }) ? h : String(h.split(separator: ".").first ?? "?")
    }
}

/// Change server: those opened before (a tap opens one, a swipe forgets it), a code to scan, a link to paste. The app's
/// own, not the page's: it is there when no server answers.
final class ServersViewController: UITableViewController {
    var open: (URL) -> Void = { _ in }
    var trying: URL? { didSet { if isViewLoaded { tableView.reloadData() } } }
    var problem: String? { didSet { if isViewLoaded { tableView.reloadData() } } }
    private var servers = Servers.all

    init() { super.init(style: .insetGrouped) }
    required init?(coder: NSCoder) { fatalError("not from a storyboard") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Servers"
    }

    /// With a page behind it, it closes; without one there is nothing to go back to.
    func closable(_ on: Bool) {
        isModalInPresentation = !on
        navigationController?.isModalInPresentation = !on
        navigationItem.rightBarButtonItem = on ? UIBarButtonItem(systemItem: .done, primaryAction: UIAction { [weak self] _ in self?.dismiss(animated: true) }) : nil
    }

    override func numberOfSections(in t: UITableView) -> Int { 2 }
    override func tableView(_ t: UITableView, numberOfRowsInSection s: Int) -> Int { s == 0 ? servers.count : 2 }
    override func tableView(_ t: UITableView, titleForHeaderInSection s: Int) -> String? { s == 0 ? (servers.isEmpty ? nil : "Tap one to connect") : "Another, or the same one renamed" }
    override func tableView(_ t: UITableView, titleForFooterInSection s: Int) -> String? {
        s == 0 ? problem : "On that Mac: Orbit → Settings → Machines → Phone… (on an iPad, Tablet…) shows the code, with its link to copy."
    }

    override func tableView(_ t: UITableView, cellForRowAt i: IndexPath) -> UITableViewCell {
        let cell = UITableViewCell(style: .default, reuseIdentifier: nil)
        var c = UIListContentConfiguration.subtitleCell()
        if i.section == 0 {
            let u = servers[i.row]
            c.text = Servers.name(u)
            c.secondaryText = (u.host ?? "") + (u.port.map { ":\($0)" } ?? "")
            c.image = UIImage(systemName: "desktopcomputer")
            if let trying, Servers.same(trying, u) {
                let sp = UIActivityIndicatorView(style: .medium); sp.startAnimating(); cell.accessoryView = sp
            } else if let cur = Servers.current, Servers.same(cur, u) { cell.accessoryType = .checkmark }
        } else {
            c.text = i.row == 0 ? "Scan its code" : "Paste its link"
            c.image = UIImage(systemName: i.row == 0 ? "qrcode.viewfinder" : "doc.on.clipboard")
            c.textProperties.color = .tintColor
        }
        c.secondaryTextProperties.color = .secondaryLabel
        cell.contentConfiguration = c
        return cell
    }

    override func tableView(_ t: UITableView, didSelectRowAt i: IndexPath) {
        t.deselectRow(at: i, animated: true)
        if i.section == 0 { go(servers[i.row]) } else if i.row == 0 { scan() } else { paste() }
    }

    override func tableView(_ t: UITableView, trailingSwipeActionsConfigurationForRowAt i: IndexPath) -> UISwipeActionsConfiguration? {
        guard i.section == 0 else { return nil }
        return UISwipeActionsConfiguration(actions: [UIContextualAction(style: .destructive, title: "Forget") { [weak self] _, _, done in
            guard let self else { return done(false) }
            Servers.remove(self.servers[i.row])
            self.servers = Servers.all
            done(true)
            self.tableView.reloadData()
        }])
    }

    private func go(_ u: URL) { problem = nil; trying = u; open(u) }

    private func scan() {
        AVCaptureDevice.requestAccess(for: .video) { ok in
            DispatchQueue.main.async {
                guard ok else { self.problem = "The camera is not allowed (iPhone Settings → Apps → Orbit → Camera). Paste the link instead."; return }
                let v = ScanViewController()
                v.found = { [weak self] s in
                    self?.navigationController?.popViewController(animated: true)
                    if let u = Servers.link(s) { self?.go(u) } else { self?.problem = "That code is not Orbit's link." }
                }
                self.navigationController?.pushViewController(v, animated: true)
            }
        }
    }

    private func paste() {
        let a = UIAlertController(title: "Orbit's link", message: nil, preferredStyle: .alert)
        a.addTextField { t in
            t.placeholder = "https://…/m/?token=…"
            t.keyboardType = .URL
            t.autocapitalizationType = .none
            t.autocorrectionType = .no
            t.clearButtonMode = .always
        }
        a.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        a.addAction(UIAlertAction(title: "Connect", style: .default) { [weak self, weak a] _ in
            if let u = Servers.link(a?.textFields?.first?.text) { self?.go(u) } else { self?.problem = "That is not Orbit's link: it ends in ?token=…" }
        })
        present(a, animated: true)
    }
}

/// The camera, until it sees a QR code.
final class ScanViewController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var found: (String) -> Void = { _ in }
    private let session = AVCaptureSession()
    private var layer: AVCaptureVideoPreviewLayer!
    private var seen = false

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Scan its code"
        view.backgroundColor = .black
        layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        view.layer.addSublayer(layer)
        guard let cam = AVCaptureDevice.default(for: .video), let inp = try? AVCaptureDeviceInput(device: cam), session.canAddInput(inp) else { return }
        session.addInput(inp)
        let out = AVCaptureMetadataOutput()
        guard session.canAddOutput(out) else { return }
        session.addOutput(out)
        out.setMetadataObjectsDelegate(self, queue: .main)
        out.metadataObjectTypes = out.availableMetadataObjectTypes.filter { $0 == .qr }
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        layer.frame = view.bounds
        if let c = layer.connection, let o = view.window?.windowScene?.interfaceOrientation {  // (an iPad held sideways)
            let a: CGFloat = o == .landscapeRight ? 0 : o == .landscapeLeft ? 180 : o == .portraitUpsideDown ? 270 : 90
            if c.isVideoRotationAngleSupported(a) { c.videoRotationAngle = a }
        }
    }

    override func viewDidAppear(_ animated: Bool) { super.viewDidAppear(animated); let s = session; DispatchQueue.global().async { s.startRunning() } }
    override func viewWillDisappear(_ animated: Bool) { super.viewWillDisappear(animated); let s = session; DispatchQueue.global().async { s.stopRunning() } }

    func metadataOutput(_ o: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from c: AVCaptureConnection) {
        guard !seen, let s = (objects.first as? AVMetadataMachineReadableCodeObject)?.stringValue else { return }
        seen = true
        found(s)
    }
}
