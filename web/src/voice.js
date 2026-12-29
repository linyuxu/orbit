"use strict";
/* ===================================================================== voice: a GPT Live call (builddoc/gpt-live.md) */
/* A call with the session in front (⌘⇧V or the voice button in the composer row): the call itself is voice-core.js
   (shared with the phone); here the desktop draws it. The button shows the phase (connecting · listening · speaking ·
   standby · ended), a red dot while the microphone is open; captions run at the end of the conversation while the
   call is on, and become a note card when it ends. */
/* The button: five blue bars (a voice), as big as Send's arrow; in a call the bars follow the sound (the microphone
   while you talk, the voice while it speaks), and a hover shows the stop. */
$("#callbtn").innerHTML = waveSvg() + `<svg class="hang" width="16" height="16" viewBox="0 0 16 16"><rect x="4.5" y="4.5" width="7" height="7" rx="1.5" fill="currentColor"/></svg>`;
$("#callpill").innerHTML = waveSvg("pwave") + `<span class="cpw"></span><span class="cpn"></span>`;
VOICE_UI.bars = [...$("#callbtn").querySelectorAll(".wb"), ...$("#callpill").querySelectorAll(".wb")];
VOICE_UI.render = renderCaps;
const GYRO = makeGyro($("#voiceorb .vorb"));  // (the orb in a call: voice-core.js draws it)
VOICE_UI.toast = msg => toast(msg);
VOICE_UI.blocked = () => toast("Click in the page to hear the voice", () => voiceAudio.play().catch(() => {}));
VOICE_UI.ended = why => { if (why) toast(`Call ended: ${why}`); };
VOICE_UI.failed = e => {
  if (e && e.name === "NoWebRTC") toast("No microphone here: this page has no WebRTC");
  else if (e && e.status === 409) toast("A voice call is on already (another window or device): one at a time · ⌘⇧V hangs it up");
  else if (e && e.data && (e.data.need === "openai-key" || e.data.need === "gemini-key")) toast(`A voice call needs ${e.data.need === "gemini-key" ? "a Gemini" : "an OpenAI"} API key: Settings → Voice (click)`, () => settingsDialog("voice"));
  else if (e && (e.name === "NotAllowedError" || e.name === "SecurityError")) toast("Orbit may not use the microphone: allow it in System Settings → Privacy & Security → Microphone");
  else if (e && e.name === "NotFoundError") toast("No microphone found");
  else toast("Voice call failed: " + (e && e.message || e));
};

/* ⌘⇧V and the button: with a call on anywhere, hang it up (never a second one); else a call with this session. */
function toggleCall() {
  if (voiceBusy()) { voiceStop(); return; }
  if (voiceLive()) return;
  const c = typeof focusCtx === "function" && !EMBED ? focusCtx() : null;  // (the keyboard on a session beside: a call with it)
  const s = c && c.side && c.sid ? S.sessions.get(c.sid) : cur();
  if (s) startCall(s.id);
}
/* The button and the captions (also from renderConv: a switch to another session hides this call's captions). */
function renderCallBtn() {
  const b = $("#callbtn"), st = $("#callst"), s = cur();
  const on = VOICE.phase !== "idle", here = on && VOICE.sid === S.current;
  const name = VOICE.sid && S.sessions.get(VOICE.sid) ? S.sessions.get(VOICE.sid).name : "";
  const away = voiceAway(), awayS = away && S.sessions.get(VOICE.away.sid);
  b.disabled = on ? VOICE.sid !== S.current : (!s || VOICE.starting || away);  // (one call at a time: the others wait)
  b.className = `ibtn sm${on ? " call-" + VOICE.phase : ""}${VOICE.mic && on && VOICE.phase !== "ended" && !VOICE.muted ? " mic-open" : ""}`;
  b.setAttribute("aria-pressed", String(on && VOICE.phase !== "ended"));
  b.title = on && here ? `${VOICE_WORD[VOICE.phase]}${VOICE.phase === "ended" ? "" : " · click or ⌘⇧V to hang up"}`
    : on || away ? `A voice call is on with ${on ? name || "another session" : awayS ? awayS.name : "a session"}${away ? " (another device)" : ""}: one at a time · ⌘⇧V hangs it up`
    : "Voice call with this session (⌘⇧V): talk, and it does the work";
  /* In a call with the session in front: the orb in the input's place (unless typing instead); the state under it. */
  const orb = on && here && !S.file && !VOICE.typing, ob = $("#voiceorb");
  ob.hidden = !orb;
  GYRO.run(orb);
  ob.className = on ? "call-" + VOICE.phase : "";
  $("#inputhost").style.display = orb ? "none" : "";
  ob.querySelector(".vorbst").textContent = orb ? VOICE_WORD[VOICE.phase] + (VOICE.muted && voiceLive() ? (document.body.classList.contains("touch") ? " · muted" : " · muted (⌘⇧A)") : VOICE.phase === "standby" ? " · speak to wake it" : "") : "";
  ob.classList.toggle("muted", VOICE.muted);
  const mb = ob.querySelector(".vmute"), live = voiceLive(), eb = ob.querySelector(".vend");
  mb.hidden = !live;
  eb.hidden = !live;  // (hang up here, beside Mute: a tablet has no ⌘⇧V, and the call button is small and far)
  eb.innerHTML = `${I("hangup", 14)}<span>End</span>`;
  mb.innerHTML = VOICE.muted ? `${I("mic", 13)}<span>Unmute</span>` : `${I("micoff", 13)}<span>Mute</span>`;
  mb.setAttribute("aria-pressed", String(!!VOICE.muted));
  const cb = ob.querySelector(".vcam");  // (gpt-live-1.2: show it the camera or the screen)
  cb.hidden = !voiceVideoCan();
  cb.innerHTML = VOICE.cam ? `${I("videooff", 13)}<span>Stop ${VOICE.camKind === "screen" ? "screen" : "camera"}</span>` : `${I("video", 13)}<span>Video</span>`;
  cb.setAttribute("aria-pressed", String(!!VOICE.cam));
  cb.title = VOICE.cam ? "Stop showing it (the call goes on)" : "Show the voice your camera or your screen ($0.02 a minute more while shown)";
  mb.title = VOICE.muted ? "Unmute the microphone (⌘⇧A)" : "Mute the microphone (⌘⇧A): the call goes on, it hears nothing";
  renderCallPill(name);
  // the state under the input: only the session in the call (after "切到 X" it moves there; another device's too)
  const awayHere = away && VOICE.away.sid === S.current;
  st.hidden = orb || !(on && here) && !awayHere;
  st.textContent = on && here ? VOICE_WORD[VOICE.phase] : awayHere ? `${VOICE_WORD[VOICE.away.phase] || "In a call"} · another device` : "";
  st.className = `callst${on && here ? " call-" + VOICE.phase : awayHere ? " call-" + VOICE.away.phase : ""}${on && here && VOICE.typing ? " back" : ""}`;
  st.title = on && here && VOICE.typing ? "Show the voice again" : "";
}
/* The call wherever you are (the status bar, every tab): its state and session; a click: mute, go to it, hang up. */
function renderCallPill(name) {
  const p = $("#callpill"), on = VOICE.phase !== "idle", away = !on && VOICE.away;
  p.hidden = !on && !away;
  if (p.hidden) return;
  const phase = on ? VOICE.phase : VOICE.away.phase, awayS = away && S.sessions.get(VOICE.away.sid);
  p.className = `callpill call-${phase}${on && VOICE.muted ? " muted" : ""}${away ? " away" : ""}`;
  p.querySelector(".cpw").innerHTML = on && VOICE.muted && voiceLive() ? `${I("micoff", 12)}Muted` : esc(VOICE_WORD[phase]);
  p.querySelector(".cpn").textContent = away ? `· ${awayS ? awayS.name : "a session"} · another device` : name ? `· ${name}` : "";
  p.title = away ? "A voice call another device holds: click to go to its session or hang it up · ⌘⇧V hang up"
    : `Voice call${name ? ` with ${name}` : ""}: click for mute, the session, hang up · ⌘⇧A mute · ⌘⇧V hang up`;
}
$("#callpill").addEventListener("mousedown", e => e.preventDefault());
$("#callpill").addEventListener("click", () => {
  if (!voiceLive() && voiceAway()) {  // (another device's call: this page can go to it, or end it)
    const s = S.sessions.get(VOICE.away.sid);
    menu([...(s ? [{ label: `Go to ${s.name}`, run: () => switchTo(s.id) }, { sep: true }] : []),
          { label: "Hang up (on the other device too)", key: "⌘⇧V", danger: true, run: () => voiceStop() }], { anchor: $("#callpill") });
    return;
  }
  if (!voiceLive()) return;
  const s = S.sessions.get(VOICE.sid), here = VOICE.sid === S.current && !S.file;
  menu([
    { label: VOICE.muted ? "Unmute the microphone" : "Mute the microphone", key: "⌘⇧A", run: () => voiceMute() },
    ...(VOICE.cam ? [{ label: `Stop showing the ${VOICE.camKind === "screen" ? "screen" : "camera"}`, run: () => voiceCamera(false) }]
      : voiceVideoCan() ? [{ label: "Show the camera", run: () => voiceCamera("camera") }, ...(voiceScreenCan() ? [{ label: "Show the screen", run: () => voiceCamera("screen") }] : [])] : []),
    ...(here && !VOICE.typing ? [] : [{ label: here ? "Show the voice" : `Go to ${s ? s.name : "the call's session"}`, run: () => {
      VOICE.typing = false; if (!here) switchTo(VOICE.sid); else renderCallBtn(); } }]),
    { sep: true },
    { label: "Hang up", key: "⌘⇧V", danger: true, run: () => hangUp() },
  ], { anchor: $("#callpill") });
});
$("#voiceorb .vtype").innerHTML = I("keyboard", 15);
$("#voiceorb .vmute").addEventListener("mousedown", e => e.preventDefault());
$("#voiceorb .vmute").addEventListener("click", () => voiceMute());
$("#voiceorb .vcam").addEventListener("mousedown", e => e.preventDefault());
$("#voiceorb .vcam").addEventListener("click", e => {
  if (VOICE.cam || !voiceScreenCan()) { voiceCamera(); return; }
  menu([{ label: "Show the camera", run: () => voiceCamera("camera") }, { label: "Show the screen", run: () => voiceCamera("screen") }], { anchor: e.currentTarget });
});
$("#voiceorb .vend").addEventListener("mousedown", e => e.preventDefault());
$("#voiceorb .vend").addEventListener("click", () => hangUp());
$("#voiceorb .vtype").addEventListener("click", () => { VOICE.typing = true; renderCallBtn(); input.focus(); });
$("#callst").addEventListener("click", () => { if (VOICE.typing && VOICE.phase !== "idle") { VOICE.typing = false; renderCallBtn(); } });
function renderCaps() {
  renderCallBtn();
  const on = VOICE.phase !== "idle", here = on && VOICE.sid === S.current;
  const box = $("#livecaps");
  const show = here && !S.file && VOICE.caps.size > 0;
  box.hidden = !show;
  if (!show) { box.innerHTML = ""; return; }
  const turns = voiceTurns();
  /* Folded (a click on the head; kept): one line, the latest words, so the agent's answers have the room. */
  const folded = !!LS.get("capsFolded", false);
  const said = turns.filter(t => t.who !== "sys");
  const lastT = said[said.length - 1];
  box.classList.toggle("folded", folded);
  box.innerHTML = `<button type="button" class="lchead" aria-expanded="${!folded}" title="${folded ? "Show the captions" : "Fold the captions to one line"}">` +
    `${I("chev", 11)}<span class="lcdot"></span><span class="lctitle">Live captions</span>` +
    (folded && lastT ? `<span class="lclast"><b>${lastT.who === "user" ? "You" : "Voice"}</b> ${esc(lastT.text.trim())}</span>` : "") + `</button>` +
    (folded ? "" : turns.slice(-14).map(t => t.who === "sys"
      ? `<div class="lc sys">${esc(t.text)}</div>`
      : `<div class="lc ${t.who}"><div class="lcb">${esc(t.text.trim())}</div></div>`).join(""));
  stick();
}
$("#livecaps").addEventListener("mousedown", e => { if (e.target.closest(".lchead")) e.preventDefault(); });  // (the input keeps the keyboard)
$("#livecaps").addEventListener("click", e => {
  if (!e.target.closest(".lchead")) return;
  LS.set("capsFolded", !LS.get("capsFolded", false));
  renderCaps();
});
$("#callbtn").addEventListener("mousedown", e => e.preventDefault());  // (the input keeps the keyboard)
$("#callbtn").addEventListener("click", toggleCall);
