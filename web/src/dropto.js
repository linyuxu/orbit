"use strict";
/* ===================================================================== where a drag opens what it carries
   One rule for every drag of something that opens: files from Finder (the app's native drop: attach.js orbitDrop),
   the left panel's files, notes, sessions and file tabs (fileops.js, left.js), a main tab (tabs.js). Where it is let go
   decides, and a label by the pointer says what will happen before it is:
   - the tab row: a tab there, at the line shown between the tabs ("Open as tab");
   - the side panel: a new side tab ("Open beside"); over a session beside, files go into its input;
   - with no side panel, the main pane's right quarter, held there a moment: a zone that opens one ("Open beside");
   - the input, an editor: the files' paths into the input, a link (or path) into the editor, as before;
   - the rest of the main pane: a tab ("Open as tab"; a session: "Open").
   A folder (from Finder) shows in the Files panel wherever it goes. The left panel itself is the panel's (a move in
   the tree), so nothing here.

   A browser's drop of files (or the app's of files with no path: a screenshot's thumbnail, a mail's attachment) has
   File objects only (attach.js): the input and an editor take them as before; a tab, beside or the tree get an
   uploaded copy (~/.orbit/uploads/), uploaded as it is let go (src.files, set then).

   src: {kind: "paths", paths, from: "finder" | "panel" | "browser", files?} | {kind: "session", sid} | {kind: "tab", key} (a main tab) |
   {kind: "ftab", path} (a group's file tab in the left panel: a file, or a view). */
const DROP = { zoneAt: 0, place: null };
const dropK = () => (typeof rectScale === "function" ? rectScale() : 1);
function dropEls() {
  let lbl = document.getElementById("droplbl");
  if (!lbl) {
    lbl = Object.assign(document.createElement("div"), { id: "droplbl", hidden: true });
    const caret = Object.assign(document.createElement("div"), { id: "dropcaret", hidden: true });
    const zone = Object.assign(document.createElement("div"), { id: "dropzone", hidden: true });
    zone.innerHTML = `<span>Open beside</span>`;
    document.body.append(lbl, caret, zone);
  }
  return { lbl, caret: document.getElementById("dropcaret"), zone: document.getElementById("dropzone") };
}
/* The place in the tab row at x, y: {index (among allTabKeys), left, top, height} for the line. */
function dropTabSlot(cx, cy) {
  const tabs = [...$("#tabs").querySelectorAll(".tab")], keys = allTabKeys();
  const keyOf = t => t.dataset.sid ? "s:" + t.dataset.sid : "f:" + t.dataset.file;
  for (const t of tabs) {
    const r = t.getBoundingClientRect();
    if (cy >= r.top && cy <= r.bottom && cx < r.left + r.width / 2) return { index: Math.max(0, keys.indexOf(keyOf(t))), left: r.left, top: r.top, height: r.height };
    if (cy < r.top) return { index: Math.max(0, keys.indexOf(keyOf(t))), left: r.left, top: r.top, height: r.height };  // (a row below the pointer's)
  }
  const last = tabs[tabs.length - 1], r = last ? last.getBoundingClientRect() : $("#tabs").getBoundingClientRect();
  return { index: keys.length, left: last ? r.right : r.left, top: r.top, height: r.height || 28 };
}
/* A tab (key "s:…" / "f:…") at index among the group's tabs; a session's order follows on the server. */
function placeTab(key, index) {
  const keys = allTabKeys().filter(k => k !== key);
  keys.splice(Math.max(0, Math.min(index, keys.length)), 0, key);
  S.tabOrder[S.group] = keys; saveUi(); renderTabs();
  if (key.startsWith("s:")) {
    const ss = keys.filter(x => x.startsWith("s:")), nx = ss[ss.indexOf(key) + 1];
    api("POST", `/api/sessions/${key.slice(2)}/move`, { before: nx ? nx.slice(2) : null }).catch(e => toast(e.message));
  }
}
/* A dropped path: a folder shows in the Files panel; a file opens (beside, or as a tab at a place in the row). */
async function openDropped(p, { beside = false, index = null } = {}) {
  let d = null;
  try { d = await api("GET", `/api/resolve?ref=${encodeURIComponent(p)}&cwd=${encodeURIComponent(ctxRoot() || "")}&dirs=1`); } catch (e) { toast(e.message); return; }
  if (!d || !d.path) { toast(`No such file or folder: ${p}`); return; }
  if (d.dir) { if (!S.left.shown) { S.left.shown = true; applyLeft(); } revealFolder(d.path, ""); return; }
  if (beside) { openSide({ kind: "file", path: d.path, ...(d.root ? { root: d.root } : {}) }); return; }
  openFile(d.path, { pinned: true });
  if (index != null) placeTab("f:" + d.path, index);
}
const sideFrameNow = () => S.side ? FRAMES.get(S.side.id) : null;
/* What letting go at cx, cy (client coordinates) would do with src: {label, run(), caret?, zone?, side?, input?,
   editor?} or null (nothing: the left panel's own, or no place for it). */
function dropPlace(cx, cy, src) {
  if (EMBED || modal) return null;
  const el = document.elementFromPoint(cx, cy);
  if (!el || el.closest("#lsplit, .menu, .dialog")) return null;
  const paths = src.kind === "paths" ? src.paths : [], browser = src.from === "browser";
  const withPaths = fn => browser ? () => dropUpload(src.files || []).then(ps => ps.length && fn(ps)) : () => fn(paths);
  if (el.closest("#left")) {  // the panel's own; files from outside over Files or Notes: copied into the folder there
    const notes = S.left.tab === "notes" && S.vault;
    if (!paths.length || src.from === "panel" || !(notes || S.left.tab === "files") || typeof opsFolder !== "function") return null;
    if (!notes && browser) return null;  // (the Files tree's own drop: fileops.js uploadInto)
    let dir = opsFolder(opsRowAt(el));
    if (notes && !(dir && (dir === S.vault || dir.startsWith(S.vault + "/")))) dir = S.vault;
    return dir ? { label: `Copy into ${basename(dir)}`, run: browser ? () => uploadInto(dir, src.files || []) : () => runTransfers(paths, dir, false) } : null;
  }
  const path = src.kind === "tab" && src.key.startsWith("f:") ? src.key.slice(2) : src.kind === "ftab" ? src.path : "";
  const sid = src.kind === "session" ? src.sid : src.kind === "tab" && src.key.startsWith("s:") ? src.key.slice(2) : "";
  const beside = () => {  // what a side tab gets
    if (paths.length) return withPaths(ps => ps.forEach(p => openDropped(p, { beside: true })));
    // (a main tab moves beside: out of the row first, so it opens beside the tab in front then; each main tab has its own side)
    if (path && !isWebTab(path)) return () => { if (src.kind === "tab") closeFile(path); openSide({ kind: "file", path }); };
    if (sid) return () => openSide({ kind: "session", sid });
    return null;
  };
  // the tab row (the lead aside)
  if (el.closest("#titlebar") && !el.closest("#titlebar > .lead") && src.kind !== "tab") {
    const slot = dropTabSlot(cx, cy);
    const run = paths.length ? withPaths(ps => ps.forEach((p, i) => openDropped(p, { index: slot.index + i })))
      : sid ? async () => {
        const s = S.sessions.get(sid);
        if (s && s.group !== S.group) { try { await api("POST", `/api/sessions/${sid}/update`, { group: S.group }); } catch (e) { toast(e.message); return; } }
        switchTo(sid, { group: S.group }); placeTab("s:" + sid, slot.index);
      } : path ? () => { openFile(path, { pinned: true }); placeTab("f:" + path, slot.index); } : null;
    return run ? { label: "Open as tab", run, caret: slot } : null;
  }
  // the side panel
  const side = $("#side");
  if (S.side && !side.hidden && el.closest("#side")) {
    const fr = sideFrameNow();
    if (paths.length && S.side.kind === "session" && !el.closest(".shead") && fr) {
      return { label: "Add to its input", side: true, run: () => { try { if (browser) fr.contentWindow.attachFiles(src.files || []); else fr.contentWindow.insertPaths(paths); } catch {} } };
    }
    const run = beside();
    return run ? { label: "Open beside", side: true, run } : null;
  }
  // no side panel: the main pane's right quarter, held a moment
  const mc = $("#maincol").getBoundingClientRect();
  if (!S.side && el.closest("#maincol") && cx > mc.right - mc.width / 4) {
    const run = beside();
    if (run) {
      if (!DROP.zoneAt) DROP.zoneAt = Date.now();
      if (Date.now() - DROP.zoneAt >= 300) return { label: "Open beside", zone: true, run };
      return { label: "", wait: true, run: null };
    }
  }
  DROP.zoneAt = 0;
  if (!el.closest("#maincol")) return null;
  if (paths.length) {
    if (src.from !== "panel" && el.closest("#fbody .cm-editor") && S.file && EDITORS.get(S.file) && EDITORS.get(S.file).ed) {
      const ed = EDITORS.get(S.file), file = S.file;
      return { label: ed.ed.markdown ? "Insert link" : "Insert path", editor: true,
               run: () => dropIntoEditor(file, ed.ed.posAt(cx, cy), browser ? (src.files || []).map(f => ({ file: f })) : paths.map(s => ({ src: s }))) };
    }
    if (el.closest("#sessview") && S.current && !S.file) return { label: "Add to input", input: true, run: () => browser ? attachFiles(src.files || []) : insertPaths(paths) };
    return { label: browser ? "Open a copy as tab" : "Open as tab", run: withPaths(ps => ps.forEach(p => openDropped(p))) };
  }
  if (src.kind === "session") return { label: "Open", run: () => switchTo(sid) };
  if (src.kind === "tab") return null;
  return path ? { label: "Open as tab", run: () => openFile(path, { pinned: true }) } : null;
}
/* A browser's files, uploaded (the session's machine's ~/.orbit/uploads/): their paths there. */
async function dropUpload(files) {
  const out = [];
  for (const f of files) {
    try { out.push(uploaded(await api("POST", uploadPath(), { name: f.name || "dropped", data: await fileB64(f) }))); }
    catch (e) { toast(`${f.name || "File"}: ${e.message}`); }
  }
  if (out.length) toast(out.length === 1 ? `A copy of ${files[0].name}: a browser does not give the file's own path` : `Copies of ${out.length} files: a browser does not give their own paths`);
  return out;
}
/* Show what letting go there would do (null: nothing). */
function dropShow(place, cx, cy) {
  const { lbl, caret, zone } = dropEls(), k = dropK();
  DROP.place = place && !place.wait ? place : null;
  lbl.hidden = !(place && place.label);
  if (!lbl.hidden) { lbl.textContent = place.label; lbl.style.left = (cx / k + 14) + "px"; lbl.style.top = (cy / k + 16) + "px"; }
  caret.hidden = !(place && place.caret);
  if (!caret.hidden) { const c = place.caret; Object.assign(caret.style, { left: (c.left / k - 1) + "px", top: (c.top / k + 2) + "px", height: (c.height / k - 4) + "px" }); }
  const mc = $("#maincol").getBoundingClientRect();
  zone.hidden = !(place && place.zone);
  if (!zone.hidden) Object.assign(zone.style, { left: ((mc.right - mc.width / 4) / k) + "px", top: (mc.top / k) + "px", width: (mc.width / 4 / k) + "px", height: (mc.height / k) + "px" });
  $("#side").classList.toggle("droptgt", !!(place && place.side));
  $("#composer").classList.toggle("drop", !!(place && place.input));
  $("#fbody").classList.toggle("drop", !!(place && place.editor));
}
function dropEnd() { DROP.zoneAt = 0; dropShow(null, 0, 0); document.body.classList.remove("odrag"); }
/* A drag of ours over the page at cx, cy: what it would do, shown; true when there is a place. */
function dropOver(cx, cy, src) { const p = dropPlace(cx, cy, src); dropShow(p, cx, cy); return !!(p && p.run); }
/* Let go: the place shown last runs. true when something ran. */
function dropLet(cx, cy, src) {
  const p = dropPlace(cx, cy, src) || DROP.place;
  dropEnd();
  if (!p || !p.run) return false;
  p.run();
  return true;
}
