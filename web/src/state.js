"use strict";
/* ===================================================================== state */
const S = {
  sessions: new SessionMap(),     // open sessions (a muted group's left out of its iteration: muted.js), in tab order (the server's order)
  groups: [],                     // [{id, name}] in left-panel order
  cards: new Map(),               // sid → [card], loaded on first view
  cardState: new Map(),           // "sid:cid" → last seen state (notifications)
  current: LS.get("current", null),   // the session tab of this group (the folder files belong to)
  file: LS.get("file", null),         // the main tab is this file (null: the session)
  group: LS.get("group", null),   // the group whose tabs the title bar shows
  groupFolders: LS.get("groupFolders", {}), // linked group → selected folder; the group root by default
  lastTab: LS.get("lastTab", {}), // group → "s:<sid>" | "f:<path>"
  ftabs: LS.get("ftabs", {}),     // group → [{path, pinned}]
  tabOrder: LS.get("tabOrder", {}), // group → ["s:<sid>" | "f:<path>"]: sessions and files mixed, as the user arranged them
  closedFiles: LS.get("closedFiles", []),  // [{path, t, gid}] for ⌘⇧T
  openSteps: new Set(),
  machines: [],                  // other machines: [{name, ok, error}] (Settings → Machines)
  machine: LS.get("machine", ""), // the Groups panel shows every machine ("") or one ("local", NAME)
  closedSteps: new Set(),         // running cards whose steps the user folded
  atEnd: true,
  pendingScroll: null,
  drafts: LS.get("drafts", {}),
  zoom: LS.get("zoom", ZOOM_DEFAULT),
  hist: [], histPos: -1,          // visited tabs (⌘- ⌘=): {k: "s:<sid>" | "f:<path>", g: its group} (tabs.js)
  recent: LS.get("recent", []),   // [{id: "s:…"|"f:…", t}] (⌘R)
  notes: LS.get("notes", []),
  unread: new Set(LS.get("unread", [])),
  left: LS.get("left", { shown: false, tab: "sessions", w: 240 }),
  follow: LS.get("follow", true),
  filter: "",
  pcursor: null,
  expanded: LS.get("expanded", {}),  // root → [dir] unfolded in the Files tree
  trees: new Map(),               // root → {files, status, git, branch, at, index, dirty}
  sides: LS.get("sides", {}),     // main tab key → {list: [spec], i}: that tab's side tabs and the shown one
  legacySide: LS.get("side", null), // a single side tab saved before side tabs were per main tab
  tabFocus: LS.get("tabFocus", {}), // main tab key → "main" | "side": where the keyboard was in it
  shownKey: null,                 // the main tab key the page shows now
  sideW: LS.get("sideW", 0.45),
  review: { count: 0, root: null, git: false },
  vault: null,                    // the notes vault folder (absolute)
  noteNames: [],                  // note names for [[ completion
  reveal: null,                   // {path, line}: put the cursor on this line once the file shows
  harnesses: [{ id: "claude", label: "Claude Code", models: [] }],  // what /api/harnesses says a session can run
  editing: null,                  // {sid, cid}: the request being edited (✎); sending replaces it
};
const cur = () => S.sessions.get(S.current);
/* The side tab the pane shows: the current main tab's chosen one ({kind, sid?, path?, root?, url?, id}) or null. */
Object.defineProperty(S, "side", { get() { const e = sideEntry(); return e && !e.hidden && e.list[e.i] || null; } });  // (hidden: kept, not shown)
const harnessLabel = id => (S.harnesses.find(h => h.id === id) || { label: id }).label;
const ACTIVE = new Set(["thinking", "running"]);
const groupName = gid => (S.groups.find(g => g.id === gid) || { name: "?" }).name;
/* Groups are a tree (orbit/desk/groups.py): {id, name, parent?}; a group's children are those whose parent it is, in
   list order. GROUP_DEPTH levels at most. */
const GROUP_DEPTH = 3;
const groupOf = gid => S.groups.find(g => g.id === gid);
const groupKids = parent => S.groups.filter(g => (g.parent || "") === (parent || ""));
const topGroups = () => groupKids("");
function groupDepth(gid) { let n = 0, g = groupOf(gid); while (g) { n++; g = g.parent ? groupOf(g.parent) : null; } return n; }
function groupHeight(gid) { return 1 + Math.max(0, ...groupKids(gid).map(c => groupHeight(c.id))); }
function groupDescendants(gid) { return groupKids(gid).flatMap(c => [c.id, ...groupDescendants(c.id)]); }
/* "Work › Orbit › Release". */
function groupPath(gid, sep = " › ") {
  const names = []; let g = groupOf(gid);
  while (g && names.length < 8) { names.unshift(g.name); g = g.parent ? groupOf(g.parent) : null; }
  return names.length ? names.join(sep) : "?";
}
/* Every group, a parent before its children: [{g, depth (0 = top)}]. */
function groupTree(parent = "", depth = 0) { return groupKids(parent).flatMap(g => [{ g, depth }, ...groupTree(g.id, depth + 1)]); }
/* Menu items for every group, indented under its parent (⌘1… on the top ones); machine: only that machine's ("" =
   this one's: a session and a group stay on their machine). */
function groupMenuItems(run, { current = "", disabled = () => false, machine, mutedOff = false } = {}) {  // (mutedOff: a muted group not picked)
  const tops = topGroups(), heads = machine === undefined && (S.machines || []).length > 0;  // (several machines: each one's groups under its name)
  const ms = machine === undefined ? ["", ...(S.machines || []).map(m => m.name)] : [machine];
  const item = ({ g, depth }) => {
    const i = depth ? -1 : tops.indexOf(g), pad = depth + (heads ? 1 : 0), muted = groupMuted(g.id);  // (muted.js: greyed)
    return { label: g.name, iconHtml: (pad ? `<span style="display:inline-block;width:${pad * 16}px"></span>` : "") + groupMark(g.id, 14),
             key: g.id === current ? "current" : muted ? "muted" : !heads && i >= 0 && i < 9 ? `⌘${i + 1}` : "",
             dim: muted, disabled: g.id === current || (muted && mutedOff) || disabled(g), run: () => run(g.id) };
  };
  return ms.flatMap(m => {
    const own = groupTree().filter(({ g }) => (g.remote || "") === m).map(item);
    return heads && own.length ? [{ label: machineLabel(m), disabled: true, iconHtml: I(m ? "server" : "monitor", 13) }, ...own] : own;
  });
}
/* Other machines (from the server): their sessions carry "remote": NAME and sit in this server's groups. The
   Groups panel can show one machine only (S.machine: "" every machine, "local" this one, or NAME). */
const machineOk = s => !S.machine || (S.machine === "local" ? !s.remote : s.remote === S.machine);
const machineUp = name => !(S.machines || []).some(m => m.name === name && !m.ok);
/* A machine's name as the user gave it (Settings → Machines: any case, spaces); its key (`name`) names its ids. */
const machineLabel = name => !name ? "This Mac" : ((S.machines || []).find(m => m.name === name) || {}).label || name;
const groupMachine = gid => ((groupOf(gid) || {}).remote) || "";  // "" = this machine
/* Where a group is, as lists name it: "Betsy › Learning › Physics" when there are several machines, else its path. */
const groupPlace = gid => (S.machines || []).length && groupOf(gid) ? `${machineLabel(groupMachine(gid))} › ${groupPath(gid)}` : groupPath(gid);
/* Every group in the Groups panel's order: this machine's tree, then each other machine's (S.machines' order). */
function groupsInOrder() {
  const ms = ["", ...(S.machines || []).map(m => m.name)];
  return ms.flatMap(m => groupTree().filter(({ g }) => (g.remote || "") === m).map(({ g }) => g));
}
/* Sessions in the Groups panel's order: by machine, then by their group's place in it (the rest: as they came). */
function sessionsInOrder(list) {
  const at = new Map(groupsInOrder().map((g, i) => [g.id, i])), ms = ["", ...(S.machines || []).map(m => m.name)];
  const rank = s => [Math.max(0, ms.indexOf(s.remote || "")), at.has(s.group) ? at.get(s.group) : 1e6];
  return list.map((s, i) => ({ s, i, r: rank(s) })).sort((a, b) => a.r[0] - b.r[0] || a.r[1] - b.r[1] || a.i - b.i).map(x => x.s);
}
const machineTag = s => s && s.remote ? `<span class="mtag${machineUp(s.remote) ? "" : " off"}" title="${machineUp(s.remote) ? `On ${esc(machineLabel(s.remote))}` : `${esc(machineLabel(s.remote))} is unreachable`}">${esc(machineLabel(s.remote))}</span>` : "";
const inView = (s, gid = S.group) => s.group === gid;
/* Folder-linked groups retain their server group ID; each directory is a separate session view. */
function groupViewFolder(gid = S.group) {
  const root = groupOf(gid)?.link?.root || "", selected = S.groupFolders[gid];
  return root && inFolder(selected || "", root) ? selected : root;
}
function selectGroupFolder(gid, folder) {
  const root = groupOf(gid)?.link?.root;
  if (root) S.groupFolders[gid] = inFolder(folder || "", root) ? folder : root;
}
function tabIds(gid = S.group) {
  const folder = groupViewFolder(gid);
  return [...S.sessions.values()].filter(s => inView(s, gid) && (!folder || s.cwd === folder)).map(s => s.id);
}
const fileTabs = (gid = S.group) => (S.ftabs[gid] = S.ftabs[gid] || []);
const tabKey = () => S.file ? "f:" + S.file : S.current ? "s:" + S.current : null;
/* The folder the Files tree, ⌘P Files and ± Review work in: the session tab's folder. */
/* The tree follows what is in front: the session's folder, or, for a file outside it (a note, another repo), that
   file's own root: the vault for a note, its git repo, else its folder. */
const FILE_ROOTS = new Map();  // folder → root, learned from the server
function fileRoot(path) {
  if (S.vault && path.startsWith(S.vault + "/")) return S.vault;
  const dir = dirname(path);
  if (FILE_ROOTS.has(dir)) return FILE_ROOTS.get(dir);
  FILE_ROOTS.set(dir, dir);
  api("GET", "/api/file-root?path=" + encodeURIComponent(path)).then(r => {
    if (!r.root || r.root === dir) return;
    FILE_ROOTS.set(dir, r.root);
    if ((S.file === path || (S.side && S.side.path === path)) && S.left.shown && S.left.tab === "files") { refreshTree(panelRoot()); if (S.follow) followPanel(); renderLeft(); }
  }).catch(() => {});
  return dir;
}
const inFolder = (p, root) => !!root && (p === root || p.startsWith(root.replace(/\/$/, "") + "/"));
/* A view tab: a main tab like a file's, showing one of Orbit's own views (orbit:calendar) instead of a file. */
const VIEWS = { "orbit:calendar": { kind: "calendar", title: "Calendar", icon: "calendar" },
                "orbit:schedules": { kind: "schedules", title: "Schedules", icon: "clock" } };
const isView = p => typeof p === "string" && (Object.prototype.hasOwnProperty.call(VIEWS, p) || isWebTab(p) || !!extView(p));  // (a site: webtab.js; a build's view: ext.js)
const viewInfo = p => isWebTab(p) ? webTabInfo(p) : extView(p) ? extViewInfo(p) : VIEWS[p];
const ctxRoot = () => EMBED && EMBED.root && S.file && S.file.startsWith(EMBED.root + "/") ? EMBED.root  // a side tab's own repo
  : isView(S.file) ? (cur() ? cur().cwd : null)
  : S.file && !(cur() && (inFolder(S.file, cur().cwd) || inFolder(S.file.replace(/^\/private/, ""), cur().cwd.replace(/^\/private/, "")))) ? fileRoot(S.file)
  : cur() ? cur().cwd : S.file ? dirname(S.file) : null;
/* What the keyboard is on (follow follows it): a side tab that has it (its file, its session's folder, its review's
   folder), else the main tab (its file, its session's folder). {path?, root, sid?, side?} */
/* Which pane had the keyboard last, the main tab or a side tab: going from a side tab to the left panel passes the
   main page for a moment (a click on the panel does not focus it at once); only the keyboard landing in the main pane
   (its input, its editor, its conversation) makes it the main tab again. */
const LAST_PANE = { side: false };
function focusCtx() {
  const inMain = () => { const a = document.activeElement, p = document.getElementById("pane"); return !!(a && p && p.contains(a)); };
  const sideOn = !EMBED && typeof sideFocused === "function" && (sideFocused() || (LAST_PANE.side && !inMain()));
  const sp = sideOn ? S.side : null;
  if (sp && sp.kind === "file" && sp.path) return { path: sp.path, root: fileRoot(sp.path), side: true };
  if (sp && sp.kind === "session" && S.sessions.has(sp.sid)) return { root: S.sessions.get(sp.sid).cwd, sid: sp.sid, side: true };
  if (sp && sp.kind === "review" && sp.root) return { root: sp.root, side: true };
  return { path: S.file && !isView(S.file) ? S.file : null, root: ctxRoot(), sid: S.file ? null : S.current };
}
const isNote = p => !!(S.vault && p && p.startsWith(S.vault + "/") && /\.md$/i.test(p));
const noteTitle = p => basename(p).replace(/\.md$/i, "");
/* The folder the left panel's tree shows: the vault on the Notes tab, else the session's folder. */
const panelRoot = () => S.left.tab === "notes" ? S.vault : ctxRoot();

function setSessions(list, groups) {
  S.sessions = new SessionMap(list.filter(s => !s.closed).map(s => [s.id, s]));
  if (groups) S.groups = groups;
  if (EMBED) { if (EMBED.sid) S.current = EMBED.sid; return; }
  const asked = PARAMS.get("session");  // ?session=ID: opened on that session (a remote's page opened from another machine)
  if (asked && !setSessions.done && S.sessions.has(asked)) {
    setSessions.done = true;
    S.group = S.sessions.get(asked).group || S.group; S.current = asked;
    selectGroupFolder(S.group, S.sessions.get(asked).cwd);
  }
  if (!S.groups.some(g => g.id === S.group)) S.group = S.groups[0] ? S.groups[0].id : null;
  if (S.current && S.sessions.get(S.current)?.group === S.group && !S.groupFolders[S.group]) selectGroupFolder(S.group, S.sessions.get(S.current).cwd);
  if (!S.sessions.has(S.current) || !tabIds().includes(S.current)) {
    const want = String(S.lastTab[S.group] || "");
    const sid = want.startsWith("s:") ? want.slice(2) : want.startsWith("f:") ? null : want;
    S.current = sid && tabIds().includes(sid) ? sid : (tabIds()[0] || null);
  }
  if (S.file && S.file !== HOME && !fileTabs().some(t => t.path === S.file)) S.file = null;  // (a group's home is no file tab: kept)
}
function saveUi() {
  if (EMBED) return;
  LS.set("groupFolders", S.groupFolders);
  LS.set("current", S.current); LS.set("file", S.file); LS.set("group", S.group); LS.set("lastTab", S.lastTab);
  LS.set("left", S.left); LS.set("follow", S.follow); LS.set("ftabs", S.ftabs); LS.set("tabOrder", S.tabOrder); LS.set("sides", S.sides); LS.set("tabFocus", S.tabFocus); LS.set("sideW", S.sideW);
  LS.set("expanded", S.expanded); LS.set("closedFiles", S.closedFiles);
  if (typeof layoutChanged === "function") layoutChanged();  // (the tabs: the server's, layout.js)
  reportCtx();
}
