"use strict";
/* ===================================================================== a voice call (GPT Live, builddoc/gpt-live.md)
   The call itself is the desktop's (/src/voice-core.js: the microphone, WebRTC, the phase, the captions, the
   gyroscope); the phone draws it. The voice button (five blue bars) sits beside Send. In a call with the session on
   screen the call view takes the input's place: the gyroscope, the state word, and three big controls (type instead ·
   hang up · mute); captions run at the end of the conversation (only the call's session's). Anywhere else (another
   session, the list, another area) a bar says "in a call with X": a tap goes back to it, its red button hangs up.
   iOS: the microphone, the AudioContext and the voice's playback start in the tap itself (startCall, before its first
   await); coming back from the background resumes them (iOS may have ended the microphone: one tap brings it back),
   and the event stream's hello re-syncs the call with the server (voiceResync). The OpenAI key and the voice's
   settings stay on the Mac. */
const VC = { micLost: false, blocked: false, mic: null, lock: null, locking: false };  // (muted: VOICE.muted, voice-core.js)
$("#callbtn").innerHTML = waveSvg();
$("#callbar").innerHTML = `<button type="button" class="vcgo">${waveSvg()}<span class="vct"></span></button>` +
  `<button type="button" class="vchang" aria-label="Hang up"><span class="disc">${I("hangup", 18)}</span></button>`;
$("#vctype .disc").innerHTML = I("keyboard", 24);
$("#vcend .disc").innerHTML = I("hangup", 28);
VOICE_UI.bars = [...$$("#callbtn .wb"), ...$$("#callbar .wb")];
const GYRO = makeGyro($("#callview .vorb"));
/* The call view's height, the orb's and the solid part's (the state and the buttons), for the conversation under it. */
function callFootSize() {
  const f = $("#foot"), v = $("#vconv"), orb = $("#callview .vorb"), ab = $("#callview > #agentbar");
  if (!f.classList.contains("vcall")) return;
  const st = ab && !ab.hidden ? ab : $("#callview .vcst");  // (the solid part starts at the agents' bar when it shows)
  v.style.setProperty("--callfoot", f.offsetHeight + "px");
  v.style.setProperty("--callorb", Math.round(orb.getBoundingClientRect().bottom - f.getBoundingClientRect().top) + "px");
  v.style.setProperty("--callsolid", Math.round(f.getBoundingClientRect().bottom - st.getBoundingClientRect().top) + "px");
}
new ResizeObserver(callFootSize).observe($("#foot"));
VOICE_UI.render = renderVoice;
VOICE_UI.toast = msg => toast(msg, 3200);
VOICE_UI.ended = why => { if (why) toast(`Call ended: ${why}`, 4000); };
VOICE_UI.blocked = () => { VC.blocked = true; renderVoice(); };  // (the next tap anywhere plays it)
VOICE_UI.failed = e => toast(micWhy(e), 6000);
function micWhy(e) {
  if (e && e.status === 409) return "A voice call is on already (another window or device): hang it up first";
  if (e && e.data && e.data.need === "openai-key") return "A voice call needs an OpenAI API key: on the Mac, Settings → Voice";
  if (e && e.data && e.data.need === "gemini-key") return "Gemini Live needs a Gemini API key: on the Mac, Settings → Voice";
  if (e && e.name === "NoWebRTC" || e && e.name === "SecurityError" || !window.isSecureContext)
    return window.isSecureContext ? "No microphone here: this browser has no WebRTC" : "The microphone needs Orbit over HTTPS (on the Mac: orbit https on), then open the phone's link again";
  if (e && e.name === "NotAllowedError") return "The microphone was refused: allow it in Safari's aA → Website Settings, or Settings → Apps → Safari → Microphone";
  if (e && e.name === "NotFoundError") return "No microphone found";
  if (e && (e.name === "NotReadableError" || e.name === "AbortError")) return "The microphone is busy (a phone call, or another app has it)";
  if (e instanceof NotPaired) return "Not paired with Orbit";
  return "Voice call failed: " + (e && e.message || e);
}

/* ===================================================================== drawing */
const callName = () => { const s = S.sessions.get(VOICE.sid); return s ? sessionTitle(s) : "the session"; };
/* iOS lets no web page use the microphone in the background or with the screen locked, so the screen stays on during
   a call, and only then (voice-core.js holdScreen: from the tap that starts it to the hang-up); otherwise the phone
   turns its screen off as it would. */
function awakeWanted() { return callAwake(); }
function renderVoice() {
  const on = VOICE.phase !== "idle", live = on && VOICE.phase !== "ended", here = on && VOICE.sid === S.current;
  watchMic();
  syncAwake();
  setTimeout(dimSync);  // (a call begins: the minute starts; over: no dark screen. Later: DIM is declared below)
  /* The voice button: this session's call (its bars follow the sound; a tap shows the call view), else a new call. */
  const b = $("#callbtn");
  const busy = (live && !here) || (!on && voiceAway());  // (one call at a time: another session's or device's)
  b.className = `cbtn${here ? " call-" + VOICE.phase : ""}${busy ? " vbusy" : ""}`;
  b.disabled = VOICE.starting && !here;
  b.setAttribute("aria-label", here && live ? "Show the call" : "Voice call with this session");
  b.setAttribute("aria-pressed", String(here && live));
  /* The call view: in the input's place, unless typing instead. */
  const view = here && !VOICE.typing, cv = $("#callview");
  if (view && cv.hidden && document.activeElement === ta) ta.blur();  // (the keyboard goes down for the call)
  cv.hidden = !view;
  cv.className = on ? "call-" + VOICE.phase : "";
  const was = $("#foot").classList.contains("vcall");
  $("#foot").classList.toggle("vcall", view);
  document.body.classList.toggle("vcall", view);
  if (view !== was) {
    /* The running-agents bar joins the call's solid part (between the orb and the state): above the orb it floated
       over the conversation's text, where a touch could not reach it. Back above the call bar when the view closes. */
    const ab = $("#agentbar");
    if (view) cv.insertBefore(ab, $("#callview .vcst")); else $("#foot").insertBefore(ab, $("#callbar"));
    callFootSize(); if (typeof stick === "function") requestAnimationFrame(stick);  // (the conversation's end moved: still at it)
  }
  GYRO.run(view && !document.hidden);
  const word = on ? VOICE_WORD[VOICE.phase] : "";
  $("#callview .vcst").innerHTML = !view ? "" : !live ? esc(word)
    : VC.micLost ? `<span>Microphone off</span><span class="sub"> · iOS stopped it; tap Mic</span>`
    : VC.blocked ? `<span>${esc(word)}</span><span class="sub"> · tap to hear the voice</span>`
    : `<span>${esc(word)}</span>${VOICE.muted ? `<span class="sub"> · muted</span>` : VOICE.phase === "standby" ? `<span class="sub"> · speak to wake it</span>` : ""}`;
  $("#vcend").disabled = !live;
  const m = $("#vcmute"), off = VOICE.muted || VC.micLost;
  m.disabled = !live || !VOICE.mic && !VC.micLost;
  m.classList.toggle("on", VOICE.muted);
  m.classList.toggle("lost", VC.micLost);
  m.querySelector(".disc").innerHTML = I(off ? "micoff" : "mic", 24);
  m.querySelector(".lbl").textContent = VC.micLost ? "Mic" : VOICE.muted ? "Unmute" : "Mute";
  m.setAttribute("aria-label", VC.micLost ? "Turn the microphone back on" : VOICE.muted ? "Unmute the microphone" : "Mute the microphone");
  m.setAttribute("aria-pressed", String(VOICE.muted));
  const cm = $("#vccam");  // (gpt-live-1.2: the camera shown to the voice; a tap on its preview flips it)
  cm.hidden = !voiceVideoCan();
  if (!cm.hidden) {
    cm.classList.toggle("on", !!VOICE.cam);
    cm.querySelector(".disc").innerHTML = I(VOICE.cam ? "videooff" : "video", 24);
    cm.querySelector(".lbl").textContent = VOICE.cam ? "Stop video" : "Video";
    cm.setAttribute("aria-label", VOICE.cam ? "Stop showing the camera" : "Show the camera ($0.02 a minute more)");
  }
  const fl = $("#vcflip");  // (the camera on: front ⇄ back, the call going on)
  fl.hidden = !(VOICE.cam && VOICE.camKind === "camera");
  if (!fl.hidden) {
    fl.querySelector(".disc").innerHTML = I("flip", 24);
    fl.querySelector(".lbl").textContent = VOICE.facing === "user" ? "Back" : "Front";
    fl.setAttribute("aria-label", VOICE.facing === "user" ? "Use the back camera" : "Use the front camera");
  }
  const sp = $("#vcspk");  // (the iOS app's call: the speaker, or the receiver as a phone call has it)
  sp.hidden = !nativeCall();
  if (!sp.hidden) {
    sp.disabled = !live;
    sp.classList.toggle("on", APPCALL.speaker);
    sp.querySelector(".disc").innerHTML = I(APPCALL.speaker ? "speaker" : "receiver", 24);
    sp.querySelector(".lbl").textContent = APPCALL.route && !/Speaker|Receiver/.test(APPCALL.route) ? APPCALL.route.replace(/BluetoothHFP|BluetoothA2DPOutput/, "Bluetooth").replace("Headphones", "Headphones") : APPCALL.speaker ? "Speaker" : "Receiver";
    sp.setAttribute("aria-label", APPCALL.speaker ? "Speaker on: tap for the receiver" : "Receiver: tap for the speaker");
    sp.setAttribute("aria-pressed", String(APPCALL.speaker));
  }
  /* The bar: a call the call view does not show. In the conversation it sits on the input; elsewhere above the tab bar. */
  const away = !on && voiceAway(), awayS = away && S.sessions.get(VOICE.away.sid);
  const bar = $("#callbar"), showBar = (on && !view) || away;
  bar.hidden = !showBar;
  const inConv = !!S.current;
  if (inConv && bar.parentNode !== $("#foot")) $("#foot").insertBefore(bar, $("#callview"));
  else if (!inConv && bar.parentNode !== $("#app")) $("#app").appendChild(bar);
  document.body.classList.toggle("callbar", showBar && !inConv);
  bar.className = on ? "call-" + VOICE.phase : away ? `call-${VOICE.away.phase} away` : "";
  bar.querySelector(".vct").innerHTML = !showBar ? "" : away
    ? `<b>${esc(VOICE_WORD[VOICE.away.phase])}</b><span class="vcs">${awayS ? "with " + esc(sessionTitle(awayS)) + " · " : ""}on another device</span>`
    : here
    ? `<b>${esc(word)}</b><span class="vcs">${live ? "Show the call" : ""}</span>`
    : `<b>${esc(word)}</b><span class="vcs">${live ? "with " : ""}${esc(callName())}</span>`;
  bar.querySelector(".vcgo").setAttribute("aria-label", here ? "Show the call" : `Back to the call with ${callName()}`);
  bar.querySelector(".vchang").disabled = !live && !away;
  renderCaps();
}
/* Captions while the call is on, at the end of the call's conversation: the user's words as a request bubble, the
   voice's as plain text, the requests it made in a small line between. Folded (a tap on the head; kept): one line,
   the latest words, so the agent's answers have the room. */
function renderCaps() {
  const box = $("#livecaps");
  const show = VOICE.phase !== "idle" && VOICE.sid === S.current && VOICE.caps.size > 0;
  box.hidden = !show;
  if (!show) { box.innerHTML = ""; return; }
  const turns = voiceTurns(), folded = !!LS.get("capsFolded", false);
  const said = turns.filter(t => t.who !== "sys"), lastT = said[said.length - 1];
  box.classList.toggle("folded", folded);
  box.innerHTML = `<button type="button" class="lchead" aria-expanded="${!folded}">${I("chev", 14)}<span class="lcdot"></span><span class="lctitle">Live captions</span>` +
    (folded && lastT ? `<span class="lclast"><b>${lastT.who === "user" ? "You" : "Voice"}</b> ${esc(lastT.text.trim())}</span>` : "") + `</button>` +
    (folded ? "" : turns.slice(-14).map(t => t.who === "sys"
      ? `<div class="lc sys">${esc(t.text)}</div>`
      : `<div class="lc ${t.who}"><div class="lcb">${esc(t.text.trim())}</div></div>`).join(""));
  stick();
}
$("#livecaps").addEventListener("click", e => {
  if (!e.target.closest(".lchead")) return;
  LS.set("capsFolded", !LS.get("capsFolded", false));
  renderCaps();
});

/* ===================================================================== taps */
function callHere(sid) {  // (inside the tap: startCall asks for the microphone before its first await)
  VC.micLost = VC.blocked = false;
  startCall(sid);
}
$("#callbtn").addEventListener("pointerdown", e => { if (document.activeElement === ta) e.preventDefault(); });  // (the keyboard stays until the call shows)
$("#callbtn").addEventListener("click", () => {
  const sid = S.current; if (!sid || VOICE.starting) return;
  const live = VOICE.phase !== "idle" && VOICE.phase !== "ended";
  if (live && VOICE.sid === sid) { VOICE.typing = false; renderVoice(); return; }
  if (live || voiceAway()) {  // one call at a time: the bar goes to it or hangs it up
    const s = S.sessions.get(live ? VOICE.sid : VOICE.away.sid);
    toast(`A voice call is on${s ? ` with ${sessionTitle(s)}` : ""}${live ? "" : " (another device)"}: hang it up first (the bar below)`, 3600);
    return;
  }
  callHere(sid);
});
$("#vctype").addEventListener("click", () => { VOICE.typing = true; renderVoice(); inputEd.focus(); });
$("#vcend").addEventListener("click", () => hangUp());
$("#vcspk").addEventListener("click", () => appSpeaker(!APPCALL.speaker));
$("#vccam").addEventListener("click", () => voiceCamera());
$("#vcflip").addEventListener("click", () => voiceFlip());
$("#vcmute").addEventListener("click", () => {
  if (VC.micLost) { micAgain(); return; }
  if (!VOICE.mic) return;
  voiceMute();
});
$("#callbar .vcgo").addEventListener("click", () => {
  VOICE.typing = false;
  const sid = VOICE.phase !== "idle" ? VOICE.sid : VOICE.away && VOICE.away.sid;  // (this phone's call, or another device's)
  if (sid && sid !== S.current && S.sessions.has(sid)) openSession(sid); else renderVoice();
});
$("#callbar .vchang").addEventListener("click", () => voiceStop());
/* The voice could not play (no gesture allowed it yet): the next tap anywhere does. */
document.addEventListener("pointerdown", () => {
  if (!VC.blocked) return;
  VC.blocked = false;
  voiceAudio.play().then(renderVoice, () => { VC.blocked = true; renderVoice(); });
}, true);

/* ===================================================================== the phone's realities */
/* iOS may end the microphone (the app in the background, a phone call, Siri): the call goes on, the state says so, and
   Mic takes it back (a new track on the same connection: no new call). */
function watchMic() {
  if (VOICE.mic === VC.mic) return;
  VC.mic = VOICE.mic;
  if (!VOICE.mic) { VC.micLost = false; return; }
  const stream = VOICE.mic;
  for (const t of stream.getAudioTracks()) t.addEventListener("ended", () => {  // (not fired by our own stop())
    if (VOICE.mic === stream && VOICE.phase !== "idle" && VOICE.phase !== "ended") { VC.micLost = true; renderVoice(); }
  });
}
async function micAgain(quiet = false) {  // (quiet: the automatic try on return; a refusal leaves "tap Mic")
  if (METER.ctx && METER.ctx.state !== "running") METER.ctx.resume().catch(() => {});
  try {
    const m = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const pc = VOICE.pc, snd = pc && pc.getSenders().find(x => !x.track || x.track.kind === "audio");
    if (!snd || VOICE.phase === "idle" || VOICE.phase === "ended") { for (const t of m.getTracks()) t.stop(); return; }
    await snd.replaceTrack(m.getAudioTracks()[0]);
    if (VOICE.mic) for (const t of VOICE.mic.getTracks()) t.stop();
    VOICE.mic = m;
    meterTap(m);
    VC.micLost = false; VOICE.muted = false;
    renderVoice();
  } catch (e) { if (!quiet) toast(micWhy(e), 6000); }
}
/* Back to the front: the sound may have been suspended with the page (the AudioContext "interrupted", the voice
   paused); the microphone may be gone. The call's state itself comes with the event stream's hello (m.js). */
document.addEventListener("visibilitychange", () => {
  if (VOICE.phase === "idle") return;
  if (!document.hidden) {
    if (METER.ctx && METER.ctx.state !== "running") METER.ctx.resume().catch(() => {});
    if (voiceAudio.srcObject && voiceAudio.paused) voiceAudio.play().catch(() => VOICE_UI.blocked());
    if (VOICE.mic && VOICE.phase !== "ended" && VOICE.mic.getAudioTracks().some(t => t.readyState === "ended")) {
      VC.micLost = true;
      micAgain(true);  // (back in front: the microphone again at once; if iOS wants a tap, the state says "tap Mic")
    }
  }
  renderVoice();
});
renderVoice();
syncAwake();

/* ===================================================================== the dark screen
   In a call the screen stays on (above), and after a minute untouched it goes nearly black — an OLED shows black for almost
   nothing — with only the call's gyroscope (or the time) faintly in the middle; a tap brings Orbit back (that tap does
   nothing else). A web page cannot set the display's brightness: this is the closest it gets. */
const DIM = { tm: 0, on: false, gyro: null, clock: 0, want: false, AFTER_MS: 60000 };
function dimArm() {
  clearTimeout(DIM.tm);
  if (document.hidden || !awakeWanted()) return;
  DIM.tm = setTimeout(dimOn, DIM.AFTER_MS);
}
function dimOn() {
  if (document.hidden || !awakeWanted() || DIM.on) return;
  DIM.on = true;
  const d = $("#dimmer");
  if (!DIM.gyro) DIM.gyro = makeGyro($("#dimmer .dvorb"), "d");
  d.hidden = false;
  dimDraw();
  DIM.clock = setInterval(dimDraw, 15000);
  requestAnimationFrame(() => d.classList.add("on"));
}
function dimDraw() {
  const live = VOICE.phase !== "idle" && VOICE.phase !== "ended";
  const d = $("#dimmer");
  d.classList.toggle("call", live);
  DIM.gyro.run(live && DIM.on);
  const s = live && S.sessions.get(VOICE.sid);
  d.querySelector(".dword").textContent = live ? `${VOICE_WORD[VOICE.phase]}${VOICE.muted ? " · muted" : ""}${s ? ` · ${sessionTitle(s)}` : ""}` : "";
  d.querySelector(".dtime").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
function dimSync() {  // a call began or ended
  const w = awakeWanted(); if (w === DIM.want) return;
  DIM.want = w; if (w) dimArm(); else { clearTimeout(DIM.tm); dimOff(); }
}
function dimOff() {
  if (!DIM.on) return;
  DIM.on = false;
  clearInterval(DIM.clock);
  const d = $("#dimmer");
  d.classList.remove("on");
  if (DIM.gyro) DIM.gyro.run(false);
  setTimeout(() => { if (!DIM.on) d.hidden = true; }, 250);
}
/* A touch anywhere: back from the dark (the touch is swallowed), and the minute starts again. */
document.addEventListener("pointerdown", e => {
  if (DIM.on) { e.preventDefault(); e.stopPropagation(); dimOff(); }
  dimArm();
}, true);
$("#dimmer").addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); }, true);
document.addEventListener("keydown", () => { dimOff(); dimArm(); }, true);
document.addEventListener("visibilitychange", () => { if (document.hidden) { clearTimeout(DIM.tm); dimOff(); } else dimArm(); });
const dimRender = VOICE_UI.render;  // (the call's phase shows on the dark screen too)
VOICE_UI.render = () => { dimRender(); if (DIM.on) dimDraw(); };
dimArm();
