# The Orbit app for iOS

**The phone's page (`/m/`) in a native shell whose one native part is the voice call: native WebRTC in a CallKit
call, like a phone call: it goes on with the screen locked or another app in front, the lock screen shows it with its
End button, and the voice comes from the speaker (the call view's Speaker button picks the receiver).** In Safari or
the home-screen app iOS stops a page's microphone in the background. iOS ends a phone call when the side button locks
the phone with the sound at the ear: the first version, on the receiver, ended at every lock; on the speaker the side
button only locks. `orbit.nocallkit` (UserDefaults) runs a call without CallKit.

## How it works

1. `ios/Orbit/WebViewController.swift`: a WKWebView on the iPhone link (`…/m/?token=…`, pasted at the first start;
   a three-finger long press changes it), with `window.OrbitNative = {call: true}` set before the page runs and a
   script handler `orbit`. Microphone and camera requests from the page (dictation, a photo) are granted (iOS asks
   once for the app); `alert` / `confirm` / `prompt` are native dialogs; other sites open in Safari.
2. `web/src/voice-core.js` (`startCall`): with `window.OrbitNative.call` the page uses `NativePC` and `nativeMic()`
   instead of `RTCPeerConnection` and `getUserMedia`. The steps are the same: the offer (the app's), `POST
   /api/live/start`, the answer and the call id (to the app), mute, the hang-up, a transfer (the peer connection is
   replaced; the CallKit call and the audio go on).
3. `ios/Orbit/NativeCall.swift`: the media. The first offer starts an outgoing CallKit call, which activates the
   audio session (`.playAndRecord`, `.voiceChat`); `RTCAudioSession` uses manual audio. The route: the speaker
   (`overrideOutputAudioPort`, applied again while WebRTC's audio starts and reconfigures the session; not
   `.defaultToSpeaker`, which leaves iOS's own speaker button, the lock screen's, nothing to switch to), or the receiver (`localStorage orbit.callSpeaker` "0"); headphones and Bluetooth are left alone; iOS's own
   call screen's speaker button is followed. Its events go to page.log (`kind: "app call"`). Events to the page: `state` (the connection), `dc` (the data channel's
   captions), `muted` (from the lock screen), `ended`. Ended from the lock screen, or the data channel closed by the
   far side (a goodbye, expiry), the app ends the CallKit call and, for the lock screen, posts `/api/live/stop` with
   the call and the token itself: the page may be suspended then.

The rest (delegations, transcripts, hang-up words) is the server's, on the call's sideband, as for any page.

## Signing without a paid Apple account

A free Apple ID signs for 7 days; then the app no longer opens until it is installed again (its data stays).
`ios/install.sh` builds (xcodegen, the WebRTC package `stasel/WebRTC`), signs with the Xcode team
(`-allowProvisioningUpdates`) and installs with `xcrun devicectl` over USB or, once paired, Wi-Fi.
`./install.sh --daily` adds a launchd agent (03:30 and at login) that reinstalls once the last install is 5 days old;
when that fails on day 6 or later, `orbit-agent notify` tells the phone. Free signing has no Apple push: the app gets
no notifications (Misc → Notifications says so); they stay with Orbit on the Home Screen. At most 3 such apps on a
device.

Once: Xcode → Settings → Accounts, add the Apple ID; the iPhone by cable, trust the Mac, Settings → Privacy &
Security → Developer Mode on; the first launch: Settings → General → VPN & Device Management, trust the developer.

Test: `test_ui_smoke.test_a_call_in_the_ios_app_is_the_apps` (the page's side, against a stand-in app). The native
side is tested on a device only.
