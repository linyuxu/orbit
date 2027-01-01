"use strict";
/* ===================================================================== attachments: paste, drop, upload */
/* ⌘V / drop / attach: the file is saved by the server and its path goes into the request (the agent reads it). */
function fileB64(f) {
  return new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.onerror = () => bad(r.error); r.readAsDataURL(f); });
}
/* A file attached to another machine's session is saved on that machine; its path here is /@NAME/… */
const uploadPath = () => (cur() && cur().remote ? `/api/remote/${cur().remote}` : "") + "/api/upload";
async function uploadRawFile(name, f) {
  const r = await fetch(`${uploadPath()}/raw?name=${encodeURIComponent(name)}`, { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.path) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}
const uploaded = r => cur() && cur().remote && r.path.startsWith("/") ? `/@${cur().remote}${r.path}` : r.path;
async function attachFiles(files) {
  files = [...files].filter(f => f && f.size);
  if (!files.length || !S.current) return;
  const paths = [];
  for (const f of files) {
    try {
      const name = f.name || (f.type === "image/png" ? "pasted.png" : "pasted");
      // A video or a big file goes as itself (/api/upload/raw: streamed, no base64); the rest as base64 JSON
      paths.push(uploaded(/^video\//.test(f.type) || f.size > 20e6 ? await uploadRawFile(name, f) : await api("POST", uploadPath(), { name, data: await fileB64(f) })));
    }
    catch (e) { toast(`${f.name || "File"}: ${e.message}`); }
  }
  insertPaths(paths);
}
/* Files into the input at the cursor: an image as ![name](path) (it shows in place), any other file as a file
   reference, as @ completes one: @path (in the session's folder: from there), quoted when it has a space. The agent
   reads the files from their paths. */
const IMG_RE = /\.(png|jpe?g|gif|webp|svg|bmp|avif|heic)$/i;
const quotePath = p => /[\s"']/.test(p) ? `"${p.replace(/"/g, '\\"')}"` : p;
const mdPath = p => /[\s()<>]/.test(p) ? `<${p}>` : p;
const mdLink = p => `${IMG_RE.test(p) ? "!" : ""}[${basename(p).replace(/[\[\]]/g, "")}](${mdPath(p)})`;
function atPath(p) {  // (not fileRef: markdown.js's names a file in an answer; one global would replace the other)
  const s = cur(), cwd = s && s.cwd ? s.cwd.replace(/\/$/, "") : "";
  let r = cwd && p.startsWith(cwd + "/") ? p.slice(cwd.length + 1) : p;
  if (r === p && s && s.remote) r = r.replace(new RegExp(`^/@${s.remote.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?=/)`), "");  // (that machine's own path)
  return "@" + (/\s/.test(r) ? `"${r}"` : r);
}
function insertPaths(paths) {
  if (!paths.length || !S.current) return;
  const v = input.value, at = document.activeElement === input ? input.selectionStart : v.length;
  const before = v.slice(0, at), after = v.slice(at);
  const ins = (before && !/\s$/.test(before) ? " " : "") + paths.map(p => IMG_RE.test(p) || REQ_VIDEO.test(p) ? mdLink(p) : atPath(p)).join(" ") + (/^\s/.test(after) ? "" : " ");
  input.focus();
  input.insertAt(ins, at);
  updateSend(); saveDraft();
  toast(paths.length === 1 ? `Attached ${basename(paths[0])}: the agent gets its path` : `${paths.length} files attached`);
}
/* Absolute paths in a text ("quoted" when they hold spaces). */
function pathsIn(text) {
  const out = [], re = /"(\/[^"\n]+)"|(?:^|(?<=\s))(\/[^\s"]+)/g;
  let m;
  while ((m = re.exec(text || ""))) { const p = m[1] || m[2]; if (/\.\w{1,8}$/.test(p) && !out.includes(p)) out.push(p); }
  return out;
}
const rawUrl = p => `/api/raw?path=${encodeURIComponent(p)}`;
/* A request in its bubble: plain text, with ![](path) as the image and [name](path) as a link, in place. */
/* A request as the user wrote it, plain text, with its code shown as code: fenced blocks and `inline` spans (U4). */
function reqHtml(text) {
  const fence = /^```([^\n`]*)\n([\s\S]*?)^```[ \t]*(?:\n|$)/gm;
  let out = "", last = 0, m;
  while ((m = fence.exec(text))) {
    out += reqInline(text.slice(last, m.index));
    out += `<pre class="rcode"><code>${esc(m[2].replace(/\n$/, ""))}</code></pre>`;
    last = m.index + m[0].length;
  }
  return out + reqInline(text.slice(last));
}
function reqInline(text) {
  return text.split(/(`[^`\n]+`)/).map((part, k) => k % 2 ? `<code class="rc">${esc(part.slice(1, -1))}</code>` : reqLinks(part)).join("");
}
const REQ_VIDEO = /\.(mov|mp4|m4v|webm|3gp)$/i;  // (a video in a request: drawn as one, reqLinks)
function reqLinks(text) {
  const re = /(!?)\[([^\]\n]*)\]\((<[^>\n]+>|[^)\s]+)\)/g;
  let out = "", last = 0, m;
  while ((m = re.exec(text))) {
    out += esc(text.slice(last, m.index));
    const target = machinePath(m[3].replace(/^<|>$/g, ""));
    const local = target.startsWith("/");
    if (local && REQ_VIDEO.test(target)) out += `<video class="rvid" src="${esc(rawUrl(target))}#t=0.1" controls playsinline preload="metadata" title="${esc(target)}"></video>`;  // (a video, the phone's say: playable here)
    else if (m[1] && (local || /^https?:/i.test(target))) out += `<img class="rimg" src="${esc(local ? rawUrl(target) : target)}" alt="${esc(m[2])}" title="${esc(target)}" data-bimg="${esc(target)}" loading="lazy">`;
    else if (local) out += `<a class="rfile" data-rfile="${esc(target)}" title="${esc(target)}">${esc(m[2] || basename(target))}</a>`;
    else out += esc(m[0]);
    last = m.index + m[0].length;
  }
  return out + esc(text.slice(last));
}
document.addEventListener("click", e => {
  const b = e.target.closest && e.target.closest("[data-bimg]"), f = e.target.closest && e.target.closest("[data-rfile]");
  if (b) openLightbox(b.dataset.bimg.startsWith("/") ? rawUrl(b.dataset.bimg) : b.dataset.bimg);
  else if (f) openFile(f.dataset.rfile);
});

/* Files dropped from Finder. In the app the shell passes real paths (WKWebView never gives the page a drop): where they
   are let go decides (dropto.js: a tab, beside, the input, an editor). In a browser only the session view and the
   editors take File objects (uploaded). An editor gets a Markdown file a copy beside it, linked (![[img]] in the
   vault), a code file the paths as text. */
const dropAt = (x, y) => { const k = rectScale(); return { cx: x / S.zoom * k, cy: y / S.zoom * k }; };
async function dropIntoEditor(path, pos, items) {  // items: [{src}] (paths) or [{file}] (File objects)
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  if (!ed.ed.markdown) {  // code: the paths as text (uploaded first when only the bytes are known)
    const ps = [];
    for (const it of items) {
      try { ps.push(it.src || uploaded(await api("POST", uploadPath(), { name: it.file.name || "pasted", data: await fileB64(it.file) }))); }
      catch (e) { toast(e.message); }
    }
    if (ps.length) ed.ed.insert(pos, ps.map(quotePath).join(" "));
    return;
  }
  const links = [];
  for (const it of items) {
    try {
      const body = it.src ? { doc: path, src: it.src, name: "" } : { doc: path, name: it.file.name || "", data: await fileB64(it.file) };
      links.push(await api("POST", "/api/attach", body));
    } catch (e) { toast(`${it.src ? basename(it.src) : it.file.name || "File"}: ${e.message}`); }
  }
  if (!links.length) return;
  // Images (or several files) on lines of their own; one file link goes inline where it was dropped.
  const own = links.length > 1 || links.some(l => l.image);
  let text = links.map(l => l.link).join(own ? "\n" : " ");
  let at = pos;
  if (own) {  // below the line it was dropped on (never splitting a heading or a sentence)
    const docText = ed.ed.getDoc();
    at = pos == null ? docText.length : docText.indexOf("\n", pos);
    if (at < 0) at = docText.length;
    if (at > 0 && docText[at - 1] !== "\n") text = "\n" + text;
  }
  ed.ed.insert(at, text);
  if (isNote(path)) { loadNoteNames(); refreshTree(S.vault, true); }
  toast(links.length === 1 ? `Added ${basename(links[0].path)} to ${basename(dirname(links[0].path))}/` : `${links.length} files added to ${basename(dirname(links[0].path))}/`);
}
/* The app's native drop (Finder's files, with their paths: app/src/main.rs): where they are let go decides (dropto.js),
   a label by the pointer says what will happen. Its paths come with "enter" and "drop" (not with "over"). */
const NATIVE_DROP = { paths: [] };
/* page.log (kind "drop"): each drag's enter and drop, where it was and what it did (a drop that does nothing says why). */
function dropLog(how, ev, cx, cy, src) {
  try {
    const el = document.elementFromPoint(cx, cy), p = src ? dropPlace(cx, cy, src) : null;
    api("POST", "/api/log", { kind: "drop", how, type: ev.type, x: ev.x, y: ev.y, cx: Math.round(cx), cy: Math.round(cy), zoom: S.zoom, rs: rectScale(),
      dpr: devicePixelRatio, w: innerWidth, h: innerHeight, n: (src && src.paths || []).length, modal: !!modal,
      el: el ? el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.split(/\s+/).slice(0, 2).join(".") : "") : null,
      place: p ? p.label || (p.wait ? "(wait)" : "") : null }).catch(() => {});
  } catch {}
}
window.orbitDrop = ev => {
  if (ev.type === "enter" || ev.type === "drop") { const a = dropAt(ev.x, ev.y); dropLog("app", ev, a.cx, a.cy, { kind: "paths", paths: ev.paths || NATIVE_DROP.paths, from: "finder" }); }
  if (modal || ev.type === "leave") { NATIVE_DROP.paths = []; dropEnd(); return; }
  if (ev.paths && ev.paths.length) NATIVE_DROP.paths = ev.paths;
  const { cx, cy } = dropAt(ev.x, ev.y), src = { kind: "paths", paths: NATIVE_DROP.paths, from: "finder" };
  if (!src.paths.length) return;
  if (ev.type === "drop") { NATIVE_DROP.paths = []; dropLet(cx, cy, src); return; }
  dropOver(cx, cy, src);
};
/* A browser's drop of files (and the app's of files with no path): File objects. Where they are let go decides, as
   the app's (dropto.js), shown as they are dragged; the Files tree's own (fileops.js) and a side page's (its own
   page) as before. A folder has no path to give: said. */
const FILES_DROP = { kind: "paths", paths: [""], from: "browser", files: null };
const filesDrag = e => !ODRAG && e.dataTransfer && [...e.dataTransfer.types].includes("Files") && !(plist.contains(e.target) && S.left.tab === "files");
document.addEventListener("dragover", e => {
  if (!filesDrag(e)) return;
  if (dropOver(e.clientX, e.clientY, FILES_DROP)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "copy"; }
}, true);
document.addEventListener("dragleave", e => { if (!e.relatedTarget && !ODRAG) dropShow(null, 0, 0); }, true);
document.addEventListener("dragenter", e => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files") && !e.relatedTarget) dropLog("page", { type: "enter", x: e.clientX, y: e.clientY }, e.clientX, e.clientY, FILES_DROP); }, true);
document.addEventListener("drop", e => {
  if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) dropLog("page", { type: "drop", x: e.clientX, y: e.clientY }, e.clientX, e.clientY, FILES_DROP);
  if (!filesDrag(e)) return;
  const got = [...(e.dataTransfer.items || [])].filter(i => i.kind === "file").map(i => {
    const en = i.webkitGetAsEntry ? i.webkitGetAsEntry() : null;
    return { f: i.getAsFile(), dir: !!(en && en.isDirectory) };
  });
  const files = got.filter(g => g.f && !g.dir).map(g => g.f);
  if (got.some(g => g.dir)) toast("A folder: a browser does not give its path (Files → Add a folder…, or drop it in the Orbit app)");
  FILES_DROP.files = files;
  const p = files.length ? dropPlace(e.clientX, e.clientY, FILES_DROP) : null, place = p && p.run ? p : files.length ? DROP.place : null;
  dropEnd();
  if (!place || !place.run) return;  // (the session view's and an editor's own, below)
  e.preventDefault(); e.stopPropagation();
  place.run();
}, true);
// A drop nowhere must not navigate the page away to the file.
document.addEventListener("dragover", e => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) e.preventDefault(); });
document.addEventListener("drop", e => { if (e.dataTransfer && e.dataTransfer.files.length && !e.defaultPrevented) { e.preventDefault(); toast("Not here: drop it on the tab row, the conversation, a file or beside"); } });
$("#sessview").addEventListener("dragover", e => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) { e.preventDefault(); $("#composer").classList.add("drop"); } });
$("#sessview").addEventListener("dragleave", e => { if (!e.relatedTarget || !$("#sessview").contains(e.relatedTarget)) $("#composer").classList.remove("drop"); });
$("#sessview").addEventListener("drop", e => {
  $("#composer").classList.remove("drop");
  if (e.dataTransfer && e.dataTransfer.files.length && !e.defaultPrevented) { e.preventDefault(); attachFiles(e.dataTransfer.files); }
});
$("#attach").innerHTML = I("clip", 14);
$("#modechip").addEventListener("click", () => { if (cur()) modeMenu(cur()); });
$("#runon").addEventListener("click", () => { if (cur()) runMenu(cur()); });
$("#attach").addEventListener("click", () => $("#attachfile").click());
$("#attachfile").addEventListener("change", () => { attachFiles($("#attachfile").files); $("#attachfile").value = ""; });
input.addEventListener("focus", () => $("#composer").classList.add("focus"));
input.addEventListener("blur", () => $("#composer").classList.remove("focus"));
