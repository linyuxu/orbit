"use strict";
/* ===================================================================== ⌘J shell (a pty the server owns) */
/* One login shell per session, in its folder. The pane follows the current session; the shell outlives the page.
   Keys go to the terminal except ⌘ shortcuts and ⌃⌥HJKL; Esc goes to the shell, Esc Esc leaves it. */
/* A session in a side tab has its own (the embedded page: under it, its width, its own height; hidden when it loads). */
const SH_LS = EMBED ? "sideShell" : "shell";
const SH = { shown: EMBED ? false : LS.get("shellShown", false), h: LS.get(SH_LS + "H", 0.38), term: null, fit: null, id: null, key: null, mode: "shell",
             unwatch: null, gone: false, dead: false, escAt: 0, out: Promise.resolve(), loading: null, info: null };
const shellEl = $("#shell");
const shellFocused = () => (!EMBED || EMBED.kind === "session") && SH.shown && shellEl.contains(document.activeElement);
function loadXterm() {
  if (window.Terminal && window.FitAddon) return Promise.resolve();
  if (SH.loading) return SH.loading;
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/vendor/xterm.css"; document.head.appendChild(css);
  const js = src => new Promise((ok, bad) => { const e = document.createElement("script"); e.src = src; e.onload = ok; e.onerror = () => bad(new Error("cannot load " + src)); document.head.appendChild(e); });
  SH.loading = js("/vendor/xterm.js").then(() => js("/vendor/xterm-fit.js"));
  return SH.loading;
}
function termTheme() {
  const v = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  return { background: v("--note-bg"), foreground: v("--note-ink"), cursor: v("--ink"), cursorAccent: v("--note-bg"),
           selectionBackground: v("--sel-focus") };
}
/* The terminal's font: iTerm's default profile's (Appearance → Terminal font: Like iTerm, the default), asked for by its
   PostScript name (it shows where it is installed: this Mac), at iTerm's size and spacing; else the code font. */
const TERM_FAMILY = "Orbit Term";
async function itermFont() {
  if (SH.itf !== undefined) return SH.itf;
  if (SH.itfP) return SH.itfP;
  SH.itfP = (async () => {
    let f = {};
    try { f = await api("GET", "/api/term-font"); } catch {}
    let ok = false;
    if (f && f.font) {
      /* The file the server found (WebKit keeps user-installed fonts from pages); else by name (a system font). A
         variable font is one face for every weight; a missing bold is synthesized. */
      const name = n => `local("${n.replace(/["\\]/g, "")}")`, base = f.font.split("_")[0].replace(/-[^-]*$/, "");
      const faces = f.file ? [[`url(/api/term-font/file/regular?v=${f.file})`, f.variable ? "100 900" : "400"]].concat(
                               f.bold ? [[`url(/api/term-font/file/bold?v=${f.file})`, "700"]] : [])
                           : [[name(f.font), "400"], [name(base + "-Bold"), "700"]];
      for (const [src, weight] of faces) {
        try { const ff = await new FontFace(TERM_FAMILY, src, { weight }).load(); document.fonts.add(ff); ok = ok || weight !== "700"; } catch {}
      }
    }
    SH.itf = ok ? f : null;
    return SH.itf;
  })();
  return SH.itfP;
}
/* {fontFamily, fontSize, lineHeight, letterSpacing} for the terminal now, and whether iTerm's thin strokes apply. */
async function termFontOptions() {
  const p = readPrefs(), code = { fontFamily: monoStack(p.codeFont), fontSize: clampSize(p.codeSize), lineHeight: 1.2, letterSpacing: 0,
                                  fontWeight: "normal", fontWeightBold: "bold", thin: false };
  if (p.termFont === "code") return code;
  const f = await itermFont();
  if (!f) return code;
  const dark = matchMedia("(prefers-color-scheme: dark)").matches, retina = devicePixelRatio > 1;
  const thin = f.thin === 3 || (f.thin === 4 && retina) || (f.thin === 2 && dark) || (f.thin === 1 && retina && dark);
  const w = f.weight || 400;
  return { fontFamily: `"${TERM_FAMILY}", ${monoStack(p.codeFont)}`, fontSize: f.size, lineHeight: Math.max(1, f.line),
           letterSpacing: Math.round((f.letter - 1) * f.size), fontWeight: w, fontWeightBold: f.variable ? Math.min(900, w + 300) : "bold", thin };
}
async function applyTermFont() {
  if (!SH.term) return;
  const o = await termFontOptions();
  Object.assign(SH.term.options, { fontFamily: o.fontFamily, fontSize: o.fontSize, lineHeight: o.lineHeight, letterSpacing: o.letterSpacing,
                                   fontWeight: o.fontWeight, fontWeightBold: o.fontWeightBold });
  $("#term").classList.toggle("thin", o.thin);
  fitShell();
}
function b64bytes(s) { const bin = atob(s); const a = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i); return a; }
async function ensureTerm() {
  await loadXterm();
  if (SH.term) return SH.term;
  const fo = await termFontOptions();
  try { await document.fonts.load(`${fo.fontSize}px ${fo.fontFamily}`); } catch {}  // (loaded before the terminal measures it)
  if (SH.term) return SH.term;  // (made meanwhile)
  const t = new Terminal({ fontFamily: fo.fontFamily, fontSize: fo.fontSize, lineHeight: fo.lineHeight, letterSpacing: fo.letterSpacing,
                           fontWeight: fo.fontWeight, fontWeightBold: fo.fontWeightBold,
                           cursorBlink: true, scrollback: 5000, allowProposedApi: false, macOptionIsMeta: true, theme: termTheme() });
  $("#term").classList.toggle("thin", fo.thin);
  SH.fit = new FitAddon.FitAddon(); t.loadAddon(SH.fit);
  t.open($("#term"));
  t.onData(d => {
    if (SH.dead) { if (d === "\r") restartShell(); return; }
    shellInput(d);
  });
  t.onResize(({ cols, rows }) => { if (SH.id) api("POST", `/api/shell/${SH.id}/resize`, { cols, rows }).catch(() => {}); });
  new ResizeObserver(() => fitShell()).observe($("#term"));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { t.options.theme = termTheme(); applyTermFont(); });
  SH.term = t;
  return t;
}
/* xterm's fit, then what it drew measured against the panel: a row or a column past it (the page's zoom: xterm's
   measures and the panel's are not quite the same) is taken off, so the last row is never under the status bar. */
function fitShell() {
  if (!(SH.term && SH.shown && SH.fit)) return;
  try {
    SH.fit.fit();
    const box = $("#term").getBoundingClientRect(), scr = $("#term .xterm-screen");
    for (let k = 0; scr && k < 4; k++) {
      const r = scr.getBoundingClientRect(), tall = r.bottom > box.bottom + 0.5, wide = r.right > box.right + 0.5;
      if (!tall && !wide) break;
      SH.term.resize(Math.max(2, SH.term.cols - (wide ? 1 : 0)), Math.max(1, SH.term.rows - (tall ? 1 : 0)));
    }
  } catch {}
}
function shellInput(d) {  // in order, one request at a time
  const id = SH.id;
  if (!id) return;
  SH.out = SH.out.then(() => api("POST", `/api/shell/${id}/input`, { data: d }))
    .catch(e => { if (e.status === 404 && id === SH.id) shellLost(); else toast("Shell: " + e.message); });
}
/* The shell is gone from the server: it restarted (a shell lives in its process, an agent's in the Harness Server).
   The pane gets a new one in the same folder by itself, and says so; what was typed into the old one is lost. */
async function shellLost() {
  if (SH.lost || !SH.key) return;
  SH.lost = true;
  const key = SH.key;
  SH.note = "\x1b[2m[Orbit's server restarted: this is a new shell]\x1b[0m\r\n";
  for (let k = 0; k < 10 && SH.key === key; k++) {
    try { await connectShell(key, { force: true }); break; }
    catch { await new Promise(ok => setTimeout(ok, 1000 + k * 500)); }  // (the server not back yet)
  }
  SH.lost = false;
}
/* The shell's handle at the main pane's foot (as the side panel's at its edge): hidden, a session in front, it shows
   the shell; shown, it sits on the shell's top edge and hides it (the same place both ways). */
function shellPeek() {
  const p = $("#shellpeek"); if (!p || EMBED) return;
  const s = cur(), on = SH.shown || (!!s && !S.file);
  p.hidden = !on;
  if (!on) return;
  p.classList.toggle("open", SH.shown);
  const html = SH.shown ? `${I("chev", 11)}` : `${I("terminal", 12)}<span>Shell</span>`;
  if (p.innerHTML !== html) p.innerHTML = html;
  p.title = SH.shown ? "Hide the shell (⌘J)" : `The shell in ${tilde(s.cwd)} (⌘J)`;
}
function applyShell() {
  shellEl.hidden = $("#hsplit").hidden = !SH.shown;
  shellPeek();
  document.documentElement.style.setProperty("--shellh", Math.round(SH.h * 1000) / 10 + "%");
  if (!EMBED) LS.set("shellShown", SH.shown);
  LS.set(SH_LS + "H", SH.h);
  if (SH.shown) requestAnimationFrame(fitShell);
}
function shellTitle() {
  const i = SH.info, s = S.sessions.get(SH.key);
  $("#shterm").hidden = !!(s && s.remote) || SH.mode === "term";  // another machine's shell lives in ⌘J (a terminal app here cannot reach it)
  $("#shkill").innerHTML = I("power", 13) + (SH.mode === "term" ? "Detach" : "Kill");
  $("#shkill").title = SH.mode === "term" ? "Detach from the agent's terminal (the agent runs on; ⏎ attaches again)" : "Kill the shell (it restarts on ⏎)";
  $("#shtitle").textContent = !i ? "shell" : SH.mode === "term" ? `the agent's terminal · ${s ? s.name : i.title || ""} (${i.shell})${SH.dead ? " · detached" : ""}`
    : `${i.shell || "shell"} · ${s ? s.name : i.title || ""} · ${tilde(i.cwd)}${SH.dead ? " · exited" : ""}`;
}
async function showShell(focus = true) {
  const s = cur();
  if (!s) { toast("Open a session first: the shell runs in its folder"); return; }
  SH.shown = true; applyShell();
  try {
    const t = await ensureTerm();
    await connectShell(s.id);
    fitShell();
    if (focus) t.focus();
  } catch (e) { toast("Shell: " + e.message); }
}
function hideShell() {
  const had = shellFocused();
  SH.shown = false; applyShell();
  if (had) focusMain();
}
/* The main page, with the keyboard on a session beside (or last there: the palette's Shell): its own shell, under it. */
function sideShellDo(what) {
  if (EMBED) return false;
  const c = focusCtx(), fr = c.side && c.sid && sideFrame();
  if (!fr) return false;
  fr.contentWindow.postMessage({ orbit: "do", what }, location.origin);
  return true;
}
function toggleShell() {  // three states: hidden → show + focus; shown, not focused → focus; focused → hide
  if (sideShellDo("shell")) return;
  if (SH.mode === "term") { SH.mode = "shell"; return showShell(true); }  // the agent's terminal was shown: the shell instead
  if (!SH.shown) return showShell(true);
  if (!shellFocused()) { if (SH.key !== S.current) return showShell(true); SH.term ? SH.term.focus() : showShell(true); return; }
  hideShell();
}
/* ⌘T: the agent's own terminal (a harness that declares one, Harness Protocol 1.1) in the same pane, attached on a pty
   the server owns. Closing the pane only detaches; the agent runs on. Same three states as ⌘J. */
function toggleTerminal() {
  if (sideShellDo("terminal")) return;
  const s = cur();
  if (!s) { toast("Open a session first"); return; }
  if (!s.terminal) { toast(`${s.name}'s agent has no terminal (⌘J is a shell in its folder)`); return; }
  if (SH.shown && SH.mode === "term" && SH.key === s.id) { if (!shellFocused()) { if (SH.term) SH.term.focus(); return; } hideShell(); return; }
  SH.mode = "term";
  showShell(true);
}
/* The window's shells over one stream (the server's shellmux.py): a browser keeps 6 connections to a server, and a
   stream per shell (the window's, each side tab's) left the requests too few: the shell froze. The window's page holds
   it (a side tab's page uses the window's: shellHub), opened with the first shell, shut a while after the last. A
   viewer is a key: its events (screen, data, reset, exit; gone: the shell is not there) come to it alone. */
const SHMUX = { es: null, mid: "", subs: new Map(), n: 0, idle: 0 };
function muxWatch(key) {
  const s = SHMUX.subs.get(key), mid = SHMUX.mid;
  if (!s || !mid) return;  // (no stream yet: its "mux" event adds every viewer)
  api("POST", `/api/shells/mux/${mid}/watch`, { key, id: s.id }).catch(e => {
    if (e.status === 404 && mid === SHMUX.mid) muxDeliver(key, JSON.stringify({ t: "gone", key }));  // (410: the stream went; its next one adds it)
  });
}
function muxDeliver(key, data) {
  const s = SHMUX.subs.get(key);
  if (s) { try { s.fn(data); } catch { SHMUX.subs.delete(key); } }  // (a side tab gone: dropped)
}
function muxOpen() {
  const es = SHMUX.es = new EventSource("/api/shells/stream");
  es.onmessage = ev => {
    if (es !== SHMUX.es) return;
    const m = JSON.parse(ev.data);
    if (m.t === "mux") { SHMUX.mid = m.mid; for (const k of SHMUX.subs.keys()) muxWatch(k); return; }
    muxDeliver(m.key, ev.data);
  };
  es.onerror = () => {  // (connecting again by itself; closed for good: opened again, a moment later)
    if (es !== SHMUX.es) return;
    SHMUX.mid = "";
    if (es.readyState === 2) { SHMUX.es = null; setTimeout(() => { if (SHMUX.subs.size && !SHMUX.es) muxOpen(); }, 1000); }
  };
}
window.shellWatch = (id, fn) => {
  const key = id + "#" + (++SHMUX.n);
  SHMUX.subs.set(key, { id, fn });
  clearTimeout(SHMUX.idle);
  if (!SHMUX.es) muxOpen(); else muxWatch(key);
  return () => {
    if (!SHMUX.subs.delete(key)) return;
    if (SHMUX.mid) api("POST", `/api/shells/mux/${SHMUX.mid}/unwatch`, { key }).catch(() => {});
    if (!SHMUX.subs.size) SHMUX.idle = setTimeout(() => { if (!SHMUX.subs.size && SHMUX.es) { SHMUX.es.close(); SHMUX.es = null; SHMUX.mid = ""; } }, 30000);
  };
};
function shellHub() {
  try { if (window.top !== window && window.top.location.origin === location.origin && window.top.shellWatch) return window.top.shellWatch; } catch {}
  return window.shellWatch;
}
addEventListener("pagehide", () => { if (SH.unwatch) SH.unwatch(); });  // (a side tab closed: its viewer off the window's stream)
async function connectShell(sid, { force = false } = {}) {
  const s = S.sessions.get(sid), mode = SH.mode === "term" && s && s.terminal ? "term" : "shell";
  if (!force && SH.key === sid && SH.connected === mode && SH.unwatch && !SH.gone) return;
  SH.mode = mode;
  const info = await api("POST", "/api/shell", mode === "term" ? { key: sid, terminal: true } : { key: sid });
  SH.connected = mode;
  if (SH.unwatch) SH.unwatch();
  SH.id = info.id; SH.key = sid; SH.info = info; SH.dead = !info.alive; SH.gone = false;
  SH.term.reset();
  const id = info.id;
  SH.unwatch = shellHub()(id, data => {
    if (SH.id !== id) return;
    const m = JSON.parse(data);
    if (m.t === "screen") { SH.term.reset(); SH.term.write(b64bytes(m.d)); SH.info = m; SH.dead = !m.alive; shellTitle();
                           if (SH.note) { SH.term.write(SH.note); SH.note = ""; }
                           const { cols, rows } = SH.term; api("POST", `/api/shell/${id}/resize`, { cols, rows }).catch(() => {}); }
    else if (m.t === "data") SH.term.write(b64bytes(m.d));
    else if (m.t === "reset") SH.term.reset();
    else if (m.t === "exit") {
      SH.dead = true; shellTitle();
      SH.term.write(SH.mode === "term" ? `\r\n\x1b[2m[detached from the agent's terminal: ⏎ attaches again]\x1b[0m\r\n`
        : `\r\n\x1b[2m[the shell exited${m.code != null ? " with code " + m.code : ""}: ⏎ starts a new one]\x1b[0m\r\n`);
    }
    // not there (the server back without it): a new one, now if it shows, else when it shows next
    else if (m.t === "gone") { SH.gone = true; if (SH.shown) shellLost(); }
  });
  shellTitle();
}
async function restartShell() {
  if (!SH.id) return;
  SH.dead = false;
  try { await api("POST", `/api/shell/${SH.id}/restart`); SH.info = { ...SH.info, alive: true }; shellTitle(); } catch (e) { toast("Shell: " + e.message); }
}
function shellFollow() {  // the pane shows the current session's shell (or its agent's terminal, when it has one)
  if (!SH.shown || EMBED || !SH.term || !S.current || SH.key === S.current) return;
  connectShell(S.current).then(fitShell).catch(e => toast("Shell: " + e.message));
}
function shellHere(sid = S.current) {  // ⌘E → Shell here
  if (sid !== S.current) switchTo(sid, { focus: false });
  showShell(true);
}
function shellEsc() {
  if (Date.now() - SH.escAt < 600) { SH.escAt = 0; focusMain(); return; }  // Esc Esc: back to the input
  SH.escAt = Date.now();
  if (!SH.dead) shellInput("\x1b");
}
async function killShell() {
  if (!SH.id) return;
  try { await api("POST", `/api/shell/${SH.id}/kill`); } catch (e) { toast("Shell: " + e.message); }
}
async function shellInTerminal() {
  const s = cur();
  try {
    if (!s) return;
    const id = SH.key === s.id && SH.id ? SH.id : (await api("POST", "/api/shell", { key: s.id })).id;
    const r = await api("POST", `/api/shell/${id}/terminal`);
    toast(`Opened ${tilde(s.cwd)} in ${r.app}`);
  } catch (e) { toast("Shell: " + e.message); }
}
function nudgeShell(d) {  // ⌃⌥K / ⌃⌥J: the shell's top edge up / down
  if (!SH.shown) return false;
  const col = $("#maincol").clientHeight || 600;
  SH.h = Math.max(0.05, Math.min(0.95, SH.h + d / col)); applyShell();
  return true;
}
$("#hsplit").addEventListener("mousedown", e => {
  e.preventDefault();
  const r = $("#maincol").getBoundingClientRect();  // (the main pane's column: the shell is under it, the status bar below both)
  edgeDrag("row-resize", ev => { SH.h = Math.max(0.05, Math.min(0.95, (r.bottom - ev.clientY) / r.height)); applyShell(); });  // (left.js)
});
$("#shkill").innerHTML = I("power", 13) + "Kill";
$("#shterm").innerHTML = "Open in iTerm";
$("#shclose").innerHTML = I("x", 13);
/* A touch screen's keys for the shell (the on-screen keyboard has no Esc, Tab, ⌃ or arrows): each sends its bytes; on
   the finger's lift, its default stopped, so the terminal keeps the keyboard. */
const SH_KEYS = [["Esc", "\x1b"], ["Tab", "\t"], ["⌃C", "\x03"], ["⌃D", "\x04"], ["⌃R", "\x12"], ["⌃L", "\x0c"],
  ["←", "\x1b[D"], ["↓", "\x1b[B"], ["↑", "\x1b[A"], ["→", "\x1b[C"]];
$("#shkeys").innerHTML = SH_KEYS.map(([l], i) => `<button data-shk="${i}" title="Send ${l}">${l}</button>`).join("");
const shKey = b => { const k = SH_KEYS[+b.dataset.shk]; if (k && SH.id && !SH.dead) shellInput(k[1]); };
$("#shkeys").addEventListener("touchend", e => { const b = e.target.closest("[data-shk]"); if (!b) return; e.preventDefault(); shKey(b); }, { passive: false });
$("#shkeys").addEventListener("click", e => { const b = e.target.closest("[data-shk]"); if (b) shKey(b); });
$("#shkill").addEventListener("click", killShell);
$("#shterm").addEventListener("click", shellInTerminal);
$("#shclose").addEventListener("click", hideShell);
if (!EMBED) { applyShell(); if (SH.shown) setTimeout(() => showShell(false), 0); }
else if (EMBED.kind === "session") applyShell();

/* ===================================================================== ⌘K quick ask (Fleet) */
/* A one-off request: to a Fleet helper (a background agent in the current folder, no tab; its answer shows in the side
   tab without taking the keyboard) or to any open session. */
async function quickAsk() {
  const root = ctxRoot();
  const targets = [{ value: "__fleet", label: `Fleet helper · ${root ? tilde(root) : "~"}` },
                   ...[...S.sessions.values()].filter(s => !s.fleet).map(s => ({ value: s.id, label: `${s.name} · ${basename(s.cwd)}` }))];
  const last = LS.get("quickTo", "__fleet");
  const v = await dialog({ title: "Quick ask", ok: "Ask", fields: [
    { key: "text", label: "Request", placeholder: "One question or task; ⏎ asks" },
    { key: "to", label: "To", type: "dropdown", value: targets.some(t => t.value === last) ? last : "__fleet", options: targets },
  ], validate: x => x.text.trim() ? null : "Type the request first" });
  if (!v) return;
  LS.set("quickTo", v.to);
  try {
    if (v.to === "__fleet") {
      const r = await api("POST", "/api/fleet/ask", { text: v.text, cwd: root || "" });
      S.sessions.set(r.session.id, r.session);
      openSide({ kind: "session", sid: r.session.id }, { focus: false });
      toast(`${r.session.name} is on it (#${r.card.id}): the answer shows in the side tab`);
    } else {
      const c = await api("POST", `/api/sessions/${v.to}/send`, { text: v.text });
      const s = S.sessions.get(v.to);
      toast(`Sent to ${s ? s.name : "the session"} as #${c.id}`, () => openCard(v.to, c.id));
    }
  } catch (e) { toast(e.message); }
}
if (!EMBED) $("#shellpeek").addEventListener("click", () => SH.shown ? hideShell() : showShell(true));
