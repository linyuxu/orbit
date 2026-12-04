"use strict";
/* ===================================================================== dictation (services/dictate.py)
   Speech as text for an input, on the Mac (the app, a browser) and the phone alike: the 🎤 of an input (the main one,
   an Ask box, a follow-up: every field that sends to an agent, interaction.md #10) or ⌥Space in the editor in front.
   Held: talk while it is down. Tapped: it listens until tapped again. Esc cancels. The server transcribes it (its
   keywords: the session's terms) and cleans it up (self-corrections applied, fillers out; Settings → Voice →
   Dictation); the text goes in at the cursor and nothing is sent. ⌘Z gives back the words as said (CM.dictated). */
const DICT = { rec: null, stream: null, chunks: [], view: null, btn: null, t0: 0, held: false, cancel: false, busy: false, tick: 0 };
const HOLD_MS = 350;
const DICT_DESK = !!document.getElementById("quotebtn");  // (the desktop's page: Esc; the phone's: a tap on the pill)  // down longer than this: held (let go: done); shorter: a tap (listens until the next)

const dictOk = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder && typeof CM !== "undefined");
/* The editor to dictate into: the one of that 🎤's field, else the one focused, else the main input. */
function dictView(btn) {
  const host = btn && btn.closest(".aform, .composer, .cfield");
  const dom = (host && host.querySelector(".cm-editor")) ||
    (document.activeElement && document.activeElement.closest && document.activeElement.closest(".cm-editor"));
  const v = dom && CM.EditorView.findFromDOM(dom);
  return v || (typeof inputEd !== "undefined" && inputEd ? inputEd.view : null);
}
function dictPill(text) {
  let p = $("#dictpill");
  if (!p) {
    p = document.createElement("div"); p.id = "dictpill"; p.setAttribute("aria-live", "polite"); document.body.appendChild(p);
    p.addEventListener("pointerdown", e => { e.preventDefault(); if (DICT.rec) dictStop(true); });  // (a press on it cancels: the phone's Esc)
  }
  if (!text) { p.hidden = true; return; }
  p.hidden = false; p.innerHTML = text;
  const v = DICT.view, r = v && v.dom.isConnected ? v.dom.getBoundingClientRect() : null, k = typeof rectScale === "function" ? rectScale() : 1;
  if (r) { p.style.left = Math.max(8, r.left / k) + "px"; p.style.top = Math.max(8, r.top / k - 34) + "px"; }
}
function dictState(cls) {
  document.querySelectorAll("[data-dictate]").forEach(b => b.classList.remove("rec", "busy"));
  if (cls && DICT.btn) DICT.btn.classList.add(cls);
}
async function dictStart(btn, held) {
  if (DICT.rec || DICT.busy) return;
  if (!dictOk()) { toast("Dictation: this browser cannot record"); return; }
  const view = dictView(btn); if (!view) return;
  DICT.view = view; DICT.btn = btn || document.querySelector("[data-dictate='input']"); DICT.held = held; DICT.cancel = false;
  view.focus();
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
  catch (e) { toast("Dictation: no microphone (" + (e.name || e.message) + ")"); DICT.view = null; return; }
  const type = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find(t => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t));
  let rec;
  try {
    rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    rec.ondataavailable = e => { if (e.data && e.data.size) DICT.chunks.push(e.data); };
    rec.onstop = () => dictDone(rec);
    DICT.chunks = [];
    rec.start(250);
  } catch (e) {
    stream.getTracks().forEach(t => t.stop()); DICT.view = null;
    toast("Dictation: cannot record (" + (e.name || e.message) + ")"); return;
  }
  DICT.rec = rec; DICT.stream = stream; DICT.t0 = Date.now();
  dictState("rec");
  const show = () => {
    const s = Math.round((Date.now() - DICT.t0) / 1000);
    dictPill(`<span class="dot"></span>${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} · ${DICT.held ? "let go to finish" : "tap again to finish"} · ${DICT_DESK ? "Esc cancels" : "tap here to cancel"}`);
  };
  show(); DICT.tick = setInterval(show, 500);
}
function dictStop(cancel = false) {
  const rec = DICT.rec; if (!rec) return;
  DICT.cancel = cancel;
  clearInterval(DICT.tick);
  try { rec.stop(); } catch { dictDone(rec); }
}
async function dictDone(rec) {
  if (DICT.rec !== rec) return;
  DICT.rec = null;
  if (DICT.stream) DICT.stream.getTracks().forEach(t => t.stop());
  DICT.stream = null;
  const blob = new Blob(DICT.chunks, { type: rec.mimeType || "audio/webm" }), view = DICT.view;
  if (DICT.cancel || !blob.size || Date.now() - DICT.t0 < 400) { dictState(""); dictPill(""); if (DICT.cancel) toast("Dictation cancelled"); return; }
  DICT.busy = true; dictState("busy"); dictPill(`<span class="spin"></span>Writing…`);
  try {
    const sid = (typeof S !== "undefined" && S.current) || "";
    const headers = { "Content-Type": (blob.type || "audio/webm").split(";")[0], ...(typeof TOKEN !== "undefined" && TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) };
    const r = await fetch(`/api/dictate?sid=${encodeURIComponent(sid)}`, { method: "POST", credentials: "same-origin", headers, body: blob });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
    if (!d.text && !d.raw) { toast("Dictation: no words heard"); return; }
    if (view && view.dom.isConnected) { CM.dictated(view, d.raw || d.text, d.text || d.raw); view.focus(); }
    else { copyText(d.text || d.raw); toast("Dictated text copied (its field was closed)"); }
    if (d.polish_error) toast("Dictation: as said (the cleanup failed)");
  } catch (e) { toast("Dictation: " + e.message); }
  finally { DICT.busy = false; dictState(""); dictPill(""); }
}
/* The 🎤: down starts; let go after HOLD_MS (held) finishes; a tap leaves it listening until the next tap. */
document.addEventListener("pointerdown", e => {
  const b = e.target.closest && e.target.closest("[data-dictate]"); if (!b || e.button > 0) return;
  e.preventDefault();  // (the field keeps the keyboard)
  if (DICT.rec) { dictStop(); return; }
  dictStart(b, true);
  const up = () => { removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true);
    if (DICT.rec && Date.now() - DICT.t0 > HOLD_MS) dictStop(); else DICT.held = false; };
  addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
}, true);
document.addEventListener("click", e => { if (e.target.closest && e.target.closest("[data-dictate]")) e.preventDefault(); }, true);
/* ⌥Space: the same, in the editor in front (held: talk; tapped: until ⌥Space again). Esc cancels. */
addEventListener("keydown", e => {
  if (e.key === "Escape" && (DICT.rec || DICT.busy)) { if (DICT.rec) dictStop(true); e.preventDefault(); e.stopImmediatePropagation(); return; }
  if (e.code !== "Space" || !e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
  e.preventDefault(); e.stopImmediatePropagation();
  if (e.repeat) return;
  if (DICT.rec) { dictStop(); return; }
  dictStart(null, true);
}, true);
addEventListener("keyup", e => {
  if (!DICT.rec || !DICT.held || (e.code !== "Space" && e.key !== "Alt")) return;
  if (Date.now() - DICT.t0 > HOLD_MS) dictStop(); else DICT.held = false;
}, true);
/* From ⌘⇧P (or a menu): listening into the editor in front until called again (or Esc). */
function dictToggle() { if (DICT.rec) dictStop(); else dictStart(null, false); }
/* A 🎤 for a field: its button (asides.js puts one in each Ask box and follow-up field). */
const dictBtnHtml = (cls = "amic") => dictOk() ? `<button type="button" class="${cls}" data-dictate title="Dictate: hold to talk, or tap and tap again (⌥Space)" aria-label="Dictate">${I("mic", 14)}</button>` : "";
{ const b = $("#dictbtn"); if (b) { b.innerHTML = I("mic", document.getElementById("quotebtn") ? 16 : 22); b.hidden = !dictOk(); } }
