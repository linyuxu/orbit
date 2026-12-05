import AppIntents
import Foundation

/// The Action button and Siri ("Talk to Orbit / Assistant", "跟助理说话"): a voice call with the Assistant (its group's
/// session last called), else the session last called, else the one last at work, else any (NativeCall.pickSession),
/// started
/// without opening the app, the phone locked too (AudioRecordingIntent: iOS lets it record in the background, as
/// long as a Live Activity shows it: the call's own, with End and Speaker). Pressed again in a call: it hangs up.
struct StartCallIntent: AudioRecordingIntent, LiveActivityIntent, ForegroundContinuableIntent {
    static var title: LocalizedStringResource = "Orbit call"
    static var description = IntentDescription("Start a voice call with your Assistant, else the session you last called (in a call: hang up).")
    static var openAppWhenRun = false
    static var authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed  // (the phone locked: no Face ID first)

    @MainActor
    func perform() async throws -> some IntentResult {  // (no dialog: an empty one ended in an AppIntents assertion, 10:31:01)
        let call = NativeCall.shared
        if call.live {
            call.endHere()
            return .result()
        }
        call.activityFirst()  // (before any await)
        do {
            try await call.startHere()
        } catch let e as CallError where e.name == "NeedsForeground" {
            // (the Live Activity refused in the background: the app comes to the front, unlocked, and calls from there)
            throw needsToContinueInForegroundError("Open Orbit to start the call") {
                try await NativeCall.shared.startHere()
            }
        }
        return .result()
    }
}

struct OrbitShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: StartCallIntent(),
                    phrases: ["Talk to \(.applicationName)", "\(.applicationName) voice"],  // ("Assistant", "助理": other names of the app, Info.plist)
                    shortTitle: "Orbit call", systemImageName: "waveform")
    }
}
