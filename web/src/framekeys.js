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
})();
