"use strict";
/* ===================================================================== sheets: the ⋯ menu, New session, Settings
   iOS's own forms for the desktop's menu and dialogs: an action sheet (rows over a Cancel) and a page sheet that
   rises from the foot (Cancel · title · the one action). Content carries the colour; the chrome is hairlines. */
function closeSheets() { $$(".sheet-wrap").forEach(w => { w.classList.remove("show"); setTimeout(() => w.remove(), 260); }); }
function sheetWrap(html, cls) {
  closeSheets();
  const w = document.createElement("div");
  w.className = "sheet-wrap " + cls;
  w.innerHTML = `<div class="backdrop" data-dismiss></div>${html}`;
  document.body.appendChild(w);
  requestAnimationFrame(() => requestAnimationFrame(() => w.classList.add("show")));
  w.addEventListener("click", e => { if (e.target.closest("[data-dismiss]")) closeSheets(); });
  return w;
}
function actionSheet(title, items) {
  const w = sheetWrap(`<div class="asheet"><div class="agroup">${title ? `<div class="atitle">${esc(title)}</div>` : ""}` +
    items.map((it, i) => `<button class="arow${it.danger ? " danger" : ""}${it.sub ? " two" : ""}${it.on ? " on" : ""}" data-ai="${i}"${it.disabled ? " disabled" : ""}>${it.icon ? I(it.icon, 18) : ""}` +
      (it.sub ? `<span class="atx"><span>${esc(it.label)}</span><span class="asub">${esc(it.sub)}</span></span>` : `<span>${esc(it.label)}</span>`) +
      `${it.on !== undefined ? `<span class="acheck">${it.on ? I("check", 18) : ""}</span>` : ""}</button>`).join("") +
    `</div><button class="arow cancel" data-dismiss>Cancel</button></div>`, "as");
  w.addEventListener("click", e => {
    const b = e.target.closest("[data-ai]"); if (!b || b.disabled) return;
    closeSheets(); items[+b.dataset.ai].run();
  });
}
function pageSheet({ title, ok, body, onOk }) {
  const w = sheetWrap(`<div class="psheet" role="dialog" aria-label="${esc(title)}"><div class="phead">` +
    (ok ? `<button class="tbtn" data-dismiss>Cancel</button>` : `<span class="tbtn ghost" aria-hidden="true"></span>`) + `<div class="ptitle">${esc(title)}</div>` +
    `<button class="tbtn strong"${ok ? " data-ok" : " data-dismiss"}>${esc(ok || "Done")}</button></div>` +
    `<div class="pbody">${body}</div></div>`, "ps");
  if (onOk) w.querySelector("[data-ok]").addEventListener("click", () => onOk(w));
  return w;
}
const chipsHtml = (name, opts, value) => `<div class="chips" data-chips="${name}">` + opts.map(o =>
  `<button class="chip${o.value === value ? " on" : ""}" data-v="${esc(o.value)}">${o.icon || ""}<span>${esc(o.label)}</span></button>`).join("") + `</div>`;
function chipsValue(w, name) { const b = w.querySelector(`[data-chips="${name}"] .chip.on`); return b ? b.dataset.v : ""; }
function bindChips(w, onChange) {
  w.addEventListener("click", e => {
    const c = e.target.closest(".chip"); if (!c) return;
    const box = c.closest("[data-chips]");
    box.querySelectorAll(".chip").forEach(x => x.classList.toggle("on", x === c));
    if (onChange) onChange(box.dataset.chips, c.dataset.v);
  });
}

/* ===================================================================== New session: folder, agent, group, the first request */
/* What a bot is, under Kind (the Mac's: web/src/core.js BOT_NOTE, the same words) */
const BOT_NOTE = "A long-lived bot: Orbit keeps its memory in this folder (MEMORY.md, HANDOFF.md; made if absent), hands it over after a restart or a compaction, and has it save what it learns. Its role and style: the folder's AGENTS.md (or CLAUDE.md), yours to write.";
const MODE_SHORT = { default: "default", acceptEdits: "accept edits", auto: "auto", plan: "plan", bypassPermissions: "bypass" };
/* The modes a harness maps (Claude Code has auto; Codex, agy, OpenCode do not). */
const modesForM = id => { const h = (S.harnesses || []).find(x => x.id === id); return Object.keys(MODE_SHORT).filter(m => !h || !h.modes || h.modes.includes(m)); };
const modeChipsHtml = (harness, mode) => chipsHtml("mode", modesForM(harness).map(value => ({ value, label: MODE_SHORT[value],
  icon: value === "bypassPermissions" ? `<span class="zap">${I("zap", 14)}</span>` : "" })), modesForM(harness).includes(mode) ? mode : "default");
/* Fork to… (preset {fork: sid}): the same sheet, started from the session forked (its machine, folder, agent, group,
   mode); the server makes it (orbit/desk/forkto.py): the same machine and folder continue the conversation (another
   agent: a hand-over), another machine or folder a hand-over there. */
async function newSession(preset = {}) {  // preset: {fork: sid} (Fork to…) | {like: sid} (New session like this) | {group, machine, cwd} (a group's or a folder's New session here)
  const src = preset && preset.fork ? S.sessions.get(preset.fork) : null;
  const base = src || (preset.like ? S.sessions.get(preset.like) : null);  // (its settings start the sheet: its machine, folder, agent, model, effort, mode, group)
  try { const d = await api("GET", "/api/harnesses"); if (d.harnesses && d.harnesses.length) S.harnesses = d.harnesses; } catch (e) { if (e instanceof NotPaired) return; }
  const last = LS.get("lastNew", { cwd: "~/", harness: "claude", mode: "acceptEdits", cwdOn: {} });
  const ups = (S.machines || []).filter(m => m.ok);
  let machine = base && base.remote && ups.some(m => m.name === base.remote) ? base.remote : !base && preset.machine && ups.some(m => m.name === preset.machine) ? preset.machine : "";
  const homeTilde = p => p.replace(/^\/(?:private\/)?(?:home\/[^/]+|Users\/[^/]+|root)(?=\/|$)/, "~");
  const onIt = (s, m) => !s.fleet && (m ? s.remote === m : !s.remote);
  const folderOf = s => homeTilde(s.remote ? s.cwd.replace(/^\/@[^/]+/, "") : s.cwd);
  const lastOn = m => m ? ((last.cwdOn || {})[m] || "") : (last.cwd || "");
  const recent = m => [...new Set([lastOn(m), ...[...S.sessions.values()].filter(x => onIt(x, m)).map(folderOf)].filter(Boolean))].slice(0, 8);
  const harnessOpts = m => (S.harnesses.length ? S.harnesses : [{ id: "claude", label: "Claude Code" }]).filter(h => !m || !h.local_only)
    .map(h => ({ value: h.id, label: h.label, icon: harnessIcon(h.id, 16) }));
  const firstHarness = m => { const o = harnessOpts(m); return (o.find(x => x.value === (base ? base.harness : last.harness)) || o[0]).value; };
  // Groups: the chosen machine's (a session is in a group of its own machine), the last one used there first
  const groupsOn = m => S.groups.filter(g => (g.remote || "") === m);
  const groupFor = m => (groupsOn(m).find(g => g.id === (base ? base.group : preset.group || last.group)) || groupsOn(m).find(g => g.id === last.group) || groupsOn(m)[0] || {}).id || "";
  // Model (a list: the harness's models, its own default first) and effort (its levels), as the Mac's dialog
  const hOf = id => (S.harnesses || []).find(x => x.id === id) || {};
  const modelSel = (h, v) => { const ms = hOf(h).models || [], dflt = hOf(h).default_seen ? `Default · ${hOf(h).default_seen} (last run)` : "Default (the agent's own setting)";
    return `<select id="nf-model" class="tinput">${[{ value: "", label: dflt }, ...ms].map(o => `<option value="${esc(o.value)}"${o.value === v ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`; };
  const effortChips = (h, v) => { const es = hOf(h).efforts || [];
    return es.length ? chipsHtml("effort", [{ value: "", label: "default" }, ...es.map(e => ({ value: e, label: e }))], es.includes(v) ? v : "") : `<div class="opt">This agent has no effort setting.</div>`; };
  const startModel = h => base ? (h === base.harness ? base.model || "" : "") : (h === last.harness ? last.model || "" : "");
  const startEffort = h => base ? (h === base.harness ? base.effort || "" : "") : (h === last.harness ? last.effort || "" : "");
  const groupChips = m => groupsOn(m).length ? chipsHtml("group", groupsOn(m).map(g => ({ value: g.id, label: groupPath(g.id) })), groupFor(m))
    : `<div class="opt">No groups there yet: its first group is made for it.</div>`;
  const w = pageSheet({
    title: src ? `Fork “${sessionTitle(src)}” to…` : base ? `New session like “${sessionTitle(base)}”` : "New session", ok: src ? "Fork" : "Start",
    body: (src ? `<div class="opt fnote">Same machine and folder: it continues the conversation (another agent: a hand-over). Another machine or folder: a hand-over there: its latest turns go with it, it reads them, checks the working tree, reports and waits.</div>` : "") +
      // A bot: the folder's long-lived main session, its memory in the folder (MEMORY.md, HANDOFF.md: orbit/desk/bots.py)
      (src ? "" : `<div class="field"><div class="flabel">Kind</div>${chipsHtml("kind", [{ value: "session", label: "Session" }, { value: "bot", label: "Bot" }], "session")}` +
        `<div class="fnote" id="nf-kindnote" hidden>${esc(BOT_NOTE)}</div></div>`) +
      (ups.length ? `<div class="field"><div class="flabel">Machine</div>${chipsHtml("machine", [{ value: "", label: machineLabel("") }, ...ups.map(m => ({ value: m.name, label: machineLabel(m.name) }))], machine)}</div>` : "") +
      `<div class="field"><div class="flabel">Name <span class="opt">optional</span></div><input id="nf-name" class="tinput" autocapitalize="sentences" enterkeyhint="next" placeholder="From the folder (or rename it later)" value="${src ? esc(`${src.name} (fork)`) : ""}"></div>` +
      `<div class="field"><div class="flabel">Folder</div><input id="nf-cwd" class="tinput" autocapitalize="off" autocorrect="off" spellcheck="false" enterkeyhint="next" value="${esc(base ? folderOf(base) : preset.cwd || lastOn(machine))}">` +
      `<div class="sugg" id="nf-sugg"></div></div>` +
      `<div class="field"><div class="flabel">Agent</div><div id="nf-h">${chipsHtml("harness", harnessOpts(machine), firstHarness(machine))}</div></div>` +
      `<div class="field"><div class="flabel">Model</div><div id="nf-model-box">${modelSel(firstHarness(machine), startModel(firstHarness(machine)))}</div></div>` +
      `<div class="field"><div class="flabel">Effort</div><div id="nf-effort">${effortChips(firstHarness(machine), startEffort(firstHarness(machine)))}</div></div>` +
      `<div class="field"><div class="flabel">Group</div><div id="nf-g">${groupChips(machine)}</div></div>` +
      `<div class="field"><div class="flabel">Mode</div><div id="nf-mode">${modeChipsHtml(firstHarness(machine), (base ? base.mode : last.mode) || "acceptEdits")}</div></div>` +
      (src ? "" : `<div class="field"><div class="flabel">First request <span class="opt">optional</span></div><textarea id="nf-text" class="tinput area" rows="3" placeholder="What should the agent do?"></textarea></div>`) +
      `<div class="ferr" id="nf-err"></div>`,
    onOk: async w => {
      const cwd = $("#nf-cwd", w).value.trim(), text = src ? "" : $("#nf-text", w).value;
      if (!cwd) { $("#nf-err", w).textContent = "Pick a folder."; return; }
      const name = $("#nf-name", w).value.trim();
      const body = { cwd, ...(name ? { name } : {}), harness: chipsValue(w, "harness"), ...(chipsValue(w, "group") ? { group: chipsValue(w, "group") } : {}), mode: chipsValue(w, "mode") || "acceptEdits", ...(machine ? { machine } : {}),
        model: $("#nf-model", w).value, effort: chipsValue(w, "effort"), ...(chipsValue(w, "kind") === "bot" ? { bot: true } : {}) };
      const okb = w.querySelector("[data-ok]"); okb.disabled = true; $("#nf-err", w).textContent = "";
      let s;
      if (src) okb.textContent = "Forking…";
      try { s = await api("POST", src ? `/api/sessions/${encodeURIComponent(src.id)}/fork` : "/api/sessions", src ? { ...body, machine } : body); }
      catch (e) { okb.disabled = false; okb.textContent = src ? "Fork" : "Start"; if (!(e instanceof NotPaired)) $("#nf-err", w).textContent = e.message; return; }
      if (src) {  // (its cards load as it opens: its first request, a hand-over, is there already)
        S.sessions.set(s.id, s); closeSheets(); openSession(s.id);
        toast(s.fork_across || s.fork_harness ? `Forked → “${s.name}”${machine ? " on " + machineLabel(machine) : ""}: a hand-over (it reads the turns, checks the working tree, reports and waits)`
                                              : `Forked → “${s.name}”: it continues this conversation`);
        return;
      }
      LS.set("lastNew", { cwd: machine ? last.cwd : cwd, cwdOn: { ...(last.cwdOn || {}), ...(machine ? { [machine]: cwd } : {}) }, harness: body.harness, mode: body.mode, model: body.model, effort: body.effort, group: body.group || last.group });
      S.sessions.set(s.id, s); S.cards.set(s.id, []);
      if (S.seen) { S.seen[s.id] = 0; LS.set("seen", S.seen); }
      closeSheets();
      openSession(s.id);
      if (text.trim()) sendText(s.id, text).catch(() => { $("#input").value = text; autosize(); saveDraft(); renderComposer(); });
    },
  });
  const inp = $("#nf-cwd", w), sugg = $("#nf-sugg", w);
  let seq = 0;
  const showSugg = async () => {
    const q = inp.value, my = ++seq;
    let rows;
    if (document.activeElement !== inp) { sugg.innerHTML = ""; return; }
    try {
      const d = await api("GET", (machine ? `/api/remote/${machine}` : "") + "/api/complete-dir?q=" + encodeURIComponent(q || "~/"));
      rows = d.dirs || [];
    } catch { rows = []; }
    if (my !== seq) return;
    const rec = recent(machine).filter(p => !q || p.toLowerCase().includes(q.toLowerCase().replace(/\/$/, "")) && p !== q);
    const all = [...rec.map(p => ({ p, recent: true })), ...rows.filter(p => !rec.includes(p)).map(p => ({ p }))].slice(0, 12);
    sugg.innerHTML = all.map(x => `<button class="srow1" data-p="${esc(x.p)}">${I("folder", 16)}<span class="p">\u200e${esc(x.p)}\u200e</span>${x.recent ? `<span class="tag">recent</span>` : ""}</button>`).join("");
  };
  inp.addEventListener("input", showSugg);
  inp.addEventListener("focus", showSugg);
  inp.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== inp) sugg.innerHTML = ""; }, 150));
  sugg.addEventListener("pointerdown", e => e.preventDefault());  // (the field keeps the keyboard)
  sugg.addEventListener("click", e => { const b = e.target.closest("[data-p]"); if (!b) return; inp.value = b.dataset.p; inp.focus(); showSugg(); });
  const modesNow = () => { $("#nf-mode", w).innerHTML = modeChipsHtml(chipsValue(w, "harness"), chipsValue(w, "mode")); };  // (that agent's modes; the chosen one kept when it has it)
  const modelsNow = () => { const h = chipsValue(w, "harness");
    $("#nf-model-box", w).innerHTML = modelSel(h, startModel(h)); $("#nf-effort", w).innerHTML = effortChips(h, startEffort(h)); };
  bindChips(w, (name, v) => {
    if (name === "kind") { $("#nf-kindnote", w).hidden = v !== "bot"; return; }
    if (name === "harness") { modesNow(); modelsNow(); return; }
    if (name !== "machine") return;
    machine = v; inp.value = lastOn(v) || "~/";
    $("#nf-h", w).innerHTML = chipsHtml("harness", harnessOpts(v), firstHarness(v));
    $("#nf-g", w).innerHTML = groupChips(v);
    modesNow(); modelsNow();
  });
}
$("#newbtn").addEventListener("click", () => newSession());

/* ===================================================================== Settings: this server, the others, Desktop layout */
function serverName() {
  const h = location.hostname;
  return !h || /^[\d.]+$/.test(h) || h.includes(":") || h === "localhost" ? "This Mac" : h.split(".")[0];
}
async function settingsSheet() {
  const w = pageSheet({
    title: "Settings",
    body: `<div class="sec">This server</div><div class="list">` +
      `<div class="lrow"><span class="ic">${I("server", 18)}</span><span class="tx"><span class="t1">${esc(serverName())}</span><span class="t2">${esc(location.origin)}</span></span>` +
      `<span class="state ${S.online ? "ok" : "off"}">${S.online ? "connected" : "reconnecting"}</span></div>` +
      (canChangeServer() ? `<button class="lrow tap" data-chserver><span class="ic">${I("server", 18)}</span><span class="tx"><span class="t1">Change server…</span>` +
        `<span class="t2">Another one, or this one at a new address</span></span><span class="go">${I("chev", 14)}</span></button>` : "") + `</div>` +
      `<div class="sec">Other machines</div><div class="list" id="st-machines"><div class="lrow"><span class="tx"><span class="t2">Loading…</span></span></div></div>` +
      `<div class="note">Their sessions and groups come through this server, a section each in Groups. Tap one to turn it off or remove it.</div>` +
      `<div class="sec">Voice calls</div><div class="list" id="st-voice"></div>` +
      `<div class="sec" id="st-lmodel-h">GPT Live version</div><div class="list" id="st-lmodel"></div>` +
      `<div class="sec" id="st-eager-h">Answers when you pause</div><div class="list" id="st-eager"></div>` +
      `<div class="note">For every device (the Mac too); the next call uses it. Gemini Live: the Mac holds the call and this phone's audio goes through it (no lock-screen call); its key is the Mac's (Settings → Voice).</div>` +
      `<div class="sec">Layout</div><div class="list"><button class="lrow tap" id="st-desktop"><span class="ic">${I("monitor", 18)}</span>` +
      `<span class="tx"><span class="t1">Desktop layout</span><span class="t2">The Mac's page on this phone; open /m/ to come back</span></span><span class="go">${I("chev", 14)}</span></button></div>` +
      `<div class="sec">About</div><div class="list"><div class="lrow"><span class="ic">${I("info", 18)}</span><span class="tx"><span class="t1">Orbit for iPhone ${esc(M_VERSION)}</span><span class="t2" id="st-ver">Server …</span></span></div></div>`,
  });
  $("#st-desktop", w).addEventListener("click", () => { try { localStorage.setItem("orbit.forceDesktop", "1"); } catch {} location.href = "/"; });
  api("GET", "/api/version").then(v => { $("#st-ver", w).textContent = `Server ${v.version} · API ${v.api}`; }).catch(() => { $("#st-ver", w).textContent = "Server unreachable"; });
  drawMachines(w);
  drawVoiceProvider(w);
}
/* Settings → Voice calls: whose voice model (live_provider, the server's setting: GPT Live · Gemini Live). */
const VOICE_PROVIDERS = [["openai", "GPT Live", "OpenAI · the app holds the call (lock screen, Action button)"],
                         ["gemini", "Gemini Live", "Google gemini-4-live · through the Mac"]];
/* GPT Live's version (live_model), under GPT Live when it is the one: the server's list (/api/live/options). */
const LIVE_MODELS = [["gpt-live-1.2", "Newest · sees video: Video in a call shows it the camera ($0.02 a minute more)"],
                     ["gpt-live-1.1", "Audio only"], ["gpt-live-1", "The first"]];
const LIVE_EAGER = [["low", "Patient", "Waits longer when you pause: room to think mid-sentence"],
                    ["medium", "Normal", "The default"], ["high", "Quick", "Answers as soon as you pause"]];
function drawVoiceProvider(w) {
  const box = $("#st-voice", w); if (!box) return;
  const cur = (S.settings && S.settings.live_provider) || "openai";
  const model = (S.settings && S.settings.live_model) || LIVE_MODELS[0][0];
  box.innerHTML = VOICE_PROVIDERS.map(([v, t1, t2]) => `<button class="lrow tap" data-prov="${v}"><span class="ic">${I("mic", 18)}</span>` +
    `<span class="tx"><span class="t1">${t1}</span><span class="t2">${t2}</span></span>` +
    `<span class="state ${cur === v ? "ok" : "dim"}">${cur === v ? I("check", 16) : ""}</span></button>`).join("");
  const mbox = $("#st-lmodel", w), mh = $("#st-lmodel-h", w);
  if (mbox) {
    mbox.hidden = mh.hidden = cur !== "openai";
    mbox.innerHTML = LIVE_MODELS.map(([m, about]) =>
      `<button class="lrow tap" data-lmodel="${m}"><span class="ic">${I("mic", 18)}</span><span class="tx"><span class="t1">${m}</span><span class="t2">${esc(about)}</span></span>` +
      `<span class="state ${model === m ? "ok" : "dim"}">${model === m ? I("check", 16) : ""}</span></button>`).join("");
    mbox.onclick = async e => {
      const lm = e.target.closest("[data-lmodel]");
      if (!lm || lm.dataset.lmodel === model) return;
      try { S.settings = await api("POST", "/api/settings", { live_model: lm.dataset.lmodel }); drawVoiceProvider(w); toast(`GPT Live: ${lm.dataset.lmodel} from the next call`); }
      catch (err) { if (!(err instanceof NotPaired)) toast(err.message); }
    };
  }
  const ebox = $("#st-eager", w), eh = $("#st-eager-h", w);
  if (ebox) {  // (speech_eagerness: how soon GPT Live takes its turn when the user pauses)
    const eg = (S.settings && S.settings.live_eagerness) || "medium";
    ebox.hidden = eh.hidden = cur !== "openai";
    ebox.innerHTML = LIVE_EAGER.map(([v, t1, t2]) => `<button class="lrow tap" data-eager="${v}"><span class="ic">${I("clock", 18)}</span>` +
      `<span class="tx"><span class="t1">${t1}</span><span class="t2">${t2}</span></span>` +
      `<span class="state ${eg === v ? "ok" : "dim"}">${eg === v ? I("check", 16) : ""}</span></button>`).join("");
    ebox.onclick = async e => {
      const r = e.target.closest("[data-eager]");
      if (!r || r.dataset.eager === eg) return;
      try { S.settings = await api("POST", "/api/settings", { live_eagerness: r.dataset.eager }); drawVoiceProvider(w); toast(`From the next call: ${r.querySelector(".t1").textContent}`); }
      catch (err) { if (!(err instanceof NotPaired)) toast(err.message); }
    };
  }
  box.onclick = async e => {
    const b = e.target.closest("[data-prov]"); if (!b || b.dataset.prov === cur) return;
    try { S.settings = await api("POST", "/api/settings", { live_provider: b.dataset.prov }); drawVoiceProvider(w); toast(`Voice calls: ${b.querySelector(".t1").textContent}`); }
    catch (err) { if (!(err instanceof NotPaired)) toast(err.message); }
  };
}
/* Settings → Other machines: each one this server reaches (its name, its address, whether it answers; a tap: turn it
   off or on, remove it), then Add a machine (its code scanned, or its URL). The same list as the Mac's Settings →
   Machines: one server's, whichever screen changes it. */
async function drawMachines(w) {
  let rs = null;
  try { rs = (await api("GET", "/api/remotes")).remotes; } catch {}
  const list = rs || (S.machines || []).map(m => ({ name: m.name, label: m.label, ok: m.ok, error: m.error }));
  const box = $("#st-machines", w); if (!box) return;
  const state = m => m.enabled === false ? ["off dim", "turned off"] : m.ok ? ["ok", "reachable"] : [m.error === "connecting" ? "dim" : "off", m.error === "connecting" ? "connecting" : "unreachable"];
  box.innerHTML = list.map(m => `<button class="lrow tap" data-mach="${esc(m.name)}"><span class="ic">${I("server", 18)}</span><span class="tx"><span class="t1">${esc(m.label || machineLabel(m.name))}</span>` +
    `<span class="t2">${esc(m.url || "")}${m.sessions ? `${m.url ? " · " : ""}${m.sessions.length} session${m.sessions.length === 1 ? "" : "s"}` : ""}</span></span>` +
    `<span class="state ${state(m)[0]}">${esc(state(m)[1])}</span></button>`).join("") +
    `<button class="lrow tap" data-addmach><span class="ic">${I("plus", 18)}</span><span class="tx"><span class="t1">Add a machine</span>` +
    `<span class="t2">Scan its code: on that Mac, Settings → Machines → Add to another Orbit…</span></span><span class="go">${I("chev", 14)}</span></button>`;
  box.onclick = e => {
    if (e.target.closest("[data-addmach]")) { addMachineSheet(settingsSheet); return; }  // (one sheet at a time: Settings again after)
    const r = e.target.closest("[data-mach]"); if (!r) return;
    const m = list.find(x => x.name === r.dataset.mach); if (!m) return;
    const label = m.label || machineLabel(m.name), off = m.enabled === false;
    const act = async (path, body) => {
      try { await api("POST", `/api/remotes/${encodeURIComponent(m.name)}/${path}`, body); } catch (err) { if (!(err instanceof NotPaired)) toast(err.message); }
      settingsSheet();  // (the action sheet took Settings' place: back to it, the list as it is now)
    };
    actionSheet(label, [
      { label: off ? "Turn on" : "Turn off", sub: off ? "Reach it again: its sessions and groups come back" : "Kept here (its address, its token), not reached", icon: "zap",
        run: () => act("update", { enabled: off }) },
      { label: "Remove", sub: "Its address and token are forgotten here", icon: "x", danger: true,
        run: () => { if (confirm(`Remove ${label}? Its sessions stay on it; this server stops reaching it.`)) act("delete", {}); } },
    ]);
  };
}
/* Add a machine: the code its Mac shows (Settings → Machines → Add to another Orbit…: its URL, its token, its name),
   scanned with this phone's camera (jsQR: iOS has no BarcodeDetector), or its URL pasted. This server adds it, as the
   Mac's Settings → Machines → Add does. */
function addMachineSheet(done) {
  let named = false, cam = null;
  const w = pageSheet({
    title: "Add a machine", ok: "Add",
    body: `<button class="lrow tap scanbtn" id="am-scan"><span class="ic">${I("scan", 20)}</span><span class="tx"><span class="t1">Scan its code</span>` +
      `<span class="t2">On that Mac: Settings → Machines → Add to another Orbit…</span></span></button>` +
      `<div class="scanbox" id="am-box" hidden><video id="am-v" playsinline muted autoplay></video><span class="scanframe"></span></div>` +
      `<div class="field"><div class="flabel">URL</div><input id="am-url" class="tinput" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="https://gpu-box.tailnet.ts.net:8443/?token=…"></div>` +
      `<div class="field"><div class="flabel">Name</div><input id="am-name" class="tinput" autocapitalize="words" placeholder="As it shows in Groups"></div>` +
      `<div class="ferr" id="am-err"></div>`,
    onOk: async w => {
      const url = $("#am-url", w).value.trim(), name = $("#am-name", w).value.trim(), err = $("#am-err", w);
      if (!/^https?:\/\/[^/?#\s]+/.test(url) || !/[?&]token=[^&\s]+/.test(url)) { err.textContent = "Scan its code, or a URL with its ?token=."; return; }
      if (!name) { err.textContent = "Give it a name."; return; }
      const okb = w.querySelector("[data-ok]"); okb.disabled = true; err.textContent = "Reaching it…";
      try { await api("POST", "/api/remotes", { url, name }); }
      catch (e) { okb.disabled = false; err.textContent = e instanceof NotPaired ? "" : e.message; return; }
      stopCam(); toast(`${name} added`); if (done) done(); else closeSheets();
    },
  });
  const urlIn = $("#am-url", w), nameIn = $("#am-name", w);
  const offered = u => { try { const x = new URL(u); return (x.searchParams.get("name") || "").trim() || (/^[\d.]+$|:/.test(x.hostname) ? "" : x.hostname.split(".")[0]); } catch { return ""; } };
  const fill = u => { urlIn.value = u; if (!named) nameIn.value = offered(u).slice(0, 60); $("#am-err", w).textContent = ""; };
  urlIn.addEventListener("input", () => fill(urlIn.value.trim()));
  nameIn.addEventListener("input", () => { named = !!nameIn.value.trim(); });
  const stopCam = () => { if (cam) { cam.getTracks().forEach(t => t.stop()); cam = null; } $("#am-box", w).hidden = true; };
  new MutationObserver((_, o) => { if (!w.isConnected) { stopCam(); o.disconnect(); } }).observe(document.body, { childList: true, subtree: true });  // (closed: the camera off)
  $("#am-scan", w).addEventListener("click", async () => {
    if (cam) { stopCam(); return; }
    const err = $("#am-err", w);
    try {
      if (!window.jsQR) await new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/vendor/jsQR.js"; s.onload = ok; s.onerror = () => no(new Error("The scanner did not load")); document.head.appendChild(s); });
      cam = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    } catch (e) { err.textContent = e && e.name === "NotAllowedError" ? "The camera was refused: allow it for this site, or paste the URL." : (e && e.message) || "No camera"; return; }
    const v = $("#am-v", w), box = $("#am-box", w), cv = document.createElement("canvas"), cx = cv.getContext("2d", { willReadFrequently: true });
    box.hidden = false; err.textContent = ""; v.srcObject = cam; v.play().catch(() => {});
    const look = () => {
      if (!cam) return;
      if (v.readyState >= 2 && v.videoWidth) {
        const k = Math.min(1, 640 / v.videoWidth);  // (a smaller frame: faster, and a code fills the frame anyway)
        cv.width = Math.round(v.videoWidth * k); cv.height = Math.round(v.videoHeight * k);
        cx.drawImage(v, 0, 0, cv.width, cv.height);
        const hit = jsQR(cx.getImageData(0, 0, cv.width, cv.height).data, cv.width, cv.height, { inversionAttempts: "dontInvert" });
        if (hit && /^https?:\/\/.+[?&]token=/.test(hit.data)) { stopCam(); fill(hit.data); if (navigator.vibrate) navigator.vibrate(30); return; }
        if (hit) err.textContent = "That code is not an Orbit machine's.";
      }
      setTimeout(look, 150);
    };
    look();
  });
}
$("#setbtn").addEventListener("click", settingsSheet);

/* ===================================================================== images: full screen, zoomable
   The image fills the screen (fitted, never past its own size). Pinch zooms it about the fingers (1× to 4× its own
   pixels), one finger pans it while zoomed, a double tap zooms in at that point (or back out). At 1×: a tap closes, a
   drag down slides it away (the backdrop fades; let go past 90px: closed). Only the image moves: the viewer takes
   every touch (touch-action: none, and iOS's gesture events are cancelled), so the page under it never zooms. */
function openLightbox(src) {
  const w = document.createElement("div");
  w.className = "lightbox";
  w.innerHTML = `<img src="${esc(src)}" alt="" draggable="false"><button class="lbx" aria-label="Close">${I("x", 18)}</button>`;
  document.body.appendChild(w);
  const img = $("img", w);
  const V = { s: 1, x: 0, y: 0, w: 0, h: 0, max: 1, W: 0, H: 0 };
  const apply = (anim = false) => {
    img.style.transition = anim ? "transform .22s var(--ease)" : "none";
    img.style.transform = `translate(${V.x}px, ${V.y}px) scale(${V.s})`;
  };
  const clampV = () => {  // zoomed: no gap at an edge; smaller than the screen: centred
    const sw = V.w * V.s, sh = V.h * V.s;
    V.x = sw <= V.W ? (V.W - sw) / 2 : Math.min(0, Math.max(V.W - sw, V.x));
    V.y = sh <= V.H ? (V.H - sh) / 2 : Math.min(0, Math.max(V.H - sh, V.y));
  };
  const fit = () => {
    const nw = img.naturalWidth || 1, nh = img.naturalHeight || 1;
    V.W = w.clientWidth; V.H = w.clientHeight;
    const k = Math.min(V.W / nw, V.H / nh, 1);
    V.w = nw * k; V.h = nh * k; V.max = Math.max(2.5, 4 / k);
    img.style.width = V.w + "px"; img.style.height = V.h + "px";
    V.s = 1; clampV(); apply();
  };
  const zoomAt = (s, fx, fy) => {  // to scale s, the point under (fx, fy) staying there
    s = Math.min(V.max, Math.max(1, s));
    V.x = fx - (fx - V.x) * s / V.s; V.y = fy - (fy - V.y) * s / V.s; V.s = s;
  };
  if (img.complete && img.naturalWidth) fit(); else img.addEventListener("load", fit);
  const onResize = () => fit();
  addEventListener("resize", onResize);
  const close = () => {
    removeEventListener("resize", onResize);
    w.classList.add("out"); setTimeout(() => w.remove(), 180);
  };
  $(".lbx", w).addEventListener("click", e => { e.stopPropagation(); close(); });
  const stop = e => e.preventDefault();  // (iOS: its own pinch on the page)
  for (const t of ["gesturestart", "gesturechange", "gestureend"]) w.addEventListener(t, stop);
  const G = { mode: "", t0: 0, x0: 0, y0: 0, vx: 0, vy: 0, d0: 0, s0: 1, moved: false, lastTap: 0, tapTimer: 0 };
  const dist = (a, b) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
  w.addEventListener("touchstart", e => {
    if (e.target.closest(".lbx")) return;
    e.preventDefault();
    const ts = e.touches;
    if (ts.length >= 2) {
      G.mode = "pinch"; G.d0 = dist(ts[0], ts[1]); G.s0 = V.s; G.vx = V.x; G.vy = V.y;
      G.fx = (ts[0].clientX + ts[1].clientX) / 2; G.fy = (ts[0].clientY + ts[1].clientY) / 2; G.moved = true;
    } else {
      G.mode = "pan"; G.x0 = ts[0].clientX; G.y0 = ts[0].clientY; G.vx = V.x; G.vy = V.y; G.moved = false; G.t0 = Date.now();
    }
  }, { passive: false });
  w.addEventListener("touchmove", e => {
    e.preventDefault();
    const ts = e.touches;
    if (G.mode === "pinch" && ts.length >= 2) {
      const fx = (ts[0].clientX + ts[1].clientX) / 2, fy = (ts[0].clientY + ts[1].clientY) / 2;
      V.s = G.s0; V.x = G.vx + fx - G.fx; V.y = G.vy + fy - G.fy;  // (the fingers' midpoint moves the image too)
      zoomAt(G.s0 * dist(ts[0], ts[1]) / G.d0, fx, fy);
      clampV(); apply();
    } else if (G.mode === "pan" && ts.length === 1) {
      const dx = ts[0].clientX - G.x0, dy = ts[0].clientY - G.y0;
      if (Math.abs(dx) + Math.abs(dy) > 6) G.moved = true;
      if (V.s > 1.01) { V.x = G.vx + dx; V.y = G.vy + dy; clampV(); apply(); }
      else if (G.moved) {  // at 1×: drag it away (down or up)
        V.y = G.vy + dy; V.x = G.vx + dx * .3; apply();
        w.style.backgroundColor = `rgba(0,0,0,${Math.max(.2, 1 - Math.abs(dy) / 400)})`;
      }
    }
  }, { passive: false });
  w.addEventListener("touchend", e => {
    e.preventDefault();
    if (e.touches.length === 1 && G.mode === "pinch") {  // one finger left: it pans on from here
      G.mode = "pan"; G.x0 = e.touches[0].clientX; G.y0 = e.touches[0].clientY; G.vx = V.x; G.vy = V.y; return;
    }
    if (e.touches.length) return;
    const was = G.mode; G.mode = "";
    if (was === "pan" && V.s <= 1.01 && G.moved) {
      if (Math.abs(V.y - G.vy) > 90) { close(); return; }
      w.style.backgroundColor = ""; clampV(); apply(true); return;
    }
    if (was === "pinch") { if (V.s < 1.05) { V.s = 1; } clampV(); apply(true); return; }
    if (was === "pan" && !G.moved) {  // a tap: double → zoom in there / out; single (at 1×) → close
      const t = e.changedTouches[0], now = Date.now();
      if (now - G.lastTap < 280) {
        clearTimeout(G.tapTimer); G.lastTap = 0;
        if (V.s > 1.01) V.s = 1; else zoomAt(Math.min(V.max, 2.5), t.clientX, t.clientY);
        clampV(); apply(true);
      } else {
        G.lastTap = now;
        G.tapTimer = setTimeout(() => { if (V.s <= 1.01) close(); }, 280);
      }
    }
  }, { passive: false });
  // (a mouse, e.g. the desktop's Safari on the phone page: a click closes, a double click zooms, the wheel zooms)
  w.addEventListener("click", e => { if (!e.target.closest(".lbx") && !("ontouchstart" in window)) { if (V.s <= 1.01) close(); } });
  w.addEventListener("dblclick", e => { if (V.s > 1.01) V.s = 1; else zoomAt(2.5, e.clientX, e.clientY); clampV(); apply(true); });
  w.addEventListener("wheel", e => { e.preventDefault(); zoomAt(V.s * Math.exp(-e.deltaY / 300), e.clientX, e.clientY); clampV(); apply(); }, { passive: false });
}

/* ===================================================================== not paired (401) */
function showUnpaired() {
  if (document.body.classList.contains("unpaired")) return;
  document.body.classList.add("unpaired");
  closeSheets();
  closeEvents();
  if (canChangeServer()) nativeSay("servers");
}
$("#retry").addEventListener("click", () => location.reload());
