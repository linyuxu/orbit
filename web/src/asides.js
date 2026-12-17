"use strict";
/* ===================================================================== Ask Anywhere (asides; Quote Anywhere's sibling: notes.js)
   A question about a part of an answer, asked where that text is: select it → Ask (beside Quote; ⌘E → Ask here) → a
   card opens under that paragraph; ⏎ sends it to the session itself, a normal request (queued behind a running one)
   whose text says what it is about, and its answer shows in that card (progress, Stop; follow-ups go on there as a
   thread). The conversation shows each such request as one folded line; a 💬 beside the text (with how many) opens
   and folds the card; ⌘E → Asides lists them.

   Nothing is kept but the requests: an aside is the session's cards whose origin is {kind: "aside", id, card, quote,
   prefix, suffix, ask} (handler.py _origin), its anchor their origin's: the text quoted, with what comes before and
   after it (as W3C text-quote annotations), found again in the answer whenever it is drawn. So it survives a redraw,
   a reload, every screen; resolved (greyed) is the origin's too (POST …/aside).

   The phone's app (web/m) loads this file too: its cards are drawn alike (.card > .ans > .md); it asks from the pill
   beside its Quote (m-conv.js), lists asides in its session sheet, and has no Ask button of this page's nor ⌘E. */
const ASIDE_DESK = !!document.getElementById("quotebtn");  // (the desktop's page; else the phone's)
const ASIDE = { open: new Set(), shut: new Set(), draft: null, typed: new Map() };
const isAside = c => !!(c && c.origin && c.origin.kind === "aside");
const shortQ = (q, n = 60) => { const t = String(q || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n - 1) + "…" : t; };
const asideId = () => "a" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
/* A session's asides: id → {id, anchor (the first request's origin), cards (oldest first), draft?}. */
function asidesOf(sid) {
  const out = new Map();
  for (const c of S.cards.get(sid) || []) {
    if (!isAside(c) || c.hidden) continue;
    let a = out.get(c.origin.id);
    if (!a) out.set(c.origin.id, a = { id: c.origin.id, anchor: c.origin, cards: [] });
    a.cards.push(c);
  }
  const d = ASIDE.draft;
  if (d && d.sid === sid && !out.has(d.id)) out.set(d.id, { id: d.id, anchor: d, cards: [], draft: true });
  return out;
}
const asideResolved = a => a.cards.length > 0 && a.cards.every(c => c.origin.resolved);
const asideBusy = a => a.cards.some(c => ACTIVE.has(c.state) || c.state === "queued");
/* Its card shows open: opened by the user, or (not folded by them) while it is asked or answered; else folded, as a
   file's answered callout (`[!question]-`): its head only. */
const asideOpen = a => ASIDE.open.has(a.id) || (!ASIDE.shut.has(a.id) && (!!a.draft || !a.cards.length || asideBusy(a)));

/* ---------- finding the quoted text again: the answer's text without whitespace, and where each character is */
const noWs = (t, skip = /\s/g) => String(t || "").replace(skip, "");
function textIndex(root, skip = /\s/) {
  const chars = [], map = [];
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.parentElement && n.parentElement.closest(".amark, .abox, .katex-mathml") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  for (let n; (n = w.nextNode());) {
    const t = n.data;
    for (let i = 0; i < t.length; i++) if (!skip.test(t[i])) { chars.push(t[i]); map.push([n, i]); }
  }
  return { text: chars.join(""), map };
}
/* The range of an anchor's quote in an answer: of its places, the one whose text before and after match best. */
function findAnchor(md, a, skip = null) {  // skip: the characters matching ignores (default whitespace; a PDF's: hyphens too)
  const one = skip || /\s/, all = new RegExp(one.source, "g");
  const idx = textIndex(md, one), q = noWs(a.quote, all), pre = noWs(a.prefix, all), suf = noWs(a.suffix, all);
  if (!q) return null;
  let best = -1, score = -1;
  for (let at = idx.text.indexOf(q); at >= 0; at = idx.text.indexOf(q, at + 1)) {
    const before = idx.text.slice(Math.max(0, at - pre.length), at), after = idx.text.slice(at + q.length, at + q.length + suf.length);
    const sc = (pre && before === pre ? 2 : pre && before.endsWith(pre.slice(-8)) ? 1 : 0) + (suf && after === suf ? 2 : suf && after.startsWith(suf.slice(0, 8)) ? 1 : 0);
    if (sc > score) { best = at; score = sc; }
  }
  if (best < 0) return null;
  const [sn, so] = idx.map[best], [en, eo] = idx.map[best + q.length - 1];
  const r = document.createRange(); r.setStart(sn, so); r.setEnd(en, eo + 1);
  return r;
}
/* The range's text wrapped in <mark>s (one per text node it spans). */
function markRange(r, id, done) {
  const root = r.commonAncestorContainer.nodeType === 3 ? r.commonAncestorContainer.parentNode : r.commonAncestorContainer;
  const nodes = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) if (r.intersectsNode(n)) nodes.push(n);
  const marks = [], sc = r.startContainer, so = r.startOffset, ec = r.endContainer, eo = r.endOffset;
  for (let n of nodes) {
    const s = n === sc ? so : 0, e = n === ec ? eo : n.data.length;
    if (e <= s || !n.data.slice(s, e).trim()) continue;
    if (e < n.data.length) n.splitText(e);
    if (s > 0) n = n.splitText(s);
    const m = document.createElement("mark");
    m.className = "ahl" + (done ? " done" : ""); m.dataset.aside = id;
    n.parentNode.insertBefore(m, n); m.appendChild(n); marks.push(m);
  }
  return marks;
}

/* Experimental: Settings → Experimental → Ask Anywhere, while that page is shown (hidden, every experimental feature
   is off). Off, there is no Ask (the asides asked already still show). */
const askOn = () => !!(S.settings && S.settings.experimental && S.settings.exp_ask);
/* ---------- the anchor of what is selected in an answer (null: not one answer's text, or Ask is off) */
function asideAnchorFromSelection() {
  if (!askOn()) return null;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount || !S.current || S.file || (typeof EMBED !== "undefined" && EMBED)) return null;
  const r = sel.getRangeAt(0), el = n => n.nodeType === 1 ? n : n.parentElement;
  const md = el(r.commonAncestorContainer) && el(r.commonAncestorContainer).closest(".ans > .md");
  const card = md && md.closest(".card");
  if (!md || !card || md.closest(".abox")) return null;
  const cid = +card.id.slice(5), c = (S.cards.get(S.current) || []).find(x => x.id === cid);
  const quote = sel.toString().trim();
  if (!c || isAside(c) || !quote) return null;
  const before = document.createRange(); before.setStart(md, 0); before.setEnd(r.startContainer, r.startOffset);
  const after = document.createRange(); after.setStart(r.endContainer, r.endOffset); after.setEnd(md, md.childNodes.length);
  return { card: cid, quote: quote.slice(0, 2000), prefix: before.toString().replace(/\s+/g, " ").slice(-48),
           suffix: after.toString().replace(/\s+/g, " ").slice(0, 48) };
}
/* Ask: a new aside on what is selected, its card open under the text, the keyboard in it. */
function askHere() { askAt(asideAnchorFromSelection()); }
function askAt(a) {  // (a: the anchor, taken when the selection was made: a touch bar's tap may have cleared it)
  if (!a) { toast("Select some text in an answer to ask about it"); return; }
  ASIDE.draft = { kind: "aside", id: asideId(), sid: S.current, ...a };
  ASIDE.open.add(ASIDE.draft.id);
  window.getSelection().removeAllRanges();
  hideAskBtn();
  decorateCard(document.getElementById("card-" + a.card));
  const box = $(`.abox[data-abox="${CSS.escape(ASIDE.draft.id)}"]`);
  if (box) { if (box._ed) box._ed.focus(); box.scrollIntoView({ block: ASIDE_DESK ? "nearest" : "center" }); }
}

/* ---------- drawing: marks and markers on the anchored answer, the open asides' cards under their text */
function withMdOf(sid, fn) {
  const sess = S.sessions.get(sid) || {};
  MD_MACHINE = sess.remote || ""; MD_CWD = sess.cwd || "";
  try { return fn(); } finally { MD_MACHINE = ""; MD_CWD = ""; }
}
function threadHtml(a) {
  return withMdOf(S.current, () => a.cards.map(c => {
    const active = ACTIVE.has(c.state), body = c.answer || [c.live, c.partial].filter(Boolean).join("\n\n");
    const n = (c.steps || []).filter(s => s.kind === "tool").length, tool = active ? currentTool(c) : "";
    const status = c.state === "queued" ? "Queued: after the request running" : active ? ["Working", n ? `${n} step${n === 1 ? "" : "s"}` : "", tool].filter(Boolean).join(" · ")
      : c.state === "cancelled" ? "Stopped" : c.state === "error" ? "Error" : c.state === "paused" ? "Paused" : "";
    return `<div class="aitem" data-acid="${c.id}"><div class="aask">${esc(c.origin.ask || c.text)}</div>` +
      (status ? `<div class="astatus s-${c.state}"><span class="cdot"></span><span>${esc(status)}</span>` +
        (active || c.state === "queued" ? `<button class="btn sm" data-astop="${c.id}" title="${c.state === "queued" ? "Take it out of the queue" : "Stop it"}">Stop</button>` : "") + `</div>` : "") +
      (body ? `<div class="aans md">${renderMd(body)}</div>` : "") +
      (c.error && c.state === "error" ? `<div class="err-line">${esc(c.error)}</div>` : "") + `</div>`;
  }).join(""));
}
function boxHtml(a) {
  const done = asideResolved(a), n = a.cards.length, open = asideOpen(a), busy = asideBusy(a);
  const first = n ? (a.cards[0].origin.ask || a.cards[0].text) : "";
  const last = n ? a.cards[n - 1] : null;
  const st = !n ? "asking" : busy ? (last.state === "queued" ? "queued" : "answering…") : last.state === "completed" ? `${n > 1 ? n + " questions" : "answered"}` : (STATE_WORD[last.state] || last.state).toLowerCase();
  return `<div class="abox${done ? " done" : ""}${open ? "" : " shut"}" data-abox="${esc(a.id)}">` +
    `<div class="ahead" data-atoggle="${esc(a.id)}" title="${open ? "Fold" : "Open"} (click)"><span class="akind">Question</span>` +
    `<span class="aabout" title="${esc(a.anchor.quote)}">${esc(first ? shortQ(first, 80) : `About “${shortQ(a.anchor.quote, 60)}”`)}</span>` +
    `<span class="ast">${esc(st)}</span>` +
    (n ? `<button class="ibtn sm" data-acopy="${esc(a.id)}" title="Copy the questions and answers">${I("copy", 12)}</button>` +
         `<button class="btn sm" data-aresolve="${esc(a.id)}" title="${done ? "Open it again" : "Resolved: greyed"}">${done ? "Reopen" : "Resolve"}</button>` +
         (busy ? "" : `<button class="ibtn sm" data-adelete="${esc(a.id)}" title="Delete it: the questions and answers, and their lines in the conversation">${I("x", 12)}</button>`)
       : `<button class="ibtn sm" data-afold="${esc(a.id)}" title="Cancel (Esc)">${I("x", 12)}</button>`) +
    (n ? `<span class="afoldbtn" data-atoggle="${esc(a.id)}">${open ? "▾" : "▸"}</span>` : "") + `</div>` +
    (open ? `<div class="athread">${threadHtml(a)}</div>` +
      `<div class="aform"><div class="aed" data-ainput="${esc(a.id)}"></div>` +
      `${typeof dictBtnHtml === "function" ? dictBtnHtml() : ""}<button class="asend" data-asend="${esc(a.id)}" title="Send${ASIDE_DESK ? ` (${askSendTip()})` : ""}" aria-label="Send">${I("up", 14)}</button></div>` : "") +
    `</div>`;
}
/* Where a card goes: under the paragraph (list item, heading, quote) the text ends in; a code block's or a table's: under it. */
function placeBox(md, after, a) {
  let blk = after.closest("p, li, h1, h2, h3, h4, h5, h6, blockquote, pre, table");
  if (!blk || !md.contains(blk)) blk = after;
  if (blk.matches("pre, table") || !blk.matches("li")) { while (blk.parentElement && blk.parentElement !== md && !blk.parentElement.matches("li")) blk = blk.parentElement; }
  const box = document.createElement("div");
  box.innerHTML = boxHtml(a);
  const el = box.firstChild;
  if (blk.matches("li")) blk.appendChild(el); else blk.after(el);
  if (asideOpen(a)) mountEditor(el);
  return el;
}
/* An Ask field sends as the input does (composer.js enterSends, its ⌘⏎ / ⏎ menu): ⌘⏎ always; ⏎ too when the input's
   ⏎ sends (⇧⏎ then a new line), else ⏎ is a new line. The phone (no such setting): its send button, ⌘⏎. */
const askEnterSends = () => typeof enterSends === "function" && enterSends();
const askSendTip = () => askEnterSends() ? "⏎" : "⌘⏎";
const askSendKeys = send => [{ key: "Mod-Enter", run: () => { send(); return true; } },
                             { key: "Enter", run: () => { if (!askEnterSends()) return false; send(); return true; } }];
/* Its field: the input's own editor (composer.js: live preview, the Emacs keys, grows as it fills); it sends as the
   input does (askSendKeys), Esc folds; the phone: its send button. What is typed outlives a redraw (ASIDE.typed). */
function mountEditor(box) {
  const host = box.querySelector(".aed"), id = box.dataset.abox;
  if (!host || box._ed || typeof CM === "undefined" || !CM.createEditor) return;
  const a = asidesOf(S.current).get(id), s = S.sessions.get(S.current);
  box._ed = CM.createEditor({
    parent: host, doc: "", path: "aside.md",
    composer: { placeholder: a && a.cards.length ? "Ask a follow-up" : "Ask about this", attrs: { "aria-label": "Ask about this text" } },
    preview: typeof previewSrc === "function" && typeof md !== "undefined"
      ? { resolve: src => previewSrc(src, false, (s ? s.cwd : "") + "/input.md"), inline: x => md.renderInline(x) } : null,
    zoom: typeof openLightbox === "function" ? url => openLightbox(url) : null,
    onOpenLink: typeof openUrl === "function" ? url => openUrl(url) : null,
    extraKeys: [...askSendKeys(() => asideSendFrom(id)), { key: "Escape", run: () => { asideFold(id); return true; } }],
    onChange: () => { const v = box._ed && box._ed.view; if (v) ASIDE.typed.set(id, { v: v.state.doc.toString(), focus: v.hasFocus, s: v.state.selection.main.anchor, e: v.state.selection.main.head }); },
  });
  restoreTyped(box);
}
function keepTyped(box) {
  const ed = box && box._ed; if (!ed) return;
  if (!box.dataset.abox) { ed.view.destroy(); box._ed = null; return; }  // (a note's field: its text kept by itself, SNOTE_DRAFT)
  const v = ed.view;
  ASIDE.typed.set(box.dataset.abox, { v: v.state.doc.toString(), focus: v.hasFocus, s: v.state.selection.main.anchor, e: v.state.selection.main.head });
  v.destroy(); box._ed = null;
}
function restoreTyped(box) {
  const t = ASIDE.typed.get(box.dataset.abox), ed = box._ed;
  if (!t || !ed) return;
  if (t.v) ed.view.dispatch({ changes: { from: 0, insert: t.v }, selection: { anchor: Math.min(t.s, t.v.length), head: Math.min(t.e, t.v.length) } });
  if (t.focus) ed.focus();
}
const asideText = id => { const b = $(`.abox[data-abox="${CSS.escape(id)}"]`); return b && b._ed ? b._ed.getDoc() : ""; };
function asideSendFrom(id) { const v = asideText(id); if (v.trim()) asideSend(id, v); }
/* An answer's card drawn (or its asides changed): its asides' marks, markers and open cards again. */
function decorateCard(cardEl) {
  if (!cardEl || !S.current) return;
  cardEl.querySelectorAll(".abox").forEach(b => { keepTyped(b); b.remove(); });
  cardEl.querySelectorAll(".amark").forEach(x => x.remove());
  const marks = cardEl.querySelectorAll("mark.ahl");
  marks.forEach(m => m.replaceWith(...m.childNodes));
  const md = cardEl.querySelector(".ans > .md");
  if (md && marks.length) md.normalize();
  const cid = +cardEl.id.slice(5);
  const mine = [...asidesOf(S.current).values()].filter(a => a.anchor.card === cid);
  if (!md) return;
  for (const a of mine) {
    const r = findAnchor(md, a.anchor), done = asideResolved(a);
    const ms = r ? markRange(r, a.id, done) : [];
    if (!ms.length) continue;  // (the text is not there: its folded line shows it, asideLost)
    placeBox(md, ms[ms.length - 1], a);  // (its card stays under the paragraph, folded or open, as a file's callout)
  }
  answerNotesDraw(md, cid);
}
/* ---------- notes on an answer (Req #68, in the conversation too): for yourself, nothing sent. Kept as a PDF's are,
   in the session's notes (<vault>/Session notes/<its name>.md, "Source: orbit://session/<id>"), a "> [!note]" callout
   each, its second line the answer's link and the text: "> [#12](orbit://session/<id>#12) › “the text”". The text is
   highlighted in its answer (a tint of its own); its card under the paragraph, folded to its first line until a click
   (on it, or on the highlight) opens it: the note, Ask about this (a question now, sent), Delete. */
const SNOTES = new Map();  // sid → {path, asides} | null (none yet) ; a pending load: a Promise
const SNOTE_OPEN = new Set();  // "sid|block": open
let SNOTE_DRAFT = null;  // {sid, card, quote, prefix, suffix}: a note being written
const answerNotes = sid => { const n = SNOTES.get(sid); return n && !(n instanceof Promise) ? n : null; };
function answerNotesLoad(sid, again = false) {
  if (!sid || (!again && SNOTES.has(sid))) return;
  const p = api("POST", "/api/pdfnotes", { kind: "session", source: "orbit://session/" + sid, title: "", create: false })
    .then(n => { SNOTES.set(sid, n.path ? { path: n.path, asides: pdfNotesParse(n.text) } : null); if (sid === S.current && !S.file) decorateAll(); })
    .catch(() => SNOTES.set(sid, null));
  if (!SNOTES.has(sid)) SNOTES.set(sid, p);
}
function answerNotesDraw(md, cid) {
  const sid = S.current; answerNotesLoad(sid);
  const n = answerNotes(sid);
  (n ? n.asides : []).forEach((a, k) => {
    if (a.kind !== "note" || a.cid !== cid) return;
    const r = findAnchor(md, { quote: a.quote, prefix: "", suffix: "" });
    const ms = r ? markRange(r, "n" + k, false) : [];
    if (!ms.length) return;
    ms.forEach(m => { m.classList.add("note"); m.dataset.snote = String(k); m.title = shortQ(noteText(a), 120); });
    answerNoteBox(md, ms[ms.length - 1], answerNoteHtml(sid, a, k));
  });
  const d = SNOTE_DRAFT;
  if (d && d.sid === sid && d.card === cid) {
    const r = findAnchor(md, d), ms = r ? markRange(r, "ndraft", false) : [];
    if (ms.length) { ms.forEach(m => m.classList.add("note")); answerNoteDraftBox(md, ms[ms.length - 1]); }
  }
}
function answerNoteBox(md, after, html) {
  let blk = after.closest("p, li, h1, h2, h3, h4, h5, h6, blockquote, pre, table");
  if (!blk || !md.contains(blk)) blk = after;
  if (blk.matches("pre, table") || !blk.matches("li")) { while (blk.parentElement && blk.parentElement !== md && !blk.parentElement.matches("li")) blk = blk.parentElement; }
  const box = document.createElement("div"); box.innerHTML = html;
  const el = box.firstChild;
  if (blk.matches("li")) blk.appendChild(el); else blk.after(el);
  return el;
}
function answerNoteHtml(sid, a, k) {
  const open = SNOTE_OPEN.has(sid + "|" + a.block), text = noteText(a);
  return `<div class="abox anotebox amode-note${open ? "" : " shut"}" data-snbox="${k}">` +
    `<div class="ahead" data-sntoggle="${k}" title="${open ? "Fold" : "Open"} (click)"><span class="akind">Note</span>` +
    `<span class="aabout" title="${esc(a.quote)}">${esc(shortQ(text, 90))}</span>` +
    (open ? `<button class="btn sm" data-snask="${k}" title="Ask the session about this note and the text: it becomes a question">Ask about this</button>` +
            `<button class="btn sm" data-sndel="${k}" title="Delete this note and its highlight">Delete</button>` : "") +
    `<span class="afoldbtn" data-sntoggle="${k}">${open ? "▾" : "▸"}</span></div>` +
    (open ? `<div class="anotetext md">${renderMd(text)}</div>` : "") + `</div>`;
}
function answerNoteDraftBox(md, after) {
  const el = answerNoteBox(md, after, `<div class="abox anotebox amode-note" data-sndraft="1"><div class="ahead"><span class="akind">Note</span>` +
    `<span class="aabout">About “${esc(shortQ(SNOTE_DRAFT.quote, 60))}”</span><button class="btn sm" data-sncancel title="Cancel (Esc)">Cancel</button></div>` +
    `<div class="aform"><div class="aed"></div><button class="asend" data-snsave title="Keep the note (${askSendTip()}): in the session's notes, nothing sent" aria-label="Keep">${I("up", 14)}</button></div></div>`);
  if (typeof CM === "undefined" || !CM.createEditor) return;
  const d = SNOTE_DRAFT;
  el._ed = CM.createEditor({ parent: el.querySelector(".aed"), doc: d.typed || "", path: "aside.md",
    composer: { placeholder: "Write a note: kept in the session's notes, not sent", attrs: { "aria-label": "A note about this text" } },
    extraKeys: [...askSendKeys(() => answerNoteSave()), { key: "Escape", run: () => { answerNoteCancel(); return true; } }],
    onChange: () => { if (SNOTE_DRAFT === d && el._ed) d.typed = el._ed.getDoc(); } });
  requestAnimationFrame(() => { if (el._ed && SNOTE_DRAFT === d) el._ed.focus(); });
}
/* Note: a note on what is selected in an answer, its field under the paragraph. */
function noteInAnswer(a) {
  a = a || asideAnchorFromSelection();
  if (!a) { toast("Select some text in an answer to note about it"); return; }
  SNOTE_DRAFT = { sid: S.current, card: a.card, quote: a.quote, prefix: a.prefix, suffix: a.suffix };
  getSelection().removeAllRanges(); hideAskBtn();
  decorateCard(document.getElementById("card-" + a.card));
}
function answerNoteCancel() {
  const d = SNOTE_DRAFT; SNOTE_DRAFT = null;
  if (d) decorateCard(document.getElementById("card-" + d.card));
}
async function answerNoteSave() {
  const d = SNOTE_DRAFT; if (!d) return;
  const text = (d.typed || "").trim(); if (!text) return;
  const s = S.sessions.get(d.sid), q = d.quote.replace(/[“”]/g, '"').replace(/\s+/g, " "), [first, ...rest] = text.split("\n");
  const block = `> [!note] ${first.trim()}\n> [#${d.card}](orbit://session/${d.sid}#${d.card}) › “${q.length > 300 ? q.slice(0, 299) + "…" : q}”` +
    (rest.length ? "\n>\n" + rest.map(l => ("> " + l).trimEnd()).join("\n") : "");
  try {
    const n = await api("POST", "/api/pdfnotes", { kind: "session", source: "orbit://session/" + d.sid, title: s ? s.name : "Session", create: true });
    const ed = EDITORS.get(n.path);
    if (ed && ed.ed) { const v = ed.ed.view; v.dispatch({ changes: { from: v.state.doc.length, insert: "\n\n" + block + "\n" } }); await saveFile(n.path); }
    else await api("POST", "/api/pdfnotes/append", { path: n.path, text: block });
  } catch (e) { toast("Note: " + e.message); return; }
  SNOTE_DRAFT = null;
  SNOTE_OPEN.add(d.sid + "|" + block);
  answerNotesLoad(d.sid, true);
}
async function answerNoteDelete(k) {
  const sid = S.current, n = answerNotes(sid), a = n && n.asides[k]; if (!a) return;
  if (!await confirmDialog({ title: "Delete this note and its highlight?", body: shortQ(noteText(a), 160), ok: "Delete", danger: true })) return;
  try { await asideNotesRemove(n.path, a.block); } catch (e) { toast("Note: " + e.message); return; }
  answerNotesLoad(sid, true);
}
/* Ask about this: out of the notes, asked in place (as Ask on that text: its card, the answer under it). */
async function answerNoteAsk(k) {
  const sid = S.current, n = answerNotes(sid), a = n && n.asides[k]; if (!a) return;
  const text = noteText(a);
  try { await asideNotesRemove(n.path, a.block); } catch (e) { toast("Ask: " + e.message); return; }
  ASIDE.draft = { kind: "aside", id: asideId(), sid, card: a.cid, quote: a.quote, prefix: "", suffix: "" };
  ASIDE.open.add(ASIDE.draft.id);
  await asideSend(ASIDE.draft.id, text);
  answerNotesLoad(sid, true);
}
function answerNoteToggle(k) {
  const sid = S.current, n = answerNotes(sid), a = n && n.asides[k]; if (!a) return;
  const key = sid + "|" + a.block;
  if (SNOTE_OPEN.has(key)) SNOTE_OPEN.delete(key); else SNOTE_OPEN.add(key);
  decorateCard(document.getElementById("card-" + a.cid));
}
/* An open aside whose text is not in a drawn answer (its answer not drawn, or the text gone): its card under its first
   folded line instead. */
function asideLost() {
  for (const a of asidesOf(S.current).values()) {
    if (!ASIDE.open.has(a.id) || !a.cards.length || $(`.abox[data-abox="${CSS.escape(a.id)}"]`)) continue;
    const slot = $(`#card-${a.cards[0].id} .alost`);
    if (slot) { slot.innerHTML = boxHtml(a); if (asideOpen(a)) mountEditor(slot.firstChild); }
  }
}
function decorateAll() {
  if (!S.current || S.file) return;
  const anchored = new Set([...asidesOf(S.current).values()].map(a => a.anchor.card));
  answerNotesLoad(S.current);
  for (const a of (answerNotes(S.current) || { asides: [] }).asides) if (a.kind === "note" && a.cid) anchored.add(a.cid);
  if (SNOTE_DRAFT && SNOTE_DRAFT.sid === S.current) anchored.add(SNOTE_DRAFT.card);
  for (const cid of anchored) decorateCard(document.getElementById("card-" + cid));
  asideLost();
}
/* An aside's request changed: its card's thread again (the form and what is typed stay), or the whole answer's. */
function asideChanged(c) {
  if (c.origin.path) return;  // (a file's: its callout, fileAsideCard)
  if (c.sid !== S.current || S.file) return;
  const box = $(`.abox[data-abox="${CSS.escape(c.origin.id)}"]`), a = asidesOf(c.sid).get(c.origin.id);
  if (box && a && asideOpen(a) && !box.classList.contains("shut") && box.querySelectorAll(".aitem").length === a.cards.length
      && box.classList.contains("done") === asideResolved(a) && !!box.querySelector("[data-adelete]") === !asideBusy(a)) {
    box.querySelector(".athread").innerHTML = threadHtml(a);
    return;
  }
  decorateCard(document.getElementById("card-" + c.origin.card));
  asideLost();
}
/* The folded line an aside's request is in the conversation. */
function asideLineHtml(c) {
  const o = c.origin; let st = c.state === "queued" ? "queued" : ACTIVE.has(c.state) ? "working…" : c.state === "completed" ? "answered in place" : (STATE_WORD[c.state] || c.state).toLowerCase();
  const first = (asidesOf(c.sid).get(o.id) || { cards: [c] }).cards[0] === c;
  if (o.path) st = c.state === "completed" ? "answered in the file" : st;
  return `<button class="aline${o.resolved ? " done" : ""}" data-ago="${esc(o.id)}" title="${esc(o.ask || "")}\nClick: go to it, under the text">${I("chat", 12)}` +
    `<span class="atx">${first ? "Asked about" : "Follow-up on"} “${esc(shortQ(o.quote, 60))}”${o.path ? ` in ${esc(basename(o.path))}${o.lines ? ":" + esc(o.lines) : ""}` : ""}</span><span class="ast">· ${esc(st)}</span>${I("up", 11)}</button>` +
    `<div class="alost"></div>`;
}

/* ---------- acting */
async function asideSend(id, text) {
  const sid = S.current, a = asidesOf(sid).get(id);
  if (!a || !text.trim()) return;
  const o = a.anchor, first = !a.cards.length;
  const body = first
    ? `About this part of your answer #${o.card} (asked in place: your answer shows next to that text):\n${o.quote.split("\n").map(l => "> " + l).join("\n")}\n\n${text}`
    : `Follow-up on what I asked in place about your answer #${o.card} (“${shortQ(o.quote, 80)}”):\n\n${text}`;
  const origin = { kind: "aside", id, card: o.card, quote: o.quote, prefix: o.prefix || "", suffix: o.suffix || "", ask: text };
  let c;
  try { c = await api("POST", `/api/sessions/${encodeURIComponent(sid)}/send`, { text: body, origin }); }
  catch (e) { toast("Ask: " + e.message); return; }
  ASIDE.typed.delete(id);
  ASIDE.open.add(id); ASIDE.shut.delete(id);  // (asked here: it stays open for its answer until folded)
  if (ASIDE.draft && ASIDE.draft.id === id) ASIDE.draft = null;
  const box0 = $(`.abox[data-abox="${CSS.escape(id)}"]`);
  if (box0 && box0._ed) { box0._ed.setDoc("", false); }  // (emptied before the redraw: nothing typed is kept)
  if (c && c.id) upsertCard({ ...c, sid: c.sid || sid });
  const box = $(`.abox[data-abox="${CSS.escape(id)}"]`);
  if (box && box._ed && ASIDE_DESK) box._ed.focus();
}
function asideFold(id) {
  const a = asidesOf(S.current).get(id);
  ASIDE.open.delete(id);
  if (a && a.cards.length) ASIDE.shut.add(id);  // (folded to its head; a draft: gone)
  const b = $(`.abox[data-abox="${CSS.escape(id)}"]`); if (b) keepTyped(b);  // (what was typed stays, for when it opens again)
  if (!a || !a.cards.length) ASIDE.typed.delete(id);
  if (ASIDE.draft && ASIDE.draft.id === id) ASIDE.draft = null;
  if (a) { decorateCard(document.getElementById("card-" + a.anchor.card)); const lost = a.cards[0] && $(`#card-${a.cards[0].id} .alost`); if (lost) lost.innerHTML = ""; }
  if (typeof focusMain === "function") focusMain();
}
function asideToggle(id) {
  const a0 = asidesOf(S.current).get(id);
  if (a0 && asideOpen(a0)) { asideFold(id); return; }
  ASIDE.open.add(id); ASIDE.shut.delete(id);
  const a = asidesOf(S.current).get(id); if (!a) return;
  decorateCard(document.getElementById("card-" + a.anchor.card)); asideLost();
}
/* Go to an aside: its answer drawn (the earlier ones too, if it is one of them), its card open there, in view. */
function asideGo(id) {
  const a = asidesOf(S.current).get(id); if (!a) return;
  if (a.anchor.path) {  // asked in a file: there, at its callout
    const c = a.cards[a.cards.length - 1], marks = [`orbit://session/${c ? c.sid : ""}#${c ? c.id : ""})`, `orbit://aside/${id})`];
    openFile(a.anchor.path, { pinned: true });
    let k = 0; const look = () => {
      const ed = EDITORS.get(a.anchor.path);
      if (!ed || !ed.ed) { if (k++ < 40) setTimeout(look, 100); return; }
      const doc = ed.ed.view.state.doc;  // (its card there, open, as an answer's: the field under its last callout)
      for (let n = 1; n <= doc.lines; n++) if (marks.some(x => doc.line(n).text.includes(x))) {
        let e = n; while (e < doc.lines && /^>/.test(doc.line(e + 1).text)) e++;  // (its callout's end: a follow-up is in it)
        if (c) FILE_OPEN.add(`${c.sid}#${c.id}`);
        if (!ed.ed.setField || a.anchor.pdf || a.anchor.html) { ed.ed.view.dispatch({ selection: { anchor: doc.line(n).from }, scrollIntoView: true }); return; }
        fileField({ path: a.anchor.path, lines: a.anchor.lines || String(n), quote: a.anchor.quote }, doc.line(e).to, c ? { sid: c.sid, aid: id, cid: c.id } : null);
        ed.ed.refresh();
        return;
      }
    };
    look();
    return;
  }
  ASIDE.open.add(id);
  for (let k = 0; k < 50 && !document.getElementById("card-" + a.anchor.card) && $("[data-earlier]"); k++) {  // (an earlier answer: drawn)
    if (typeof showAllCards === "function") showAllCards(); else showEarlier();
  }
  decorateCard(document.getElementById("card-" + a.anchor.card)); asideLost();
  const box = $(`.abox[data-abox="${CSS.escape(id)}"]`); if (!box) return;
  setAtEnd(false);
  box.scrollIntoView({ block: "center" });
  box.classList.remove("flash"); void box.offsetWidth; box.classList.add("flash");
}
/* Delete: its questions and answers (hidden on every screen, over restarts) and their lines in the conversation. */
async function asideDelete(id) {
  const a = asidesOf(S.current).get(id); if (!a) return;
  const ok = await dialog({ title: "Delete this question?", body: `${a.cards.length > 1 ? `Its ${a.cards.length} questions and answers` : "The question and its answer"}, and ${a.cards.length > 1 ? "their lines" : "its line"} in the conversation.`, ok: "Delete", danger: true });
  if (!ok) return;
  try { await api("POST", `/api/sessions/${encodeURIComponent(S.current)}/aside`, { id, delete: true }); }
  catch (e) { toast(e.message); return; }
  ASIDE.open.delete(id); ASIDE.shut.delete(id); ASIDE.typed.delete(id);
}
async function asideResolve(id) {
  const a = asidesOf(S.current).get(id); if (!a) return;
  const on = !asideResolved(a);
  try { await api("POST", `/api/sessions/${encodeURIComponent(S.current)}/aside`, { id, resolved: on }); }
  catch (e) { toast(e.message); return; }
  if (on) asideFold(id);
}
function asideCopy(id) {
  const a = asidesOf(S.current).get(id); if (!a) return;
  copyText(`> ${a.anchor.quote.split("\n").join("\n> ")}\n\n` + a.cards.map(c => `**Q:** ${c.origin.ask || c.text}\n\n${c.answer || ""}`).join("\n\n---\n\n"));
}
function asideStop(sid, cid) {
  const c = (S.cards.get(sid) || []).find(x => x.id === cid); if (!c) return;
  if (c.state === "queued") api("POST", `/api/sessions/${encodeURIComponent(sid)}/withdraw`, { cid }).catch(e => toast(e.message));
  else sessionAction(sid, "stop");
}
/* ⌘E → Asides: every question asked in place in this conversation, a click goes there. */
function asidesMenuItems() {
  const all = [...asidesOf(S.current).values()].filter(a => a.cards.length);
  if (!all.length) return [];
  return [{ label: `Asides (${all.length})`, sub: () => all.map(a => {
    const last = a.cards[a.cards.length - 1];
    return { label: shortQ(a.cards[0].origin.ask || a.anchor.quote, 60), key: asideResolved(a) ? "resolved" : ACTIVE.has(last.state) ? "working" : last.state === "queued" ? "queued" : `#${a.anchor.card}`,
             run: () => asideGo(a.id) };
  }) }];
}

/* ---------- in a Markdown file (asidefile.py writes the answer): asked from a selection there, its question and
   answer a callout under that paragraph. The page puts the placeholder in and saves (its title's link names the aside:
   orbit://aside/AID, the server finds it by that); the answer replaces it; follow-ups are callouts after it. */
const FILE_ASIDES = new Map();  // aside id → its request's card (any session's: the live events), for a callout's head
const FILE_UNSENT = new Set();  // aside ids whose placeholder is in a file but no request was ever made (its send failed)
/* A file opened: which of its placeholders became requests (GET /api/asides, from what the sessions keep); the others
   were never sent (the server restarting as it was asked, the network): their head says so, with Send again. */
async function fileAsidesLoad(path) {
  let r; try { r = await api("GET", `/api/asides?path=${encodeURIComponent(path)}`); } catch { return; }
  for (const [aid, x] of Object.entries(r.asides || {})) if (!FILE_ASIDES.has(aid)) FILE_ASIDES.set(aid, { sid: x.sid, id: x.cid, state: x.state });
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  for (const m of ed.ed.getDoc().matchAll(/orbit:\/\/aside\/([\w-]+)\)/g)) if (!FILE_ASIDES.has(m[1])) FILE_UNSENT.add(m[1]);
  if (ed.ed.refresh) ed.ed.refresh();
}
/* Send an aside's request, again while the server restarts (a few seconds); FILE_UNSENT when it never got there. */
async function asideSendRetry(sid, payload, aid) {
  for (let k = 0; k < 6; k++) {
    try { const c = await api("POST", `/api/sessions/${encodeURIComponent(sid)}/send`, payload); FILE_UNSENT.delete(aid); return c; }
    catch (e) { if (e.status && e.status < 500 && e.status !== 409) { FILE_UNSENT.add(aid); toast("Ask: " + e.message); return null; } }
    await new Promise(ok => setTimeout(ok, 1500 + k * 500));
  }
  FILE_UNSENT.add(aid); toast("Ask: not sent (Orbit's server did not answer): Send again on its callout");
  return null;
}
const isMdFile = p => /\.(md|markdown|mdx)$/i.test(p || "");
/* What is selected in the Markdown file in front: {path, lines, quote, prefix, suffix, from, to}; null otherwise. */
function fileAskSource() {
  if (!askOn() || !S.file || !isMdFile(S.file)) return null;  // (a side tab's file too: an embedded page, fileAskSession)
  const ed = EDITORS.get(S.file); if (!ed || !ed.ed) return null;
  const v = ed.ed.view, r = v.state.selection.main; if (r.empty) return null;
  const doc = v.state.doc, quote = v.state.sliceDoc(r.from, r.to).trim(); if (!quote) return null;
  const a = doc.lineAt(r.from).number, b = doc.lineAt(r.to).number;
  return { path: S.file, lines: `${a}${b > a ? "-" + b : ""}`, quote: quote.slice(0, 2000), from: r.from, to: r.to,
           prefix: v.state.sliceDoc(Math.max(0, r.from - 48), r.from), suffix: v.state.sliceDoc(r.to, r.to + 48) };
}
/* The session that answers: the one beside the file (a file in a side tab: the session of the main tab it is beside),
   else its group's latest, else the user picks. */
function fileAskSession(done) {
  if (typeof EMBED !== "undefined" && EMBED) {  // (a side tab: this page is in the main page's frame, of this origin)
    let main = null; try { main = window.parent !== window && window.parent.S ? window.parent.S.current : null; } catch {}
    if (main) return done(main);
  }
  const sp = typeof sideSession === "function" && sideSession();
  if (sp) return done(sp.sid);
  const ss = quoteTargets();
  const mine = ss.filter(x => inView(x)).sort((x, y) => ((y.last && y.last.time) || y.created || 0) - ((x.last && x.last.time) || x.created || 0));
  if (mine.length) return done(mine[0].id);
  if (!ss.length) { toast("No session to ask: start one (⌘N)"); return; }
  menu(ss.map(x => ({ label: x.name, key: basename(x.cwd), run: () => done(x.id) })), { at: { x: innerWidth / 2 - 150, y: 140 } });
}
const qLine = q => q.replace(/\s+/g, " ").trim().slice(0, 200).replace(/\]/g, "\\]");
/* Ask in a Markdown file, as in an answer: its card under the paragraph, the keyboard in it; sent, the question is a
   callout there (the file's text: the server writes the answer into it) and the field stays under it, the keyboard
   still in it, for a follow-up (a callout after it) — until Esc. The field is in the editor (CM setField: it moves
   with the text, the callouts put in above it); the questions asked from it stay open though answered (FILE_OPEN). */
const FILE_OPEN = new Set();  // "aid" or "sid#cid": a file's questions asked (or followed up) from its field: shown open
let FILE_FIELD = null;  // the field: {path, el, ed (its input), src, chain: {sid, aid, cid} | null (the question it follows)}
function askFile(src, mode = "ask") {
  src = src || fileAskSource();
  if (!src) { toast(`Select some text in a Markdown file to ${mode === "note" ? "note" : "ask"} about it`); return; }
  const ed = EDITORS.get(src.path), doc = ed.ed.view.state.doc;
  let n = doc.lineAt(Math.min(src.to, doc.length)).number;  // under the paragraph the text ends in
  while (n < doc.lines && doc.line(n + 1).text.trim()) n++;
  ed.ed.view.dispatch({ selection: { anchor: src.to } });
  fileField(src, doc.line(n).to, null, mode);
}
const noteInFile = src => askFile(src, "note");
/* The field, under the line ending at pos: a new question's card (its head: what it is about) or, under a callout, the
   field for a follow-up. */
function fileField(src, pos, chain, mode = "ask") {
  fileFieldClose(false);
  const ed = EDITORS.get(src.path); if (!ed || !ed.ed || !ed.ed.setField) return;
  const el = document.createElement("div"), note = mode === "note";
  el.className = "abox afield" + (chain ? " afollow" : "") + (note ? " amode-note" : "");
  el.innerHTML = (chain ? "" : `<div class="ahead"><span class="akind">${note ? "Note" : "Question"}</span><span class="aabout" title="${esc(src.quote)}">About “${esc(shortQ(src.quote, 70))}”</span>` +
      `<button class="ibtn sm" data-afclose title="Cancel (Esc)">${I("x", 12)}</button></div>`) +
    `<div class="aform"><div class="aed"></div>${typeof dictBtnHtml === "function" ? dictBtnHtml() : ""}<button class="asend" title="Send (${askSendTip()}): the answer is written under it, in the file" aria-label="Send">${I("up", 14)}</button></div>`;
  const f = FILE_FIELD = { path: src.path, el, src, chain, mode };
  f.ed = CM.createEditor({ parent: el.querySelector(".aed"), doc: "", path: "aside.md",
    composer: { placeholder: note ? "Write a note: a callout here, not sent" : chain ? "Ask a follow-up" : "Ask about this", attrs: { "aria-label": note ? "A note about this text" : "Ask about this text" } },
    preview: { resolve: x => previewSrc(x, false, src.path), inline: x => md.renderInline(x) },
    extraKeys: [...askSendKeys(fileFieldSend), { key: "Escape", run: () => { fileFieldClose(true); return true; } }] });
  el.addEventListener("mousedown", e => {
    if (e.target.closest(".asend")) { e.preventDefault(); fileFieldSend(); }
    else if (e.target.closest("[data-afclose]")) { e.preventDefault(); fileFieldClose(true); }
  });
  ed.ed.setField(pos, el);
  requestAnimationFrame(() => { f.ed.focus(); el.scrollIntoView({ block: "nearest" }); });
  setTimeout(() => { if (FILE_FIELD === f && !el.contains(document.activeElement)) f.ed.focus(); }, 250);  // (a file just opened focuses its editor)
}
/* Esc (or Cancel): the field goes, its questions fold as they are when not asked from here; the keyboard to the file. */
function fileFieldClose(back) {
  const f = FILE_FIELD; if (!f) return;
  FILE_FIELD = null;
  const ed = EDITORS.get(f.path);
  if (back) { FILE_OPEN.clear(); }
  if (ed && ed.ed && ed.ed.setField) { ed.ed.setField(0, null); if (back) { ed.ed.refresh(); ed.ed.focus(); } }
  if (f.ed) f.ed.view.destroy();
}
async function fileFieldSend() {
  const f = FILE_FIELD; if (!f) return;
  const text = f.ed.getDoc(); if (!text.trim()) return;
  if (f.mode === "note") return fileNoteSend(f, text.trim());
  f.ed.setDoc("", false);
  const ask = sid => {
    if (FILE_FIELD === f) { f.el.classList.add("afollow"); const h = f.el.querySelector(".ahead"); if (h) h.remove(); f.ed.setPlaceholder("Ask a follow-up"); }
    fileAskSend(f, sid, text);
  };
  if (f.chain) ask(f.chain.sid); else fileAskSession(ask);
}
/* A note kept from the field: a "> [!note]" callout where the field is; the field goes. */
async function fileNoteSend(f, text) {
  const ed = EDITORS.get(f.path); if (!ed || !ed.ed) return;
  const v = ed.ed.view, at = ed.ed.fieldAt() != null ? ed.ed.fieldAt() : v.state.doc.length;
  const [first, ...rest] = text.split("\n");
  v.dispatch({ changes: { from: at, insert: `\n\n> [!note] ${first.trim()}` + rest.map(l => ("\n> " + l).trimEnd()).join("") } });
  fileFieldClose(true);
  await saveFile(f.path);
}
/* Ask about this, on a note's callout in a Markdown file: it becomes a question there (the note's words, about the
   paragraph above it), sent to the session as one asked from the field. */
function fileNoteAsk(path, title) {
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  const doc = ed.ed.view.state.doc;
  let n = 1; while (n <= doc.lines && !((m => m && m[1] === title)(/^>[ \t]?\[!note\][-+]?[ \t]*(.*)$/.exec(doc.line(n).text)))) n++;
  if (n > doc.lines) return;
  let e = n; while (e < doc.lines && /^>/.test(doc.line(e + 1).text)) e++;
  const text = [title, ...Array.from({ length: e - n }, (_, i) => doc.line(n + 1 + i).text.replace(/^>[ \t]?/, ""))].join("\n").trim();
  let a = n - 1; while (a >= 1 && !doc.line(a).text.trim()) a--;
  let b = a; while (b > 1 && doc.line(b - 1).text.trim() && !/^>/.test(doc.line(b - 1).text)) b--;
  const quote = a >= 1 ? doc.sliceString(doc.line(b).from, doc.line(a).to) : "";
  fileAskSession(async sid => {
    const v = ed.ed.view, d = v.state.doc, at = calloutLines(d, doc.line(n).text); if (!at) return;
    const aid = asideId();
    v.dispatch({ changes: { from: d.line(at[0]).from, to: d.line(at[1]).to, insert: `> [!question] ${qLine(text)} · [#…](orbit://aside/${aid})\n> *Answering…*` } });
    FILE_OPEN.add(aid);
    await saveFile(path);
    const lines = a >= 1 ? `${b}-${a}` : "";
    const body = `About this part of ${agentPath(path)}${lines ? ":" + lines : ""} (asked in place: Orbit writes your answer into the file under it; answer here, do not edit the file):\n${quote.split("\n").map(l => "> " + l).join("\n")}\n\n${text}`;
    const c = await asideSendRetry(sid, { text: body, origin: { kind: "aside", id: aid, path, lines, quote, ask: text } }, aid);
    if (c && c.id) { FILE_ASIDES.set(aid, { ...c, sid: c.sid || sid }); upsertCard({ ...c, sid: c.sid || sid }); FILE_OPEN.add(`${c.sid || sid}#${c.id}`); }
    ed.ed.refresh && ed.ed.refresh();
  });
}
/* The question sent from the field: its callout where the field is (the field after it), saved, then the request. */
async function fileAskSend(f, sid, text) {
  const src = f.src, ed = EDITORS.get(src.path); if (!ed || !ed.ed) return;
  const v = ed.ed.view, aid = asideId(), follow = f.chain && (f.chain.cid || (FILE_ASIDES.get(f.chain.aid) || {}).id);
  const at = ed.ed.fieldAt() != null ? ed.ed.fieldAt() : v.state.doc.length;
  const inside = f.chain && /^>/.test(v.state.doc.lineAt(at).text);  // (a follow-up: in the same callout, its thread)
  const ph = inside ? `\n>\n> **Follow-up:** ${qLine(text)} · [#…](orbit://aside/${aid})\n> *Answering…*`
    : `\n\n> [!question] ${qLine(text)} · [#…](orbit://aside/${aid})\n> *Answering…*`;
  v.dispatch({ changes: { from: at, insert: ph } });
  if (FILE_FIELD === f) requestAnimationFrame(() => f.el.scrollIntoView({ block: "nearest" }));  // (the field, under it now, in view)
  f.chain = { sid, aid, cid: null };
  FILE_OPEN.add(aid);
  await saveFile(src.path);  // (on disk before the answer can come: the server writes it there)
  const body = follow
    ? `Follow-up on what I asked in ${agentPath(src.path)} (your answer #${follow}), asked in place: Orbit writes your answer into the file under it; answer here, do not edit the file.\n\n${text}`
    : `About this part of ${agentPath(src.path)}:${src.lines} (asked in place: Orbit writes your answer into the file under it; answer here, do not edit the file):\n${src.quote.split("\n").map(l => "> " + l).join("\n")}\n\n${text}`;
  const origin = { kind: "aside", id: aid, path: src.path, lines: src.lines, quote: src.quote, prefix: src.prefix || "", suffix: src.suffix || "", ask: text };
  const c = await asideSendRetry(sid, { text: body, origin }, aid);
  if (c && c.id) {
    FILE_ASIDES.set(aid, { ...c, sid: c.sid || sid }); upsertCard({ ...c, sid: c.sid || sid });
    FILE_OPEN.add(`${c.sid || sid}#${c.id}`);
    if (f.chain && f.chain.aid === aid) f.chain.cid = c.id;
  }
  ed.ed.refresh && ed.ed.refresh();
}
/* A question's callout is its thread, as an answer's card: the head's question, then each "**Follow-up:**" line's, each
   with the lines under it (its answer) and its link: {aid} not answered yet, else {sid, cid}. */
const FOLLOW_LINE = /^\*\*Follow-up:\*\*\s*(.*?)\s*·\s*\[#(?:…|\d+)\]\((orbit:\/\/[^)]+)\)\s*$/;
function calloutThread(title, body) {
  const item = (ask, link) => {
    const a = /^orbit:\/\/aside\/([\w-]+)$/.exec(link), d = /^orbit:\/\/session\/([\w~-]+)#(\d+)$/.exec(link);
    return { ask: ask.replace(/\\\]/g, "]"), aid: a ? a[1] : "", sid: d ? d[1] : "", cid: d ? +d[2] : 0, lines: [] };
  };
  const h = /^(.*?)\s*·\s*\[#(?:…|\d+)\]\((orbit:\/\/(?:aside|session)\/[^)]+)\)\s*$/.exec(title);
  if (!h) return null;
  const items = [item(h[1], h[2])];
  for (const ln of String(body || "").split("\n")) {
    const f = FOLLOW_LINE.exec(ln.trim());
    if (f) items.push(item(f[1], f[2])); else items[items.length - 1].lines.push(ln);
  }
  return items;
}
const asideWord = c => c.state === "queued" ? "Queued: after the request running"
  : ACTIVE.has(c.state) ? ["Working", (n => n ? `${n} step${n === 1 ? "" : "s"}` : "")((c.steps || []).filter(x => x.kind === "tool").length), currentTool(c)].filter(Boolean).join(" · ") : "Writing…";
function calloutThreadHtml(items) {
  return `<div class="athread">` + items.map(it => {
    const c = it.aid && FILE_ASIDES.get(it.aid);
    let ans = it.lines.join("\n").trim(), status = "";
    if (it.aid) {  // (not answered yet: how it stands, its answer as it comes)
      ans = c ? [c.live, c.partial].filter(Boolean).join("\n\n") : "";
      status = c ? asideWord(c) : FILE_UNSENT.has(it.aid) ? "Not sent" : "Sending…";
    }
    return `<div class="aitem"><div class="aask">${esc(it.ask)}</div>` +
      (status ? `<div class="astatus${c ? " s-" + c.state : ""}"><span class="cdot"></span><span>${esc(status)}</span></div>` : "") +
      (ans ? `<div class="aans md">${renderMd(ans)}</div>` : "") + `</div>`;
  }).join("") + `</div>`;
}
/* The callout's lines [head, end] in the editor, found by a link in its head (or any of its lines). */
function calloutLines(doc, link) {
  let n = 1; while (n <= doc.lines && !doc.line(n).text.includes(link)) n++;
  if (n > doc.lines) return null;
  while (n > 1 && !/^>[ \t]?\[!/.test(doc.line(n).text) && /^>/.test(doc.line(n - 1).text)) n--;
  let e = n; while (e < doc.lines && /^>/.test(doc.line(e + 1).text)) e++;
  return [n, e];
}
/* Send again a question whose placeholder is in the file but never became a request: its words from its line, the
   text it is about from the paragraph above its callout; the same placeholder takes the answer. */
function fileAskResend(path, aid) {
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  const doc = ed.ed.view.state.doc;
  let n = 1; while (n <= doc.lines && !doc.line(n).text.includes(`orbit://aside/${aid})`)) n++;
  if (n > doc.lines) return;
  const [h] = calloutLines(doc, `orbit://aside/${aid})`);
  let a = h - 1; while (a >= 1 && !doc.line(a).text.trim()) a--;
  let b = a; while (b > 1 && doc.line(b - 1).text.trim() && !/^>/.test(doc.line(b - 1).text)) b--;
  const quote = a >= 1 ? doc.sliceString(doc.line(b).from, doc.line(a).to) : "";
  const line = doc.line(n).text.replace(/^>[ \t]?/, "").trim(), fl = FOLLOW_LINE.exec(line);
  const text = (fl ? fl[1] : line.replace(/^\[![\w-]+\][-+]?\s*/, "").replace(/\s*·\s*\[#…\]\(orbit:[^)]*\)\s*$/, "")).replace(/\\\]/g, "]");
  fileAskSession(sid => {
    const body = `About this part of ${agentPath(path)}:${b}-${a} (asked in place: Orbit writes your answer into the file under it; answer here, do not edit the file):\n${quote.split("\n").map(l => "> " + l).join("\n")}\n\n${text}`;
    const origin = { kind: "aside", id: aid, path, lines: `${b}-${a}`, quote, ask: text };
    FILE_UNSENT.delete(aid); ed.ed.refresh && ed.ed.refresh();
    asideSendRetry(sid, { text: body, origin }, aid).then(c => {
      if (c && c.id) { FILE_ASIDES.set(aid, { ...c, sid: c.sid || sid }); upsertCard({ ...c, sid: c.sid || sid }); }
      ed.ed.refresh && ed.ed.refresh();
    });
  });
}
/* Remove a question from a file, asked first: its callout (its thread) out of the file, with the blank lines before
   it; its answered requests out of the conversation too, as Delete on an answer's card does. marker: its head's link
   ("SID#CID" answered, else the aside id). */
async function fileAskRemove(path, marker) {
  const ed = EDITORS.get(path); if (!ed || !ed.ed) return;
  const link = /#\d+$/.test(marker) ? `orbit://session/${marker})` : `orbit://aside/${marker})`;
  const at0 = calloutLines(ed.ed.view.state.doc, link); if (!at0) return;
  const block0 = ed.ed.view.state.doc.sliceString(ed.ed.view.state.doc.line(at0[0]).from, ed.ed.view.state.doc.line(at0[1]).to);
  const done0 = [...block0.matchAll(/orbit:\/\/session\/([\w~-]+)#(\d+)\)/g)].length;
  const ok = await dialog({ title: "Remove this question?",
    body: done0 ? `${done0 > 1 ? `Its ${done0} questions and answers` : "The question and its answer"}, from this file and from the conversation.` : "It was never answered: its callout goes out of this file.",
    ok: "Remove", danger: true });
  if (!ok) return;
  const v = ed.ed.view, doc = v.state.doc, at = calloutLines(doc, link); if (!at) return;
  const [n, e] = at, block = doc.sliceString(doc.line(n).from, doc.line(e).to);
  let s0 = n; while (s0 > 1 && !doc.line(s0 - 1).text.trim()) s0--;
  v.dispatch({ changes: { from: s0 > 1 ? doc.line(s0 - 1).to : doc.line(n).from, to: doc.line(e).to } });
  for (const m of block.matchAll(/orbit:\/\/aside\/([\w-]+)\)/g)) FILE_UNSENT.delete(m[1]);
  saveFile(path);
  for (const m of block.matchAll(/orbit:\/\/session\/([\w~-]+)#(\d+)\)/g))
    api("POST", `/api/sessions/${encodeURIComponent(m[1])}/aside`, { cid: Number(m[2]), delete: true })
      .catch(err => { if (!/no aside|not found|no session/i.test(err.message)) toast("Remove: " + err.message); });
}
/* A question's callout in the editor (livepreview.js opts.callout): drawn as its thread (each question, how it stands,
   its answer as it comes); its head: how it stands (asking: Stop; never sent: Send again; answered: Follow up, Remove);
   open while asked, or asked from its field (FILE_OPEN), though answered. */
const calloutStatus = (title, body, type) => {
  if (type === "note") return askOn() ? { html: "", actions: [{ id: "noteask", label: "Ask about this" }] } : null;  // (a Note: Req #68)
  const items = calloutThread(title, body); if (!items) return null;
  const head = items[0], pend = items.filter(it => it.aid), last = pend[pend.length - 1];
  const thread = calloutThreadHtml(items);
  const open = items.some(it => FILE_OPEN.has(it.aid) || FILE_OPEN.has(`${it.sid}#${it.cid}`));
  const remove = { id: "remove:" + (head.aid || `${head.sid}#${head.cid}`), label: "Remove" };
  if (last) {
    const c = FILE_ASIDES.get(last.aid);
    if (!c && FILE_UNSENT.has(last.aid)) return { html: "Not sent", open: true, body: thread, actions: [{ id: "resend:" + last.aid, label: "Send again" }, remove] };
    if (!c) return { html: "Sending…", open: true, body: thread };
    const busy = ACTIVE.has(c.state) || c.state === "queued";
    return { html: c.state === "queued" ? "queued" : busy ? "answering…" : "writing…", open: true, body: thread,
             actions: busy ? [{ id: "stop:" + last.aid, label: "Stop" }] : [] };
  }
  const tail = [...items].reverse().find(it => it.cid);
  const st = items.length > 1 ? `${items.length} questions` : "";
  return askOn() ? { html: st, open, body: thread, actions: [{ id: `follow:${tail.sid}#${tail.cid}`, label: "Follow up" }, remove] }
    : { html: st, open, body: thread };
};
function calloutAction(id, title, path) {
  if (id === "noteask") { fileNoteAsk(path, title); return; }
  if (id.startsWith("stop:")) { const c = FILE_ASIDES.get(id.slice(5)); if (c) asideStop(c.sid, c.id); return; }
  if (id.startsWith("resend:")) { fileAskResend(path, id.slice(7)); return; }
  if (id.startsWith("remove:")) { fileAskRemove(path, id.slice(7)); return; }
  const m = /^follow:([\w~-]+)#(\d+)$/.exec(id), ed = EDITORS.get(path); if (!m || !ed || !ed.ed) return;
  const doc = ed.ed.view.state.doc, at = calloutLines(doc, `orbit://session/${m[1]}#${m[2]})`); if (!at) return;
  FILE_OPEN.add(`${m[1]}#${m[2]}`);
  const q = title.replace(/\s*·\s*\[#\d+\]\(orbit:[^)]*\)\s*$/, "");
  fileField({ path, lines: String(at[0]), quote: q }, doc.line(at[1]).to, { sid: m[1], aid: "", cid: +m[2] });
  ed.ed.refresh();
}
/* A request asked in a file changed (any session's, from the live events): its callout's head follows. */
function fileAsideCard(c) {
  if (!isAside(c) || !c.origin.path) return;
  FILE_ASIDES.set(c.origin.id, c);
  const ed = EDITORS.get(c.origin.path); if (ed && ed.ed && ed.ed.refresh) ed.ed.refresh();
  asideCardsRender();
}
/* The server wrote an answer into a file (asidefile.py): an editor holding it makes the same change in its text (a
   clean one: the disk's text now, not an edit; one with changes of its own: an edit, its next save writes both). */
function asideWritten(m) {
  pdfNotesChanged(m.path);  // (a PDF's notes: its highlights again)
  pageNotesChanged(m.path);  // (a page's)
  for (const [sid, n] of SNOTES) if (n && !(n instanceof Promise) && n.path === m.path) answerNotesLoad(sid, true);  // (a session's)
  const ed = EDITORS.get(m.path); if (!ed || !ed.ed) return;
  const v = ed.ed.view, doc = v.state.doc;
  let i = 0; for (let k = 1; k <= doc.lines; k++) if (doc.line(k).text.includes(`orbit://aside/${m.aid})`)) { i = k; break; }
  if (!i) return;  // (written already, or the placeholder deleted)
  const cur = doc.line(i).text;  // (a callout's head: the title; a follow-up's line in it: its link only)
  const changes = [{ from: doc.line(i).from, to: doc.line(i).to, insert: /^>[ \t]?\[!/.test(cur) || !m.link ? m.title : cur.replace(`[#…](orbit://aside/${m.aid})`, m.link) }];
  let j = i + 1, put = false;
  while (j <= doc.lines && /^>/.test(doc.line(j).text)) {
    if (doc.line(j).text.trim() === "> *Answering…*") { changes.push({ from: doc.line(j).from, to: doc.line(j).to, insert: m.body.join("\n") }); put = true; break; }
    j++;
  }
  if (!put) changes.push({ from: doc.line(j - 1).to, insert: "\n" + m.body.join("\n") });
  const clean = !ed.dirty && m.hash && ed.hash === m.old_hash;
  if (clean) ed.applying = true;
  try { v.dispatch({ changes }); } finally { ed.applying = false; }
  if (m.hash && ed.hash === m.old_hash) { ed.hash = m.hash; ed.mtime = m.mtime; ed.size = m.size; }
}

/* ---------- in a PDF drawn here (pdfview.js): the question and answer kept in the PDF's notes, a Markdown file of
   the vault (<vault>/PDF notes/<title>.md, found by its "Source:" line: asidefile.py pdf_notes), as callouts whose
   second line says where: "> *p.4* › “the text”". The text asked about is highlighted on its page (each time the page's
   text is drawn); a click shows its card (asideCard: its questions and answers, the field, the notes). */
const pdfViewOfSel = () => {
  const sel = getSelection(); if (!sel || !sel.rangeCount || sel.isCollapsed) return null;
  const n = sel.getRangeAt(0).commonAncestorContainer, el = n.nodeType === 1 ? n : n.parentElement;
  const wrap = el && el.closest(".pdfwrap");
  return wrap && wrap.parentElement && wrap.parentElement._pdf ? { view: wrap.parentElement._pdf, range: sel.getRangeAt(0) } : null;
};
function pdfAskSource() {
  if (!askOn()) return null;
  const s = pdfViewOfSel(); if (!s) return null;
  const { view, range } = s, el = n => n.nodeType === 1 ? n : n.parentElement;
  const pg = el(range.startContainer).closest(".page"), tl = el(range.startContainer).closest(".textLayer");
  const quote = String(getSelection()).replace(/-\n(?=\w)/g, "").replace(/\s+/g, " ").trim();
  if (!pg || !tl || !quote) return null;
  const before = document.createRange(); before.setStart(tl, 0); before.setEnd(range.startContainer, range.startOffset);
  const after = document.createRange(); after.setStart(range.endContainer, range.endOffset); after.setEnd(tl, tl.childNodes.length);
  return { pdf: view.ref || view.src, view, page: +pg.dataset.pageNumber, quote: quote.slice(0, 1000),
           prefix: before.toString().replace(/\s+/g, " ").slice(-48), suffix: after.toString().replace(/\s+/g, " ").slice(0, 48),
           at: () => { const rs = range.getClientRects(); return rs[rs.length - 1] || range.getBoundingClientRect(); } };
}
async function pdfTitle(view) {
  let t = "";
  try { const m = view.doc && await view.doc.getMetadata(); t = (m && m.info && m.info.Title || "").trim(); } catch {}
  return t || String(view.ref || "PDF").replace(/[?#].*$/, "").split("/").filter(Boolean).pop() || "PDF";
}
/* The session that answers a PDF's question: in a side tab, the main tab's session; else as a file's. */
function pdfAskSession(view, done) {
  if (S.current && view.host.closest("#sideframes")) return done(S.current);
  fileAskSession(done);
}
function askPdf(src, mode = "ask") {
  src = src || pdfAskSource();
  if (!src) { toast(`Select some text in the PDF to ${mode === "note" ? "note" : "ask"} about it`); return; }
  getSelection().removeAllRanges(); hideAskBtn();
  asideCard({ view: src.view, page: src.page, quote: src.quote, prefix: src.prefix, suffix: src.suffix, at: src.at(), mode }, true);
}
const noteInPdf = src => askPdf(src, "note");
async function pdfAskSend(src, sid, text) {
  let notes;
  try { notes = await api("POST", "/api/pdfnotes", { source: src.pdf, title: await pdfTitle(src.view), create: true }); }
  catch (e) { toast("Ask: " + e.message); return; }
  const aid = asideId(), q = src.quote.replace(/[“”]/g, '"');
  const ph = `> [!question] ${qLine(text)} · [#…](orbit://aside/${aid})\n> *p.${src.page}* › “${q.length > 300 ? q.slice(0, 299) + "…" : q}”\n>\n> *Answering…*`;
  const ed = EDITORS.get(notes.path);
  try {
    if (ed && ed.ed) { const v = ed.ed.view; v.dispatch({ changes: { from: v.state.doc.length, insert: "\n\n" + ph + "\n" } }); await saveFile(notes.path); }
    else await api("POST", "/api/pdfnotes/append", { path: notes.path, text: ph });
  } catch (e) { toast("Ask: " + e.message); return; }
  await pdfNotesLoad(src.view);  // (its notes known before the answer can come: aside_write finds this view)
  const body = (src.follow ? `Follow-up on what I asked about ${src.pdf} p.${src.page} (your answer #${src.follow})` : `About this part of ${src.pdf} p.${src.page}`) +
    ` (asked in place: Orbit writes your answer into the PDF's notes, ${agentPath(notes.path)}; answer here, do not edit files):\n` +
    (src.follow ? "" : src.quote.split("\n").map(l => "> " + l).join("\n") + "\n") + `\n${text}`;
  const origin = { kind: "aside", id: aid, path: notes.path, lines: "", quote: src.quote, prefix: src.prefix || "", suffix: src.suffix || "",
                   ask: text, pdf: src.pdf, page: src.page };
  try {
    const c = await api("POST", `/api/sessions/${encodeURIComponent(sid)}/send`, { text: body, origin });
    if (c && c.id) { FILE_ASIDES.set(aid, { ...c, sid: c.sid || sid }); upsertCard({ ...c, sid: c.sid || sid }); }
  } catch (e) { toast("Ask: " + e.message); }
  pdfNotesLoad(src.view);
}
/* A PDF's asides, from its notes: [{page, quote, title, kind: "question" | "note", block}]; its pages' text marked again. */
function pdfNotesParse(text) {
  const out = [], lines = String(text || "").split("\n");
  for (let i = 0; i < lines.length; i++) {
    const t = /^>[ \t]?\[!(question|note)\][-+]?[ \t]*(.*)$/.exec(lines[i]); if (!t) continue;
    let j = i + 1; while (j < lines.length && /^>/.test(lines[j])) j++;
    // (a page's: "*page*"; a conversation's: its answer's link "[#12](orbit://session/…#12)")
    const w = /^>[ \t]?(?:\*(?:p\.(\d+)|page)\*|\[#(\d+)\]\([^)]*\))\s*›\s*“(.*)”\s*$/.exec(lines[i + 1] || "");
    if (w) out.push({ page: w[1] ? +w[1] : 0, cid: w[2] ? +w[2] : 0, quote: w[3].replace(/…$/, ""), title: t[2], kind: t[1], block: lines.slice(i, j).join("\n") });
    i = j - 1;
  }
  return out;
}
async function pdfNotesLoad(view) {
  if (!askOn() && !view.notes) return;
  try {
    const n = await api("POST", "/api/pdfnotes", { source: view.ref || view.src, title: "", create: false });
    view.notes = n.path ? { path: n.path, asides: pdfNotesParse(n.text) } : null;
  } catch { return; }
  const nb = view.host.querySelector("[data-pz=notes]"); if (nb) nb.hidden = !view.notes;
  for (let i = 1; i <= (view.doc ? view.doc.numPages : 0); i++) pdfMarkPage(view, i);  // (the pages drawn: their text marked)
  asideCardsRender(nc => nc.ctx.view === view);
}
function pdfMarkPage(view, n) {
  const pv = view.viewer.getPageView && view.viewer.getPageView(n - 1);
  // (every text layer of the page: while PDF.js draws one anew, the old may still be there, hidden)
  for (const tl of pv && pv.div ? pv.div.querySelectorAll(".textLayer") : []) {
    tl.querySelectorAll("mark.ahl").forEach(m => m.replaceWith(...m.childNodes)); tl.normalize();
    ((view.notes && view.notes.asides) || []).forEach((a, k) => {
      if (a.page !== n) return;
      // (a line's end in a PDF splits a word: "retrieval-" "augmented"; selected, it came joined: hyphens are not compared)
      const r = findAnchor(tl, { quote: a.quote, prefix: "", suffix: "" }, /[\s\-\u00ad\u2010\u2011]/);
      if (r) markRange(r, "p" + k, false).forEach(m => { m.dataset.pdfaside = String(k); m.title = a.title.replace(/ · \[#.*$/, ""); if (a.kind === "note") m.classList.add("note"); });
    });
  }
}
/* A card over a PDF: in the PDF's scrolled content (it scrolls with the pages), under the text at `at` (a rect on the
   screen); where the user moved it, moved by as much (asideApply). Its text's rect is kept in the same space (its
   pointer: asideLeader). */
function pinInPdf(pop, view, at) {
  const inner = view.host.querySelector(".pdfscroll .pdfViewer"); if (!inner) { document.body.appendChild(pop); return; }
  if (getComputedStyle(inner).position === "static") inner.style.position = "relative";
  pop.classList.add("inpdf");
  if (pop.parentNode !== inner) inner.appendChild(pop);
  const k = rectScale(), ir = inner.getBoundingClientRect(), w = Math.min(pop._w || asideSize().w, inner.clientWidth - 16);
  pop.style.width = w + "px";
  const a = { left: (at.left - ir.left) / k, right: (at.right - ir.left) / k, top: (at.top - ir.top) / k, bottom: (at.bottom - ir.top) / k };
  pop._anchor = a;
  pop._def = { left: Math.max(8, Math.min(inner.clientWidth - w - 8, a.left)), top: a.bottom + 8 };
  asideApply(pop);
}
/* A click on a highlight: its card (the questions about that text and their answers, the field for the next one). */
function pdfAsideShow(view, k, at) {
  const a = view.notes && view.notes.asides[k]; if (!a) return;
  const open = ASIDE_CARDS.find(x => asideSameText(x.ctx, { view, page: a.page, quote: a.quote }));
  if (open) { asideCardClose(open); return; }  // (open: a click collapses it, Req #71)
  asideCard({ view, page: a.page, quote: a.quote, prefix: "", suffix: "", at }, false);
}
/* Cards stay until closed (Req #68): a press in the document, a scroll, another card leave them. Esc closes the one
   the keyboard is in, else the one in front, when the keyboard is in no other field (before keys.js: registered
   first). */
window.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !ASIDE_CARDS.length || (typeof modal !== "undefined" && modal)) return;
  const a = document.activeElement, inCard = a && a.closest && a.closest(".afpop");
  const nc = inCard ? ASIDE_CARDS.find(x => x.pop === inCard) : (!a || a === document.body || a.closest(".pdfwrap")) ? asideFront() : null;
  if (!nc) return;
  e.preventDefault(); e.stopImmediatePropagation();
  asideCardClose(nc);
}, true);
/* (Pressed on a highlight and let go there, nothing selected: PDF.js moves its text layer's end under the pointer as a
   press starts a selection, so the click lands on the layer, not the mark: the press says which.) */
let PDF_PRESS = null;
document.addEventListener("mousedown", e => {
  const m = e.button === 0 && e.target.closest && e.target.closest("mark.ahl[data-pdfaside]");
  PDF_PRESS = m ? { m, x: e.clientX, y: e.clientY } : null;
}, true);
document.addEventListener("mouseup", e => {
  const p = PDF_PRESS; PDF_PRESS = null;
  if (!p || Math.abs(e.clientX - p.x) + Math.abs(e.clientY - p.y) > 4) return;
  setTimeout(() => {
    if (String(getSelection()).trim()) return;  // (a selection made: Quote / Ask it, not this)
    const wrap = p.m.closest(".pdfwrap"), view = wrap && wrap.parentElement && wrap.parentElement._pdf; if (!view) return;
    pdfAsideShow(view, +p.m.dataset.pdfaside, p.m.getBoundingClientRect());
  }, 0);
}, true);
/* A PDF's notes were written (an answer came): its views mark again. */
function pdfNotesChanged(path) {
  for (const h of document.querySelectorAll(".pdfwrap")) {  // (one whose notes are not known yet: asked again, in case they are these)
    const v = h.parentElement && h.parentElement._pdf; if (v && (!v.notes || v.notes.path === path)) pdfNotesLoad(v);
  }
}

/* ---------- in a page Orbit shows (an agent's page, an .html file shown as a page: /show/<id>, beside or as a tab).
   It runs in an origin of its own, so this page cannot reach into it: pageasides.js in it (the server puts it there)
   reports a selection, a click on a highlight, its scrolling, and draws the highlights it is sent. The questions and
   answers are kept as a PDF's are, in the page's notes (<vault>/Page notes/<title>.md, found by its "Source:" line:
   the file it was shown from, else its text's hash), each callout's second line "> *page* › “the text”". */
const PAGES = new Map();  // frame → {source, title, notes}
let PAGE_SEL = null;  // the selection in a page: {fr, quote, prefix, suffix, rect()}
const pageFrames = () => [...(typeof FRAMES !== "undefined" ? FRAMES.values() : []), ...(typeof WEB_FRAMES !== "undefined" ? WEB_FRAMES.values() : [])]
  .filter(f => f && f.tagName === "IFRAME" && /\/show\/\w+/.test(f.getAttribute("src") || ""));
const pagePost = (fr, m) => { try { fr.contentWindow.postMessage(m, "*"); } catch {} };
/* A rect in the page (its own pixels) as one on this page's screen (as getBoundingClientRect gives). */
function pageRect(fr, r, vw) {
  const f = fr.getBoundingClientRect(), s = vw ? f.width / vw : rectScale();
  return { left: f.left + r.left * s, top: f.top + r.top * s, right: f.left + r.right * s, bottom: f.top + r.bottom * s, width: (r.right - r.left) * s, height: (r.bottom - r.top) * s };
}
/* A card over a page (fixed, as the page cannot hold it), under the text at `at`; where the user moved it, moved by as
   much; hidden while that text is scrolled out of the frame. Called again as the page scrolls (page-pos). */
function placeOverPage(pop, at) {
  const k = rectScale(), vw = innerWidth / S.zoom, f = pop._page.getBoundingClientRect(), w = Math.min(pop._w || asideSize().w, vw - 24);
  pop.style.width = w + "px";
  const a = { left: at.left / k, right: at.right / k, top: at.top / k, bottom: at.bottom / k };
  pop._anchor = a;
  pop._def = { left: Math.max(8, Math.min(vw - w - 8, Math.max(f.left / k + 8, Math.min(f.right / k - w - 8, a.left)))), top: a.bottom + 8 };
  pop.style.visibility = at.bottom < f.top || at.top > f.bottom ? "hidden" : "";
  asideApply(pop);
}
function pageAskSession(fr, done) {
  if (S.current && fr.closest("#sideframes")) return done(S.current);
  fileAskSession(done);
}
function askPage(src, mode = "ask") {
  src = src || PAGE_SEL;
  if (!src || !askOn()) { toast(`Select some text in the page to ${mode === "note" ? "note" : "ask"} about it`); return; }
  hideAskBtn(); pagePost(src.fr, { orbit: "page-unselect" }); PAGE_SEL = null;
  asideCard({ fr: src.fr, quote: src.quote, prefix: src.prefix, suffix: src.suffix, at: src.rect(), k: "sel", mode }, true);
}
const noteInPage = src => askPage(src, "note");
async function pageAskSend(src, sid, text) {
  const info = PAGES.get(src.fr) || {};
  let notes;
  try { notes = await api("POST", "/api/pdfnotes", { kind: "page", source: info.source, title: info.title || "Page", create: true }); }
  catch (e) { toast("Ask: " + e.message); return; }
  const aid = asideId(), q = src.quote.replace(/[“”]/g, '"');
  const ph = `> [!question] ${qLine(text)} · [#…](orbit://aside/${aid})\n> *page* › “${q.length > 300 ? q.slice(0, 299) + "…" : q}”\n>\n> *Answering…*`;
  const ed = EDITORS.get(notes.path);
  try {
    if (ed && ed.ed) { const v = ed.ed.view; v.dispatch({ changes: { from: v.state.doc.length, insert: "\n\n" + ph + "\n" } }); await saveFile(notes.path); }
    else await api("POST", "/api/pdfnotes/append", { path: notes.path, text: ph });
  } catch (e) { toast("Ask: " + e.message); return; }
  await pageNotesLoad(src.fr);  // (its notes known before the answer can come)
  const where = `the page “${info.title || "Page"}”` + (/^page:/.test(info.source || "") ? "" : ` (${info.source})`);
  const body = (src.follow ? `Follow-up on what I asked about ${where} (your answer #${src.follow})` : `About this part of ${where}`) +
    ` (asked in place: Orbit writes your answer into the page's notes, ${agentPath(notes.path)}; answer here, do not edit files):\n` +
    (src.follow ? "" : src.quote.split("\n").map(l => "> " + l).join("\n") + "\n") + `\n${text}`;
  const origin = { kind: "aside", id: aid, path: notes.path, lines: "", quote: src.quote, prefix: src.prefix || "", suffix: src.suffix || "",
                   ask: text, html: info.source || "page" };
  try {
    const c = await api("POST", `/api/sessions/${encodeURIComponent(sid)}/send`, { text: body, origin });
    if (c && c.id) { FILE_ASIDES.set(aid, { ...c, sid: c.sid || sid }); upsertCard({ ...c, sid: c.sid || sid }); }
  } catch (e) { toast("Ask: " + e.message); }
}
/* A page's asides, from its notes: sent to it to draw (each time it loads, and when its notes change). */
async function pageNotesLoad(fr) {
  const info = PAGES.get(fr); if (!info || !info.source) return;
  if (!askOn() && !info.notes) return;
  try {
    const n = await api("POST", "/api/pdfnotes", { kind: "page", source: info.source, title: "", create: false });
    info.notes = n.path ? { path: n.path, asides: pdfNotesParse(n.text) } : null;
  } catch { return; }
  pagePost(fr, { orbit: "page-marks", asides: ((info.notes && info.notes.asides) || []).map((a, k) => ({ k, quote: a.quote, title: a.title.replace(/ · \[#.*$/, ""), kind: a.kind })) });
  asideCardsRender(nc => nc.ctx.fr === fr);
}
function pageNotesChanged(path) {
  for (const [fr, info] of PAGES) {
    if (!fr.isConnected) { PAGES.delete(fr); continue; }
    if (!info.notes || info.notes.path === path) pageNotesLoad(fr);
  }
}
/* A click on a highlight in a page: its card, over the page, moving with it. */
function pageAsideShow(fr, k, at) {
  const info = PAGES.get(fr), a = info && info.notes && info.notes.asides[k]; if (!a) return;
  const open = ASIDE_CARDS.find(x => asideSameText(x.ctx, { fr, quote: a.quote }));
  if (open) { asideCardClose(open); return; }  // (open: a click collapses it, Req #71)
  asideCard({ fr, quote: a.quote, prefix: "", suffix: "", at, k }, false);
}
const pageQuoteHide = () => { if (quoteNow && quoteNow.page) hideQuoteBtn(); };  // (the page's ❝ Quote goes with its Ask)
/* The page's messages (pageasides.js): only from a page frame of this page's, read for what they say and no more. */
function pageMessage(fr, m) {
  if (!PAGES.has(fr)) PAGES.set(fr, { source: "", title: "", notes: null });
  const info = PAGES.get(fr);
  if (typeof m.source === "string" && m.source) info.source = m.source.slice(0, 1000);
  if (typeof m.title === "string") info.title = m.title.slice(0, 200);
  const r = x => x && typeof x === "object" && isFinite(x.left) && isFinite(x.top) ? pageRect(fr, x, +m.vw || 0) : null;
  const pops = () => [...document.querySelectorAll(".afpop")].filter(p => p._page === fr);
  if (m.orbit === "page-ready") {
    pageNotesLoad(fr);
    const z = (LS.get("pageZoom", {}) || {})[info.source];  // (its zoom, kept per source: ⌘= ⌘- ⌘0 in it)
    if (z && z !== 1) pagePost(fr, { orbit: "page-zoom", z });
  }
  else if (m.orbit === "page-link" && typeof m.url === "string" && /^orbit:\/\/session\/[\w~-]+(#\d+)?$/.test(m.url)) openUrl(m.url);
  else if (m.orbit === "page-zoom" && info.source && isFinite(m.z)) {
    const all = LS.get("pageZoom", {}) || {};
    if (+m.z === 1) delete all[info.source]; else all[info.source] = Math.max(0.3, Math.min(4, +m.z));
    const ks = Object.keys(all); if (ks.length > 300) delete all[ks[0]];
    LS.set("pageZoom", all);
  }
  else if (m.orbit === "page-sel") {
    const s = m.sel;
    if (!s || !askOn() || typeof s.quote !== "string" || !s.quote.trim() || !r(s.rect)) {
      if (PAGE_SEL && PAGE_SEL.fr === fr) { PAGE_SEL = null; if (askBtn.dataset.page) { delete askBtn.dataset.page; hideAskBtn(); } pageQuoteHide(); }
      return;
    }
    const at = r(s.rect);
    PAGE_SEL = { fr, quote: s.quote.slice(0, 1000), prefix: String(s.prefix || "").slice(-48), suffix: String(s.suffix || "").slice(0, 48), rect: () => at };
    if (!ASIDE_DESK) return;
    const k = rectScale(), vw = innerWidth / S.zoom, top = Math.max(8, at.top / k - 32) + "px";
    // ❝ Quote, then Ask (Req #57): the quote goes to the session in front when the page is beside it, else (the page
    // in front, as a file) to the session beside; its reference: the page's title · source
    quoteNow = { text: PAGE_SEL.quote, ref: [info.title, info.source].filter(Boolean).join(" · ") || "page", file: !!S.file, at: () => at, page: true };
    quoteBtn.style.left = Math.min(vw - 160, Math.max(8, at.right / k + 6)) + "px";
    quoteBtn.style.top = top;
    quoteBtn.classList.add("show");
    askBtn.dataset.page = "1";
    askBtn.style.left = (parseFloat(quoteBtn.style.left) + quoteBtn.offsetWidth + 4) + "px";
    askBtn.style.top = top;
    askBtn.classList.add("show");
    placeNoteBtn(true);
  } else if (m.orbit === "page-mark") { const at = r(m.rect); if (at && Number.isInteger(m.k)) pageAsideShow(fr, m.k, at); }
  else if (m.orbit === "page-pos") { const at = r(m.rect); if (at) for (const p of pops()) if (p._pk === m.k) placeOverPage(p, at); }
  else if (m.orbit === "page-esc") {  // Esc in the page: its card in front closes (a press there leaves them: Req #68)
    const nc = [...ASIDE_CARDS].reverse().find(x => x.pop._page === fr); if (nc) asideCardClose(nc);
  } else if (m.orbit === "page-menu" && typeof docMenuPage === "function") {  // ⌘E, a right click: the documents' menu (docmenu.js)
    docMenuPage(fr, m, info, r(m.sel && m.sel.rect) || r(m.at));
  }
}
if (ASIDE_DESK) document.addEventListener("mousedown", e => {  // (a press on this page, not the Ask button: a page's selection is let go)
  if (askBtn.dataset.page && !askBtn.contains(e.target) && !noteBtn.contains(e.target) && !quoteBtn.contains(e.target)) { delete askBtn.dataset.page; PAGE_SEL = null; hideAskBtn(); pageQuoteHide(); }
}, true);
if (ASIDE_DESK && !(typeof EMBED !== "undefined" && EMBED)) addEventListener("message", e => {
  const m = e.data; if (!m || typeof m.orbit !== "string" || !m.orbit.startsWith("page-")) return;
  const fr = pageFrames().find(f => f.contentWindow === e.source); if (fr) pageMessage(fr, m);
});

/* ---------- over a PDF or a page: a question's card, as an answer's. Under its text (moving with it): its thread
   (the questions about that text in the notes, in order: progress and the answer as it comes), the field for the next
   one; asked, it stays, the keyboard still in its field. Cards stay until closed (× or Esc; one with something typed
   asks first), several at once, the one pressed in front (Req #68); each is a window of its own: its edges and corners
   resize it, its head moves it, a double click on the head puts it back under its text; under its text a caret on its
   top edge points there, moved away a dashed line (Req #69). Its size is kept for the next card; where it was moved
   is not. Reopening the document opens none: its highlights do. */
const ASIDE_CARDS = [];  // [{ctx: {view, page | fr, k; quote, prefix, suffix, at}, pop, ed}], the one in front last
const asideFront = () => ASIDE_CARDS[ASIDE_CARDS.length - 1] || null;
const asideCardKey = q => { q = String(q || "").replace(/[“”]/g, '"'); return q.length > 300 ? q.slice(0, 299) : q; };  // (as the notes keep it)
const asideCardAsk = title => title.replace(/ · \[#[^\]]*\]\(orbit:[^)]*\)\s*$/, "");
const asideCardAid = title => (/orbit:\/\/aside\/([\w-]+)\)/.exec(title) || [])[1];
const asideCardNotes = ctx => ctx.view ? ctx.view.notes : (PAGES.get(ctx.fr) || {}).notes;
const asideSameText = (a, b) => (a.view ? a.view === b.view && a.page === b.page : a.fr === b.fr) && asideCardKey(a.quote) === asideCardKey(b.quote);
function asideCardItems(ctx) {
  const n = asideCardNotes(ctx), key = asideCardKey(ctx.quote);
  return ((n && n.asides) || []).map((a, k) => ({ ...a, k })).filter(a => a.quote === key && (!ctx.view || a.page === ctx.page));
}
const noteText = a => [a.title, ...a.block.split("\n").slice(2).map(l => l.replace(/^>[ \t]?/, ""))].join("\n").replace(/\n{3,}/g, "\n\n").trim();
function asideCardThread(items) {
  return items.map(a => {
    if (a.kind === "note") return `<div class="aitem anoteitem"><div class="anotetext md">${renderMd(noteText(a))}</div>` +
      `<div class="aacts"><button class="btn sm" data-anask="${a.k}" title="Ask the session about this note and the text: it becomes a question">Ask about this</button>` +
      `<button class="btn sm" data-andel="${a.k}" title="Delete this note">Delete</button></div></div>`;
    const aid = asideCardAid(a.title), c = aid && FILE_ASIDES.get(aid);
    let body = a.block.split("\n").slice(2).map(l => l.replace(/^>[ \t]?/, "")).join("\n").trim(), status = "", stop = "";
    if (aid) {  // (not answered yet: how it stands, the answer as it comes)
      const active = c && ACTIVE.has(c.state), n = c ? (c.steps || []).filter(x => x.kind === "tool").length : 0;
      body = c ? [c.live, c.partial].filter(Boolean).join("\n\n") : "";
      status = !c ? (FILE_UNSENT.has(aid) ? "Not sent" : "Sending…") : c.state === "queued" ? "Queued: after the request running"
        : active ? ["Working", n ? `${n} step${n === 1 ? "" : "s"}` : "", currentTool(c)].filter(Boolean).join(" · ") : "Writing…";
      if (c && (active || c.state === "queued")) stop = `<button class="btn sm" data-anstop="${esc(aid)}" title="Stop it">Stop</button>`;
    }
    return `<div class="aitem"><div class="aask">${esc(asideCardAsk(a.title))}</div>` +
      (status ? `<div class="astatus${c ? " s-" + c.state : ""}"><span class="cdot"></span><span>${esc(status)}</span>${stop}</div>` : "") +
      (body ? `<div class="aans md">${renderMd(body)}</div>` : "") + `</div>`;
  }).join("");
}
function asideCardFront(nc) {
  const i = ASIDE_CARDS.indexOf(nc); if (i < 0) return;
  ASIDE_CARDS.splice(i, 1); ASIDE_CARDS.push(nc);
  ASIDE_CARDS.forEach((x, n) => {  // (in order, the one in front last: over a page above the app's own layers' floor, in a PDF within it)
    x.pop.style.zIndex = String((x.pop.classList.contains("inpdf") ? 5 : 45) + n);
    if (x.pop._leader) x.pop._leader.style.zIndex = x.pop.style.zIndex;
  });
}
function asideCard(ctx, focus) {
  const had = ASIDE_CARDS.find(x => asideSameText(x.ctx, ctx));  // (its card open already: to the front)
  if (had) { if (ctx.mode) asideCardMode(had, ctx.mode); asideCardFront(had); if (focus) had.ed.focus(); return had; }
  const pop = document.createElement("div");
  pop.className = "afpop abox anote " + (ctx.view ? "apdf" : "apage");
  pop.innerHTML = `<div class="ahead"><span class="amodes"><button class="amode" data-amode="ask" title="Ask the session about this text">Question</button>` +
    `<button class="amode" data-amode="note" title="A note for yourself: kept in the notes, not sent">Note</button></span><span class="aabout"></span><span class="ast"></span>` +
    `<button class="btn sm" data-apnotes hidden>Notes</button><button class="btn sm" data-afdel hidden title="Delete what is kept about this text, and its highlight">Delete</button>` +
    `<button class="btn sm" data-afclose title="Collapse (Esc): the card goes; the highlight and what is in it stay">Collapse</button></div>` +
    `<div class="athread"></div>` +
    `<div class="aform"><div class="aed"></div>${typeof dictBtnHtml === "function" ? dictBtnHtml() : ""}<button class="asend" title="Send (${askSendTip()}): kept in the notes, the answer under it" aria-label="Send">${I("up", 14)}</button></div>`;
  const nc = { ctx, pop, ed: null, mode: "ask" };
  if (ctx.view) pinInPdf(pop, ctx.view, ctx.at);
  else { document.body.appendChild(pop); pop._page = ctx.fr; pop._pk = ctx.k; placeOverPage(pop, ctx.at); pagePost(ctx.fr, { orbit: "page-open", k: ctx.k }); }
  nc.ed = pop._ed = CM.createEditor({ parent: pop.querySelector(".aed"), doc: "", path: "aside.md",
    composer: { placeholder: "Ask about this", attrs: { "aria-label": "Ask about this text" } },
    preview: { resolve: x => previewSrc(x, false, "/x.md"), inline: x => md.renderInline(x) },
    extraKeys: [...askSendKeys(() => asideCardSubmit(nc)), { key: "Escape", run: () => { asideCardClose(nc); return true; } }] });
  pop.addEventListener("mousedown", e => {
    asideCardFront(nc);
    if (e.target.closest(".asend")) { e.preventDefault(); asideCardSubmit(nc); }
  });
  pop.addEventListener("click", e => {
    const notes = asideCardNotes(ctx), st = e.target.closest("[data-anstop]"), md = e.target.closest("[data-amode]");
    const na = e.target.closest("[data-anask]"), nd = e.target.closest("[data-andel]");
    if (md) { asideCardMode(nc, md.dataset.amode); nc.ed.focus(); }
    else if (na) asideNoteAsk(nc, +na.dataset.anask);
    else if (nd) asideNoteDelete(nc, +nd.dataset.andel);
    else if (e.target.closest("[data-afclose]")) asideCardClose(nc);
    else if (e.target.closest("[data-afdel]")) asideCardDelete(nc);
    else if (e.target.closest("[data-apnotes]") && notes) openFile(notes.path, { pinned: true });
    else if (st) { const c = FILE_ASIDES.get(st.dataset.anstop); if (c) asideStop(c.sid, c.id); }
  });
  ASIDE_CARDS.push(nc);
  const items = asideCardItems(ctx);  // (opened on a highlight with notes only: a note's card)
  asideCardMode(nc, ctx.mode || (items.length && items.every(a => a.kind === "note") ? "note" : "ask"), true);
  asideFrame(pop);
  asideCardFront(nc);
  asideCardRender(nc);
  if (focus) nc.ed.focus();
  return nc;
}
function asideCardsRender(which = () => true) { for (const nc of [...ASIDE_CARDS]) if (which(nc)) asideCardRender(nc); }
function asideCardRender(nc) {
  if (!nc) return;
  if (!nc.pop.isConnected) { asideCardForget(nc); return; }
  const items = asideCardItems(nc.ctx), notes = asideCardNotes(nc.ctx), busy = items.some(a => asideCardAid(a.title));
  const qs = items.filter(a => a.kind !== "note").length, ns = items.length - qs;
  const ab = nc.pop.querySelector(".aabout");
  ab.textContent = items.length ? shortQ(asideCardAsk(items[0].title), 80) : `About “${shortQ(nc.ctx.quote, 60)}”`; ab.title = nc.ctx.quote;
  nc.pop.querySelector(".ast").textContent = busy ? "answering…" : [qs > 1 ? `${qs} questions` : qs ? "answered" : "", ns > 1 ? `${ns} notes` : ns ? "a note" : ""].filter(Boolean).join(" · ");
  const nb = nc.pop.querySelector("[data-apnotes]"); nb.hidden = !(notes && notes.path); if (notes) nb.title = notes.path;
  nc.pop.querySelector("[data-afdel]").hidden = !items.length;
  const th = nc.pop.querySelector(".athread"), end = th.scrollHeight - th.scrollTop - th.clientHeight < 8;
  th.innerHTML = asideCardThread(items); th.hidden = !items.length;
  if (end || busy) th.scrollTop = th.scrollHeight;  // (the newest in view, as it comes)
  nc.ed.setPlaceholder(nc.mode === "note" ? "Write a note: kept in the notes, not sent" : qs ? "Ask a follow-up" : "Ask about this");
  if (!nc.ctx.view && items.length && nc.pop._pk === "sel") { nc.pop._pk = items[0].k; pagePost(nc.ctx.fr, { orbit: "page-open", k: items[0].k }); }  // (its highlight now: moves with it)
}
const asideCardForget = nc => { const i = ASIDE_CARDS.indexOf(nc); if (i >= 0) ASIDE_CARDS.splice(i, 1); };
/* A card closed (× or Esc): one with something typed in it asks first. */
async function asideCardClose(nc) {
  if (!nc || nc.closing) return;
  if (nc.ed && nc.ed.getDoc().trim()) {
    nc.closing = true;
    const ok = await confirmDialog({ title: "Collapse this card?", body: "What is typed in it is not kept.", ok: "Collapse", danger: true });
    nc.closing = false;
    if (!ok) { nc.ed.focus(); return; }
  }
  asideCardDrop(nc);
  const f = asideFront(); if (f && f.pop.style.visibility !== "hidden") f.ed.focus();
}
function asideCardDrop(nc) {
  asideCardForget(nc);
  const pop = nc.pop;
  if (pop._ed) { pop._ed.view.destroy(); pop._ed = null; }
  if (pop._page && !ASIDE_CARDS.some(x => x.pop._page === pop._page)) pagePost(pop._page, { orbit: "page-open" });
  if (pop._leader) pop._leader.remove();
  pop.remove();
}
/* A PDF zoomed: its cards stay (Req #68), scaled with its pages for now; each goes back under its text once that page's
   text is drawn again and its highlight found (a question not sent yet has none: where it was, scaled). */
function asidePdfScaled(view, scale) {
  const old = view._scale || scale; view._scale = scale;
  if (!old || old === scale) return;
  const f = scale / old;
  for (const nc of ASIDE_CARDS) {
    if (nc.ctx.view !== view) continue;
    const p = nc.pop;
    if (p._anchor) for (const k of ["left", "right", "top", "bottom"]) p._anchor[k] *= f;
    if (p._def) { p._def.left *= f; p._def.top *= f; }
    asideApply(p);
  }
}
function asidePdfRepin(view, page) {
  for (const nc of ASIDE_CARDS) {
    if (nc.ctx.view !== view || nc.ctx.page !== page) continue;
    const it = asideCardItems(nc.ctx)[0]; if (!it) continue;
    const m = view.host.querySelector(`.page[data-page-number="${page}"] mark.ahl[data-pdfaside="${it.k}"]`);
    if (m) pinInPdf(nc.pop, view, m.getBoundingClientRect());
  }
}
/* Sent from a card: a follow-up to the last question there (its session), else a new one (the session beside). */
function asideCardSend(nc) {
  if (!nc || !ASIDE_CARDS.includes(nc)) return;
  const text = nc.ed.getDoc(); if (!text.trim()) return;
  const ctx = nc.ctx, items = asideCardItems(ctx), last = items[items.length - 1];
  let sid = null, follow = null;
  if (last) {
    const m = /orbit:\/\/session\/([\w~-]+)#(\d+)\)/.exec(last.title), c = FILE_ASIDES.get(asideCardAid(last.title));
    if (m) { sid = m[1]; follow = m[2]; } else if (c) { sid = c.sid; follow = c.id; }
  }
  const go = async sid => {
    if (ASIDE_CARDS.includes(nc)) nc.ed.setDoc("", false);
    const src = { quote: ctx.quote, prefix: ctx.prefix || "", suffix: ctx.suffix || "", follow };
    if (ctx.view) await pdfAskSend({ ...src, pdf: ctx.view.ref || ctx.view.src, view: ctx.view, page: ctx.page }, sid, text);
    else await pageAskSend({ ...src, fr: ctx.fr }, sid, text);
    asideCardRender(nc);
  };
  if (sid) go(sid); else if (ctx.view) pdfAskSession(ctx.view, go); else pageAskSession(ctx.fr, go);
}
/* Delete (Req #71): what is kept about this text goes from the document's notes (its questions, their answers, its
   notes), its highlight with it, and an answered question from the conversation too; asked first, saying what goes. */
async function asideCardDelete(nc) {
  const ctx = nc.ctx, n = asideCardNotes(ctx), items = asideCardItems(ctx); if (!n || !items.length) return;
  const qs = items.filter(a => a.kind !== "note"), ns = items.length - qs.length;
  const answered = qs.some(a => /orbit:\/\/session\//.test(a.title) || a.block.split("\n").length > 3);
  const what = [qs.length ? (qs.length > 1 ? `these ${qs.length} questions` : "this question") + (answered ? (qs.length > 1 ? " and their answers" : " and its answer") : "") : "",
                ns ? (ns > 1 ? `these ${ns} notes` : "this note") : ""].filter(Boolean).join(" and ");
  if (!await confirmDialog({ title: `Delete ${what} and the highlight?`, body: `From ${basename(n.path)}${answered ? ", and the answers from the conversation" : ""}.`, ok: "Delete", danger: true })) return;
  try { for (const a of items) await asideNotesRemove(n.path, a.block); } catch (e) { toast("Delete: " + e.message); return; }
  for (const a of qs) {  // (an answered question: its request out of the conversation, as a Markdown file's Remove does)
    const m = /orbit:\/\/session\/([\w~-]+)#(\d+)\)/.exec(a.title);
    if (m) api("POST", `/api/sessions/${encodeURIComponent(m[1])}/aside`, { cid: Number(m[2]), delete: true })
      .catch(err => { if (!/no aside|not found|no session/i.test(err.message)) toast("Delete: " + err.message); });
  }
  asideCardDrop(nc);
  await asideNotesReload(ctx);
}
/* The card's field sends a question (Question) or keeps a note (Note), as its head says. */
function asideCardSubmit(nc) { if (nc.mode === "note") asideNoteSend(nc); else asideCardSend(nc); }
function asideCardMode(nc, mode, quiet) {
  nc.mode = mode === "note" ? "note" : "ask";
  nc.pop.classList.toggle("amode-note", nc.mode === "note");
  nc.pop.querySelectorAll("[data-amode]").forEach(b => b.classList.toggle("on", b.dataset.amode === nc.mode));
  const sb = nc.pop.querySelector(".asend");
  if (sb) sb.title = nc.mode === "note" ? `Keep the note (${askSendTip()}): in the notes, nothing sent` : `Send (${askSendTip()}): kept in the notes, the answer under it`;
  if (!quiet) asideCardRender(nc);
}
/* Notes (Req #68): a note for yourself about the text, kept where its questions are (the document's notes file, a
   "> [!note]" callout with the same second line), highlighted in a tint of its own; nothing goes to an agent. */
async function asideNotesFile(ctx) {
  const info = ctx.view ? null : PAGES.get(ctx.fr) || {};
  return ctx.view ? api("POST", "/api/pdfnotes", { source: ctx.view.ref || ctx.view.src, title: await pdfTitle(ctx.view), create: true })
    : api("POST", "/api/pdfnotes", { kind: "page", source: info.source, title: info.title || "Page", create: true });
}
const asideNotesReload = ctx => ctx.view ? pdfNotesLoad(ctx.view) : pageNotesLoad(ctx.fr);
async function asideNoteSend(nc) {
  const text = nc.ed.getDoc().trim(); if (!text) return;
  const ctx = nc.ctx, q = ctx.quote.replace(/[“”]/g, '"'), lines = text.split("\n");
  const block = `> [!note] ${lines[0].trim()}\n> ${ctx.view ? `*p.${ctx.page}*` : "*page*"} › “${q.length > 300 ? q.slice(0, 299) + "…" : q}”` +
    (lines.length > 1 ? "\n>\n" + lines.slice(1).map(l => ("> " + l).trimEnd()).join("\n") : "");
  let notes;
  try {
    notes = await asideNotesFile(ctx);
    const ed = EDITORS.get(notes.path);
    if (ed && ed.ed) { const v = ed.ed.view; v.dispatch({ changes: { from: v.state.doc.length, insert: "\n\n" + block + "\n" } }); await saveFile(notes.path); }
    else await api("POST", "/api/pdfnotes/append", { path: notes.path, text: block });
  } catch (e) { toast("Note: " + e.message); return; }
  if (ASIDE_CARDS.includes(nc)) nc.ed.setDoc("", false);
  await asideNotesReload(ctx);
  asideCardRender(nc);
}
/* A callout out of the notes (its exact lines and the blank lines before them): in its editor when it is open. */
async function asideNotesRemove(path, block) {
  const ed = EDITORS.get(path);
  if (ed && ed.ed) {
    const v = ed.ed.view, t = v.state.doc.toString(), i = t.indexOf(block); if (i < 0) return;
    let j = i; while (j > 0 && t[j - 1] === "\n") j--;
    v.dispatch({ changes: { from: j, to: i + block.length } });
    await saveFile(path);
  } else await api("POST", "/api/pdfnotes/remove", { path, block });
}
async function asideNoteDelete(nc, k) {
  const n = asideCardNotes(nc.ctx), a = n && n.asides[k]; if (!a || a.kind !== "note") return;
  if (!await confirmDialog({ title: "Delete this note?", body: shortQ(noteText(a), 160), ok: "Delete", danger: true })) return;
  try { await asideNotesRemove(n.path, a.block); } catch (e) { toast("Note: " + e.message); return; }
  await asideNotesReload(nc.ctx);
  asideCardRender(nc);
}
/* Ask about this: the note becomes a question (the note and the text it is about go to the session; its callout is
   the question's now, the answer under it). */
function asideNoteAsk(nc, k) {
  const ctx = nc.ctx, n = asideCardNotes(ctx), a = n && n.asides[k]; if (!a || a.kind !== "note") return;
  const text = noteText(a);
  const go = async sid => {
    try { await asideNotesRemove(n.path, a.block); } catch (e) { toast("Ask: " + e.message); return; }
    asideCardMode(nc, "ask", true);
    const src = { quote: ctx.quote, prefix: ctx.prefix || "", suffix: ctx.suffix || "" };
    if (ctx.view) await pdfAskSend({ ...src, pdf: ctx.view.ref || ctx.view.src, view: ctx.view, page: ctx.page }, sid, text);
    else await pageAskSend({ ...src, fr: ctx.fr }, sid, text);
    asideCardRender(nc);
  };
  if (ctx.view) pdfAskSession(ctx.view, go); else pageAskSession(ctx.fr, go);
}
/* The card as a window (Req #69): eight handles resize it (at least 320×140), its head moves it (its buttons still
   click), a double click on the head puts it back under its text. Drags go through edgeDrag (its shield: a PDF or a
   frame under the pointer does not take them). Its size is kept for the next card. */
const asideSize = () => Object.assign({ w: 560, h: 0 }, LS.get("asideSize", {}));
const ASIDE_DIRS = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];
function asideFrame(pop) {
  const { h } = asideSize(); if (h) pop.style.height = h + "px";
  pop.insertAdjacentHTML("beforeend", ASIDE_DIRS.map(d => `<div class="arz arz-${d}" data-rz="${d}"></div>`).join("") + `<div class="acaret"></div>`);
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "aleader" + (pop.classList.contains("inpdf") ? " inpdf" : ""));
  svg.setAttribute("width", "1"); svg.setAttribute("height", "1");
  svg.innerHTML = `<path fill="none"/><circle r="4"/>`;
  pop.parentNode.insertBefore(svg, pop);
  pop._leader = svg;
  pop.addEventListener("mousedown", e => {
    const rz = e.target.closest("[data-rz]");
    if (!rz && !(e.target.closest(".ahead") && !e.target.closest("button, a, input, [contenteditable]"))) return;
    e.preventDefault(); e.stopPropagation();
    const nc = ASIDE_CARDS.find(x => x.pop === pop); if (nc) asideCardFront(nc);
    // a double click on the head: back under its text (told by the press's count: the first press's drag shield
    // takes the second click, so no dblclick reaches the head)
    if (!rz && e.detail >= 2) { pop._off = null; asideApply(pop); return; }
    const k = rectScale(), x0 = e.clientX, y0 = e.clientY, d = rz ? rz.dataset.rz : "";
    const r0 = { l: pop.offsetLeft, t: pop.offsetTop, w: pop.offsetWidth, h: pop.offsetHeight };
    pop.classList.add("moving");
    edgeDrag(rz ? getComputedStyle(rz).cursor : "grabbing", ev => {
      const dx = (ev.clientX - x0) / k, dy = (ev.clientY - y0) / k;
      let { l, t, w, h } = r0;
      if (!d) { l += dx; t += dy; }
      if (d.includes("e")) w = Math.max(320, r0.w + dx);
      if (d.includes("w")) { w = Math.max(320, r0.w - dx); l = r0.l + r0.w - w; }
      if (d.includes("s")) h = Math.max(140, r0.h + dy);
      if (d.includes("n")) { h = Math.max(140, r0.h - dy); t = r0.t + r0.h - h; }
      pop.style.left = l + "px"; pop.style.top = t + "px"; pop.style.width = w + "px";
      if (/[ns]/.test(d)) pop.style.height = h + "px";
      pop._w = w;
      if (pop._def) pop._off = { dx: l - pop._def.left, dy: t - pop._def.top };
      asideLeader(pop);
    }, () => {
      pop.classList.remove("moving");
      LS.set("asideSize", { w: Math.round(pop.offsetWidth), h: pop.style.height ? Math.round(pop.offsetHeight) : 0 });
    });
  }, true);
  asideApply(pop);
}
/* Where its place under the text says, moved by what the user moved it; then its pointer. */
function asideApply(pop) {
  if (!pop._def) return;
  const o = pop._off || { dx: 0, dy: 0 };
  pop.style.left = pop._def.left + o.dx + "px"; pop.style.top = pop._def.top + o.dy + "px";
  asideLeader(pop);
}
/* Its pointer at its text: under it, a caret on its top edge; moved away, a dashed line from its nearest edge (beside
   the text: from its side) to a dot at the text. */
function asideLeader(pop) {
  const a = pop._anchor, svg = pop._leader, caret = pop.querySelector(".acaret"); if (!svg || !caret) return;
  const l = pop.offsetLeft, t = pop.offsetTop, w = pop.offsetWidth, h = pop.offsetHeight;
  const ax = a ? Math.min(a.right, a.left + 60) - Math.min(30, (a.right - a.left) / 2) : 0;
  const away = pop._off && (Math.abs(pop._off.dx) > 2 || Math.abs(pop._off.dy) > 2);
  caret.hidden = !a || away || pop.style.visibility === "hidden" || ax < l + 10 || ax > l + w - 10;
  if (!caret.hidden) caret.style.left = ax - l + "px";
  svg.style.display = a && away && pop.style.visibility !== "hidden" ? "" : "none";
  if (svg.style.display) return;
  const below = t >= a.bottom, ay = below ? a.bottom : t + h <= a.top ? a.top : (a.top + a.bottom) / 2;
  const cx = Math.max(l, Math.min(l + w, ax)), cy = below ? t : t + h <= a.top ? t + h : Math.max(t, Math.min(t + h, ay));
  const side = !below && t + h > a.top;
  const sx = side ? (ax < l ? l : l + w) : cx, sy = side ? Math.max(t + 12, Math.min(t + h - 12, ay)) : cy;
  const my = (sy + ay) / 2, mx = (sx + ax) / 2;
  svg.querySelector("path").setAttribute("d", side ? `M${sx} ${sy} C${mx} ${sy} ${mx} ${ay} ${ax} ${ay}` : `M${sx} ${sy} C${sx} ${my} ${ax} ${my} ${ax} ${ay}`);
  const c = svg.querySelector("circle"); c.setAttribute("cx", ax); c.setAttribute("cy", ay);
}

/* ---------- the Ask button: beside Quote, at a selection in an answer (the desktop's; the phone's pill: m-conv.js) */
const askBtn = document.createElement("button");
askBtn.id = "askbtn"; askBtn.title = "Ask about the selection, here: the answer shows under it (⌘E → Ask here)";
askBtn.innerHTML = `${I("chat", 13)}<span>Ask</span>`;
if (ASIDE_DESK) document.body.appendChild(askBtn);
/* Note beside Ask (Req #71), where a note can be kept: a PDF, a page, a Markdown file (an answer has no notes file). */
const noteBtn = document.createElement("button");
noteBtn.id = "notebtn"; noteBtn.className = "askpill"; noteBtn.title = "A note about the selection, for yourself: kept with the document (an answer's: the session's notes), not sent";
noteBtn.innerHTML = `${I("pencil", 13)}<span>Note</span>`;
if (ASIDE_DESK) document.body.appendChild(noteBtn);
function placeNoteBtn(can) {
  if (!can || !askBtn.classList.contains("show")) { noteBtn.classList.remove("show"); return; }
  noteBtn.style.left = (parseFloat(askBtn.style.left) + askBtn.offsetWidth + 4) + "px";
  noteBtn.style.top = askBtn.style.top;
  noteBtn.classList.add("show");
}
function hideAskBtn() { askBtn.classList.remove("show"); noteBtn.classList.remove("show"); }
function placeAskBtn() {
  if (askBtn.dataset.page && PAGE_SEL) return;  // (a page's selection: placed by its message)
  delete askBtn.dataset.page;
  const qb = $("#quotebtn");
  if (!qb || !qb.classList.contains("show") || (!asideAnchorFromSelection() && !fileAskSource() && !pdfAskSource())) { hideAskBtn(); return; }
  askBtn.style.left = (parseFloat(qb.style.left) + qb.offsetWidth + 4) + "px";
  askBtn.style.top = qb.style.top;
  askBtn.classList.add("show");
  placeNoteBtn(!!(fileAskSource() || pdfAskSource() || asideAnchorFromSelection()));
}
if (ASIDE_DESK) {
  document.addEventListener("selectionchange", () => { clearTimeout(placeAskBtn.t); placeAskBtn.t = setTimeout(placeAskBtn, 150); });
  document.addEventListener("scroll", hideAskBtn, true);
  askBtn.addEventListener("mousedown", e => { e.preventDefault(); if (askBtn.dataset.page && PAGE_SEL) askPage(); else if (pdfAskSource()) askPdf(); else if (S.file) askFile(); else askHere(); });
  noteBtn.addEventListener("mousedown", e => { e.preventDefault(); if (askBtn.dataset.page && PAGE_SEL) noteInPage(); else if (pdfAskSource()) noteInPdf(); else if (S.file) noteInFile(); else noteInAnswer(); });
}

/* ---------- the clicks and keys of marks, markers, folded lines and cards */
$("#cards").addEventListener("click", e => {
  const t = e.target;
  const sn = t.closest("mark.ahl[data-snote], [data-sntoggle], [data-snask], [data-sndel], [data-snsave], [data-sncancel]");
  if (sn) {  // (a note on an answer)
    if (sn.dataset.snask) answerNoteAsk(+sn.dataset.snask);
    else if (sn.dataset.sndel) answerNoteDelete(+sn.dataset.sndel);
    else if (sn.hasAttribute("data-snsave")) answerNoteSave();
    else if (sn.hasAttribute("data-sncancel")) answerNoteCancel();
    else if (!window.getSelection().toString()) answerNoteToggle(+(sn.dataset.snote || sn.dataset.sntoggle));
    return;
  }
  const go = t.closest("[data-ago]"); if (go) { asideGo(go.dataset.ago); return; }
  const mk = t.closest(".amark, mark.ahl"); if (mk && !window.getSelection().toString()) { asideToggle(mk.dataset.aside); return; }
  const b = t.closest("[data-afold], [data-aresolve], [data-acopy], [data-astop], [data-asend], [data-adelete]");
  if (!b) { const h = t.closest("[data-atoggle]"); if (h) asideToggle(h.dataset.atoggle); return; }  // (its head: fold / open)
  if (b.dataset.asend) asideSendFrom(b.dataset.asend);
  else if (b.dataset.adelete) asideDelete(b.dataset.adelete);
  else if (b.dataset.afold) asideFold(b.dataset.afold);
  else if (b.dataset.aresolve) asideResolve(b.dataset.aresolve);
  else if (b.dataset.acopy) asideCopy(b.dataset.acopy);
  else asideStop(S.current, +b.dataset.astop);
});
$("#cards").addEventListener("mousedown", e => { if (e.target.closest && e.target.closest("[data-asend], [data-snsave]")) e.preventDefault(); });  // (the field keeps the keyboard)
