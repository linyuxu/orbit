"use strict";
/* ===================================================================== dictation (services/dictate.py)
   Speech as text for an input, on the Mac (the app, a browser) and the phone alike: the 🎤 of an input (the main one,
   an Ask box, a follow-up: every field that sends to an agent, interaction.md #10) or its key (right ⌥ unless set
   otherwise) in the editor in front.
   Held: talk while it is down. Tapped: it listens until tapped again. Esc cancels. The server transcribes it (its
   keywords: the session's terms) and cleans it up (self-corrections applied, fillers out; Settings → Voice →
   Dictation); the text goes in at the cursor and nothing is sent. ⌘Z gives back the words as said (CM.dictated). */
/* The keys of dictation and voice calls are the user's (Settings → Voice → Keys: key_dictate, key_voice), written as
   keys.js comboOf writes them ("A:Space", "MS:KeyV"). */
const KEY_DEFAULTS = { dictate: "AltRight", voice: "MS:KeyV" };
/* Each may have several (Settings: + Add), kept as one string, a space between ("AltRight CA:KeyD"); customKey: the first. */
const customKeys = name => String((typeof S !== "undefined" && S.settings && S.settings["key_" + name]) || KEY_DEFAULTS[name]).split(/\s+/).filter(Boolean);
const customKey = name => customKeys(name)[0];
const keyLabels = name => customKeys(name).map(keyLabel).join(" or ");
const KEY_NAMES = { Space: "Space", Enter: "⏎", Backspace: "⌫", Tab: "⇥", Backquote: "`", Minus: "-", Equal: "=", BracketLeft: "[",
  BracketRight: "]", Backslash: "\\", Semicolon: ";", Quote: "'", Comma: ",", Period: ".", Slash: "/", ArrowUp: "↑", ArrowDown: "↓",
  ArrowLeft: "←", ArrowRight: "→", Fn: "fn" };
function keyLabel(combo) {  // "MS:KeyV" → "⌘⇧V" (macOS's order: ⌃⌥⇧⌘); "AltRight" → "Right ⌥"
  const side = /^(Alt|Meta|Control|Shift)Right$/.exec(combo);
  if (side) return "Right " + { Alt: "⌥", Meta: "⌘", Control: "⌃", Shift: "⇧" }[side[1]];
  const [m, k] = combo.includes(":") ? combo.split(":") : ["", combo];
  const mods = [["C", "⌃"], ["A", "⌥"], ["S", "⇧"], ["M", "⌘"]].filter(([c]) => m.includes(c)).map(([, s]) => s).join("");
  return mods + (KEY_NAMES[k] || k.replace(/^Key|^Digit/, ""));
}
let KEY_RECORDING = false;
/* Its sounds (Settings → Voice → Dictation → Sounds): a short rising tick as it starts listening, a falling one as it
   stops (or is cancelled, softer), as Typeless; lighter and quicker than a call's ding. Made as a call's chime is
   (voice-core.js chimeUrl) and played by an element a tap unlocked: on the iPhone, with the microphone open, Web Audio
   is faint. */
const DICT_SOUND = { notes: [880.0, 1318.5], gap: 0.055, peak: 0.3, attack: 0.002, decay: 0.16, lp: 7000,
                     partials: [[1, 1, 1], [2, 0.22, 0.6], [3, 0.06, 0.4]] };
const DSND = { el: null };
/* Dictation's sounds: a computer (a key pressed, the eyes elsewhere) follows Settings, on by default; a phone or a
   tablet (a tap, the eyes on the screen, as Typeless) has its own choice, kept on it, off by default. */
const dictTouch = () => !DICT_DESK || document.body.classList.contains("touch");
const dictSoundWanted = () => dictTouch() ? !!LS.get("dictSound", false) : !(typeof S !== "undefined" && S.settings && S.settings.live_dictate_sound === false);
const dictSoundOn = () => typeof chimeUrl === "function" && !DICT_IOS && !dictNative() && dictSoundWanted();
function dictSoundUnlock() {  // (in a tap or a key: the element may play later)
  if (!dictSoundOn()) return;
  try {
    if (!DSND.el) { DSND.el = new Audio(); DSND.el.preload = "auto"; }
    const el = DSND.el; if (el._open) return;
    el.src = silentUrl(); el.muted = true;  // (silence: never the sound itself, muted)
    el.play().then(() => { el.pause(); el.currentTime = 0; el.muted = false; el._open = true; }).catch(() => { el.muted = false; });
  } catch {}
}
function dictSound(kind, soft = false) {
  if (!dictSoundOn()) return;
  try {
    if (!DSND.el) { DSND.el = new Audio(); DSND.el.preload = "auto"; }
    const el = DSND.el;
    el.src = chimeUrl(kind, "dict", DICT_SOUND, soft ? 0.35 : null); el.muted = false; el.currentTime = 0;
    el.play().catch(() => setTimeout(() => el.play().catch(e => {  // (the tap's unlock may come just after)
      if (DSND.said) return; DSND.said = true;  // (once a page: why it is silent)
      try { api("POST", "/api/log", { kind: "dictation", what: "sound refused", why: String(e && (e.name || e.message) || e).slice(0, 120), unlocked: !!el._open }).catch(() => {}); } catch {}
    }), 150));
  } catch {}
}
/* Started with no gesture of the page's (the Mac app's fn key: the app tells the page, which WebKit does not count as
   the user's; a timer), the element plays only if a gesture played it before: the first click or key on the page
   does, once. */
const dictUnlockSoon = () => { if (DSND.el && DSND.el._open) { removeEventListener("pointerdown", dictUnlockSoon, true); removeEventListener("keydown", dictUnlockSoon, true); return; } dictSoundUnlock(); };
addEventListener("pointerdown", dictUnlockSoon, true);
addEventListener("keydown", dictUnlockSoon, true);
/* iOS (the phone's app, Safari): a page's sound stops the page's recording: played with it, the recording ends after
   about a second (2026-12-08: 1.1 s of a 5 s dictation, silent); played just before it, after half a second. So no
   sounds there; the iOS app (OrbitNative.dictate) records itself, its sounds in its own audio session, as its calls. */
const DICT_IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const dictNative = () => !!(window.OrbitNative && window.OrbitNative.dictate && typeof nativeCall === "function" && nativeCall());  // (Settings is taking a key: no dictation by it)
const DICT = { rec: null, stream: null, chunks: [], view: null, btn: null, t0: 0, held: false, cancel: false, busy: false, tick: 0 };
const HOLD_MS = 350;
const DICT_DESK = !!document.getElementById("quotebtn");  // (the desktop's page: Esc; the phone's: a tap on the pill)  // down longer than this: held (let go: done); shorter: a tap (listens until the next)
/* The desktop's editor takes the keyboard back for typing on; a touch screen's would bring its keyboard up (a tablet:
   the full page, body.touch), so there, as on the phone, nothing is focused and an open keyboard goes. */
const dictFocus = () => DICT_DESK && !document.body.classList.contains("touch");

const dictOk = () => (typeof dictNative === "function" && dictNative() && typeof CM !== "undefined") || !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder && typeof CM !== "undefined");
/* The editor to dictate into: the one of that 🎤's field, else the one focused, else the main input. */
function dictView(btn) {
  const host = btn && btn.closest(".aform, .composer, .cfield");
  const dom = (host && host.querySelector(".cm-editor")) ||
    (document.activeElement && document.activeElement.closest && document.activeElement.closest(".cm-editor"));
  const v = dom && CM.EditorView.findFromDOM(dom);
  return v || (typeof inputEd !== "undefined" && inputEd ? inputEd.view : null);
}
function dictPill(text) {
  const vst = dictMode() && document.querySelector("#dictview .dvst");
  if (vst) { vst.innerHTML = text || "<span><b>Dictation</b> · tap Talk, tap again to finish · or hold</span>"; return; }  // (under Talk)
  let p = $("#dictpill");
  if (!p) {
    p = document.createElement("div"); p.id = "dictpill"; p.setAttribute("aria-live", "polite"); document.body.appendChild(p);
    p.addEventListener("pointerdown", e => {  // (its buttons: Done, Cancel; the keyboard keeps the field)
      e.preventDefault();
      const b = e.target.closest("[data-dact]"); if (!b || !DICT.rec) return;
      dictStop(b.dataset.dact === "cancel");
    });
  }
  if (!text) { p.hidden = true; p.classList.remove("rec"); return; }
  p.hidden = false; p.innerHTML = text; p.classList.toggle("rec", !!p.querySelector("[data-dact]"));
  const v = DICT.view, r = v && v.dom.isConnected ? v.dom.getBoundingClientRect() : null, k = typeof rectScale === "function" ? rectScale() : 1;
  if (r) { p.style.left = Math.max(8, r.left / k) + "px"; p.style.top = Math.max(8, r.top / k - p.offsetHeight - 6) + "px"; }
}
function dictState(cls) {
  document.querySelectorAll("[data-dictate]").forEach(b => b.classList.remove("rec", "busy"));
  if (cls && DICT.btn) DICT.btn.classList.add(cls);
  const cancel = $("#dvcancel"); if (cancel) cancel.style.visibility = cls === "rec" ? "" : "hidden";
}
/* ---------- the phone's voice input: the input's 🎤 makes the bar a dictation panel (Keyboard · Talk · Cancel, as a
   call's view), no keyboard; the input stays above it with Send, the words going in after what is there. It stays on
   (sending, another conversation: one dictates mostly, once in it); Keyboard or a tap in the input leaves it. */
const dictMode = () => !DICT_DESK && document.getElementById("foot") && document.getElementById("foot").classList.contains("vdict");
function dictModeSet(on, { listen = false } = {}) {
  const foot = $("#foot"), view = $("#dictview"); if (!foot || !view) return;
  foot.classList.toggle("vdict", on); view.hidden = !on;
  LS.set("dictMode", on);
  if (on) {
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();  // (the keyboard goes)
    if (!DICT.rec && !DICT.busy) dictPill("");
    DICT.btn = $("#dvtalk");
    if (listen) dictStart($("#dvtalk"), false);
  } else {
    if (DICT.rec) dictStop(true);
    if (typeof inputEd !== "undefined") inputEd.focus();
  }
}
if (!DICT_DESK && $("#dictview")) {
  $("#dvtype").querySelector(".disc").innerHTML = I("keyboard", 24);
  $("#dvtalk").querySelector(".disc").innerHTML = I("mic", 30);
  $("#dvcancel").querySelector(".disc").innerHTML = I("x", 22);
  $("#dvcancel").style.visibility = "hidden";
  $("#dvtype").addEventListener("click", () => dictModeSet(false));
  $("#dvcancel").addEventListener("click", () => { if (DICT.rec) dictStop(true); });
  $("#inputhost").addEventListener("focusin", () => { if (dictMode()) dictModeSet(false); });  // (a tap in the text: typing)
  if (LS.get("dictMode", false) && dictOk()) dictModeSet(true);
}
/* A failure: said on the screen, and written to the server's page.log (a phone's reason is seen there, not only on it). */
function dictFail(why) {
  toast("Dictation: " + why);
  try { api("POST", "/api/log", { kind: "dictation", what: "failed", why: String(why).slice(0, 300), ua: navigator.userAgent.slice(-60) }).catch(() => {}); } catch {}
}
/* What started it (page.log: kind "dictation", start and stop): a button, a key, the modifiers alone ("chord held",
   "chord tap"), fn ("fn held", "fn tap"), a menu. */
const dictLog = (what, extra = {}) => { try { api("POST", "/api/log", { kind: "dictation", what, via: DICT.via, focused: document.hasFocus(), ...extra }).catch(() => {}); } catch {} };
const dictByMods = () => /^(chord|fn)/.test(DICT.via || "");
async function dictStart(btn, held, via = btn ? "button" : "key") {
  if (DICT.rec || DICT.busy) return;
  if (!dictOk()) { dictFail("this browser cannot record"); return; }
  dictSoundUnlock();  // (still in the tap or the key)
  const view = dictView(btn); if (!view) return;
  DICT.view = view; DICT.btn = btn || document.querySelector("[data-dictate='input']"); DICT.held = held; DICT.cancel = false;
  DICT.via = via; DICT.quiet = "";
  if (dictFocus()) view.focus();  // (the phone, a tablet: no keyboard comes up)
  else if (DICT_DESK && document.activeElement && view.dom.contains(document.activeElement)) document.activeElement.blur();
  if (dictNative()) return dictStartNative();
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
  catch (e) { dictFail("no microphone (" + (e.name || e.message) + ")"); DICT.view = null; return; }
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
    dictFail("cannot record (" + (e.name || e.message) + ")"); return;
  }
  if (dictByMods() && !document.hasFocus()) {  // (the window went while the microphone opened: see dictDrop)
    try { rec.stop(); } catch {} stream.getTracks().forEach(t => t.stop()); DICT.view = null;
    DICT.quiet = "window left"; dictLog("dropped", { why: DICT.quiet, secs: 0 }); return;
  }
  DICT.rec = rec; DICT.stream = stream; DICT.t0 = Date.now(); DICT.ev = [];
  const tr0 = stream.getAudioTracks()[0];  // (what happens to the microphone while it records: said if it comes back empty)
  if (tr0) for (const k of ["mute", "unmute", "ended"]) tr0.addEventListener(k, () => DICT.ev.push(`${k} ${((Date.now() - DICT.t0) / 1000).toFixed(1)}s`));
  dictSound("start"); dictLog("start");
  dictRecording();
}
/* The iOS app records (NativeDictate.swift: AAC, its sounds): stop gives the recording, as a MediaRecorder's chunks. */
async function dictStartNative() {
  DICT.busy = true;
  try { await nativeReq("dictStart", { sound: dictSoundWanted() }); }
  catch (e) { DICT.busy = false; DICT.view = null; dictFail("the app could not record (" + e.message + ")"); return; }
  DICT.busy = false;
  const rec = { native: true, mimeType: "audio/mp4", stop() {
    nativeReq("dictStop", { cancel: !!DICT.cancel })
      .then(r => { DICT.chunks = r.audio ? [new Blob([Uint8Array.from(atob(r.audio), c => c.charCodeAt(0))], { type: "audio/mp4" })] : []; })
      .catch(e => { DICT.chunks = []; if (!DICT.cancel) dictFail("the app's recording: " + e.message); })
      .finally(() => dictDone(rec));
  } };
  DICT.chunks = []; DICT.rec = rec; DICT.stream = null; DICT.t0 = Date.now(); DICT.ev = [];
  dictRecording();
}
function dictRecording() {
  dictState("rec");
  /* Listening: the time, then Done and Cancel (a tablet has neither the key nor Esc; the phone's voice input has its own
     bar); held, the key's letting go is Done. The time moves; the buttons stay (no flicker under a finger). */
  const show = () => {
    const s = Math.round((Date.now() - DICT.t0) / 1000), t = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (dictMode()) { dictPill(`<span class="dot"></span>${t} · ${DICT.held ? "let go to finish" : "tap again to finish"}`); return; }
    const el = document.querySelector("#dictpill:not([hidden]) .dtime");
    if (el && !!document.querySelector("#dictpill .dhint") === !!DICT.held) { el.textContent = t; return; }
    dictPill(`<span class="dot"></span><span class="dtime">${t}</span>${DICT.held ? `<span class="dhint">let go to finish</span>` : ""}`
      + `<button type="button" class="pillbtn done" data-dact="done" title="Finish: the text goes in${DICT_DESK ? " (or the key again)" : ""}">${I("check", 12)}Done</button>`
      + `<button type="button" class="pillbtn" data-dact="cancel" title="Cancel: nothing goes in${DICT_DESK ? " (Esc)" : ""}">${I("x", 12)}Cancel</button>`);
  };
  show(); DICT.tick = setInterval(show, 500);
}
function dictStop(cancel = false) {
  const rec = DICT.rec; if (!rec) return;
  DICT.cancel = cancel;
  if (!DICT.quiet) dictSound("end", cancel);
  dictLog(DICT.quiet ? "dropped" : cancel ? "cancel" : "stop", { secs: +((Date.now() - DICT.t0) / 1000).toFixed(1), ...(DICT.quiet ? { why: DICT.quiet } : {}) });
  clearInterval(DICT.tick);
  try { rec.stop(); } catch { dictDone(rec); }
}
async function dictDone(rec) {
  if (DICT.rec !== rec) return;
  DICT.rec = null; DICT.key = "";
  const tr = DICT.stream && DICT.stream.getAudioTracks()[0];
  const dur = ((Date.now() - DICT.t0) / 1000).toFixed(1);
  const track = (tr ? `track ${tr.readyState}${tr.muted ? ", muted" : ""}${tr.enabled ? "" : ", disabled"}` : "no track") + ((DICT.ev || []).length ? `; ${DICT.ev.join(", ")}` : "");
  if (DICT.stream) DICT.stream.getTracks().forEach(t => t.stop());
  DICT.stream = null;
  const blob = new Blob(DICT.chunks, { type: rec.mimeType || "audio/webm" }), view = DICT.view;
  if (!DICT.cancel && !blob.size && Date.now() - DICT.t0 >= 400) { dictState(""); dictPill(""); dictFail(`nothing was recorded (${track}, ${rec.mimeType || "no type"})`); return; }
  if (DICT.cancel || !blob.size || Date.now() - DICT.t0 < 400) { dictState(""); dictPill(""); if (DICT.cancel && !DICT.quiet) toast("Dictation cancelled"); return; }
  DICT.busy = true; dictState("busy");
  // Thinking: a bar that runs over the time it should take (the transcript, then the clean-up: about 2 s, more for a
  // long recording), waits at 90% for the answer, then fills (Typeless's way; the server says nothing in between).
  const est = Math.min(10000, Math.max(2000, 1800 + (Date.now() - DICT.t0) * 0.1));
  dictPill(`<span class="lbl">Thinking…</span><span class="bar"><i></i></span>`);
  const bar = document.querySelector(dictMode() ? "#dictview .dvst .bar i" : "#dictpill .bar i");
  requestAnimationFrame(() => requestAnimationFrame(() => { if (bar) { bar.style.transition = `width ${est}ms cubic-bezier(.25,.7,.35,1)`; bar.style.width = "90%"; } }));
  const fill = () => new Promise(ok => { if (!bar || !bar.isConnected) return ok(); bar.style.transition = "width .2s ease-out"; bar.style.width = "100%"; setTimeout(ok, 240); });
  try {
    const sid = (typeof S !== "undefined" && S.current) || "";
    const headers = { "Content-Type": (blob.type || "audio/webm").split(";")[0], ...(typeof TOKEN !== "undefined" && TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) };
    const ac = new AbortController(), late = setTimeout(() => ac.abort(), 90000);  // (a request that never comes back: said)
    const via = (rec.native ? "app" : "page") + (window.OrbitNative ? `:${window.OrbitNative.app || ""}${window.OrbitNative.build || window.OrbitNative.version || ""}` : "");  // (history.jsonl: who recorded)
    const r = await fetch(`/api/dictate?sid=${encodeURIComponent(sid)}&via=${encodeURIComponent(via)}`, { method: "POST", credentials: "same-origin", headers, body: blob, signal: ac.signal })
      .catch(e => { throw new Error(e.name === "AbortError" ? `the server did not answer in 90 s (${Math.round(blob.size / 1024)} KB sent)` : `could not reach the server: ${e.message}`); })
      .finally(() => clearTimeout(late));
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
    await fill();
    if (!d.text && !d.raw) { dictFail(`no words heard (${dur} s recorded, ${Math.round(blob.size / 1024)} KB, ${blob.type || "no type"}, ${track})`); return; }
    if (view && view.dom.isConnected) {
      if (dictMode()) view.dispatch({ selection: { anchor: view.state.doc.length } });  // (voice input: after what is there)
      CM.dictated(view, d.raw || d.text, d.text || d.raw);
      DICT.last = { dom: view.dom, text: view.state.doc.toString(), t: Date.now() };  // (what was dictated: dictLearn)
      if (dictFocus()) view.focus();
    }
    else { copyText(d.text || d.raw); toast("Dictated text copied (its field was closed)"); }
    if (d.polish_error) toast("Dictation: as said (the cleanup failed)");
  } catch (e) { dictFail(e.message); }
  finally { DICT.busy = false; dictState(""); dictPill(""); }
}
/* The 🎤: down starts; let go after HOLD_MS (held) finishes; a tap leaves it listening until the next tap. */
document.addEventListener("pointerdown", e => {
  const b = e.target.closest && e.target.closest("[data-dictate]"); if (!b || e.button > 0) return;
  e.preventDefault();  // (the field keeps the keyboard)
  if (!DICT_DESK && b.id === "dictbtn" && $("#dictview")) { if (!DICT.rec) dictModeSet(true, { listen: true }); return; }  // (the phone: voice input)
  if (DICT.rec) { dictStop(); return; }
  dictStart(b, true);
  const up = () => { removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true);
    if (DICT.rec && Date.now() - DICT.t0 > HOLD_MS) dictStop(); else DICT.held = false; };
  addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
}, true);
document.addEventListener("click", e => { if (e.target.closest && e.target.closest("[data-dictate]")) { e.preventDefault(); dictSoundUnlock(); } }, true);  // (a touch's click: iOS's gesture)
/* Its key when it is a key with modifiers (⌥Space): the same, in the editor in front (held: talk; tapped: until it is
   pressed again). Esc cancels. */
addEventListener("keydown", e => {
  if (e.key === "Escape" && (DICT.rec || DICT.busy)) { if (DICT.rec) dictStop(true); e.preventDefault(); e.stopImmediatePropagation(); return; }
  if (KEY_RECORDING || typeof comboOf !== "function" || !customKeys("dictate").includes(comboOf(e))) return;
  e.preventDefault(); e.stopImmediatePropagation();
  if (e.repeat) return;
  if (DICT.rec) { dictStop(); return; }
  DICT.key = comboOf(e);  // (which of its keys: its letting go ends a held one)
  dictStart(null, true);
}, true);
addEventListener("keyup", e => {  // (held: the key let go, or one of its modifiers)
  if (!DICT.rec || !DICT.held || !DICT.key || isChordKey(DICT.key)) return;
  const [m, k] = DICT.key.split(":"), mods = { M: "Meta", C: "Control", A: "Alt", S: "Shift" };
  if (e.code !== k && ![...m].some(c => mods[c] === e.key)) return;
  if (Date.now() - DICT.t0 > HOLD_MS) dictStop(); else DICT.held = false;
}, true);
/* A key of modifiers alone, as Typeless's fn: a right-hand one by itself ("AltRight": right ⌥, the default), or two or
   more ("CAS:": ⌃⌥⇧). Held ~0.25 s, dictation listens until it is let go; tapped, it listens until the next tap; the
   voice call's: a tap. A key pressed with it makes it typing or a shortcut (right ⌥ E, ⌃⌥⇧K): no dictation, and one the
   hold began is dropped. */
const CHORD = { hit: "", down: false, other: false, timer: 0, t0: 0, upAt: 0, rec: false };
const MOD_KEYS = { Meta: "M", Control: "C", Alt: "A", Shift: "S" };
const SIDE_KEY = /^(Alt|Meta|Control|Shift)Right$/;
const modsOf = e => (e.metaKey ? "M" : "") + (e.ctrlKey ? "C" : "") + (e.altKey ? "A" : "") + (e.shiftKey ? "S" : "");
const isChordKey = k => k.endsWith(":") || SIDE_KEY.test(k) || k === "Fn";
/* On a modifier's keydown: which chord key it completes (with nothing else held), if any. */
function chordHit(e) {
  const m = modsOf(e);
  for (const name of ["dictate", "voice"])
    for (const k of customKeys(name))
      if (k.endsWith(":") ? m === k.slice(0, -1) : SIDE_KEY.test(k) && e.code === k && m === MOD_KEYS[e.key]) return name;
  return "";
}
addEventListener("keydown", e => {
  if (KEY_RECORDING) return;
  if (!(e.key in MOD_KEYS)) {  // (a key with it: typing or a shortcut, not the chord)
    if (FN.down) { FN.other = true; clearTimeout(FN.timer); if (FN.rec && DICT.rec) { FN.rec = false; dictStop(true); } }  // (fn ← and the like)
    if (CHORD.down) { CHORD.other = true; clearTimeout(CHORD.timer); if (CHORD.rec && DICT.rec) { CHORD.rec = false; dictStop(true); } }
    return;
  }
  if (modsOf(e).length === 1) { CHORD.other = false; CHORD.upAt = 0; }  // (the first of them: a chord begins)
  CHORD.down = true;
  clearTimeout(CHORD.timer);
  CHORD.hit = chordHit(e);  // (another modifier after it: no longer that chord)
  if (CHORD.hit === "dictate" && !CHORD.other && !DICT.rec && !DICT.busy) {
    CHORD.t0 = Date.now(); CHORD.upAt = 0;
    CHORD.timer = setTimeout(() => { if (!CHORD.other && !DICT.rec) { CHORD.rec = true; dictStart(null, true, "chord held"); } }, 250);
  }
}, true);
addEventListener("keyup", e => {
  if (KEY_RECORDING) return;
  if (!(e.key in MOD_KEYS)) {  // (a key's up whose down the page never had: a shortcut of the system's took it, as dictDrop)
    for (const K of [CHORD, FN]) if (K.down) { K.other = true; clearTimeout(K.timer); if (K.rec) { K.rec = false; dictDrop("another key"); } }
    return;
  }
  if (!CHORD.upAt) CHORD.upAt = Date.now();  // (how long it was held: until the first of them came up)
  const hit = CHORD.hit, held = CHORD.upAt - CHORD.t0;
  clearTimeout(CHORD.timer);
  if (CHORD.rec) {  // (held: let go, done; held briefly: a tap, it listens on)
    CHORD.rec = false;
    if (DICT.rec && held > HOLD_MS + 250) dictStop(); else DICT.held = false;
  } else if (!CHORD.other && hit && modsOf(e) === "") {  // (all let go, nothing else pressed: a tap of the chord)
    if (hit === "dictate") { if (DICT.rec) dictStop(); else if (held < 250) dictStart(null, false, "chord tap"); }
    else if (hit === "voice" && typeof toggleCall === "function") {
      if (typeof voiceBusy === "function" && voiceBusy()) voiceStop(); else toggleCall();
    }
  }
  if (modsOf(e) === "") { CHORD.hit = ""; CHORD.down = false; CHORD.other = false; CHORD.upAt = 0; }
}, true);
/* The fn (🌐) key ("Fn"), in the Mac app: the page never sees it; the app tells it (app/src/fnkey.rs: orbitFn(down)).
   As a right-hand ⌥ alone: held ~0.25 s, dictation listens until it is let go; tapped, until the next tap; the voice
   call's: a tap. fn with another key (fn ←: Home) is that key: no dictation, and one the hold began is dropped. */
const FN = { down: false, other: false, timer: 0, t0: 0, rec: false };
window.orbitFn = down => {
  if (KEY_RECORDING) { document.dispatchEvent(new CustomEvent("orbitfn", { detail: { down } })); return; }
  const dict = customKeys("dictate").includes("Fn"), voice = customKeys("voice").includes("Fn");
  if (down) {
    FN.down = true; FN.other = false; FN.t0 = Date.now(); clearTimeout(FN.timer);
    if (dict && !DICT.rec && !DICT.busy) FN.timer = setTimeout(() => { if (FN.down && !FN.other && !DICT.rec) { FN.rec = true; dictStart(null, true, "fn held"); } }, 250);
    return;
  }
  if (!FN.down) return;
  FN.down = false; clearTimeout(FN.timer);
  const held = Date.now() - FN.t0;
  if (FN.rec) { FN.rec = false; if (DICT.rec && held > HOLD_MS + 250) dictStop(); else DICT.held = false; return; }
  if (FN.other) return;
  if (dict) { if (DICT.rec) dictStop(); else if (held < 250) dictStart(null, false, "fn tap"); }
  else if (voice && typeof toggleCall === "function") { if (typeof voiceBusy === "function" && voiceBusy()) voiceStop(); else toggleCall(); }
};
/* The modifiers alone or fn started it, and within 1.5 s the window went (or a key came up whose down the page never
   had): what was pressed was a shortcut the system or another app took, the key with them never reaching the page
   (⌘⌃⇧4: a screenshot; fn C: Control Centre; a window switched), so it looked like the chord alone. Dropped: no sound,
   no "cancelled", nothing sent. The keys' state goes too: their ups come to another window. */
function dictDrop(why) {
  if (!DICT.rec || !dictByMods() || Date.now() - DICT.t0 > 1500) return false;
  DICT.quiet = why; dictStop(true); return true;
}
function dictKeysLost() {
  for (const K of [CHORD, FN]) { clearTimeout(K.timer); K.down = false; K.other = false; K.rec = false; }
  CHORD.hit = ""; CHORD.upAt = 0;
  dictDrop("window left");
}
addEventListener("blur", e => { if (e.target === window) dictKeysLost(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) dictKeysLost(); });
/* From ⌘⇧P (or a menu): listening into the editor in front until called again (or Esc). */
/* A message sent from the input: the server's dictionary learns its technical words, and, when it was dictated there
   (in the last hour) and edited before it was sent, the speaker's corrections (services/dictate.py learn). */
function dictLearn(sent) {
  const a = DICT.last, box = $("#composer");
  const dictated = a && box && box.contains(a.dom) && Date.now() - a.t < 3600e3 ? a.text : "";
  if (dictated) DICT.last = null;
  if (!sent || !sent.trim()) return;
  api("POST", "/api/dictate/learn", { sent, dictated }).catch(() => {});
}
function dictToggle() { if (DICT.rec) dictStop(); else dictStart(null, false, "menu"); }
/* A 🎤 for a field: its button (asides.js puts one in each Ask box and follow-up field). */
const dictBtnHtml = (cls = "amic") => dictOk() ? `<button type="button" class="${cls}" data-dictate title="Dictate: hold to talk, or tap and tap again (${keyLabels("dictate")})" aria-label="Dictate">${I("mic", 14)}</button>` : "";
{ const b = $("#dictbtn"); if (b) { b.innerHTML = I("mic", document.getElementById("quotebtn") ? 16 : 22); b.hidden = !dictOk(); } }
