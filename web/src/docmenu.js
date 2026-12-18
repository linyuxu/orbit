"use strict";
/* ===================================================================== one context menu in every document (Req #68)
   A right click in a PDF, a page Orbit shows, a Markdown file or an answer gives the same items for the same thing:
   - text selected: Ask (A) · Note (N) · Quote (Q: into the session in front, else the one beside) · Quote to… ·
     Copy (⌘C) · Copy as quote (Markdown, with its source) · Search in Orbit (⌘⇧F);
   - an image: Copy image · Save image to Downloads · Quote image (into the session, an attachment) · Open in the viewer;
   - a link: Open · Open beside · Copy link (a file's link: Open in Orbit, Reveal in Finder, Copy path too);
   - nothing selected: the document's own (a PDF: zoom, go to page, its notes; a page: zoom, its notes; an answer: its
     menu, cards.js answerMenu; a request: copy it, its link, quote it; the rest of a conversation: the session's
     menu; a file: Paste, Select all, Find, then its tab's menu).
   Ask and Note show where they can be kept (Ask Anywhere on; an answer's notes: the session's notes file). */
function docSelItems({ q, ask = null, note = null }) {
  const sp = q.file && typeof sideSession === "function" ? sideSession() : null;
  const quoteLabel = EMBED ? "Quote into the main input" : q.file ? (sp ? `Quote beside: ${S.sessions.get(sp.sid).name}` : "Quote into a session beside")
    : `Quote into ${cur() ? cur().name : "the input"}`;
  return [
    ask ? { label: "Ask", key: "A", run: ask } : null,
    note ? { label: "Note", key: "N", run: note } : null,
    { label: quoteLabel, key: "Q", run: () => quoteTo(q) },
    EMBED ? null : { label: "Quote to…", sub: () => quoteTargets().map(x => ({ label: x.name, key: basename(x.cwd), run: () => q.file ? quoteBeside(q, x.id) : quoteTo(q, x.id) })) },
    { sep: true },
    { label: "Copy", key: "⌘C", run: () => copyText(q.text) },
    { label: "Copy as quote", run: () => copyText(quoteBlock(q)) },
    EMBED ? null : { label: "Search in Orbit", key: "⌘⇧F", run: () => searchOrbit(q.text) },
  ].filter(Boolean);
}
/* ⌘⇧F (History: every session's requests and answers, and the notes) with the text in its field. */
function searchOrbit(text) {
  openFinder("History", { opener: "MS:KeyF" });
  setTimeout(() => {
    const f = document.querySelector(".finder .fq"); if (!f) return;
    f.value = String(text || "").replace(/\s+/g, " ").trim().slice(0, 200);
    f.dispatchEvent(new Event("input", { bubbles: true }));
  }, 0);
}
function docImageItems(src) {
  const name = (String(src).replace(/[?#].*$/, "").split("/").pop() || "image").replace(/[^\w.-]+/g, "_").slice(-80) || "image";
  return [
    { label: "Copy image", run: () => copyImage(src) },
    { label: "Save image to Downloads", run: () => saveImage(src, name) },
    EMBED ? null : { label: "Quote image", run: () => quoteImage(src, name) },
    { label: "Open in the viewer", run: () => openLightbox(src) },
  ].filter(Boolean);
}
async function imageBlob(src) {
  const r = await fetch(src);
  if (!r.ok) throw new Error(`could not fetch it (${r.status})`);
  return r.blob();
}
const toPng = async b => {
  const bm = await createImageBitmap(b), c = document.createElement("canvas");
  c.width = bm.width; c.height = bm.height; c.getContext("2d").drawImage(bm, 0, 0);
  return new Promise((ok, bad) => c.toBlob(x => x ? ok(x) : bad(new Error("could not convert it")), "image/png"));
};
async function copyImage(src) {
  try {
    let b = await imageBlob(src);
    if (b.type !== "image/png") b = await toPng(b);  // (the clipboard takes PNG)
    await navigator.clipboard.write([new ClipboardItem({ "image/png": b })]);
    toast("Image copied");
  } catch (e) { toast("Copy image: " + e.message); }
}
async function saveImage(src, name) {
  try {
    const b = await imageBlob(src);
    if (!/\.\w{2,5}$/.test(name)) name += "." + ((b.type.split("/")[1] || "png").replace("jpeg", "jpg").replace("svg+xml", "svg"));
    const r = await api("POST", "/api/downloads", { name, data: await fileB64(b) });
    toast(`Saved to ${tilde(r.path)}: click to show it in Finder`, () => openExternal(r.path, "finder"));
  } catch (e) { toast("Save image: " + e.message); }
}
/* The image into the session's input, as an attachment (as one pasted): the session in front (from a file in front:
   back to its conversation). */
async function quoteImage(src, name) {
  if (!S.current) { toast("No session to quote into"); return; }
  try {
    const b = await imageBlob(src);
    if (S.file) switchTo(S.current);
    await attachFiles([new File([b], name, { type: b.type || "image/png" })]);
  } catch (e) { toast("Quote image: " + e.message); }
}
function docLinkItems(url, docPath = "") {
  if (/^orbit:/i.test(url)) return [{ label: "Open", run: () => openUrl(url) }, { label: "Copy link", run: () => copyText(url) }];
  if (isWebLink(url)) {
    let host = url; try { host = new URL(url).host; } catch {}
    return [
      { label: "Open", run: () => openUrl(url) },
      EMBED ? null : { label: "Open beside", run: () => openSide({ kind: "web", url, title: host }) },
      { label: "Copy link", run: () => copyText(url) },
    ].filter(Boolean);
  }
  const p = linkPath(url, docPath);  // (a file's link in a document: its path beside the document)
  return [
    { label: "Open", run: () => openDocLink(url, docPath) },
    EMBED ? null : { label: "Open beside", run: () => openSide({ kind: "file", path: p }) },
    { label: "Open in Orbit", run: () => openDocLink(url, docPath, "orbit") },
    { label: "Reveal in Finder", run: () => openDocLink(url, docPath, "finder") },
    { sep: true },
    { label: "Copy path", run: () => copyText(p) },
    { label: "Copy link", run: () => copyText(url) },
  ].filter(Boolean);
}
const docAt = e => ({ at: { x: e.clientX / rectScale(), y: e.clientY / rectScale() } });

/* ---------- an answer (the conversation's cards): a selection in it, an image, a link; else its own menu */
function docMenuAnswer(e) {
  const ans = e.target.closest && e.target.closest(".ans");
  if (!ans || e.target.closest("code.fref")) return false;
  const s = String(getSelection() || "").trim(), q = s && typeof quoteSource === "function" ? quoteSource() : null;
  // (a link or an image under the pointer wins over a selection inside it: a Mac's right click selects the word under it)
  const el = e.target.closest("a[href]") || e.target.closest("img"), sel = getSelection();
  const within = el && sel.rangeCount && sel.getRangeAt(0).intersectsNode(el) && (el.textContent || "").includes(s);
  let items = null;
  if (el && (!s || within)) items = el.tagName === "IMG" ? docImageItems(el.currentSrc || el.src) : docLinkItems(el.getAttribute("href"));
  else if (q && q.text.trim()) {
    const a = typeof asideAnchorFromSelection === "function" ? asideAnchorFromSelection() : null;
    items = docSelItems({ q, ask: a ? () => askAt(a) : null, note: a ? () => noteInAnswer(a) : null });
  }
  if (!items) return false;
  e.preventDefault();
  menu(items, docAt(e));
  return true;
}

/* ---------- the rest of the conversation: a selection (a request's text, a step's) gets the selection's items; a
   request with nothing selected its own (copy it, its link, quote it); anywhere else the session's menu (its tab's). */
function docMenuConversation(e, s) {
  const at = docAt(e), q = String(getSelection() || "").trim() && typeof quoteSource === "function" ? quoteSource() : null;
  e.preventDefault();
  if (q && q.text.trim()) { menu(docSelItems({ q }), at); return; }
  const a = e.target.closest("a[href]"); if (a) { menu(docLinkItems(a.getAttribute("href")), at); return; }
  const card = e.target.closest(".card"), req = e.target.closest(".req");
  const c = card && (S.cards.get(s.id) || []).find(x => "card-" + x.id === card.id);
  if (req && c && c.text) {
    const rq = { text: c.text, ref: `${s.name} #${c.id} (request)` };
    menu([
      { label: "Copy request", run: () => copyText(c.text) },
      { label: "Copy as quote", run: () => copyText(quoteBlock(rq)) },
      EMBED ? null : { label: `Quote into ${s.name}`, key: "Q", run: () => quoteTo(rq, s.id) },
      { label: "Copy link", run: () => copyText(`orbit://session/${s.id}#${c.id}`) },
      { sep: true },
      EMBED ? null : { label: "Search in Orbit", key: "⌘⇧F", run: () => searchOrbit(c.text) },
    ].filter(Boolean), at);
    return;
  }
  tabMenu(s.id, at);
}

/* ---------- a file (its editor): a selection, a link, an image; else Paste, Select all, Find and its tab's menu */
function docMenuFile(e, path, ed) {
  const v = ed.ed && ed.ed.view; if (!v) return false;
  const r = v.state.selection.main, pos = v.posAtCoords({ x: e.clientX, y: e.clientY });
  if (!r.empty && pos != null && pos >= r.from && pos <= r.to) {  // (a right click on the selection)
    const a = v.state.doc.lineAt(r.from).number, b = v.state.doc.lineAt(r.to).number;
    const q = { text: v.state.sliceDoc(r.from, r.to), ref: `${agentPath(path)}:${a}${b > a ? "-" + b : ""}`, at: () => v.coordsAtPos(r.to), file: true };
    const src = typeof fileAskSource === "function" && S.file === path ? fileAskSource() : null;
    e.preventDefault();
    menu(docSelItems({ q, ask: src ? () => askFile(src) : null, note: src ? () => noteInFile(src) : null }), docAt(e));
    return true;
  }
  const l = ed.ed.linkAt && ed.ed.linkAt(e.clientX, e.clientY);
  if (l && !l.wiki) { e.preventDefault(); menu(docLinkItems(l.url, path), docAt(e)); return true; }
  const img = e.target.closest && e.target.closest("img");
  if (img) { e.preventDefault(); menu(docImageItems(img.currentSrc || img.src), docAt(e)); return true; }
  // nothing selected: editing (Paste where it was clicked, Select all, Find), then the file's own menu (its tab's)
  e.preventDefault();
  if (pos != null && r.empty) v.dispatch({ selection: { anchor: pos } });
  v.focus();
  menu([
    { label: "Paste", key: "⌘V", run: () => navigator.clipboard.readText().then(t => {
        const s = v.state.selection.main; v.dispatch({ changes: { from: s.from, to: s.to, insert: t }, selection: { anchor: s.from + t.length }, userEvent: "input.paste" }); v.focus();
      }, () => toast("Paste: the clipboard could not be read (⌘V pastes)")) },
    { label: "Select all", key: "⌘A", run: () => { v.dispatch({ selection: { anchor: 0, head: v.state.doc.length } }); v.focus(); } },
    typeof openFind === "function" ? { label: "Find…", key: "⌘F", run: () => { v.focus(); openFind(); } } : null,
    { sep: true },
    ...fileMenuItems(path).filter(x => x.label !== "Open"),
  ].filter(Boolean), docAt(e));
  return true;
}

/* ---------- a PDF drawn here (pdfview.js): a selection, a link; else zoom, go to page, its notes */
function docMenuPdf(e, view) {
  e.preventDefault();
  const q = typeof pdfQuote === "function" ? pdfQuote() : null;
  if (q && q.text.trim()) {
    const src = typeof pdfAskSource === "function" ? pdfAskSource() : null;
    menu(docSelItems({ q, ask: src ? () => askPdf(src) : null, note: src ? () => noteInPdf(src) : null }), docAt(e));
    return;
  }
  const a = e.target.closest && e.target.closest("a[href]");
  if (a && a.getAttribute("href") && !/^#/.test(a.getAttribute("href"))) { menu(docLinkItems(a.href), docAt(e)); return; }
  const n = view.doc ? view.doc.numPages : 0;
  menu([
    { label: "Zoom in", key: "⌘=", run: () => pdfZoom(view, 1) },
    { label: "Zoom out", key: "⌘-", run: () => pdfZoom(view, -1) },
    { label: "Fit the width", run: () => pdfZoom(view, 0) },
    n > 1 ? { label: "Go to page…", run: async () => {
      const r = await dialog({ title: "Go to page", fields: [{ key: "n", label: `1–${n}`, value: String(view.viewer.currentPageNumber) }], ok: "Go",
        validate: x => (+x.n >= 1 && +x.n <= n) ? null : `A page from 1 to ${n}` });
      if (r) view.viewer.currentPageNumber = +r.n;
    } } : null,
    view.notes ? { sep: true } : null,
    view.notes ? { label: "Open its notes", run: () => openFile(view.notes.path, { pinned: true }) } : null,
  ].filter(Boolean), docAt(e));
}

/* ---------- a page Orbit shows (/show/<id>, its own origin: pageasides.js reports the right click, page-menu) */
function docMenuPage(fr, m, info, rect) {
  const k = rectScale(), at = { at: { x: (rect ? rect.left : 0) / k, y: (rect ? rect.bottom : 0) / k } };
  if (m.sel && typeof m.sel.quote === "string" && m.sel.quote.trim()) {
    const r = rect;
    const src = { fr, quote: m.sel.quote.slice(0, 1000), prefix: String(m.sel.prefix || "").slice(-48), suffix: String(m.sel.suffix || "").slice(0, 48), rect: () => r };
    const q = { text: src.quote, ref: [info.title, info.source].filter(Boolean).join(" · ") || "page", file: !!S.file, at: () => r };
    const on = askOn();
    menu(docSelItems({ q, ask: on ? () => askPage(src) : null, note: on ? () => noteInPage(src) : null }), at);
    return;
  }
  if (typeof m.link === "string" && m.link) { menu(docLinkItems(m.link), at); return; }
  if (typeof m.img === "string" && m.img) { menu(docImageItems(m.img), at); return; }
  menu([
    { label: "Zoom in", key: "⌘=", run: () => pagePost(fr, { orbit: "page-zoom-step", d: 1 }) },
    { label: "Zoom out", key: "⌘-", run: () => pagePost(fr, { orbit: "page-zoom-step", d: -1 }) },
    { label: "Actual size", key: "⌘0", run: () => pagePost(fr, { orbit: "page-zoom-step", d: 0 }) },
    info.notes ? { sep: true } : null,
    info.notes ? { label: "Open its notes", run: () => openFile(info.notes.path, { pinned: true }) } : null,
  ].filter(Boolean), at);
}
