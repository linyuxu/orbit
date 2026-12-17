"use strict";
/* ===================================================================== PDFs, drawn by PDF.js (web/vendor/pdfjs)
   A PDF file, or a PDF on the web (through the server: /api/webpdf), is drawn in Orbit's own page, not by the browser's
   viewer (its text was out of reach, and a sandboxed frame had none at all). PDF.js lays its text over each
   page, so a selection is the page's: ⌘L / ❝ Quote quote it with where it is ("paper.pdf p.3"), ⌘F finds in it
   (find.js), ⌘C copies it. Pages are drawn as they come into view; the bar says the page and sets the zoom.
   Its keys while it has the keyboard, as a browser's: ⌘= ⌘− zoom, ⌘0 fits the page's width, ⌘R reloads it (where it
   was kept); elsewhere they stay Orbit's.
   pdfView(host, src, {ref}) fills host; host._pdf is the view ({viewer, bus, find, doc, ref, quoteHere, src}). */
const PDFJS = { lib: null, V: null, loading: null, base: "/vendor/pdfjs/" };
function pdfjsReady() {
  if (!PDFJS.loading) PDFJS.loading = (async () => {
    const lib = await import(PDFJS.base + "pdf.min.mjs");
    lib.GlobalWorkerOptions.workerSrc = PDFJS.base + "pdf.worker.min.mjs";
    globalThis.pdfjsLib = lib;  // (the viewer reads it as it loads)
    const V = await import(PDFJS.base + "pdf_viewer.mjs");
    if (!document.querySelector('link[data-pdfjs]')) {
      const l = document.createElement("link"); l.rel = "stylesheet"; l.href = PDFJS.base + "pdf_viewer.css"; l.dataset.pdfjs = "1";
      document.head.append(l);
    }
    PDFJS.lib = lib; PDFJS.V = V;
  })().catch(e => { PDFJS.loading = null; throw e; });
  return PDFJS.loading;
}
async function pdfView(host, src, { ref = "", quoteHere = false, keep = null } = {}) {
  host.innerHTML = `<div class="pdfwrap"><div class="pdfbar"><span class="pdfpage"></span><span class="pdfsp"></span>` +
    `<button class="ibtn sm" data-pz="-" title="Smaller (⌘− in it)">${I("minus", 12)}</button><span class="pdfzoom"></span>` +
    `<button class="ibtn sm" data-pz="+" title="Larger (⌘= in it)">${I("plus", 12)}</button>` +
    `<button class="btn sm quiet" data-pz="fit" title="The page's width (⌘0 in it)">Fit</button>` +
    `<button class="btn sm quiet" data-pz="notes" hidden title="Its notes: the questions asked in it, answered (Ask Anywhere)">Notes</button></div>` +
    `<div class="pdfscroll" tabindex="-1"><div class="pdfViewer"></div></div><div class="pdfmsg">Opening…</div></div>`;
  const msg = host.querySelector(".pdfmsg");
  try { await pdfjsReady(); } catch (e) { msg.textContent = "Could not load the PDF viewer: " + e.message; return; }
  const { lib, V } = PDFJS, scroll = host.querySelector(".pdfscroll");
  const bus = new V.EventBus();
  const link = new V.PDFLinkService({ eventBus: bus, externalLinkTarget: 2 /* a new window */ });
  const find = new V.PDFFindController({ eventBus: bus, linkService: link });
  const viewer = new V.PDFViewer({ container: scroll, viewer: scroll.firstChild, eventBus: bus, linkService: link,
                                   findController: find, textLayerMode: 1, removePageBorders: true });
  link.setViewer(viewer);
  const view = host._pdf = { viewer, bus, find, doc: null, ref, quoteHere, host, src };
  const page = host.querySelector(".pdfpage"), zoom = host.querySelector(".pdfzoom");
  const say = () => { page.textContent = view.doc ? `p. ${viewer.currentPageNumber} / ${view.doc.numPages}` : ""; zoom.textContent = Math.round(viewer.currentScale * 100) + "%"; };
  bus.on("pagesinit", () => {
    viewer.currentScaleValue = keep ? keep.scale : "page-width";
    if (keep && keep.page > 1) viewer.currentPageNumber = Math.min(keep.page, view.doc ? view.doc.numPages : keep.page);
    say();
  });
  bus.on("pagechanging", say); bus.on("scalechanging", say);
  bus.on("scalechanging", e => { if (typeof asidePdfScaled === "function") asidePdfScaled(view, e.scale); });  // (its cards: where their text is now)
  // Ask Anywhere (asides.js): the questions asked in it, from its notes, highlighted as each page's text is drawn
  bus.on("textlayerrendered", e => { if (typeof pdfMarkPage === "function" && view.notes) pdfMarkPage(view, e.pageNumber); if (typeof asidePdfRepin === "function") asidePdfRepin(view, e.pageNumber); });
  bus.on("pagesinit", () => { if (typeof pdfNotesLoad === "function") pdfNotesLoad(view); });
  bus.on("updatefindmatchescount", e => { if (view.onCount) view.onCount(e.matchesCount); });
  bus.on("updatefindcontrolstate", e => { if (view.onCount && e.matchesCount) view.onCount(e.matchesCount); });
  host.addEventListener("contextmenu", e => { if (typeof docMenuPdf === "function" && e.target.closest(".pdfscroll")) docMenuPdf(e, view); });  // (docmenu.js)
  host.querySelector(".pdfbar").addEventListener("click", e => {
    const b = e.target.closest("[data-pz]"); if (!b) return;
    if (b.dataset.pz === "notes") { if (view.notes) openFile(view.notes.path, { pinned: true }); return; }
    pdfZoom(view, b.dataset.pz === "fit" ? 0 : b.dataset.pz === "+" ? 1 : -1);
  });
  new ResizeObserver(() => { if (viewer.currentScaleValue === "page-width") viewer.currentScaleValue = "page-width"; }).observe(scroll);
  try {
    const doc = view.doc = await lib.getDocument({ url: src, cMapUrl: PDFJS.base + "cmaps/", cMapPacked: true,
                                                    standardFontDataUrl: PDFJS.base + "standard_fonts/" }).promise;
    viewer.setDocument(doc); link.setDocument(doc);
    msg.remove();
  } catch (e) { msg.textContent = "Could not open it: " + (e && e.message || e); }
}
function pdfZoom(view, d) {  // 1 larger, -1 smaller, 0 the page's width
  const v = view.viewer;
  // (the keyboard to its scrolling box: a page's text layer, focused by a click, is drawn anew at another zoom)
  if (view.host.contains(document.activeElement)) view.host.querySelector(".pdfscroll").focus({ preventScroll: true });
  if (d === 0) v.currentScaleValue = "page-width";
  else v.currentScale = Math.max(0.25, Math.min(5, v.currentScale * (d > 0 ? 1.15 : 1 / 1.15)));
}
/* Drawn again from its source, fetched anew, at the page and zoom it had; the keyboard stays in it. */
function pdfReload(view) {
  const v = view.viewer, had = view.host.contains(document.activeElement);
  const u = new URL(view.src, location.href); u.searchParams.set("_r", Date.now());
  const keep = { page: v.currentPageNumber || 1, scale: v.currentScaleValue || "page-width" };
  pdfView(view.host, u.pathname + u.search, { ref: view.ref, quoteHere: view.quoteHere, keep });
  if (had) view.host.querySelector(".pdfscroll").focus({ preventScroll: true });
}
const PDF_KEYS = { "M:Equal": v => pdfZoom(v, 1), "MS:Equal": v => pdfZoom(v, 1), "M:Minus": v => pdfZoom(v, -1),
                   "M:Digit0": v => pdfZoom(v, 0), "M:KeyR": pdfReload };
/* A key while a PDF drawn here has the keyboard (keys.js asks first): its own, true; else Orbit's. */
function pdfKey(combo) {
  const fn = PDF_KEYS[combo]; if (!fn) return false;
  const a = document.activeElement, wrap = a && a.closest && a.closest(".pdfwrap"), view = wrap && wrap.parentElement._pdf;
  if (!view) return false;
  fn(view); return true;
}
/* The selection in a PDF drawn here: what ⌘L / ❝ Quote quote ("ref p.N" or "p.N-M"); undefined: none is in one. */
function pdfQuote() {
  const sel = getSelection(); if (!sel || !sel.rangeCount || sel.isCollapsed) return undefined;
  const r = sel.getRangeAt(0), node = r.commonAncestorContainer, el = node.nodeType === 1 ? node : node.parentElement;
  const wrap = el && el.closest(".pdfwrap"), view = wrap && wrap.parentElement && wrap.parentElement._pdf;
  if (!view) return undefined;
  const text = String(sel).replace(/[ \t]+\n/g, "\n").trim();
  if (!text) return null;
  const pg = n => { const e = n && (n.nodeType === 1 ? n : n.parentElement); const p = e && e.closest(".page"); return p ? +p.dataset.pageNumber : 0; };
  const a = pg(r.startContainer), b = pg(r.endContainer) || a;
  const where = a ? ` p.${a}${b > a ? "-" + b : ""}` : "";
  return { text, ref: (view.ref || "PDF") + where, at: () => { const rs = r.getClientRects(); return rs[rs.length - 1] || r.getBoundingClientRect(); },
           file: !view.quoteHere };
}
/* The PDF the main pane shows (a PDF file's tab, a web PDF as a tab): find.js finds in it. */
function pdfShown() {
  if (!S.file) return null;
  const ed = typeof EDITORS !== "undefined" && EDITORS.get(S.file);
  if (ed && ed.host && ed.host._pdf) return ed.host._pdf;
  const fr = typeof WEB_FRAMES !== "undefined" && isWebTab(S.file) && WEB_FRAMES.get(S.file);
  return fr && fr._pdf ? fr._pdf : null;
}
function pdfFind(view, q, dir) {
  view.bus.dispatch("find", { source: null, type: dir === 0 ? "" : "again", query: q, caseSensitive: false, entireWord: false,
                              highlightAll: true, findPrevious: dir < 0, matchDiacritics: false });
}
function pdfFindClose(view) { view.bus.dispatch("findbarclose", { source: null }); }
