"use strict";
/* ===================================================================== a site as a main tab ("web:<url>")
   A web address opened from ⌘O ("Open as a tab") or a side tab's menu: a file tab whose path is "web:" + the url, kept
   with the group's tabs (the server's layout) like any. It shows the site in a frame with the side tab's bar (where it
   is, Reload, Copy link, Open in the browser), sandboxed as a site beside is (side.js ensureFrame); its frame stays while
   the tab is open, so going back keeps its page. Its keys: framekeys.js in it (the Mac app), handled as from beside. */
const isWebTab = p => typeof p === "string" && p.startsWith("web:");
const webTabUrl = p => isWebTab(p) ? p.slice(4) : "";
const WEB_TITLES = LS.get("webTitles", {});  // path → the title it was opened with
function webTabInfo(p) {
  const url = webTabUrl(p);
  let host = url; try { host = new URL(url).host; } catch {}
  return { kind: "web", title: WEB_TITLES[p] || host, icon: "external" };
}
const WEB_FRAMES = new Map();  // path → iframe
function openWebTab(url, { title = "" } = {}) {
  if (EMBED) { window.parent.postMessage({ orbit: "open-web-tab", url, title }, location.origin); return; }
  const path = "web:" + url;
  if (title) { WEB_TITLES[path] = title; LS.set("webTitles", WEB_TITLES); }
  openFile(path, { pinned: true });
}
function webFrame(path) {
  let fr = WEB_FRAMES.get(path);
  if (fr) return fr;
  if (looksPdf(webTabUrl(path))) {  // a PDF: drawn here by PDF.js (pdfview.js), quoted with its page
    fr = pdfHost(webTabUrl(path), false);
    $("#webframes").appendChild(fr);
    WEB_FRAMES.set(path, fr);
    return fr;
  }
  fr = document.createElement("iframe");
  fr.title = webTabInfo(path).title;
  fr.setAttribute("sandbox", "allow-scripts allow-popups allow-forms allow-same-origin allow-popups-to-escape-sandbox allow-downloads allow-modals");
  fr.setAttribute("referrerpolicy", "no-referrer");
  fr.setAttribute("allow", "clipboard-write; fullscreen");
  fr.setAttribute("src", webTabUrl(path));
  swapToPdf(fr, webTabUrl(path), false, d => { WEB_FRAMES.set(path, d); if (S.file === path) showWebTab(path); });  // (a site that serves a PDF)
  $("#webframes").appendChild(fr);
  WEB_FRAMES.set(path, fr);
  return fr;
}
function dropWebFrame(path) { const fr = WEB_FRAMES.get(path); if (fr) { fr.remove(); WEB_FRAMES.delete(path); } }
function showWebTab(path) {
  const url = webTabUrl(path), fr = webFrame(path);
  for (const [p, f] of WEB_FRAMES) f.hidden = p !== path;
  let host = url; try { host = new URL(url).host; } catch {}
  const mixed = location.protocol === "https:" && /^http:/i.test(url);
  $("#webbar").innerHTML = `<span class="sw-host" title="${esc(url)}">${esc(host)}</span>` +
    (fr.dataset.pdf ? `<span class="sw-note">PDF</span>` : mixed ? `<span class="sw-note">http: shown only in the browser</span>` : `<span class="sw-note" title="Some sites refuse to be shown inside another page: open those in the browser">blank? open it in the browser</span>`) +
    `<button class="ibtn sm" data-ww="beside" title="Open beside instead">${I("panel", 12)}</button>` +
    `<button class="ibtn sm" data-ww="reload" title="Reload">${I("refresh", 12)}</button>` +
    `<button class="ibtn sm" data-ww="copy" title="Copy link">${I("copy", 12)}</button>` +
    `<button class="btn sm quiet" data-ww="open" title="Open in the browser">Open in browser</button>`;
  renderStatus();
  if (mayFocus() && !modal) fr.focus();
}
$("#webbar").addEventListener("click", e => {
  const b = e.target.closest("[data-ww]"), p = S.file; if (!b || !isWebTab(p)) return;
  const url = webTabUrl(p);
  if (b.dataset.ww === "open") openUrl(url);
  else if (b.dataset.ww === "copy") copyText(url);
  else if (b.dataset.ww === "reload") { const fr = WEB_FRAMES.get(p); if (!fr) return; if (fr.dataset.pdf) pdfView(fr, webPdfSrc(url), { ref: pdfRef(url) }); else fr.setAttribute("src", url); }
  else if (b.dataset.ww === "beside") { closeFile(p); openSide({ kind: "web", url, title: webTabInfo(p).title }); }
});
/* Its frame's keys (framekeys.js): Orbit's, run as in the main pane (⌘W closes this tab, ⌘⇧O goes beside). */
const fromWebTab = src => [...WEB_FRAMES.values()].some(f => f.contentWindow === src);
