"use strict";
/* ===================================================================== Settings (⌘,) */
/* A sidebar of sections and a pane of rows (label · what it does · its control), like ChatGPT's and Codex's settings.
   Every change applies at once; × or Esc closes. Appearance is per device (localStorage; side tabs follow it);
   General's "Open files in" and Calendar, and Machines, are the server's. */

/* ---------- appearance prefs (per device) */
/* The defaults are the built-in fonts, so Orbit looks the same on every machine. PREFS_V: a change of the defaults
   that everyone should get drops the Appearance prefs saved before it, once. */
const PREFS_V = 2;
const PREFS_DEFAULT = { v: PREFS_V, weight: "regular", readSize: 14, noteFont: "Inconsolata", noteSize: 15, readWidth: "full",
                        uiFont: "Inter", uiSize: 12, readFont: "Consolas", codeFont: "Inconsolata", codeSize: 14, termFont: "iterm", groupTint: true, theme: "", petName: "",
                        cjkFont: "PingFang SC" };  // (Inconsolata 14 ≈ Consolas 13)
/* (The conversation's Consolas is Microsoft's and cannot be shipped: where it is not installed, its stack falls to the
   built-in Inconsolata, a font made after it.) */
/* A font missing on this machine (SF Pro and SF Mono are Apple's, Consolas Microsoft's: neither may be shipped) falls
   back to the one Orbit ships (base.css: "Orbit Sans" is Inter, "Orbit Mono" Inconsolata, after Consolas); a system
   font's Chinese is the system's (PingFang, YaHei, Noto CJK), else Orbit's ("Orbit CJK", vendor/fonts/orbit-cjk.css). */
const CJK_STACK = '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC","Noto Sans SC","Orbit CJK"';
/* Built in: shipped with Orbit, Chinese included (Noto Sans SC), so they look the same everywhere; listed first in every
   font list. */
const BUILTIN_FONTS = { "Inter": { stack: `"Orbit Sans","Orbit CJK",sans-serif`, mono: false },
                        "Inconsolata": { stack: `"Orbit Mono","Orbit CJK",monospace`, mono: true } };
const FONT_PRESETS = {
  "Inter": BUILTIN_FONTS.Inter.stack,
  "SF Pro": `-apple-system,BlinkMacSystemFont,"SF Pro Text","Orbit Sans",${CJK_STACK},sans-serif`,
  "New York": 'ui-serif,"New York","Songti SC",Georgia,serif',
  "Avenir Next": `"Avenir Next","Orbit Sans",${CJK_STACK},sans-serif`,
  "Helvetica Neue": `"Helvetica Neue","Orbit Sans",${CJK_STACK},sans-serif`,
};
const MONO_PRESETS = {
  "Inconsolata": BUILTIN_FONTS.Inconsolata.stack,
  "SF Mono": `"SF Mono",ui-monospace,Menlo,"Orbit Mono",${CJK_STACK},monospace`,
  "Menlo": `Menlo,"Orbit Mono",${CJK_STACK},monospace`,
  "Monaco": `Monaco,"Orbit Mono",${CJK_STACK},monospace`,
  "Consolas": `Consolas,"Orbit Mono",${CJK_STACK},monospace`,
};
const FONT_LABELS = { "New York": "New York (serif)", "Inter": "Inter · built in", "Inconsolata": "Inconsolata · built in",
                      "Consolas": "Consolas · else Inconsolata" };
const quoteFont = name => `"${String(name).replace(/["\\]/g, "")}"`;
const fontStack = name => FONT_PRESETS[name] || MONO_PRESETS[name] || `${quoteFont(name)},"Orbit Sans",${CJK_STACK},sans-serif`;
const monoStack = name => MONO_PRESETS[name] || `${quoteFont(name)},"Orbit Mono",${CJK_STACK},monospace`;
/* Chinese font (Settings → Appearance; "" is each font's own): right after a stack's first (Latin) font, so the Latin
   stays the chosen font and its Chinese falls to this one; a system font's stack (-apple-system, ui-serif: they carry
   Chinese of their own) has it first. Where it is missing, the stack falls through as before. Not the terminal. */
const CJK_FAMILY = /PingFang|Hiragino|Songti|Kaiti|Heiti|Lantinghei|Yuanti|YaHei|Baoli|Hannotate|HanziPen|Libian|Wawati|Weibei|Xingkai|STHeiti|STSong|STKaiti|STFangsong|SimSun|SimHei|NSimSun|FangSong|KaiTi|DengXian|Noto Sans (SC|TC|CJK)|Noto Serif (SC|TC|CJK)|Source Han|LXGW|[\u3400-\u9fff]/;
const withCjk = (stack, p = readPrefs()) => {
  if (!p.cjkFont) return stack;
  const f = quoteFont(p.cjkFont), i = stack.indexOf(",");
  return /^(-apple-system|ui-)/.test(stack) ? `${f},${stack}` : i < 0 ? `${stack},${f}` : `${stack.slice(0, i)},${f}${stack.slice(i)}`;
};
const clampSize = (v, lo = 8, hi = 40) => Math.round(Math.max(lo, Math.min(hi, +v || 0)) * 2) / 2;
const UI_SIZE = [10, 15];  // the interface size's range: menus, rows and bars are laid out for about these
/* Text weight: how far every weight moves (the fonts are variable) and whether strokes are the thinner antialiased
   ones. "full" is Regular's earlier name. */
const WEIGHTS = { thin: { d: -70, thin: true }, light: { d: 0, thin: true }, regular: { d: 0, thin: false },
                  full: { d: 0, thin: false }, medium: { d: 50, thin: false }, bold: { d: 100, thin: false } };
function readPrefs() {
  let p = LS.get("prefs", null);
  if (p && typeof p === "object" && p.v !== PREFS_V) { p = null; LS.set("prefs", { v: PREFS_V }); }  // (saved before the defaults changed)
  return { ...PREFS_DEFAULT, ...(p && typeof p === "object" ? p : {}), v: PREFS_V };
}
/* Themes (themes.css): the page's colours on <html data-theme>; a theme is light, so the code's highlighting takes its
   light stylesheet whatever the system's scheme, and the logo may be the theme's own. */
const THEMES = { ginger: { label: "Ginger cat", logo: "/vendor/ginger-cat.svg", font: 'ui-rounded,"SF Pro Rounded"', lounger: "/vendor/ginger-cat-lying.svg", held: "/vendor/ginger-cat-held.svg" } };  // (cat.js: the cat on the input)
function applyTheme(p) {
  const t = THEMES[p.theme], root = document.documentElement;
  if (t) root.dataset.theme = p.theme; else delete root.dataset.theme;
  for (const l of document.querySelectorAll('link[href*="/hljs-"]')) {
    l.dataset.media ??= l.media;
    l.media = !t ? l.dataset.media : l.href.includes("hljs-light") ? "all" : "not all";
  }
  const logo = $("#logo");
  if (logo) {
    logo.dataset.src ??= logo.getAttribute("src");
    const src = t && t.logo ? t.logo : logo.dataset.src;
    if (logo.getAttribute("src") !== src) logo.src = src;
    logo.title = t ? (String(p.petName || "").trim() || t.label) : "";
  }
  if (typeof SH !== "undefined" && SH.term) SH.term.options.theme = termTheme();
  themeLounger(t);
}
function applyPrefs(p = readPrefs(), tell = true) {
  applyTheme(p);
  const w = WEIGHTS[p.weight] || WEIGHTS.regular;
  document.body.classList.toggle("light-text", w.thin);
  document.documentElement.style.setProperty("--wd", String(w.d));
  const r = document.documentElement.style;
  const tf = (THEMES[p.theme] || {}).font;  // (a theme's font, where this machine has it, before the chosen one)
  r.setProperty("--font", tf ? `${tf},${withCjk(fontStack(p.uiFont), p)}` : withCjk(fontStack(p.uiFont), p));
  r.setProperty("--read-font", tf && p.readFont === PREFS_DEFAULT.readFont ? "var(--font)"  // (a theme's font for the conversation too, unless one was chosen)
    : p.readFont ? withCjk(fontStack(p.readFont), p) : "var(--font)");
  r.setProperty("--mono", withCjk(monoStack(p.codeFont), p));
  r.setProperty("--code-size", clampSize(p.codeSize) + "px");
  r.setProperty("--ui-k", String(clampSize(p.uiSize, ...UI_SIZE) / 12));  // every interface font size is written for 12
  r.setProperty("--read-size", clampSize(p.readSize) + "px");
  r.setProperty("--note-font", withCjk(fontStack(p.noteFont), p));
  r.setProperty("--note-size", clampSize(p.noteSize) + "px");
  r.setProperty("--col", p.readWidth === "full" ? "min(100%, 2000px)" : "min(100%, 900px)");  // U8: a reading column (or the whole pane)
  if (typeof SH !== "undefined" && SH.term) applyTermFont();  // the ⌘J terminal: iTerm's font, or the code font (shell.js)
  if (tell && !EMBED) eachFrame(w => w.postMessage({ orbit: "prefs", p }, location.origin));
}
function setPref(k, v) { const p = { ...readPrefs(), [k]: v }; LS.set("prefs", p); applyPrefs(p); }
applyPrefs(readPrefs(), false);
let FONTS = null;

/* ---------- controls */
/* A segmented control: one button per option, ←→ move while it has the keyboard. */
function segmented(wrap, { options, value, onChange }) {
  const el = document.createElement("div"); el.className = "segc"; el.setAttribute("role", "radiogroup");
  const draw = () => {
    el.innerHTML = options.map(o => `<button type="button" role="radio" aria-checked="${o.value === value}" class="${o.value === value ? "on" : ""}" data-v="${esc(o.value)}" tabindex="${o.value === value ? 0 : -1}"${o.title ? ` title="${esc(o.title)}"` : ""}>${esc(o.label)}</button>`).join("");
  };
  const set = (v, focus) => {
    if (v === value) return;
    value = v; draw(); if (onChange) onChange(v);
    if (focus) el.querySelector("button.on").focus();
  };
  el.addEventListener("click", e => { const b = e.target.closest("[data-v]"); if (b) set(b.dataset.v, true); });
  el.addEventListener("keydown", e => {
    const d = { ArrowRight: 1, ArrowLeft: -1 }[arrowOf(e)];  // (⌃F ⌃B too)
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    const i = options.findIndex(o => o.value === value);
    set(options[Math.max(0, Math.min(options.length - 1, i + d))].value, true);
  });
  draw();
  wrap.appendChild(el);
  return { get: () => value, set: v => { value = v; draw(); }, get focusEl() { return el.querySelector("button.on"); }, isOpen: () => false };
}
/* An on/off switch (Space or ⏎ flips it). */
function toggleSwitch(wrap, { on, onChange, label = "" }) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "switch"; b.setAttribute("role", "switch");
  if (label) b.setAttribute("aria-label", label);
  const draw = () => { b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); };
  b.addEventListener("click", async () => {
    const next = !on;
    on = next; draw();
    try { if (onChange) await onChange(next); } catch (e) { on = !next; draw(); toast(e.message); }
  });
  draw(); wrap.appendChild(b);
  return { get: () => on, set: v => { on = v; draw(); }, el: b };
}
/* A size: a slider and a number field (8–40 px, step 0.5; the slider over 10–28), or within [lo, hi]. */
function sizeControl(wrap, { value, dflt, onChange, lo = 8, hi = 40 }) {
  const rlo = Math.max(lo, 10), rhi = Math.min(hi, 28);
  const box = document.createElement("div"); box.className = "size";
  box.title = `Default ${dflt} px; type ${lo}–${hi}, ↑↓ step 0.5`;
  box.innerHTML = `<input type="range" min="${rlo}" max="${rhi}" step="0.5"><input type="number" min="${lo}" max="${hi}" step="0.5" class="fin"><span class="px">px</span>`;
  const [rng, num] = box.querySelectorAll("input");
  const set = (v, from) => { v = clampSize(v, lo, hi); if (from !== rng) rng.value = Math.max(rlo, Math.min(rhi, v)); if (from !== num) num.value = v; onChange(v); };
  rng.value = Math.max(rlo, Math.min(rhi, value)); num.value = value;
  rng.addEventListener("input", () => set(rng.value, rng));
  num.addEventListener("input", () => { if (num.value !== "" && +num.value >= lo && +num.value <= hi) set(num.value, num); });
  num.addEventListener("change", () => set(num.value));
  wrap.appendChild(box);
}
/* A row: label and what it does on the left, the control on the right (stack: the control below, full width). */
/* The keys the user sets (dictation, voice calls; up to four each, any of them works): a button per key (a click takes
   the next key pressed in its place: with ⌘, ⌃, ⌥ or ⇧, a right-hand one alone, or two or more alone; Esc cancels), ×
   removes one, + Add takes another; a key another shortcut has is refused, saying whose. Reset: the default. */
function keyRecorder(wrap, name) {
  wrap.classList.add("keyrecs");
  let at = -1;  // (the key being recorded: its index; the count of them: a new one)
  const draw = () => {
    const ks = customKeys(name), btn = (i, label) => `<button type="button" class="btn keyrec${i === at ? " on" : ""}" data-i="${i}">${esc(label)}</button>`;
    wrap.innerHTML = ks.map((k, i) => `<span class="keychip">${btn(i, i === at ? "Press the keys… (Esc cancels)" : keyLabel(k))}${ks.length > 1 && at < 0
        ? `<button type="button" class="keyx" data-x="${i}" title="Remove this key" aria-label="Remove ${esc(keyLabel(k))}">×</button>` : ""}</span>`).join("")
      + (at === ks.length ? `<span class="keychip">${btn(at, "Press the keys… (Esc cancels)")}</span>`
         : ks.length < 4 && at < 0 ? `<button type="button" class="btn sm keyadd" title="Another key for it: any of them works">+ Add</button>` : "")
      + (ks.join(" ") !== KEY_DEFAULTS[name] && at < 0 ? `<button type="button" class="btn sm keyreset">Reset</button>` : "");
  };
  const save = list => api("POST", "/api/settings", { ["key_" + name]: list.join(" ") })
    .then(st => { S.settings = st; rebindCustomKeys(); draw(); }).catch(e => { toast(e.message); draw(); });
  let mods = "", side = "";  // (the most modifiers held at once, and the code of one held alone: let go with no key, they are the key)
  const stop = () => { KEY_RECORDING = false; removeEventListener("keydown", take, true); removeEventListener("keyup", up, true); document.removeEventListener("orbitfn", fnKey); };
  let fnAlone = false;  // (fn, in the Mac app: down then up with nothing else is the key "Fn"; dictate.js orbitFn)
  function fnKey(e) { if (e.detail.down) { fnAlone = !mods; return; } if (fnAlone) { stop(); check("Fn"); } }
  function up(e) {
    if (!["Meta", "Control", "Alt", "Shift"].includes(e.key)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (modsOf(e)) return;  // (some still down)
    const m = mods, one = side; mods = ""; side = "";
    if (m.length === 1 && /Right$/.test(one)) { stop(); check(one); return; }  // (a right-hand one alone: right ⌥)
    if (m.length < 2) { if (m) { stop(); toast("A right-hand ⌘ ⌃ ⌥ ⇧ alone, two or more of them, or one with a key"); at = -1; draw(); } return; }
    stop(); check(m + ":");
  }
  function take(e) {
    if (["Meta", "Control", "Alt", "Shift"].includes(e.key)) { const m = modsOf(e); if (m.length > mods.length) mods = m; side = m.length === 1 ? e.code : ""; fnAlone = false; return; }
    e.preventDefault(); e.stopImmediatePropagation();
    mods = ""; fnAlone = false;
    const combo = comboOf(e);
    stop(); check(combo);
  }
  function check(combo) {
    const i = at; at = -1;
    if (combo === "Escape") { draw(); return; }
    if (!combo.includes(":") && !/^(Alt|Meta|Control|Shift)Right$/.test(combo) && combo !== "Fn") { toast("Use ⌘, ⌃, ⌥ or ⇧ with it, or two or more of them alone (a key alone is typing)"); draw(); return; }
    const ks = customKeys(name);
    if (ks.includes(combo) && ks[i] !== combo) { toast(`${keyLabel(combo)} is already one of its keys`); draw(); return; }
    const other = Object.keys(KEY_DEFAULTS).find(n => n !== name && customKeys(n).includes(combo));
    const mine = Object.values(CUSTOM_KEYS);
    let owner = null; for (const [, rows] of SHORTCUTS) for (const r of rows) if (!mine.includes(r[4]) && (r[2] === combo || (Array.isArray(r[2]) && r[2].includes(combo)))) owner = r;
    if (other || owner) { toast(`${keyLabel(combo)} is ${other ? (other === "voice" ? "the voice call's" : "dictation's") : `taken: ${owner[1].split(/[:(]/)[0].trim()}`}`); draw(); return; }
    const list = [...ks]; list[i] = combo;
    save(list);
  }
  const record = i => {
    if (KEY_RECORDING) { stop(); at = -1; draw(); return; }
    KEY_RECORDING = true; mods = ""; fnAlone = false; at = i; draw();
    addEventListener("keydown", take, true); addEventListener("keyup", up, true); document.addEventListener("orbitfn", fnKey);
  };
  wrap.addEventListener("click", e => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.classList.contains("keyrec")) record(+t.dataset.i);
    else if (t.classList.contains("keyadd")) record(customKeys(name).length);
    else if (t.classList.contains("keyx")) save(customKeys(name).filter((_, k) => k !== +t.dataset.x));
    else if (t.classList.contains("keyreset")) save([KEY_DEFAULTS[name]]);
  });
  draw();
}
function setRow(pane, label, desc = "", { stack = false } = {}) {
  const row = document.createElement("div"); row.className = "set-row" + (stack ? " stack" : "");
  row.innerHTML = `<div class="set-text"><div class="set-label">${esc(label)}</div>${desc ? `<div class="set-desc">${desc}</div>` : ""}</div><div class="set-ctl"></div>`;
  pane.appendChild(row);
  return row.querySelector(".set-ctl");
}
/* GPT Live's versions in Settings → Voice (the server's list: /api/live/options models), each with what sets it apart. */
const LIVE_MODEL_ABOUT = { "gpt-live-1.2": "newest, sees video", "gpt-live-1.1": "audio only", "gpt-live-1": "the first" };
function setHeading(pane, text) {
  const h = document.createElement("div"); h.className = "set-sub"; h.textContent = text; pane.appendChild(h);
}

/* ---------- sections */
const SETTINGS_SECTIONS = [
  { id: "general", label: "General", icon: "gear", render: settingsGeneral },
  { id: "appearance", label: "Appearance", icon: "type", render: settingsAppearance },
  { id: "voice", label: "Voice", icon: "mic", render: settingsVoice },
  { id: "machines", label: "Machines", icon: "server", render: (pane, keys) => machinesPane(pane, keys) },
  { id: "experimental", label: "Experimental", icon: "zap", render: settingsExperimental, hidden: () => !(S.settings && S.settings.experimental) },
  { id: "about", label: "About", icon: "info", render: settingsAbout },
];
const settingsSections = () => SETTINGS_SECTIONS.filter(s => !(s.hidden && s.hidden()));
const OPEN_IN_OPTIONS = [
  { value: "jetbrains", label: "JetBrains", title: "IntelliJ IDEA for Java / Kotlin / Scala / Groovy / Gradle, PyCharm otherwise, at the line" },
  { value: "vscode", label: "VS Code", title: "code -g file:line" },
  { value: "side", label: "Side tab", title: "Orbit's side tab; a file of another repo opens with that repo as its folder" },
  { value: "default", label: "Default app", title: "The file's default app ($ORBIT_EDITOR if set)" },
];
/* Orbit's own API keys of a provider (GET/POST /api/keys): write-only. Several, each with a
   name, tried in this order: a call that one is refused (a bad key, no quota, rate-limited) goes on with the next.
   Each line: its name (edited in place), its last four characters, how it last did, ↑ (earlier in the order), Check
   and Remove; then a line to add one. This machine only. */
const API_KEY_UI = { openai: { who: "OpenAI", ph: "sk-…" }, gemini: { who: "Gemini", ph: "AIza…" } };
async function apiKeyRow(pane, name, desc) {
  const ctl = setRow(pane, `${API_KEY_UI[name].who} API keys`, desc, { stack: true });
  ctl.classList.add("keylist");
  const when = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`; };
  const draw = async () => {
    let k;
    try { k = (await api("GET", "/api/keys")).keys[name]; }
    catch (e) { ctl.innerHTML = `<span class="set-desc">${esc(e.message)}</span>`; return; }
    const many = k.keys.length > 1;
    ctl.innerHTML = k.keys.map((x, i) => {
      const l = x.last, st = !l ? "" : l.ok ? "ok" : "bad";
      const tip = !l ? "Not used yet since Orbit started" : l.ok ? `Worked ${when(l.t)}` : `Refused ${when(l.t)}: ${l.error || ""}`;
      return `<div class="keyline" data-id="${esc(x.id)}">` +
        (many ? `<span class="keyn">${i + 1}</span>` : "") +
        `<input class="fin keyname" value="${esc(x.name)}" placeholder="Name" maxlength="40" spellcheck="false" title="A name for this key (Enter to keep it)">` +
        `<span class="keyst on">${esc(x.hint)}</span>` +
        `<span class="pl-dot ${st}" title="${esc(tip)}"></span>` +
        `<span class="keyfill"></span>` +
        (many ? `<button type="button" class="btn sm${i ? "" : " keyhold"}" data-a="up" title="Try it earlier"${i ? "" : ' tabindex="-1" aria-hidden="true" disabled'}>↑</button>` : "") +
        `<button type="button" class="btn sm" data-a="check">Check</button>` +
        `<button type="button" class="btn sm" data-a="clear">Remove</button></div>`;
    }).join("") +
      `<div class="keyline keyadd">${many ? `<span class="keyn"></span>` : ""}<input class="fin keyname" data-k="name" placeholder="Name (optional)" maxlength="40" spellcheck="false">` +
      `<input type="password" class="fin keyin" placeholder="${k.keys.length ? `Another key, tried after these: ${API_KEY_UI[name].ph}` : API_KEY_UI[name].ph}" autocomplete="off" spellcheck="false">` +
      `<button type="button" class="btn sm" data-a="add">Add</button></div>`;
  };
  const edit = async (body, msg) => {
    try { await api("POST", "/api/keys", { name, ...body }); if (msg) toast(msg); draw(); return true; }
    catch (e) { toast(e.message); return false; }
  };
  const add = () => {
    const inp = ctl.querySelector(".keyin"), nm = ctl.querySelector(".keyadd .keyname");
    if (!inp.value.trim()) { inp.focus(); return; }
    edit({ op: "add", value: inp.value.trim(), label: nm.value.trim() }, "API key added");
  };
  ctl.addEventListener("click", async e => {
    const a = e.target.closest("[data-a]"); if (!a) return;
    const id = a.closest(".keyline").dataset.id;
    if (a.dataset.a === "add") add();
    else if (a.dataset.a === "up") {
      const i = [...ctl.querySelectorAll(".keyline[data-id]")].findIndex(x => x.dataset.id === id);
      edit({ op: "move", id, to: i - 1 });
    } else if (a.dataset.a === "clear") {  // asked in place (a dialog would close Settings): a second click within 4 s removes it
      if (a.dataset.sure) { edit({ op: "remove", id }, "API key removed"); return; }
      a.dataset.sure = "1"; a.textContent = "Remove?"; a.classList.add("danger");
      setTimeout(() => { if (a.isConnected) { delete a.dataset.sure; a.textContent = "Remove"; a.classList.remove("danger"); } }, 4000);
    } else if (a.dataset.a === "check") {
      a.disabled = true; a.textContent = "Checking…";
      try { const r = await api("POST", "/api/keys/check", { name, id }); toast(r.ok ? `This ${API_KEY_UI[name].who} API key works` : r.error); }
      catch (x) { toast(x.message); }
      draw();
    }
  });
  /* A name: kept on Enter or when the field is left (if changed). */
  const rename = inp => {
    const line = inp.closest(".keyline[data-id]"); if (!line || inp.value === inp.defaultValue) return;
    inp.defaultValue = inp.value;
    edit({ op: "update", id: line.dataset.id, label: inp.value.trim() });
  };
  ctl.addEventListener("focusout", e => { const inp = e.target.closest(".keyline[data-id] .keyname"); if (inp) rename(inp); });
  ctl.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    const t = e.target;
    if (t.closest(".keyadd")) { e.preventDefault(); e.stopPropagation(); add(); }
    else if (t.closest(".keyname")) { e.preventDefault(); e.stopPropagation(); t.blur(); }
  });
  draw();
}
/* A one-line text setting: saved on Enter or leaving the field (the server checks it; an error says why). */
function textSetting(pane, label, key, desc, done, placeholder = "") {
  const ctl = setRow(pane, label, desc, { stack: true });
  ctl.innerHTML = `<input class="fin" spellcheck="false" autocomplete="off" style="width:100%">`;
  const inp = ctl.querySelector("input");
  inp.placeholder = placeholder;
  inp.value = inp.defaultValue = (S.settings && S.settings[key]) || "";
  const save = () => {
    if (inp.value.trim() === inp.defaultValue) return;
    api("POST", "/api/settings", { [key]: inp.value.trim() }).then(st => {
      S.settings = st; inp.value = inp.defaultValue = st[key] || "";
      if (done) done(st); else toast(`${label}: ${st[key] || "default"}`);
    }).catch(e => toast(e.message));
  };
  inp.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); save(); } });
  inp.addEventListener("focusout", save);
  return inp;
}
function settingsGeneral(pane, keys) {
  const dd = dropdown(setRow(pane, "Open files in", "Where a click on a file name in an answer, ↗ and “Open in …” open a file of this machine (with Default app, a click keeps it in Orbit's side tab; ⌘-click: an Orbit tab). Another machine's files always open in Orbit."), {
    value: (S.settings && S.settings.open_in) || "default", options: OPEN_IN_OPTIONS,
    onChange: v => api("POST", "/api/settings", { open_in: v }).then(st => { S.settings = st; renderFileHead(); }).catch(e => toast(e.message)) });
  keys.push(dd);
  toggleSwitch(setRow(pane, "Calendar", "Read macOS Calendar (read-only): today's meetings in Misc and the status bar, ⌘⇧C to join."), {
    on: !!(S.settings && S.settings.calendar), label: "Calendar", onChange: on => setCalendar(on) });
  textSetting(pane, "Meeting notes", "meeting_notes", "Where a meeting's note is made: <code>{vault}/</code> (the notes) or <code>{data}/</code> (the data folder), then a path with <code>{date}</code> <code>{YYYY}</code> <code>{MM}</code> <code>{DD}</code> <code>{HH}</code> <code>{mm}</code> <code>{YYYYMM}</code> <code>{HHMM}</code> <code>{title}</code>, e.g. <code>{data}/calendar_notes/{YYYYMM}/{DD}_{HHMM}_{title}.md</code>. Enter saves.",
    st => { if (typeof XN !== "undefined") { XN.cache.clear(); XN.open = null; if (xKind() === "calendar") renderX(); } toast("Meeting notes go to " + st.meeting_notes); });
  const fh = dropdown(setRow(pane, "Fleet helpers", "The harness the helpers run: ⌘K quick asks, a meeting's Prep, <code>orbit-agent ask</code>. Without Claude Code, pick one you have."), {
    value: (S.settings && S.settings.fleet_harness) || "",
    options: [{ value: "", label: "Claude Code (default)" }, ...(S.harnesses || []).filter(h => h.id !== "claude").map(h => ({ value: h.id, label: h.label }))],
    onChange: v => api("POST", "/api/settings", { fleet_harness: v }).then(st => { S.settings = st; }).catch(e => toast(e.message)) });
  keys.push(fh);
  textSetting(pane, "Fleet model", "fleet_model", "The helpers' model (as the harness names it); empty: the harness's default. Enter saves.", null, "Default");
  textSetting(pane, "Week note template", "week_template", "A note whose text starts each new week note (a vault path like <code>Templates/Week</code>, or <code>~/…</code>); <code>{days}</code> becomes the Mon–Fri headings, <code>{monday}</code> the date. Empty: the built-in one. Enter saves.", null, "Built in");
  const kb = setRow(pane, "Keyboard shortcuts", "Every key Orbit uses, searchable (⌘/).");
  kb.innerHTML = `<button type="button" class="btn sm" data-act="keys">Show all</button>`;
  kb.querySelector("button").addEventListener("click", () => { closeModal(); deskKey("M:Slash"); });
}
/* Voice (GPT Live): the key, then how the voice sounds and behaves. Each is a desk setting (live_*), read when a call
   starts: a change applies to the next call. */
const VOICE_LANG_LABEL = { auto: "The language I speak", zh: "中文 (Mandarin)", en: "English", ja: "日本語", ko: "한국어",
  es: "Español", fr: "Français", de: "Deutsch", pt: "Português" };
/* A voice's preview (GET /api/live/preview: made by the voice itself the first time, a few seconds, then kept):
   played on hover after a short pause; a newer hover or the list closing stops it. */
const VPREV = { audio: new Audio(), seq: 0, tm: 0, status: null, urls: new Map() };
function voicePreview(voice, delay = 0, keep = false) {
  clearTimeout(VPREV.tm);
  const my = ++VPREV.seq;
  const say = t => { if (VPREV.status && VPREV.status.isConnected) VPREV.status.textContent = t; };
  if (!voice) { if (!VPREV.keep) VPREV.audio.pause(); say(""); return; }
  VPREV.keep = keep;  // (▶: the list closing does not stop it)
  VPREV.audio.pause();
  VPREV.tm = setTimeout(async () => {
    let url = VPREV.urls.get(voice);
    if (!url) {
      say(`Making a preview of ${voice}…`);
      try {
        const r = await fetch(`/api/live/preview?voice=${encodeURIComponent(voice)}`);
        if (!r.ok) { const e = await r.json().catch(() => ({})); if (my === VPREV.seq) say(e.error || `no preview (${r.status})`); return; }
        url = URL.createObjectURL(await r.blob());
        VPREV.urls.set(voice, url);
      } catch (e) { if (my === VPREV.seq) say(String(e.message || e)); return; }
    }
    if (my !== VPREV.seq) return;  // (moved on meanwhile)
    say("");
    VPREV.audio.src = url;
    VPREV.audio.play().catch(() => say("Click ▶ to hear it"));
  }, delay);
}
/* What the calls cost (GET /api/live/usage): this month's, from each call's usage as GPT Live reported it; and, when
   the user says what is left on their OpenAI account (an API key cannot read it), the time that buys. */
const vdur = s => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h} h ${m} min` : m ? `${m} min${s % 60 && m < 10 ? ` ${s % 60} s` : ""}` : `${s} s`; };
const vusd = v => "$" + v.toFixed(2);
async function voiceUsage(pane) {
  setHeading(pane, "Usage");
  const mrow = setRow(pane, "This month", "What Orbit's calls cost: talking $0.05 a minute, standby $0.02, by the second.");
  const brow = setRow(pane, "Balance left", "What is left on your OpenAI account: an API key cannot read it, so copy it from platform.openai.com → Settings → Billing. Orbit then takes off what its calls cost.");
  const tip = document.createElement("div"); tip.className = "set-desc vleft"; brow.closest(".set-row").querySelector(".set-text").appendChild(tip);
  brow.innerHTML = `<span class="vusd">$</span><input type="number" class="fin vbudget" min="0" max="100000" step="0.01" placeholder="e.g. 20"><button type="button" class="btn sm">Save</button>`;
  const inp = brow.querySelector("input"), save = brow.querySelector("button");
  const draw = async () => {
    let u;
    try { u = await api("GET", "/api/live/usage"); } catch (e) { mrow.textContent = e.message; return; }
    const m = u.month;
    mrow.innerHTML = `<span class="vmon">${m.calls ? `${m.estimated ? "≈ " : ""}<b>${vusd(m.cost)}</b> · ${m.calls} call${m.calls > 1 ? "s" : ""} · ${vdur(m.active_s)} talking${m.standby_s ? ` · ${vdur(m.standby_s)} standby` : ""}` : "No calls yet"}</span>`;
    const b = u.budget;
    inp.placeholder = b ? `${b.given} given` : "e.g. 20";
    tip.innerHTML = b ? `<b>≈ ${vdur(b.active_min * 60)} of talking left</b> (or ${vdur(b.standby_min * 60)} on standby): ${vusd(b.left)} of the ${vusd(b.given)} you gave on ${new Date(b.at * 1000).toLocaleDateString()}, after ${vusd(b.spent)} of calls.` : "";
  };
  const put = async () => {
    const v = parseFloat(inp.value);
    if (!(v >= 0)) { inp.focus(); return; }
    try { S.settings = await api("POST", "/api/settings", { live_budget: v }); inp.value = ""; toast(v ? "Balance saved: Orbit counts down from it" : "Balance cleared"); draw(); }
    catch (e) { toast(e.message); }
  };
  save.addEventListener("click", put);
  inp.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); put(); } });
  draw();
}
/* Settings → Voice → Sound: Off, or Orbit's sound (voice-core.js CHIMES: one, no choice); a click chooses it and plays it
   (the start, then the end). */
/* Settings → Voice → Dictation → Your words (services/dictate.py): given by hand (a field: one per line or comma), the
   learned fixes (each can go), the learned words (all can go), and the last dictations as heard and as written. */
async function dictWords(ctl) {
  ctl.classList.add("dictwords");
  let d;
  const draw = () => {
    const fx = d.fixes.map(f => `<span class="dwfix" title="Fixed ${f.n}×">${esc(f.heard)} → <b>${esc(f.meant)}</b><button class="dwx" data-forget="fix:${esc(f.heard)}" title="Forget this fix" aria-label="Forget">×</button></span>`).join("");
    const recent = d.recent.map(r => `<div class="dwrec"><div class="dwheard">${esc(r.raw || "")}</div>${r.text && r.text !== r.raw ? `<div class="dwtext">${esc(r.text)}</div>` : ""}</div>`).join("");
    ctl.innerHTML = `<textarea class="dwmanual" rows="3" spellcheck="false" placeholder="gammarc2, ml-docker, rank IC …">${esc(d.manual.join("\n"))}</textarea>
      <div class="dwsub">Fixes learned${d.fixes.length ? "" : ": none yet (edit a dictated text before you send it)"}</div>${fx ? `<div class="dwfixes">${fx}</div>` : ""}
      <div class="dwsub">Words learned: ${d.terms_total}${d.terms.length ? ` · most used: ${d.terms.slice(0, 24).map(t => esc(t.word)).join(", ")}` : ""}
        ${d.terms_total || d.fixes.length ? `<button class="btn sm dwforget" data-forget="learned">Forget what it learned</button>` : ""}</div>
      ${recent ? `<details class="dwrecent"><summary>Last dictations: as heard, and as written</summary>${recent}</details>` : ""}`;
  };
  const post = async body => { try { d = await api("POST", "/api/dictate/dictionary", body); draw(); } catch (e) { toast("Your words: " + e.message); } };
  try { d = await api("GET", "/api/dictate/dictionary"); } catch (e) { ctl.textContent = "Not available: " + e.message; return; }
  draw();
  ctl.addEventListener("change", e => { if (e.target.classList.contains("dwmanual")) post({ manual: e.target.value.split(/[\n,，]+/).map(w => w.trim()).filter(Boolean) }); });
  ctl.addEventListener("click", e => {
    const b = e.target.closest("[data-forget]"); if (!b) return;
    if (b.dataset.forget === "learned" && !b.classList.contains("sure")) { b.classList.add("sure"); b.textContent = "Forget? Click again"; return; }
    post({ forget: b.dataset.forget });
  });
}
function chimeChooser(ctl, st) {
  const cur = () => st().live_chime === false ? "off" : (CHIMES[st().live_chime_sound] ? st().live_chime_sound : CHIME_DEFAULT);
  const draw = () => {
    ctl.innerHTML = [["off", "Off"], ...Object.entries(CHIMES).map(([k, v]) => [k, v.label])].map(([k, l]) =>
      `<button type="button" class="btn sm chimeopt${cur() === k ? " on" : ""}" data-chime="${k}" title="${k === "off" ? "No sounds" : "Click to hear it"}">${k === "off" ? "" : I("play", 11)}${esc(l)}</button>`).join("");
  };
  ctl.classList.add("chimes");
  ctl.addEventListener("click", e => {
    const b = e.target.closest("[data-chime]"); if (!b) return;
    const k = b.dataset.chime;
    if (k !== "off") { chimeReady(); chime("start", k); setTimeout(() => chime("end", k), 2000); }
    if (k === cur()) return;
    const body = k === "off" ? { live_chime: false } : { live_chime: true, live_chime_sound: k };
    S.settings = { ...S.settings, ...body };
    draw();
    api("POST", "/api/settings", body).then(x => { S.settings = x; }).catch(e => { toast(e.message); });
  });
  draw();
}
async function settingsVoice(pane, keys) {
  const note = document.createElement("div"); note.className = "set-desc set-lead";
  note.textContent = "Talk with a session (⌘⇧V or the blue bars by Send): what you ask becomes a request, and the answer is spoken back. A change here applies to the next call.";
  pane.appendChild(note);
  apiKeyRow(pane, "openai", "Tried in this order: if one is refused (a bad key, out of quota, rate-limited), the call uses the next. Kept on this machine (a 0600 file in Orbit's state folder), never shown again, sent only to OpenAI.");
  apiKeyRow(pane, "gemini", "For Gemini Live (Voice provider: Gemini): AI Studio → API Keys. A paid key (a billing account: a Google AI Pro / Ultra plan's monthly credits pay first) keeps calls out of Google's training. Tried in this order; kept on this machine, sent only to Google.");
  voiceUsage(pane);
  let o;
  try { o = await api("GET", "/api/live/options"); }
  catch (e) { const d = document.createElement("div"); d.className = "set-desc"; d.textContent = e.message; pane.appendChild(d); return; }
  if (!pane.isConnected) return;
  const st = () => S.settings || {};
  const put = (k, v) => api("POST", "/api/settings", { [k]: v }).then(x => { S.settings = x; }).catch(e => toast(e.message));
  const cap = w => w[0].toUpperCase() + w.slice(1);
  setHeading(pane, "Voice");
  const gem = st().live_provider === "gemini", redraw = () => pane.closest(".settings-modal")?.querySelector('[data-sec="voice"]')?.click();
  keys.push(segmented(setRow(pane, "Provider", "Whose voice model. GPT Live: OpenAI ($0.05 a minute, $0.02 in standby; the phone's app holds the call itself). Gemini Live: Google (about $0.005 a minute heard, $0.018 spoken; a Gemini API key above). With Gemini this Mac holds the call and relays the audio. Dictation stays OpenAI's."), {
    value: gem ? "gemini" : "openai", onChange: v => put("live_provider", v).then(redraw),
    options: [{ value: "openai", label: "GPT Live", title: "OpenAI gpt-live" }, { value: "gemini", label: "Gemini Live", title: "Google gemini-4-live" }] }));
  if (!gem) keys.push(dropdown(setRow(pane, "Model", "Which GPT Live. 1.2: the newest, and it can see (Video in a call shows it your camera or screen, $0.02 a minute more while shown). A change applies from the next call."), {
    value: st().live_model || o.models[0], onChange: v => put("live_model", v),
    options: o.models.map(m => ({ value: m, label: m + (LIVE_MODEL_ABOUT[m] ? ` · ${LIVE_MODEL_ABOUT[m]}` : "") })) }));
  if (gem) {
    keys.push(dropdown(setRow(pane, "Gemini model", "Gemini 4 Live is Google's latest."), {
      value: st().live_gemini_model || "gemini-4-live", onChange: v => put("live_gemini_model", v),
      options: ["gemini-4-live", "gemini-3.8-live", "gemini-3.1-flash-live-preview"].map(m => ({ value: m, label: m })) }));
    keys.push(dropdown(setRow(pane, "Gemini voice", "Its prebuilt voices (Gemini 4 Live has many more; these are the classic ones)."), {
      value: st().live_gemini_voice || "", onChange: v => put("live_gemini_voice", v),
      options: [{ value: "", label: "The model's own" }, ...["Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"].map(v => ({ value: v, label: v }))] }));
  }
  const vrow = setRow(pane, gem ? "GPT Live voice" : "Voice", "How it sounds: hover a voice in the list (or ↑↓) to hear it; ▶ plays the one chosen. The first ten speak many languages; the others have the language and accent shown. A preview is made once, then kept.");
  const vdd = dropdown(vrow, {
    value: st().live_voice || "marin", onChange: v => put("live_voice", v),
    onSel: v => voicePreview(v, 350), onClose: () => voicePreview(null),
    options: o.voices.map(v => ({ value: v.name, label: cap(v.name) + (v.about ? ` · ${v.about}` : "") })) });
  keys.push(vdd);
  const pv = document.createElement("button");
  pv.type = "button"; pv.className = "ibtn sm vplay"; pv.title = "Hear this voice"; pv.innerHTML = I("play", 13);
  pv.addEventListener("click", () => voicePreview(vdd.get(), 0, true));
  vrow.prepend(pv);
  const pst = document.createElement("span"); pst.className = "vpst set-desc"; vrow.prepend(pst);
  VPREV.status = pst;
  keys.push(dropdown(setRow(pane, "Language", "What it speaks. “The language I speak” follows you."), {
    value: st().live_language || "auto", onChange: v => put("live_language", v),
    options: Object.keys(o.languages).map(k => ({ value: k, label: VOICE_LANG_LABEL[k] || o.languages[k] })) }));
  keys.push(segmented(setRow(pane, "Results", "How much of an agent's answer it says. The full answer is always in the card."), {
    value: st().live_detail || "brief", onChange: v => put("live_detail", v),
    options: [{ value: "brief", label: "Brief", title: "The takeaway in one to three sentences" },
              { value: "detailed", label: "Detailed", title: "A few sentences with the key details" }] }));
  toggleSwitch(setRow(pane, "Say when a task starts", "A short “on it” when it hands your request to the agent. Off: quiet until there is something to say."), {
    on: !!st().live_ack, label: "Say when a task starts", onChange: on => put("live_ack", on) });
  toggleSwitch(setRow(pane, "Open the session it switches to", "When the call switches or transfers to another session (“切到 X”), that session comes to the front, here and on the phone. Off: the call goes on with it; the screen stays where it is."), {
    on: !!st().live_switch_focus, label: "Open the session it switches to", onChange: on => put("live_switch_focus", on) });
  chimeChooser(setRow(pane, "Sound", "Orbit's sound when the call is connected and listening (speak then): three notes rising; falling when it ends. Click to hear it.", { stack: true }), st);
  setHeading(pane, "Dictation");
  keys.push(segmented(setRow(pane, "Clean-up", "Dictating (an input's microphone, or its key below): what goes in the input. Your corrections (“Wednesday, no, Thursday”) are applied and fillers dropped; ⌘Z after gives back the words as said. Transcribed by OpenAI gpt-transcribe ($0.0045 a minute) with your session's terms, cleaned up by gpt-6-luna."), {
    value: st().live_dictate || "light", onChange: v => put("live_dictate", v),
    options: [{ value: "raw", label: "As said", title: "The transcript, not cleaned up" },
              { value: "light", label: "Clean", title: "Corrections applied, fillers out, punctuation; the sentences as said" },
              { value: "rewrite", label: "Reorganize", title: "Also clear sentences, and a list when you list things" }] }));
  if (typeof dictTouch === "function" && dictTouch())  // (a phone, a tablet: its own choice, off by default; dictate.js)
    toggleSwitch(setRow(pane, "Sounds", "A short tick as it starts listening and as it stops. On this device only: off by default on a phone or tablet (you look at it as you tap), on on a computer."), {
      on: !!LS.get("dictSound", false), label: "Dictation sounds", onChange: on => LS.set("dictSound", on) });
  else
    toggleSwitch(setRow(pane, "Sounds", "A short tick as it starts listening and as it stops, as Typeless (lighter than a call's). On a computer; a phone or tablet has its own, off by default."), {
      on: st().live_dictate_sound !== false, label: "Dictation sounds", onChange: on => put("live_dictate_sound", on) });
  dictWords(setRow(pane, "Your words", "What the transcriber should know: the words you give here (names, jargon), and what it learns as you go: the technical words of what you send, and your fixes to a dictated text before you send it (heard → meant, applied the next time). Kept on this Mac.", { stack: true }));
  setHeading(pane, "Keys");
  keyRecorder(setRow(pane, "Dictate", "Held: talk while it is down; tapped: until it is pressed again. In any input; an input's microphone does the same. Right ⌥ by default; a key with ⌘ ⌃ ⌥ ⇧, a right-hand one alone, two or more of them alone (⌃⌥⇧: hold them and let go), or fn alone (the Mac app; macOS's Keyboard → Press 🌐 key to: Do Nothing). + Add: another key, any of them works."), "dictate");
  keyRecorder(setRow(pane, "Voice call", "Starts a call with the session in front; in a call, from anywhere, hangs it up. Modifiers alone: a tap of them. + Add: another key."), "voice");
  setHeading(pane, "Listening and cost");
  keys.push(dropdown(setRow(pane, "Standby after", "With nothing said either way for this long, it rests: $0.02 a minute instead of $0.05. Speaking wakes it (the first reply after is a little slower)."), {
    value: String(st().live_idle_s ?? 30), onChange: v => put("live_idle_s", +v),
    options: [10, 20, 30, 45, 60].map(n => ({ value: String(n), label: `${n} seconds${n === 30 ? " (default)" : ""}` }))
      .concat([{ value: "0", label: "Never (always active)" }]) }));
  keys.push(dropdown(setRow(pane, "Hang up after", "With nothing said either way for this long, the call ends by itself: one left on by mistake (the phone in a pocket) costs $1.20 an hour in standby. Not while a request it started is still running."), {
    value: String(st().live_hangup_min ?? 10), onChange: v => put("live_hangup_min", +v),
    options: [3, 5, 10, 15, 30, 60].map(n => ({ value: String(n), label: `${n} minutes${n === 10 ? " (default)" : ""}` }))
      .concat([{ value: "0", label: "Never" }]) }));
  keys.push(dropdown(setRow(pane, "End of what you say", "A pause this long ends your request: it goes to the agent then, with everything you said until then. The voice model may hand a task over at a shorter pause; Orbit waits this long. Longer: room to think mid-sentence; shorter: the agent starts sooner."), {
    value: String(st().live_turn_pause ?? 1.5), onChange: v => put("live_turn_pause", +v),
    options: [0.8, 1, 1.2, 1.5, 2, 2.5, 3, 4].map(n => ({ value: String(n), label: `${n} s${n === 1.5 ? " (default)" : ""}` })) }));
  if (!gem) keys.push(segmented(setRow(pane, "Answers when you pause", "How soon GPT Live takes its turn when you stop talking. Patient: it waits longer, room to think mid-sentence (fewer interruptions); Quick: it answers sooner. From the next call."), {
    value: st().live_eagerness || "medium", onChange: v => put("live_eagerness", v),
    options: [{ value: "low", label: "Patient", title: "speech_eagerness low" }, { value: "medium", label: "Normal", title: "speech_eagerness medium (the default)" },
              { value: "high", label: "Quick", title: "speech_eagerness high" }] }));
  keys.push(segmented(setRow(pane, "Wake on", "How clear speech must be to wake it from standby. “Clear speech” ignores more background noise."), {
    value: String(st().live_wake ?? 0.5), onChange: v => put("live_wake", +v),
    options: [{ value: "0.3", label: "Quiet speech" }, { value: "0.5", label: "Normal" }, { value: "0.7", label: "Clear speech" }] }));
  setHeading(pane, "Context");
  toggleSwitch(setRow(pane, "Start with the session's recent work", "Its last three requests and answers, so you can ask about them right away."), {
    on: st().live_context !== false, label: "Start with the session's recent work", onChange: on => put("live_context", on) });
  const ctl = setRow(pane, "Your instructions", "Added after Orbit's own: a manner, words to use or avoid, what to call you. They cannot turn off handing work to the agent.", { stack: true });
  ctl.innerHTML = `<textarea class="fin vprompt" rows="4" spellcheck="false" maxlength="${o.prompt_max}" placeholder="e.g. Keep it casual. Spell out file names. Call me by my first name."></textarea><div class="vcount set-desc"></div>`;
  const ta = ctl.querySelector("textarea"), cnt = ctl.querySelector(".vcount");
  ta.value = st().live_prompt || "";
  let saved = ta.value, tm = 0;
  const count = () => { cnt.textContent = `${ta.value.length} / ${o.prompt_max}${ta.value !== saved ? " · saving…" : ""}`; };
  const save = () => { clearTimeout(tm); if (ta.value === saved) return; const v = ta.value; put("live_prompt", v).then(() => { saved = v; count(); }); };
  ta.addEventListener("input", () => { count(); clearTimeout(tm); tm = setTimeout(save, 800); });
  ta.addEventListener("blur", save);
  ta.addEventListener("keydown", e => { if (e.key !== "Escape" && e.key !== "Tab") e.stopPropagation(); });  // (typing here is not a Settings shortcut)
  count();
}
/* A font row: the font in use (shown in itself); a click opens the list under the row: presets, then every installed
   family, each shown in itself; typing filters, ↑↓ (^N ^P) pick, ⏎ or Esc closes. One list open at a time. */
function fontPicker(pane, keys, { label, desc, key, mono = false, inherit = "", cjk = false }) {
  const stack = cjk ? (n => `${quoteFont(n)},var(--font)`) : mono ? monoStack : fontStack, presets = mono ? MONO_PRESETS : FONT_PRESETS;
  const ctl = setRow(pane, label, desc);
  const row = ctl.closest(".set-row");
  let cur = readPrefs()[key], rows = [];
  const shown = n => n === "" ? inherit : cjk && n === "Orbit CJK" ? "Noto Sans SC · built in" : (FONT_LABELS[n] || n);
  ctl.innerHTML = `<button type="button" class="dd fontbtn"></button>`;
  const btn = ctl.querySelector("button");
  const drawBtn = () => {
    btn.innerHTML = `<span class="ddv">${esc(shown(cur))}</span>${I("caret", 12)}`;
    btn.style.fontFamily = cur === "" ? "var(--font)" : stack(cur);
  };
  const box = document.createElement("div"); box.className = "fontbox"; box.hidden = true;
  box.innerHTML = `<input class="fin fontq" placeholder="Filter fonts…" spellcheck="false" autocomplete="off"><div class="fontlist" tabindex="-1"></div>`;
  row.after(box);
  const q = box.querySelector("input"), list = box.querySelector(".fontlist");
  const draw = (scroll = true) => {
    const f = q.value.trim();
    const builtin = Object.keys(BUILTIN_FONTS).filter(n => !mono || BUILTIN_FONTS[n].mono);  // (a text font may be monospaced: notes)
    const names = cjk ? ["", "Orbit CJK", null, ...(FONTS || []).filter(n => CJK_FAMILY.test(n))]  // (Chinese families only)
      : [...(inherit ? [""] : []), ...builtin, ...Object.keys(presets).filter(n => !BUILTIN_FONTS[n]), null,
         ...(FONTS || []).filter(n => !presets[n] && !BUILTIN_FONTS[n] && (!mono || !FONT_PRESETS[n]))];
    rows = names.filter(n => n === null ? !f : !f || fuzzy(f, shown(n)) >= 0);
    list.innerHTML = rows.map((n, i) => n === null ? `<div class="sep"></div>` :
      `<div class="fr${n === cur ? " sel" : ""}" data-i="${i}" style="font-family:${esc(n === "" ? "var(--font)" : stack(n))}">${esc(shown(n))}${cjk && n ? " · 中文字体" : ""}</div>`).join("")
      + (FONTS === null ? `<div class="fr muted">Loading the installed fonts…</div>` : "");
    const sel = list.querySelector(".fr.sel");
    if (sel && scroll) sel.scrollIntoView({ block: "nearest" });
  };
  const pick = n => { if (n === null || n === undefined) return; cur = n; setPref(key, n); drawBtn(); draw(); };
  const open = on => {
    if (on) document.querySelectorAll(".set-pane .fontbox").forEach(b => { if (b !== box) b.hidden = true; });
    box.hidden = !on;
    if (on) {
      q.value = ""; draw(); q.focus();
      if (!FONTS) api("GET", "/api/fonts").then(d => { FONTS = d.families || []; if (!box.hidden) draw(); }).catch(() => { FONTS = []; draw(); });
    }
  };
  btn.addEventListener("click", () => open(box.hidden));
  list.addEventListener("mousedown", e => { const r = e.target.closest(".fr[data-i]"); if (r) { e.preventDefault(); pick(rows[+r.dataset.i]); } });
  q.addEventListener("input", () => { draw(); const first = rows.find(n => n !== null); if (q.value.trim() && first !== undefined) pick(first); });
  const move = d => {
    const r = rows.filter(n => n !== null); if (!r.length) return;
    let k = r.indexOf(cur);
    k = d === "home" ? 0 : d === "end" ? r.length - 1 : Math.max(0, Math.min(r.length - 1, (k < 0 ? 0 : k) + d));
    pick(r[k]);
  };
  keys.push({ isOpen: () => document.activeElement === q, onKey: (e, c) => {
    if (c === "Escape" || c === "Enter") { open(false); btn.focus(); return true; }
    const m = { ArrowDown: 1, ArrowUp: -1, "C:KeyN": 1, "C:KeyP": -1, PageDown: 6, PageUp: -6, "AS:Comma": "home", "AS:Period": "end" }[c];
    if (m === undefined) return false;
    move(m); return true;
  } });
  drawBtn();
}
function settingsAppearance(pane, keys) {
  const p = readPrefs();
  const redraw = () => pane.closest(".settings-modal")?.querySelector('[data-sec="appearance"]')?.click();
  segmented(setRow(pane, "Theme", "Orbit's colours (light or dark with the system), or a cat's: its colours, rounder, the cat as the logo, always light. Named after your cat once you give its name."), {
    options: [{ value: "", label: "Default" }, ...Object.entries(THEMES).map(([k, t]) => ({ value: k, label: String(p.petName || "").trim() || t.label }))],
    value: THEMES[p.theme] ? p.theme : "", onChange: v => { setPref("theme", v); redraw(); } });
  if (THEMES[p.theme]) {
    const nm = setRow(pane, "The cat's name", "The theme's name here, and the logo's when the pointer rests on it.");
    nm.innerHTML = `<input type="text" class="fin" style="width:180px" maxlength="24" placeholder="${esc(THEMES[p.theme].label)}" spellcheck="false">`;
    const inp = nm.querySelector("input"); inp.value = p.petName || "";
    inp.addEventListener("input", () => setPref("petName", inp.value.trim()));
    inp.addEventListener("change", redraw);  // (the theme's button takes the name)
  }
  segmented(setRow(pane, "Text weight", "The whole app, every weight together (bold stays as much bolder). Thin and Light draw thinner antialiased strokes; Regular is the system's smoothing."), {
    options: [{ value: "thin", label: "Thin" }, { value: "light", label: "Light" }, { value: "regular", label: "Regular" },
              { value: "medium", label: "Medium" }, { value: "bold", label: "Bold" }],
    value: p.weight === "full" ? "regular" : p.weight, onChange: v => setPref("weight", v) });
  segmented(setRow(pane, "Reading width", "The conversation and its input: a centred column of a comfortable line length, or the whole pane."), {
    options: [{ value: "", label: "Comfortable" }, { value: "full", label: "Full" }], value: p.readWidth || "", onChange: v => setPref("readWidth", v) });
  toggleSwitch(setRow(pane, "Group colour on every tab", "A coloured group's tabs wear a light tint of its colour at the top of the page. Its home, the group pill and its row in the left panel keep their colour either way."), {
    on: p.groupTint !== false, label: "Group colour on every tab", onChange: on => { setPref("groupTint", on); renderTabs(); } });
  setHeading(pane, "Fonts");
  fontPicker(pane, keys, { label: "Interface font", desc: "Menus, lists, tabs, the status bar.", key: "uiFont" });
  sizeControl(setRow(pane, "Interface size", "Menus, lists, tabs, the status bar, dialogs, Settings."), { value: p.uiSize, dflt: PREFS_DEFAULT.uiSize, lo: UI_SIZE[0], hi: UI_SIZE[1], onChange: v => setPref("uiSize", v) });
  fontPicker(pane, keys, { label: "Conversation font", desc: "Answers, requests and the input.", key: "readFont", inherit: "Same as interface" });
  sizeControl(setRow(pane, "Conversation size", "Answers and requests."), { value: p.readSize, dflt: PREFS_DEFAULT.readSize, onChange: v => setPref("readSize", v) });
  fontPicker(pane, keys, { label: "Note font", desc: "Notes and Markdown files.", key: "noteFont" });
  sizeControl(setRow(pane, "Note size", "Notes and Markdown files."), { value: p.noteSize, dflt: PREFS_DEFAULT.noteSize, onChange: v => setPref("noteSize", v) });
  fontPicker(pane, keys, { label: "Code font", desc: "Code files, code in answers and notes (and the terminal, when set below).", key: "codeFont", mono: true });
  fontPicker(pane, keys, { label: "Chinese font", desc: "The Chinese in every font above (their Latin stays theirs): PingFang SC by default; Each font's own keeps each font's.", key: "cjkFont", cjk: true, inherit: "Each font's own" });
  sizeControl(setRow(pane, "Code size", "Code files, code in answers (1 px smaller), and the terminal when it uses the code font."), { value: p.codeSize, dflt: PREFS_DEFAULT.codeSize, onChange: v => setPref("codeSize", v) });
  const tf = setRow(pane, "Terminal font", "The ⌘J terminal: the font, size and spacing of iTerm's default profile (where that font is installed), or the code font.");
  keys.push(dropdown(tf, { value: p.termFont === "code" ? "code" : "iterm",
    options: [{ value: "iterm", label: "Like iTerm" }, { value: "code", label: "The code font" }], onChange: v => setPref("termFont", v) }));
  itermFont().then(f => {  // which font that is, in the description
    const d = tf.closest(".set-row").querySelector(".set-desc");
    if (d) d.textContent = f ? `The ⌘J terminal: like iTerm's default profile (${f.profile ? f.profile + ": " : ""}${f.font} ${f.size}), or the code font.`
      : "The ⌘J terminal: like iTerm's default profile (not found here: the code font), or the code font.";
  });
  const reset = setRow(pane, "Defaults", "Every setting above back to Orbit's. Its fonts are built in (Inter, Inconsolata), except the conversation's Consolas (Microsoft's: it cannot be shipped); where it is not installed, Inconsolata, made after it, takes its place.");
  reset.innerHTML = `<button type="button" class="btn sm">Reset</button>`;
  reset.querySelector("button").addEventListener("click", () => {
    LS.set("prefs", { v: PREFS_V }); applyPrefs(); toast("Appearance: Orbit's defaults");
    const nav = pane.closest(".settings-modal"); if (nav) nav.querySelector('[data-sec="appearance"]').click();  // (drawn again)
  });
  const pv = document.createElement("div"); pv.className = "set-preview";
  pv.innerHTML = `Highlight Tracking — the quick brown fox jumps · 中文混排：本周重点 3 件事 · <code>CAP = 1.10</code>`;
  pane.appendChild(pv);
}
/* Features still being tried (a page hidden until asked for): each off until turned on here, for every screen of this
   server (the phone too). The page hidden again, all of them are off, whatever is set here. Off, what was made
   with one stays (its requests are the session's), only nothing new is made. */
function settingsExperimental(pane) {
  const st = () => S.settings || {};
  const put = (k, v) => api("POST", "/api/settings", { [k]: v }).then(s => { S.settings = s; }).catch(e => toast(e.message));
  const note = document.createElement("p"); note.className = "set-desc"; note.style.margin = "0 0 12px";
  note.textContent = "Features still being tried.";
  pane.appendChild(note);
  toggleSwitch(setRow(pane, "Ask Anywhere", "Select text in an answer, a Markdown file or a PDF → Ask (beside Quote, ⌘E → Ask here, the phone's pill): the session answers where the text is (under it in an answer; written into the file as a callout; a PDF's in its notes). The conversation keeps one folded line. Off: no Ask; what was asked stays."), {
    on: !!st().exp_ask, label: "Ask Anywhere", onChange: on => put("exp_ask", on) });
}
/* The Experimental page shown (and Settings opened on it) or hidden again (every experimental feature off). */
function toggleExperimental() {
  const on = !(S.settings && S.settings.experimental);
  api("POST", "/api/settings", { experimental: on }).then(s => {
    S.settings = s;
    if (modal && modal.kind === "settings") closeModal();
    if (on) settingsDialog("experimental");
    else toast("Experimental features off");
  }).catch(e => toast(e.message));
}
function settingsAbout(pane) {
  const here = ["127.0.0.1", "localhost"].includes(location.hostname) ? `this Mac (${location.host})` : location.host;
  const sv = setRow(pane, "Orbit server", `The backend this window shows: ${esc(here)}. Agents keep running when the app closes.`);
  api("GET", "/api/version").then(v => { sv.textContent = v.version; }).catch(() => {});
  if (inApp()) {
    const c = setRow(pane, "Connect to another server", "Show an orbit server on another machine (its URL, from Copy URL there), or this Mac's again.");
    c.innerHTML = `<button type="button" class="btn sm">Connect…</button>`;
    c.querySelector("button").addEventListener("click", () => { closeModal(); connectServer(); });
  }
  setRow(pane, "Notes folder", S.vault ? esc(tilde(S.vault)) : "Not set.");
  setRow(pane, "Agents", esc((S.harnesses || []).map(h => h.label).join(" · ") || "—"));
}

/* ---------- the dialog */
function settingsDialog(section = LS.get("settingsSection", "general")) {
  if (modal && modal.kind === "settings") { closeModal(); return; }
  const prev = document.activeElement;
  const back = document.createElement("div"); back.className = "backdrop";
  const box = document.createElement("div"); box.className = "settings-modal"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Settings");
  box.innerHTML = `<nav class="set-nav"><button type="button" class="set-close" data-close title="Close (Esc)">${I("x", 14)}</button>
      ${settingsSections().map(s => `<button type="button" class="set-item" data-sec="${s.id}">${I(s.icon, 15)}<span>${esc(s.label)}</span></button>`).join("")}</nav>
    <section class="set-main"><h2 class="set-title"></h2><div class="set-pane"></div></section>`;
  const pane = box.querySelector(".set-pane");
  let keys = [], cur = null;
  const show = (id, focusNav = false) => {
    const secs = settingsSections(), s = secs.find(x => x.id === id) || secs[0];
    keys.forEach(k => k.closeList && k.closeList());
    cur = s.id; keys = []; LS.set("settingsSection", cur);
    box.querySelectorAll(".set-item").forEach(b => { const on = b.dataset.sec === cur; b.classList.toggle("on", on); b.tabIndex = on ? 0 : -1; });
    box.querySelector(".set-title").textContent = s.label;
    pane.innerHTML = ""; pane.scrollTop = 0;
    s.render(pane, keys);
    if (focusNav) box.querySelector(".set-item.on").focus();
  };
  box.addEventListener("click", e => {
    const it = e.target.closest("[data-sec]");
    if (it) show(it.dataset.sec, true);
    else if (e.target.closest("[data-close]")) closeModal();
  });
  back.addEventListener("mousedown", e => { e.preventDefault(); closeModal(); });
  const focusables = () => [...box.querySelectorAll("input, button, [tabindex='0']")].filter(el => el.offsetParent !== null && el.tabIndex !== -1);
  const trap = e => { if (!box.contains(e.target) && !e.target.closest(".menu")) { e.stopPropagation(); (focusables()[0] || box).focus(); } };
  document.addEventListener("focusin", trap, true);
  document.body.append(back, box);
  openModal({
    kind: "settings",
    restore: () => { if (prev && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true }); },
    teardown: () => { document.removeEventListener("focusin", trap, true); keys.forEach(k => k.closeList && k.closeList()); back.remove(); box.remove(); },
    close: () => closeModal(),
    onKey(e, combo) {
      const open = keys.find(k => k.isOpen && k.isOpen());
      if (open && open.onKey && open.onKey(e, combo)) return true;
      if (combo === "Escape" || combo === "M:Comma") { closeModal(); return true; }
      const ae = document.activeElement;
      if (ae && ae.classList.contains("set-item")) {  // the sidebar: ↑↓ (⌃N / ⌃P) pick a section
        const d = { ArrowDown: 1, ArrowUp: -1, "C:KeyN": 1, "C:KeyP": -1 }[combo];
        if (d) { const secs = settingsSections(), i = secs.findIndex(s => s.id === cur); show(secs[(i + d + secs.length) % secs.length].id, true); return true; }
        if (combo === "Enter" || combo === "ArrowRight") { (focusables().find(el => pane.contains(el)) || ae).focus(); return true; }
      }
      if (combo === "Tab" || combo === "S:Tab") {
        const fs = focusables(); if (!fs.length) return true;
        const i = fs.indexOf(ae);
        fs[(i + (combo === "Tab" ? 1 : -1) + fs.length) % fs.length].focus();
        return true;
      }
      return false;
    },
  });
  show(section, true);
}
