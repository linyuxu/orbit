# Extension points: what a build adds without editing Orbit's files

**A build (a fork or an in-house variant) adds its own page code, styles and server routes through a fixed set of hooks,
so merging Orbit's changes never conflicts with it.** Req #55 asked for them, #73 named the exact list: every merge
conflict a build had was at one of these points (a script tag in `index.html`, an event type in `live.js`, a tab in
`left.js`). The page side is `web/src/ext.js`, the server side `orbit/server/build.py`; tests in
`tests/test_ui_build.py` and `tests/test_extension_points.py` (`BuildTest`).

## Where a build's files are

| | In this checkout | Kept outside it (`$ORBIT_BUILD=DIR`) |
|---|---|---|
| Page scripts and styles | `web/build/*.js`, `*.css` | `DIR/web/*.js`, `*.css` |
| Server modules | `orbit/build/*.py` | `DIR/server/*.py` |
| Their packages | `orbit/build/requirements.txt` | `DIR/server/requirements.txt` |

The server puts the scripts in the page after Orbit's own and before `main.js` starts it, and the styles at the end of
`<head>`, each in name order (`10-base.js` before `20-inbox.js`); they are served at `/build/<name>`. The page is the
desktop page and every side tab's (a side tab is the same page); the phone's (`/m/`) has no build code.

A server module (a leading `_` is skipped: a helper the others import) is imported once as the server starts, in name
order, before the Desk restores its sessions. One that fails to import, or whose hook raises, is skipped and logged
(`orbit build: …` on stderr); Orbit starts anyway.

`requirements.txt` is installed (`uv pip install --target`, else pip) into `<Orbit's home>/build-packages` when the file
changed (a hash beside the packages says which one was), before the modules are imported; that folder goes on
`sys.path` after the standard library's and Orbit's own. Not into the checkout's `.venv`: `uv sync` (the installer, an
update) keeps that to Orbit's lock and would take a build's packages out. A failed install is logged and the server
starts; a module that imports a missing package is skipped.

## Page hooks (`window.orbit`)

A hook that throws is logged as the build's error (`build …` in the page log) and skipped; the page goes on.

| Hook | Where Orbit reads it |
|---|---|
| `registerPanelTab({id, label, order, rows(filter), open(row), menu?(row \| null, at), add?(), addTitle?, placeholder?, focus?(), keys?(e, combo, row), render?(el, {filter})})` | A left panel tab, placed by `order` among Groups 10, Files 20, Notes 30, Misc 40. `rows` returns `[{k, name, hint?, icon?, html?, title?}]`, drawn and moved through as every tab's rows (↑↓ ⏎ ⌘⏎ ⌘E, the typed filter); or `render(el)` draws the panel itself. `menu(null, at)` is the empty space's menu; no `add`, no ＋ button |
| `registerView(prefix, {title(path), icon?, mount(path, el), menu?(path)})` | A tab whose path starts with `prefix`, in the main pane or beside: `openFile("<prefix>…")` opens it. `mount` draws into an empty element each time the tab shows and may return a function called when it leaves. `menu` returns items for the tab's menu, between Open in side tab and Move to / Close |
| `registerFinderTab({name, search(q, side) \| items(side), empty?})` | A ⌘P tab after Orbit's; items as the finder's (`label`, `detail`, `icon`, `run`) |
| `registerUrlLead((q, side) => items)` | ⌘P's first items for what is typed; a build's items replace Orbit's (open as a tab, beside) when it returns any |
| `onLiveEvent(type, fn)` | Every server event of that `t`, before Orbit's own handling. The server sends one with `desk.broadcast({"t": type, …})` |
| `registerSessionMenu(session => items)` | A session's menu (its tab's, the list's), after Rename: menu items `{label, run(), key?, sub?}`; `[]` adds none. Not asked for another machine's session, a Fleet helper, or in a side tab. The build owns what an item does (e.g. its own route, `register_routes`) |
| `registerQuoteSource(() => q)` | ❝ Quote's source, before Orbit's: `{text, ref, at()}`; `null` when it is the build's view with nothing selected; `undefined` when it is not the build's |
| `calendar.people = names => {name: {avatar}}` (or a Promise) | A meeting's people's pictures, asked once per name; the Calendar is drawn again when they come |
| `calendar.related = event => [{label, title?, run(event)}]` | More chips under an opened meeting's Related |
| `calendar.prepContext = event => text` (or a Promise) | More for the agent that preps the meeting (Prep): appended to its request as "More context" (6000 characters at most) |

## Server hooks (a module's functions)

| Hook | What it does |
|---|---|
| `register_drivers(drivers)` | Before the Desk restores its sessions: put the build's harnesses (`Driver` classes) in `drivers` (Orbit's `DRIVERS`, keyed by harness id), so a saved session of one comes back with its driver. An ACP agent needs none of this: an entry in `acp-agents.json` (docs/guide.md, Harnesses) |
| `settings_defaults()` | Before the Desk reads the settings: a dict over Orbit's defaults (`SETTINGS` in `orbit/desk/session.py`), its own keys too (Settings' API takes them). A value of another type than Orbit's default for that key is skipped and logged. What the user set wins: `settings.json` names those keys (`_set`); in a file from before, a value other than Orbit's own default |
| `register_routes(get, post)` | `get(pattern, fn)` and `post(pattern, fn)` add routes: `pattern` is a regex fullmatched on the path, tried after every route of Orbit's (a build cannot shadow one). `fn(req)` gets `req.desk`, `req.match`, `req.query` (each parameter's first value), `req.body` (POST: the JSON object), `req.handler`; what it returns is sent as JSON, `(value, status)` for another status, `None` once it answered through `req.handler`. What it raises is answered 500 with the error. The routes sit behind the same token check as Orbit's |
| `on_start(desk)` | Called once the server is made, after every module's routes; threads it starts should be daemons |

The hooks run in this order: packages, imports, `register_drivers` and `settings_defaults` (all before the Desk), then
`register_routes` and `on_start` (the server made). A test that makes its own server without `prepare()` gets the last
two only (`make_server(…, build=Build.here().prepare())` before `Desk(…)` gets all).
