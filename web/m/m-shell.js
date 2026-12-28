"use strict";
/* ===================================================================== the Shell view (a session's shell)
   The title bar's third toggle: the session's shell, in its folder, the same one the Mac's ⌘J shows (a pty the server
   owns: POST /api/shell, its output streamed, what is typed sent; another machine's session: through this server).
   Under it the keys a phone's keyboard lacks: Esc, Tab, Ctrl (held for the next key), the arrows, | ~ / -. */
const MSH = { term: null, fit: null, id: "", sid: "", es: null, out: Promise.resolve(), ctrl: false, dead: false, loading: null };
function mLoadXterm() {
  if (window.Terminal && window.FitAddon) return Promise.resolve();
  if (MSH.loading) return MSH.loading;
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/vendor/xterm.css"; document.head.appendChild(css);
  const js = src => new Promise((ok, bad) => { const e = document.createElement("script"); e.src = src; e.onload = ok; e.onerror = () => bad(new Error("cannot load " + src)); document.head.appendChild(e); });
  MSH.loading = js("/vendor/xterm.js").then(() => js("/vendor/xterm-fit.js"));
  return MSH.loading;
}
const mTermTheme = () => {
  const v = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  return { background: v("--bg") || "#f9f9f8", foreground: v("--ink") || "#1d1d1f", cursor: v("--ink") || "#1d1d1f",
           selectionBackground: "rgba(120,120,128,.3)" };
};
const mBytes = s => { const b = atob(s), a = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i); return a; };
/* The terminal's font: the Mac's terminal's (iTerm's default profile: GET /api/term-font, its file from the server, as
   the Mac's ⌘J has it), at its size and spacing; without one, the system's monospace (SF Mono). */
const M_MONO = "ui-monospace, SFMono-Regular, Menlo, monospace";
async function mTermFont() {
  if (MSH.font) return MSH.font;
  let o = { fontFamily: M_MONO, fontSize: 12, lineHeight: 1.15, letterSpacing: 0, fontWeight: "normal", fontWeightBold: "bold" };
  try {
    const f = await api("GET", "/api/term-font");
    if (f && f.font && f.file) {
      const faces = [[`url(${withToken(`/api/term-font/file/regular?v=${f.file}`)})`, f.variable ? "100 900" : "400"]]
        .concat(f.bold ? [[`url(${withToken(`/api/term-font/file/bold?v=${f.file}`)})`, "700"]] : []);
      let ok = false;
      for (const [src, weight] of faces) {
        try { const ff = await new FontFace("Orbit Term", src, { weight }).load(); document.fonts.add(ff); ok = ok || weight !== "700"; } catch {}
      }
      if (ok) {
        const w = f.weight || 400;
        o = { fontFamily: `"Orbit Term", ${M_MONO}`, fontSize: Math.max(10, Math.min(15, f.size || 12)), lineHeight: Math.max(1.05, f.line || 1),
              letterSpacing: Math.round(((f.letter || 1) - 1) * (f.size || 12)), fontWeight: w, fontWeightBold: f.variable ? Math.min(900, w + 300) : "bold" };
      }
    }
  } catch {}
  return (MSH.font = o);
}
function mShellFit() {
  if (!MSH.term || !MSH.fit || $("#shellview").offsetParent === null) return;
  try { MSH.fit.fit(); } catch {}
}
function mShellSend(d) {  // in order, one request at a time
  const id = MSH.id; if (!id) return;
  if (MSH.dead) { if (d === "\r") api("POST", `/api/shell/${encodeURIComponent(id)}/restart`).then(() => { MSH.dead = false; }).catch(e => toast(e.message)); return; }
  MSH.out = MSH.out.then(() => api("POST", `/api/shell/${encodeURIComponent(id)}/input`, { data: d })).catch(e => { if (!(e instanceof NotPaired)) toast("Shell: " + e.message); });
}
function mShellKey(d) {  // the keyboard's keys: Ctrl held makes a letter its control character
  if (MSH.ctrl && d.length === 1 && /[a-z@\[\]\\^_ ]/i.test(d)) { d = String.fromCharCode(d.toUpperCase().charCodeAt(0) & 0x1f); mCtrl(false); }
  mShellSend(d);
}
function mCtrl(on) { MSH.ctrl = on; const b = $("#mkeys [data-k='ctrl']"); if (b) b.classList.toggle("on", on); }
async function mShellOpen(sid = S.current) {
  if (!sid) return;
  try { await mLoadXterm(); } catch (e) { toast(e.message); return; }
  if (!MSH.term) {
    const fo = await mTermFont();
    if (MSH.term) return mShellOpen(sid);  // (made meanwhile)
    const t = new Terminal({ ...fo, cursorBlink: true, scrollback: 3000, theme: mTermTheme() });
    MSH.fit = new FitAddon.FitAddon(); t.loadAddon(MSH.fit);
    t.open($("#mterm"));
    t.onData(mShellKey);
    t.onResize(({ cols, rows }) => { if (MSH.id) api("POST", `/api/shell/${encodeURIComponent(MSH.id)}/resize`, { cols, rows }).catch(() => {}); });
    new ResizeObserver(mShellFit).observe($("#mterm"));
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { t.options.theme = mTermTheme(); });
    MSH.term = t;
  }
  requestAnimationFrame(mShellFit);
  if (MSH.sid === sid && MSH.es) return;
  mShellClose();
  let info;
  try { info = await api("POST", "/api/shell", { key: sid }); }
  catch (e) { if (!(e instanceof NotPaired)) MSH.term.write(`\r\n\x1b[2m[no shell: ${e.message}]\x1b[0m\r\n`); return; }
  if (S.current !== sid) return;
  MSH.id = info.id; MSH.sid = sid; MSH.dead = !info.alive;
  MSH.term.reset();
  const es = MSH.es = new EventSource(withToken(`/api/shell/${encodeURIComponent(info.id)}/stream`), { withCredentials: true });
  es.onmessage = ev => {
    if (es !== MSH.es) return;
    const m = JSON.parse(ev.data);
    if (m.t === "screen") { MSH.term.reset(); MSH.term.write(mBytes(m.d)); MSH.dead = !m.alive; mShellFit();
                            api("POST", `/api/shell/${encodeURIComponent(info.id)}/resize`, { cols: MSH.term.cols, rows: MSH.term.rows }).catch(() => {}); }
    else if (m.t === "data") MSH.term.write(mBytes(m.d));
    else if (m.t === "reset") MSH.term.reset();
    else if (m.t === "exit") { MSH.dead = true; MSH.term.write(`\r\n\x1b[2m[the shell exited${m.code != null ? " with code " + m.code : ""}: ⏎ starts a new one]\x1b[0m\r\n`); }
    else if (m.t === "gone") { mShellClose(); if (S.current === sid) mShellOpen(sid); }  // (the server restarted: a new one)
  };
}
function mShellClose() { if (MSH.es) { MSH.es.close(); MSH.es = null; } MSH.sid = ""; }
const MKEYS = [["esc", "Esc", "\x1b"], ["tab", "Tab", "\t"], ["ctrl", "Ctrl", null], ["up", "↑", "\x1b[A"], ["down", "↓", "\x1b[B"],
               ["left", "←", "\x1b[D"], ["right", "→", "\x1b[C"], ["pipe", "|", "|"], ["tilde", "~", "~"], ["slash", "/", "/"], ["dash", "-", "-"]];
/* The keys are not buttons (a button takes the focus, and iOS puts the keyboard away); a press keeps the focus where it
   is (mousedown's default moves it), and the terminal has it back after, the keyboard up as it was. The row scrolls. */
$("#mkeys").innerHTML = MKEYS.map(([k, l]) => `<span class="mk" role="button" data-k="${k}" aria-label="${k}">${esc(l)}</span>`).join("") +
  `<span class="mk kbd" role="button" data-k="kbd" aria-label="Keyboard">⌨</span>`;
for (const ev of ["mousedown", "pointerdown"]) $("#mkeys").addEventListener(ev, e => { if (e.target.closest("[data-k]")) e.preventDefault(); });
$("#mkeys").addEventListener("click", e => {
  const b = e.target.closest("[data-k]"); if (!b) return;
  const typing = document.body.classList.contains("kb");  // (the keyboard was up: it stays)
  if (b.dataset.k === "ctrl") mCtrl(!MSH.ctrl);
  else if (b.dataset.k !== "kbd") { const k = MKEYS.find(x => x[0] === b.dataset.k); if (k) mShellSend(k[2]); }
  if (MSH.term && (typing || b.dataset.k === "kbd")) { const ta = $("#mterm .xterm-helper-textarea"); if (ta && document.activeElement !== ta) MSH.term.focus(); }
});
addEventListener("pagehide", mShellClose);
document.addEventListener("visibilitychange", () => { if (!document.hidden && sideMode && sideMode() === "shell" && MSH.sid) { mShellClose(); mShellOpen(); } });  // (back from the background: the stream again)
