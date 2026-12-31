/* Orbit: its keys from this side tab */
/* Orbit's keys inside a page of another origin in a side tab (a site: ⌘P a URL; an agent's page: orbit-agent show),
   whose keys never reach Orbit's page. The one copy, used three ways: the server puts it into an agent's page
   (handler.py _show_page), the Mac app into every frame it shows (app/src/main.rs: include_str!), and the page loads it
   for the list (side.js: ORBIT_FRAME_KEYS, the only ⌘ keys it takes from such a frame).
   - Moving about is Orbit's everywhere (interaction.md: one keyboard): ⌃N ⌃P ⌃F ⌃B scroll as ↓ ↑ → ←, ⌃V ⌥V a page,
     ⌥⇧, ⌥⇧. the top and the end; in a text field they stay the field's (macOS's own ⌃N ⌃P ⌃F ⌃B move its caret).
   - Orbit's ⌘ keys below go to Orbit (⌘⇧O back to the main panel, ⌘W, ⌘\ …); the page's own (⌘C, ⌘F …) stay its own.
   - ⌘L with a selection quotes it into Orbit with the page's address (as ⌘L in a file or a PDF); with none it goes to
     the site's address on its bar, as in a browser.
   It acts only in a frame directly in Orbit's page and of another origin (Orbit's own frames have keys.js), once (the
   app's copy runs first, at the document's start; a key it takes stops there: an older server's copy in the page never
   sees it, nor does the site). */
var ORBIT_FRAME_KEYS = ["MS:KeyO", "M:KeyW", "AS:BracketLeft", "AS:BracketRight", "M:Backslash", "MS:BracketLeft",
  "MS:BracketRight", "M:KeyO", "M:KeyP", "MC:KeyP", "MS:KeyE", "M:KeyK", "M:KeyJ", "M:KeyN", "M:KeyB", "MS:KeyP", "M:KeyI", "M:Comma",
  "M:Slash", "MS:KeyR", "M:Digit1", "M:Digit2", "M:Digit3", "M:Digit4", "M:Digit5", "M:Digit6", "M:Digit7", "M:Digit8",
  "M:Digit9",
  // the panels' (commands.js "Panels"): an edge ⌃⌥H ⌃⌥L ⌃⌥K ⌃⌥J, ⌘T, ⌘⇧I, ⌃X 1; moving tabs; the views; a voice call's
  "CA:KeyH", "CA:KeyL", "CA:KeyK", "CA:KeyJ", "M:KeyT", "MS:KeyI", "CX:1", "MC:KeyH", "MC:KeyL", "MC:KeyS", "MC:KeyC",
  "MS:KeyC", "MS:KeyD", "MS:KeyF", "MS:KeyV", "MS:KeyA"];
(function () {
  /* A site in the Mac app's webview of its own (app/src/browser.rs: __ORBIT_SITE__) is a page on its own: its keys go
     to Orbit through the app (a window it asks for and denies), not to a parent. */
  var site = window.__ORBIT_SITE__ === true && window.top === window, open0 = window.open;
  if (window.__orbitFrameKeys) return;
  if (!site) {
    if (window.top === window || window.parent !== window.top) return;
    try { if (window.parent.document) return; } catch (e) { /* another origin: ours to do */ }
  }
  window.__orbitFrameKeys = true;
  var toOrbit = function (c, more) {
    if (site) {
      var q = "combo=" + encodeURIComponent(c);
      for (var k in more || {}) q += "&" + k + "=" + encodeURIComponent(more[k]);
      open0.call(window, "http://orbit-shell.invalid/browser-key?" + q, "_blank");
    } else parent.postMessage({ orbit: "web-key", combo: c, text: more && more.text, url: more && more.url, title: more && more.title }, "*");
  };
  var lastAt = null, chordX = false;
  addEventListener("pointerdown", function (e) { lastAt = e.target; }, true);
  var editable = function (el) {
    return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  };
  var scrolls = function (el, x) {
    var s = getComputedStyle(el), o = x ? s.overflowX : s.overflowY;
    return /auto|scroll|overlay/.test(o) && (x ? el.scrollWidth > el.clientWidth + 1 : el.scrollHeight > el.clientHeight + 1);
  };
  /* What scrolls: around the focus, else what was last touched, else the page, else its biggest scrolling box. */
  var target = function (x) {
    var from = document.activeElement && document.activeElement !== document.body ? document.activeElement : lastAt;
    for (var el = from; el && el !== document.documentElement; el = el.parentElement) if (scrolls(el, x)) return el;
    var se = document.scrollingElement || document.documentElement;
    if (x ? se.scrollWidth > se.clientWidth + 1 : se.scrollHeight > se.clientHeight + 1) return se;
    var best = null, area = 0, all = document.querySelectorAll("body *");
    for (var i = 0; i < all.length && i < 5000; i++) {
      var e = all[i]; if (!scrolls(e, x)) continue;
      var a = e.clientWidth * e.clientHeight; if (a > area) { area = a; best = e; }
    }
    return best || se;
  };
  var MOVE = { "C:KeyN": [0, 40], "C:KeyP": [0, -40], "C:KeyF": [40, 0], "C:KeyB": [-40, 0],
               "C:KeyV": [0, "pg"], "A:KeyV": [0, "-pg"], "AS:Comma": [0, "top"], "AS:Period": [0, "end"] };
  addEventListener("keydown", function (e) {
    if (e.isComposing) return;
    var m = (e.metaKey ? "M" : "") + (e.ctrlKey ? "C" : "") + (e.altKey ? "A" : "") + (e.shiftKey ? "S" : "");
    if (chordX) {  // ⌃X then 1: every panel beside the main one closed (Emacs's C-x 1)
      chordX = false;
      if (!m && e.code === "Digit1") { e.preventDefault(); e.stopImmediatePropagation(); toOrbit("CX:1"); return; }
    }
    if (!m) return;
    var c = m + ":" + e.code, mv = MOVE[c];
    if (c === "C:KeyX" && !editable(e.target)) { chordX = true; e.preventDefault(); e.stopImmediatePropagation(); return; }
    if (mv) {
      if (editable(e.target)) return;
      e.preventDefault(); e.stopImmediatePropagation();
      var x = mv[0] !== 0, el = target(x), d = x ? mv[0] : mv[1], pg = (x ? el.clientWidth : el.clientHeight) * 0.85;
      if (d === "top") el.scrollTo({ top: 0 });
      else if (d === "end") el.scrollTo({ top: el.scrollHeight });
      else el.scrollBy(x ? { left: d } : { top: d === "pg" ? pg : d === "-pg" ? -pg : d });
      return;
    }
    if (c === "M:KeyL") {  // ⌘L: the selection quoted into Orbit, with where it is (none: to the site's address on its bar)
      var sel = String(getSelection() || "").trim();
      e.preventDefault(); e.stopImmediatePropagation();
      toOrbit(c, { text: sel.slice(0, 20000), url: location.href, title: document.title });
      return;
    }
    if (ORBIT_FRAME_KEYS.indexOf(c) < 0 && !(site && /^(MS?:(Equal|Minus|Digit0)|M:KeyR)$/.test(c))) return;  // (a site's zoom, ⌘R: Orbit's)
    e.preventDefault(); e.stopImmediatePropagation();
    toOrbit(c);
  }, true);

  /* ⌘F in the page: a find bar of its own, at its top right. The app's webview has no find bar of its own, and Orbit's
     page cannot reach into another origin, so ⌘F did nothing here. The page's own ⌘F (a site that has one: it takes the
     key) stays the page's. ⏎ / ⇧⏎ or ⌘G / ⌘⇧G next / previous, Esc closes. Matches are marked with CSS highlights
     (the page's selection and scroll are left alone but for the match shown). */
  var F = { host: null, q: null, n: null, ranges: [], i: -1, last: "" };
  var HL = !!(window.CSS && CSS.highlights && window.Highlight);
  var findRanges = function (q) {
    var out = [], ql = q.toLowerCase();
    if (!ql) return out;
    var w = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT, { acceptNode: function (t) {
      var p = t.parentElement;
      if (!p || p === F.host || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(p.tagName)) return NodeFilter.FILTER_REJECT;
      return p.getClientRects().length ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    } });
    for (var t = w.nextNode(); t && out.length < 5000; t = w.nextNode()) {
      var s = t.data.toLowerCase(), k = s.indexOf(ql);
      while (k >= 0) { var r = document.createRange(); r.setStart(t, k); r.setEnd(t, k + ql.length); out.push(r); k = s.indexOf(ql, k + ql.length); }
    }
    return out;
  };
  var paint = function () {
    F.n.textContent = F.ranges.length ? (F.i + 1) + "/" + F.ranges.length : (F.q.value ? "0/0" : "");
    if (!HL) return;
    CSS.highlights.set("orbit-find", new Highlight(...F.ranges));
    if (F.ranges[F.i]) CSS.highlights.set("orbit-find-cur", new Highlight(F.ranges[F.i])); else CSS.highlights.delete("orbit-find-cur");
  };
  var findStep = function (d) {
    var q = F.q.value;
    if (q !== F.last || F.ranges.some(function (r) { return !r.startContainer.isConnected; })) {
      F.last = q; F.ranges = findRanges(q); F.i = F.ranges.length ? 0 : -1; d = 0;
    }
    if (!F.ranges.length) { paint(); return; }
    F.i = (F.i + d + F.ranges.length) % F.ranges.length;
    var r = F.ranges[F.i], el = r.startContainer.parentElement;
    if (!HL) { var s = getSelection(); s.removeAllRanges(); s.addRange(r); }
    if (el) el.scrollIntoView({ block: "center", inline: "nearest" });
    paint();
  };
  var closeFind = function () {
    if (!F.host || F.host.hidden) return;
    F.host.hidden = true;
    if (HL) { CSS.highlights.delete("orbit-find"); CSS.highlights.delete("orbit-find-cur"); }
  };
  var openFind = function () {
    if (!F.host) {
      F.host = document.createElement("orbit-find");
      var root = F.host.attachShadow({ mode: "closed" });
      root.innerHTML = "<style>:host{all:initial;position:fixed;top:8px;right:12px;z-index:2147483647}" +
        ".b{display:flex;align-items:center;gap:4px;padding:4px 6px;background:#fff;color:#222;border:1px solid #ccc;" +
        "border-radius:8px;box-shadow:0 4px 14px rgba(0,0,0,.18);font:13px -apple-system,system-ui,sans-serif}" +
        "input{width:180px;font:inherit;padding:3px 6px;border:1px solid #ccc;border-radius:5px;outline:none}" +
        "input:focus{border-color:#4a8cf7}.n{min-width:44px;text-align:right;color:#777;font-variant-numeric:tabular-nums}" +
        "button{all:unset;cursor:pointer;padding:2px 6px;border-radius:4px;color:#555}button:hover{background:#eee}" +
        "@media (prefers-color-scheme: dark){.b{background:#2a2a2a;color:#eee;border-color:#555}input{background:#1e1e1e;color:#eee;border-color:#555}button{color:#ccc}button:hover{background:#3a3a3a}}</style>" +
        "<div class=b><input placeholder='Find in page' spellcheck=false><span class=n></span>" +
        "<button data-d='-1' title='Previous (⇧⏎)'>↑</button><button data-d='1' title='Next (⏎)'>↓</button><button data-x title='Close (Esc)'>✕</button></div>";
      F.q = root.querySelector("input"); F.n = root.querySelector(".n");
      F.q.addEventListener("input", function () { F.last = null; findStep(0); });
      F.q.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); findStep(e.shiftKey ? -1 : 1); }
        else if (e.key === "Escape") { e.preventDefault(); closeFind(); }
        e.stopPropagation();
      });
      root.addEventListener("mousedown", function (e) {
        var b = e.target.closest && e.target.closest("button"); if (!b) return;
        e.preventDefault();
        if (b.hasAttribute("data-x")) closeFind(); else findStep(+b.getAttribute("data-d"));
      });
      if (HL) {
        var st = document.createElement("style");
        st.textContent = "::highlight(orbit-find){background:rgba(255,213,0,.45);color:inherit}::highlight(orbit-find-cur){background:#ff9632;color:#000}";
        (document.head || document.documentElement).appendChild(st);
      }
      (document.body || document.documentElement).appendChild(F.host);
    }
    F.host.hidden = false;
    var sel = String(getSelection() || "").trim();
    if (sel && sel.length < 80 && sel.indexOf("\n") < 0) F.q.value = sel;
    F.q.focus(); F.q.select(); F.last = null; findStep(0);
  };
  var findKey = function (e) {  // (bubbling, on window, after the page's own handlers: one that takes ⌘F keeps it)
    if (e.defaultPrevented || e.isComposing) return;
    var c = (e.metaKey ? "M" : "") + (e.ctrlKey ? "C" : "") + (e.altKey ? "A" : "") + (e.shiftKey ? "S" : "") + ":" + e.code;
    if (c === "M:KeyF") { e.preventDefault(); openFind(); }
    else if (F.host && !F.host.hidden && (c === "M:KeyG" || c === "MS:KeyG")) { e.preventDefault(); findStep(c === "M:KeyG" ? 1 : -1); }
    else if (F.host && !F.host.hidden && c === ":Escape") closeFind();
  };
  addEventListener("keydown", findKey);
  /* This runs at the document's start, before the page's scripts: listeners on window run in the order they were added,
     so ours goes again to the end once the page has loaded (after the handlers its scripts added). */
  addEventListener("load", function () { removeEventListener("keydown", findKey); addEventListener("keydown", findKey); });
})();
