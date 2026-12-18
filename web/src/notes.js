"use strict";
/* ===================================================================== notes: vault, [[links]], backlinks, the journal */
/* The journal (⌘⇧D): Obsidian's daily note when the vault sets one up (.obsidian/daily-notes.json), else this week's. */
const JOURNAL = { kind: "week", label: "This week" };
const journalName = () => JOURNAL.kind === "day" ? "today's note" : "this week's note";
/* A week note (in the journal's folder): its title is its name, shown above its text (files.js mountNoteTitle). */
const isTitledNote = p => !!S.vault && !!JOURNAL.folder && isNote(p) && p.startsWith(S.vault + "/" + JOURNAL.folder + "/");
async function loadVault() {
  try { const d = await api("GET", "/api/notes/info"); S.vault = d.root; if (d.journal) Object.assign(JOURNAL, d.journal); } catch {}
  loadNoteNames();
}
async function loadNoteNames() {
  try {
    const d = await api("GET", "/api/notes/list");
    S.noteNames = [...new Set(d.notes.map(noteTitle))].sort((a, b) => a.localeCompare(b));
  } catch {}
}
/* Follow a [[link]]: the note it names (Obsidian rules, resolved by the server), created when missing. */
async function openWiki(name, from) {
  try {
    const r = await api("GET", `/api/notes/resolve?name=${encodeURIComponent(name)}&from=${encodeURIComponent(from || "")}`);
    let path = r.path;
    if (!path && /\.(?!md$)[a-z0-9]{1,8}$/i.test(name.split("|")[0].trim())) { toast(`No file “${name}” in the vault`); return; }  // (an attachment: never a new note)
    if (!path) {
      path = (await api("POST", "/api/notes/create", { name })).path;
      loadNoteNames(); refreshTree(S.vault, true);
      toast(`Created the note “${name}”`);
    }
    openFile(path);
  } catch (e) { toast(e.message); }
}
async function newNote(folder = "") {
  if (S.vault && S.left.tab === "notes" && createInPlace(folder ? S.vault + "/" + folder : S.vault, "note")) return;  // (in the tree)
  const v = await dialog({ title: "New note", ok: "Create",
    fields: [{ key: "name", label: folder ? `In ${folder} (a/b makes folders)` : "Name (a/b makes folders)" }],
    validate: v => v.name.trim() ? null : "Give the note a name." });
  if (!v) return;
  try {
    const r = await api("POST", "/api/notes/create", { name: (folder ? folder + "/" : "") + v.name.trim() });
    loadNoteNames(); refreshTree(S.vault, true);
    openFile(r.path, { pinned: true });
  } catch (e) { toast(e.message); }
}
function applyReveal(path) {
  if (!S.reveal || S.reveal.path !== path) return;
  const ed = EDITORS.get(path);
  if (!ed || !ed.ed) return;
  if (typeof S.reveal.line === "number") {  // orbit-agent open PATH:LINE: place the cursor, never take the keyboard
    const v = ed.ed.view, n = Math.max(1, Math.min(S.reveal.line, v.state.doc.lines));
    v.dispatch({ selection: { anchor: v.state.doc.line(n).from }, scrollIntoView: true });
    S.reveal = null;
    return;
  }
  if (ed.ed.revealLine(S.reveal.line)) { S.reveal = null; if (S.file === path && !modal && mayFocus()) ed.ed.focus(); }
}
function selectedCardText() {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !S.current || S.file) return null;
  const text = sel.toString().trim();
  const node = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
  const card = node && node.closest && node.closest(".card");
  if (!text || !card) return null;
  const s = cur();
  return { text, cid: card.id.replace("card-", ""), sid: S.current, name: s ? s.name : "session" };
}
/* ❝ Quote (editor.md §5, §6): a selection in an answer, a file or a side tab goes into the input as "> where" and
   the quoted lines, at its end. A file says path:lines; an answer says session #id. From a side tab it goes to the
   main page's input. The button floats at the selection; ⌘E offers the same plus Quote to another session. */
function quoteSource() {
  const xq = extQuote();  // a build's (ext.js)
  if (xq !== undefined) return xq;
  const pdq = pdfQuote();  // a PDF drawn here (pdfview.js): with its page
  if (pdq !== undefined) return pdq;
  if (S.file) {
    const ed = EDITORS.get(S.file);
    if (!ed || !ed.ed) return null;
    const v = ed.ed.view, r = v.state.selection.main;
    if (r.empty || !v.hasFocus) return null;
    const a = v.state.doc.lineAt(r.from).number, b = v.state.doc.lineAt(r.to).number;
    return { text: v.state.sliceDoc(r.from, r.to), ref: `${agentPath(S.file)}:${a}${b > a ? "-" + b : ""}`, at: () => v.coordsAtPos(r.to), file: true };
  }
  const c = selectedCardText();
  if (!c) return null;
  const range = getSelection().getRangeAt(0);
  return { text: c.text, ref: `${c.name} #${c.cid}`, at: () => { const rs = range.getClientRects(); return rs[rs.length - 1] || range.getBoundingClientRect(); } };
}
const quoteBlock = q => `> ${q.ref}\n` + q.text.replace(/\s+$/, "").split("\n").map(l => "> " + l).join("\n") + "\n\n";
function quoteTo(q, sid) {
  hideQuoteBtn();
  if (EMBED) { window.parent.postMessage({ orbit: "quote", text: q.text, ref: q.ref }, location.origin); return; }
  if (sid === undefined && q.file) return quoteBeside(q);  // (from a file or note: to the session beside it)
  if (sid === undefined) sid = S.current;
  if (!sid) { toast("No session to quote into"); return; }
  const block = quoteBlock(q);
  if (sid !== S.current) {  // another session: its draft gets the quote, and it comes to the front
    saveDraft();
    const d = S.drafts[sid] || "";
    S.drafts[sid] = d + (d && !d.endsWith("\n") ? "\n\n" : "") + block;
    LS.set("drafts", S.drafts);
    switchTo(sid);
  } else {
    if (S.file) switchTo(sid);  // back to the conversation; the input keeps its draft
    const v = input.value;
    input.focus();
    input.insertAt((v && !v.endsWith("\n") ? "\n\n" : "") + block, v.length);
  }
  setTimeout(() => { input.focus(); input.setSelectionRange(input.value.length, input.value.length); updateSend(); saveDraft(); }, 0);
}
/* From a file or note tab: the session open beside it gets the quote (at the end of its input, the keyboard there);
   with none beside, a menu of sessions, and the chosen one opens beside with the quote in its input. */
const sideSession = () => !EMBED && S.side && S.side.kind === "session" && !(sideEntry() || {}).hidden && S.sessions.has(S.side.sid) ? S.side : null;
function quoteBeside(q, sid) {
  const sp = sideSession();
  if (sp && (!sid || sp.sid === sid)) { quoteToSide(q, sp); focusSide(); return; }
  if (sid) {  // (its side tab, from the list: S.side may follow a moment later)
    openSide({ kind: "session", sid }, { focus: true });
    const e = sideEntry(), now = e && e.list.find(x => x.kind === "session" && x.sid === sid);
    if (now) quoteToSide(q, now);
    return;
  }
  const ss = quoteTargets();
  if (!ss.length) { toast("No session to quote into"); return; }
  menu(ss.map(x => ({ label: x.name, key: x.id === S.current ? "current" : basename(x.cwd), run: () => quoteBeside(q, x.id) })), { at: quoteAt(q) });
}
const quoteTargets = () => [...S.sessions.values()].filter(x => !x.fleet && inView(x)).concat([...S.sessions.values()].filter(x => !x.fleet && !inView(x)));
/* In a session beside (an embedded page): the quote at the end of its input, which has the keyboard; one that comes
   before the session shows (the page still loading) waits for it (tabs.js showCurrent). */
const QUOTES_IN = [], QUOTE_READY = { on: false };
function quoteHere(q) {
  const sid = EMBED && EMBED.sid;
  if (!sid) return;
  if (!QUOTE_READY.on || S.current !== sid) { QUOTES_IN.push(q); return; }
  const v = input.value;
  input.focus();
  input.insertAt((v && !v.endsWith("\n") ? "\n\n" : "") + quoteBlock(q), v.length);
  S.drafts[sid] = input.value; LS.set("drafts", S.drafts);  // (its draft at once: the page redrawn keeps it)
  setTimeout(() => { input.focus(); input.setSelectionRange(input.value.length, input.value.length); updateSend(); }, 0);
}
const quoteAt = q => { const r = q.at(), k = rectScale(); return r ? { x: r.left / k, y: r.bottom / k } : { x: 200, y: 200 }; };
function quoteMenu(q) {
  const others = [...S.sessions.values()].filter(x => !x.fleet && x.id !== S.current);
  const sp = !EMBED && q.file ? sideSession() : null;
  const ask = !q.file && typeof asideAnchorFromSelection === "function" && asideAnchorFromSelection();
  const fask = q.file && typeof fileAskSource === "function" && fileAskSource();
  const pask = typeof pdfAskSource === "function" && pdfAskSource();
  menu([
    ask ? { label: "Ask here", key: "A", run: askHere } : null,
    ask ? { label: "Note here (kept in the session's notes)", key: "N", run: () => noteInAnswer(ask) } : null,
    fask ? { label: "Ask here (the answer goes in the file)", key: "A", run: () => askFile(fask) } : null,
    pask ? { label: "Ask here (kept in the PDF's notes)", key: "A", run: () => askPdf(pask) } : null,
    fask ? { label: "Note here (a callout in the file)", key: "N", run: () => noteInFile(fask) } : null,
    pask ? { label: "Note here (kept in the PDF's notes)", key: "N", run: () => noteInPdf(pask) } : null,
    !EMBED && q.file ? (sp ? { label: `Quote beside: ${S.sessions.get(sp.sid).name}`, key: "Q", run: () => quoteBeside(q) }
                           : { label: "Quote into a session beside", key: "Q", sub: () => quoteTargets().map(x => ({ label: x.name, run: () => quoteBeside(q, x.id) })) })
      : { label: EMBED ? "Quote into the main input" : `Quote into ${cur() ? cur().name : "the input"}`, key: "Q", run: () => quoteTo(q) },
    EMBED || !others.length ? null : { label: "Quote to", sub: () => others.map(x => ({ label: x.name, run: () => quoteTo(q, x.id) })) },
    S.file ? { label: "Copy path:lines", run: () => copyText(q.ref) } : null,
    { label: "Copy", run: () => copyText(q.text) },
  ].filter(Boolean), { at: quoteAt(q) });
}
const quoteBtn = $("#quotebtn");
quoteBtn.innerHTML = `${I("quote", 13)}<span>Quote</span>`;
let quoteNow = null;
function hideQuoteBtn() { quoteBtn.classList.remove("show"); quoteNow = null; }
function placeQuoteBtn() {
  if (quoteNow && quoteNow.page && typeof PAGE_SEL !== "undefined" && PAGE_SEL) return;  // (a page's selection: placed by its message, asides.js)
  const q = !modal && quoteSource();
  if (document.body.classList.contains("tch")) { hideQuoteBtn(); placeSelBar(q && q.text.trim() && q.at() ? q : null); return; }
  if (!q || !q.text.trim()) { hideQuoteBtn(); return; }
  const r = q.at(); if (!r) { hideQuoteBtn(); return; }
  const k = rectScale(), vw = innerWidth / S.zoom;
  quoteNow = q;
  quoteBtn.style.left = Math.min(vw - 90, Math.max(8, r.right / k + 6)) + "px";
  quoteBtn.style.top = Math.max(8, r.top / k - 32) + "px";
  quoteBtn.classList.add("show");
}
const schedQuote = () => { clearTimeout(placeQuoteBtn.t); placeQuoteBtn.t = setTimeout(placeQuoteBtn, 120); };
document.addEventListener("selectionchange", schedQuote);
document.addEventListener("mouseup", schedQuote);
document.addEventListener("keyup", schedQuote);
document.addEventListener("scroll", () => { hideQuoteBtn(); if (selBar.classList.contains("show")) schedQuote(); }, true);
quoteBtn.addEventListener("mousedown", e => { e.preventDefault(); if (quoteNow) quoteTo(quoteNow); });
/* On a touch screen a selection gets a bar of its own, under it (iOS's Copy / Look Up bubble sits above it): Quote,
   Quote to…, the journal, Copy. What it acts on is taken when the selection is made: a tap on the bar may clear the
   selection before its click comes, so the bar stays a moment after a touch on it. */
const selBar = document.createElement("div");
selBar.id = "selbar";
document.body.appendChild(selBar);
let selNow = null, selHeld = 0;
function placeSelBar(q) {
  if (!q) { if (performance.now() - selHeld > 900) { selBar.classList.remove("show"); selNow = null; } return; }
  const card = !q.file ? selectedCardText() : null;
  selNow = { q, card };
  const ask = !q.file && typeof asideAnchorFromSelection === "function" && asideAnchorFromSelection();
  selNow.ask = ask ? { ...ask } : null;
  selBar.innerHTML = [["quote", I("quote", 14) + "Quote"], ask ? ["ask", I("chat", 14) + "Ask"] : null, EMBED ? null : ["to", "Quote to…"], card && !EMBED ? ["journal", "Journal"] : null, ["copy", "Copy"]]
    .filter(Boolean).map(([a, l]) => `<button data-sb="${a}">${l}</button>`).join("");
  selBar.classList.add("show");
  const r = q.at(), k = rectScale(), vw = innerWidth / S.zoom, vh = innerHeight / S.zoom, w = selBar.offsetWidth;
  let top = r.bottom / k + 16;
  if (top > vh - 64) top = Math.max(8, r.top / k - 64);
  selBar.style.left = Math.min(vw - w - 8, Math.max(8, r.left / k)) + "px";
  selBar.style.top = top + "px";
}
selBar.addEventListener("touchstart", () => { selHeld = performance.now(); }, { passive: true });
selBar.addEventListener("mousedown", e => { e.preventDefault(); selHeld = performance.now(); });
selBar.addEventListener("click", e => {
  const b = e.target.closest("[data-sb]"); if (!b || !selNow) return;
  const { q, card } = selNow, selNow0 = selNow;
  selBar.classList.remove("show"); selNow = null; selHeld = 0;
  const a = b.dataset.sb;
  if (a === "quote") quoteTo(q);
  else if (a === "ask") askAt(selNow0.ask);
  else if (a === "journal") weekNote(card);
  else if (a === "copy") copyText(q.text);
  else {
    const ss = q.file ? quoteTargets() : [...S.sessions.values()].filter(x => !x.fleet && x.id !== S.current);
    if (!ss.length) { toast("No other session to quote into"); return; }
    menu(ss.map(x => ({ label: x.name, key: basename(x.cwd), run: () => q.file ? quoteBeside(q, x.id) : quoteTo(q, x.id) })), { anchor: b });
  }
});

/* ⌘⇧D: the journal, at today. Selected answer text (or an answer, from its menu) goes under today, linked to its card. */
async function weekNote(given) {
  const sel = given && given.text ? given : selectedCardText();
  let info;
  try {
    if (sel) {
      const wk = await api("POST", "/api/notes/week");
      const ed = EDITORS.get(wk.path);
      if (ed && ed.dirty) await saveFile(wk.path);  // the server writes the file next
      info = await api("POST", "/api/notes/today", {
        text: sel.text.split("\n").map(l => "> " + l).join("\n"),
        source: `[${sel.name} #${sel.cid}](orbit://session/${sel.sid}#${sel.cid})` });
      window.getSelection().removeAllRanges();
      toast(`Added to ${journalName()}`);
    } else info = await api("POST", "/api/notes/week");
  } catch (e) { toast(e.message); return; }
  openNoteAt(info.path, info.heading);
}
function openNoteAt(path, line) {
  if (EMBED) { window.parent.postMessage({ orbit: "open-note-at", path, line }, location.origin); return; }
  S.reveal = { path, line };
  const ed = EDITORS.get(path);
  if (ed && !ed.dirty) reloadFromDisk(path);  // show what was just added; the reveal follows the reload
  openFile(path, { pinned: true });
  refreshTree(S.vault, true);
}
let blSeq = 0;
async function loadBacklinks(path) {
  const box = $("#fback");
  if (!isNote(path)) { box.hidden = true; return; }
  const my = ++blSeq;
  let links = [];
  try { links = (await api("GET", "/api/notes/backlinks?path=" + encodeURIComponent(path))).links; } catch {}
  if (my !== blSeq || S.file !== path) return;
  box.hidden = false;
  box.classList.toggle("open", LS.get("backlinksOpen", true) && links.length > 0);
  box.innerHTML = `<button class="bh">${I("chev", 12)}${links.length ? `${links.length} backlink${links.length === 1 ? "" : "s"}` : "No backlinks"}</button>
    <ul>${links.map(l => `<li data-p="${esc(l.path)}" title="${esc(relTo(S.vault, l.path))}:${l.line}"><span class="n">${esc(noteTitle(l.path))}</span><span class="t">${esc(l.text)}</span></li>`).join("")}</ul>`;
}
$("#fback").addEventListener("click", e => {
  if (e.target.closest(".bh")) { const b = $("#fback"); b.classList.toggle("open"); if (!EMBED) LS.set("backlinksOpen", b.classList.contains("open")); return; }
  const li = e.target.closest("li[data-p]");
  if (li) openFile(li.dataset.p);
});
