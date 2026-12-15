"use strict";
/* ===================================================================== the key handler (interaction.md §2) */
/* Synthetic or forwarded events may lack e.code: derive it from e.key. */
const PUNCT = { "/": "Slash", "?": "Slash", "[": "BracketLeft", "{": "BracketLeft", "]": "BracketRight", "}": "BracketRight",
  "=": "Equal", "+": "Equal", "-": "Minus", "_": "Minus", ",": "Comma", "<": "Comma", ".": "Period", ">": "Period",
  "`": "Backquote", "~": "Backquote", ";": "Semicolon", "'": "Quote", "\\": "Backslash" };
function codeFromKey(key) {
  if (/^[a-z]$/i.test(key)) return "Key" + key.toUpperCase();
  if (/^[0-9]$/.test(key)) return "Digit" + key;
  return PUNCT[key] || key;
}
const keySeal = s => { let x = 0x811c9dc5; for (const c of s) { x ^= c.charCodeAt(0); x = Math.imul(x, 0x01000193) >>> 0; } return x; };
function comboOf(e) {
  const m = (e.metaKey ? "M" : "") + (e.ctrlKey ? "C" : "") + (e.altKey ? "A" : "") + (e.shiftKey ? "S" : "");
  // Letters, digits, brackets and punctuation by e.code (WebKit turns ⌥ letters into symbols); named keys by e.key.
  const named = ["Enter", "Escape", "Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End", "Backspace", " "];
  const k = named.includes(e.key) ? (e.key === " " ? "Space" : e.key) : (e.code || codeFromKey(e.key));
  return m ? m + ":" + k : k;
}
/* Emacs motion keys everywhere (the user's habit): ⌃F ⌃B ⌃P ⌃N are → ← ↑ ↓ (⇧ too) for every list, menu, tree, picker
   and view. Where text is edited they stay the editor's own: a one-line field's ⌃F ⌃B move its caret (lineedit.js,
   before this); the code / Markdown editors bind all four themselves (web/cm/entry.js); a text area and the terminal
   keep macOS's (and the shell's) meaning. The composer is a text area, but empty (↑: earlier requests) or with its @
   list open its ↑ ↓ are a list's. Listeners of their own that read e.key use arrowOf(e). */
const EMACS_ARROWS = { "C:KeyF": "ArrowRight", "C:KeyB": "ArrowLeft", "C:KeyP": "ArrowUp", "C:KeyN": "ArrowDown",
  "CS:KeyF": "S:ArrowRight", "CS:KeyB": "S:ArrowLeft", "CS:KeyP": "S:ArrowUp", "CS:KeyN": "S:ArrowDown" };
function emacsArrow(combo) {
  const to = EMACS_ARROWS[combo];
  if (!to) return combo;
  const a = document.activeElement;
  if (typeof input !== "undefined" && a === input) return !input.value || (typeof MENTION !== "undefined" && MENTION.open) ? to : combo;
  if (a && (a.isContentEditable || a.tagName === "TEXTAREA" || (a.closest && a.closest(".cm-editor, .xterm, .terminal")))) return combo;
  if (typeof shellFocused === "function" && shellFocused()) return combo;
  return to;
}
/* ⌃G is Esc everywhere (Emacs keyboard-quit: cancel what is going on): a menu, a dialog, ⌘P, the find bar, the image
   viewer, the Files selection, the panel. An editor keeps its own ⌃G (the code / Markdown editors and the composer:
   drop the selection or the mark) and the terminal its shell's, unless a menu, a dialog or the image viewer is open
   (they close first). */
function emacsQuit(combo) {
  if (combo !== "C:KeyG") return combo;
  if ((typeof modal !== "undefined" && modal) || (typeof lbOn === "function" && lbOn())) return "Escape";
  const a = document.activeElement;
  if (a && a.closest && a.closest(".cm-editor, .xterm, .terminal")) return combo;
  if (typeof shellFocused === "function" && shellFocused()) return combo;
  return "Escape";
}
/* The arrow a key means for a listener of its own (e.key): an arrow, or ⌃F ⌃B ⌃P ⌃N as one; else "". */
function arrowOf(e) {
  if (/^Arrow/.test(e.key)) return e.key;
  if (!e.ctrlKey || e.metaKey || e.altKey || !e.key || e.key.length !== 1) return "";
  return { f: "ArrowRight", b: "ArrowLeft", p: "ArrowUp", n: "ArrowDown" }[e.key.toLowerCase()] || "";
}
const MODAL_PASS = new Set(["M:KeyC", "M:KeyV", "M:KeyX", "M:KeyA", "M:KeyZ", "MS:KeyZ"]);
function handleEsc() {
  if ($("#lightbox").classList.contains("show")) { closeLightbox(); return; }       // 1
  if (modal) { modal.close(); return; }                                              // 2
  if (FIND.open) { closeFind(); return; }                                            // 3
  if (panelFocused() && S.left.tab === "files" && typeof selClear === "function" && selClear()) { renderLeft(); return; }  // 4 (the Files selection first)
  if (panelFocused()) { S.filter = ""; renderLeft(); focusMain(); return; }          // 4 (the panel stays)
  if (document.activeElement === input && !input.value.trim() && typeof sideEsc === "function" && sideEsc()) return;  // 5 (/btw: the newest side card)
  if (document.activeElement === input) { conv.focus({ preventScroll: true }); return; } // 5
  focusMain();                                                                       // 6
}
/* In a side tab, the keys it owns stay; other ⌘ shortcuts go to the main page. */
const EMBED_OWN = new Set(["MS:KeyD", "M:Enter", "MS:Enter", "M:KeyS", "M:KeyL", "M:KeyE", "M:KeyC", "M:KeyV", "M:KeyX", "M:KeyA", "M:KeyZ", "MS:KeyZ", "M:KeyF", "M:KeyG", "MS:KeyG",
  ...(EMBED && EMBED.kind === "session" ? ["M:KeyJ", "M:KeyT"] : [])]);  // (a session beside: its own shell, under it)
const isCmd = c => /^M[CAS]*:/.test(c);  // a ⌘ combination ("M:…", "MS:…"), not a key named M… (Minus)
let ctrlX = 0;  // ⌃X prefix (Emacs): the next key within 1.5 s completes it
/* ⌥F ⌥B ⌥D ⌥⌫ are Emacs keys (a word forward, back, killed), never a character: macOS types ƒ ∫ ∂ for them, and with
   an input method on (Pinyin) the key comes as keyCode 229, which an editor leaves to the system (ƒ again). In an
   editor (the composer, the code and Markdown editors: CodeMirror) the key is handed to it again by its letter, so its
   own word motion runs (web/cm/entry.js: Alt-f …); in a one-line field lineedit.js does it (below). */
const WORD_KEYS = new Set(["A:KeyF", "A:KeyB", "A:KeyD", "A:Backspace"]);
function wordKeyToEditor(e, combo) {
  const ed = e.target && e.target.closest && e.target.closest(".cm-content");
  if (!ed || !WORD_KEYS.has(combo)) return false;
  e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();
  const key = combo.endsWith("Backspace") ? "Backspace" : combo.slice(-1).toLowerCase();
  const ev = new KeyboardEvent("keydown", { key, code: e.code, altKey: true, shiftKey: e.shiftKey, bubbles: true, cancelable: true });
  ev.orbitRelay = true;
  ed.dispatchEvent(ev);
  return true;
}
function onKey(e) {
  if (e.orbitRelay) return;  // (a word key handed to an editor again: its own)
  const wordKey = e.altKey && !e.metaKey && !e.ctrlKey && !e.isComposing && WORD_KEYS.has(comboOf(e));
  if ((e.isComposing || e.keyCode === 229) && !wordKey) return;  // IME: ⏎ / Esc only confirm a candidate
  if (["Meta", "Control", "Alt", "Shift"].includes(e.key)) return;
  let combo = emacsQuit(comboOf(e));  // ⌃G: Esc (not an editor's or the terminal's own)
  const consume = () => { e.preventDefault(); e.stopPropagation(); };
  // A new file / folder's name typed in the tree (left.js): ⏎ makes it, Esc drops it, every other key is the field's.
  if (e.target && e.target.classList && e.target.classList.contains("newname")) { if (combo === "Enter") { consume(); createCommit(); } else if (combo === "Escape") { consume(); createCancel(); } return; }
  if (wordKey && wordKeyToEditor(e, combo)) return;
  // The image viewer first: every key stops there while it shows (a view with keys of its own never sees Esc).
  if (typeof lbOn === "function" && lbOn()) { consume(); e.stopImmediatePropagation(); lightboxKey(combo); return; }
  if (!EMBED && keySeal(combo) === 0xaada133f) { consume(); toggleExperimental(); return; }
  // The agent asks (cards.js asksHtml): ⏎ in its field sends the typed answer; 1–9 with the conversation in focus pick
  if (!EMBED && combo === "Enter" && e.target.classList && e.target.classList.contains("ask-text")) {
    consume(); if (e.target.value.trim() && S.current) answerAsk(S.current, e.target.dataset.ask, { text: e.target.value.trim() }); return;
  }
  if (!EMBED && !modal && /^Digit[1-9]$/.test(combo) && document.activeElement === conv && typeof pendingAsk === "function") {
    const a = pendingAsk(), o = a && (a.options || [])[+combo.slice(5) - 1];
    if (o) { consume(); answerAsk(S.current, a.id, { option: o.id }); return; }
  }
  // A voice call's keys work anywhere (a dialog, a menu, an editor, the terminal): ⌘⇧A mutes, its key (⌘⇧V) hangs up.
  if (!EMBED && typeof voiceBusy === "function" && voiceBusy() && (combo === "MS:KeyA" || customKeys("voice").includes(combo))) {
    consume();
    if (customKeys("voice").includes(combo)) voiceStop();  // (this page's call or another device's: never a second one)
    else if (voiceLive()) voiceMute();
    else toast("Mute works on the device that holds the call");
    return;
  }
  if (document.activeElement === findq && !modal) {
    if (combo === "Enter" || combo === "S:Enter") { consume(); findStep(combo === "Enter" ? 1 : -1); return; }
    // ⌃S / ⌃R (Emacs isearch): next / previous match; on an empty query, the last search again.
    if ((combo === "C:KeyS" || combo === "C:KeyR") && FIND.target && FIND.target.kind === "editor") {
      consume();
      if (!findq.value) { findq.value = LS.get("findq", ""); findStep(0); } else findStep(combo === "C:KeyS" ? 1 : -1);
      return;
    }
    if (combo === "Escape") { consume(); closeFind(); return; }
    if (combo === "M:Enter") { consume(); return; }
  }
  // Emacs line keys in a text field (⌃A ⌃E ⌃F ⌃B ⌥F ⌥B ⌃D ⌥D ⌃H ⌥⌫ ⌃W ⌃K ⌃U ⌃Y), as in the editors.
  if (LINE_KEYS.has(combo) && isLineInput(document.activeElement) && lineEditInput(document.activeElement, combo)) { consume(); return; }
  combo = emacsArrow(combo);  // ⌃F ⌃B ⌃P ⌃N: → ← ↑ ↓ from here on (not where text is edited)
  // A review comment box owns ⌘⏎ (add) and Esc (cancel).
  if (EMBED_REVIEW && !modal && e.target.closest && e.target.closest(".cbox") && (combo === "M:Enter" || combo === "Escape")) return;
  // A question asked in place owns ⌘⏎ (send) and Esc (fold) in its field (asides.js: its editor's keys).
  if (!modal && e.target.closest && e.target.closest(".abox") && (combo === "M:Enter" || combo === "Escape")) return;
  if (MENTION.open && document.activeElement === input && !modal && mentionKey(combo)) { consume(); return; }
  if (combo === "Enter" && document.activeElement === input && !modal && enterSends()) { consume(); if (!e.repeat) send(); return; }
  if (combo === "ArrowUp" && document.activeElement === input && !input.value && !modal) { consume(); inputHistory(); return; }
  if (combo === "Escape" && document.activeElement === input && S.editing && !input.value && !modal) { consume(); stopEdit(); return; }
  if (!modal && typeof urlFieldKey === "function" && urlFieldKey(e, combo)) { consume(); return; }  // (a site's address: ⏎ loads)
  if (!modal && typeof pdfKey === "function" && pdfKey(combo)) { consume(); return; }  // (a PDF with the keyboard: zoom, reload)
  if (modal) {
    // The key that opened it closes it; any other shortcut closes a menu and runs.
    if (modal.opener && combo === modal.opener && modal.kind !== "finder") { consume(); closeModal(); return; }
    if ((modal.kind === "menu" || modal.kind === "bell") && isCmd(combo) && !MODAL_PASS.has(combo) && combo !== "M:Enter") {
      consume(); closeModal(); const fn = BINDINGS.get(combo); if (fn) fn(); return;
    }
    if (modal.onKey(e, combo)) { consume(); return; }
    if (combo === "Escape") { consume(); modal.close(); return; }
    if (isCmd(combo) && !MODAL_PASS.has(combo)) {
      consume();
      // Any shortcut closes an open menu (and runs); a dialog suspends them.
      if (modal.kind === "menu" || modal.kind === "bell") { closeModal(); const fn = BINDINGS.get(combo); if (fn) fn(); }
      else if (modal.kind === "sheet" && combo === "M:Slash") closeModal();
    }
    return;
  }
  if (shellFocused()) {  // the terminal keeps its keys (⌃X, ⌃L, ⌥…); ⌘ shortcuts and ⌃⌥HJKL stay the app's
    if (combo === "Escape") { consume(); shellEsc(); return; }
    if (!isCmd(combo) && !/^CA:Key[HJKL]$/.test(combo)) return;
    if (["M:KeyC", "M:KeyV", "M:KeyA"].includes(combo) && !BINDINGS.get(combo)) return;
  }
  if (ctrlX && Date.now() - ctrlX < 1500) {
    ctrlX = 0;
    if (combo === "Digit1") { consume(); if (EMBED) window.parent.postMessage({ orbit: "key", combo: "CX:1" }, location.origin); else onlyMain(); return; }
    if (combo === "C:KeyS") { consume(); saveCurrent(); return; }
    if (combo === "KeyH" && S.file) { consume(); const ed = EDITORS.get(S.file); if (ed && ed.ed) ed.ed.selectAll(); return; }
  }
  ctrlX = 0;
  if (combo === "C:KeyX") { consume(); ctrlX = Date.now(); return; }
  // ⌃S / ⌃R in a code or Markdown editor open the find bar (then they step through the matches from there).
  if ((combo === "C:KeyS" || combo === "C:KeyR") && S.file && !modal && document.activeElement && document.activeElement.closest
      && document.activeElement.closest("#fileview .cm-editor")) { consume(); openFind(); return; }
  if (combo === "Escape" && xOn() && XN.editing && inCalNote()) { consume(); leaveCalNote(); return; }  // the meeting note
  if (combo === "Escape" && xKind() === "calendar" && inXView() && !XN.editing && !EMBED && S.side) { consume(); focusSide(); return; }  // the list → the session beside
  if (combo === "Escape" && typeof H !== "undefined" && H.editing && homeOn()) { consume(); leaveHomeEditor(); return; }  // a note on a group's home
  if (combo === "Escape") { consume(); handleEsc(); return; }
  if (EMBED && SH.shown && (combo === "CA:KeyK" || combo === "CA:KeyJ")) { consume(); nudgeShell(combo === "CA:KeyK" ? 24 : -24); return; }  // (its own shell's edge)
  if (EMBED && ((isCmd(combo) && !EMBED_OWN.has(combo)) || /^CA:Key[HJKL]$/.test(combo) || /^AS:Bracket(Left|Right)$/.test(combo))) {
    consume(); window.parent.postMessage({ orbit: "key", combo }, location.origin); return;
  }
  if (panelFocused() && panelKey(e, combo)) { consume(); return; }
  const fn = BINDINGS.get(combo);
  if (fn) { consume(); const before = modal; fn(); if (modal && modal !== before && !modal.opener) modal.opener = combo; return; }
  if (xOn() && inXView() && !inCalNote() && xKey(e, combo)) { consume(); return; }
  if (EMBED_REVIEW && !(e.target.closest && e.target.closest("textarea"))) {
    const mv = { ArrowUp: "up", ArrowDown: "down", PageUp: "pgup", PageDown: "pgdn", "C:KeyV": "pgdn", "A:KeyV": "pgup", Home: "home", End: "end", "AS:Comma": "home", "AS:Period": "end" }[combo];
    if (mv) { consume(); scrollBox($("#rvbody"), mv); return; }
  }
  if (document.activeElement === conv || (document.activeElement === document.body && !S.file && !EMBED_REVIEW)) {
    const mv = { ArrowUp: "up", ArrowDown: "down", PageUp: "pgup", PageDown: "pgdn", "C:KeyV": "pgdn", "A:KeyV": "pgup",
                 Home: "home", End: "end", "AS:Comma": "home", "AS:Period": "end", Space: "pgdn", "S:Space": "pgup" }[combo];
    if (mv) { consume(); scrollConv(mv); return; }
  }
  if (document.activeElement === input) {
    // ⌥⇧, ⌥⇧. (Emacs M-< M->): the input's own start / end, where the keyboard is. ⌥V still pages the conversation.
    if (combo === "AS:Comma" || combo === "AS:Period") { consume(); const p = combo === "AS:Comma" ? 0 : input.value.length; input.setSelectionRange(p, p); return; }
    if (combo === "A:KeyV") { consume(); scrollConv("pgup"); return; }
  }
}
window.addEventListener("keydown", onKey, true);
window.addEventListener("keydown", e => { if (e.key === "Escape") e.preventDefault(); });  // Esc never leaves macOS full screen
// Keys the app shell owns natively arrive here, routed like typed keys.
window.deskEsc = () => handleEsc();
/* A key the app hands the page while a dialog is up (its menu took it: the page did not have the keyboard; a site's
   webview had it): the dialog's, as if typed in it (⌘⇧[ ] its tabs, the key that opened it closes it). */
function modalKey(combo, via) {
  logPage("key via app", { combo, via, modal: modal.kind });
  const fake = { metaKey: /^[^:]*M/.test(combo), ctrlKey: /^[^:]*C/.test(combo), altKey: /^[^:]*A/.test(combo), shiftKey: /^[^:]*S/.test(combo),
                 key: "", target: document.activeElement, preventDefault() {}, stopPropagation() {} };
  if (modal.opener && combo === modal.opener && modal.kind !== "finder") { closeModal(); return; }
  if (!modal.onKey(fake, combo) && combo === "Escape") modal.close();
}
window.deskKey = combo => {
  const fake = { metaKey: /^[^:]*M/.test(combo), ctrlKey: false, altKey: false, key: "", preventDefault() {}, stopPropagation() {} };
  if (modal) { modalKey(combo, "menu"); return; }
  if (window.deskModal()) return;  // a dialog in the side tab
  if (combo === "CX:1") return onlyMain();
  // A PDF with the keyboard takes its keys first, as from the keyboard (onKey): the Mac app's Go menu holds ⌘= ⌘− ⌘0
  // ⌘R (for a site still loading), so they come here, not through onKey.
  if (typeof pdfKey === "function" && pdfKey(combo)) return;
  // A page Orbit shows (/show/<id>) with the keyboard: ⌘= ⌘- ⌘0 zoom it (pageasides.js), not back / forward
  const pf = document.activeElement;
  if (pf && pf.tagName === "IFRAME" && /\/show\//.test(pf.getAttribute("src") || "") && /^M:(Equal|Minus|Digit0)$/.test(combo)) {
    try { pf.contentWindow.postMessage({ orbit: "page-zoom-step", d: combo === "M:Equal" ? 1 : combo === "M:Minus" ? -1 : 0 }, "*"); } catch {}
    return;
  }
  if (panelFocused() && panelKey(fake, combo)) return;
  const fn = BINDINGS.get(combo); if (fn) fn();
};
