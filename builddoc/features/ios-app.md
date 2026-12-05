# The Orbit app for iOS

**The phone's page (`/m/`) in a native shell whose one native part is the voice call: native WebRTC with the app's
audio session, so a call goes on with the screen locked or another app in front; on the lock screen and in the
Dynamic Island a Live Activity shows it with End and Speaker buttons; the voice comes from the speaker unless the
receiver is picked.** In Safari or the home-screen app iOS stops a page's microphone in the background.

Not CallKit: iOS ends a CallKit call when the side button locks the phone, on the speaker as at the ear (page.log
2026-12-04 23:58:29), and an app that refuses that end loses the microphone (23:55:42). `orbit.callkit`
(UserDefaults) brings CallKit back.

## How it works

1. `ios/Orbit/WebViewController.swift`: a WKWebView on the iPhone link (`…/m/?token=…`, pasted at the first start;
   a three-finger long press changes it), with `window.OrbitNative = {call: true}` set before the page runs and a
   script handler `orbit`. Microphone and camera requests from the page (dictation, a photo) are granted (iOS asks
   once for the app); `alert` / `confirm` / `prompt` are native dialogs; other sites open in Safari.
2. `web/src/voice-core.js` (`startCall`): with `window.OrbitNative.call` the page uses `NativePC` and `nativeMic()`
   instead of `RTCPeerConnection` and `getUserMedia`. The steps are the same: the offer (the app's), `POST
   /api/live/start`, the answer and the call id (to the app), mute, the hang-up, a transfer (the peer connection is
   replaced; the CallKit call and the audio go on).
3. `ios/Orbit/NativeCall.swift`: the media. The first offer starts the Live Activity (`ios/Shared/CallActivity.swift`,
   drawn by the `OrbitWidgets` extension; its End and Speaker buttons are LiveActivityIntents run in the app) and
   activates the audio session (`.playAndRecord`, `.voiceChat`); the page sends the phase for it; `RTCAudioSession` uses manual audio. The route: the speaker
   (`overrideOutputAudioPort`, put back in the first 6 s while WebRTC's audio unit starts, which puts the voice at the ear; not
   `.defaultToSpeaker`, which leaves iOS's own speaker button, the lock screen's, nothing to switch to), or the receiver (`localStorage orbit.callSpeaker` "0"); headphones and Bluetooth are left alone; iOS's own
   call screen's speaker button is followed. Its events go to page.log (`kind: "app call"`). Events to the page: `state` (the connection), `dc` (the data channel's
   captions), `muted` (from the lock screen), `ended`. Ended from the lock screen, or the data channel closed by the
   far side (a goodbye, expiry), the app ends the CallKit call and, for the lock screen, posts `/api/live/stop` with
   the call and the token itself: the page may be suspended then.

4. The Action button and Siri (`ios/Orbit/CallIntents.swift`): `StartCallIntent`, an `AudioRecordingIntent` (iOS
   18: it may record in the background while a Live Activity shows it), offered as App Shortcuts ("Orbit call",
   "Call Orbit"; Chinese: "Orbit 通话", "打给 Orbit", `AppShortcuts.xcstrings`). It calls the last call's session (none
   yet: the Assistant, a session named so or in a folder named so, the most recent; else the session last at work;
   else any) without opening the app: `NativeCall.startHere()` makes the offer and posts `/api/live/start` itself (the server
   and token kept from the page's last call); pressed in a call, it hangs up. The page, when it runs, takes the call
   over (`{t: "adopt"}`, `nativeAdopt`). Settings → Action Button → Shortcut → Orbit call.

The rest (delegations, transcripts, hang-up words) is the server's, on the call's sideband, as for any page.

## Signing without a paid Apple account

A free Apple ID signs for 7 days; then the app no longer opens until it is installed again (its data stays).
`ios/install.sh` builds (xcodegen, the WebRTC package `stasel/WebRTC`), signs with the Xcode team
(`-allowProvisioningUpdates`) and installs with `xcrun devicectl` over USB or, once paired, Wi-Fi.
`./install.sh --schedule` adds an Orbit watch (`Orbit iOS app: re-sign`, every 3 h, its check `install.sh --watch`
with a 30 min timeout): no agent while all is well; it reinstalls once the last install is 5 days old. A locked iPhone
takes the install while its developer disk image is mounted (from its first unlock after a restart; tried locked,
2026-12-05); refused (restarted since), the phone is asked to unlock (`orbit-agent notify`) and the script waits
20 min; on day 6 or later the phone is told. A failure prints one event (a day): an agent session in the repo wakes to
look into it (closed when done). Log: `~/.orbit/ios-install.log`. Free signing has no Apple push: the app gets
no notifications (Misc → Notifications says so); they stay with Orbit on the Home Screen. At most 3 such apps on a
device.

Once: Xcode → Settings → Accounts, add the Apple ID; the iPhone by cable, trust the Mac, Settings → Privacy &
Security → Developer Mode on; the first launch: Settings → General → VPN & Device Management, trust the developer.

Test: `test_ui_smoke.test_a_call_in_the_ios_app_is_the_apps` (the page's side, against a stand-in app). The native
side is tested on a device only.
