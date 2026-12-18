"use strict";
/* ===================================================================== files: tabs, editors, save, conflicts */
const EDITORS = new Map();  // path → {kind, ed, host, hash, mtime, size, dirty, saving, conflict, timer, version}
const isMdPath = p => /\.(md|markdown|mdown|mkd)$/i.test(p);
function openFile(path, { pinned = false, focus = true, rec = true, keepPreview = false, side = false } = {}) {
  if (side) return openSide({ kind: "file", path });
  if (EMBED && !(EMBED.kind === "file" && EMBED.path === path)) { window.parent.postMessage({ orbit: "open-file", path, pinned }, location.origin); return; }
  saveDraft();
  const ft = fileTabs();
  let t = ft.find(x => x.path === path);
  if (!t) {
    // A preview tab is replaced by the next preview; a pinned one stays.
    const prev = ft.findIndex(x => !x.pinned);
    t = { path, pinned };
    if (!pinned && prev >= 0) {
      const old = ft[prev];
      const ed = EDITORS.get(old.path);
      if (ed && ed.dirty) { old.pinned = true; ft.push(t); }  // never drop unsaved work
      else { ft[prev] = t; disposeEditor(old.path); }
    } else ft.push(t);
  } else if (pinned && !t.pinned && !keepPreview) t.pinned = true;
  S.file = path;
  S.lastTab[S.group] = "f:" + path;
  if (rec) record("f:" + path);
  showCurrent(focus);
}
/* ⌘⌃C: Orbit's own view (the Calendar) as a main tab: opens it, goes to it, or (when it is in front) closes it. */
function toggleView(path) {
  if (S.file === path && !EMBED) { closeFile(path); return; }
  openFile(path, { pinned: true });
}
let FOCUS_ON_LOAD = null;  // a file the keyboard goes into once its editor is there (modal.js focusMain)
function pinFile(path) {
  if (EMBED && EMBED.kind === "file") {  // edited beside: its side tab kept, once (side.js)
    if (!pinFile.told) { pinFile.told = true; try { parent.postMessage({ orbit: "side-pin", path }, location.origin); } catch {} }
    return;
  }
  const t = fileTabs().find(x => x.path === path);
  if (t && !t.pinned) { t.pinned = true; saveUi(); renderTabs(); renderFileHead(); }
}
async function closeFile(path) {
  if (path === HOME) { toast("The home page is the group's own tab: it stays"); return; }
  const ed = EDITORS.get(path);
  if (ed && ed.dirty) {
    const ok = await saveFile(path);
    if (!ok) {
      const go = await confirmDialog({ title: `Close “${basename(path)}” without saving?`, body: "Saving failed or the file changed on disk. Your edits would be lost.", ok: "Close without saving", danger: true });
      if (!go) return;
    }
  }
  const ft = fileTabs(), i = ft.findIndex(x => x.path === path);
  if (i >= 0) ft.splice(i, 1);
  disposeEditor(path);
  if (isWebTab(path)) dropWebFrame(path);
  closeAllSides("f:" + path);
  S.closedFiles = [{ path, t: Date.now() / 1000, gid: S.group }, ...S.closedFiles.filter(f => f.path !== path)].slice(0, 30);
  if (S.file === path) {
    const next = ft[Math.min(Math.max(i, 0), ft.length - 1)];
    S.file = next ? next.path : null;
    S.lastTab[S.group] = S.file ? "f:" + S.file : S.current ? "s:" + S.current : null;
    showCurrent(true);
  } else { saveUi(); renderTabs(); }
}
function disposeEditor(path) {
  const ed = EDITORS.get(path);
  if (!ed) return;
  clearTimeout(ed.timer);
  if (ed.ed) ed.ed.view.destroy();
  if (ed.host) ed.host.remove();
  EDITORS.delete(path);
}
/* Load (once) and show a file in the file view. Editors stay alive while their tab is open (undo survives). */
async function showFile(path) {
  for (const [p, e] of EDITORS) if (e.host) e.host.hidden = p !== path;
  let ed = EDITORS.get(path);
  if (!ed) {
    ed = { kind: "loading", host: document.createElement("div"), dirty: false };
    ed.host.className = "host";
    $("#fbody").appendChild(ed.host);
    EDITORS.set(path, ed);
    renderFileHead();
    try {
      const t0 = performance.now();
      const f = await api("GET", "/api/file?path=" + encodeURIComponent(path));
      const t1 = performance.now();
      mountFile(path, ed, f);
      const ms = performance.now() - t0;
      if (ms > SLOW_MS) logPage("slow", { op: "open file", path, ms: Math.round(ms), fetchMs: Math.round(t1 - t0),
        fetchShare: Math.round((t1 - t0) / ms * 100) / 100, size: f.size });
    } catch (e) {
      ed.kind = "error";
      ed.host.innerHTML = `<div class="empty"><h2>Cannot open ${esc(basename(path))}</h2>${esc(e.message)}</div>`;
    }
  }
  ed.host.hidden = false;
  renderFileHead();
  renderStatus();
  applyReveal(path);
  loadBacklinks(path);
  setTimeout(() => {
    const asked = FOCUS_ON_LOAD === path;  // (focusMain while it loaded: a double-click in the Files panel)
    if (asked) FOCUS_ON_LOAD = null;
    if (S.file === path && ed.ed && !modal && mayFocus() && (asked || (!panelFocused() && !sideFocused() && document.activeElement !== input))) ed.ed.focus();
  }, 0);
}
function mountFile(path, ed, f) {
  ed.kind = f.kind; ed.hash = f.hash; ed.mtime = f.mtime; ed.size = f.size;
  if (f.kind === "text") {
    ed.host.classList.toggle("md", isMdPath(path));
    ed.ed = CM.createEditor({
      parent: ed.host, doc: f.text, path,
      onChange: () => fileEdited(path),
      onOpenLink: url => openDocLink(url, path),
      extraKeys: [{ key: "Mod-s", run: () => { saveCurrent(); return true; } }],
      wiki: isNote(path) ? { open: name => openWiki(name, path), names: () => S.noteNames } : null,
      preview: { resolve: (src, embed) => previewSrc(src, embed, path), inline: previewInline, render: x => renderMd(x),
                 callout: typeof calloutStatus === "function" ? { status: calloutStatus, action: (id, title) => calloutAction(id, title, path) } : null },
      onFiles: (files, pos) => dropIntoEditor(path, pos, files.map(file => ({ file }))),
      zoom: url => openLightbox(url),
    });
    if (typeof isTitledNote === "function" && isTitledNote(path)) mountNoteTitle(path, ed);
    if (typeof fileAsidesLoad === "function" && isMdPath(path) && /orbit:\/\/aside\//.test(f.text)) fileAsidesLoad(path);  // (placeholders: were they sent?)
    applyReveal(path);
    if (!ed.host.dataset.linkmenu) {  // the documents' menu (docmenu.js): a selection, a link, an image; else the system's
      ed.host.dataset.linkmenu = "1";
      ed.host.addEventListener("contextmenu", e => { if (typeof docMenuFile === "function") docMenuFile(e, path, ed); });
    }
  } else if (f.kind === "image") {
    ed.host.innerHTML = `<div class="imgview"><img src="/api/raw?path=${encodeURIComponent(path)}&v=${f.mtime}" alt=""></div>`;
    ed.host.querySelector("img").addEventListener("click", e => openLightbox(e.target.src));
  } else if (f.kind === "pdf") {  // (PDF.js: its text selectable, quoted with its page; pdfview.js)
    pdfView(ed.host, `/api/raw?path=${encodeURIComponent(path)}&v=${f.mtime || ""}`, { ref: agentPath(path) });
  } else {
    ed.host.innerHTML = `<div class="empty"><h2>${f.kind === "too large" ? "Too large to edit here" : "Binary file"}</h2>${bytes(f.size)} · <a href="#" data-ext>Open in the default app</a></div>`;
    ed.host.querySelector("[data-ext]").addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); openExternal(path, "default"); });
  }
}
/* Live preview: where an image source points (a URL, a path beside the document, or a vault embed). */
function previewSrc(src, embed, docPath) {
  if (/^(https?:|data:)/i.test(src)) return src;
  if (embed) return `/api/embed?name=${encodeURIComponent(src)}&from=${encodeURIComponent(docPath)}`;
  let p = src;
  try { p = decodeURIComponent(src); } catch {}
  if (p.startsWith("file://")) p = p.slice(7);
  if (!p.startsWith("/")) {
    const parts = dirname(docPath).split("/");
    for (const seg of p.split("/")) { if (seg === "..") parts.pop(); else if (seg && seg !== ".") parts.push(seg); }
    p = parts.join("/");
  }
  return rawUrl(p);
}
/* A link in a document. A web address (or orbit://) opens as before; a file's (beside the document: relative to its
   folder; ~/…, absolute, file://) opens in Orbit when it is text, else in its default app (a PDF in Preview); a
   folder in the Finder. how: "auto", "orbit" (in Orbit whatever it is: an image, a PDF show here too), "finder". */
const isWebLink = url => /^[a-z][a-z0-9+.-]*:/i.test(url) && !/^file:/i.test(url);
function linkPath(url, docPath) {
  let p = String(url).trim().replace(/^<|>$/g, "");
  if (/^file:/i.test(p)) p = p.replace(/^file:(\/\/(localhost)?)?/i, "");
  p = p.replace(/[?#].*$/, "");  // (a heading or a page in it: the file)
  try { p = decodeURIComponent(p); } catch {}
  if (p === "~" || p.startsWith("~/") || p.startsWith("/")) return p;
  const parts = dirname(docPath).split("/");
  for (const seg of p.split("/")) { if (seg === "..") { if (parts.length > 1) parts.pop(); } else if (seg && seg !== ".") parts.push(seg); }
  return parts.join("/") || "/";
}
async function openDocLink(url, docPath, how = "auto") {
  if (isWebLink(url)) return openUrl(url);
  const p = linkPath(url, docPath);
  if (how === "finder") return openExternal(p, "finder");
  let info;
  try { info = await api("GET", `/api/file?path=${encodeURIComponent(p)}`); }
  catch (e) {
    if (/is a folder/.test(e.message)) return openExternal(p, "default");  // (a folder: the Finder)
    toast(`Cannot open ${tilde(p)}: ${/No such file|not found|no such/i.test(e.message) ? "no such file" : e.message}`);
    return;
  }
  if (how === "orbit" || info.kind === "text") openFile(info.path, { pinned: true });
  else openExternal(info.path, "default");
}
/* A link's menu: a file's (Open · Open in Orbit · Reveal in Finder · Copy path), a web address's (Open · Copy). */
function linkMenu(url, docPath, where) { menu(docLinkItems(url, docPath), where); }  // (the documents' link items: docmenu.js)
/* A table cell: inline Markdown, with [[links]] (`\|` already unescaped) as clickable names. */
function previewInline(text) {
  return md.renderInline(text).replace(/\[\[([^\]]+?)\]\]/g, (_, x) => {
    const [target, alias] = x.split("|");
    return `<span data-wiki="${target.split("#")[0].trim()}">${alias || target}</span>`;
  });
}
function fileEdited(path) {
  const ed = EDITORS.get(path);
  if (!ed || ed.applying) return;  // text the disk already has (an agent's append): not an edit
  const was = ed.dirty;
  ed.dirty = true;
  ed.version = (ed.version || 0) + 1;
  pinFile(path);  // editing pins a preview tab
  clearTimeout(ed.timer);
  ed.timer = setTimeout(() => saveFile(path), 1500);  // auto-save 1.5 s after the last edit
  if (!was) { renderTabs(); renderFileHead(); renderStatus(); }
}
/* Save with the hash the editor started from; a 409 means someone else (often the agent) wrote the file. */
/* One file's saves one after another: two at once sent the same base hash, and the second came back a conflict (the
   disk had the first): an edit saved as an answer was being written, a note turned into a question, was refused. */
function saveFile(path, opts = {}) {
  const ed = EDITORS.get(path);
  if (!ed || !ed.ed) return Promise.resolve(true);
  const run = () => saveFileNow(path, opts);
  return (ed.saveChain = (ed.saveChain || Promise.resolve()).then(run, run));
}
async function saveFileNow(path, { force = false, explicit = false } = {}) {
  const ed = EDITORS.get(path);
  if (!ed || !ed.ed) return true;
  if (!ed.dirty && !force) return true;
  if (ed.conflict && !force) return false;
  clearTimeout(ed.timer);
  const text = ed.ed.getDoc(), version = ed.version;
  // A blank editor must never wipe a file: auto-save skips it, ⌘S asks.
  let allowEmpty = false;
  if (!text && ed.size > 0) {
    logPage("empty save", { path, size: ed.size, explicit });
    if (!explicit) { toast(`Not saved: ${basename(path)} would become empty (⌘S asks)`); return false; }
    if (!(await confirmDialog({ title: `Save “${basename(path)}” empty?`, body: `The editor is empty; the file on disk has ${bytes(ed.size)}. Saving replaces it with nothing.`, ok: "Save empty", danger: true }))) return false;
    allowEmpty = true;
  }
  ed.saving = true; renderStatus();
  try {
    const r = await api("POST", "/api/file", { path, text, base_hash: ed.hash, force, allow_empty: allowEmpty }, { keepalive: true });
    ed.hash = r.hash; ed.mtime = r.mtime; ed.size = r.size; ed.conflict = null;
    if (ed.version === version) ed.dirty = false;  // typed since? stay dirty, the timer saves again
    if (isNote(path)) loadNoteNames();
    return true;
  } catch (e) {
    if (e.status === 409 && e.data && e.data.empty) { toast(`Not saved: ${basename(path)} would become empty`); return false; }
    if (e.status === 409) { ed.conflict = e.data.current || { deleted: true }; return false; }
    toast("Save failed: " + e.message);
    return false;
  } finally {
    ed.saving = false;
    if (EDITORS.get(path) === ed) { renderTabs(); if (S.file === path) renderFileHead(); renderStatus(); }
  }
}
async function saveAll() { await Promise.all([...EDITORS.keys()].map(p => saveFile(p))); }
addEventListener("blur", () => saveAll());  // and on window blur
function saveCurrent() { if (S.file) saveFile(S.file, { force: false, explicit: true }).then(ok => { if (ok) toast("Saved"); else if (EDITORS.get(S.file)?.conflict) toast("Not saved: the file changed on disk"); }); }
/* The third way out of a conflict (builddoc/features/files.md §0): my text goes to "<name> (mine).<ext>" beside the file (a free
   name), the file follows the disk, and the copy opens next to it, so neither version is lost. */
async function saveMineAsCopy(path) {
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  const text = ed.ed.getDoc(), dot = basename(path).lastIndexOf(".");
  const stem = dot > 0 ? basename(path).slice(0, dot) : basename(path), ext = dot > 0 ? basename(path).slice(dot) : "";
  for (let n = 1; n < 100; n++) {
    const copy = `${dirname(path)}/${stem} (mine${n > 1 ? " " + n : ""})${ext}`;
    try {
      await api("POST", "/api/file", { path: copy, text, base_hash: null, create_only: true, allow_empty: true });
      reloadFromDisk(path);
      openFile(copy);
      toast(`Your version is in ${basename(copy)}`);
      return;
    } catch (e) { if (e.status !== 409) { toast(e.message); return; } }
  }
}
function reloadFromDisk(path) {
  const ed = EDITORS.get(path);
  if (!ed) return;
  api("GET", "/api/file?path=" + encodeURIComponent(path)).then(f => {
    if (f.kind === "text" && ed.ed) { ed.ed.setDoc(f.text); ed.hash = f.hash; ed.mtime = f.mtime; ed.size = f.size; }
    ed.dirty = false; ed.conflict = null; clearTimeout(ed.timer);
    applyReveal(path);
    if (S.file === path) loadBacklinks(path);
    renderTabs(); if (S.file === path) renderFileHead(); renderStatus();
  }).catch(e => toast(e.message));
}
/* Watch open files: unchanged buffers follow the disk silently; edited ones get the conflict banner. */
async function pollFiles() {
  const paths = [...EDITORS.entries()].filter(([, e]) => e.kind === "text" || e.kind === "image").map(([p]) => p);
  if (!paths.length || document.hidden) return;
  let st;
  try { st = await api("POST", "/api/stats", { paths }); } catch { return; }
  for (const p of paths) {
    const ed = EDITORS.get(p), s = st[p];
    if (!ed || ed.saving) continue;
    if (s === null) {
      if (!ed.conflict && ed.kind === "text") { ed.conflict = { deleted: true }; if (p === S.file) { renderFileHead(); renderStatus(); } }
      continue;
    }
    if (!s || (s.mtime === ed.mtime && s.size === ed.size)) continue;
    if (ed.kind === "image") { const img = ed.host.querySelector("img"); if (img) img.src = img.src.replace(/&v=\d+/, "") + "&v=" + s.mtime; ed.mtime = s.mtime; ed.size = s.size; continue; }
    if (!ed.dirty) { reloadFromDisk(p); continue; }
    try {
      const f = await api("GET", "/api/file?path=" + encodeURIComponent(p));
      if (f.hash === ed.hash) { ed.mtime = f.mtime; ed.size = f.size; continue; }
      ed.conflict = { text: f.text, hash: f.hash, mtime: f.mtime };
      if (p === S.file) { renderFileHead(); renderStatus(); }
    } catch {}
  }
}
setInterval(pollFiles, 2000);
function renderFileHead() {
  const path = S.file;
  if (!path) return;
  $("#fhead").hidden = isView(path);  // a view (the Calendar) has its own head; the tab already names it
  if (isView(path)) return;
  const ed = EDITORS.get(path) || {};
  const root = isNote(path) ? S.vault : ctxRoot();
  const rel = relTo(root, path);
  const base = rel === path ? "" : root;
  const segs = rel.replace(/^\//, "").split("/");
  const crumbs = segs.map((s, i) => {
    const full = (base ? base : "") + "/" + segs.slice(0, i + 1).join("/");
    return i === segs.length - 1 ? `<span class="leaf">${esc(s)}</span>` : `<span class="seg" data-dir="${esc(full)}">${esc(s)}</span><span>/</span>`;
  }).join("");
  const t = fileTabs().find(x => x.path === path);
  $("#fhead").innerHTML = `<span style="color:var(--ink-3)">${I("file", 15)}</span><div class="crumbs" title="${esc(tilde(path))}">${crumbs}</div>
    <span class="meta2">${ed.size != null ? "· " + bytes(ed.size) : ""}${ed.dirty ? " · modified" : ""}</span>
    <div class="acts">
      ${ed.ed ? `<span class="ttools">${[["undo", "undo", "Undo (⌘Z)"], ["redo", "undo", "Redo (⌘⇧Z)"], ["find", "search", "Find (⌘F)"], ["outdent", "", "Outdent (⇧Tab)"], ["indent", "", "Indent (Tab)"]]
        .map(([k, ic, tip]) => `<button class="ibtn sm" data-ek="${k}" title="${tip}">${ic ? I(ic, 15) : k === "indent" ? "⇥" : "⇤"}</button>`).join("")}${EMBED ? "" : `<button class="ibtn sm" data-ek="menu" title="The file's menu (⌘E)">${I("more", 15)}</button>`}</span>` : ""}
      ${t && !t.pinned ? `<button class="qbtn" data-act="pin" title="Keep this tab: editing pins it too (⌘E → Pin)">${I("pin", 14)}Pin</button>` : ""}
      ${ed.ed ? `<button class="qbtn" data-act="save" title="Save (⌘S · ⌃X ⌃S); auto-saves 1.5 s after the last edit"${ed.dirty ? "" : " disabled"}>Save</button>` : ""}
      ${EMBED ? `<button class="ibtn sm" data-act="more" title="Ask about this file · ${esc(openInLabel())} · Reload (⌘E)">${I("more", 14)}</button>` :  // a side tab: one slim row; the rest in ⋯ (U5)
        `${cur() ? `<button class="qbtn" data-act="ask" title="Ask the session about this file (⌘E)">Ask about this file</button>` : ""}
      <button class="qbtn" data-act="side" title="Open in the side tab (⌘E → Open in side tab)">Side tab</button>
      <button class="ibtn sm" data-act="ext" title="${esc(openInLabel())} (⌘E; ⌘, → Open files in)">${I("external", 14)}</button>
      <button class="ibtn sm" data-act="reload" title="Reload from disk (⌘E)">${I("refresh", 14)}</button>`}
    </div>`;
  const b = $("#fbanner");
  if (ed.conflict) {
    b.hidden = false;
    b.innerHTML = ed.conflict.deleted
      ? `<span>This file was deleted on disk.</span><span class="sp"></span><button class="btn sm" data-act="overwrite">Save to recreate it</button><button class="btn sm" data-act="closefile">Close</button>`
      : `<span>This file changed on disk while you were editing it.</span><span class="sp"></span><button class="btn sm" data-act="reloaddisk">Reload from disk (discard mine)</button><button class="btn sm" data-act="overwrite">Overwrite with mine</button><button class="btn sm" data-act="savecopy">Save mine as a copy</button>`;
  } else b.hidden = true;
}
$("#fileview").addEventListener("click", async e => {
  const a = e.target.closest("[data-act]"), seg = e.target.closest("[data-dir]");
  if (seg) { browseFolder(seg.dataset.dir); return; }
  if (!a || !S.file) return;
  const path = S.file;
  const act = a.dataset.act;
  if (act === "pin") pinFile(path);
  else if (act === "save") saveCurrent();
  else if (act === "ask") askAboutFile(path);
  else if (act === "side") openSide({ kind: "file", path });
  else if (act === "ext") openExternal(path, "editor");
  else if (act === "more") menu([{ label: "Ask about this file", run: () => askAboutFile(path) }, { label: openInLabel(), run: () => openExternal(path, "editor") },
    { sep: true }, { label: "Reload from disk", run: () => reloadAsk(path) }], { anchor: a });
  else if (act === "reload") reloadAsk(path);
  else if (act === "reloaddisk") reloadFromDisk(path);
  else if (act === "overwrite") { const ok = await saveFile(path, { force: true }); if (ok) toast("Saved over the disk version"); }
  else if (act === "savecopy") saveMineAsCopy(path);
  else if (act === "closefile") { const ed = EDITORS.get(path); if (ed) ed.dirty = false; closeFile(path); }
});
/* A touch screen's editing keys (no ⌘Z, ⌘F, Tab, ⇧Tab without a keyboard): given to the editor as those keys, on the
   finger's lift (its default stopped: the editor keeps the on-screen keyboard, a click would take it away). */
function editorKey(path, k) {
  const ed = EDITORS.get(path);
  if (k === "menu") { fileMenu(path, { anchor: $("#fhead [data-ek=menu]") }); return; }
  if (!ed || !ed.ed) return;
  if (k === "find") { ed.ed.focus(); openFind(); return; }
  const mod = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "") ? { metaKey: true } : { ctrlKey: true };
  const ev = { undo: ["z", "KeyZ", mod], redo: ["z", "KeyZ", { ...mod, shiftKey: true }], indent: ["Tab", "Tab", {}], outdent: ["Tab", "Tab", { shiftKey: true }] }[k];
  if (!ev) return;
  ed.ed.view.contentDOM.dispatchEvent(new KeyboardEvent("keydown", { key: ev[0], code: ev[1], ...ev[2], bubbles: true, cancelable: true }));
}
$("#fhead").addEventListener("touchend", e => { const b = e.target.closest("[data-ek]"); if (!b || !S.file) return; e.preventDefault(); editorKey(S.file, b.dataset.ek); }, { passive: false });
$("#fhead").addEventListener("click", e => { const b = e.target.closest("[data-ek]"); if (b && S.file) editorKey(S.file, b.dataset.ek); });
async function reloadAsk(path) {
  const ed = EDITORS.get(path);
  if (ed && ed.dirty && !(await confirmDialog({ title: "Reload from disk?", body: "Your unsaved edits in this file would be lost.", ok: "Reload", danger: true }))) return;
  reloadFromDisk(path);
}
function askAboutFile(path) {
  if (EMBED) { window.parent.postMessage({ orbit: "ask", path }, location.origin); return; }
  const s = cur();
  if (!s) { toast("Open a session to ask about this file"); return; }
  const rel = relTo(s.cwd, path);
  const d = (S.drafts[s.id] || "").trimEnd();
  S.drafts[s.id] = (d ? d + "\n" : "") + `About \`${rel}\`: `;
  LS.set("drafts", S.drafts);
  switchTo(s.id);
  input.setSelectionRange(input.value.length, input.value.length);
}
/* ↗ and "Open in …" follow the "Open files in" setting (⌘,): JetBrains, VS Code, the side tab, or the default app. */
const OPEN_IN = { default: "the default app", jetbrains: "JetBrains", vscode: "VS Code", side: "the side tab" };
const openInLabel = () => "Open in " + OPEN_IN[(S.settings && S.settings.open_in) || "default"];
function cursorLine(path) {
  const ed = EDITORS.get(path), v = ed && ed.ed && ed.ed.view;
  return v ? v.state.doc.lineAt(v.state.selection.main.head).number : null;
}
async function openExternal(path, how, line = how === "editor" ? cursorLine(path) : null) {
  if (how === "editor" && S.settings && S.settings.open_in === "side") {
    // A file of another repo next to the session opens with that repo as its folder.
    let root = null;
    try { root = (await api("GET", `/api/resolve?ref=${encodeURIComponent(path)}&cwd=`)).root; } catch {}
    openSide({ kind: "file", path, ...(root ? { root } : {}), ...(line ? { line } : {}) });
    return;
  }
  api("POST", "/api/open-external", { path, how, line }).then(r => {
    if (r && r.orbit) { openFile(path); toast(r.why); }  // another machine's file: Orbit's editor
  }).catch(e => toast(e.message));
}
/* A file or view tab to another group (its menu's Move to, a drag in the Groups panel): out of this group's tab row,
   at the end of that one's; the tabs' layout is the server's, so every screen follows. Its side tabs go with it (they
   are the file's). Moved from the group in front while shown: the group shows its session. */
function moveFileTab(path, from, to) {
  if (!to || to === from) return;
  const src = S.ftabs[from] || [], t = src.find(x => x.path === path); if (!t) return;
  S.ftabs[from] = src.filter(x => x !== t);
  const dst = fileTabs(to); if (!dst.some(x => x.path === path)) dst.push({ ...t, pinned: true });
  for (const [g, add] of [[from, false], [to, true]]) {
    const ord = S.tabOrder[g]; if (!ord) continue;
    const k = "f:" + path, i = ord.indexOf(k); if (i >= 0) ord.splice(i, 1); if (add) ord.push(k);
  }
  if (S.lastTab[from] === "f:" + path) S.lastTab[from] = null;
  if (from === S.group && S.file === path) { S.file = null; showCurrent(false); }
  saveUi(); renderTabs(); renderLeft();
  toast(`Moved to ${groupPath(to)}`);
}
const moveTabItems = (path, from) => groupMenuItems(gid => moveFileTab(path, from, gid), { current: from });
/* An .html file as the page it is (its tab is its source): beside, sandboxed as an agent's page (orbit-agent show),
   where Ask Anywhere works on its text (asides.js: its notes are found by this path). */
async function showAsPage(path) {
  try {
    const r = await api("POST", "/api/show", { path, title: basename(path), quiet: true });
    openSide({ kind: "web", url: r.url, title: r.title });
  } catch (e) { toast("Show as page: " + e.message); }
}
function fileMenu(path, where) {
  menu(fileMenuItems(path), where || { anchor: document.querySelector(`.tab[data-file="${CSS.escape(path)}"]`) || $("#fhead") });
}
/* A file's items: its tab's menu, and the documents' menu (docmenu.js) on its page with nothing selected. */
function fileMenuItems(path) {
  const t = fileTabs().find(x => x.path === path);
  const xv = extView(path);
  if (xv) return [  // a build's view: its own items, and what every tab has
    EMBED ? null : { label: "Open in side tab", run: () => openSide({ kind: "file", path }) },
    ...(xv.menu ? extTry(`view ${xv.prefix} menu`, () => xv.menu(path), []) || [] : []),
    t && !EMBED ? { sep: true } : null,
    t && !EMBED ? { label: "Move to", sub: () => moveTabItems(path, S.group) } : null,
    t && !EMBED ? { label: "Close", key: "⌘W", run: () => closeFile(path) } : null,
  ].filter(Boolean);
  const root = ctxRoot();
  return [
    { label: "Open", run: () => openFile(path, { pinned: true }) },
    t ? { label: t.pinned ? "Pinned" : "Pin", disabled: t.pinned, run: () => pinFile(path) } : null,
    EMBED ? null : { label: "Open in side tab", run: () => openSide({ kind: "file", path }) },
    !EMBED && /\.html?$/i.test(path) ? { label: "Show as page", run: () => showAsPage(path) } : null,
    cur() || EMBED ? { label: "Ask about this file", run: () => askAboutFile(path) } : null,
    { label: "Reload from disk", run: async () => {
      const ed = EDITORS.get(path);
      if (ed && ed.dirty && !(await confirmDialog({ title: "Reload from disk?", body: "Your unsaved edits in this file would be lost.", ok: "Reload", danger: true }))) return;
      reloadFromDisk(path);
    } },
    { sep: true },
    isNote(path) ? { label: "Copy [[link]]", run: () => copyText(`[[${noteTitle(path)}]]`) } : null,
    { label: "Copy path", run: () => copyText(path) },
    root && path.startsWith(root + "/") ? { label: "Copy relative path", run: () => copyText(relTo(root, path)) } : null,
    { label: openInLabel(), run: () => openExternal(path, "editor") },
    { label: "Open in Finder", run: () => openExternal(path, "finder") },
    { sep: true },
    { label: "Copy", key: "⌥W", run: () => filesClip(false, null, path) },
    { label: "Cut", key: "⌃W", run: () => filesClip(true, null, path) },
    { label: "Paste into its folder", key: "⌃Y", run: () => filesPaste(dirname(path)) },
    { sep: true },
    { label: "Rename…", run: () => renamePath(path) },
    { label: "Delete…", danger: true, run: () => trashPath(path) },
    t && !EMBED ? { label: "Move to", sub: () => moveTabItems(path, S.group) } : null,
    t && !EMBED ? { label: "Close", key: "⌘W", run: () => closeFile(path) } : null,
  ].filter(Boolean);
}
async function newFileIn(dir) {
  if (createInPlace(dir, "file")) return;  // (in the tree, as a file manager does; the dialog where no tree shows)
  const v = await dialog({ title: "New file", fields: [{ key: "name", label: `In ${tilde(dir)} (a/b.txt makes folders; end with / for a folder)` }], ok: "Create",
    validate: v => v.name.trim() ? null : "Give it a name." });
  if (!v) return;
  const name = v.name.trim(), folder = name.endsWith("/");
  const path = dir.replace(/\/$/, "") + "/" + name.replace(/\/$/, "");
  try {
    await api("POST", "/api/files/create", { path, folder });
    await pathsChanged(path);
    if (!folder) openFile(path, { pinned: true });
  } catch (e) { toast(e.message); }
}
async function newFolderIn(dir) {
  if (createInPlace(dir, "folder")) return;
  const v = await dialog({ title: "New folder", fields: [{ key: "name", label: `In ${tilde(dir)} (a/b makes both)` }], ok: "Create",
    validate: v => v.name.trim().replace(/\/+$/, "") ? null : "Give it a name." });
  if (!v) return;
  const path = dir.replace(/\/$/, "") + "/" + v.name.trim().replace(/\/+$/, "");
  try {
    await api("POST", "/api/files/create", { path, folder: true });
    await pathsChanged(path);
    toast(`Made ${tilde(path)}/`);
  } catch (e) { toast(e.message); }
}
/* A new session in this folder (the Files tree's folder menu): the New session dialog with it filled in; another
   machine's folder (/@NAME/…) picks that machine too. */
function newSessionIn(dir) {
  const m = /^\/@([^/]+)(\/.*)?$/.exec(dir);
  newSession(undefined, m ? { machine: m[1], cwd: (m[2] || "/").replace(/^\/(?:home\/[^/]+|Users\/[^/]+|root)(?=\/|$)/, "~") } : { cwd: tilde(dir) });
}
async function renamePath(path) {
  const v = await dialog({ title: "Rename", fields: [{ key: "name", label: "New name (or a/relative/path)", value: basename(path) }],
    validate: v => v.name.trim() ? null : "Give it a name." });
  if (!v) return;
  await renameTo(path, dirname(path) + "/" + v.name.trim());
}
/* A file renamed (the Rename dialog, a note's title): on disk, then wherever it is open (its tabs, its editor, a
   side tab, ⌘R). A page beside tells the page around it. True when it went. */
async function renameTo(path, to) {
  if (to === path) return true;
  try {
    await saveFile(path);
    await api("POST", "/api/files/rename", { path, new: to });
  } catch (e) { toast(e.message); return false; }
  const ed = EDITORS.get(path);
  if (ed) { EDITORS.delete(path); EDITORS.set(to, ed); }
  if (S.file === path) S.file = to;
  if (EMBED) {
    if (EMBED.path === path) EMBED.path = to;
    try { parent.postMessage({ orbit: "renamed", from: path, to }, location.origin); } catch {}
    renderFileHead();
    return true;
  }
  pathRenamed(path, to);
  return true;
}
function pathRenamed(path, to) {
  for (const gid of Object.keys(S.ftabs)) for (const t of S.ftabs[gid]) if (t.path === path) t.path = to;
  const ed = EDITORS.get(path);
  if (ed) { EDITORS.delete(path); EDITORS.set(to, ed); }
  if (S.file === path) S.file = to;
  for (const r of S.recent) if (r.id === "f:" + path) r.id = "f:" + to;
  LS.set("recent", S.recent);
  for (const [key, e] of Object.entries(S.sides)) for (const x of (e && e.list) || []) {
    if (x.kind !== "file" || x.path !== path) continue;
    x.path = to;
    const fr = FRAMES.get(x.id); if (fr) fr.dataset.src = sideSrc(x);  // (its page knows already: not loaded again)
    sideOp(key, { op: "replace", id: x.id, spec: x });
  }
  saveUi(); renderAll(); renderSide(); if (S.file === to) renderFileHead();
  pathsChanged(path, to);
  if (S.vault && to.startsWith(S.vault + "/")) loadNoteNames();
}
/* A week note's title (notes.js isTitledNote): its name, above its text and apart from it (⌘A in the text never takes
   it); edited, the file is renamed (⏎ or leaving it; Esc puts it back). ⏎ and ↓ go into the text. */
function mountNoteTitle(path, ed) {
  const t = document.createElement("input");
  t.className = "ntitle"; t.spellcheck = false; t.title = "The note's name: editing it renames the file";
  const pathNow = () => { for (const [p, e] of EDITORS) if (e === ed) return p; return path; };
  const stemOf = p => basename(p).replace(/\.md$/i, "");
  t.value = stemOf(path);
  const row = document.createElement("div"); row.className = "ntitle-row"; row.appendChild(t);
  ed.host.classList.add("titled"); ed.host.prepend(row);
  let busy = false;
  const commit = async () => {
    const p = pathNow(), name = t.value.trim();
    if (busy || name === stemOf(p)) return;
    if (!name || /[/\\:]/.test(name) || name.startsWith(".")) { toast("A note's name: no / \\ : and not starting with a dot"); t.value = stemOf(p); return; }
    busy = true;
    const ok = await renameTo(p, dirname(p) + "/" + name + ".md");
    busy = false;
    if (!ok) t.value = stemOf(p);
  };
  t.addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); commit(); if (ed.ed) ed.ed.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); t.value = stemOf(pathNow()); if (ed.ed) ed.ed.focus(); }
  });
  t.addEventListener("blur", commit);
  ed.titleEl = t;
}
async function trashPath(path) {
  const ok = await confirmDialog({ title: `Delete “${basename(path)}”?`, body: "It moves to the Trash, so you can put it back from there.", ok: "Move to Trash", danger: true });
  if (!ok) return;
  try {
    await api("POST", "/api/files/trash", { path });
    for (const gid of Object.keys(S.ftabs)) S.ftabs[gid] = S.ftabs[gid].filter(t => t.path !== path && !t.path.startsWith(path + "/"));
    for (const p of [...EDITORS.keys()]) if (p === path || p.startsWith(path + "/")) disposeEditor(p);
    if (S.file && (S.file === path || S.file.startsWith(path + "/"))) { S.file = null; showCurrent(true); }
    else { saveUi(); renderTabs(); }
    pathsChanged(path);
    toast("Moved to the Trash");
  } catch (e) { toast(e.message); }
}
