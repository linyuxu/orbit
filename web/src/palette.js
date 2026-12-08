"use strict";
/* ===================================================================== Commands (⌘⇧P; on a tablet the ⌘ button)
   Every action Orbit has, by name: the shortcut table's rows (commands.js SHORTCUTS, one entry per key where a row has
   several; a row's fifth item names it, else its text up to the first "(" or ":"), the ⋯ menu's items. A tap or ⏎ runs one; the last used come first; each shows its key,
   so a keyboard user learns it here. On a touch screen the search field brings up the on-screen keyboard only once it
   is tapped (it would cover half the list). */
const KEY_SYM = { C: "⌃", A: "⌥", S: "⇧", M: "⌘" };
const KEY_NAME = { BracketLeft: "[", BracketRight: "]", Backslash: "\\", Slash: "/", Comma: ",", Period: ".", Minus: "-",
  Equal: "=", Backquote: "`", Semicolon: ";", Quote: "'", Enter: "⏎", Escape: "Esc", Space: "Space", Tab: "⇥" };
/* "MS:BracketLeft" → "⇧⌘[" (macOS's order: ⌃⌥⇧⌘) */
function comboText(c) {
  const [m, k] = c.includes(":") ? c.split(":") : ["", c];
  return "CASM".split("").filter(x => m.includes(x)).map(x => KEY_SYM[x]).join("") + (KEY_NAME[k] || k.replace(/^(Key|Digit)/, ""));
}
const keySig = k => [...String(k || "")].sort().join("");  // (⌘⌃S and ⌃⌘S are one key)
/* A table row's text → a name and the rest: "Open: finder with …" → "Open", "finder with …". */
function cmdSplit(d) {
  const at = [" (", ": ", " · "].map(t => d.indexOf(t)).filter(i => i >= 3);
  if (!at.length) return [d, ""];
  const i = Math.min(...at);
  let rest = d.slice(i).trim();
  if (rest.startsWith("(") && rest.endsWith(")") && rest.indexOf(")") === rest.length - 1) rest = rest.slice(1, -1);
  else rest = rest.replace(/^[:·]\s*/, "");
  return [d.slice(0, i), rest];
}
function paletteCommands() {
  const out = [], names = new Set(), keys = new Set();
  const add = (group, label, detail, key, run) => {
    if (typeof run !== "function" || names.has(label) || (key && keys.has(keySig(key)))) return;
    names.add(label); if (key) keys.add(keySig(key));
    out.push({ group, label, detail, key, run });
  };
  for (const [g, rows] of SHORTCUTS) for (const [k, desc, combo, fn, labels] of rows) {
    if (!combo || combo === "MS:KeyP") continue;
    if (Array.isArray(combo)) {
      if (!labels) continue;  // (⌃⌥HJKL: a panel's edge, dragged by hand on a touch screen)
      combo.forEach((c, i) => add(g, labels[i], "", comboText(c), fn[i]));
    } else {
      const [name, rest] = typeof labels === "string" ? [labels, cmdSplit(desc)[1]] : cmdSplit(desc);  // (a row may name itself)
      add(g, name, rest, /^[⌘⌃⌥⇧]/.test(k) ? k : comboText(combo), fn);
    }
  }
  if (!EMBED) add("Panels", "Close every panel beside the main one", "", "⌃X 1", onlyMain);
  if (!EMBED && onPhone()) add("App", "Phone layout", "back to the phone's own page (this one is the desktop's, chosen there)", "", phoneLayout);
  for (const it of moreItems()) if (it && it.run && !it.disabled && !it.sub) add("More", it.label, "", it.key || "", it.run);
  return out;
}
const PAL_RECENT = "cmdRecent";
function commandPalette() {
  if (modal && modal.kind === "palette") { closeModal(); return; }
  const all = paletteCommands();
  let shown = [], cur = 0, list = null, inp = null;
  const run = c => {
    LS.set(PAL_RECENT, [c.label, ...LS.get(PAL_RECENT, []).filter(x => x !== c.label)].slice(0, 8));
    closeModal(); c.run();
  };
  dialog({ title: "Commands", ok: "", cancel: "Close", wide: true, kind: "palette",
    fields: [{ key: "q", label: "", placeholder: "Search commands · ↑↓ ⏎ runs" }],
    render(fbox, ctl) {
      inp = ctl.q.focusEl;
      inp.setAttribute("data-own-enter", "");
      if (document.body.classList.contains("touch")) {  // (no on-screen keyboard until the field is tapped)
        inp.setAttribute("inputmode", "none");
        inp.addEventListener("click", () => { if (inp.getAttribute("inputmode") === "none") { inp.removeAttribute("inputmode"); inp.blur(); inp.focus(); } });
      }
      list = document.createElement("div"); list.className = "palette";
      fbox.appendChild(list);
      const draw = () => {
        const q = inp.value.trim();
        let groups;
        if (q) {
          const hits = all.map(c => ({ c, sc: fuzzy(q, `${c.label} ${c.key} ${c.group}`) })).filter(x => x.sc >= 0).sort((a, b) => b.sc - a.sc).map(x => x.c);
          groups = [["", hits]];
        } else {
          const rec = LS.get(PAL_RECENT, []).map(l => all.find(c => c.label === l)).filter(Boolean).slice(0, 5);
          const by = new Map();
          for (const c of all) { if (!by.has(c.group)) by.set(c.group, []); by.get(c.group).push(c); }
          groups = [...(rec.length ? [["Recent", rec]] : []), ...by];
        }
        shown = [];
        list.innerHTML = groups.map(([g, cs]) => (g ? `<h4>${esc(g)}</h4>` : "") + cs.map(c => {
          const n = shown.push(c) - 1;
          return `<div class="cr${n === cur ? " sel" : ""}" data-n="${n}"><span class="cl"><span class="cn">${esc(c.label)}</span>${c.detail ? `<small>${esc(c.detail)}</small>` : ""}</span>${c.key ? `<kbd>${esc(c.key)}</kbd>` : ""}</div>`;
        }).join("")).join("") || `<div class="pempty">No command matches “${esc(q)}”.</div>`;
        cur = Math.max(0, Math.min(cur, shown.length - 1));
        const el = list.querySelector(".cr.sel"); if (el) el.scrollIntoView({ block: "nearest" });
      };
      inp.addEventListener("input", () => { cur = 0; draw(); });
      list.addEventListener("mousedown", e => e.preventDefault());
      list.addEventListener("click", e => { const r = e.target.closest(".cr[data-n]"); if (r && shown[+r.dataset.n]) run(shown[+r.dataset.n]); });
      ctl.q = { ...ctl.q, isOpen: () => true, onKey: (e, c) => {
        const mv = { ArrowDown: 1, ArrowUp: -1, "C:KeyN": 1, "C:KeyP": -1, PageDown: 8, PageUp: -8 }[c];
        if (mv) { cur = Math.max(0, Math.min(shown.length - 1, cur + mv)); draw(); return true; }
        if (c === "Enter") { if (shown[cur]) run(shown[cur]); return true; }
        return false;
      } };
      draw();
    } });
}
