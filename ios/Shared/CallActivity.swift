import ActivityKit
import AppIntents
import Foundation

/// A voice call on the lock screen and in the Dynamic Island (a Live Activity): the session, how long, and two
/// buttons, End and Speaker. The call is not a CallKit call (iOS ends one when the side button locks the phone, on
/// the speaker too: page.log 2026-12-04 23:58:29), so this is its lock-screen control.
struct CallAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var speaker: Bool
        var muted: Bool
        var phase: String   // "Connecting…", "Listening", "Speaking", "Standby"
    }
    var name: String        // the session
    var started: Date
}

extension Notification.Name {
    static let orbitCallEnd = Notification.Name("orbit.call.end")
    static let orbitCallSpeaker = Notification.Name("orbit.call.speaker")
}

/// The Live Activity's End: runs in the app (LiveActivityIntent), which hangs up.
struct EndCallIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "End the call"
    static var isDiscoverable = false
    func perform() async throws -> some IntentResult {
        await MainActor.run { NotificationCenter.default.post(name: .orbitCallEnd, object: nil) }
        return .result()
    }
}

/// The Live Activity's Speaker: the speaker or the receiver.
struct SpeakerIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "Speaker or receiver"
    static var isDiscoverable = false
    @Parameter(title: "Speaker") var on: Bool
    init() {}
    init(on: Bool) { self.on = on }
    func perform() async throws -> some IntentResult {
        let on = self.on
        await MainActor.run { NotificationCenter.default.post(name: .orbitCallSpeaker, object: nil, userInfo: ["on": on]) }
        return .result()
    }
}
