"use strict";
/* ===================================================================== Ask in place (asides)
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
const ASIDE = { open: new Set(), draft: null, typed: new Map() };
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

/* ---------- finding the quoted text again: the answer's text without whitespace, and where each character is */
const noWs = t => String(t || "").replace(/\s+/g, "");
function textIndex(root) {
  const chars = [], map = [];
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.parentElement && n.parentElement.closest(".amark, .abox, .katex-mathml") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  for (let n; (n = w.nextNode());) {
    const t = n.data;
    for (let i = 0; i < t.length; i++) if (!/\s/.test(t[i])) { chars.push(t[i]); map.push([n, i]); }
  }
  return { text: chars.join(""), map };
}
/* The range of an anchor's quote in an answer: of its places, the one whose text before and after match best. */
function findAnchor(md, a) {
  const idx = textIndex(md), q = noWs(a.quote), pre = noWs(a.prefix), suf = noWs(a.suffix);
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

/* ---------- the anchor of what is selected in an answer (null: not one answer's text) */
function asideAnchorFromSelection() {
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
  const ta = $(`.abox[data-abox="${CSS.escape(ASIDE.draft.id)}"] textarea`);
  if (ta) { ta.focus(); ta.closest(".abox").scrollIntoView({ block: ASIDE_DESK ? "nearest" : "center" }); }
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
  const done = asideResolved(a), n = a.cards.length;
  return `<div class="abox${done ? " done" : ""}" data-abox="${esc(a.id)}">` +
    `<div class="ahead">${I("chat", 12)}<span class="aabout" title="${esc(a.anchor.quote)}">About “${esc(shortQ(a.anchor.quote, 70))}”</span>` +
    (n ? `<button class="ibtn sm" data-acopy="${esc(a.id)}" title="Copy the questions and answers">${I("copy", 12)}</button>` +
         `<button class="btn sm" data-aresolve="${esc(a.id)}" title="${done ? "Open it again" : "Resolved: greyed, folded"}">${done ? "Reopen" : "Resolve"}</button>` : "") +
    `<button class="ibtn sm" data-afold="${esc(a.id)}" title="${n ? "Fold (Esc)" : "Cancel (Esc)"}">${I("x", 12)}</button></div>` +
    `<div class="athread">${threadHtml(a)}</div>` +
    `<div class="aform"><textarea data-ainput="${esc(a.id)}" rows="1" enterkeyhint="send" placeholder="${n ? "Ask a follow-up" : "Ask about this"}${ASIDE_DESK ? " · ⏎ sends · Esc folds" : ""}"></textarea></div></div>`;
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
  restoreTyped(el);
  return el;
}
function keepTyped(box) {
  const ta = box && box.querySelector("textarea"); if (!ta) return;
  ASIDE.typed.set(box.dataset.abox, { v: ta.value, focus: document.activeElement === ta, s: ta.selectionStart, e: ta.selectionEnd });
}
function restoreTyped(box) {
  const t = ASIDE.typed.get(box.dataset.abox), ta = box.querySelector("textarea");
  if (!t || !ta) return;
  ta.value = t.v; autoGrow(ta);
  if (t.focus) { ta.focus({ preventScroll: true }); try { ta.setSelectionRange(t.s, t.e); } catch {} }
}
const autoGrow = ta => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; };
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
    const last = ms[ms.length - 1], n = a.cards.length;
    last.insertAdjacentHTML("afterend", `<button class="amark${done ? " done" : ""}${ASIDE.open.has(a.id) ? " on" : ""}" data-aside="${esc(a.id)}" title="${n ? `${n} question${n === 1 ? "" : "s"} asked here` : "Asking here"} (click: ${ASIDE.open.has(a.id) ? "fold" : "open"})">${I("chat", 11)}${n > 1 ? n : ""}</button>`);
    if (ASIDE.open.has(a.id)) placeBox(md, last.nextElementSibling, a);
  }
}
/* An open aside whose text is not in a drawn answer (its answer not drawn, or the text gone): its card under its first
   folded line instead. */
function asideLost() {
  for (const a of asidesOf(S.current).values()) {
    if (!ASIDE.open.has(a.id) || !a.cards.length || $(`.abox[data-abox="${CSS.escape(a.id)}"]`)) continue;
    const slot = $(`#card-${a.cards[0].id} .alost`);
    if (slot) { slot.innerHTML = boxHtml(a); restoreTyped(slot.firstChild); }
  }
}
function decorateAll() {
  if (!S.current || S.file) return;
  const anchored = new Set([...asidesOf(S.current).values()].map(a => a.anchor.card));
  for (const cid of anchored) decorateCard(document.getElementById("card-" + cid));
  asideLost();
}
/* An aside's request changed: its card's thread again (the form and what is typed stay), or the whole answer's. */
function asideChanged(c) {
  if (c.sid !== S.current || S.file) return;
  const box = $(`.abox[data-abox="${CSS.escape(c.origin.id)}"]`), a = asidesOf(c.sid).get(c.origin.id);
  if (box && a && box.querySelectorAll(".aitem").length === a.cards.length && box.classList.contains("done") === asideResolved(a)) {
    box.querySelector(".athread").innerHTML = threadHtml(a);
    return;
  }
  decorateCard(document.getElementById("card-" + c.origin.card));
  asideLost();
}
/* The folded line an aside's request is in the conversation. */
function asideLineHtml(c) {
  const o = c.origin, st = c.state === "queued" ? "queued" : ACTIVE.has(c.state) ? "working…" : c.state === "completed" ? "answered in place" : (STATE_WORD[c.state] || c.state).toLowerCase();
  const first = (asidesOf(c.sid).get(o.id) || { cards: [c] }).cards[0] === c;
  return `<button class="aline${o.resolved ? " done" : ""}" data-ago="${esc(o.id)}" title="${esc(o.ask || "")}\nClick: go to it, under the text">${I("chat", 12)}` +
    `<span class="atx">${first ? "Asked about" : "Follow-up on"} “${esc(shortQ(o.quote, 60))}”</span><span class="ast">· ${esc(st)}</span>${I("up", 11)}</button>` +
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
  if (ASIDE.draft && ASIDE.draft.id === id) ASIDE.draft = null;
  if (c && c.id) upsertCard({ ...c, sid: c.sid || sid });
  const ta = $(`.abox[data-abox="${CSS.escape(id)}"] textarea`);
  if (ta) { ta.value = ""; autoGrow(ta); ta.focus({ preventScroll: true }); }
}
function asideFold(id) {
  const a = asidesOf(S.current).get(id);
  ASIDE.open.delete(id); ASIDE.typed.delete(id);
  if (ASIDE.draft && ASIDE.draft.id === id) ASIDE.draft = null;
  if (a) { decorateCard(document.getElementById("card-" + a.anchor.card)); const lost = a.cards[0] && $(`#card-${a.cards[0].id} .alost`); if (lost) lost.innerHTML = ""; }
  if (typeof focusMain === "function") focusMain();
}
function asideToggle(id) {
  if (ASIDE.open.has(id)) { asideFold(id); return; }
  ASIDE.open.add(id);
  const a = asidesOf(S.current).get(id); if (!a) return;
  decorateCard(document.getElementById("card-" + a.anchor.card)); asideLost();
}
/* Go to an aside: its answer drawn (the earlier ones too, if it is one of them), its card open there, in view. */
function asideGo(id) {
  const a = asidesOf(S.current).get(id); if (!a) return;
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

/* ---------- the Ask button: beside Quote, at a selection in an answer (the desktop's; the phone's pill: m-conv.js) */
const askBtn = document.createElement("button");
askBtn.id = "askbtn"; askBtn.title = "Ask about the selection, here: the answer shows under it (⌘E → Ask here)";
askBtn.innerHTML = `${I("chat", 13)}<span>Ask</span>`;
if (ASIDE_DESK) document.body.appendChild(askBtn);
function hideAskBtn() { askBtn.classList.remove("show"); }
function placeAskBtn() {
  const qb = $("#quotebtn");
  if (!qb || !qb.classList.contains("show") || !asideAnchorFromSelection()) { hideAskBtn(); return; }
  askBtn.style.left = (parseFloat(qb.style.left) + qb.offsetWidth + 4) + "px";
  askBtn.style.top = qb.style.top;
  askBtn.classList.add("show");
}
if (ASIDE_DESK) {
  document.addEventListener("selectionchange", () => { clearTimeout(placeAskBtn.t); placeAskBtn.t = setTimeout(placeAskBtn, 150); });
  document.addEventListener("scroll", hideAskBtn, true);
  askBtn.addEventListener("mousedown", e => { e.preventDefault(); askHere(); });
}

/* ---------- the clicks and keys of marks, markers, folded lines and cards */
$("#cards").addEventListener("click", e => {
  const t = e.target;
  const go = t.closest("[data-ago]"); if (go) { asideGo(go.dataset.ago); return; }
  const mk = t.closest(".amark, mark.ahl"); if (mk && !window.getSelection().toString()) { asideToggle(mk.dataset.aside); return; }
  const b = t.closest("[data-afold], [data-aresolve], [data-acopy], [data-astop]"); if (!b) return;
  if (b.dataset.afold) asideFold(b.dataset.afold);
  else if (b.dataset.aresolve) asideResolve(b.dataset.aresolve);
  else if (b.dataset.acopy) asideCopy(b.dataset.acopy);
  else asideStop(S.current, +b.dataset.astop);
});
$("#cards").addEventListener("keydown", e => {
  const ta = e.target.closest && e.target.closest("textarea[data-ainput]"); if (!ta || e.isComposing || e.keyCode === 229) return;
  if (e.key === "Enter" && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); const v = ta.value; if (v.trim()) asideSend(ta.dataset.ainput, v); }
  else if (e.key === "Escape") { e.preventDefault(); asideFold(ta.dataset.ainput); }
});
$("#cards").addEventListener("input", e => { if (e.target.matches && e.target.matches("textarea[data-ainput]")) { autoGrow(e.target); ASIDE.typed.set(e.target.dataset.ainput, { v: e.target.value, focus: true, s: e.target.selectionStart, e: e.target.selectionEnd }); } });
