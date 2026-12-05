import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let w = UIWindow(frame: UIScreen.main.bounds)
        w.rootViewController = WebViewController()
        w.makeKeyAndVisible()
        window = w
        return true
    }

    /// orbit-app://open?url=<the iPhone link>: a link that pairs this app (Settings → Machines → iPhone… on the Mac).
    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        guard let c = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let s = c.queryItems?.first(where: { $0.name == "url" })?.value, let target = URL(string: s) else { return false }
        (window?.rootViewController as? WebViewController)?.pair(target)
        return true
    }
}
