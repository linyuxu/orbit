# Changelog

Orbit's version is `__version__` in `orbit/__init__.py` (`orbit --version`, Settings → About).

## 0.2.0 (unreleased)

- Dictation in the iPhone app works: the app records (AAC, its start and stop sounds in its own audio session, as a
  call's), and the page sends the recording as before. A page's sound stopped the page's own recording on iOS: a
  dictation kept its first second (often silent: "no words heard"), or half a second with the start sound played
  before it. In Safari on an iPhone or iPad, dictation has no sounds. Dictation's sounds are each device's: on a
  computer Settings → Voice → Sounds, on by default; on a phone or tablet its own switch, off by default.
- Dictation and voice calls take several keys each (Settings → Voice → Keys: + Add, × removes one; up to four, any
  of them works; none shared between the two). `key_dictate` / `key_voice` keep one string, a space between.
- The phone's input: a message longer than a line gets the field's whole width, its buttons (the photo's at the
  left, dictation, the call, Send) on a row under it, instead of a column of empty space beside the text; one row
  again once the input is empty.
- A request that finished with no reply (its turn ended on a tool call, or with nothing) says "Ended without a
  reply" under its steps, on the Mac and the phone, instead of looking like an answer that did not show.
- A page beside scrolls and takes clicks after the side pane's edge is dragged: the drag no longer turns the frames'
  pointer-events off (WebKit left a resized frame unable to scroll, and a drag let go outside the window kept them
  off); a clear shield takes the mouse instead, and the drag ends on mouseup, the window's blur, or a move with no
  button down. The left panel's and the shell's edges drag the same way. Reported by corp (Req #59).
- ⌘= ⌘- ⌘0 zoom a page Orbit shows (×1.1, ÷1.1, back; 0.3–4), as a PDF's, kept per page source; in the Mac app too
  (its menu has those keys: they reach the page with the keyboard in it). Asked by corp (Req #58).
- A page Orbit shows (`orbit-agent show`, an .html file as a page) has ❝ Quote beside Ask for a selection, and Quote
  in its ⌘E menu: into the session in front when the page is beside it, else the session beside (its reference:
  the page's title · source). Asked by corp (Req #57).
- **Gemini Live as a voice provider** (Settings → Voice → Provider: GPT Live · Gemini Live; a Gemini API key, Settings
  → Voice → Gemini API keys, checked with Google). With Gemini this Mac holds the call (Google's Live API is a
  WebSocket; the key stays here) and the page relays the audio through it as the watch does (PCM 24 kHz up, the voice
  down; spoken over, what is queued goes). A translation layer (services/live/gemini.py) gives the call GPT Live's
  events, so transcripts, handing requests to the agent (its one tool), results said back, idle hang-up and the note
  card work as before; the connection's ~10-minute life is resumed with its handle. Model gemini-4-live (or 3.8,
  3.1 flash), a prebuilt voice or the model's own. Dictation stays OpenAI's; the phone's app calls through the page
  with Gemini, and its own calls (the side button, Siri) relay too. The phone's Settings → Voice calls chooses it.
- The iPhone app holds a Gemini Live call itself (RelayAudio: the microphone through iOS's voice processing, echo
  cancelled, as PCM 24 kHz posted every 60 ms; the voice played by the same engine): locked, in the background, with
  CallKit, the Live Activity and the route as a GPT Live call. The side button and Siri start one when Gemini is
  chosen.
- A call's orb has **End** beside Mute (red; a tablet has no ⌘⇧V, and the call button is small and far); muted is a
  red outline now. Dictating shows the time, **Done** and **Cancel** (a tap on the pill no longer cancels); larger on
  a touch screen, where there is no key and no Esc. One look for both: worded pill buttons, an icon and a word.
- The fn (🌐) key, alone, can be dictation's or the voice call's key, in the Mac app (it tells the page; a page never
  sees fn): held, dictation listens until it is let go; tapped, until the next tap; fn with another key is that key.
  macOS's Keyboard → Press 🌐 key to: Do Nothing leaves it to Orbit.
- Settings → Appearance → **Chinese font** (PingFang SC by default; "Each font's own" as before): the Chinese of the
  interface, conversation, note and code fonts, their Latin unchanged; the list has Orbit's Noto Sans SC and the
  installed Chinese families. Code in answers follows Code size (1 px smaller; it was a fixed 12 px). Asked by corp
  (Req #56).
- **Dictation learns your words** (as Typeless): every message sent teaches its technical words, and a dictated text
  you edit before sending teaches the fix (heard → meant). The transcriber gets your words as keywords, ahead of the
  session's; the clean-up gets your fixes. It also writes a word spelled letter by letter whole (that spelling
  corrects the word said just before it), and makes a list at the Clean level when you list things. Settings → Voice →
  Dictation → Your words: words given by hand, the fixes learned (each can be removed), the words learned, and the
  last dictations as heard and as written (`<state>/dictate/`, this Mac only).
- A voice call from a phone on an IPv6-only network (T-Mobile's cellular) connects: OpenAI answers with IPv4
  candidates only, which the app's WebRTC cannot reach through NAT64, so the call sat at "connecting". The answer now
  gets their 64:ff9b:: copies. A call's log lists the offer's and the answer's candidate kinds. A dictation that
  recorded nothing, or whose upload got no answer in 90 s, is said and logged; before, it ended silently.
- **A side question is `/btw …`** in the input (the Mac and the phone): the session answers from its conversation as
  it is, while it works too, nothing added to it; the answer is a card right above the input (Keep: a note card in
  the conversation; Ask as a request; ✕ or Esc in an empty input closes it; the last ones fold). `orbit-agent side`
  stays; ⌘⇧K is gone.
- A phone in the desktop layout has a way back: a phone button in the title bar and Commands → Phone layout. There
  Settings → Voice lists the OpenAI keys (names and hints only) and orders, renames and checks them; adding,
  removing or giving a key's value stays the Mac's. A dictation that fails on a device, and the app's call media
  (connecting, connected, failed, not connected after 8 s), are written to page.log.
- The picture viewer on a touch screen (a tablet): two fingers pinch around their middle and move the picture, one
  finger pans it zoomed, a double tap toggles fitted / 2.5×, a tap on the dark area closes (the page neither zooms nor
  scrolls). Before, only Safari's gesture events zoomed it: on Android nothing did.
- **`orbit-agent cp SRC DST [--force]`**: a file or folder between machines on one Orbit (`macbook:~/.config/opencode/
  ~/.config/opencode/`, and back), through the servers (`/api/files/pack` there, `/api/files/place` where it goes; no
  SSH). A folder's contents go into folder DST (made or merged), a file into DST when it ends with `/`; modes kept (a
  key's 0600); a file already there refused, nothing written, unless `--force`; only names and sizes printed.
- A voice call left quiet hangs up by itself: nothing said either way for 10 minutes (Settings → Voice → Hang up
  after: 3–60 minutes, or never), not while a request it started is still running; its note says why. A call left on
  by mistake (the phone in a pocket) cost $1.20 an hour in standby until the voice session expired. Only what the
  user meant to say starts the clock again: a cough, a noise GPT Live tagged ([clear throat] …), a filler alone (嗯, uh)
  and the voice's own answer to them do not; a result the voice was given to say does.
- The phone's side button (and Siri) calls the session of the last voice call, wherever it was made (the server keeps
  the session it ended with: `GET /api/live` → `last`), while it is open; else the earlier rule (the Assistant …). As
  it connects, the voice first says which session it is (`announce`), the phone having no screen to show it.
- Each pane has its own ⌘J shell under it: the main pane's is as wide as the main pane (it no longer runs under the
  side panel too), and a session in a side tab takes the session keys when it has the keyboard: ⌘J opens its own
  shell (its folder), under it and as wide as the side panel; ⌘T its agent's terminal; ⌘⇧V calls it; the
  palette's Shell does the same when the keyboard was last there. A side session with nothing asked yet no longer says
  it is closed.
- Dictation on a tablet (the full page on a touch screen) leaves the keyboard down, as on the phone: the 🎤 focuses
  nothing, an open keyboard goes when it listens, the words go in without bringing it back.
- **The Android app updates itself**: `android/install.sh` builds the APK and tells the server, which tells the pages
  (`android_build`); the app downloads it (`GET /android/version`, `/android/Orbit.apk`) and installs it with
  PackageInstaller, never during a call (after the hang-up); it also looks when it comes to the front. The first
  update asks once (Android: allow Orbit to install apps, then Update); from then on the app is its own installer and
  updates go in silently (USER_ACTION_NOT_REQUIRED, UPDATE_PACKAGES_WITHOUT_USER_ACTION); a notification opens the
  new version. Tried in the emulator: a build installed with no question.
  A Galaxy refuses an app's own session ("Self update is blocked by unknown source package": One UI, its Auto
  Blocker): the APK then goes to the system installer, one tap (Update), and the app remembers to go there at once.
- A voice call's orb has a Mute button, worded, under its state: a tap mutes the microphone (Mute), another unmutes
  (Unmute, red) — a tablet has no ⌘⇧A, and a bare microphone would read as dictation's.
- **The Orbit app for Android** (`android/`, `android/install.sh`): the page in a WebView, the voice call's audio native
  (WebRTC in a foreground service of type microphone, a wake lock and a Wi-Fi lock), so a call goes on with the screen
  off or another app in front; its notification: the session, the time, End, Mute (Speaker on a phone). The same
  bridge as the iPhone app's (`window.webkit.messageHandlers.orbit`, by a document-start script): the page is
  unchanged. Pairing: scan Tablet… (or Phone…); the device downloads the APK from Settings → Machines → Android app…
  (`GET /android/Orbit.apk`); signed with the Mac's debug key, no expiry. Full screen (the status bar, the navigation
  bar and Samsung's taskbar hidden: a swipe in from the edge shows them for a moment); each build a newer versionCode. Tried in the emulator (Android 15, a tablet):
  a call from the page, 75 s with the screen off (still connected), End from the notification (`close_requested`).
- Settings → Machines: **Phone…** and **Tablet…** (were iPhone…, iPad…), their steps Safari's and Chrome's: an Android
  phone gets the phone's app, an Android tablet (a Galaxy Tab) the whole of Orbit made for touch, as an iPad.
- The Mac app's window moves by its tab row reliably: every row of tabs keeps its right end free (84pt; the tabs
  shrink or wrap first), and the first click on the window while another app is in front reaches the page
  (`accept_first_mouse`), so a press on the row moves the window at once, as a native title bar; a window opened by ⌘⇧N (w2, w3 …) moves too
  (its drag permission was the first window's only: capabilities/main.json).
- An Ask field (in place in an answer, a file, a page or a PDF) sends as the input does: with the input's ⏎ to send,
  ⏎ sends there too and ⇧⏎ is a new line; else ⌘⏎. Its Send button's tip says which.
- A note card (a kept `/btw` answer, a call's transcript) can be deleted: Delete in its open body, a second click to
  confirm (`POST …/delnote`); gone on every screen and after a restart.
- **One-step install on a Mac** (`install.sh`, first in the README): `curl -fsSL …/install.sh | sh` installs what is
  missing (Xcode's command-line tools, uv, Rust), clones Orbit into `~/orbit`, `uv sync`, builds and installs the app,
  `orbit tools install`, opens it; run again to update.
- **The Orbit app for iOS** (`ios/`, `builddoc/features/ios-app.md`): the phone's page in a WKWebView, the voice
  call's audio native (WebRTC under CallKit), so a call goes on with the phone locked or another app in front.
  Free Apple ID signing (7 days): `ios/install.sh` builds, signs and installs; `--daily` re-signs on its own.
- A schedule's folder runs take the session's settings and can close themselves: `orbit-agent schedule add WHEN TEXT
  --folder DIR --model sonnet --effort low --mode bypassPermissions [--harness H] [--group G] --close` (a new session
  each run, closed once its request completed: out of the Groups, in the history and stats; a failed run stays open).
  The status bar's Codex usage is the account's (`codex app-server`), not this machine's last turn.
- **Dictation** (`services/dictate.py`, `web/src/dictate.js`): the 🎤 of every input that sends to an agent (the main
  one, Ask boxes, follow-ups), on the Mac and the phone, or its key held in the editor in front (right ⌥ alone by default; ⌥Space, ⌃⌥⇧ … in Settings). `POST /api/dictate`
  transcribes the recording with OpenAI gpt-transcribe and the session's terms as keywords, then gpt-6-luna applies
  the speaker's corrections and drops fillers (Settings → Voice → Dictation: raw · light · rewrite, `live_dictate`);
  the text goes in at the cursor as two undo steps (⌘Z: as said). Nothing is sent. While it is written a bar runs
  ("Thinking…"). The dictation key and the voice call's are settings (`key_dictate`, `key_voice`: Settings → Voice →
  Keys, a click takes the next key pressed; one another shortcut has is refused).

- **Each machine is a section of the Groups panel**, with its own groups as they are there and kept in step both
  ways: another machine's groups come as `NAME~GID` (federation.py), a group made, renamed, nested, restyled or deleted
  in its section is so on that machine (`/api/groups/NAME~GID/…`, `POST /api/groups` with `machine`), and a change
  there comes back as its `groups` event. A session moves among its machine's groups only (Move to, drag); a new one
  in another machine's group is made there, in it. Before, every other machine's session sat in this server's first
  group (or where it was put: `remote-placement.json`, no longer read).
- A machine's name is anything (letters of any case, spaces, any script): what the page shows (`label`), renamed in
  Settings → Machines; its key (ids, `/@KEY/` paths, `orbit-agent` KEY/…) is made from it (`Betsy's Mac` →
  `betsy-s-mac`), else from its URL's host.
- A machine can be turned off in Settings → Machines (kept: its address and token; not reached, its section gone)
  instead of only removed (`POST /api/remotes/KEY/update {enabled, label}`).

- **Plugins are removed** (the plugin API entries below are history): an integration is a change to Orbit's code.
  Gone: `orbit/plugins.py`, `services/plugin_{services,items,views}.py`, `drivers/protocol.py` (Harness Protocol
  agents: only plugins declared them), `/api/plugins/…`, `/api/plugin-ui`, `/api/palette`, `/api/people`,
  `/api/calendar/related`, `orbit plugin …`, `orbit-agent p`, Settings → Plugins, a plugin's left tabs, main and
  side tabs, status items, ⌘O sources, the Calendar's plugin related items and photos (initials stay), the phone's
  plugin views, `examples/`, and `API_VERSION`. A chat bridge or a webhook still sends requests through the HTTP API
  with an origin ("via …" on the card); the Group home's source for them is "Elsewhere". About 10,000 lines less.

- HTTPS by Tailscale works in the Mac app: the macOS Tailscale app's binary is its CLI only when SHLVL is set, and a
  server Orbit.app started (launchd) has none, so every `tailscale … --json` printed "The Tailscale GUI failed to
  start" with exit 0, read as an empty answer: "HTTPS certificates are off for this tailnet" and a switch that did
  nothing. Tailscale is called with SHLVL (1 when unset), and an answer with no JSON is an error in its own words.
- Formulas are KaTeX's own again: the Calendar's meeting panel named its rules .mopen / .mrel, KaTeX's names for an
  opening delimiter and a relation, so every ( and = of a formula was a grey flex box 138 px in (answers, notes, views).
  The Calendar's are .cal-open / .cal-rel now; the phone's .inner rules (KaTeX's \\rlap) take only a page's own.
- The editors' ⌃P (↑) keeps the column in the Mac app, Safari and the iPad: CodeMirror 6.36 put it at the line's end
  there (WebKit's caretPositionFromPoint), so a region grown with ⌃Space ⌃P went wrong too. @codemirror/view 6.44.2,
  @codemirror/state 6.7.6 (web/cm; also Safari 26's stale selection fragments and scroll on focus).
- One keyboard in a site beside too: in the Mac app a site in a side tab (another origin) moves as everywhere in Orbit,
  ⌃N ⌃P ⌃F ⌃B, ⌃V ⌥V, ⌥⇧, ⌥⇧. (the page or its own scrolling box; in its text fields they stay the field's), and
  Orbit's ⌘ keys reach Orbit. web/src/framekeys.js is the one copy: the app puts it in every frame, the server in an
  agent's page (orbit-agent show), the page takes only its keys.
- A tablet with no keyboard reaches what the keys do. Commands (⌘⇧P on the Mac; on a touch screen the title bar's
  Commands button, beside Open for ⌘O): every action by name, from the shortcut table itself (so a new key joins it),
  the last used first, each with its key; a tap runs it (web/src/palette.js). On a touch screen also: the left
  panel's filter is a text field; an answer has a ⋯ (copy, quote into the input or to another session, the journal,
  pin); a selection gets a bar under it (Quote, Quote to…, Journal, Copy); an empty input a history button (↑); a
  long press on Send offers Send, Steer and Send to another session; a file's head undo, redo, find, outdent,
  indent and its menu; the shell's head Esc, Tab, ⌃C, ⌃D, ⌃R, ⌃L and the arrows; in the installed app a swipe in
  from the left edge opens the left panel, from the right the side panel put away. The Mac shows none of it.
- The Mac app's keys work while a site in a side tab has the keyboard (another origin: its keys never reached Orbit's
  page): a Go menu holds ⌘⇧O (back to the main panel), ⌘\, ⌘W, ⌘⇧[ ⌘⇧], ⌥⇧[ ⌥⇧], ⌘K, ⌘J, and File ⌘N, ⌘O, ⌘⌃O, as
  accelerators. WKWebView gives the menu only a key no page took, so elsewhere the page runs them as before.
- In the Mac app a site beside or as a tab is a webview of its own (app/src/browser.rs, web/src/nativeweb.js), laid
  by the app over the page's place for it: any site shows, Google's and sign-in pages too (a frame shows only sites
  that allow being framed), signed in as the app's store has it. Its bar has Back, Forward, Reload and says the page's
  title; it hides while a menu or a dialog is over it. In a browser and on the iPad a site stays a frame.
  Orbit's keys work in it as in a frame beside (framekeys.js in it, back through the app): ⌘W closes its side tab or
  main tab, ⌘⇧[ ] and ⌥⇧[ ] go to the next tab, ⌘⇧O back to the main panel; focusing it gives it the keyboard. (The
  app finds its windows by their own webview: Tauri's list leaves out a window that holds one more, so ⌘W went to
  another window.)
- A site's webview in the Mac app sends Safari's user agent (this Mac's Safari version): Google's sign-in refuses what
  looks like an app's embedded webview.
- A site's zoom in the Mac app is its own, kept per host: ⌘− ⌘= ⌘0 in it, or the % on its bar (50%–200%), times the
  page's zoom. A site shows at 100% as in Safari; Drive in a narrow side panel may want 80%.
- A site or a PDF with the keyboard takes a browser's keys: ⌘R reloads it (a PDF where it was, its page and zoom),
  ⌘= ⌘− zoom it, ⌘0 resets (a PDF: the page's width); the keyboard stays in it. Elsewhere ⌘R, ⌘− ⌘= stay Orbit's.
- ⌘L with a selection in a site quotes it with the page's title and address ("Title — https://…"), as in a file or a
  PDF: a site beside into the main input, a site as a main tab into the session beside it.
- A site's address on its bar is editable, as in a browser: ⌘L (nothing selected in it) goes there, ⏎ loads what was
  typed (a bare host: https; words: a Google search) and gives the site the keyboard, Esc puts the address back.
- Orbit's keys are the same in a site as elsewhere: the panels' (⌃⌥H ⌃⌥L ⌃⌥K ⌃⌥J move an edge, ⌘T, ⌘⇧I, ⌃X 1), moving
  tabs, the views, a voice call's. In the Mac app they work while the site still loads too: a key its page did not take
  reaches the app's menu, which asks the window whether a site has the keyboard (its first responder) and gives the key
  to the page as from the site (the Go menu holds ⌘L ⌘R ⌘= ⌘− ⌘0 for that).
- A dialog is modal: its keys are its own wherever the keyboard was (a site's webview in the Mac app gives it back, a
  key the app's menu took goes to it: ⌘⇧[ ] switch the Open window's tabs, not the main tabs), and a click outside a
  dialog closes it as Cancel (the Open window and Settings already did).
- PDFs are drawn by PDF.js (web/vendor/pdfjs, Apache-2.0; web/src/pdfview.js) in Orbit's own page: a PDF file, and
  a PDF on the web beside or as a tab (an arXiv paper, a .pdf link: through the server, GET /api/webpdf, only a PDF,
  never sniffed; GET /api/webkind says what an address serves). Its text is selectable: ⌘L / ❝ Quote quote it with
  its page ("paper.pdf p.3"; from beside, into the main input), ⌘F finds in it; a bar says the page and sets the
  zoom. Before, the browser's viewer drew it: its text out of reach, and blank in a sandboxed frame (no plugins).
- The input's footer says the effort too ("effort: default" where the harness takes one), and a click on it offers
  Model and Effort (each a submenu, the current one marked); before, a click offered the model only.
- A command an agent runs in the background shows above the input as a subagent does: shell · what it does · its
  output's last line · elapsed; a click opens its output's end (GET /api/sessions/<id>/bgout). The session's mark says
  it is at work, closing it warns; the session's `bg_commands` counts them. Claude Code: a Bash call run in the
  background (or moved there when its time ran out), ended by its task notification or a TaskStop. Codex: a command
  in a terminal of its own that the model polls or that outlives its turn, ended when its process exits (its output
  kept from the app-server's deltas). agy waits for its commands within the turn and OpenCode has no background
  commands (a `&` in the shell, which it does not follow): nothing runs on there to show.
- Every folder field (New session, Add a folder to Places, a schedule's) has a folder button: the system's folder
  picker (POST /api/choose-folder: macOS's, on the server's Mac, so shown where the page is on it: the app, or a
  browser there). Add a folder to Places completes as typed, another machine's folders too (/@NAME/…).
- ⌘O → All Files searches every open session's folder and your Places, no longer the whole home (on a server with a
  large home that cost seconds a query, and the walk was cut short anyway); the home is searched when it is itself a
  session's folder or a place. Places (Files → Add a folder…) are the server's now, the same on every screen (a page's
  earlier ones move there once); another machine's (/@NAME/…) are searched there. A folder's listing is kept and
  refreshed beside, and listed ahead when ⌘O opens, so a query does not wait for a large folder. GET/POST /api/places.
- ⌘L quotes the selection (in a code or Markdown file, an answer, a side tab: as the ❝ Quote button does, so a file's
  goes to the session beside it); with nothing selected it still scrolls to the latest answer.
- A URL or a path typed in ⌘O or ⌘⌃O opens as a main tab or beside (⌘⌃O: beside first); a site also in the browser.
  A site as a main tab (web/src/webtab.js) has a side tab's bar (Reload, Copy link, Open beside, Open in browser) and
  keeps its page while the tab is open; a site beside can move to a main tab. A path is absolute, ~/…, ./… ../… (from
  the session's folder) or a file:// URL, with :line if wanted; a folder shows in the Files panel. The field says so
  ("Filter, or type a URL or path to open"). The tab strip's + : a click starts a session (⌘N), a right-click (a long press on a tablet) offers
  that or Open a URL or path… (⌘O).
- Themes (Settings → Appearance → Theme): Default, or a cat's, named after your cat once you give its name there
  (per device, like the rest of Appearance). Its colours are a golden cat's (a near-white page, its fur's orange where
  the eye should go, rounder corners and the rounded system font), always light; the logo is the cat's face, and a cat
  lies on the input: it sleeps (eyes shut, z), half wakes, looks about, sleeps again; it wakes under the pointer and
  purrs when patted (a click). Dragged, it is picked up by the scruff (dangling, swinging with the pull, >< when swung
  fast) and lands where it is let go, anywhere in the window, or on the input again let go near it.
  web/styles/themes.css, web/src/cat.js.
- Orbit on an iPad: the whole page, installable (Settings → Machines → HTTPS → iPad…: a QR code; Add to Home Screen
  opens it full screen, logged in, its own manifest at /manifest.webmanifest), and made for touch where the pointer
  is a finger (web/src/touch.js, web/styles/touch.css; a Mac runs none of it): a long press is the right-click's
  menu, held then moved a drag (tabs and rows reorder), a double tap a double-click, the splitters and a widget's
  header drag at once; 40 px rows and bigger buttons, what a hover would reveal always shown, 16 px text fields (no
  zoom on focus); the input stays above the on-screen keyboard; upright the left panel floats over the work. A
  tablet is no longer sent to the phone's app (only a screen 600 px wide or less is).
  Two fingers pinching set Orbit's own zoom (as ⌘+ ⌘-), not the system's magnifying, which made the page jump.
- A session's state sits on its agent's icon: a dot at its top-left corner only when it calls for a look (working,
  needs you, failed, paused, a new answer not seen yet), a stopped agent's icon greyed; no separate ✓ column. The
  same in the left panel, tabs, side tabs, a group's home, ⌘O and @@. In the left panel what a group holds
  (sessions, file tabs, subgroups) sits one step in from it.
- The phone shows the same: a session's state on its agent's icon (rows and the Working now chips), and a group's
  page starts with This week (two numbers to a row) and Activity. The statistics' styles are web/styles/stats.css,
  shared by both pages.
- Several windows: ⌘⇧N (Window → New Window) opens another on the group in front; ⌘` (macOS's own key) goes
  from one to the next, ⌘⇧W closes the one in front. Each window looks at a group of its own (and keeps it across a reload and a relaunch: the app
  reopens the windows open at quit); the tab lists are the server's, shared, as on two machines. A browser gets the
  same with a tab opened by ⌘⇧N (`?win=`). **Changed keys:** the left panel is ⌘1 (was ⌘`); ⌘2…⌘9 no longer
  switch groups (the group chip, ⌘O, the left panel do). The Mac app needs rebuilding (`app/build-app.sh`).
- A group's home starts with its statistics: This week (requests and agent time against the week before, how many
  finished, the median request, sessions working now, who asked: you, voice, other agents, schedules, plugins), Activity
  (12 weeks of days, coloured by requests) and Agent time (14 days, by session). From the requests of the group's
  sessions, subgroups', closed and other machines' too (`GET /api/groups/<id>/stats`); a hover says the numbers. A
  home arranged before gets them once, on top.
  It also lists who works with whom: the group's busiest agent-to-agent pairs of the last 30 days ("assistant → IDE Dev
  ×8"), each a link to the session. `orbit-agent send` and `steer` now record the sending session with the request
  (origin `{kind: agent, from}`), beside the text's `(from session …)` prefix the agent reads.
- `@` in the input reaches files outside the session's folder: `@../`, `@~/` and `@/` browse folders (a remote
  session's are that machine's), typing filters, a folder picked goes on into it; `../` is offered at a bare `@`.
- New session in a folder that does not exist yet makes it (also on another machine); a file there is refused.
  `orbit-agent new` still refuses a missing folder (an agent's typo makes nothing).
- A session's agent shapes the voice of a call with it: `orbit-agent voice instruct FILE` (how the voice runs the call:
  a quiz, an interview; kept with the session, else the folder's `.orbit/voice.md`; appended into a running call),
  `voice context FILE` (silent material for the running call, each part with a one-line reminder of the rules),
  `voice ack on|off|default`. Orbit's delegation and grounding rules stay above them: the session's instructions can
  make the voice hand over more, never less. Across machines too; call logs record the context window's fill.
  `voice say "…"` has the voice speak the agent's words (that request then gets no spoken result), `voice transcript
  [--follow]` reads the call as it runs (mirrored to the session's machine when another holds the call), and
  `orbit-agent send --silent` sends a request a call with that session does not hear of. Across machines the machine
  holding the call confirms each op (`say` / `context` with no call exit non-zero), and `voice show` sees a call held
  elsewhere. The voice's state updates wait while it speaks (one spoken into a question came out garbled).
- A voice call ends when you say so ("挂断", "关掉", "关闭实时语音", "hang up"): the voice says goodbye and Orbit hangs
  up (GPT Live cannot end a call itself). The session's agent can end it too, `orbit-agent hangup`, also when another
  machine holds the call.
- `orbit-agent show` (and any side tab opened from the server) shows again in a session whose side tabs had all been
  closed: its state was dropped then and its revision began again at 1, which a page that had seen more took for stale
  until it reloaded. The revision now only grows.
- The README says what Orbit is and does, with pictures, and how to start; the detailed reference moved to
  docs/guide.md. The pictures come from a demo (docs/make_screenshots.py: a throwaway home, the tests' fake agents).
- Paths under the server's home show as ~ wherever the home is (Linux's /home/… too): the page is told it.
- A voice request waits for you to finish: GPT Live hands a task over at a 200 ms pause (a quarter of real requests
  were cut mid-sentence, the rest becoming a second request); Orbit now sends it once no words came for 1.5 s (Settings → Voice
  → End of what you say: 0.8–4 s; at most 8 s), with everything said until then, and a hand-over made meanwhile joins it. A request's status is never told
  after its result.
- No ★ Favorites view (another group's session beside the one in front is a side tab): ⌘1…⌘9 are the groups in
  left-panel order, ⌘W closes a session everywhere, ⌘⌃P and the session's star are gone, the phone lists the groups
  only. The view's file tabs (Calendar, Schedules, …) go to the first group once; "Favorites" is a name a group may have.
- ⌃D in the Files and Notes panels sends the row (or the Files selection) to the Trash, asked first, as it closes or
  deletes a row in the Groups panel.
- A file pasted or dropped into a Markdown document (an image or any attachment) goes into the attachments/ folder
  beside the document, here and in the vault alike (the vault's Obsidian attachmentFolderPath when it sets one), not
  the vault's top attachments/ nor assets/. A wiki link to an image opens it: it no longer makes a "x.png.md" note.
- The week note starts empty (no heading a day: today's comes with its first entry). Its title is its name ("Week of
  2026-11-23", in Obsidian's date folder too), shown above the text and apart from it (⌘A in the text never takes it);
  edited, the file is renamed and ⌘⇧D still opens it (the vault's .orbit-journal.json keeps each week's note). This
  week's note of the old kind (named by the date, a "# Week of" heading) is renamed so, its heading dropped, links kept.
- ⌘R lists the folders opened from ⌘O (Files & Folders); chosen, the Files panel on it again.
- ⌘O Files is Files & Folders: the session folders' folders are found too; one chosen shows in the Files panel, open,
  the keyboard on it.
- The Files and Notes panels filtered stay a tree: the matches under their folders (each folder on the way open, a
  folder matched by its name too), the matched text bold, the cursor on the best match (its very name first).
- A file clicked in the Files panel shows beside, as a preview (italic) the next click replaces; the session or file
  in front and the keyboard stay where they were (interaction.md principle 9: keep the user's focus). A double-click on
  the side tab or an edit in it keeps it; a double-click on the row opens the file in the main pane, the keyboard in its
  editor. Side tabs wear their main tab's marks (a session's status and agent, a file's type) and have a menu (open as
  a main tab, keep open, copy path or link, reload, close the others).
- ⌘O Sessions and ⌘R list the groups first (and a matching group above every session and file): chosen, the group in
  front on the tab it was left on. ⌘R names each tab's group.
- One mark per thing wherever it is listed: a group's (its icon, else a folder in its colour; a subgroup takes its
  parent's) in the title bar, the Groups panel, the group menu, ⌘O and ⌘R; a session's status and agent, a file's type
  in tabs, side tabs, the panels and the finders.
- A session of this machine opened beside another machine's session shows (its id and files were taken for that
  machine's on the way back: "no such session").
- The conversation and the left panel no longer jump while scrolled: earlier cards come in once the scrolling stops;
  the Files tree keeps its place through redraws and answers a click that a redraw used to swallow.
- A click in the left panel opens the row and the keyboard stays in the panel (↑↓, ⏎, ⌥W… go on there; Esc goes to
  the main pane); a double-click goes into what it opened (the session's input, the file's editor; a file pinned). The
  double-click is told by the press's click count: the first click redraws the rows, and the browser's dblclick never
  came (Files' double-click to pin did not work either).
- Fork to… (a session's menu) opens the New session dialog as a fork: machine, folder, harness, model, effort, mode,
  group, from the session's. The same machine and folder: the fork as before (another harness: a hand-over). Another
  machine or folder: a hand-over there (orbit/desk/forkto.py): this server writes the session's latest 60 turns to a
  file on that machine (`<state>/handover/` here, `/tmp/orbit-handover-*.md` on another), starts the new session there
  and its first request reads the file, checks the working tree, reports and waits. Works from another machine's
  session too.
- The Files panel is a file manager, on this Mac and across machines: multi-select (⌘-click, ⇧-click, ⇧↑ ⇧↓; Esc
  clears; copy, cut, drag and ⌘⌫ Move to Trash take the whole selection; a file opens on the click, so a drag opens
  nothing and a real mouse drag starts); ⌥W copy · ⌃W cut · ⌃Y paste into the cursor's
  folder (⌘C ⌘X ⌘V too; menus: Copy, Cut, Paste here); drag a file or folder onto a folder (its machine: a move;
  another machine: a copy; ⌥: a copy), a closed folder held under the drag opens, the panel scrolls at its edges.
  With Finder through the Mac's clipboard: copied here, Finder pastes it (another machine's files fetched to
  `~/Library/Caches/Orbit/clipboard` first; Finder takes a cut as a copy); copied in Finder, ⌃Y pastes it into a
  local or remote folder; files dragged in from Finder land in that folder. `POST /api/files/transfer {src, dir,
  move}`: one machine moves or copies; two: a tar from one (`GET /api/files/pack`) into the other (`POST
  /api/files/unpack`, safe paths only), the original to its Trash once the copy is in place; a copy on a taken name
  gets " copy", a move refuses. `POST /api/files/put` (one dropped file), `GET/POST /api/clipboard/files` (this Mac's
  page only). The tree also lists empty folders (`/api/tree` → `dirs`).
- A folder's menu in the Files tree: New file…, New folder…, New session here… (the New session dialog with that
  folder, and its machine for another machine's folder), Open in Terminal (iTerm, else Terminal; this machine's
  folders), Copy relative path, besides Refresh, Copy path, Open in Finder, Rename, Delete.
- ⌃G is Esc everywhere (Emacs keyboard-quit): it closes a menu, a dialog, ⌘O, the find bar, the image viewer, clears
  the Files selection (Esc and ⌃G clear it first, then leave the panel), leaves the panel; the editors (code,
  Markdown, the composer) keep their own ⌃G (drop the selection or the mark) and the terminal its shell's, unless a
  menu, a dialog or the image viewer is open.
- Emacs motion keys everywhere: ⌃F ⌃B ⌃P ⌃N are → ← ↑ ↓ (⇧ too) in every list, tree, menu, picker and view (the
  left panel folds with ⌃B / ⌃F, Schedules, ⌘O, menus and their submenus, dialogs' lists). Where text is edited they
  stay the editor's own: a one-line field's ⌃F ⌃B move its caret, the code and Markdown editors and the composer bind
  all four, a text area and the terminal keep theirs; the empty composer's ⌃P is its ↑ (earlier requests).
- A session's tab shows its agent's mark after the status (Claude, Codex, agy, OpenCode, a plugin harness's icon), as
  the Groups panel does; the tooltip names the harness.
- Fork into another harness (a session's menu → Fork to, `orbit-agent fork [SESSION] --harness opencode [--model M]`),
  e.g. when Claude Code is out of quota: a hand-over, not a copy. The new session (NAME (OpenCode), same folder and
  group, the mode when the harness has it) starts empty, with no harness fork, and its first request, sent at once,
  points at the source's turns in Orbit's own record (`orbit-agent history ID`, also for a closed session; Claude
  Code's transcript path too, for tool details), asks it to check the working tree, report and wait for the user.
- Notifications on the phone's lock screen (Web Push), sent by Orbit's server itself: Misc → Notifications turns them
  on (a tap: the browser asks, the app subscribes with the server's VAPID key; iPhone: Orbit on the Home Screen from
  its HTTPS address), Send a test, Remind me, the last sends with the push service's answer, Turn off. A tap on a
  notification opens its session: on an HTTPS server the message is Declarative Web Push (`{"web_push": 8030,
  "notification": {title, body, navigate}}`, navigate `/m/?session=<id>`), which iOS 18.4+ opens by itself (it does
  not give a Home Screen app's service worker the tap); elsewhere the service worker shows it and opens the session
  (a cache entry the page takes when it shows, or a message). The phone looks for a new version each time it comes
  to the front (iOS resumes it without loading it again), and its service worker reports to the push log (took over,
  a push came, a tap came, with its version). Two senders: a reminder (a
  schedule with `notify`: `orbit-agent remind WHEN TEXT`, once or repeating; the server sends it, no agent wakes) and
  an agent (`orbit-agent notify TITLE BODY`, pointing at its session). Each reminder's due time reaches a device once,
  also when it fires again after a restart (a key per due time and device, `<state>/push/sent.json`); `--key` does
  the same for an agent's retry. Only push services' hosts are sent to (Apple, Google, Mozilla, Windows; https, no
  redirects); a device that unsubscribed (404 / 410) is forgotten. RFC 8291 / 8292 in the standard library
  (orbit/services/webpush.py: P-256, ECDSA with RFC 6979, AES-128-GCM), checked against the RFCs' vectors.
  `GET/POST /api/push`, `/api/push/subscribe`, `/unsubscribe`, `/send`, behind the pairing token like every `/api`.
  Ordinary schedules wake their agent as before.
- Schedules as cards: the active jobs first (soonest next), "Paused and finished"
  and "Archived" folded until opened (remembered). A card: name, state pill, labelled actions (Run now / Check
  now · Pause / Resume · Edit · Journal · Remove); a grid of When, Wakes, Next, Runs, the phone, Ends, Id (a watch:
  its check, last check, result, seen); the last run; Task and journal folded (the journal read when unfolded, not
  redrawn under the reader). Removing a job archives it (its journal stays; `GET /api/schedules` → `archived`,
  `GET /api/schedules/ID/journal`). Keys as before; a fold's head takes ⏎ / Space.
  The phone's Misc → Schedules the same: active cards first, the two folds, each card with its switch, grid, last
  run and Task and journal.
- Notifications from another machine's agents: a server with no phone of its own (`orbit-agent notify` /
  `remind` there) forwards to the one the phone subscribed to (`orbit push-relay upstream URL TOKEN` there; `orbit
  push-relay add NAME` here makes the token). The relay token opens `POST /api/push/relay` and nothing else (kept as
  a hash); the session is named `NAME~ID` there, a key once per machine.
- Schedules wake another machine's session (`NAME~ID`, through its server, a client id per due time so a re-fired
  run sends once); `done_notify` {title, body, fail_if} pushes to the phone when that run ends, or says it did not
  (failed, stopped, the answer's first line has fail_if, gone, 6 h with no end); a waiting run is followed again
  after a restart. `expires`: no run after a date. A remote session gets no journal (the path is this machine's).
- The user's own words to another session: `orbit-agent relay SESSION WORDS` (when the user asks an agent to pass
  something on, e.g. by voice). The receiver gets the words alone (no "(from session …)"); its card says they are the
  user's, via that session (`origin.kind: "user-relay"`, with what proves it; `orbit-agent read` shows it). Orbit
  checks the words are the user's, word for word: said in a voice call to the relaying session (the transcript this
  server got from GPT Live, kept per request: no API writes it) or typed in it by the user (as trusted as any typed
  message); anything else is refused (403), an agent's mail and cards with an origin included. Only the relay route
  writes that origin: the generic `origin` of send / steer never carries a kind. Across machines the server holding
  the proof checks (`POST /api/relay/forward`, with the token; not open to the machine's own processes). The same
  words, source and proof deliver once (a retry is a duplicate). The trust boundary (orbit/desk/relay.py): one
  user's processes share Orbit's API and files, so this keeps an agent's wording from passing as the user's through
  Orbit's API and tools, not a hostile program of the same user.
- Orbit's input: ⌘⌥⏎ (or the send button's right-click) sends what is typed to another session, as typed, without
  leaving this tab (your message there; its card says it came from your input here).
- The phone's Side view shows a website as the Mac does: its own origin in the frame (its storage, its sign-in; no
  referrer), a bar with Open in Safari; an http site on an https Orbit (which no page can frame) says so instead of
  showing blank. Fixed: the phone added its token to a website's address (`withToken` now only marks this server's
  own `/…` addresses).
- The phone shows OpenAI's use too, as the Mac's status bar: Misc → Usage's row ("OpenAI $4.20 left", or this
  month's cost) and its page (the balance with its bar and the talking time it buys, this month's cost, calls and
  talking time), from `/api/live/usage`.
- Fixed: the script guard's false "a page script did not load (an error)": a picture (or stylesheet, video) that
  failed while the page loaded, and errors with no file that are no SyntaxError ("Script error.", a ResizeObserver
  loop), counted as a failed script.
- ⌘O → Files has every project: the files of every open session's folder (this machine's and the connected
  ones'), the current one's first (with its git status); each says its project ("orbit/web/src"), whose name is
  matched too. All Files is that and the homes. In every fuzzy filter a space only parts the words ("orbit readme").
- ⌘⇧O comes back from an agent's page beside: the page runs in its own origin, so Orbit never saw the keys pressed
  in it. Its server now puts a small script in it that passes Orbit's own keys (⌘⇧O, ⌘W, ⌥⇧[ ], ⌘\, ⌘1…9, ⌘O, ⌘K…)
  to Orbit, which takes only those, only from a web side tab; the page's own keys stay its own. A website beside
  (another origin, nothing can be put in it) still needs a click back.
- Follow keeps a side tab's file when the keyboard goes from it to the left panel (it passes the main page on the
  way: only the keyboard landing in the main pane makes the main tab followed again); the panel's tab clicked again
  keeps its cursor, and a tab chosen reveals the file where the keyboard is (a side tab's too).
- Follow follows the keyboard: with a side tab focused, the Files panel shows its file (in its own folder, which
  becomes the current root) or its session's folder, and the Groups panel its session; back in the main pane, the
  main tab's again. A file revealed in a folder still being listed gets the cursor once the listing comes.
- ⌘O has an All Files tab (after Files): file names everywhere, not only this workspace: every open session's
  folder and the home, on this machine (Spotlight on a Mac, else a bounded walk) and on each connected machine (their
  paths `/@NAME/…`); every word must be in the path, the file's own name first. A hit opens here, or beside from
  ⌘⌃O (`GET /api/findfiles`, `orbit/workspace/findfiles.py`). A finder tab that fails says so in its list, not
  "Nothing found".
- Fixed: a card whose id holds a dot (356.501) broke the working cards' clock (an unescaped selector), and the
  script guard took that run-time error for live.js failing to load: it now counts only script errors (not a
  DOMException) once the page is up.
- The Files panel has several roots: the folders of the group's sessions (the current one first, open), the other
  groups' folders under a fold, then Places: this Mac's home, each connected machine's, and folders added with "Go to
  a folder…" (removed from their menu). A session folder lists its tree at once (its git status, its branch on its
  row); a place lists a folder at a time. Which roots are open is kept; typing filters the open session folders'
  files together (each hit says its root). Follow opens the current root at the file in front. ← → fold, unfold, go up
  a level, as in any tree.
- A website in the side panel: `orbit-agent show URL` puts it beside the conversation (`--browser`: the browser, as
  before), and a web address typed in ⌘O / ⌘⌃O offers "Open beside" (or in the browser). Its bar: the host, Reload,
  Copy link, Open in browser; a site that refuses to be framed (most sign-in pages, GitHub, Google) shows blank, which
  a page cannot detect, so the bar is always there. A site keeps its own origin in the frame (its cookies, its
  sign-in; no referrer); an agent's own page keeps the strict sandbox. A web side tab's address is an agent's page or
  http(s), never `javascript:` / `file:` (the server refuses others). From an https Orbit, an http site opens only in
  the browser (the bar says so).
- File and view tabs move to another group too, like sessions: a drag in the Groups panel (under the other group's
  head, or among its rows), or the tab's menu → Move to (the tab row, the panel). Its side tabs go with it.
- ⌘O has a Notes tab (after Files): every note by its title and folder, filtered as you type; for 2+ characters the
  notes whose text has it come below ("Search in Notes", with the line). ⌘O in a note starts there; ⌘⇧F still opens
  History.
- Quote from a file or note goes to the session beside it: with a session open in the side panel, the quote
  (`path:line`) goes to the end of its input and the side panel gets the keyboard; with none, a menu of sessions, and
  the chosen one opens beside with the quote in its input (⌘E → "Quote beside: …" / "Quote into a session beside").
- The image viewer zooms: fit first; a pinch zooms around the pointer (ctrl + wheel; WebKit's gesture events, counted
  once), `+` `−` `0`; two fingers or a drag pan while zoomed; a double-click toggles fit / 2.5×; a click on the dark
  area closes (zoomed or not), on the zoomed picture it does not; Esc always closes, before any view's own keys. One
  transform, painted once a frame, no transition. A picture in any view opens in it; in the app, `window.open` of a
  picture's address does too (`web/src/lightbox.js`).
- Req room #31. Agents that outlive the server (pairs with `Driver.end()`): two optional driver classmethods,
  `link_alive(link)` (at the server's start a session whose agent still runs is followed at once, its driver started
  with resume: no new agent; a stopped one stays stopped) and `end_link(link)` (closing a session Orbit has no driver
  for still ends its agent); `link` is the conversation id linked, else the session's id (harness-protocol.md; not
  named `alive`, which is the instance's process). A page script that fails to load (not fetched, or dead at its top
  level: a duplicate top-level `const` drops a whole file) now says so on the page, the Mac's and the phone's: one
  notice per script (`web/src/scriptguard.js`, loaded first). File links in notes open: relative to the note's
  folder, `~/…`, absolute or `file://`; a text file in Orbit, anything else in its default app (a PDF in Preview), a
  folder in the Finder; a link's right-click menu: Open · Open in Orbit · Reveal in Finder · Copy path (a web link:
  Open link · Copy link). `test_harnesses` no longer hard-codes the harnesses (a build may register its own).
- A home page's cards: each its own icon (before its title), colour (tints the card) and background picture (under a
  wash, so the text stays readable), and its own title: the card's ⋯ → "Icon and background…" / "Rename…" (`icon`,
  `color`, `bg`, `title` on a widget); the phone draws them too. Cards resize with the mouse: the right edge sets the
  width (snapped to a third, a half, two thirds, the row; the width shows while dragging), the bottom edge the height
  (what it shows scrolls inside; `h`), the corner both; a double-click on the bottom edge, or ⋯ → "Height: as tall as
  what it shows", gives back the natural height.
- Voice calls from an Apple Watch, the server side (builddoc/gpt-live.md §12): `POST /api/live/watch/start`, PCM
  uploads (`…/up`, kept-alive), a framed down stream of the voice's audio and the call's events (`…/down`), `…/stop`;
  plain HTTP with the phone's token. The server holds the GPT Live session over its WebSocket transport; delegations,
  results and the note card work as in a page's call (no standby on that transport). The watchOS app comes next.
- The page is tested in real browsers: `tests/test_ui_smoke.py` (Chromium and WebKit, skipped without Playwright:
  `uv run --with playwright python -m unittest discover -s tests -p test_ui_smoke.py`) checks a group's home after a
  reload, ⌘- back across groups, the icon search, dragging a home widget, Space folding a group, the phone's tint.
  It found a bug: a home widget being dragged was let go of when the page redrew under it (an agent of the group
  working); the home now waits for the drag, as the tabs and the left panel do.
- The Groups panel: Space folds / unfolds the group (on a row in it: its group folds, the cursor on it).
- The phone: a session of a coloured group wears its tint at the top of the conversation, as on the Mac.
- A group's icon is picked from all of Unicode's emoji (about 1,600, loaded when the picker opens): a search box
  (English names and common Chinese words: 火箭, 股票, 猫, 工具…; Enter takes the first match), category chips,
  a Suggested row of the usual project icons; any short text or a picture still works.
- A group's home page, its first tab (the group pill; a click on the group in the left panel; its ⌘ digit pressed
  again): widgets on a grid of sixths: its sessions as cards (state, last answer), its subgroups (a click goes in), its
  files and views, the schedules that wake its sessions, what happened lately, what was pinned, and Markdown notes of
  your own (files in the vault, `Groups/<path>/…`; Edit or ⏎ writes in place, Esc is done; their checkboxes tick on the
  page; templates: About, Next steps, Decisions). A widget is dragged by its head, takes a third / a half / two thirds
  / the row, hides. A group's look: an icon (an emoji or a picture), a colour (the pill, its row in the panel, the
  head's tint, a subgroup card's edge) and a cover picture over its home, never under what is read
  (`POST /api/groups/<id>/style`, `…/home {widgets}`). Pins: an answer's menu (right-click) has "Pin to <group>'s
  home"; agents run `orbit-agent pin TEXT|-|--file F [--group G]` (their [orbit] line says: decisions, conclusions,
  key facts, never progress); kept newest first in the group's `Pins.md` (`…/pin`, `…/unpin`). The phone: a group's
  name opens its home, one column, notes and pins included.
- ⌘⇧[ ⌘⇧] go through the group's home too (first, as on screen).
- Every tab of a coloured group (its sessions, files, views) wears a light tint of its colour at the top of the page
  (10%, fading out within 110px, so muted text keeps its contrast; over the page: clicks and selection go through it).
  Appearance → Group colour on every tab turns it off (the home, the pill and the panel row keep their colour).
- Dragging (tabs, the left panel, a home page's widgets) selects no text on the way: a press that may become a drag
  starts no selection, and the page cannot select while one is dragged.
- Groups nest, like folders: a group holds sessions, file tabs and subgroups, 3 levels at most ("Work › Orbit ›
  Release"). The server keeps `parent` on a group (`POST /api/groups {name, parent}`, `…/<id>/nest {parent, after}`;
  `move` is among siblings); names are unique among siblings; deleting a group moves its sessions and subgroups up a
  level. The left panel draws the tree (a group's own rows, then its subgroups, each level indented); a folded group's
  count is its whole subtree's; ← goes up to the parent; Tab puts a group into the one above it, ⇧Tab takes it out a
  level; its menu has New subgroup…, Move into ▸. The tab row shows the chosen group's own tabs; the group pill, "Move
  to", the new-session dialog and toasts show the path. ⌘2…⌘9 are the top groups'. The phone: a subgroup is a row in
  its parent, opened as a page of its own. `orbit-agent groups` prints paths; `--group` takes a path.
- The Groups panel: ⌃D on a row closes its session or tab, or deletes its group, always asked first (a tab closed
  there reopens with ⌘⇧T); ⌘R renames the row: a group, a session, or a file tab's file. In the filter ⌃D still deletes
  a character, except at its end. ⌘⇧T reopens a file tab in its own group.
- Fixed ⌘- / ⌘= (back / forward through visited tabs) across groups: a file tab (a file, a note, the Calendar, a plugin
  view) is remembered with its group, so back returns to that group's tab instead of opening the file in the group in
  front; switching groups records the tab it lands on; closed tabs are skipped. 200 entries, a tab once.
- The ⌘J terminal looks like iTerm: the font, size, line and letter spacing (and thin strokes) of iTerm's default
  profile (Appearance → Terminal font: Like iTerm, the default, or the code font). The server finds that font's file
  by its PostScript name in the font folders and serves it (`GET /api/term-font`, `…/file/regular|bold`): WebKit, the
  app's engine, keeps fonts the user installed from pages. A variable font gives every weight from one file.
- ⌥D kills the word after the cursor and ⌥⌫ the word before it in the editors (the input, code, Markdown), as in
  Emacs: into the kill ring (⌃Y yanks it back), presses in a row make one kill. (⌥D used to type “∂”.)
- Extension points, so a customized build needs no core patches (request #29):
  - `Driver.end()`: closing a session calls it (default: `close()`); a server restart, a hand-off or a changed setting
    still calls `close()`. A driver whose agent outlives it (in a terminal multiplexer) ends the agent only on `end()`.
  - `$ORBIT_HOME`: Orbit's folder (default `~/.orbit`; state and data under it). The folder's old name is no longer
    moved on its own (the server, the app): `orbit migrate-home` does it; the server says so when it would apply.
  - `orbit-agent` and `orbit` without `$ORBIT_PORT` reach the server of their state folder (`$ORBIT_STATE_DIR`, else
    `$ORBIT_HOME`, else `~/.orbit`: its `server.json`, while that server holds `server.lock`), else 8770.
  - Settings → General → Fleet helpers / Fleet model (`fleet_harness`, `fleet_model`): the harness and model ⌘K
    asks, Prep and `orbit-agent ask` run (default Claude Code). Helpers of another harness are not reused.
  - `app/build-app.sh --name N --port P --state DIR [--home DIR]`: a second app (its own name, bundle id, port,
    folder; the settings in its Info.plist's LSEnvironment as `ORBIT_APP_*`, which win over a terminal's
    `ORBIT_PORT`). The app honours `$ORBIT_HOME`.
  - Settings → General → Week note template (`week_template`): a note whose text starts each new week note
    (`{days}` the Mon–Fri headings, `{monday}`, `{week}`).
- The Calendar (request #27): the cursor's meeting's note is a pane pinned under the list (the list scrolls, the
  pane stays; its top edge drags its height): read-only while you move, ⏎ edits it (autosaved), Esc back to the list.
  Where a note is made is a setting, `meeting_notes` (Settings → General): `{vault}/` or `{data}/`, then a path with
  `{date}` `{YYYY}` `{MM}` `{DD}` `{HH}` `{mm}` `{YYYYMM}` `{HHMM}` `{title}`; the server makes it
  (`POST /api/calendar/note`). A meeting's menu (⌘E, right-click) has **Quote to session ▸**: its title, time,
  organizer and note as a quote in that session's input. ⏎ and P no longer open the meeting in place.
- **Plugin API 2.1** (added): `[meeting]`, hooks on the Calendar's meetings: `related` (items shown when a meeting is
  opened: a link or a file; `POST /api/calendar/related`) and `prep` (context added to its Prep prompt)
  ([builddoc/plugins.md](builddoc/plugins.md) §5 Meetings).
- Fixed: a page load could fail with `pviewsReloaded is not defined` (plugins.js ran before pviews.js loaded).
- The left panel's background (light theme) is #f4f4f2, a quiet light grey, instead of #f5f4ef's warm paper.
- "Sessions" is "Groups" now (the left panel's tab on the Mac, the phone's first tab): a group holds its sessions and
  its other tabs. Under its sessions each group lists its file tabs (files, notes, plugin views, Schedules, Calendar),
  one quieter line each, in the tab row's order, icon and name under the sessions'; the filter finds them too. On the
  Mac a click opens it in that group, ⌘W or its menu closes it (on every screen); on the phone a tap opens it over the
  list (Back comes back), Calendar and Schedules with their data.
- The tab layout is the server's too (`orbit/desk/layout.py`): each group's file tabs (files, notes, plugin views,
  Schedules, Calendar), the tab row's order, and a file tab's side tabs; every page shows the same (`GET/POST
  /api/layout`, a `layout` event). A page writes it whole from the revision it had; one that is behind (409) puts
  what it added or closed since on top of the current one (a three-way merge) and writes again. Which tab a page
  shows, its scroll, a panel put away: the page's own. The tabs a page had move to the server the first time.
- A session's side panel is the server's, like its conversation (`orbit/desk/sides.py`): every screen shows the same
  tabs and the same one shown (the page, the phone, a page on another machine), and a change on one (open, pick, close,
  an agent's `orbit-agent show` or `open --side`) goes to all as a `side` event (`GET/POST /api/sessions/<id>/side`,
  `{"op": open|close|select|clear}`; `<state>/side.json`). Another machine's session's panel comes through this server
  (its paths as `/@name/…`, its agents' pages at `/api/remote-show/<name>/<id>`, sandboxed). Only the panel put away
  (⌘\, ⌃X 1 now puts it away) and its width are a screen's own; a file tab's side tabs stay the page's. The side tabs a
  page had for a session move to the server the first time it loads. The phone: a toggle in a session's title bar
  between the conversation and that panel (pages live, files drawn; picking or closing a tab there does it everywhere).
- Voice and agents speak of their own work in the first person. The voice: its backend's work is its own ("I'll look
  at the logs", "I'm still on request #3"), never "the agent" or the session's name unless asked; another agent is named
  only when a result says the work went there; Orbit is the platform that routes requests and reports their status.
  Its rules and Orbit's facts say "your backend" instead of "the agent". Agents: Orbit routes requests and gives the
  orbit-agent commands (their other tools are their own); reads and checks in the first person; a session they hand
  work to is named. Checked in real calls on gpt-live-1.1 and gpt-live-1 (Chinese).
- The live stream sends a streaming card's changes as patches to clients that ask (`/api/events?delta=1`: the page, the
  phone, another Orbit server following this one): `{"t": "cardp", sid, id, rev, base, ops}`, what changed since
  revision `base` (text appended, a step's fields, new steps; `orbit/desk/cardpatch.py`), instead of the whole card on
  every text and tool event; a client that missed one fetches the card (`GET /api/sessions/<id>/cards/<n>?exact=1`).
  Starting or stopping work and final states still go whole; clients that do not ask (plugins, older pages) get whole
  cards as before. A flood of 12 tool steps with long text: 0.6 MB to a patched client instead of 4.3 MB.
  A card read at work (its list, `?exact=1`) is the one last broadcast: its streaming text grows before its revision
  moves, and read then it would get text its next patch adds again. Each client gets the changes in the order made.
- The state folder (sessions, settings, logs) is made 0700 at start; the README says what 127.0.0.1 without a token means
  on a machine shared with others; the CI workflow reads the repository only (`permissions: contents: read`).
- Defaults: Appearance as Regular weight, the conversation in Consolas 14 (the built-in Inconsolata where Consolas, which
  cannot be shipped, is missing) at full width; the voice says when a task starts (`live_ack` on) and its sound is Single.
  Saved preferences stay as they are.
- The side panel can be hidden and shown again, its tabs kept: ⌘\\, the panel's ◫ button, the session's menu → Side
  tab, or ⋯; hidden, a handle at the right edge (◫ and the number of tabs) brings it back. Kept per tab, across reloads.
- `orbit-agent show` / `open --side`: the side tab goes with the session that asked (its tab's side tabs), not the tab
  in front; from another tab a toast offers to go there. The events carry `sid`.
- The status bar's usage: Antigravity (agy) too, from `agy -p /usage` (a local command: no model call, no
  conversation): Gemini and Claude/GPT, each week and 5 h, the tightest on the bar; the popover lays out more than two
  windows as a grid.
- The status bar's usage: OpenAI (GPT Live voice) next to Claude and Codex: this month's cost, or, with a balance given
  in Settings → Voice, what is left (a bar of the share spent); its popover has calls, talking and standby minutes and
  the talking time left. Orbit's own calls only (`/api/live/usage`): an API key cannot read the account.
- Voice: a soft rising ding once the call is connected and listening (speak then), a falling one when it ends;
  Settings → Voice → Sound: Off, Wood, Low bell, Single (default), Bowl, Temple; a click plays it (`live_chime`,
  `live_chime_sound`). Made by the page (Web Audio), desktop and phone.
- Voice: several OpenAI API keys, each with a name, tried in order: one refused (a bad key, no quota, rate-limited:
  401 / 402 / 403 / 429) and the call goes on with the next (its sideband attaches with the key that made it); a key
  refused in the last 10 minutes is tried after the others; Settings → Voice lists them (name edited in place, last
  four characters, how each last did, ↑ to try it earlier, Check, Remove, Add). `POST /api/keys` takes
  `{"op": "add"|"update"|"remove"|"move", "id", "value", "label", "to"}` (`{"name", "value"}` alone still works);
  `/api/keys/check` takes an `id`. An older `_orbit.json` (one key) reads as a one-key list.
- **Settings → Voice** (GPT Live): the OpenAI API key (moved from General), the voice (38 built-in voices, each with
  the language and accent OpenAI lists), the language it speaks (or the user's), results brief or detailed, a spoken
  "on it" when a task starts (off: the automatic acknowledgement is cancelled, as before), standby after 10–60 s or
  never, how clear speech must be to wake it (vad_threshold 0.3 / 0.5 / 0.7), the session's recent work at the start,
  the model, and the user's own instructions (after Orbit's; up to 4 000 characters). Settings `live_*`, checked by
  the desk (`orbit/services/live/config.py`), read as a call starts; `GET /api/live/options` lists the choices.
- The voice button: five bars in a circle where Send is while the input is empty; in a call they follow the sound.
- Voice: after each request the voice is told what became of it (running, queued behind another, joined to the
  waiting one), so it says "queued" instead of guessing; "via Voice" on a card explains what the agent got.
- Voice: "take it back" (撤回 · 撤掉 · 收回 · 取消 · 算了 · cancel · withdraw · stop …, when those words are all the
  user said about it) withdraws the call's request that has not started, or stops the one running, and the voice
  says which; "cancel the nightly job" stays a task for the agent.
- Voice: "do this first" (打断一下 · 先做这个 · 插队 · 紧急 · urgent · do this first …, before or after the words): the
  running request stops, the new one goes ahead of the waiting ones and runs at once, and those keep their order after
  it (`send` takes `first`). The voice's session state names a turn the agent took by itself as such, not as a request.
- Voice, more natural (from a study of Codex's voice and 27 real calls): the voice is told the session's state
  silently whenever it changes (what runs and for how long, the agent's latest words, what is queued, the last
  result; also for requests typed or made elsewhere, and another machine's session), so "is it done / how long?" is
  answered at once instead of queued behind the work; no more "still running: Bash …" lines every 10 s; a result
  waits while you are talking; results are short facts to say (named by the request, no Markdown, ~75 words brief,
  the next part kept as silent context for follow-ups) instead of a quoted report; "don't state the answer until the
  result arrives" at each request; in auto language, Chinese is Mandarin in Simplified characters. By voice you can
  also stop the running request ("停止当前在跑的任务", whoever made it; the queue goes on), add to it while it runs
  ("插一句 …", "tell it to …"), or move a waiting request into it ("插进去"); the voice knows it can.
- One voice call at a time, everywhere: the server refuses a second (409, saying which call is on) instead of
  hanging up the first. Every page knows of a call another page or device holds (its state events, `GET /api/live`):
  the voice buttons wait (grey), the pill says "another device" (go to its session, hang it up), and ⌘⇧V hangs up
  whichever call is on, never starting a second. The phone's voice button waits the same way.
- A voice call shows wherever you are: a pill first in the status bar (its state and session; red when muted); a
  click: mute or unmute, go to its session (or show the voice again), hang up. From anywhere in the window (a dialog,
  a menu, an editor, the terminal) ⌘⇧A mutes or unmutes and ⌘⇧V hangs up. Mute is shared with the phone's.
- Settings → Appearance → Text weight: Thin · Light · Regular · Medium · Bold. Every weight moves together (`--wd`;
  the built-in fonts are variable), so bold stays as much bolder; Thin and Light draw thinner antialiased strokes.
- Settings → Voice → Usage: what Orbit's calls cost this month (from GPT Live's own active and standby seconds, by the
  second: $0.05 and $0.02 a minute), and, once the user gives what is left on their OpenAI account (an API key cannot
  read it: the billing endpoints answer 403), the talking time it buys, counting down by the calls since.
  `GET /api/live/usage`; settings `live_budget`, `live_budget_at`.
- In a call, a gyroscope takes the input's place: a cloud core that swells with the sound (yours and the voice's) and
  two rings tumbling around it in 3D (each ring's near half in front of the core, its far half behind), faster while
  the voice speaks, nearly still and grey in standby; ⌨ types instead (the call goes on; the state by
  the voice button brings the orb back). The voice button is five blue bars beside Send, as big as its arrow.
- A turn the agent takes on its own (Claude Code wakes when a background subagent or command finishes) is a card of
  its own, "On its own · after a background agent finished" and the task, with its steps, the subagents it launches
  (their live work and report) and its answer; before, only its text showed (a follow-up line) and a subagent it
  launched was nowhere. Requests sent meanwhile queue behind it, Stop stops it; history rebuilds it after a restart.
  One that only talks stays a follow-up. Any harness on the engine (`auto` event; Harness Protocol 1.3: a `result`
  without a request, history lines with `"auto"`).
- Sessions list: a session clicked in a filtered list no longer reshuffles the rows under the pointer; the filter
  clears once the pointer has been away a moment, the rows sliding to their places.
- A voice call's note card is folded to its head (turns, the requests it made); a click shows the transcript, where
  each of the user's turns that became a request says so (`→ #706`): the words no longer seem sent twice.
- Voice calls from the phone (`/m/`): the five blue bars beside Send; in a call the gyroscope takes the input's place
  with the state word and big Type · End · Mute controls, captions (folded or not) at the end of the conversation,
  and the note card folds as on the desktop. Away from the call's session (another session, the list, another area)
  a bar says "in a call with X": a tap goes back, its red button hangs up. iOS: the microphone, the AudioContext and
  the voice's playback start in the tap; back from the background the sound resumes, a microphone iOS ended comes
  back with one tap (same call), and the event stream's reconnect re-syncs the call (`GET /api/live`); leaving the
  page hangs up. The call itself (WebRTC, phases, captions, the sound level, the gyroscope) is now
  `web/src/voice-core.js`, shared by both pages; a call starting no longer takes the last call's "ended" for its own.
- Voice calls work with another machine's sessions too (`name~id`): this server holds the call; the requests,
  the session's context and the call's note card go to that machine through the federation, and its answers come
  back on this server's events to be spoken. A session's `steer` takes `origin` and `client_id` like `send`; `note`
  adds a note card (`POST /api/sessions/ID/note {title, text, origin}`).
- Settings → Voice: hovering a voice (or ↑↓ in the list) plays it saying hello, ▶ plays the chosen one. OpenAI
  publishes no samples, so the voice makes its own: a short WebSocket-transport session told to greet in one sentence
  (in the voice's language, else the chosen one), its speech cut out by loudness and kept as a WAV in
  `<state>/live/voices/` (made once per voice: a few seconds, a fraction of a cent). `GET /api/live/preview?voice=`.
- Live captions fold to one line (the latest words) with a click on their head, and stay folded until opened.
- **OpenCode** is a built-in harness (⌘N → Harness, `orbit-agent new --harness opencode`), beside Claude Code, Codex
  and agy ([builddoc/opencode.md](builddoc/opencode.md)). One `opencode serve` per session on 127.0.0.1 with a random
  password; its event stream gives the answer as it is written, thinking, tool steps, subagents (a `task` and its
  child session's work under one Agent step), context use and compactions. Stop aborts the request; models are
  OpenCode's `provider/model` (its `opencode models`); plan mode is OpenCode's plan agent. OpenCode's own commands and
  skills run by name (`/review …`, `/compact`). What OpenCode asks the user waits in its own TUI: ⌘T attaches it to
  the session, and the tab is marked until the ask is answered; bypass answers every ask, accept edits the edit ones.
  Its sessions are offered by ⌘O → Other sessions, its history is read from its store (read-only), forks are
  OpenCode's, and a restart of the server hands its process to the next one, which catches up on what it missed.
  `$ORBIT_OPENCODE_BIN` overrides the command. The engine's `plain_line` hook reads a stdout line that is not JSON.

- **Plugin API 2.0** (changed): a plugin's views are drawn by Orbit from the data it gives, never in an iframe ([builddoc/plugin-views.md](builddoc/plugin-views.md)).
  - **Removed**: `path` pages on `[[ui.tab]]`, `[[ui.sidebar]]` and `[[ui.panel]]`, the page bridge (`/src/plugin-bridge.js`, its postMessage messages, key forwarding) and the serving of a plugin's `ui/` folder (only a harness's declared `icon` is still served). An entry with `path` is ignored with an error ("iframe pages are gone in plugin API 2.0: use view = …"); the plugin still loads. A plugin whose `requires_api` fits 1.3 (e.g. `">=1,<2"`) still loads under 2.0. What the bridge did is over HTTP: `open-tab`, `badge`, `notify`, `status`, a thread's `unread` and `title`.
  - `view = "thread"` on a `[[ui.tab]]`: a chat thread drawn like a conversation (the same type, Markdown, code blocks, KaTeX, image viewer, ⌘F, the quote menu, Latest ↓), Orbit's editor to reply (pasted images go as files), a context menu per message (Copy, Copy as Markdown, Open at the source, Quote in a session…, Send to a session…, the plugin's `[[ui.message.menu]]`). Pushed (`PUT` / `PATCH /api/plugins/NAME/threads/KIND/KEY`, its token) or asked of its service (`GET /orbit/thread`, older pages with `before=`) or `[cli] thread KIND KEY` in the background; replies to `POST /orbit/send` (or `[cli] send`) with a pending message ("Sending…", "Not sent" with Retry and Edit) kept by the server. Kept in `<state>/plugin-threads/`: 2 000 messages a thread, 300 threads a plugin.
  - `view = "list"` + `source` on a `[[ui.sidebar]]` (or a panel): its item source drawn like the Sessions list (groups, unread dots, the filter box, its keys and menu; the tab's count: its unread items). Items may say `unread`, `group` and `open`.
  - `view = "doc"`: Markdown it pushes (`PUT /api/plugins/NAME/docs/ID`) or its service answers (`/orbit/doc?id=`), live, in a tab, the left panel or the side pane (a `[[ui.panel]]` is a doc, a list or a thread).
  - **On the phone** too (`/m/`, Misc): a plugin's lists, docs and threads as pages, drawn like the Sessions list and the conversation; replies with the phone's editor (photos as files). Replies are taken from any client with the server's token (the phone, another machine's page); its files must be uploads. `[[ui.message.menu]]` stays this machine's. `GET /api/palette?…&fresh=1` runs a source's refresh command now (a pull on the phone).
  - What a plugin sends is drawn in plugin mode: no local paths, images only `https:` and `svc:` (its service's files, through `/api/plugins/NAME/svc/…`: inert types only, `nosniff`, `sandbox`, GET and HEAD under its declared `files` prefix, never `/orbit/`, no redirects, 20 MB, 10 s, 4 at once), links only https, http, mailto and its `schemes`. An SVG (by its bytes) is served as `image/svg+xml` with `Content-Security-Policy: sandbox` whatever the browser asks for (it no longer depends on `Sec-Fetch-Dest`): opened as a page it runs no script. `/api/raw` sends `nosniff` too.
- **Plugin API 1.3** (added): shortcuts for a plugin's tab and panels, a harness's quota in the status bar, and ⌘O tabs of a plugin's items.
  - `shortcut = "Mod-Shift-S"` (⌘⇧S; Ctrl+Shift+S off macOS) or `"Ctrl-Alt-S"` on a `[[ui.sidebar]]` (shows its left tab with the keyboard; again: the tab before) or a `[[ui.panel]]` (toggles it in the side pane). It works from the page, the input and editors, the shell, side tabs and plugin pages, and shows in the tab's tooltip, the More menu and ⌘/.
  - A malformed key, one of Orbit's (`RESERVED_SHORTCUTS` in `orbit/plugins.py`, checked against Orbit's bindings by the tests) or one an earlier plugin took is ignored with an error (Settings → Plugins, `orbit plugin check`, `/api/plugins`); the plugin still loads. `/api/plugin-ui` carries each one's `shortcut`.
  - A protocol agent's `--usage` may say `"quota": "8 USD left"`: shown after its meter in the status bar's "Used", or alone (Harness Protocol 1.3).
  - `[[ui.palette]]`: a tab in ⌘O of items the plugin keeps in Orbit, pushed by its service (`PUT` / `POST /api/plugins/NAME/items/SOURCE`, with its token) or refreshed by a command in the background (`refresh = {args, every}`); kept across restarts (`<state>/plugin-items/`), 10 000 items of 2 KB at most per source. The page filters them itself: no process per key. `GET /api/palette`; `plugin-items` events redraw an open ⌘O.
  - Live search through the plugin's running service: each service gets `$ORBIT_SERVICE_PORT`; ⌘O asks `GET /orbit/search?source=&q=&limit=30` there (2+ characters, 150 ms after the last key, one request in flight, 1.5 s), and shows the answers under "Search in …"; a service that is down leaves the tab on its items.
  - Resume another session (⌘O → Other sessions) opens at once from an index the server keeps: Claude Code and Codex conversations are read once and again only when their file changed; a plugin agent's `--list-conversations` runs in the background (when older than 30 s), never waited on, or its plugin pushes them to the source `conversations`. A typed query is matched by the server against all of them, not only the 200 newest.
- **Voice calls (GPT Live)**, phase 1 of [builddoc/gpt-live.md](builddoc/gpt-live.md): ⌘⇧V or the microphone in the composer row calls the session in front. Microphone and speaker go to OpenAI over WebRTC; the server creates the call with the OpenAI key (Settings → General) and follows it on the sideband: what the voice delegates becomes a request in the session (once: a repeated or replayed delegation makes no second card; a correction edits a queued request or steers a running one), its progress goes back as silent context (at most every 10 s) and its answer as one short spoken result. Standby after 30 s of quiet; hang-up keeps the transcript as a note card. `POST /api/live/start {sid, sdp}`, `POST /api/live/stop {call}`, `GET /api/live` (this machine only); `{"t": "live"}` events. A setting `live_model` (`gpt-live-1.1`, or `gpt-live-1`).
- `POST /api/sessions/ID/send` takes `client_id`: the same id again returns the card it made (`"duplicate": true`) instead of a second one, also after a restart.
- **HTTPS for everything that crosses the network**, by Tailscale: `orbit https on` (or Settings → Machines → HTTPS) serves `https://<machine>.<tailnet>.ts.net:8443` with a real certificate (`tailscale serve`).
  - The server itself stays on 127.0.0.1 over HTTP, so this machine's window works with Tailscale down.
  - Plain HTTP from the network is sent to the HTTPS address (308). Turning HTTPS on turns plain-HTTP sharing off.
  - A userspace tailscaled: `tailscale = "tailscale --socket …"` in config.toml (or `ORBIT_TAILSCALE`).
  - Settings → Machines: the HTTPS switch, its URL (Copy URL) and **iPhone…**: a QR code that opens the phone's app.
- **Interface size** (Settings → Appearance, 10–15 px, default 12): menus, lists, tabs, the status bar, dialogs and Settings, next to the conversation, note and code sizes.
- A more compact title bar: 38pt at any page zoom (it was 46px, 55pt at zoom 1.2); the app's window buttons stay centred on it.
- New defaults for Appearance: Light text, conversation 13.5 px; page zoom 1 (⌘0; it was 1.2). Consolas joins the code font presets.
- **The work folds once the answer is there.** What the agent said and ran before its answer (messages, tool groups, subagents) is one fold: open while the request runs, with a click to fold it; folded when the answer comes, as "Worked for 3m 12s · 6 messages · 18 steps", which opens it again.
- Menus after Chrome's on macOS: a translucent sheet with 10px corners and a fine edge, 24px rows of 13px text, separators inset to the text, a quiet grey selection; the tab menu grouped by purpose, without the duplicate Unfavorite in Favorites. The letter keys are underlined only in a menu opened from the keyboard (⌘E).
- The title bar's lead breathes: a smaller ☰ and logo, more room between them and the group pill.
- The title bar is white; the active tab is the page's colour, outlined on three sides and open into the page. The app's window buttons are centred on the bar (they sat 9pt high).
- A session whose subagents still work in the background, after its request ended, shows the working ring (tabs, left panel, the status bar), "now", and counts as working in its group; not a ✓ until they report. Its info carries `agents` (how many); its state stays ready, so a new request runs at once. Closing it warns that they stop.
- **Agents outlive a restart of the server.** They run in the **Harness Server**, a small daemon the server starts (`orbit/harness_server/`). A restart (View → Restart Server, an update, SIGTERM) hands each Claude Code session over to the next server, which reads on from where the last one stopped: a request at work goes on with the same card and the same process, and background subagents keep working; nothing is asked again.
  - **Quit Orbit and Stop Agents** (⌥⌘Q) still ends everything: `POST /api/shutdown {"agents": "stop"}` (SIGUSR1 for scripts).
  - `orbit harness-server status | stop`. One server per state dir (`server.lock`). `orbit-agent` waits up to 30 s for a server that is restarting.
  - Codex (`codex app-server`), agy and protocol agents are handed over too. A Codex subagent still at work after its turn keeps working across a restart and its report lands on its step; an approval asked meanwhile is answered by the next server. Codex's exec mode (`ORBIT_CODEX_EXEC=1`, a process per request) is still closed and resumed. `ORBIT_HARNESS_SERVER=0`: agents as the server's children, as before.
  - **`orbit stop [--agents]`**: stops the server of the state dir, found by `<state>/server.json` (its pid and port), never by the default port. Plain: its agents run on in the Harness Server until the next `orbit serve` takes them (in direct mode they end too, and it says so); `--agents`: every agent and the Harness Server end.
  - A plugin keeps its `ORBIT_PLUGIN_TOKEN` across restarts (`<state>/plugin-tokens.json`), so a handed-over agent's calls back are still its plugin's. A SIGTERM while the server starts is acted on once it is up. Stop and steer wait (503) while the server stops.
  - **Restart Harness Server…** (⋯ menu, View menu, `orbit harness-server restart`) asks first, saying how many agent processes end and which are at work; then every agent process ends, a new Harness Server starts (the code on disk), a request it cut off goes on by itself and one sent meanwhile waits for it. Sessions stay. A confirmation whose OK cannot be undone starts on Cancel.
  - Copy resume command says when the session's agent is still open here: after the terminal, Session → Restart so it continues from what was done there. The status bar's ⋯ says when this machine's agents run in the server itself (a restart ends them), and why.
- **The phone's input is the desktop's live-preview Markdown editor**: images, links, math and code render in place; an image pasted or dropped in is uploaded and goes in as `![name](path)` (another file as a link); the keyboard's autocorrect and capitals stay on.
- Phone: the app keeps one history entry (its address names the open session): iOS's own edge swipes no longer slid a stale snapshot of the list beside the app's swipe, nor reopened a session closed long ago (a swipe from the right edge).
- A table's short columns keep their text on one line: Chinese breaks between any two characters, so a column of short labels was squeezed to one character beside long text.
- The Markdown editor fits its pane at any width: a wide table no longer widened the text column (lines wrapped past the pane's edge, a sideways scrollbar), tables and formulas keep the text's 32 px sides, and table cells wrap.
- An existing Codex conversation is found by its session metadata, not only by its file name (a rollout whose name lacks the thread id, as on some machines, showed no history); a thread with no rollout yet is not searched again for 30 s.
- An existing Codex conversation whose requests Codex did not record (Codex Desktop's VS Code extension keeps them only in the model's input) shows its history again: a card per turn, its work and answers, the request marked as not on record. It showed no cards at all.
- ⌘O (and ⌘R) finds a session by its id too: 4 or more characters of Orbit's id or the agent's conversation id (Other sessions), or a pasted session link; ahead of matches by name.
- **Copy resume command** in a session's menu: a shell line that continues the same conversation in a terminal, in the agent's own UI (`cd <folder> && claude --resume <id>`, `codex resume <thread>`, `agy --conversation <id>`); `GET /api/sessions/{id}/resume-command`, also for another machine's session (run it there). Stop the session in Orbit first if it is working: both would write the same conversation.
- **The journal lives where Obsidian keeps daily notes.** When the vault sets them up (`.obsidian/daily-notes.json`: folder, date format, template), this week's note (Monday to Sunday) goes there, dated by the week's Monday (e.g. `Journal/202611/2026-11-16.md`), with a heading a day; ⌘⇧D opens it at today, and selected answer text and `orbit-agent note` go under today. Without them, the week note as before.
- **Built-in fonts, the same on every machine**: Orbit ships Inter, Inconsolata and Noto Sans SC (SIL OFL) and uses them by default: Inter for the interface and conversation, Inconsolata (made after Consolas) for code (14 px) and notes (15 px). They head every font list as "· built in"; a system font chosen instead falls back to them where it is missing. Their Chinese is built in too: Noto Sans SC (Source Han Sans), in 95 slices (4.3 MB in all) of which a page fetches only those of its characters; emoji stay the system's colour ones. Appearance prefs saved before are dropped once, for these defaults; Settings → Appearance → Defaults → Reset does it again.
- **Orbit on iPhone**: `/m/`, a home-screen app (PWA) for the same server.
  - Sessions by group with their marks, a Working-now strip, unread dots, pull to refresh.
  - Live conversations: steps, subagents, Markdown, the desktop's scroll rule; Send / Steer / Queue / Stop, photos; New session, the ⋯ session actions, Settings.
  - Pairing: the QR code (Settings → Machines → iPhone…) opens `/m/?token=…`; the app keeps the token and sends it with every request, so the home-screen app (its own storage) is signed in from its first start. An address opened without it shows how to get it.
  - It reconnects when it comes back to the foreground and starts at once from its service worker; a phone opening `/` goes to `/m/`.
- **Fork a session**: Fork in the session's menu, `/fork-session [NAME]` in the input, or `orbit-agent fork [SESSION|.] [--name N] [first request]` (also in the orbit-agents skill). It makes a new session in the same group that continues the conversation with all its settings: folder, agent, model, effort, mode.
  - It is server-side and works for every harness. Claude Code (`--fork-session`), Codex (thread fork) and protocol agents fork natively.
  - agy, or a protocol agent declaring `capabilities.fork: false`, gets the conversation so far with the fork's first request. The card and the history never show it.
  - `/api/sessions/{id}/fork` (`clone`, its old name, still answers).
- A protocol agent's `--usage` (`used` 0–1) shows as a percent in the status bar, like Claude's and Codex's (it showed 0%). Harness Protocol 1.2: `capabilities.fork: false`.
- Closing a session always asks first (⌘W, its × or the menu); ⏎ closes, Esc keeps it, ⌘⇧T reopens. In Favorites, ⌘W and × only remove it from the favorites, without asking (it stays open in its group).
- In the input, ⌥⇧, ⌥⇧. go to the input's own start / end; they used to scroll the conversation.
- **Codex runs as one long-lived `codex app-server` per session** (JSON-RPC over stdio, as the Codex app does).
  - Its subagents keep working after the main agent's turn and report on their card when done, as a background Agent step.
  - Messages sent mid-turn join the running turn (steer); Stop interrupts the turn; effort is passed on.
  - Approvals are answered by the session's mode.
  - `codex exec` stays as the fallback, for an old codex or with `ORBIT_CODEX_EXEC=1`.
- **Plugin API 1.2** (added): a plugin may say who a name is.
  - `[people] args = [...]` runs its `[cli]` with stdin `{"names": [...]}` and gets back `{name: {"avatar", "handle"?}}`.
  - Orbit caches each answer for a day ("not known" for 6 h) and serves it at `GET/POST /api/people` (this machine only).
  - The Calendar and the meetings popover show the photos. `examples/hello` has a toy provider.
- **Tabs after a browser's**: a tinted strip, and the active tab in the page's colour flared into it, with a × on every tab. **Drag to reorder**, as in a browser: the dragged tab or row follows the pointer and the others slide aside. Works for tabs, sessions (within or across groups) and groups (with their sessions).
- **The conversation keeps its place** per session across resizes, new answers and reloads. It is either stuck to the end (following new lines) or held where you scrolled to; ⌘L or Latest sticks it to the end again.
- **⌘⇧C, or a click on the status bar's meeting**, opens a meetings popover above it. A click opens that meeting in the Calendar.
- **UX pass:**
  - one set of status marks everywhere;
  - a reading width (Comfortable 900px, or Full);
  - requests show their code and fold past 12 lines;
  - Resume on a stopped session;
  - a details strip at the left panel's foot instead of big tooltips;
  - row actions in Schedules and the Calendar;
  - a guided empty session;
  - the schedule dialog's target as one choice with an Advanced section;
  - the status bar under the shell;
  - usage of every harness always shown, in a steady order (the session's own one a shade darker);
  - a slim side-tab file head;
  - names in one column on every left-panel tab.
- **Subagents above the input.** A bar on top of the input shows every subagent this session is running, in the foreground or the background, from any request. Each row gives its type and task, what it runs now, its steps and elapsed time; a click opens it right there, with what it says and runs (following the latest), and Show in conversation goes to its card. A background subagent whose agent's process ended (a restart) is marked as ended, instead of staying "running" forever.
- **Codex subagents** are shown. `codex exec --json` does not report them, so Orbit reads them live from Codex's rollouts. Because Orbit runs Codex one process per request, a subagent still at work when the turn ends is stopped with it; Orbit marks it so, and tells Codex to wait for its subagents (`wait_agent`). The `[orbit]` line can carry a per-harness hint (`Driver.agent_hint`).
- **Visual audit, 22 fixes, measured in Chrome and WebKit.**
  - Tooltips never cover a menu.
  - Dialogs never run past the window (they scroll, with their buttons kept in sight).
  - Tabs have equal room on both sides; × shows over the end of the name.
  - A long filter keeps its caret in sight.
  - One keyboard-cursor look; the keyboard row's tooltip appears beside the panel, after the keys rest.
  - Every small control is 26px.
  - One dropdown style.
  - Contrast: light `--ink-3` 4.6:1, dark text on the dark accent, a visible off switch.
  - The status bar's state chip is no longer clipped, and usage gives way without cutting a glyph.
  - Tables line up with the text around them.
  - Status marks are drawn icons.
  - A side tab fits its frame in WebKit; before, it was laid out 1.2× too wide.
- **Calmer Calendar and Schedules.**
  - Content carries the colour; the chrome is hairlines and tints.
  - The list is centred at 900px, with no row boxes.
  - The keyboard row is a 3px bar plus a tint, never a fill.
  - Times use the UI font with tabular figures.
  - Badges are coloured text; Join is a quiet text button.
  - An opened meeting starts under the title.
- A left-panel plugin page passes ⌘⇧[ / ⌘⇧] to the panel's tabs; before, they went to the main tabs.
- **Plugin API 1.0.** A plugin is a folder with a `plugin.toml` in `~/.orbit/plugins/` or listed in `plugin_paths`
  (`~/.orbit/config.toml`); `orbit plugin list|check`; `GET /api/plugins`.
- **Services from plugins** (`[service.<id>]`): processes Orbit keeps running beside the server (restarts with
  backoff, logs, waits for missing secrets); they use the HTTP API v1 (`builddoc/plugins.md` §4). Requests they send
  carry an **origin** (shown as "via …", kept across restarts, `data` for the way back);
  `GET /api/sessions/{id}/cards/{n}?wait=S` waits for a request to end. `examples/webhook/`.
- **Secrets** (`secrets = [...]`): `orbit plugin secret`, Settings → Plugins; 0600, never served, given to the
  plugin's processes as environment.
- **A command for agents** (`[cli]`, `orbit-agent p NAME …`, run by the server with the plugin's secrets) and a
  **hint** on the `[orbit]` line (`[agent] hint`).
- Settings → Plugins; `orbit plugin secret|restart|logs`.
- **Plugin API 1.1** (added): a left-panel tab (`[[ui.sidebar]]`, with a badge), main tabs of a plugin's own kinds
  (`[[ui.tab]]`, `[[ui.tab.menu]]`: real tabs, kept across reloads, a session beside), the page bridge
  (`/src/plugin-bridge.js`), `open-tab` and `notify` (the bell + a macOS notification). `examples/hello/` has both.
- **Harness Protocol 1.1** (added): agents that live in a terminal: `capabilities.terminal` + `hello.terminal.command`,
  shown by ⌘T under the conversation (attached on a pty; closing detaches); the `attention` event (a tab mark, a toast,
  the bell); `skill_dirs` in `--describe`.
- Left panel (handoff 02): rows 30px, flat panel tabs, a quieter filter box, `running/total` on every group, empty
  groups hidden, stopped sessions as a hollow dot and italic, `name · key` for twins, a mono tree head; Misc is one
  row per tab (Calendar, Schedules) with what is next.
- Schedules (handoff 04): a main tab (⌘⌃S); the dialog sets the Fleet target (editing a Fleet job no longer turns it
  into a folder job), a watch's check command, max runs a day and until; Pause / Resume, Journal (O), last run (L),
  Remove; skipped runs and watches shown.
- Calendar (handoff 03): the status bar and Misc look at today and tomorrow; server cache 60 s; help text.
- A session whose harness's plugin is gone says so ("not ready"), instead of failing.
- **Plugins on the page**: status items a plugin sets (`POST /api/plugins/{name}/status`), panels from its `ui/`
  folder in the side pane (`[[ui.panel]]`), actions in the More menu and on answers (`[[ui.action]]`). `examples/hello/`.
- **Harnesses from plugins**: any agent CLI that speaks the Orbit Harness Protocol (`builddoc/harness-protocol.md`)
  joins as a harness; `local_only` ones never run for another machine. `examples/opencode/` wraps opencode.
- **One engine for every harness** (`orbit/drivers/process.py`): Claude Code, Codex, agy and protocol harnesses
  stop, die, continue and restart the same way.
- File names in answers open beside the conversation (right-click: a tab, the editor).
- Settings → Appearance: interface, conversation, note and code fonts; code size.
- A message steered just as its turn ended becomes a request instead of being lost.
- `orbit --version`, `GET /api/version`; CI runs the tests on macOS and Linux.

## 0.1.0

The first public version: sessions of Claude Code, Codex and agy as documents; notes, files, ± Review, the ⌘J
shell, schedules and watches, the Calendar, the Fleet, other machines' servers.
