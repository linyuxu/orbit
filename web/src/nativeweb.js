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
   from beside (⌘W closes that side tab or main tab, ⌘⇧[ ] go to the next tab).
   ⌘R in it reloads it. Its zoom is its own, kept per host (⌘− ⌘= ⌘0 in it, the % on its bar), times the page's: a site shows at 100% as
   Safari would, which a narrow side panel may want smaller. */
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
// (a popover too: the status bar's Usage, the meetings', a file's: drawn above it, it would be cut where the site is;
// not a tooltip or the dictation pill: the site would blink out as the pointer passes)
const OVER = ".menu, .dialog, .finder, .backdrop, .settings-modal, #lightbox:not([hidden]), #usagepop, #meetpop, .afpop";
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
    if (v.made) nativeZoom(id);  // (another host, the page's zoom changed)
    const rect = [r.left, r.top, r.width, r.height].map(n => Math.round(n)).join(",");
    if (v.shown && rect === v.rect) continue;
    v.shown = true; v.rect = rect;
    const [x, y, w, h] = rect.split(",");
    if (!v.made) { v.made = true; v.z = siteZoom(v) * (S.zoom || 1); nativeAsk("open", { id, url: v.url, x, y, w, h, z: v.z }); }
    else nativeAsk("bounds", { id, x, y, w, h });
  }
}
setInterval(() => { if (SITEVIEW.views.size) nativeSync(); }, 250);  // (a menu opening over it, the panel moving)
addEventListener("resize", nativeSync);
function nativeNav(id, op) { nativeAsk("nav", { id, op }); }
const SITE_ZOOM = LS.get("siteZoom", {});  // host → zoom (1 left out)
const ZOOM_STEPS = [0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
const hostOf = u => { try { return new URL(u).host; } catch { return ""; } };
const siteZoom = v => SITE_ZOOM[hostOf(v.cur)] || 1;
function nativeZoom(id) {
  const v = SITEVIEW.views.get(id); if (!v || !v.made) return;
  const z = Math.round(siteZoom(v) * (S.zoom || 1) * 1000) / 1000;
  if (v.z !== z) { v.z = z; nativeAsk("zoom", { id, z }); }
}
function setSiteZoom(id, z) {
  const v = SITEVIEW.views.get(id), h = v && hostOf(v.cur); if (!h) return;
  z = Math.max(ZOOM_STEPS[0], Math.min(ZOOM_STEPS[ZOOM_STEPS.length - 1], z));
  if (Math.abs(z - 1) < 0.001) delete SITE_ZOOM[h]; else SITE_ZOOM[h] = z;
  LS.set("siteZoom", SITE_ZOOM);
  for (const k of SITEVIEW.views.keys()) nativeZoom(k);  // (its other tabs on that host too)
  siteBars();
}
function stepSiteZoom(id, d) {  // ⌘= ⌘− ⌘0
  const v = SITEVIEW.views.get(id); if (!v) return;
  const z = siteZoom(v);
  setSiteZoom(id, d === 0 ? 1 : d > 0 ? (ZOOM_STEPS.find(s => s > z + 0.001) || z) : ([...ZOOM_STEPS].reverse().find(s => s < z - 0.001) || z));
}
function siteZoomMenu(id, btn) {
  const v = SITEVIEW.views.get(id); if (!v) return;
  const z = siteZoom(v), r = btn.getBoundingClientRect(), k = rectScale();
  menu(ZOOM_STEPS.map(s => ({ label: Math.round(s * 100) + "%", iconHtml: Math.abs(s - z) < 0.001 ? I("check", 12) : "", run: () => setSiteZoom(id, s) })),
    { at: { x: r.left / k, y: r.bottom / k } });
}
const zoomButton = (id, attr) => {
  const v = SITEVIEW.views.get(id), z = v ? siteZoom(v) : 1;
  return `<button class="btn sm quiet" ${attr}="zoom" title="This site's zoom (⌘− ⌘= ⌘0 in it)">${Math.round(z * 100)}%</button>`;
};
function siteBars() {
  if (typeof renderSideWeb === "function" && S.side && S.side.kind === "web") renderSideWeb(S.side);
  if (typeof showWebBar === "function") showWebBar();
}
const SITE_ZOOM_KEYS = { "M:Equal": 1, "MS:Equal": 1, "M:Minus": -1, "M:Digit0": 0 };
/* ⌘L in a site (a webview of its own, or a frame beside: framekeys.js sends its selection): quoted with the page's
   title and address, as a PDF's is. A site beside quotes into the main input; a site as a main tab into the session
   beside it (as a file does). */
function siteQuote(el, { text = "", url = "", title = "" } = {}) {
  text = String(text).trim(); if (!text) return focusUrlField(el);  // (none selected: ⌘L goes to its address, as in a browser)
  url = /^https?:\/\//i.test(url) ? String(url) : "";
  const t = String(title || "").trim(), ref = t && url ? `${t} — ${url}` : t || url || "a web page";
  const beside = S.side && sideFrame() === el;
  const r = el.getBoundingClientRect();
  quoteTo({ text, ref, at: () => ({ left: r.left + 40, bottom: r.top + 40 }), file: !beside });
}
/* A site's address on its bar, editable as a browser's: ⌘L (nothing selected in it) goes there, ⏎ loads what was typed
   (an address; a bare host: https; words: a search) and gives the site the keyboard, Esc puts the address back. */
const urlField = url => `<input class="sw-url" spellcheck="false" autocomplete="off" value="${esc(url)}" title="${esc(url)} (⌘L)">`;
function urlTyped(s) {
  s = s.trim();
  if (!s) return "";
  if (/^https?:\/\//i.test(s)) return s;
  if (/^(localhost|127\.0\.0\.1|\[[0-9a-f:]+\])(:\d+)?(\/|$)/i.test(s)) return "http://" + s;
  if (!/\s/.test(s) && /^[^/]+\.[a-z]{2,}(:\d+)?(\/.*)?$/i.test(s)) return "https://" + s;
  return "https://www.google.com/search?q=" + encodeURIComponent(s);
}
function siteOfBar(f) {  // the site a bar's address field is for: {el, side} (beside, or the main tab's)
  if (f.closest("#sideweb")) { const el = S.side && sideFrame(); return el ? { el, side: true } : null; }
  const el = isWebTab(S.file) && WEB_FRAMES.get(S.file); return el ? { el, side: false } : null;
}
function focusUrlField(el) {
  const f = $(S.side && sideFrame() === el ? "#sideweb .sw-url" : "#webbar .sw-url");
  if (!f) return;
  if (el.dataset.native) nativeAsk("page", {});  // (the keyboard from the site's webview to the page: typing goes here)
  f.focus(); f.select();
}
function urlFieldKey(e, combo) {  // keys.js asks first: ⏎ and Esc in an address field
  const f = e.target; if (!f || !f.matches || !f.matches(".sw-url")) return false;
  if (combo !== "Enter" && combo !== "Escape") return false;
  const at = siteOfBar(f); if (!at) return false;
  const { el } = at, v = el.dataset.native ? SITEVIEW.views.get(el.dataset.native) : null;
  if (combo === "Enter") {
    const url = urlTyped(f.value); if (!url) return true;
    if (v) { v.cur = url; v.loading = true; nativeAsk("go", { id: el.dataset.native, url }); }
    else if (el.tagName === "IFRAME") { el.setAttribute("src", url); if (at.side && S.side) { S.side.url = url; saveUi(); } }
    f.value = url;
  } else f.value = v ? v.cur : at.side ? S.side.url : (el.getAttribute("src") || webTabUrl(S.file));  // (Esc: where it is)
  f.blur(); el.focus();  // (the site has the keyboard: a webview's, the app gives it)
  siteBars();
  return true;
}
document.addEventListener("focusout", e => { if (e.target.matches && e.target.matches(".sw-url")) setTimeout(siteBars, 0); });  // (what changed while typing)
/* The page focused something of its own (a dialog's field, the input) while the keyboard is in a site: it comes back
   (a dialog is modal: its keys are its own). */
document.addEventListener("focusin", e => {
  if (SITEVIEW.on && SITEVIEW.views.size && !SITEVIEW.quiet && !document.hasFocus() && !(e.target.classList && e.target.classList.contains("nativeweb")))
    nativeAsk("page", {});
}, true);
/* One of Orbit's keys in a site (the app gave the page the keyboard back): as from a frame beside, or as a main tab's. */
window.deskSiteKey = (id, combo, more = {}) => {
  const v = SITEVIEW.views.get(String(id));
  if (v && combo === "M:KeyL") { siteQuote(v.el, more); return; }
  if (v && combo in SITE_ZOOM_KEYS) { stepSiteZoom(String(id), SITE_ZOOM_KEYS[combo]); return; }  // (the keyboard stays in it)
  if (v && combo === "M:KeyR") { nativeNav(String(id), "reload"); return; }  // ⌘R: the site reloads, as in a browser
  if (!v || !ORBIT_FRAME_KEYS.includes(combo)) return;
  if (modal) {  // (a dialog is up: its key, as typed in it; the keyboard is the page's again)
    nativeAsk("page", {}); modalKey(combo, "site"); return;
  }
  SITEVIEW.quiet = true; v.el.focus({ preventScroll: true }); SITEVIEW.quiet = false;  // (the key acts on what has it)
  if (S.side && sideFrame() === v.el) runForwarded(combo);
  else if (combo === "CX:1") onlyMain();
  else { const fn = BINDINGS.get(combo); if (fn) fn(); }
  setTimeout(() => {  // (the key moved the keyboard to the page's own: the app gives it the keyboard)
    const a = document.activeElement;
    if (!(a && a.classList && a.classList.contains("nativeweb") && SITEVIEW.views.has(a.dataset.native))) nativeAsk("page", {});
  }, 0);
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
