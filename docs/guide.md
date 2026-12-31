# Orbit guide

Everything Orbit, an agentic development environment (ADE), does, in detail. The overview, pictures and quick start are in the [README](../README.md).

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/); no third-party packages.

```sh
uv sync
```

## Command-line tools (`cli/`)

Every command lives in `cli/` (thin launchers that run the repository's own Python; the code is in `orbit/`):

| Command | For | Does |
|---|---|---|
| `cli/orbit serve` | people | the server, the backend (the app starts it when nothing listens on 8770; without the app, e.g. on Linux, run it yourself) |
| `cli/orbit tools install` | people | makes Orbit's tools available to every harness in any terminal: `~/.local/bin/orbit-agent` and `~/.local/bin/orbit`, and the orbit-agents skill in `~/.claude/skills` (also read by OpenCode), `~/.codex/skills`, `~/.gemini/skills` (agy). `uninstall` removes exactly those links; `status` shows them |
| `cli/orbit stop [--agents]` | people | stops the server of the state dir (`--state-dir`): its agents run on for the next `serve`; `--agents` ends them too |
| `cli/orbit serve --remote` · `url` · `token` · `remote add\|ls\|rm` | people | other machines: see below |
| `cli/orbit-agent …` | agents | talk to the server's sessions: `sessions`, `send`, `steer`, `read`, `mention`, `wait`, … |

After `orbit tools install`, a `claude`, `codex`, `agy` or `opencode` started in any terminal knows `orbit-agent` and can
send to, steer and read the agents the server runs; it signs as "a terminal session in <folder>" (`$ORBIT_AGENT_NAME` overrides). It
cannot be written to (the server does not own its process): ⌘P → Terminal attaches it for two-way work.

## Harnesses

A session runs one coding agent, its **harness** (⌘N → Harness, `orbit-agent new --harness`): **Claude Code**
(`claude`), **Codex** (`codex app-server`), **agy** and **OpenCode** (`opencode serve`: one per session, on 127.0.0.1
with a password of its own; models are OpenCode's `provider/model`). Each offers the permission modes it can map; each one's own
conversations are offered by ⌘P → Other sessions (Resume). OpenCode asks the user only what its config says to ask:
bypass answers those itself, accept edits the file edits, and anything else waits in OpenCode's own TUI, which ⌘T
attaches to the session (the tab is marked until it is answered). Design: [builddoc/opencode.md](../builddoc/opencode.md).

**Any agent that speaks ACP** (the Agent Client Protocol, as Zed drives agents: Gemini CLI's `--experimental-acp`, the
Claude Code and Codex ACP adapters, a `<cli> acp`) is a harness too, one per entry in `~/.orbit/acp-agents.json`
(read again when it changes; a built-in's id is refused):

```json
[{"id": "gemini", "label": "Gemini", "command": ["gemini", "--experimental-acp"], "model_flag": "--model",
  "models": ["gemini-2.5-pro"], "modes": {"plan": "plan", "bypassPermissions": "yolo"}}]
```

`modes` maps Orbit's modes to the agent's own mode ids (set when its session opens, and in place when changed); Plan
is offered only when mapped. A permission it asks is answered by the mode (bypass: allowed; accept edits: file edits)
or waits on the request's card with the agent's own options. ACP has no history call, so Orbit keeps the requests it
ran for the cards after a restart; the agent's conversation goes on through `session/load` when it can load one.
Design: [orbit/drivers/acp.py](../orbit/drivers/acp.py).

## The orbit server and other machines

The **orbit server** (`orbit serve`) is the backend: it owns the agents, their queues, schedules and state
(`~/.orbit`). Everything you look at is a client of one server over HTTP: the app, a browser, later a phone, and
`orbit-agent`. The app is only the face: it shows this Mac's server by default (and starts it when nothing listens on
8770), or any other server you point it at (**Orbit → Connect to Server…**: a URL from `orbit url` on that machine).
On another Mac, with no Orbit there: **Settings → Machines → Mac app…** gives a command (`curl … /mac/install.sh?token=… |
sh`) that installs this Mac's build of the app into ~/Applications and opens it showing this server, no server of its
own (curl, not a browser: an app downloaded by a browser would be stopped by Gatekeeper; this one is signed ad hoc).

A server can also reach other servers. Their sessions then show in it as its own, with live answers: the Groups panel
has a section per machine (this one first, then each by the name you gave it), each with that machine's groups as they
are there, kept in step both ways (a group made, renamed, nested or deleted in gpu-box's section is so on gpu-box, and
one changed there changes here; a session moves among its machine's groups only). Each session from another machine
carries a small tag (struck through while that machine is unreachable), and the chips (All · This Mac · each machine)
show one machine at a time. New session (⌘N) has a Machine field; sending, steering, renaming and closing a gpu-box
session all happen over there. So the app
connected to this Mac's server sees and drives every machine's agents, and so do the agents (`gpu-box/trainer`).

```sh
# on the other machine (a Linux box, no app): keep the server running in tmux
tmux new -d -s orbit 'cd ~/orbit && cli/orbit serve --remote'   # or --bind 100.x.y.z (only that address)
cli/orbit url                                                    # http://100.x.y.z:8770/?token=…  (keep it private)

# here
orbit remote add gpu-box 'http://100.x.y.z:8770/?token=…'           # or in the app: ⌘, Settings → Machines → Add
orbit-agent sessions                                             # also lists gpu-box/<session> (id gpu-box~<id>)
orbit-agent new ~/src/model --on gpu-box --name trainer "run the training smoke test"
orbit-agent send gpu-box/trainer "status?" --wait                   # send, steer, read, wait, history: NAME/session
```

**HTTPS.** Over Tailscale, the server is reached at `https://<machine>.<tailnet>.ts.net:8443` with a real certificate:
`orbit https on` (or Settings → Machines → HTTPS) has `tailscale serve` hand that address to the server on 127.0.0.1,
which keeps listening there only, so this machine's own window works with Tailscale down. Plain HTTP from the network
is then sent to the HTTPS address. A phone needs HTTPS (its home-screen app, the microphone, notifications); machines
reach each other by it too. A userspace tailscaled is named in `~/.orbit/config.toml`, e.g.
`tailscale = "tailscale --socket ~/.local/state/tailscale/tailscaled.sock"`. Certificates must be on for the
tailnet (Tailscale admin console → DNS → HTTPS Certificates).

```sh
orbit https on        # https://gpu-box.tailnet.ts.net:8443/?token=…  (another machine: remote add; the phone: /m/)
orbit https status    # or off
```

**Settings → Machines** (⌘,) does both sides in the app: **This server** turns HTTPS on and shows its URL to Copy, and
**Phone…** a QR code that opens the phone's app (Safari: Share → Add to Home Screen; Chrome on Android: ⋮ → Add to home screen), **Tablet…** the same for the whole of Orbit, made for touch (an iPad, an Android tablet); **Android app…** a QR code that downloads the Android app (`android/install.sh` builds it into `dist/Orbit.apk`): the page in a WebView, its voice calls native, going on with the screen off (a notification: End, Mute); it updates itself when `android/install.sh` builds again (the first update asks once, then silently, never during a call); **Plain HTTP on the
network** listens on the Tailscale address, else the LAN's (for a machine without Tailscale's certificates);
**Other machines** lists the servers this one reaches (reachable, sessions), each with an on / off switch (off: kept,
not reached, its section gone), Rename and Remove, and Add (paste a URL; any name: letters of any case, spaces, any
script; its key, made from it, names its sessions for `orbit-agent`: `betsy-s-mac/…`).

Requests from other machines need the token (`Authorization: Bearer`, `?token=`, or the cookie a browser gets when it
opens the URL); requests from the machine itself need nothing new. A request that names another host counts as another machine's even when a
proxy on this machine hands it over from 127.0.0.1 (Tailscale in userspace mode, an ssh tunnel): there the server can stay
on 127.0.0.1 (`orbit serve`), and the other side connects to the proxy's address with the token. The token is `<state dir>/token` (0600; `orbit token
--rotate` replaces it); `<state dir>/remotes.json` (0600) keeps the servers this one reaches. One hop: a server shows the
sessions of the servers it reaches, not theirs in turn, so two servers that reach each other do not loop.

On a machine other people log in to as well: requests from 127.0.0.1 need no token, so another local user could reach
your Orbit server (its agents, shells and files) through that port. Run Orbit on machines that are yours alone, or reach
a shared one from your own machine with the token (above). The state folder (`~/.orbit`) is made readable by you only.

Another machine's files work the same as this one's: a path over there is written `/@gpu-box/<its path>` here (shown as
`gpu-box:~/…`), so a gpu-box session's tree, file tabs (open, edit, save), ± Review, file links and images in answers all
come from gpu-box, and you edit and save them in Orbit's editor; they open only there (not in an outside editor or
Finder). ⌘J opens the session's shell on gpu-box. Everything goes over gpu-box's HTTP service (its URL and token); no SSH is involved. A
file pasted or dropped into a gpu-box session is saved on gpu-box. Paths written into a request (`/@gpu-box/…`) reach the
agent as its own paths. Plain HTTP (without `orbit https`): use it only on a network that is already private and
encrypted (Tailscale is).

## App

```sh
app/build-app.sh        # builds dist/Orbit.app and installs ~/Applications/Orbit.app
app/build-app.sh --name "Orbit Lab" --port 8780 --state ~/.orbit-lab   # a second app beside it (below)
```

**Signing and privacy grants.**
- The app is signed with one fixed identity, so macOS keeps its privacy grants (Screen Recording, Accessibility, Microphone…) across rebuilds:
  - `$ORBIT_SIGN_IDENTITY` (a name or SHA-1 from `security find-identity -v -p codesigning`) if it is set;
  - otherwise the keychain's first "Apple Development" identity (Xcode → Settings → Accounts makes one for any Apple ID, free).
- Without either, the app is signed ad hoc, and macOS forgets every grant at the next build.
- The build prints which identity it used.
- Coming from an ad-hoc build: remove Orbit from each list in System Settings → Privacy & Security once (or run `tccutil reset ScreenCapture dev.orbit.desk`, and the same for `Accessibility`), then grant it again.
- **Grants are Orbit's.** Every process Orbit starts (its server, the agents such as `claude`, and what they run, such as `screencapture`, `osascript` or `cliclick`) asks macOS as Orbit.app. So grant Orbit, not Terminal or the agent's binary.

**A second instance** on the same Mac (to try a customized build without touching your sessions): `--name` gives the
app its own name and bundle id, `--port` its server's port, `--state DIR` its folder (state, data, logs; `--home DIR`
for the data alone). Outside the app the same is `$ORBIT_HOME` (Orbit's folder, default `~/.orbit`), `$ORBIT_PORT`
and `$ORBIT_STATE_DIR`. `orbit` and `orbit-agent` without `$ORBIT_PORT` reach the server of their state folder (its
`server.json`), else 8770. Orbit never moves a folder on its own: `orbit migrate-home` moves an older Orbit's folder
(the folder's old name) to `~/.orbit`.

Open **Orbit** from Spotlight, Launchpad or `~/Applications`. The app starts the server from this checkout
(or reuses one already on port 8770). **The server is the backend: agents and schedules keep running when the
window closes or the app quits (⌘Q)**, and the next launch reattaches to it. **Quit Orbit and Stop Agents** (⌥⌘Q)
stops everything; View → Restart Server works on one an earlier launch left running (`~/.orbit/server.pid`).
**Agents outlive a restart of the server**: they run in the Harness Server (`orbit/harness_server/`, a small daemon
the server starts), so View → Restart Server or an update hands each session (Claude Code, Codex, agy, OpenCode)
over to the next server, which reads on where the last one stopped: a request at work and its background
subagents go on (`builddoc/harness-server.md`). `orbit stop` stops the server of a state dir and leaves its agents
running for the next `orbit serve`; `orbit stop --agents` ends them too. `orbit harness-server status | restart | stop`
(restart, also ⋯ → Restart Harness Server… and View → Restart Harness Server…, after a confirmation: every agent
process ends and a new Harness Server starts; a request at work goes on by itself; stop: every agent ends, their
sessions resume on the next request). `ORBIT_HARNESS_SERVER=0` runs the agents as the
server's children, as before (the status bar's ⋯ then says a restart ends them).
The Dock icon brings the window back and shows the unread count. The window keeps its size and place.
There is no native title bar: the tab row is the title bar (drag its empty space to move the window, double-click to
zoom), with the window buttons at its left end.
The File and Help menus run the page's own shortcuts (New Session, Open, Schedules, Calendar, Keyboard Shortcuts…);
⌘, opens Settings: a sidebar of sections (General: Open files in, Calendar, shortcuts · Appearance: text weight,
fonts (interface, conversation, notes, code) and sizes · Machines · About), each change applied at once. It runs your working tree, so
edits need no rebuild:

| Change | Do |
|---|---|
| The page (`web/`) | ⌘⇧R (View → Reload UI), drafts are kept |
| Python (`orbit/`) | View → Restart Server |
| The shell (`app/src/main.rs`) | `app/build-app.sh` again |

Codex sessions refresh their own process before a later request when MCP/plugin configuration or a referenced
local control component changes. The conversation is resumed; no finished request is replayed. Running turns,
pending approvals/RPCs, background commands and subagents defer the refresh until a safe later request.
Known native-pipe/browser-host startup failures also allow one refresh per runtime configuration. A repeated
failure is shown on the tool step for diagnosis, without repeatedly restarting agents or changing permissions.
This can recover stale session processes; it cannot install a missing component or provide a desktop-only host.
For the Codex Desktop native Computer Use integration, the configured app bundle's `Info.plist` and service
executable are watched too. A browser bridge/extension-host failure does not establish native Computer Use status:
the agent is told to test the available native app connection separately, using its installed tool/skill API.

The server log is `~/.orbit/server.log` (View → Show Server Log). The page logs its errors, slow file opens and
folder lists (over 300 ms, with the fetch's share) and refused empty saves to `~/.orbit/page.log`. A blank editor never
saves over a file that has content: auto-save skips it and ⌘S asks.

## Shell, quick ask, attachments

- **⌘J** opens a shell in the session's folder (your login shell on a pty the server owns, shown with xterm.js
  below the status bar). Same three states as ⌘\`; Esc goes to the shell, Esc Esc back to the input; ⌃⌥K / ⌃⌥J
  resize it; Kill, Open in iTerm. The shell outlives ⌘⇧R and ends with its session. `$ORBIT_SESSION` is set in it.
- **⌘⇧V voice call** (GPT Live; the microphone beside Send): talk with the session in front. The voice answers what
  it can itself and hands the rest to the session as requests (cards "via Voice"); their answers come back spoken, in
  short. The button says connecting · listening · speaking · standby (after 30 s of quiet, cheaper; speech wakes it),
  a red dot while the microphone is open; captions run in the conversation (a click on their head folds them to
  the latest line), and on hang-up the call's transcript stays
  as a note card. Needs an OpenAI API key, or several, named and tried in order (Settings → Voice: they stay on this machine, the page never sees them).
  It works with another machine's sessions too (this Mac holds the call; the requests go there). On the phone
  (`/m/`, over HTTPS for the microphone) the same blue bars sit beside Send: in a call the gyroscope takes the input's
  place with Type · End · Mute and the captions run in the conversation; elsewhere a bar says "in a call with X" (a
  tap goes back, its red button hangs up). The key and the voice's settings stay on the Mac.
  In Safari or the home-screen app a call stops when the phone locks or another app comes in front (iOS stops a
  page's microphone); the **Orbit app for iOS** (`ios/`) keeps it going: see `builddoc/features/ios-app.md`.
  Settings → Voice also picks the voice (38, with their languages and accents), the language it speaks, brief or
  detailed results, a spoken "on it" when a task starts, when it rests (standby after 10–60 s, or never) and how
  clear speech must be to wake it, whether it starts with the session's recent work, the model, and your own
  instructions; a change applies to the next call.
  Each call is logged in `~/.orbit/live/<call>.jsonl` (stages, times, ids; never the key). Design: `builddoc/gpt-live.md`.
- **Right ⌥ dictation** (the microphone of an input: the main one, an Ask box, a follow-up; on the phone too): hold and
  talk, or tap, talk and tap again; Esc cancels. On the phone the input's microphone opens Dictation mode, as a voice
  call's view: no keyboard, a big Talk button (tap to start and stop, or hold) with Keyboard and Cancel beside it, the
  words in the input above with Send; it stays on until you tap Keyboard or the text. A short tick as it starts listening and as it stops (Settings → Voice → Dictation → Sounds). A bar runs ("Thinking…") while the words
  are written; they go in at the cursor, nothing is sent: transcribed with your
  session's terms (its name, folder, the technical words of its recent requests, so `gammarc2` stays `gammarc2`) and
  cleaned up, your corrections applied ("Wednesday, no, Thursday" → "Thursday") and fillers dropped; ⌘Z after gives
  back the words as said. Settings → Voice → Dictation: As said · Clean (default) · Reorganize (a list when you
  list things). Its key and the voice call's are yours: Settings → Voice → Keys (click, press the keys; Reset), a key with
  ⌘ ⌃ ⌥ ⇧, a right-hand one alone (right ⌥, the default) or two or more of them alone (⌃⌥⇧): hold to talk, tap to
  start and stop; with another key it stays typing or a shortcut. A shortcut the system takes before the page sees its
  key (⌘⌃⇧4, fn C) looks like the modifiers alone: if the window goes within 1.5 s, that start is dropped without a
  sound; still, a chord that begins system shortcuts (⌘⌃⇧) is a poor dictation key. Uses the
  same OpenAI key as calls: gpt-transcribe, $0.0045 a minute. Design: `builddoc/features/dictation.md`.
- **⌘K** quick ask: a one-off request to a Fleet helper (a background agent in the current folder; no tab, its
  answer shows in the side tab without taking the keyboard) or to any open session. Up to 3 helpers per folder.
- **⌘V / drop / attach**: drop any file from Finder on the conversation or the input: it goes into the request as
  `![name](path)` (an image shows in place) or `[name](path)` (in the app the real path; a paste or a browser drop is
  saved under `~/.orbit/uploads/` first). Dropped on a Markdown file it is copied beside it and linked (`attachments/` +
  `![[name]]` in the vault); on a code file its path is typed in; anywhere else it opens in a tab.
- **A drag opens where you let it go**, the same for Finder's files (in the app), a row of the left panel (a file, a
  note, a session, a group's file tab) and a tab: on the tab row it becomes a tab at the line shown; on the side panel
  it opens beside (files over a session beside go into its input); with no side panel, hold it over the right quarter
  of the main pane and a zone opens one. A label by the pointer says what letting go will do. A tab dragged beside
  leaves the row (each tab has its own side panel: it opens beside the one in front then); a folder from Finder shows
  in the Files panel, or dropped on a folder of the Files tree is copied into it; files dropped on Notes are copied
  into the vault (the folder under the pointer). In a browser (no paths given) the same places take them: the input and
  a file get them as before, a tab or beside opens an uploaded copy, a folder of Files or Notes gets them put in it; a
  folder needs the app. Esc ends a drag of a tab or a row.
- **The Files panel is a file manager**, on this Mac and across machines. ⌘-click and ⇧-click (⇧↑ ⇧↓) select several;
  ⌥W copies, ⌃W cuts, ⌃Y pastes into the cursor's folder (⌘C ⌘X ⌘V too; the menus have Copy, Cut, Paste here); ⌘⌫
  sends the selection to the Trash. Drag a file or folder onto any folder: on its
  own machine it moves, to another it copies (⌥ held: a copy); a closed folder held under the drag opens, and the
  panel scrolls at its edges. With Finder: what you copy here Finder pastes (another machine's files fetched first;
  Finder takes a cut as a copy), and ⌃Y pastes what you copied in Finder, into a local or a remote folder; files
  dragged in from Finder land in that folder. A move across machines sends the original to its Trash only once the
  copy is in place (`POST /api/files/transfer`, orbit/workspace/transfer.py). Empty folders show too. A file made,
  removed or renamed outside Orbit (an agent's shell, a terminal, Finder) shows within a second: the server watches
  the folders a page shows, as PyCharm does (FSEvents on a Mac, inotify on Linux; else it polls, at most 2% of a
  core a folder), and keeps their trees, so a page asks again only for what changed (orbit/workspace/treewatch.py).
- **The input** is the same live-preview editor as notes. `@` picks a file or folder of the session's folder, `/` a
  skill or command (the folder's, yours, and Orbit's own in `skills/`), `@@` another session; ↑ in the empty input
  brings back an earlier request.
- **❝ Quote Anywhere**: select text in an answer, a file, a PDF or a side tab: the Quote button (or ⌘E → Quote into /
  Quote to ▸) puts `> path:lines` (or `> session #id`, a PDF's `p.N`) and the quoted lines into the input.
- **`/` commands**: Orbit's own (`/model NAME [EFFORT]`, `/effort LEVEL`, `/mode NAME`, `/status`), the folder's and
  your skills, then the harness's native commands as its process reports them (`/compact`, `/context`, `/review` …,
  sent to the agent as typed). `/model`, `/effort` and `/mode` (also a click on the model or the mode chip) restart the
  agent on the same conversation; refused while a request runs.
- **Steering**: while the agent works, ⌘⏎ queues the next request and ⌘⇧⏎ steers: the message joins the running
  request (Claude Code folds it in at its next step; the card shows it under the request). A queued card has
  **steer now** and **withdraw** (back into the input, to edit).
- **Models by name**: ⌘N lists `Claude Opus 5.5 · claude-opus-5-5` …, an Effort (low … max), and "Default" says what it
  ran last (the init event names the model); the input shows what the request runs on (`Claude Opus 5.5 High`).
- **A file changed on disk while you edited it**: Reload from disk · Overwrite with mine · Save mine as a copy
  (`<name> (mine).md` beside it, opened next to the file).
- **Plan usage** in the status bar: `Used  Claude ▬ 94% 12h 25m · 86% Fable  Codex ▬ 40% 5d 8h  Antigravity ▬ 1% 6d
  OpenAI $5.54` (Claude and Antigravity from their `/usage`, no model call; Codex from its last turn's rate limits;
  every 5 min, Refresh in the popover; OpenAI: what Orbit's voice calls cost this month, or the balance left).
- **Resume any other session**: ⌘P → Other sessions (or + in the Groups panel → Resume another session…) lists
  everything that can be resumed and is not in the Sessions tab, newest first: closed unnamed Orbit sessions, and
  Claude Code and Codex conversations that are no Orbit session (a terminal, an IDE, anywhere), on every connected
  machine (tagged with its name). A conversation named there (Claude Code's /rename, a Codex thread name) shows and is
  found by that name, else by Claude Code's own title. Picking one makes an Orbit session on that machine that resumes
  it, under that name, its history as cards. (Orbit's own names stay Orbit's: it reads those stores, never writes them.) One a process still runs is marked "running elsewhere" (both would write to it: quit it there first).
  It opens at once: the server keeps an index of them (a file is read again only when it changed; OpenCode's
  list comes in the background), and a typed query searches all of them, not only the newest.
- **Fleet**: the helper sessions (⌘K quick asks, meeting Prep, `--fleet` schedules, `orbit-agent ask`) are listed
  under **Fleet** at the bottom of the Groups panel, with what each did last; one opens beside, in the side pane.
- **Groups**: a fresh Orbit has Main, Projects, Personal; "New group…" sits under the groups in the Groups panel
  (also the + button, the group chip, and a group's right-click menu: rename, move, delete).
- **By working folder**: the folder button at the top of the Groups panel lists the sessions by the folder they work
  in instead of by group: a head per folder (its name, where it is, working/all; it folds), its sessions under it
  whatever their groups, another machine's folders after this one's. A folder's right-click menu: New session here…,
  Show in Files, Copy path. The button again: by group (the choice is kept).
- **A group's settings** (its right-click → Settings…): its name, the folder it is linked to (a checkbox, the folder
  under it) and its look (Icon, colour, cover…), in one place; what changed is saved.
- **A group linked to a folder** (Settings… → Linked to a folder): its subgroups are that folder's folders
  and its sessions show where they work, a tree of the folders they work in and the folder's top ones but those whose
  name starts with a dot, .claude and the like, unless a session works there (each folds;
  the phone draws the same, its folders with sessions). Every session of that machine working in the folder or under
  it is in the group: linking brings them in from their groups (a toast says which), and one made there later (a
  folder's right-click: New session here…, New folder…) is made in it; none is moved in or out, and the group has no
  subgroups of its own (two linked folders, one inside the other: the deeper one's group has its sessions). Linking
  needs all its own sessions in the folder and no subgroups; unticked in Settings… it is an ordinary group again, its
  sessions staying in it. New group → Link to a folder makes one linked (its folder made when not there). Groups are
  unlinked unless linked. In Files its folder is a root of its own (a link mark; its sessions' folders inside it go
  into it), under This group when the group is in front.
- **A group's own page**: HTML its sessions keep up to date (a course's progress, a dashboard), shown in the group's
  home as a tab beside Home, first when there is one (Home ⇄ the page: kept per group); it loads again when it changes.
  A linked group's is `<folder>/.orbit/home.html`, another's `Groups/<its path>/home.html` in the vault. A session
  writes it, or runs `orbit-agent home` (where it is) or `orbit-agent home FILE` (it becomes the page); the
  group's sessions share it (orbit-agents skill: change your part, keep the rest).
  It runs sandboxed: its scripts run, Orbit's API does not.
- **While a request runs** the card streams the text as it is written and the model's thinking, and its steps stay
  open (Claude Code, `--include-partial-messages`); they fold when it ends.
- **The Files tree** follows what is in front: the session's folder, or for a file outside it the vault (a note) or
  its git repo.
- **Agents working together**: `plugin/skills/orbit-agents/SKILL.md` (a Claude Code plugin Orbit loads with
  `--plugin-dir`, nothing written to `~/.claude`) tells an agent when to `orbit-agent send` (a task, `--wait` for
  the answer), `orbit-agent mention` (a note), `orbit-agent read` (context), and how to answer an @@ mention without ping-pong; the
  `[orbit]` line points every agent at it, and `/orbit-agents` in the input hands it to any harness.
- **Markdown live preview**: marks hide off the cursor line; images and `![[embeds]]`, `$math$`, tables (a grid),
  `[ ]` checkboxes (click toggles), `==highlight==` and `#tags` render; a click on a rendering shows its source.
  Renaming a note rewrites the links to it; deleting in the vault moves to its `.trash`.
- **Side tabs**: each tab keeps its own side tabs, small tabs in the side pane's head. ⌥⇧[ ⌥⇧] switch them (from the
  main page or inside the pane), ⌘W / × closes the shown one, ⌃X 1 closes them all. A tab remembers whether the
  keyboard was in its main pane or its side pane and gives it back when you return.
- **Open files in** (⌘,): ↗ and “Open in …” open a file in JetBrains (IntelliJ IDEA for Java / Kotlin / Scala / Groovy /
  Gradle, PyCharm otherwise, `--line N`), VS Code (`code -g file:N`), the side tab (a file of another repo opens with
  that repo as its folder), or the default app (`$ORBIT_EDITOR` if set).
- Inline code in an answer that names a file (`src/app.py:42`, `app.py`) is a link: it opens the file at that line
  in the side pane (⌘-click or right-click → Open in new tab: a tab of its own), found in the session's folder, its
  repo, or the git repos next to it.
- **@@ mentions**: `@@` in the input lists the other sessions; it names one to this session (its id, agent, folder,
  state and how to read it go with the request). Nothing is sent to it: the agent reads it, asks it or tells it if the
  request needs that.
- On a card: **✎** puts the request back into the input (sending replaces it; a queued one changes in place), **↺**
  resends it, and a queued request can be **withdrawn**.
- A card whose agent went away mid-request (or ran out of turns) is **paused**: Continue resumes it.
- Answers render `$math$` and `$$display math$$` with KaTeX.

## Notes and `orbit-agent`

The notes vault is an Obsidian-compatible folder: `<data root>/notes`. The data root is `--data-root`,
`$ORBIT_DATA_ROOT`, or `~/.orbit/data`; `$ORBIT_VAULT` points at a vault directly (for example an existing Obsidian
vault). The app reads these from your login shell. ⌘⇧D opens the journal: this week's note, Monday to Sunday, at today's heading. A vault with Obsidian's Daily notes
set up (`.obsidian/daily-notes.json`) keeps it where Obsidian keeps daily notes, in their date format, dated by the
week's Monday (e.g. `Journal/202611/2026-11-16.md` for the week of the 16th), with a `## Mon 11-16` … `## Sun 11-22`
heading a day; ⌘⇧D, selected answer text and `orbit-agent note` add under today. Otherwise: with an `Organization Guide.md` at the
vault root, `Journal/<YYYY>/Week of <YYYYMMDD>.md` (a week note from the last 6 days is reused; a new one comes from the
guide's weekly template, else Focus · Daily Work with `### Mon 11/16`… · Projects in Flight · Ideas · Carry-overs ·
Reflections); without a guide, `Weekly/Week of <Monday>.md`. Settings → General → Week note template names a note
whose text starts each new week note instead (`{days}`: the Mon–Fri headings, `{monday}`: the date).

## `orbit-agent`: Orbit for agents

Every agent Orbit starts hears one `[orbit]` line with its first request (hidden from the card): its session
name, id and folder; what the cards render (Markdown tables, code, KaTeX math, and images: `![caption](path)` with an
absolute, `~/` or folder-relative path shows the picture, so a plot is a saved PNG embedded in the answer; `file.py:42`
in inline code opens the file); and that `orbit-agent` exists. The line goes again whenever Orbit starts a new process
for the session (a new or attached session, a restart), not with every request. `orbit-agent` is on the agent's `PATH`; `$ORBIT_SESSION` and `$ORBIT_PORT` are set.

```sh
orbit-agent ctx                          # what the user is looking at: tab, file:line, selection, open files
orbit-agent open src/app.py:42 [--side]  # open a file for the user (a tab, or the side tab); never takes the keyboard
orbit-agent show report.html             # show a page in the side tab (sandboxed); `-` reads HTML from stdin
orbit-agent show https://docs.example    # a website in the side tab (its bar: Open in browser); --browser opens it there
orbit-agent sessions                     # the open sessions
orbit-agent send helper "check the migration" --wait   # ask another session; prints its answer
orbit-agent relay "trainer" "restart now"             # the user's own words, word for word, to another session (checked)
orbit-agent steer helper "skip the slow tests"           # add to the request it is running now (no new turn)
orbit-agent read helper --last 10                      # another session's recent turns
orbit-agent new ~/src/api --name api "run the tests"     # start a session (and its first request)
orbit-agent wait api                                     # until its current request ends; prints the answer
orbit-agent send gpu-box/trainer "status?" --wait           # a session on another machine (orbit remote add gpu-box URL)
orbit-agent history api --last 30                        # its turns, also of a closed session
orbit-agent fork api --harness opencode                  # continue in another harness (out of quota, say): reads api's turns, reports, waits
orbit-agent search flaky test                            # every session's history and the notes
orbit-agent groups · orbit-agent continue api · orbit-agent open src/app.py:40-60
orbit-agent mention helper "the schema changed"        # a note to another agent, not a task (it will not ping back)
orbit-agent ask "which test covers the parser?"        # a Fleet helper in this folder; prints its answer
orbit-agent note "found the cause: the cache key ignores the locale"   # to the journal: under today in this week's note
orbit-agent note --new "Projects/Cache bug"                            # a new note; prints its path
orbit-agent wake 30m "check whether the deploy finished"               # wake this session later
orbit-agent notify "Report ready" "Q3 numbers are in"                  # to the user's phone (lock screen); a tap opens this session
orbit-agent remind "daily 08:00" "Standup notes" --title Standup       # a reminder to the phone at its times; no agent wakes
orbit-agent schedule add "weekdays 9am" "summarize last night's CI" --folder ~/proj   # a new session each run
orbit-agent calendar --days 2                                          # the user's meetings (when Calendar is on)
```

## Bots

**A bot is a folder's long-lived main session; its memory lives in the folder,** so it survives compactions, restarts,
a switch to another harness and another machine. Make one with New session → **Bot** (Mac and phone), `orbit-agent
new DIR --bot`, `bot: true` in `POST /api/sessions`, or the session menu's **Make it a bot** (**Stop being a bot**
keeps the files). Wherever sessions are listed, a bot's mark is its agent's logo knocked out of a solid tile in the
agent's colour, and the session lists put a BOT pill in that colour after its name.

- **Files.** `MEMORY.md`: long-term facts still true next week, one dated entry each, ≤200 lines. `HANDOFF.md`:
  progress as Now / Next / Open, ≤15 lines, rewritten whole. Orbit makes each, with a one-line header, only where it is
  absent; it never edits an existing file (`AGENTS.md`, `CLAUDE.md`, the two above). A second bot you make in the
  same folder (allowed, not advised) gets `HANDOFF.<its name>.md`.
- **Its own records.** `AGENTS.md`, `MEMORY.md` and `HANDOFF.md` are every bot's; they need not hold everything. A bot
  whose `AGENTS.md` keeps records of its own (a teacher's student notes, lesson reports, a ledger) keeps them there, in
  their own form, and `MEMORY.md` and the handoff point to them by path rather than copy them: a fact lives in one
  place. The discipline and the checkpoint say so.
- **Injection.** The bot's next request after its process starts (new, resumed, the server restarted), after a
  compaction and after a harness switch carries a short discipline text and both files (plus a request to condense
  when `MEMORY.md` is over 200 lines). The card shows your words and "memory attached". A regular session in a bot's
  folder gets `MEMORY.md` read-only with its first request.
- **Its role** goes in the folder's `AGENTS.md` (or `CLAUDE.md`), yours to write and change as you go. A running
  harness does not read it again (Claude Code: checked), so when it changes while the bot is idle (your editor,
  another session), its new text goes with the bot's next request, once (the card: "its instructions changed"). An
  edit during the bot's own turn is its own doing, or seen by it, and is not sent again. The folders above it up to
  the git root count too (a project's principles, a team's rules: the harness loads them as well), named by path
  (`../../AGENTS.md`).
- **Checkpoints.** Orbit asks the bot to save what is new ("Checkpoint: …"; the answer is `nothing` or what it saved),
  shown as one folded line: idle 3 min with ≥50k new context tokens since the last checkpoint (not right after the
  turn: a lesson or a conversation going on is not held up); idle ≥30 min with ≥1k new (once: idle for days is no
  checkpoint); before a `/compact`, a harness switch (Fork to another harness: the new session becomes the bot) or a
  close, which wait for it (2 min at most); and right after a turn at ≥85% of the model's context window, when the
  harness reports it. Never while a turn runs: it queues behind it. The
  thresholds are constants in `orbit/desk/bots.py`.

## Schedules and Calendar

A schedule sends a request at set times: `every 2h`, `daily 09:00`, `weekdays 9am`, `mon,wed 18:00`, `in 30m`,
`tomorrow 9am`, or a 5-field cron (`cron 0 9 * * 1-5`). It targets a session (reopened if closed), a folder (a new
session each run) or the Fleet (an idle helper). They live in `<data root>/schedules.json`; a run missed while Orbit
was off runs once on start if it is under 6 h late. ⌘⌃S opens Schedules as a main tab (⏎ edit · N new · Space
pause/resume · R run now · O journal · L last run · ⌫ remove · ⌘E menu; More → in the side pane); the dialog sets the
target (a session, a folder, the Fleet), a watch's check command and the guards. Misc lists Calendar and Schedules,
each with what is next.

- **Reminder** (`notify`): sent to the phone's lock screen at its times by the server itself, no agent woken
  (`orbit-agent remind WHEN TEXT`, or Misc → Notifications → Remind me on the phone); a tap opens its session. Each due
  time is sent once per device, also when it fires again after a restart. The phone turns notifications on in Misc →
  Notifications (iPhone: Orbit added to the Home Screen from its HTTPS address, iOS 18.4+ for a tap to open the
  session); the server sends them itself (Web Push, declarative on an HTTPS server; `<state>/push/`: its VAPID keys,
  the devices, what was sent and the push service's answer).
- **Another machine's agents to the phone**: on a server with no phone of its own, `orbit-agent notify` and
  `remind` forward to the server the phone subscribed to: there `orbit push-relay add NAME` prints the command to
  run here (`orbit push-relay upstream URL TOKEN`); that token opens the relay and nothing else.
- **Another machine's session**: a schedule here can wake a session on a remote (`NAME~ID`): the request goes
  through that server, once per due time. With `done_notify` {title, body, fail_if} this server tells the phone
  when the run ends (`…未完成` with why when it failed, stopped, or the answer's first line has `fail_if`); a run
  still going when the server stops is followed again after it starts. `expires` turns a schedule off after a date.
- **Watch**: `orbit-agent schedule watch --every 30s --check CMD TEXT` runs CMD on its interval with no agent and no
  cost; each line it prints is an event (JSON with an `id`, or text). Only new events wake the agent, with TEXT and the
  events; the first run only learns what is there (`--include-existing` to act on it). `schedule check ID` tries it.
- **Journal**: a repeating job has `<data root>/jobs/<id>.md`; every run is told to read it first and append what it
  did, so a wake-up knows the last run without the session's context (`schedule journal ID`).
- **Guards**: at most `--max N` agent runs a day (default 24), none after `--until HH:MM`; an agent wakes once a
  minute at most (a watch may check every 10 s).
- **Agents schedule themselves**: the `[orbit]` line and the orbit-agents skill tell every agent about `wake`,
  `schedule add` and `schedule watch`, and to schedule its own follow-ups instead of asking to be reminded.

Calendar is read-only and off until you turn it on (⌘, Settings). It reads macOS Calendar through a small EventKit
helper compiled on first use (`swiftc`, into `<state dir>/bin/`); macOS asks once for Calendar access.

- **⌘⌃C** opens it as a main tab (the side pane stays free for a session: **Attach session ▾**, or Prep's helper):
  today and tomorrow (W: a week, paged with ⌥← ⌥→), the header counting real meetings (`today 3 · tomorrow 2`),
  ↗ Calendar.app, ↻ refresh.
- **One 44px row per meeting**: `09:00–09:30`, the organizer's initial, the title, `now` / `overlap`,
  `organizer · accepted/total`, Join. The current or next meeting has an accent bar; past ones are dimmed. Blocks (all
  day, declined, canceled, free, untitled, `TEAM:TEAM`-style placeholders, your own blocks with no one invited) hide
  behind each day's `N blocks` (B).
- **A meeting opens in place** (→ or a click; ← closes; several can be open): its people (accepted: a green ring,
  declined: struck through), the invitation (collapsed, links work), up to 4 related sessions (a word of its title in
  a session's name or last answer; a click opens it beside), ✨ Prep · Copy link. The opened meeting the cursor is on
  shows its **note** under it (`Meetings/<date> <title>.md`, made with a header: when, organizer, who, the link),
  read-only; ⏎ writes it (Markdown editor, autosaved), Esc goes back to the list (again: to the session beside).
- **Prep** (P, ✨ Prep, the reminder, ⌘E): a Fleet helper prepares you, read-only (topic, who will ask what as a
  table, open items, links to sessions and files); it opens beside, and its brief is appended to the note as
  `## Prep · <helper>, <time>`, merged into an open editor without moving your cursor.
- **Status bar**: the current or next meeting with a countdown chip (`25m`, `soon` at 10 min, `now`); a click or
  ⌘⇧C lists today's and tomorrow's (⏎ opens it in the Calendar, ⌘⏎ joins).
- **Reminder**: 10 minutes before, once: a floating note (Join · ✨ Prep · Open · ×, gone after 10 min) and a macOS
  notification.

`$ORBIT_CALENDAR_BIN` replaces the helper (tests use `tests/fake_calendar.py`).

## Integrations

Orbit has no plugin system (removed in 0.2.0); a build adds its own page code, views, panel tabs and server routes
through the extension points ([builddoc/features/build.md](../builddoc/features/build.md)). A chat bridge or a webhook
needs none: anything holding the token can send a request through the HTTP API with an origin (`{"label", "url"?,
"data"?}`), shown as "via …" on the card; its agent is told where its answer goes.

## Run without the app

```sh
uv run python -m orbit            # http://127.0.0.1:8770/ (state in ~/.orbit)
uv run python -m orbit --port 8771 --state-dir /tmp/orbit-state
```

`$ORBIT_CLAUDE_BIN`, `$ORBIT_CODEX_BIN`, `$ORBIT_AGY_BIN` and `$ORBIT_OPENCODE_BIN` override the `claude`, `codex`, `agy`
and `opencode` commands (tests point them at `tests/fake_claude.py`, `tests/fake_codex.py`, `tests/fake_agy.py` and
`tests/fake_opencode.py`; `$ORBIT_OPENCODE_DB` at the fake's store instead of OpenCode's own).

## Test

```sh
uv run python -m unittest discover -s tests -v
```

CI (`.github/workflows/test.yml`) runs them on macOS and Linux for every push. The version is `__version__` in
`orbit/__init__.py` (`orbit --version`); what changed is in [CHANGELOG.md](../CHANGELOG.md).

## Layout

| Path | Role |
|---|---|
| `orbit/server/` | The orbit server: `handler.py` (Host / Origin / token guards, the GET and POST routes), `streams.py` (SSE), `forward.py` (another machine's sessions, files, shells), `sharing.py` (listening for other machines), `support.py`, `run.py` (`make_server`, `main`) |
| `orbit/desk/` | Sessions, request queues, cards (rebuilt from the harness's own transcript): `desk.py` (state, events, lifecycle), `session.py`, `driving.py`, `requests.py`, `groups.py`, `fleet.py`, `agents.py` |
| `orbit/drivers/` | One adapter per harness, all on one engine: `base.py` (the contract; Orbit session → harness conversation ids), `process.py` (the engine: the process, the request's life, Stop, a process that dies), `claude.py` (one long-lived `claude -p --input-format stream-json` per session), `codex.py` (`codex exec --json [resume\|fork]` per request; history from rollouts), `agy.py` (stream-json; history from its SQLite store), `opencode.py` (one `opencode serve` per session: HTTP + its SSE event stream; history and Resume read-only from its SQLite store), `acp.py` (any ACP agent configured in `~/.orbit/acp-agents.json`: JSON-RPC on stdio; history kept by Orbit), `external.py` (conversations started in a terminal), `protocol.py` (any harness that speaks the Orbit Harness Protocol) |
| `orbit/machines/` | `remote.py` (the token, the remotes registry), `federation.py` (other servers' sessions, files and shells as this one's: `NAME~ID`, `/@NAME/…`) |
| `orbit/harness_server/` | The Harness Server: a daemon (stdlib only) that runs the agent processes and journals their output, so they outlive a restart of the server; `client.py` (the launcher the drivers spawn through) |
| `orbit/workspace/` | `files.py` (tree, read / save, ± Review), `notes.py` (the vault, wiki links, week note), `skills.py` |
| `orbit/services/` | `schedule.py`, `calendar.py` (via `helpers/calendar.swift`), `usage.py` (plan usage), `shell.py` (the ⌘J shells on a pty), `keys.py` (Orbit's own API keys), `live/` (GPT Live voice calls: `session.py` the call, `ws.py` a stdlib websocket client) |
| `orbit/cli/` | `orbit.py` (the `orbit` command), `agent.py` (`orbit-agent`); launched by `cli/orbit` and `cli/orbit-agent` |
| `orbit/home.py` | `~/.orbit` (moved once from the old `~/.aide`, a link left behind) |
| `web/index.html` | The page's markup; it loads `web/styles/*.css` and `web/src/*.js` (plain scripts sharing one scope, in order: `core`, `markdown`, `state`, … `main` boots) |
| `web/src/` | The UI by feature: `fileicons` (file-type and folder icons), `msglist` (a conversation's message list), `lineedit` (Emacs keys in one-line fields), `cards`, `composer`, `attach`, `tabs`, `files`, `find`, `notes`, `left`, `side`, `review`, `schedules`, `settings`, `modal`, `finder`, `machines`, `shell`, `commands`, `keys`, `live` (the server's events), `voice` (a GPT Live call), `main` |
| `web/styles/` | `base` (tokens), `layout`, `conversation`, `editor`, `side`, `panels`, `dialogs`, `settings`, `embed` |
| `web/vendor/` · `web/cm/` | markdown-it, highlight.js, KaTeX, xterm.js and the CodeMirror bundle; its sources (`npm install && npm run build` writes `web/vendor/cm.js`) |
| `app/` | Tauri 2 shell: native window (WKWebView), app menu; shows any orbit server, starts this Mac's |
| `cli/` | The launchers (`orbit`, `orbit-agent`) |
| `builddoc/` | The spec (`harness-protocol.md`: how an agent joins as a harness) |

## License

MIT, see [LICENSE](../LICENSE). The libraries bundled in `web/vendor/` keep their own licenses, which sit beside them.
The agents' marks in `web/src/brands.js` (Claude, OpenAI, Gemini) are their owners' trademarks, used only to name each
agent; their SVG paths come from [Simple Icons](https://simpleicons.org) (CC0).
