import AppIntents
import Foundation

/// The Action button and Siri ("Orbit call", "打给 Orbit"): a voice call with the last call's session (none yet: the
/// Assistant, else the session last at work, else any), started
/// without opening the app, the phone locked too (AudioRecordingIntent: iOS lets it record in the background, as
/// long as a Live Activity shows it: the call's own, with End and Speaker). Pressed again in a call: it hangs up.
struct StartCallIntent: AudioRecordingIntent, LiveActivityIntent, ForegroundContinuableIntent {
    static var title: LocalizedStringResource = "Orbit call"
    static var description = IntentDescription("Start a voice call with the session you last called, or your Assistant (in a call: hang up).")
    static var openAppWhenRun = false
    static var authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed  // (the phone locked: no Face ID first)

    @MainActor
    func perform() async throws -> some IntentResult {  // (no dialog: an empty one ended in an AppIntents assertion, 10:31:01)
        let call = NativeCall.shared
        if call.live {
            call.endHere()
            return .result()
        }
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
                    phrases: ["\(.applicationName) call", "Start \(.applicationName) call", "Start an \(.applicationName) call",
                              "Start a call with \(.applicationName)", "Call \(.applicationName)", "Talk to \(.applicationName)",
                              "\(.applicationName) voice", "Open \(.applicationName) call"],
                    shortTitle: "Orbit call", systemImageName: "waveform")
    }
}
