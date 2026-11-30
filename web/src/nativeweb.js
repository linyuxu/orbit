"use strict";
/* ===================================================================== a site beside, in the app: a webview of its own
   In the Mac app a site (a web side tab, a web tab) is not a frame but a webview of its own, laid by the app over the
   place this page keeps for it (app/src/browser.rs): a frame shows only a site that allows being framed (Google, many
   sign-in pages refuse), a webview of its own shows any, signed in as the app's store has it. Elsewhere (a browser, the
   iPad) it stays a frame.
   The place is an empty block (.nativeweb) where the frame would be. Its rect goes to the app when it moves (a resize,
   the panel's width, the zoom) and the webview hides when the place is out of sight (another tab, the panel put away)
   or when a menu, a dialog or a finder is over it (the webview is drawn above the page: it would cover them).
   The app tells where the site went, its title and when it loads (deskBrowser): the bar above it says so.
   The keyboard: the page focusing the place (⌘⇧O to it, its tab shown) puts the keyboard into the site; Orbit's keys
   in the site (framekeys.js there) come back through the app (deskSiteKey), the keyboard back in the page, and run as
   from beside (⌘W closes that side tab or main tab, ⌘⇧[ ] go to the next tab). */
const SITEVIEW = { on: false, views: new Map() };  // id → {el, url, shown, rect, cur, title, loading}
SITEVIEW.on = !EMBED && typeof inApp === "function" && inApp();
function nativeAsk(what, params) {
  const top = window.parent !== window ? window.parent : window;
  const f = top.document.createElement("iframe");
  f.style.display = "none";
  f.src = `http://orbit-shell.invalid/browser-${what}?` + new URLSearchParams({ win: WIN || "main", ...params });
  top.document.body.append(f);
  setTimeout(() => f.remove(), 2000);
}
/* The place for a site: an empty block; the app's webview is laid over it. */
function nativePlace(id, url) {
  const el = document.createElement("div"); el.className = "nativeweb"; el.tabIndex = -1; el.dataset.native = id;
  SITEVIEW.views.set(id, { el, url, shown: false, rect: "", cur: url, title: "", loading: true, made: false });
  el.addEventListener("focus", () => { if (!SITEVIEW.quiet) nativeAsk("focus", { id }); });  // (the keyboard into the site)
  new ResizeObserver(nativeSync).observe(el);
  setTimeout(nativeSync, 0);
  return el;
}
function nativeDrop(id) {
  if (!SITEVIEW.views.has(id)) return;
  SITEVIEW.views.delete(id);
  nativeAsk("close", { id });
}
const OVER = ".menu, .dialog, .finder, .backdrop, .settings-modal, #lightbox:not([hidden])";
function covered(r) {  // a menu, a dialog over the place: the webview hides (it would cover it)
  for (const o of document.querySelectorAll(OVER)) {
    const b = o.getBoundingClientRect();
    if (b.width && b.height && b.left < r.right && b.right > r.left && b.top < r.bottom && b.bottom > r.top) return true;
  }
  return false;
}
function nativeSync() {
  if (!SITEVIEW.on) return;
  for (const [id, v] of SITEVIEW.views) {
    if (!v.el.isConnected) { nativeDrop(id); continue; }
    const r = v.el.getBoundingClientRect();
    const see = !v.el.hidden && v.el.offsetParent !== null && r.width > 4 && r.height > 4 && !covered(r);  // (a hidden window hides its webviews)
    if (!see) { if (v.shown) { v.shown = false; nativeAsk("hide", { id }); } continue; }
    const rect = [r.left, r.top, r.width, r.height].map(n => Math.round(n)).join(",");
    if (v.shown && rect === v.rect) continue;
    v.shown = true; v.rect = rect;
    const [x, y, w, h] = rect.split(",");
    if (!v.made) { v.made = true; nativeAsk("open", { id, url: v.url, x, y, w, h }); }
    else nativeAsk("bounds", { id, x, y, w, h });
  }
}
setInterval(() => { if (SITEVIEW.views.size) nativeSync(); }, 250);  // (a menu opening over it, the panel moving)
addEventListener("resize", nativeSync);
function nativeNav(id, op) { nativeAsk("nav", { id, op }); }
/* The page focused something of its own (a dialog's field, the input) while the keyboard is in a site: it comes back
   (a dialog is modal: its keys are its own). */
document.addEventListener("focusin", e => {
  if (SITEVIEW.on && SITEVIEW.views.size && !SITEVIEW.quiet && !document.hasFocus() && !(e.target.classList && e.target.classList.contains("nativeweb")))
    nativeAsk("page", {});
}, true);
/* One of Orbit's keys in a site (the app gave the page the keyboard back): as from a frame beside, or as a main tab's. */
window.deskSiteKey = (id, combo) => {
  const v = SITEVIEW.views.get(String(id));
  if (!v || !ORBIT_FRAME_KEYS.includes(combo)) return;
  if (modal) {  // (a dialog is up: its key, as typed in it; the keyboard is the page's again)
    nativeAsk("page", {}); modalKey(combo, "site"); return;
  }
  SITEVIEW.quiet = true; v.el.focus({ preventScroll: true }); SITEVIEW.quiet = false;  // (the key acts on what has it)
  if (S.side && sideFrame() === v.el) runForwarded(combo);
  else { const fn = BINDINGS.get(combo); if (fn) fn(); }
};
/* The app: the site went somewhere, has a title, loads. */
window.deskBrowser = d => {
  const v = d && SITEVIEW.views.get(String(d.id)); if (!v) return;
  if (d.url) v.cur = d.url;
  if (d.title != null) v.title = d.title;
  if (d.loading != null) v.loading = !!d.loading;
  if (d.error) toast("The site could not open: " + d.error);
  if (typeof renderSideWeb === "function" && S.side && S.side.id === d.id) renderSideWeb(S.side);
  if (typeof showWebBar === "function") showWebBar();
};
