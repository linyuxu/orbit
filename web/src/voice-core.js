"use strict";
/* ===================================================================== voice-core: a GPT Live call, what both pages share */
/* The call itself (builddoc/gpt-live.md), for the desktop's page (voice.js) and the phone's (m/m-voice.js), each of
   which draws it its own way. The microphone and the speaker go straight to OpenAI over WebRTC: the page makes the
   offer, the server creates the call with its key (the key never comes to a page) and hands back the answer. The
   server follows the call on its sideband and broadcasts {"t":"live"} events (the phase, captions, the requests it
   made, errors); the data channel gives a quicker copy of the captions. Here: that state (VOICE), the phase, the
   captions, the sound level (METER), the gyroscope's drawing, start and hang-up. The page fills in VOICE_UI (how it
   draws and speaks) and provides api(method, path, body, {keepalive}). Nothing here touches the page at load. */
const VOICE = { call: null, sid: null, phase: "idle", starting: false, pc: null, mic: null, dc: null, video: null, cam: null, camKind: "", facing: "environment", caps: new Map(), endTm: 0, spTm: 0, typing: false, muted: false,
                away: null };  // away: a call another page or device holds ({call, sid, phase}): one at a time, everywhere
const VOICE_WORD = { connecting: "Connecting…", listening: "Listening", speaking: "Speaking", standby: "Standby", ended: "Call ended" };
const VOICE_UI = {
  render() {},           // the phase, the captions or the microphone changed: draw the call
  bars: [],              // the elements the sound level drives (scaleY): the voice button's bars
  toast(msg) {},
  failed(e) {},          // the call did not start: e (e.data.need "openai-key", e.name "NotAllowedError", …)
  blocked() {},          // the voice cannot play yet (no gesture to allow it): ask for a tap, then voiceAudio.play()
  ended(why) {},         // the call ended over there (expiry, a filter, the connection): why, or "" for a plain hang-up
};
const voiceAudio = new Audio();
voiceAudio.autoplay = true;
voiceAudio.setAttribute("playsinline", "");  // (iOS: never its full-screen player)

/* ===================================================================== the screen stays on during a call
   Every client (the phone, the iPad, a browser, the Mac app's page): from the tap that starts a call to its hang-up the
   screen does not sleep (the Screen Wake Lock); after it, the device's own sleep again. The lock is asked for inside
   that tap (a browser may want a gesture), again when the page comes back to the front (hidden, the lock is let go)
   and at the next tap if it was refused. Each call's outcome goes to the server's page.log ("wake lock": held,
   refused and why, or unsupported), so a device that still sleeps says why. */
const AWAKE = { lock: null, asking: false, said: "" };
const callAwake = () => VOICE.starting || (VOICE.phase !== "idle" && VOICE.phase !== "ended" && !!VOICE.mic);
function awakeSay(what, extra = {}) {
  if (AWAKE.said === what) return; AWAKE.said = what;  // (once per outcome per call)
  api("POST", "/api/log", { kind: "wake lock", page: location.pathname.startsWith("/m/") ? "phone" : "main", what, ...extra,
    standalone: !!(navigator.standalone || (window.matchMedia && matchMedia("(display-mode: standalone)").matches)), ua: navigator.userAgent.slice(0, 180) }).catch(() => {});
}
function holdScreen(on) {
  if (!on) { const l = AWAKE.lock; AWAKE.lock = null; AWAKE.said = ""; if (l) l.release().catch(() => {}); return; }
  if (!("wakeLock" in navigator)) { awakeSay("unsupported"); return; }
  if (AWAKE.lock || AWAKE.asking || document.hidden) return;
  AWAKE.asking = true;
  navigator.wakeLock.request("screen")  // (called in the tap itself, not after an await: it counts as the gesture)
    .then(l => { AWAKE.lock = l; awakeSay("held"); l.addEventListener("release", () => { if (AWAKE.lock === l) AWAKE.lock = null; }); })
    .catch(e => awakeSay("refused", { error: `${e && e.name}: ${e && e.message}` }))
    .finally(() => { AWAKE.asking = false; });
}
const syncAwake = () => holdScreen(callAwake());
document.addEventListener("visibilitychange", () => { if (!document.hidden) syncAwake(); });
document.addEventListener("pointerdown", () => { if (!AWAKE.lock && callAwake()) holdScreen(true); }, true);  // (refused for want of a gesture: this tap is one)

function setVoicePhase(p) {
  const was = VOICE.phase;
  VOICE.phase = p;
  if (p !== was && VOICE_WORD[p] && p !== "ended" && nativeCall()) nativeSay("phase", { phase: VOICE_WORD[p] });  // (the lock screen's)
  syncAwake();
  if (p === "ended" && was !== "ended" && was !== "idle" && VOICE.chimed && !nativeCall()) chime("end", VOICE.chime, { log: true });  // (the app plays its own)
  if (p === "ended" && was !== "ended" && typeof loadUsage === "function") setTimeout(loadUsage, 4000);  // (the status bar's OpenAI cost)
  chimeIfReady();
  clearTimeout(VOICE.endTm);
  if (p === "ended") VOICE.endTm = setTimeout(() => { if (VOICE.phase === "ended") { VOICE.call = null; VOICE.caps.clear(); setVoicePhase("idle"); } }, 2500);
  VOICE_UI.render();
}
let capSeq = 0;
function addCaption(c) {
  if (!c || !c.id || VOICE.caps.has(c.id)) return;  // (the server's copy and the data channel's: one)
  VOICE.caps.set(c.id, { who: c.who, text: c.text || "", start: +c.start || 0, seq: ++capSeq });
  VOICE_UI.render();
}
/* The captions as turns (a run of one speaker's fragments, by their time in the call), for either page to draw. */
function voiceTurns() {
  const items = [...VOICE.caps.values()].sort((a, b) => a.start - b.start || a.seq - b.seq);
  const turns = [];
  for (const x of items) {
    const last = turns[turns.length - 1];
    if (last && last.who === x.who && x.who !== "sys") last.text += x.text; else turns.push({ who: x.who, text: x.text });
  }
  return turns;
}
const VOICE_WHY = { expired: "the voice session's time ran out", remote_hangup: "", close_requested: "", content: "a safety filter ended it",
  connection_lost: "the connection was lost" };
/* {"t": "live"} from the server: the call's state, captions, the requests it made, errors. */
function voiceEvent(m) {
  // (the new call's state may come before /api/live/start answers; the last call on this session ending is not it)
  if (!VOICE.call && VOICE.starting && m.kind === "state" && m.state && m.state.sid === VOICE.sid && m.state.phase !== "ended") VOICE.call = m.call;
  if (m.call && m.call !== VOICE.call) { if (m.kind === "state") voiceAwayState(m.call, m.state || {}); return; }
  if (!m.call) return;
  if (m.kind === "caption") addCaption(m.caption);
  else if (m.kind === "delegation") {
    const how = m.how === "edit" ? `changes request #${m.cid}` : m.how === "steer" ? `steers request #${m.cid}`
      : m.how === "withdraw" ? `withdrew request #${m.cid}` : m.how === "stop" ? `stopped request #${m.cid}`
      : m.how === "urgent" ? `→ request #${m.cid}, first` : `→ request #${m.cid}`;
    VOICE.caps.set("d:" + m.delegation, { who: "sys", text: how, start: +m.offset || 0, seq: ++capSeq });
    VOICE_UI.render();
  } else if (m.kind === "error") VOICE_UI.toast("Voice: " + m.message);
  else if (m.kind === "state") voiceState(m.state || {});
}
/* Settings → Voice → Open the session it switches to: a switch or a transfer brings that session to the front. */
function voiceFollow(sid) {
  if (!sid || typeof S === "undefined" || !S.settings || !S.settings.live_switch_focus || !S.sessions.has(sid)) return;
  if (typeof switchTo === "function") switchTo(sid);  // (the desktop)
  else if (typeof openSession === "function" && S.current !== sid) openSession(sid);  // (the phone)
}
/* A call this page does not hold (the phone's, another window's): only one at a time, so this page's voice buttons
   wait, and ⌘⇧V (or the pill) hangs it up. */
function voiceAwayState(call, st) {
  const was = VOICE.away;
  if (st.phase === "ended" && st.transfer && st.transfer.sid) voiceFollow(st.transfer.sid);  // (transferred over there)
  else if (was && was.call === call && st.sid && was.sid !== st.sid && st.phase !== "ended") voiceFollow(st.sid);  // (switched)
  if (st.phase === "ended" || !st.phase) { if (VOICE.away && VOICE.away.call === call) VOICE.away = null; }
  else VOICE.away = { call, sid: st.sid, phase: st.phase };
  VOICE_UI.render();
}
const voiceAway = () => !!(VOICE.away && VOICE.away.phase !== "ended");
function voiceState(st) {
  // The call switched its session (said "切到 X" in it, builddoc/gpt-live.md §13): its bar and captions follow; the
  // page stays where it is (never steal focus), a click on the bar goes there.
  if (st.sid && st.phase !== "ended" && VOICE.sid && st.sid !== VOICE.sid) {
    VOICE.sid = st.sid;
    const s = typeof S !== "undefined" && S.sessions && S.sessions.get(st.sid);
    VOICE_UI.toast(`Voice: now with ${s ? s.name : "another session"}`);
    voiceFollow(st.sid);
  }
  // A transfer: the call ended to go on in a new one with that session; this page held it, so it starts the next at
  // once, keeping its microphone and audio (no new tap).
  if (st.phase === "ended" && st.transfer && st.transfer.sid && VOICE.mic && !VOICE.transferring) { transferCall(st.transfer); return; }
  if (st.phase === "ended") {
    endMedia();
    if (VOICE.phase !== "ended") VOICE_UI.ended(st.error || VOICE_WHY[st.reason] || "");
    setVoicePhase("ended");
  } else if (VOICE.phase !== "ended" && st.phase) setVoicePhase(st.phase);
}
/* After the event stream was away (the phone in the background, a network change): what the server holds now. The
   call ended meanwhile (missed its last event), or goes on: its phase and the captions missed. */
async function voiceResync() {
  const call = VOICE.call;
  if (!call || VOICE.phase === "ended" || VOICE.phase === "idle") {  // (none here: is there one elsewhere?)
    let st;
    try { st = await api("GET", "/api/live"); } catch { return; }
    if (VOICE.call || VOICE.starting) return;
    const was = VOICE.away && VOICE.away.call;
    if (st.call && st.phase && st.phase !== "ended") voiceAwayState(st.call, st);
    else if (was) voiceAwayState(was, { phase: "ended" });
    return;
  }
  let st;
  try { st = await api("GET", "/api/live"); } catch { return; }
  if (VOICE.call !== call) return;
  if (st.call !== call) voiceState({ phase: "ended", reason: "" });
  else {
    for (const c of st.transcript || []) addCaption(c);
    voiceState(st);
  }
}
/* The data channel: the events the call lets the page have (transcripts, standby), as a quicker copy. */
function voiceChannelEvent(ev) {
  if (ev.type === "session.input_transcript.delta" || ev.type === "session.output_transcript.delta") {
    addCaption({ id: ev.event_id, who: ev.type === "session.input_transcript.delta" ? "user" : "voice", text: ev.delta, start: ev.start_ms });
    if (ev.type === "session.output_transcript.delta" && (VOICE.phase === "listening" || VOICE.phase === "speaking")) {
      setVoicePhase("speaking");  // (until the server says otherwise, or a moment without its words)
      clearTimeout(VOICE.spTm);
      VOICE.spTm = setTimeout(() => { if (VOICE.phase === "speaking") setVoicePhase("listening"); }, 1500);
    }
  } else if (ev.type === "session.paused" && VOICE.phase !== "ended") setVoicePhase("standby");
  else if (ev.type === "session.resumed" && VOICE.phase === "standby") setVoicePhase("listening");
}
/* The bars follow the sound: an analyser on the microphone and one on the voice; the louder of the two, smoothed. */
const METER = { ctx: null, taps: [], raf: 0, v: 0 };
function meterTap(stream) {
  try {
    if (!METER.ctx) return;
    const a = METER.ctx.createAnalyser();
    a.fftSize = 512;
    METER.ctx.createMediaStreamSource(stream).connect(a);
    METER.taps.push({ a, buf: new Uint8Array(a.fftSize) });
    if (!METER.raf) METER.raf = requestAnimationFrame(meterTick);
  } catch {}
}
function meterTick() {
  let rms = 0;
  for (const t of METER.taps) {
    t.a.getByteTimeDomainData(t.buf);
    let sum = 0;
    for (const x of t.buf) sum += (x - 128) * (x - 128);
    rms = Math.max(rms, Math.sqrt(sum / t.buf.length) / 128);
  }
  const lv = Math.min(1, rms * 5);  // speech sits near 0.05–0.2 RMS
  METER.v = lv > METER.v ? lv : METER.v * 0.86;  // quick up, slow down
  const tm = performance.now() / 1000;
  VOICE_UI.bars.forEach((el, k) => {
    const i = k % 5;  // (five bars to a button; a page may have more than one)
    const jig = 0.75 + 0.25 * Math.sin(tm * (7 + i * 1.7) + i * 2.1);  // so the bars do not move as one
    el.style.transform = `scaleY(${(0.42 + 0.58 * Math.min(1, METER.v * jig * (i === 2 ? 1 : 1.15))).toFixed(3)})`;
  });
  METER.raf = requestAnimationFrame(meterTick);
}
function meterStop() {
  cancelAnimationFrame(METER.raf);
  METER.raf = 0; METER.taps = []; METER.v = 0;
  if (METER.ctx) METER.ctx.close().catch(() => {});
  METER.ctx = null;
  for (const el of VOICE_UI.bars) el.style.transform = "";
}
/* The five bars of a voice button (a voice), as big as Send's arrow: short, tall, tallest, tall, short. */
const WAVE_H = [1.6, 3.4, 5.2, 3.4, 1.6];
const waveSvg = (cls = "wave") => `<svg class="${cls}" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round">${
  WAVE_H.map((h, i) => `<line class="wb" style="--i:${i}" x1="${2.4 + i * 2.8}" x2="${2.4 + i * 2.8}" y1="${8 - h}" y2="${8 + h}"/>`).join("")}</svg>`;
/* The image of a call: a gyroscope. A cloud core (it swells with the sound) and two rings tumbling around it in 3D:
   each ring's near half passes in front of the core, its far half behind. Faster while the voice speaks, nearly
   still in standby. Its own frame loop runs while it is shown (run(true)). One per page, or more with a suffix k for their gradients' ids. */
function makeGyro(svg, k = "") {  // (k: a suffix for its ids, when a page draws two)
  svg.innerHTML = `<defs>
      <radialGradient id="vgN${k}" cx=".38" cy=".32" r=".75"><stop offset="0" stop-color="#dff0ff"/><stop offset=".35" stop-color="var(--voice-1)"/><stop offset=".75" stop-color="var(--voice-2)"/><stop offset="1" stop-color="#1a3596"/></radialGradient>
      <radialGradient id="vgG${k}"><stop offset="0" stop-color="var(--voice-1)" stop-opacity=".5"/><stop offset="1" stop-color="var(--voice-1)" stop-opacity="0"/></radialGradient>
      <filter id="vgB${k}" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="1.6"/></filter>
      <clipPath id="vgC${k}"><circle cx="50" cy="50" r="17"/></clipPath></defs>
    <g class="gback"></g>
    <g class="gcore"><circle cx="50" cy="50" r="31" fill="url(#vgG${k})"/><circle cx="50" cy="50" r="17" fill="url(#vgN${k})"/>
      <g clip-path="url(#vgC${k})" style="mix-blend-mode:screen">
        <ellipse class="gcl" cx="44" cy="46" rx="9" ry="6.5" fill="#fff" opacity=".75" filter="url(#vgB${k})"/>
        <ellipse class="gcl" cx="55" cy="55" rx="7.5" ry="7" fill="#a5f3fc" opacity=".75" filter="url(#vgB${k})"/>
        <ellipse class="gcl" cx="48" cy="58" rx="6.5" ry="5" fill="#c7d2fe" opacity=".75" filter="url(#vgB${k})"/></g></g>
    <g class="gfront"></g>`;
  const back = svg.querySelector(".gback"), front = svg.querySelector(".gfront"), core = svg.querySelector(".gcore");
  const clouds = [...svg.querySelectorAll(".gcl")];
  const path = () => {
    const e = document.createElementNS("http://www.w3.org/2000/svg", "path");
    e.setAttribute("fill", "none"); e.setAttribute("stroke", "var(--voice-1)"); e.setAttribute("stroke-linecap", "butt");  // (round ends would overlap where the halves meet)
    return e;
  };
  const rings = [0, 1].map(() => ({ lower: path(), upper: path() }));  // each ring as two halves (A40 ry, sweep 0 · 1)
  let ph = 0, lv = 0, raf = 0, last = 0;
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)");  // (slower, not still: it still says the call is live)
  const draw = dt => {
    const p = VOICE.phase;
    lv += ((p === "listening" || p === "speaking" ? METER.v : 0) - lv) * .3;
    const speed = { speaking: 1.9, listening: 1, connecting: .6, standby: .12, ended: 0 }[p] ?? .5;
    ph += dt * speed * (1 + lv) * (REDUCED.matches ? .3 : 1.6);
    core.setAttribute("transform", `translate(50 50) scale(${(1 + lv * .14).toFixed(3)}) translate(-50 -50)`);
    clouds.forEach((c, i) => c.setAttribute("transform", `translate(${(Math.sin(ph * (.5 + i * .2) + i) * 3.5).toFixed(2)} ${(Math.cos(ph * (.45 + i * .17) + i * 2) * 3.5).toFixed(2)})`));
    rings.forEach((r, i) => {
      const q = ph + i * 1.7, c = Math.cos(q * (i ? .8 : 1)), ry = Math.abs(c) * 40 + 3, rot = (q * 30 + i * 90) % 360;
      const nearLower = c > 0;  // (the half towards the viewer flips as the ring turns through edge-on)
      for (const [k, sw] of [["lower", 0], ["upper", 1]]) {
        const el = r[k], near = (k === "lower") === nearLower, g = near ? front : back;
        if (el.parentNode !== g) g.appendChild(el);
        el.setAttribute("d", `M10 50 A40 ${ry.toFixed(2)} 0 0 ${sw} 90 50`);
        el.setAttribute("transform", `rotate(${rot.toFixed(1)} 50 50)`);
        el.setAttribute("stroke-width", near ? 1.5 : 1.1);
        el.setAttribute("opacity", near ? .85 : .35);
      }
    });
  };
  const frame = now => {
    draw(Math.min(.05, (now - (last || now)) / 1000)); last = now;
    raf = requestAnimationFrame(frame);
  };
  draw(0);  // (drawn at once: the first frame may come late, or never in a page in the background)
  return {
    run(on) {
      if (on && !raf) { last = 0; raf = requestAnimationFrame(frame); }
      else if (!on && raf) { cancelAnimationFrame(raf); raf = 0; }
    } };
}
function iceGathered(pc, ms = 10000) {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise(res => {
    const tm = setTimeout(done, ms);  // (whatever it has by then: host candidates come at once)
    function done() { clearTimeout(tm); pc.removeEventListener("icegatheringstatechange", on); res(); }
    function on() { if (pc.iceGatheringState === "complete") done(); }
    pc.addEventListener("icegatheringstatechange", on);
  });
}
/* The call's sounds (Settings → Voice → Sounds; made here, no files): a soft rising ding once it is connected and
   listening (the moment to speak), a falling one when it ends. The AudioContext is made in the click that starts
   the call (Safari lets it play then) and kept for the next call. */
const CHIME = { ctx: null, el: null, urls: new Map() };
/* A tenth of a second of silence (a WAV, made once): what an element plays to be unlocked in a gesture. Not the sound
   itself muted: a muted play may still be heard in WebKit, a click's "ding" from nowhere. */
function silentUrl() {
  if (CHIME.silent) return CHIME.silent;
  const n = 800, b = new DataView(new ArrayBuffer(44 + n * 2)), w = (o, s) => [...s].forEach((c, i) => b.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); b.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true);
  b.setUint16(22, 1, true); b.setUint32(24, 8000, true); b.setUint32(28, 16000, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true);
  w(36, "data"); b.setUint32(40, n * 2, true);
  return (CHIME.silent = URL.createObjectURL(new Blob([b], { type: "audio/wav" })));
}
function chimeReady() {
  try {
    if (!CHIME.ctx) CHIME.ctx = new AudioContext();
    if (CHIME.ctx.state === "suspended") CHIME.ctx.resume().catch(() => {});
  } catch { CHIME.ctx = null; }
  // The element the chime plays through, unlocked in this tap (iOS: an element played in a gesture may play later):
  // once the microphone is open the phone's audio is a call's, Web Audio comes out faint or not at all, the voice's
  // element loud and clear (the user heard no ding on the iPhone, 2026-12-04). A muted play of the sound now.
  try {
    if (!CHIME.el) { CHIME.el = new Audio(); CHIME.el.preload = "auto"; }
    const el = CHIME.el;
    el.src = silentUrl(); el.muted = true;
    el.play().then(() => { el.pause(); el.currentTime = 0; el.muted = false; }).catch(() => { el.muted = false; });
  } catch {}
}
/* A chime as a sound file (WAV, made here once per sound): the same notes and partials as chime()'s, each partial's
   rise and exponential fall, a one-pole lowpass, its loudest at `level`. */
function chimeUrl(kind, name, spec = null, level = null) {  // (spec: a sound of its own, not a call's choice: dictation's)
  const key = kind + ":" + name + ":" + (level || "");
  if (CHIME.urls.has(key)) return CHIME.urls.get(key);
  const k = spec || CHIMES[name] || CHIMES[CHIME_DEFAULT], rate = 24000;
  const notes = kind === "end" ? [...k.notes].reverse() : k.notes;
  const len = Math.ceil(rate * ((notes.length - 1) * k.gap + k.decay + 0.12)), buf = new Float32Array(len);
  notes.forEach((f, i) => {
    const s = 0.01 + i * k.gap;
    for (const [ratio, gain, die] of k.partials) {
      const end = s + Math.max(0.05, k.decay * die), w = 2 * Math.PI * f * ratio;
      for (let n = Math.floor(s * rate); n < Math.min(len, Math.ceil(end * rate)); n++) {
        const t = n / rate, env = t < s + k.attack ? (t - s) / k.attack : Math.pow(0.0003, (t - s - k.attack) / (end - s - k.attack));
        buf[n] += gain * env * Math.sin(w * (t - s));
      }
    }
  });
  const a = 1 - Math.exp(-2 * Math.PI * k.lp / rate);  // (the lowpass)
  let y = 0, max = 0;
  for (let n = 0; n < len; n++) { y += a * (buf[n] - y); buf[n] = y; max = Math.max(max, Math.abs(y)); }
  level = level || (k.level ? k.level[kind === "end" ? 1 : 0] : kind === "end" ? 0.55 : 0.75);
  const pcm = new DataView(new ArrayBuffer(44 + len * 2));
  const str = (o, x) => { for (let i = 0; i < x.length; i++) pcm.setUint8(o + i, x.charCodeAt(i)); };
  str(0, "RIFF"); pcm.setUint32(4, 36 + len * 2, true); str(8, "WAVEfmt "); pcm.setUint32(16, 16, true); pcm.setUint16(20, 1, true);
  pcm.setUint16(22, 1, true); pcm.setUint32(24, rate, true); pcm.setUint32(28, rate * 2, true); pcm.setUint16(32, 2, true);
  pcm.setUint16(34, 16, true); str(36, "data"); pcm.setUint32(40, len * 2, true);
  for (let n = 0; n < len; n++) pcm.setInt16(44 + n * 2, Math.max(-1, Math.min(1, buf[n] / (max || 1) * level)) * 32767, true);
  const url = URL.createObjectURL(new Blob([pcm], { type: "audio/wav" }));
  CHIME.urls.set(key, url);
  return url;
}
/* The call's sound, Orbit's own (its fingerprint; no choice of sounds): three notes rising when the call is connected
   (speak now), G4 B4 D5, each ringing into the next, about 1.6 s; falling at its end. Bell-like but soft: harmonic
   partials only (inharmonic ones were shrill), under 2.5 kHz, loud (at 0.5 it was not heard), the octave strong (what
   a phone's speaker carries). Each note: its pitch (Hz), when (s), and its partials [ratio, gain, how fast it dies
   (× the note's decay)]. Settings → Voice → Sound: on or off, and a play. */
const CHIMES = {
  orbit: { label: "Orbit", notes: [392.0, 493.88, 587.33], gap: 0.2, peak: 0.3, attack: 0.01, decay: 1.1, lp: 2500, level: [0.9, 0.8],
           partials: [[1, 1, 1], [2, 0.4, 0.65], [3, 0.1, 0.45]] },
};
const CHIME_DEFAULT = "orbit";
function chime(kind, name = VOICE.chime, { log = false } = {}) {
  if (name === false) return;
  const el = CHIME.el, say = (how, extra = {}) => log && api("POST", "/api/log", { kind: "chime", page: location.pathname.startsWith("/m/") ? "phone" : "main",
    what: kind, how, sound: name || CHIME_DEFAULT, ctx: CHIME.ctx ? CHIME.ctx.state : "none", ...extra }).catch(() => {});
  if (el) {  // (through the element the tap unlocked: the call's audio route, as the voice)
    el.src = chimeUrl(kind, name || CHIME_DEFAULT); el.muted = false; el.currentTime = 0;
    el.play().then(() => say("audio"), e => { say("webaudio", { audio: String(e && e.name || e) }); chimeWebAudio(kind, name); });
    return;
  }
  say("webaudio"); chimeWebAudio(kind, name);
}
function chimeWebAudio(kind, name) {
  const c = CHIME.ctx;
  if (!c) return;
  if (c.state !== "running") c.resume().catch(() => {});  // (iOS suspends it when the microphone opens)
  const k = CHIMES[name] || CHIMES[CHIME_DEFAULT];
  const notes = kind === "end" ? [...k.notes].reverse() : k.notes;
  const t0 = c.currentTime + 0.02, peak = k.peak * (kind === "end" ? 0.75 : 1);
  const lp = c.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = k.lp; lp.Q.value = 0.5;
  lp.connect(c.destination);
  notes.forEach((f, i) => {
    const s = t0 + i * k.gap;
    for (const [ratio, gain, die] of k.partials) {
      const o = c.createOscillator(), g = c.createGain();
      o.type = ratio === 1 && k.wave ? k.wave : "sine"; o.frequency.value = f * ratio;
      const end = s + Math.max(0.05, k.decay * die);
      g.gain.setValueAtTime(0, s);
      g.gain.linearRampToValueAtTime(peak * gain, s + k.attack);
      g.gain.exponentialRampToValueAtTime(0.0003, end);
      o.connect(g).connect(lp);
      o.start(s); o.stop(end + 0.02);
    }
  });
}
/* Connected: the phase is past connecting (the server attached) and the WebRTC connection is up — whichever is last. */
function chimeIfReady() {
  const p = VOICE.phase;
  if (VOICE.chimed || !VOICE.pc || VOICE.pc.connectionState !== "connected" || !["listening", "speaking", "standby"].includes(p)) return;
  if (nativeCall()) { VOICE.chimed = true; return; }  // (the iOS app plays the call's sounds itself, heard locked too)
  VOICE.chimed = true;
  chime("start", VOICE.chime, { log: true });
}
/* ===================================================================== the app's own call (iPhone, Android)
   In the Orbit app for iOS (ios/: this page in a WKWebView, window.OrbitNative.call) or Android (android/: a WebView,
   the same bridge by a document-start script) the call's audio is the app's: native WebRTC, held by the audio
   background mode (iOS) or a foreground service of type microphone (Android), so it goes on with the screen locked
   or another app in front, which a page's WebRTC does not (iOS stops its microphone and suspends it; Chrome on
   Android does not promise it). The call's steps stay here (the offer, POST
   /api/live/start, the answer, mute, the hang-up, a transfer); NativePC and nativeMic stand in for RTCPeerConnection
   and the microphone's stream, and the app does the media. The app hangs up by itself when the call is ended from
   the lock screen (POST /api/live/stop with the call it was given) or the far side closes; this page hears it
   ({t:"ended"}) when it runs again. */
const APPCALL = { seq: 0, waits: new Map(), pc: null, mic: null, route: "",
                  speaker: (() => { try { return localStorage.getItem("orbit.callSpeaker") !== "0"; } catch { return true; } })() };  // (the speaker by default; the receiver if chosen)
function appSpeaker(on) {
  APPCALL.speaker = !!on;
  try { localStorage.setItem("orbit.callSpeaker", on ? "1" : "0"); } catch {}
  nativeSay("speaker", { on: !!on });
  VOICE_UI.render();
}
const nativeCall = () => !!(window.OrbitNative && window.OrbitNative.call && window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.orbit);
function nativeReq(op, args = {}) {
  const id = ++APPCALL.seq;
  return new Promise((res, rej) => {
    APPCALL.waits.set(id, { res, rej });
    window.webkit.messageHandlers.orbit.postMessage({ op, id, ...args });
  });
}
const nativeSay = (op, args = {}) => { try { window.webkit.messageHandlers.orbit.postMessage({ op, ...args }); } catch {} };
window.__orbitNative = ev => {  // (the app → this page)
  if (ev.t === "reply") {
    const w = APPCALL.waits.get(ev.id);
    if (!w) return;
    APPCALL.waits.delete(ev.id);
    if (ev.ok) w.res(ev); else w.rej(Object.assign(new Error(ev.error || "the app could not do it"), { name: ev.name || "NativeError" }));
  } else if (ev.t === "state" && APPCALL.pc) {
    APPCALL.pc._state(ev.state);
    api("POST", "/api/log", { kind: "app call", what: "media " + ev.state, call: VOICE.call || "" }).catch(() => {});  // (the app's WebRTC: page.log)
  }
  else if (ev.t === "dc" && APPCALL.pc) APPCALL.pc._dc(ev.data);
  else if (ev.t === "muted") { VOICE.muted = !!ev.on; VOICE_UI.render(); }
  else if (ev.t === "camera") {  // (the app stopped its camera: the app left the front; or a tap on its preview flipped it)
    if (!ev.on) camOff(true, true);
    else if ("big" in ev) camFull(ev.big, true);  // (a tap on the app's small view: the whole screen)
    else { VOICE.facing = ev.front ? "user" : "environment"; VOICE_UI.render(); }
  }
  else if (ev.t === "adopt") nativeAdopt(ev);
  else if (ev.t === "route") { APPCALL.route = ev.out || ""; if (typeof ev.speaker === "boolean") APPCALL.speaker = ev.speaker; VOICE_UI.render(); }
  else if (ev.t === "log") api("POST", "/api/log", { ...ev, t: undefined, kind: "app call", call: VOICE.call || "",
                                                    ...(ev.at ? { at: new Date(ev.at * 1000).toTimeString().slice(0, 8) } : {}) }).catch(() => {});  // (page.log: what the app's media did)
  else if (ev.t === "ended") {  // (hung up on the lock screen, or the far side closed: the app has told the server)
    if (APPCALL.mic) APPCALL.mic._live = false;
    if (voiceLive()) { setVoicePhase("ended"); endMedia(); VOICE_UI.render(); }
  }
};
/* A new build of the Android app (android/install.sh, the server's android_build): the app downloads and installs it
   (after the call, if one is on). */
/* The iPhone, iPad and Android apps' own list of servers (it works with none answering): [data-chserver] opens it. */
const canChangeServer = () => !!(window.OrbitNative && window.OrbitNative.servers);
document.addEventListener("click", e => { if (canChangeServer() && e.target.closest && e.target.closest("[data-chserver]")) nativeSay("servers"); });
function appUpdate() { if (window.OrbitNative && window.OrbitNative.app === "android" && nativeCall()) nativeSay("update"); }
/* A call the app started without this page (the Action button, Siri): this page takes it over as its own. */
function nativeAdopt(ev) {
  if (!ev.call || VOICE.call === ev.call) return;
  if (voiceLive()) return;  // (one call at a time: this page's own goes on)
  VOICE.sid = ev.sid; VOICE.call = ev.call; VOICE.caps.clear(); VOICE.typing = false; VOICE.muted = !!ev.muted;
  VOICE.away = null; VOICE.chimed = true;  // (the app has started it: no start chime now)
  if (typeof ev.speaker === "boolean") APPCALL.speaker = ev.speaker;
  VOICE.mic = nativeMic(); VOICE.mic._muted = !!ev.muted;
  VOICE.pc = new NativePC(ev.sid); VOICE.pc.connectionState = "connected"; VOICE.dc = VOICE.pc.channel;
  VOICE.dc.addEventListener("message", e => { try { voiceChannelEvent(JSON.parse(e.data)); } catch {} });
  setVoicePhase("listening");
  api("POST", "/api/log", { kind: "app call", what: "the page took over the app's call", call: ev.call }).catch(() => {});
}
/* A call whose audio goes through Orbit's server (the provider Gemini: its Live API is a WebSocket the server holds,
   the key stays on the Mac; services/live/gemini.py). It stands in for RTCPeerConnection in startCall: the microphone
   (the stream startCall opened, echo-cancelled) is sampled to PCM 16-bit 24 kHz and posted every ~100 ms
   (POST /api/live/watch/<call>/up, the watch's route); the voice comes back on GET …/down (frames: "a" audio, "j"
   JSON; {"t": "flush"}: the user spoke over it, what is queued goes) and plays through an <audio> element (the meter
   and the echo canceller hear it there). */
const voiceRelay = () => !!(typeof S !== "undefined" && S.settings && S.settings.live_provider === "gemini");
const RELAY_WORKLET = `registerProcessor("orbit-mic", class extends AudioWorkletProcessor {
  process(ins) { const c = ins[0] && ins[0][0]; if (c) this.port.postMessage(c.slice(0)); return true; } });`;
class RelayPC extends EventTarget {
  constructor() {
    super();
    this.connectionState = "new"; this.iceGatheringState = "complete"; this.localDescription = null;
    this.stream = null; this.abort = new AbortController(); this.up = []; this.upN = 0; this.sources = new Set(); this.head = 0;
    this.channel = Object.assign(new EventTarget(), { close() {} });
  }
  addTrack(t, stream) { this.stream = stream; }
  getSenders() { return []; }
  createDataChannel() { return this.channel; }
  async createOffer() { return { type: "offer", sdp: "relay" }; }
  async setLocalDescription(d) { this.localDescription = d; }
  async setRemoteDescription() { this.call = VOICE.call; await this._start(); }
  _headers(more = {}) { return { ...more, ...(typeof TOKEN !== "undefined" && TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) }; }
  async _start() {
    const ctx = this.ctx = METER.ctx || (METER.ctx = new AudioContext());
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    this.out = ctx.createMediaStreamDestination();
    this.dispatchEvent(Object.assign(new Event("track"), { streams: [this.out.stream], track: this.out.stream.getAudioTracks()[0] }));
    // the microphone → 24 kHz PCM, posted ~10 times a second
    const src = this.src = ctx.createMediaStreamSource(this.stream), take = f => this._mic(f, ctx.sampleRate);
    try {
      const url = URL.createObjectURL(new Blob([RELAY_WORKLET], { type: "text/javascript" }));
      await ctx.audioWorklet.addModule(url);
      const node = this.node = new AudioWorkletNode(ctx, "orbit-mic");
      node.port.onmessage = e => take(e.data);
      src.connect(node);
    } catch {  // (no AudioWorklet: an insecure origin, an old WebView)
      const node = this.node = ctx.createScriptProcessor(2048, 1, 1);
      node.onaudioprocess = e => take(e.inputBuffer.getChannelData(0).slice(0));
      src.connect(node); node.connect(ctx.destination);
    }
    this.timer = setInterval(() => this._post(), 100);
    this._down();
  }
  _mic(f, rate) {  // (Float32 at the context's rate → Int16 at 24 kHz: linear interpolation)
    if (VOICE.muted) return;
    const k = rate / 24000, n = Math.floor(f.length / k), o = new Int16Array(n);
    for (let i = 0; i < n; i++) {
      const x = i * k, j = Math.floor(x), t = x - j, v = f[j] * (1 - t) + (f[j + 1] ?? f[j]) * t;
      o[i] = Math.max(-32768, Math.min(32767, Math.round(v * 32767)));
    }
    this.up.push(o); this.upN += o.length;
  }
  _post() {
    if (!this.upN || this.connectionState === "closed") return;
    const all = new Int16Array(this.upN); let at = 0;
    for (const c of this.up) { all.set(c, at); at += c.length; }
    this.up = []; this.upN = 0;
    fetch(`/api/live/watch/${this.call}/up`, { method: "POST", credentials: "same-origin", headers: this._headers({ "Content-Type": "application/octet-stream" }),
      body: all.buffer, signal: this.abort.signal }).then(r => { if (r.status === 404) this._closed(); }).catch(() => {});
  }
  async _down() {
    let r;
    try { r = await fetch(`/api/live/watch/${this.call}/down`, { credentials: "same-origin", headers: this._headers(), signal: this.abort.signal }); }
    catch { return this._closed(); }
    if (!r.ok || !r.body) return this._closed();
    this.connectionState = "connected"; this.dispatchEvent(new Event("connectionstatechange"));
    const rd = r.body.getReader(); let buf = new Uint8Array(0);
    try {
      for (;;) {
        const { value, done } = await rd.read(); if (done) break;
        const nb = new Uint8Array(buf.length + value.length); nb.set(buf); nb.set(value, buf.length); buf = nb;
        while (buf.length >= 5) {
          const len = new DataView(buf.buffer, buf.byteOffset + 1, 4).getUint32(0);
          if (buf.length < 5 + len) break;
          const kind = String.fromCharCode(buf[0]), body = buf.slice(5, 5 + len); buf = buf.slice(5 + len);
          if (kind === "a") this._play(body);
          else if (kind === "j") { try { const m = JSON.parse(new TextDecoder().decode(body)); if (m.t === "flush") this._flush(); } catch {} }
        }
      }
    } catch {}
    this._closed();
  }
  _play(bytes) {  // (PCM 16-bit 24 kHz, queued one after another)
    const ctx = this.ctx, n = bytes.length >> 1; if (!n) return;
    const pcm = new Int16Array(bytes.buffer, bytes.byteOffset, n), ab = ctx.createBuffer(1, n, 24000), ch = ab.getChannelData(0);
    for (let i = 0; i < n; i++) ch[i] = pcm[i] / 32768;
    const s = ctx.createBufferSource(); s.buffer = ab; s.connect(this.out);
    const at = Math.max(ctx.currentTime + 0.04, this.head);
    s.start(at); this.head = at + ab.duration;
    this.sources.add(s); s.onended = () => this.sources.delete(s);
  }
  _flush() { for (const s of this.sources) { try { s.stop(); } catch {} } this.sources.clear(); this.head = 0; }
  _closed() {
    if (this.connectionState === "closed") return;
    this.connectionState = "closed"; this.dispatchEvent(new Event("connectionstatechange"));
  }
  close() {
    this._flush(); clearInterval(this.timer); this.abort.abort();
    try { this.src && this.src.disconnect(); this.node && this.node.disconnect(); } catch {}
    this.connectionState = "closed";
  }
}
class NativePC extends EventTarget {
  constructor(sid, relay = false) {
    super();
    this.connectionState = "new"; this.iceGatheringState = "complete"; this.localDescription = null; this.sid = sid; this.relay = relay;
    this.channel = Object.assign(new EventTarget(), { close() {} });
    APPCALL.pc = this;
  }
  addTrack() {}
  getSenders() { return []; }  // (the microphone is the app's: nothing to replace)
  createDataChannel() { return this.channel; }
  async createOffer() {
    const s = (typeof S !== "undefined" && S.sessions instanceof Map && S.sessions.get(this.sid)) || {};
    const r = await nativeReq("offer", { base: location.origin, token: typeof TOKEN !== "undefined" ? TOKEN : "", name: s.name || "Orbit", sid: this.sid, speaker: APPCALL.speaker,
                                         relay: this.relay, video: VOICE.video === "native", ...(await appChimes()) });
    return { type: "offer", sdp: r.sdp };
  }
  async setLocalDescription(d) { this.localDescription = d; }
  async setRemoteDescription(d) {
    await nativeReq("answer", { sdp: d.sdp, call: VOICE.call || "" });
    const me = this;  // (the media not connected 8 s on: said in page.log, the reason a call is silent)
    setTimeout(() => { if (APPCALL.pc === me && me.connectionState !== "connected")
      api("POST", "/api/log", { kind: "app call", what: "media not connected after 8 s", state: me.connectionState, call: VOICE.call || "" }).catch(() => {}); }, 8000);
  }
  close() { if (APPCALL.pc === this) { APPCALL.pc = null; nativeSay("close"); } }
  _state(s) { this.connectionState = s; this.dispatchEvent(new Event("connectionstatechange")); }
  _dc(data) { this.channel.dispatchEvent(new MessageEvent("message", { data })); }
}
/* The call's sounds for the app (it plays them itself, heard locked): the ones Settings → Voice → Sound chose, as WAV
   (base64), so what is tried there is what the phone plays; Off: none. */
async function appChimes() {
  const st = (typeof S !== "undefined" && S.settings) || {};
  if (st.live_chime === false) return { chimeOff: true };
  const name = CHIMES[st.live_chime_sound] ? st.live_chime_sound : CHIME_DEFAULT;
  const b64 = async kind => {
    const buf = new Uint8Array(await (await fetch(chimeUrl(kind, name))).arrayBuffer());
    let s = ""; for (let i = 0; i < buf.length; i += 8192) s += String.fromCharCode(...buf.subarray(i, i + 8192));
    return btoa(s);
  };
  try { return { chimeStart: await b64("start"), chimeEnd: await b64("end") }; } catch { return {}; }
}
function nativeMic() {  // (the stream startCall, mute, hang-up and a transfer use: its track's enabled and stop go to the app)
  const t = { kind: "audio", get readyState() { return m._live ? "live" : "ended"; },
              get enabled() { return !m._muted; }, set enabled(v) { m._muted = !v; if (m._live) nativeSay("mute", { on: !v }); },
              stop() { if (m._live) { m._live = false; nativeSay("end");
                api("POST", "/api/log", { kind: "app call", what: "the page hung up", call: VOICE.call || "", phase: VOICE.phase }).catch(() => {}); } },
              addEventListener() {} };
  const m = { _live: true, _muted: false, getAudioTracks: () => [t], getTracks: () => [t] };
  return (APPCALL.mic = m);
}
/* Start a call with session sid. Call it from the tap or click itself: what must happen inside the user's gesture
   (Safari: the AudioContext, and the microphone's request) happens before the first await. */
async function startCall(sid, opts = {}) {
  if (!sid || VOICE.starting) return;
  // (a transfer goes on with the microphone, AudioContext and audio element the tap gave: iOS asks a tap for those)
  const reuse = !!(opts.reuse && VOICE.mic && VOICE.mic.getAudioTracks().some(t => t.readyState === "live"));
  if (!reuse && voiceBusy()) { VOICE_UI.toast("A voice call is on already: one at a time (⌘⇧V hangs it up)"); return; }
  // Gemini: the audio through the server; the iOS app relays it itself (OrbitNative.relay: locked, in the background),
  // elsewhere the page does (RelayPC)
  const relay = voiceRelay(), appRelay = relay && nativeCall() && !!(window.OrbitNative && window.OrbitNative.relay);
  const native = (!relay || appRelay) && nativeCall();
  if (!native && (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || (!relay && !window.RTCPeerConnection))) { VOICE_UI.failed({ name: "NoWebRTC" }); return; }
  VOICE.starting = true; VOICE.sid = sid; VOICE.call = null; VOICE.caps.clear(); VOICE.typing = false; VOICE.muted = false;
  VOICE.chimed = false; VOICE.chime = undefined;  // (the call's answer says which sound, or false)
  if (!reuse && !native) {
    holdScreen(true);  // (in the tap: the screen stays on from here to the hang-up)
    chimeReady();
    try { METER.ctx = new AudioContext(); if (METER.ctx.state === "suspended") METER.ctx.resume().catch(() => {}); } catch { METER.ctx = null; }  // (made in the click: Safari lets it play)
    voiceAudio.play().catch(() => {});  // (an empty play in the gesture: the element may play the voice later, iOS)
  }
  setVoicePhase("connecting");
  let pc = null;
  try {
    if (!reuse && native) VOICE.mic = nativeMic();
    else if (!reuse) {
      VOICE.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      meterTap(VOICE.mic);
    } else for (const t of VOICE.mic.getAudioTracks()) t.enabled = true;
    VOICE_UI.render();
    pc = VOICE.pc = native ? new NativePC(sid, appRelay) : relay ? new RelayPC() : new RTCPeerConnection();
    pc.addEventListener("track", e => {
      voiceAudio.srcObject = e.streams && e.streams[0] ? e.streams[0] : new MediaStream([e.track]);
      meterTap(voiceAudio.srcObject);
      voiceAudio.play().catch(() => VOICE_UI.blocked());
    });
    pc.addEventListener("connectionstatechange", () => {
      if (VOICE.pc === pc && pc.connectionState === "failed") { VOICE_UI.toast("The voice connection failed"); hangUp(); }
      if (VOICE.pc === pc && pc instanceof RelayPC && pc.connectionState === "closed" && voiceLive()) { endMedia(); setVoicePhase("ended"); VOICE_UI.render(); }  // (the server ended it)
      if (VOICE.pc === pc) chimeIfReady();
    });
    for (const t of VOICE.mic.getAudioTracks()) pc.addTrack(t, VOICE.mic);
    // (the camera stays off until asked; the iOS app's call: the app's own slot, when this build of the app has one)
    VOICE.video = relay || !voiceVideoModel() ? null : native ? (window.OrbitNative && window.OrbitNative.video ? "native" : null) : videoSlot(pc);
    const dc = VOICE.dc = pc.createDataChannel("oai-events");  // before the offer (it receives only what the call allows)
    dc.addEventListener("message", e => { try { voiceChannelEvent(JSON.parse(e.data)); } catch {} });
    await pc.setLocalDescription(await pc.createOffer());
    await iceGathered(pc);
    const r = await api("POST", "/api/live/start", { sid, sdp: pc.localDescription.sdp, ...(opts.carry ? { carry: opts.carry } : {}) });
    if (VOICE.pc !== pc) { api("POST", "/api/live/stop", { call: r.call }).catch(() => {}); return; }  // hung up meanwhile
    VOICE.call = r.call; VOICE.chime = r.chime;
    await pc.setRemoteDescription({ type: "answer", sdp: r.sdp });
    if (VOICE.phase === "connecting") VOICE_UI.render();
  } catch (e) {
    const call = VOICE.call;
    endMedia();
    VOICE.call = null;
    if (call) api("POST", "/api/live/stop", { call }).catch(() => {});
    setVoicePhase("idle");
    if (e && e.status === 409 && e.data && e.data.busy) VOICE.away = { ...e.data.busy, phase: "listening" };  // (one began elsewhere)
    VOICE_UI.failed(e);
  } finally {
    VOICE.starting = false;
    syncAwake();  // (it failed: the screen sleeps again)
    VOICE_UI.render();
  }
}
/* A transfer (§13): the ended call's connection goes, the microphone stays, and a new call with the other session
   starts with the carry (the last call's latest turns go into its startup input). */
async function transferCall(tr) {
  VOICE.transferring = true;
  camOff();  // (the next call's connection has its own video slot: the camera starts again when asked)
  try { if (VOICE.dc) VOICE.dc.close(); } catch {}
  try { if (VOICE.pc) VOICE.pc.close(); } catch {}
  VOICE.dc = VOICE.pc = null; VOICE.call = null; voiceAudio.srcObject = null;
  VOICE_UI.toast(`Voice: transferring to ${tr.name || "another session"}…`);
  voiceFollow(tr.sid);
  try { await startCall(tr.sid, { reuse: true, carry: tr.carry }); } finally { VOICE.transferring = false; }
  if (!VOICE.call) { endMedia(); setVoicePhase("ended"); VOICE_UI.render(); }  // (the new call did not start)
}
/* Mute: the microphone's track sends silence (the call goes on; GPT Live hears nothing, and may rest in standby). */
const voiceLive = () => VOICE.phase !== "idle" && VOICE.phase !== "ended";
const voiceBusy = () => voiceLive() || voiceAway();  // (a call here, or anywhere else)
/* Hang up whichever call is on: this page's, or the one another page or device holds. */
function voiceStop() {
  if (voiceLive()) return hangUp();
  if (!voiceAway()) return;
  const call = VOICE.away.call;
  VOICE.away = { ...VOICE.away, phase: "ended" };
  VOICE_UI.render();
  api("POST", "/api/live/stop", { call }).catch(e => { if (e.status !== 404) VOICE_UI.toast("Hang-up: " + e.message); });
}
function voiceMute(on = !VOICE.muted) {
  if (!voiceLive()) return;
  VOICE.muted = !!on;
  if (VOICE.mic) for (const t of VOICE.mic.getAudioTracks()) t.enabled = !VOICE.muted;
  VOICE_UI.render();
}
/* Hang up: the microphone goes quiet at once; the server closes the call (session.close, then session.closed) and
   keeps its transcript as a note card; then the connection closes. */
async function hangUp() {
  const call = VOICE.call;
  if (nativeCall()) api("POST", "/api/log", { kind: "app call", what: "hangUp", call: call || "", phase: VOICE.phase, stack: (new Error().stack || "").slice(0, 600) }).catch(() => {});
  if (VOICE.mic) for (const t of VOICE.mic.getTracks()) t.enabled = false;
  setVoicePhase("ended");
  try { if (call) await api("POST", "/api/live/stop", { call }); }
  catch (e) { if (e.status !== 404) VOICE_UI.toast("Hang-up: " + e.message); }
  finally { endMedia(); VOICE_UI.render(); }
}
function endMedia() {
  camOff();
  if (VOICE.mic) for (const t of VOICE.mic.getTracks()) t.stop();
  try { if (VOICE.dc) VOICE.dc.close(); } catch {}
  try { if (VOICE.pc) VOICE.pc.close(); } catch {}
  voiceAudio.srcObject = null;
  VOICE.mic = VOICE.dc = VOICE.pc = null;
  meterStop();
  syncAwake();
}
/* ===================================================================== video (gpt-live-1.2)
   The camera or the screen, shown to GPT Live while the call goes on. The offer carries a video slot with no track
   (a sendonly transceiver, H.264 first: the Live API takes H.264); a tap puts the camera's track in it
   (replaceTrack: no new offer) and Stop takes it out. Billed $0.02 a minute more, only while something is shared.
   The server tells the call (POST /api/live/video), so the voice knows whether its view is live. A preview shows
   what is shared (on a phone a tap on it flips the camera). */
const voiceVideoModel = () => {
  const st = typeof S !== "undefined" && S.settings ? S.settings : {};
  return (st.live_provider || "openai") === "openai" && (st.live_model || "gpt-live-1.2") === "gpt-live-1.2";
};
function videoSlot(pc) {
  if (!pc.addTransceiver) return null;
  try {
    const tr = pc.addTransceiver("video", { direction: "sendonly" });
    try {  // H.264 first (the API's codec), the rest kept as the browser has them
      const caps = (window.RTCRtpSender && RTCRtpSender.getCapabilities && RTCRtpSender.getCapabilities("video")) || null;
      if (caps && tr.setCodecPreferences) {
        const h = caps.codecs.filter(c => /h264/i.test(c.mimeType));
        if (h.length) tr.setCodecPreferences([...h, ...caps.codecs.filter(c => !/h264/i.test(c.mimeType))]);
      }
    } catch {}
    return tr;
  } catch { return null; }
}
const voiceVideoCan = () => voiceLive() && !!VOICE.video && (VOICE.video === "native" || !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia));
const voiceScreenCan = () => voiceVideoCan() && !!navigator.mediaDevices.getDisplayMedia && !document.body.classList.contains("touch");
/* kind: "camera" | "screen" | false (stop). Call it from the tap itself (the camera's request needs the gesture). */
async function voiceCamera(kind = VOICE.cam ? false : "camera") {
  if (!kind) { camOff(true); return; }
  if (!voiceVideoCan()) { VOICE_UI.toast(VOICE.video ? "The camera needs a call on" : "Video needs a call with gpt-live-1.2 (Settings → Voice), started after choosing it"); return; }
  if (VOICE.video === "native") {  // (the iOS app's camera, its preview on top: a tap on it flips the camera)
    try { await nativeReq("camera", { on: true, front: VOICE.facing === "user" }); }
    catch (e) { VOICE_UI.toast(e && e.name === "NotAllowedError" ? "Orbit may not use the camera: allow it in Settings → Orbit" : "No camera: " + (e && e.message || e)); return; }
    const was = VOICE.cam;
    VOICE.cam = "native"; VOICE.camKind = "camera";
    if (!was) camTell(true, "camera");
    VOICE_UI.render();
    return;
  }
  let st;
  try {
    st = kind === "screen" ? await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: { ideal: 5 } }, audio: false })
      : await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: VOICE.facing, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 15 } } });
  } catch (e) {
    VOICE_UI.toast(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? `Orbit may not use the ${kind === "screen" ? "screen" : "camera"}: allow it in the system's privacy settings` : `No ${kind}: ${e && (e.message || e.name) || e}`);
    return;
  }
  const t = st.getVideoTracks()[0];
  if (!t || !voiceLive() || !VOICE.video) { st.getTracks().forEach(x => x.stop()); return; }
  try { await VOICE.video.sender.replaceTrack(t); }
  catch (e) { st.getTracks().forEach(x => x.stop()); VOICE_UI.toast("The video could not start: " + (e.message || e)); return; }
  const was = VOICE.cam;
  VOICE.cam = st; VOICE.camKind = kind;
  if (was) was.getTracks().forEach(x => x.stop());
  t.addEventListener("ended", () => { if (VOICE.cam === st) camOff(true); });  // (the system's own Stop sharing)
  camPreview();
  if (!was) camTell(true, kind);
  VOICE_UI.render();
}
/* A phone: the other camera (front ⇄ back), the call's video going on. */
function voiceFlip() {
  VOICE.facing = VOICE.facing === "user" ? "environment" : "user";
  if (!VOICE.cam || VOICE.camKind !== "camera") return;
  if (VOICE.cam === "native") { voiceCamera("camera"); return; }
  VOICE.cam.getTracks().forEach(x => x.stop());  // (iOS gives one camera at a time)
  voiceCamera("camera");
}
function camOff(tell = false, fromApp = false) {
  const st = VOICE.cam; if (!st) return;
  VOICE.cam = null; VOICE.camKind = "";
  if (CAMPRE.big) camFull(false, true);  // (the app's view goes with its camera)
  if (st === "native") {
    if (!fromApp) nativeSay("camera", { on: false });
    if (tell) camTell(false);
    VOICE_UI.render();
    return;
  }
  try { if (VOICE.video && VOICE.pc && VOICE.pc.connectionState !== "closed") VOICE.video.sender.replaceTrack(null).catch(() => {}); } catch {}
  st.getTracks().forEach(x => x.stop());
  camPreview();
  if (tell) camTell(false);
  VOICE_UI.render();
}
function camTell(on, kind = "") {
  if (VOICE.call) api("POST", "/api/live/video", { call: VOICE.call, on, kind }).catch(() => {});
}
/* What the voice sees, as a video call's self-view: a small window (top right at first) dragged anywhere, where it
   stays (kept, as a share of the screen); a tap, or its ⤢, makes it big, with the camera's flip on it (the call view's
   Flip too); a tap again, or ⤡, small again where it was. */
const CAMPRE = { pos: LS.get("camPos", null), big: false };
/* The phone's page: big is the whole screen (the video under the page, the page see-through but for the call's
   buttons over it, and a flip and a shrink at its top right); the app's own camera the same, its view under the page.
   The Mac and a tablet's desktop page: a big window. */
const CAM_FULL = location.pathname.startsWith("/m");
function camFull(on, fromApp = false) {
  CAMPRE.big = !!on;
  document.body.classList.toggle("camfull", CAMPRE.big);
  let c = document.getElementById("vcamctl");
  if (CAMPRE.big && !c) {
    c = document.createElement("div"); c.id = "vcamctl";
    c.innerHTML = `<button type="button" class="vcflip" aria-label="The other camera">${I("flip", 20)}</button>` +
      `<button type="button" class="vcsize" aria-label="Back to the small window">${I("shrink", 18)}</button>`;
    document.body.appendChild(c);
    c.querySelector(".vcflip").addEventListener("click", () => voiceFlip());
    c.querySelector(".vcsize").addEventListener("click", () => camFull(false));
  }
  if (c) { c.hidden = !CAMPRE.big; c.querySelector(".vcflip").hidden = VOICE.camKind !== "camera"; }
  if (VOICE.cam === "native") { if (!fromApp) nativeSay("cameraView", { big: CAMPRE.big }); }
  else camPreview();
  VOICE_UI.render();
}
function camPreview() {
  let w = document.getElementById("vcampre");
  if (!VOICE.cam || VOICE.cam === "native") {
    if (w) { const v = w.querySelector("video"); v.srcObject = null; w.remove(); }
    if (!VOICE.cam && CAMPRE.big) { CAMPRE.big = false; document.body.classList.remove("camfull"); const c = document.getElementById("vcamctl"); if (c) c.hidden = true; }
    return;
  }
  if (!w) {
    w = document.createElement("div");
    w.id = "vcampre"; w.title = "What the voice sees: tap to enlarge, drag to move it";
    w.innerHTML = `<video muted autoplay playsinline></video>` +
      `<button type="button" class="vcb2 vcflip" aria-label="The other camera">${I("flip", 18)}</button>` +
      `<button type="button" class="vcb2 vcsize" aria-label="Enlarge"></button>`;
    document.body.appendChild(w);
    w.querySelector(".vcflip").addEventListener("click", e => { e.stopPropagation(); voiceFlip(); });
    w.querySelector(".vcsize").addEventListener("click", e => { e.stopPropagation(); if (CAM_FULL) camFull(!CAMPRE.big); else { CAMPRE.big = !CAMPRE.big; camPreview(); } });
    let drag = null;
    w.addEventListener("pointerdown", e => {
      if (e.target.closest(".vcb2")) return;
      const r = w.getBoundingClientRect();
      drag = { x: e.clientX, y: e.clientY, l: r.left, t: r.top, moved: false };
      w.setPointerCapture(e.pointerId);
    });
    w.addEventListener("pointermove", e => {
      if (!drag || CAMPRE.big) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 6) return;
      drag.moved = true;
      w.classList.add("dragging");
      camPlace(w, drag.l + dx, drag.t + dy);
    });
    const up = () => {
      const d = drag; drag = null;
      if (!d) return;
      w.classList.remove("dragging");
      if (!d.moved) { if (CAM_FULL) camFull(!CAMPRE.big); else { CAMPRE.big = !CAMPRE.big; camPreview(); } return; }  // (a tap)
      const r = w.getBoundingClientRect();
      CAMPRE.pos = { x: r.left / innerWidth, y: r.top / innerHeight };
      LS.set("camPos", CAMPRE.pos);
    };
    w.addEventListener("pointerup", up);
    w.addEventListener("pointercancel", () => { drag = null; w.classList.remove("dragging"); });
    addEventListener("resize", () => { if (document.getElementById("vcampre")) camPreview(); });
  }
  const v = w.querySelector("video");
  w.classList.toggle("big", CAMPRE.big && !CAM_FULL);
  w.classList.toggle("full", CAMPRE.big && CAM_FULL);
  if (CAMPRE.big) w.style.left = w.style.top = w.style.right = w.style.bottom = "";
  else if (CAMPRE.pos) camPlace(w, CAMPRE.pos.x * innerWidth, CAMPRE.pos.y * innerHeight);
  else w.style.left = w.style.top = "";  // (top right: the stylesheet's)
  w.querySelector(".vcflip").hidden = !(CAMPRE.big && !CAM_FULL && VOICE.camKind === "camera");
  w.querySelector(".vcsize").hidden = CAMPRE.big && CAM_FULL;  // (full: the page's own buttons, #vcamctl)
  const sz = w.querySelector(".vcsize");
  sz.innerHTML = I(CAMPRE.big ? "shrink" : "expand", 16);
  sz.setAttribute("aria-label", CAMPRE.big ? "Back to the small window" : "Enlarge");
  v.classList.toggle("mirror", VOICE.camKind === "camera" && VOICE.facing === "user");
  if (v.srcObject !== VOICE.cam) v.srcObject = VOICE.cam;
  v.play().catch(() => {});
}
function camPlace(w, x, y) {  // (within the screen, a margin kept)
  const m = 8, ww = w.offsetWidth, hh = w.offsetHeight;
  w.style.left = Math.max(m, Math.min(innerWidth - ww - m, x)) + "px";
  w.style.top = Math.max(m, Math.min(innerHeight - hh - m, y)) + "px";
  w.style.right = w.style.bottom = "auto";
}
/* The page closing hangs up (the request outlives the page). */
addEventListener("pagehide", () => { if (VOICE.call && VOICE.phase !== "ended" && !nativeCall()) api("POST", "/api/live/stop", { call: VOICE.call }, { keepalive: true }).catch(() => {}); });
if (nativeCall()) addEventListener("load", () => setTimeout(() => nativeSay("ready"), 300));  // (the app: a call it started before this page ran is taken over)
