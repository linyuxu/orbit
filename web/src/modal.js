"use strict";
/* ===================================================================== focus */
/* A side tab never takes the keyboard on its own: it focuses only once the parent has focused its frame. */
function mayFocus() {
  if (!EMBED) return true;
  try { return !window.frameElement || parent.document.activeElement === window.frameElement; } catch { return true; }
}
function focusMain() {
  if (!mayFocus()) return;
  if (xOn()) { $("#xbody").focus({ preventScroll: true }); return; }
  if (EMBED_REVIEW) { $("#rvbody").focus({ preventScroll: true }); return; }
  if (isWebTab(S.file)) { const fr = WEB_FRAMES.get(S.file); if (fr) fr.focus(); return; }  // a site: its frame
  if (S.file) { const ed = EDITORS.get(S.file); if (ed && ed.ed) ed.ed.focus(); else FOCUS_ON_LOAD = S.file; return; }  // (still loading: once it is)
  if (cur()) input.focus({ preventScroll: true });
  else conv.focus({ preventScroll: true });
}
function focusPlace() {
  const a = document.activeElement;
  return a === input ? "input" : a === conv ? "conv" : panelFocused() ? "left" : sideFocused() ? "side" : S.file ? "editor" : "other";
}
setInterval(() => {
  if (document.hidden || EMBED) return;
  const k = tabKey(), w = sideFocused() ? "side" : mainFocused() ? "main" : null;
  if (k && w) S.tabFocus[k] = w;
  LS.set("focus", focusPlace()); saveUi();
}, 1000);

/* ===================================================================== modal layer: dialogs, menus, dropdowns */
let modal = null;
function openModal(m) {
  if (typeof hideTip === "function") hideTip();  // a tooltip never covers a menu or a dialog
  if (modal) closeModal();
  modal = m;
}
/* The app shell asks before it runs a native shortcut (⌘⇧R, ⌘1, menu items): a dialog here or in the side tab owns
   every key, so native shortcuts wait too. */
/* ⌘Z / ⌘⇧Z from the app shell: an editor (CodeMirror) undoes in its own history; a text field natively; the side tab
   and the shell get theirs. */
window.deskUndo = (redo = false) => {
  if (!EMBED && sideFocused()) { try { const w = sideFrame().contentWindow; if (w.deskUndo) return w.deskUndo(redo); } catch {} }
  const ae = document.activeElement;
  if (!ae || (typeof shellFocused === "function" && shellFocused())) return;
  if (ae.closest && ae.closest(".cm-editor")) {
    ae.dispatchEvent(new KeyboardEvent("keydown", { key: "z", code: "KeyZ", metaKey: true, shiftKey: redo, bubbles: true, cancelable: true }));
    return;
  }
  if (ae.matches && ae.matches("input, textarea")) document.execCommand(redo ? "redo" : "undo");
};
window.deskModal = () => {
  if (modal) return true;
  try { const w = !EMBED && sideFrame() && sideFrame().contentWindow; return !!(w && w.deskModal && w.deskModal()); } catch { return false; }
};
function closeModal() {
  const m = modal; modal = null;
  if (m) { m.teardown(); if (m.restore) m.restore(); }
}
function dialog({ title, body = "", fields = [], ok = "OK", danger = false, wide = false, validate, render, kind = "dialog", cancel = "Cancel", extra = [], hint = "", focus = "", busy = "" }) {
  return new Promise(resolve => {
    const prev = document.activeElement;
    const back = document.createElement("div"); back.className = "backdrop";
    const box = document.createElement("div"); box.className = "dialog" + (wide ? " " + (wide === true ? "wide" : wide) : "");
    box.setAttribute("role", "dialog");
    box.innerHTML = `<div class="title">${esc(title)}</div>${body ? `<div class="body">${esc(body)}</div>` : ""}
      <div class="fields"></div><div class="error"></div>
      <div class="btns">${hint ? `<span class="hintl">${esc(hint)}</span>` : ""}<button class="btn" data-cancel>${esc(cancel)}</button>${extra.map((x, i) => `<button class="btn" data-extra="${i}">${esc(x.label)}</button>`).join("")}${ok ? `<button class="btn ${danger ? "danger" : "primary"}" data-ok>${esc(ok)}</button>` : ""}</div>`;
    const fbox = box.querySelector(".fields");
    const ctl = {};
    for (const f of fields) {
      const wrap = document.createElement("div"); wrap.className = "field";
      wrap.innerHTML = f.label ? `<label>${esc(f.label)}</label>` : "";
      if (f.type === "dropdown") ctl[f.key] = dropdown(wrap, f);
      else if (f.type === "seg") {
        // note: a line under it for some values (a bot: what it is), changed as the choice changes
        const v0 = f.value ?? f.options[0].value, note = f.note && document.createElement("div");
        const say = v => { if (note) { note.textContent = f.note(v) || ""; note.hidden = !note.textContent; } };
        ctl[f.key] = segmented(wrap, { options: f.options, value: v0, onChange: v => { say(v); if (f.onChange) f.onChange(v); } });  // (settings.js)
        if (note) { note.className = "fnote"; wrap.appendChild(note); say(v0); }
      }
      else {
        const inp = document.createElement("input");
        inp.value = f.value || ""; inp.placeholder = f.placeholder || ""; inp.spellcheck = false;
        wrap.appendChild(inp);
        ctl[f.key] = { get: () => inp.value, focusEl: inp, isOpen: () => false };
        if (f.complete) ctl[f.key] = completer(wrap, inp, f.complete, f.recent);
        if (f.pick) pickButton(wrap, inp, f);  // (this Mac: the system's picker; another machine, a page elsewhere: Orbit's browser)
      }
      fbox.appendChild(wrap);
    }
    if (render) render(fbox, ctl);
    document.body.append(back, box);
    const errEl = box.querySelector(".error");
    const focusables = () => [...box.querySelectorAll("input, button, [tabindex='0']")].filter(el => el.offsetParent !== null);
    const values = () => Object.fromEntries(Object.entries(ctl).map(([k, c]) => [k, c.get()]));
    let done = false, checking = false;
    const finish = async okd => {
      if (done || checking) return;
      if (okd && validate) {
        // An async check (a fork, say, made on the server) says it is under way and is not asked twice.
        const okb = box.querySelector("[data-ok]");
        checking = true; errEl.textContent = "";
        if (okb) { okb.disabled = true; if (busy) okb.textContent = busy; }
        let err;
        try { err = await validate(values()); } finally {
          checking = false;
          if (okb) { okb.disabled = false; okb.textContent = ok; }
        }
        if (err) { errEl.textContent = err; return; }
      }
      done = true;
      closeModal();
      resolve(okd ? values() : null);
    };
    box.addEventListener("click", e => {
      const xb = e.target.closest("[data-extra]");
      if (xb) extra[+xb.dataset.extra].run(values());
      else if (e.target.closest("[data-cancel]")) finish(false);
      else if (e.target.closest("[data-ok]")) finish(true);
    });
    back.addEventListener("mousedown", e => { e.preventDefault(); finish(false); });  // (a click outside it: as Cancel)
    const trap = e => { if (!box.contains(e.target) && !e.target.closest(".menu")) { e.stopPropagation(); (focusables()[0] || box).focus(); } };
    document.addEventListener("focusin", trap, true);
    openModal({
      kind,
      restore: () => { if (prev && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true }); },
      teardown: () => { document.removeEventListener("focusin", trap, true); back.remove(); box.remove(); Object.values(ctl).forEach(c => c.closeList && c.closeList()); },
      close: () => finish(false),
      onKey(e, combo) {
        const open = Object.values(ctl).find(c => c.isOpen());
        if (open && open.onKey(e, combo)) return true;
        if (combo === "Escape") { finish(false); return true; }
        if (combo === "Enter" || combo === "M:Enter") {
          if (document.activeElement && document.activeElement.matches("[data-cancel]")) finish(false);
          else if (document.activeElement && document.activeElement.classList.contains("dd") && combo === "Enter") return false;
          else if (document.activeElement && document.activeElement.hasAttribute("data-own-enter") && combo === "Enter") return false;  // (a field whose ⏎ is its own: a search that picks)
          else finish(true);
          return true;
        }
        const mv = { PageDown: "pgdn", "C:KeyV": "pgdn", PageUp: "pgup", "A:KeyV": "pgup", "AS:Comma": "home", "AS:Period": "end" }[combo];
        const ae = document.activeElement;
        if (mv && !(ae && ae.closest && ae.closest(".cm-editor")) && !(ae && ae.tagName === "TEXTAREA")) {
          if (ae && ae.tagName === "INPUT" && (mv === "home" || mv === "end") && ae.type !== "number") {
            const at = mv === "home" ? 0 : ae.value.length; ae.setSelectionRange(at, at); return true;
          }
          const sc = [box, ...box.querySelectorAll("*")].find(el => el.scrollHeight > el.clientHeight + 2 && /auto|scroll/.test(getComputedStyle(el).overflowY));
          if (sc) { scrollBox(sc, mv); return true; }
        }
        if (combo === "Tab" || combo === "S:Tab") {
          const fs = focusables(); if (!fs.length) return true;
          const i = fs.indexOf(document.activeElement);
          fs[(i + (combo === "Tab" ? 1 : -1) + fs.length) % fs.length].focus();
          return true;
        }
        return false;
      },
    });
    const first = ctl[focus] || Object.values(ctl)[0];
    // focus: "cancel" for a confirmation whose OK cannot be undone (Enter then cancels; Tab reaches OK)
    const firstEl = first ? first.focusEl : (focus === "cancel" && box.querySelector("[data-cancel]")) || box.querySelector("[data-ok]") || box.querySelector("[data-cancel]");
    firstEl.focus();
    if (firstEl.select) firstEl.select();
  });
}
const confirmDialog = o => dialog(o).then(v => v !== null);
/* How the last thing was asked for: a menu opened from the keyboard (⌘E, → into a submenu) shows its letter keys
   underlined; one opened with the mouse looks like a Mac's (the letters work in both). */
let LAST_INPUT = "mouse";
addEventListener("keydown", e => { if (!["Meta", "Control", "Alt", "Shift"].includes(e.key)) LAST_INPUT = "key"; }, true);
addEventListener("mousedown", () => { LAST_INPUT = "mouse"; }, true);
function listPopup({ items, anchor, at, side, sel = 0, onPick, onSel, onClose, accelerators = false, filterable = false, inside, maxWidth }) {
  if (typeof hideTip === "function") hideTip();
  const el = document.createElement("div"); el.className = "menu" + (LAST_INPUT === "key" ? " keys" : ""); el.setAttribute("role", "menu");
  if (maxWidth) el.style.maxWidth = maxWidth + "px";
  let q = "";
  const filtering = () => filterable === "always" || (filterable && items.filter(it => !it.sep).length > 6);  // ("always": a switcher, typed into)
  let view = items, i = 0;
  const pickable = k => view[k] && !view[k].sep && !view[k].disabled;
  const firstRow = () => view.findIndex((_, k) => pickable(k));
  const acc = () => {
    const used = new Set();
    return view.map(it => {
      if (!accelerators || filtering() || it.sep || it.disabled) return null;
      for (const ch of it.label.toLowerCase()) if (/[a-z]/.test(ch) && !used.has(ch)) { used.add(ch); return ch; }
      return null;
    });
  };
  let A = [];
  const labelHtml = (it, k) => {
    if (!A[k]) return esc(it.label);
    const j = it.label.toLowerCase().indexOf(A[k]);
    return esc(it.label.slice(0, j)) + "<u>" + esc(it.label[j]) + "</u>" + esc(it.label.slice(j + 1));
  };
  const draw = () => {
    view = filtering() && q ? items.filter(it => !it.sep && fuzzy(q, it.label) >= 0) : items;
    if (!pickable(i)) i = firstRow();
    A = acc();
    el.innerHTML = (filtering() ? `<div class="q">${q ? "Filter: " + esc(q) : "Type to filter"}</div>` : "") +
      view.map((it, k) => it.sep ? "<hr>" :
        `<div class="row${k === i ? " sel" : ""}${it.danger ? " danger" : ""}" data-i="${k}"${it.disabled || it.dim ? ' style="opacity:.45"' : ""}>${it.iconHtml ? `<span class="mic">${it.iconHtml}</span>` : ""}<span class="lbl">${labelHtml(it, k)}</span>${it.key ? `<span class="k">${esc(it.key)}</span>` : ""}${it.sub ? `<span class="sub">${I("chev", 12)}</span>` : ""}</div>`).join("");
    const r = el.querySelector(".row.sel"); if (r) r.scrollIntoView({ block: "nearest" });
    if (onSel && view[i] !== lastSel) { lastSel = view[i]; if (lastSel) onSel(lastSel); }  // (the row the mouse or ↑↓ is on; not the one it opened on)
  };
  i = Math.max(0, Math.min(sel, items.length - 1));
  let lastSel = items[i];
  draw();
  document.body.appendChild(el);
  // Work in CSS px of the zoomed page: rects (and mouse coordinates) may come back zoomed, depending on the engine.
  const k = rectScale(), vw = innerWidth / S.zoom, vh = innerHeight / S.zoom;
  const r0 = anchor ? anchor.getBoundingClientRect() : { left: at.x, right: at.x, bottom: at.y, top: at.y, width: 0 };
  const r = { left: r0.left / k, right: r0.right / k, top: r0.top / k, bottom: r0.bottom / k, width: r0.width / k };
  el.style.minWidth = Math.max(220, side ? 0 : r.width) + "px";
  const h = el.offsetHeight, w = el.offsetWidth;
  let top, left;
  // a submenu: its first row level with the row it opens from (the menu's 5px padding)
  if (side) { top = Math.max(8, Math.min(r.top - 5, vh - h - 8)); left = r.right + 2; if (left + w > vw - 8) left = Math.max(8, r.left - w - 2); }
  else { top = r.bottom + 4; if (top + h > vh - 8) top = Math.max(8, r.top - h - 4); left = Math.max(8, Math.min(r.left, vw - w - 8)); }
  el.style.top = top + "px"; el.style.left = left + "px";
  el.addEventListener("mousedown", e => e.preventDefault());
  el.addEventListener("click", e => { const row = e.target.closest(".row"); if (row) pick(+row.dataset.i); });
  el.addEventListener("mousemove", e => { const row = e.target.closest(".row"); if (row && +row.dataset.i !== i && pickable(+row.dataset.i)) { i = +row.dataset.i; draw(); } });
  const move = d => {
    const rows = view.map((_, k) => k).filter(pickable);
    if (!rows.length) return;
    const p = rows.indexOf(i);
    if (d === "home") i = rows[0]; else if (d === "end") i = rows[rows.length - 1];
    else i = rows[Math.max(0, Math.min(rows.length - 1, (p < 0 ? 0 : p) + d))];
    draw();
  };
  let closed = false;
  const outside = e => { if (!el.contains(e.target) && !(anchor && anchor.contains(e.target)) && !(inside && inside(e.target))) close(); };
  document.addEventListener("mousedown", outside, true);
  const close = () => { if (closed) return; closed = true; document.removeEventListener("mousedown", outside, true); el.remove(); onClose && onClose(); };
  const rowEl = k => el.querySelector(`.row[data-i="${k}"]`);
  const pick = k => { if (!pickable(k)) return; const it = view[k]; if (onPick(it, k, rowEl(k)) !== true) close(); };
  return {
    el, close,
    onKey(e, combo) {
      const page = 8;
      if (combo === "ArrowDown" || combo === "C:KeyN") move(1);
      else if (combo === "ArrowUp" || combo === "C:KeyP") move(-1);
      else if (combo === "PageDown" || combo === "C:KeyV") move(page);
      else if (combo === "PageUp" || combo === "A:KeyV") move(-page);
      else if (combo === "Home" || combo === "AS:Comma") move("home");
      else if (combo === "End" || combo === "AS:Period") move("end");
      else if (combo === "C:KeyL") recenter(el, el.querySelector(".row.sel"));
      else if (combo === "Enter") pick(i);
      else if (combo === "ArrowRight" && view[i] && view[i].sub) pick(i);
      else if (combo === "Escape") close();
      else if (filtering() && combo === "Backspace") { q = q.slice(0, -1); draw(); }
      else if (filtering() && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.length === 1) { q += e.key; draw(); }
      else if (accelerators && /^Key[A-Z]$/.test(combo)) {
        const j = A.indexOf(combo.slice(3).toLowerCase());
        if (j >= 0) { i = j; pick(j); }
      } else return false;
      return true;
    },
  };
}
/* A folder field's folder button (a field's `pick`: true, or a function giving why not now, e.g. another machine's
   folder): the system's folder picker, which the server shows on its Mac (/api/choose-folder), so only where the page
   is on that Mac too (the app, or a browser there); the field gets the folder, ~ for the home. */
const canPickFolder = () => document.body.classList.contains("app") || /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
async function pickFolder(start, prompt) {
  try { const d = await api("POST", "/api/choose-folder", { start, prompt }); return d.path ? tilde(d.path) : null; }
  catch (e) { toast(e.message); return null; }
}
/* A folder field's button: a folder chosen by pointing, on any machine. This Mac's folder in the app (or a page of this
   Mac's): the system's picker; another machine's (f.machine, or a value written /@NAME/…), or a page elsewhere (a
   phone, a tablet, another computer's browser): Orbit's own browser under the field, listed by that machine's server. */
function pickButton(wrap, inp, f) {
  wrap.classList.add("pick");
  const b = document.createElement("button"); b.type = "button"; b.className = "ddbtn pickbtn"; b.tabIndex = -1;
  b.innerHTML = I("folder", 13);
  const machineNow = () => (typeof f.machine === "function" ? f.machine() : f.machine) || (/^\/@([^/]+)/.exec(inp.value.trim()) || [])[1] || "";
  const own = () => !machineNow() && canPickFolder();
  b.addEventListener("mouseenter", () => { b.title = own() ? "Choose a folder… (the system's picker)" : `Choose a folder on ${machineNow() ? machineLabel(machineNow()) : "the server's machine"}…`; });
  b.addEventListener("mousedown", e => e.preventDefault());
  b.addEventListener("click", async e => {
    e.preventDefault();
    if (!own()) { folderBrowser(wrap, inp, machineNow()); return; }
    const p = await pickFolder(inp.value.trim(), f.pickPrompt || "Choose a folder");
    if (p) { inp.value = p; inp.setSelectionRange(p.length, p.length); }
    inp.focus();
  });
  wrap.appendChild(b);
}
/* Orbit's folder browser, under a field (open again: closed): a folder at a time, as that machine lists it (/api/dirlist,
   through its server for another machine): its path, Up, its folders (a click goes in, a double-click chooses it; those
   whose name starts with a dot hidden unless asked), Choose. The value is written as that machine writes paths (~/…). */
function folderBrowser(wrap, inp, machine) {
  const open = wrap.nextElementSibling;
  if (open && open.classList.contains("fbrowse")) { open.remove(); return; }
  const box = document.createElement("div"); box.className = "fbrowse"; wrap.after(box);  // (after the field: its buttons keep their place)
  box.addEventListener("mousedown", e => { if (!e.target.closest("input")) e.preventDefault(); });  // (the field keeps the keyboard)
  const home = p => p.replace(/^\/@[^/]+/, "").replace(/^\/(?:home\/[^/]+|Users\/[^/]+|root)(?=\/|$)/, "~");
  let dots = false;
  const choose = p => { inp.value = home(p); box.remove(); inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); };
  const go = async (path, fallback = true) => {
    box.innerHTML = `<div class="fbhead"><span class="fbpath">${esc(home(path))}</span><span class="fbmsg">Loading…</span></div>`;
    let d;
    try { d = await api("GET", (machine ? `/api/remote/${encodeURIComponent(machine)}` : "") + "/api/dirlist?path=" + encodeURIComponent(path.replace(/^\/@[^/]+/, "") || "~")); }
    catch (e) { if (fallback && path !== "~") return go(path.includes("/") && path.replace(/\/+$/, "").lastIndexOf("/") > 0 ? path.replace(/\/+$/, "").slice(0, path.replace(/\/+$/, "").lastIndexOf("/")) : "~", path !== "~"); box.innerHTML = `<div class="fbhead"><span class="fbmsg err">${esc(e.message)}</span></div>`; return; }
    if (!box.isConnected) return;
    const here = d.path, dirs = (d.entries || []).filter(x => x.dir && (dots || !x.name.startsWith(".")));
    const hidden = (d.entries || []).some(x => x.dir && x.name.startsWith("."));
    box.innerHTML = `<div class="fbhead"><button type="button" class="ibtn sm fbup" title="Up a folder"${d.parent ? "" : " disabled"}>${I("chev", 11)}</button>` +
      `<span class="fbpath" title="${esc(home(here))}">\u200e${esc(home(here))}\u200e</span>` +
      (hidden ? `<label class="fbdots"><input type="checkbox"${dots ? " checked" : ""}> .hidden</label>` : "") +
      `<button type="button" class="btn sm primary fbok">Choose</button></div>` +
      `<div class="fblist">${dirs.map(x => `<div class="fbrow" data-n="${esc(x.name)}">${I("folder", 12)}<span>${esc(x.name)}</span></div>`).join("") || `<div class="fbmsg">No folders in it</div>`}</div>`;
    box.querySelector(".fbup").onclick = () => d.parent && go(d.parent, false);
    box.querySelector(".fbok").onclick = () => choose(here);
    const dc = box.querySelector(".fbdots input"); if (dc) dc.onchange = () => { dots = dc.checked; go(here, false); };
    const list = box.querySelector(".fblist"), into = r => here.replace(/\/$/, "") + "/" + r.dataset.n;
    list.onclick = e => { const r = e.target.closest(".fbrow"); if (r) go(into(r), false); };
    list.ondblclick = e => { const r = e.target.closest(".fbrow"); if (r) choose(into(r)); };
  };
  go(inp.value.trim() || "~");
}
function menu(items, where, kind = "menu") {
  const prev = document.activeElement;
  const stack = [];
  const inside = t => stack.some(p => p.el.contains(t));
  const open = (its, wh, level) => {
    const lp = listPopup({ items: its, ...wh, accelerators: true, filterable: kind === "groups" ? "always" : level > 0 || kind === "bell", inside,
      onClose: () => { const at = stack.indexOf(lp); if (at >= 0) stack.splice(at); if (!stack.length && modal === m) closeModal(); },
      onPick: (it, k, row) => {
        if (it.sub) {
          while (stack.length > level + 1) stack[stack.length - 1].close();
          open(typeof it.sub === "function" ? it.sub() : it.sub, { anchor: row, side: true }, level + 1);
          return true;
        }
        const run = it.run;
        closeModal();
        if (run) run();  // at once: the key that picked it is consumed, and the next key must see the result
      } });
    stack.push(lp);
  };
  const m = {
    kind,
    restore: () => { if (prev && prev.focus && document.contains(prev)) prev.focus({ preventScroll: true }); },
    teardown: () => { [...stack].reverse().forEach(p => p.close()); stack.length = 0; },
    close: () => closeModal(),
    onKey(e, combo) {
      if ((combo === "ArrowLeft" || combo === "Escape") && stack.length > 1) { stack[stack.length - 1].close(); return true; }
      if (combo === "ArrowLeft") return true;
      if (kind === "groups" && combo === "MS:KeyE") { closeModal(); return true; }  // (its key again: closed, as a finder)
      stack[stack.length - 1].onKey(e, combo);
      return true;  // a menu owns every key
    },
  };
  openModal(m);
  open(items, where, 0);
}
function dropdown(wrap, f) {
  let value = f.value ?? f.options[0].value;
  const btn = document.createElement("button");
  btn.className = "dd"; btn.type = "button";
  const label = () => (f.options.find(o => o.value === value) || { label: value }).label;
  const draw = () => { btn.innerHTML = `<span>${esc(label())}</span>${I("caret", 12)}`; };
  draw();
  wrap.appendChild(btn);
  let lp = null;
  const open = () => {
    if (lp) return;
    lp = listPopup({ items: f.options.map(o => ({ label: o.label, value: o.value })), anchor: btn,
      sel: f.options.findIndex(o => o.value === value),
      onPick: it => { value = it.value; draw(); btn.focus(); if (f.onChange) f.onChange(value); },
      onSel: f.onSel ? it => f.onSel(it.value) : null,
      onClose: () => { lp = null; if (f.onClose) f.onClose(); } });
  };
  btn.addEventListener("click", () => lp ? lp.close() : open());
  btn.addEventListener("keydown", e => {
    if (lp) return;
    if (["ArrowDown", "ArrowUp", " ", "Enter"].includes(e.key) && !e.isComposing) { e.preventDefault(); e.stopPropagation(); open(); }
  });
  const setOptions = (options, v) => { if (lp) lp.close(); f.options = options; value = options.some(o => o.value === v) ? v : options[0].value; draw(); };
  return { get: () => value, setOptions, focusEl: btn, isOpen: () => !!lp, onKey: (e, c) => lp ? lp.onKey(e, c) : false, closeList: () => lp && lp.close() };
}
function completer(wrap, inp, fetcher, recent) {
  let lp = null, seq = 0;
  const show = async all => {
    const my = ++seq;
    const items = all ? recent() : await fetcher(inp.value).catch(() => []);
    if (my !== seq || document.activeElement !== inp) return;
    if (lp) lp.close();
    if (!items.length || (!all && items.length === 1 && items[0] === inp.value)) return;
    lp = listPopup({ items: items.map(v => ({ label: v, value: v })), anchor: inp, sel: -1,
      onPick: it => { inp.value = it.value; inp.focus(); show(); },
      onClose: () => { lp = null; } });
  };
  inp.addEventListener("input", () => show());
  inp.addEventListener("blur", () => setTimeout(() => { if (lp && document.activeElement !== inp) lp.close(); }, 0));
  if (recent) {  // a combo box: ▾ (or ↓ in the field) lists the recent values
    wrap.classList.add("combo");
    const b = document.createElement("button"); b.type = "button"; b.className = "ddbtn"; b.tabIndex = -1; b.title = "Recent folders (↓)";
    b.innerHTML = I("caret", 12);
    b.addEventListener("mousedown", e => { e.preventDefault(); inp.focus(); if (lp) lp.close(); else show(true); });
    wrap.appendChild(b);
    inp.addEventListener("keydown", e => { if (arrowOf(e) === "ArrowDown" && !e.shiftKey && !lp && !e.isComposing) { e.preventDefault(); show(true); } });
  }
  return {
    get: () => inp.value, focusEl: inp, isOpen: () => !!lp, closeList: () => lp && lp.close(),
    onKey(e, combo) {
      if (combo === "Tab" && lp) { lp.onKey(e, "Enter"); return true; }
      if (["ArrowDown", "ArrowUp", "Enter", "Escape", "PageDown", "PageUp"].includes(combo)) return lp.onKey(e, combo);
      return false;
    },
  };
}
