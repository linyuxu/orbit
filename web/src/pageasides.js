/* Orbit: Ask Anywhere in this page */
/* Ask Anywhere inside a page Orbit shows (an agent's page, an .html file shown as a page: /show/<id>). The page runs
   sandboxed in an origin of its own, so Orbit's page cannot reach into it: the server puts this script in it
   (handler.py _show_page, with window.__ORBIT_PAGE__ = {source, title}), and the two talk by messages (asides.js, its
   pages' part):
     to Orbit    page-ready · page-sel {sel: {quote, prefix, suffix, rect} | null} · page-mark {k, rect} (a highlight
                 clicked) · page-pos {k, rect} (the open box's text moved: a scroll) · page-press · page-esc ·
                 page-menu {sel, link?, img?, at?} (⌘E with a selection; a right click: what is under it) · page-zoom {z} (⌘= ⌘- ⌘0 here: kept per page); each
                 with the page's source, title and width (vw)
     from Orbit  page-marks {asides: [{k, quote, title, kind}]} (the highlights, drawn again each time) · page-open {k}
                 (which text the open box is at: "sel", a highlight's k, or null) · page-unselect · page-zoom {z}
                 (the page's kept zoom) · page-zoom-step {d} (the Mac app's ⌘= ⌘- ⌘0: its menu has them)
   Text is found as Orbit finds a quote in an answer: whitespace not compared. */
(function () {
  if (window.__orbitPageAsides || window.parent === window || !window.__ORBIT_PAGE__) return;
  window.__orbitPageAsides = true;
  var info = window.__ORBIT_PAGE__ || {};
  var post = function (m) {
    m.source = info.source || ""; m.title = info.title || document.title || ""; m.vw = window.innerWidth;
    try { window.parent.postMessage(m, "*"); } catch (e) { /* the page gone */ }
  };
  var asides = [], open = null, lastRange = null, lastSent = "", styled = false;
  var box = function (x) { return { left: x.left, top: x.top, right: x.right, bottom: x.bottom }; };
  var rectOf = function (r) { var rs = r.getClientRects(); return box(rs.length ? rs[rs.length - 1] : r.getBoundingClientRect()); };
  var SKIP = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA)$/;
  function index() {
    var chars = [], map = [], root = document.body;
    if (!root) return { text: "", map: map };
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: function (n) {
      for (var p = n.parentElement; p && p !== root; p = p.parentElement) if (SKIP.test(p.tagName)) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT; } });
    for (var n = w.nextNode(); n; n = w.nextNode()) {
      for (var i = 0; i < n.data.length; i++) if (!/\s/.test(n.data[i])) { chars.push(n.data[i]); map.push([n, i]); }
    }
    return { text: chars.join(""), map: map };
  }
  function find(ix, quote) {
    var q = String(quote || "").replace(/\s/g, "");
    if (!q) return null;
    var i = ix.text.indexOf(q);
    if (i < 0) return null;
    var a = ix.map[i], b = ix.map[i + q.length - 1], r = document.createRange();
    r.setStart(a[0], a[1]); r.setEnd(b[0], b[1] + 1);
    return r;
  }
  function mark(r, k, title, note) {  // each text node's part of the range in a <mark> of its own
    var nodes = [], w = document.createTreeWalker(r.commonAncestorContainer.nodeType === 1 ? r.commonAncestorContainer : r.commonAncestorContainer.parentNode, NodeFilter.SHOW_TEXT);
    for (var n = w.nextNode(); n; n = w.nextNode()) if (r.intersectsNode(n)) nodes.push(n);
    nodes.forEach(function (t) {
      var s = t === r.startContainer ? r.startOffset : 0, e = t === r.endContainer ? r.endOffset : t.data.length;
      if (e <= s || !t.data.slice(s, e).trim()) return;
      var part = t;
      if (s > 0) part = part.splitText(s);
      if (e - s < part.data.length) part.splitText(e - s);
      var m = document.createElement("mark");
      m.className = "orbit-ahl" + (note ? " note" : ""); m.dataset.k = String(k); m.title = title || "";
      part.parentNode.insertBefore(m, part); m.appendChild(part);
    });
  }
  function draw() {
    if (!document.body) return;
    if (!styled) {
      var st = document.createElement("style");
      st.textContent = "mark.orbit-ahl{background:rgba(250,204,21,.38);color:inherit;border-radius:2px;cursor:pointer}" +
        "mark.orbit-ahl:hover{background:rgba(250,204,21,.62)}" +
        "mark.orbit-ahl.note{background:rgba(96,165,250,.3)}mark.orbit-ahl.note:hover{background:rgba(96,165,250,.5)}";
      (document.head || document.documentElement).appendChild(st); styled = true;
    }
    var old = document.querySelectorAll("mark.orbit-ahl");
    for (var i = 0; i < old.length; i++) { var m = old[i], p = m.parentNode; while (m.firstChild) p.insertBefore(m.firstChild, m); p.removeChild(m); p.normalize(); }
    asides.forEach(function (a) { var r = find(index(), a.quote); if (r) mark(r, a.k, a.title, a.kind === "note"); });  // (indexed again: a mark splits nodes)
  }
  function sel() {
    var s = window.getSelection();
    if (!s || !s.rangeCount || s.isCollapsed || !document.body) return null;
    var r = s.getRangeAt(0), quote = String(s).replace(/\s+/g, " ").trim();
    if (!quote) return null;
    var before = document.createRange(); before.setStart(document.body, 0); before.setEnd(r.startContainer, r.startOffset);
    var after = document.createRange(); after.setStart(r.endContainer, r.endOffset); after.setEnd(document.body, document.body.childNodes.length);
    lastRange = r.cloneRange();
    return { quote: quote.slice(0, 1000), prefix: before.toString().replace(/\s+/g, " ").slice(-48),
             suffix: after.toString().replace(/\s+/g, " ").slice(0, 48), rect: rectOf(r) };
  }
  var tm = 0;
  function report() {
    clearTimeout(tm);
    tm = setTimeout(function () {
      var x = sel(), key = x ? x.quote + JSON.stringify(x.rect) : "";
      if (key === lastSent) return;
      lastSent = key;
      post({ orbit: "page-sel", sel: x });
    }, 150);
  }
  var markRect = function (k) { var m = document.querySelector('mark.orbit-ahl[data-k="' + k + '"]'); return m ? box(m.getBoundingClientRect()) : null; };
  var moved = false;
  function onScroll() {
    if (String(window.getSelection() || "").trim()) report();
    if (open === null || moved) return;
    moved = true;
    requestAnimationFrame(function () {
      moved = false;
      var r = open === "sel" ? (lastRange ? rectOf(lastRange) : null) : markRect(open);
      if (r) post({ orbit: "page-pos", k: open, rect: r });
    });
  }
  document.addEventListener("selectionchange", report);
  document.addEventListener("mouseup", report, true);
  addEventListener("scroll", onScroll, true);
  addEventListener("resize", onScroll);
  document.addEventListener("mousedown", function () { post({ orbit: "page-press" }); }, true);
  document.addEventListener("click", function (e) {  // a session link (orbit://…): Orbit opens it (from this sandboxed
    // page's own origin the navigation goes nowhere)
    var a = e.target && e.target.closest && e.target.closest('a[href^="orbit://"]');
    if (a) { e.preventDefault(); post({ orbit: "page-link", url: a.getAttribute("href") }); }
  }, true);
  document.addEventListener("click", function (e) {
    var m = e.target && e.target.closest && e.target.closest("mark.orbit-ahl");
    if (!m || String(window.getSelection() || "").trim()) return;
    e.preventDefault();
    post({ orbit: "page-mark", k: +m.dataset.k, rect: box(m.getBoundingClientRect()) });
  }, true);
  /* Zoom, as a PDF's: ⌘= ⌘- ⌘0 (×1.1, ÷1.1, back to 1; 0.3–4), kept by Orbit for this page's source. */
  var zoom = 1;
  var setZoom = function (z) {
    zoom = Math.max(0.3, Math.min(4, Math.round((+z || 1) * 100) / 100));
    document.documentElement.style.zoom = zoom === 1 ? "" : String(zoom);
  };
  var zoomStep = function (d) { setZoom(d === 0 ? 1 : d > 0 ? zoom * 1.1 : zoom / 1.1); post({ orbit: "page-zoom", z: zoom }); };
  document.addEventListener("keydown", function (e) {
    if (e.metaKey && !e.ctrlKey && !e.altKey && (e.code === "Equal" || e.code === "Minus" || (e.code === "Digit0" && !e.shiftKey))) {
      e.preventDefault(); e.stopPropagation();
      zoomStep(e.code === "Equal" ? 1 : e.code === "Minus" ? -1 : 0);
      return;
    }
    if (e.key === "Escape") post({ orbit: "page-esc" });
    else if (e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && e.code === "KeyE") {
      var x = sel();
      if (x) { e.preventDefault(); e.stopPropagation(); post({ orbit: "page-menu", sel: x }); }
    }
  }, true);
  /* A right click: Orbit's menu for documents (a selection, a link, an image, else the page's), not the browser's. */
  document.addEventListener("contextmenu", function (e) {
    var t = e.target && e.target.closest ? e.target : null;
    var a = t && t.closest("a[href]"), img = t && t.closest("img"), x = sel(), el = a || img, s = window.getSelection();
    if (x && el && s.rangeCount && s.getRangeAt(0).intersectsNode(el) && (el.textContent || "").indexOf(String(s).trim()) >= 0) x = null;  // (a link's word, selected by the right click: the link's menu)
    e.preventDefault();
    post({ orbit: "page-menu", sel: x, link: a ? a.href : "", img: img ? (img.currentSrc || img.src) : "",
           at: { left: e.clientX, top: e.clientY, right: e.clientX, bottom: e.clientY } });
  }, true);
  addEventListener("message", function (e) {
    if (e.source !== window.parent) return;
    var m = e.data || {};
    if (m.orbit === "page-marks") { asides = Array.isArray(m.asides) ? m.asides : []; draw(); }
    else if (m.orbit === "page-open") open = m.k === undefined ? null : m.k;
    else if (m.orbit === "page-unselect") { try { window.getSelection().removeAllRanges(); } catch (er) { /* none */ } lastSent = ""; }
    else if (m.orbit === "page-zoom") setZoom(m.z);
    else if (m.orbit === "page-zoom-step") zoomStep(+m.d || 0);
  });
  var ready = function () { post({ orbit: "page-ready" }); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready); else ready();
})();
