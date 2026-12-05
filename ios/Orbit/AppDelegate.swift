import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        OrbitShortcuts.updateAppShortcutParameters()  // (Siri learns the phrases: after an install it may not have yet)
        return true
    }

    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let c = UISceneConfiguration(name: "Default", sessionRole: session.role)
        c.delegateClass = SceneDelegate.self
        return c
    }
}

/// The scene lifecycle (iOS 27 stops an app without one at launch).
final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let ws = scene as? UIWindowScene else { return }
        let w = UIWindow(windowScene: ws)
        w.rootViewController = WebViewController()
        w.makeKeyAndVisible()
        window = w
        if let u = options.urlContexts.first?.url { open(u) }
    }

    func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
        if let u = contexts.first?.url { open(u) }
    }

    /// orbit-app://open?url=<the iPhone link>: a link that pairs this app (Settings → Machines → iPhone… on the Mac).
    private func open(_ url: URL) {
        guard let c = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let s = c.queryItems?.first(where: { $0.name == "url" })?.value, let target = URL(string: s) else { return }
        (window?.rootViewController as? WebViewController)?.pair(target)
    }
}
