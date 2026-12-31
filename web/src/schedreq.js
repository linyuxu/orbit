"use strict";
/* A request the scheduler sent (orbit/services/schedule.py): the agent gets `(schedule "NAME") TEXT`, a watch's new
   events after it, a repeating job's journal sentence at its end. The card shows what it is at a glance: a clock tile,
   "Wake-up" / "Scheduled" / "Watch", its name and when, then TEXT alone, the events as a list, the journal as one quiet
   line (a link to the file). The Mac's cards.js and the phone's m-cards.js draw it with their own I() and reqHtml().
   The origin ({kind: "schedule", id, name, when}) says when; an older card (or another machine's) is read from its text. */
const SCHED_OPEN = new Set();  // the cards whose schedule is unfolded (sid:id)
const SCHED_HEAD = /^\(schedule "((?:[^"\\]|\\.)*)"\) ?/;
const SCHED_JOURNAL = /\n\nThis job's journal is (.+?): read it first; before you finish, append one entry \(the time, what you did, what the next run should know\)\.\s*$/;
const SCHED_EVENTS = /\n\nNew events \(one per line(?:, the first (\d+) of (\d+))?\):\n([\s\S]*)$/;
function schedReq(c) {
  const o = c.origin && c.origin.kind === "schedule" ? c.origin : null;
  const m = SCHED_HEAD.exec(c.text || "");
  if (!o && !m) return null;
  let body = m ? c.text.slice(m[0].length) : c.text || "", journal = "", events = [], more = 0;
  const j = SCHED_JOURNAL.exec(body);
  if (j) { journal = j[1]; body = body.slice(0, j.index); }
  const e = SCHED_EVENTS.exec(body);
  if (e) { events = e[3].split("\n").filter(Boolean); more = e[2] ? +e[2] - events.length : 0; body = body.slice(0, e.index); }
  const name = (o && o.name) || (m ? m[1] : "");
  const wake = /^wake: /.test(name);
  const kind = wake ? "Wake-up" : o && o.watch || e ? "Watch" : "Scheduled";
  const key = `${c.sid}:${c.id}`;
  return { kind, name: wake ? "" : name, rawName: name, when: (o && o.when) || "", id: (o && o.id) || "", body: body.trim(), events, more,
           journal, key, open: SCHED_OPEN.has(key) };
}
/* The bubble's inside for such a request: the head, the text, the events, the journal. icon(name, px) is the UI's. */
function schedReqHtml(r, icon, textHtml) {
  const tip = r.kind === "Wake-up" ? "A wake-up the agent scheduled for itself (orbit-agent wake): Orbit's scheduler sent this when it came due"
    : r.kind === "Watch" ? "A watch (orbit-agent schedule watch): its check printed something new, so the scheduler sent this"
    : "A scheduled job (orbit-agent schedule): Orbit's scheduler sent this when it came due";
  const base = p => p.split("/").pop();
  return `<div class="schedhead" title="${esc(tip)}"><span class="sch-i">${icon("clock", 12)}</span><span class="sch-k">${esc(r.kind)}</span>` +
    (r.name || r.when ? `<span class="sch-m">${r.name ? `<span class="sch-n">${esc(r.name)}</span>` : ""}${r.when ? `<span class="sch-w">${esc(r.when)}</span>` : ""}</span>` : "") +
    `<button type="button" class="sch-go${r.open ? " on" : ""}" data-schedtoggle="${esc(r.key)}" title="This schedule: when, next and last run, where it goes, its task (shown under the request)">Schedule${icon("chev", 10)}</button></div>` +
    (r.body ? `<div class="rtext">${textHtml(r.body)}</div>` : "") +
    (r.events.length ? `<div class="schedev"><div class="sch-ev">${r.events.length + r.more} new event${r.events.length + r.more === 1 ? "" : "s"}${r.more ? ` (the first ${r.events.length})` : ""}</div>` +
      `<ul>${r.events.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "") +
    (r.journal ? `<div class="schedjr" title="The job's journal: the agent reads it first and adds one entry before it finishes">${icon("file", 11)}journal <code class="fref" data-fref="${esc(r.journal)}">${esc(base(r.journal))}</code></div>` : "") +
    (r.open ? `<div class="schedinfo" data-schedinfo="${esc(r.key)}" data-sid="${esc(r.id)}" data-sname="${esc(r.rawName)}">${schedInfoHtml(schedFindNow(r.id, r.rawName))}</div>` : "");
}
/* "Schedule ▾" on such a card: that job unfolded at the bubble's foot (state, when, next and last run, where it goes,
   its task); "More details" opens the Schedules (the Mac: the side pane, that job selected; the phone: its page,
   scrolled to it). Found by its id (the origin), else by its name (an older card); one removed since: in the archived. */
function schedFindNow(id, name) {
  if (S.schedules == null) return undefined;  // (the phone loads them on demand: schedToggle)
  const pick = xs => (xs || []).filter(x => id ? x.id === id : x.name === name).sort((a, b) => ((b.last || {}).at || 0) - ((a.last || {}).at || 0))[0];
  const live = pick(S.schedules), arch = live ? null : pick(S.schedArchived);
  return live ? { it: live, arch: false } : arch ? { it: arch, arch: true } : null;
}
function schedInfoHtml(f) {
  if (f === undefined) return `<div class="sp-dim">Loading…</div>`;
  if (!f) return `<div class="sp-dim">This schedule is gone (removed, and no longer archived).</div>`;
  const it = f.it;
  const state = f.arch ? "archived" : it.enabled ? "on" : it.spec && it.spec.kind === "once" && it.runs ? "done" : "paused";
  const lines = (it.text || "").split("\n"), task = lines.slice(0, 6).join("\n") + (lines.length > 6 ? "\n…" : "");
  const row = (k, v) => v ? `<div class="sp-k">${k}</div><div class="sp-v">${v}</div>` : "";
  return `<div class="sp-grid">` + row("State", `<span class="sp-st ${state}">${state}</span>`) + row("When", esc(it.describe || it.when || "")) +
    row("Next", it.enabled && it.next ? esc(typeof fmtNext === "function" ? fmtNext(it.next) : new Date(it.next * 1000).toLocaleString()) : "") +
    row("Last", typeof lastLine === "function" ? lastLine(it) : "") + row("Runs", String(it.runs || 0)) +
    row("To", esc(it.fleet ? "a Fleet helper" : it.target_name || (it.cwd ? "a new session in " + it.cwd : ""))) + `</div>` +
    (task.trim() ? `<div class="sp-task">${esc(task)}</div>` : "") +
    `<button type="button" class="sp-more" data-schedmore="${esc((f.arch ? "a:" : "") + it.id)}">More details</button>`;
}
async function schedToggle(btn) {
  const key = btn.dataset.schedtoggle, bubble = btn.closest(".bubble"); if (!bubble) return;
  const was = bubble.querySelector(".schedinfo");
  if (SCHED_OPEN.has(key)) { SCHED_OPEN.delete(key); if (was) was.remove(); btn.classList.remove("on"); return; }
  SCHED_OPEN.add(key); btn.classList.add("on");
  const box = document.createElement("div"); box.className = "schedinfo"; box.dataset.schedinfo = key;
  const r = schedReq((S.cards && S.cards.get && (S.cards.get(key.slice(0, key.lastIndexOf(":"))) || []).find(c => `${c.sid}:${c.id}` === key)) || {});
  const sid = r ? r.id : "", sname = r ? r.rawName : "";
  box.innerHTML = schedInfoHtml(schedFindNow(sid, sname));
  const meta = bubble.querySelector(":scope > .meta");
  bubble.insertBefore(box, meta || null);
  if (S.schedules == null) {
    try { const d = await api("GET", "/api/schedules"); S.schedules = d.schedules || []; S.schedArchived = d.archived || []; } catch { S.schedules = S.schedules || null; }
    if (box.isConnected) box.innerHTML = schedInfoHtml(S.schedules == null ? null : schedFindNow(sid, sname));
  }
}
function schedMore(key) {
  if (typeof openSchedulesFromCard === "function") { openSchedulesFromCard(key); return; }  // (the phone)
  if (typeof XV !== "undefined") XV.cur = key;
  if (typeof openSide === "function") openSide({ kind: "schedules" });
  setTimeout(() => { const el = document.querySelector(`[data-xk="${CSS.escape(key)}"]`); if (el) el.scrollIntoView({ block: "center" }); }, 300);
}
document.addEventListener("click", e => {
  const t = e.target.closest ? e.target : null; if (!t) return;
  const b = t.closest("[data-schedtoggle]"), m = t.closest("[data-schedmore]");
  if (b) { e.preventDefault(); schedToggle(b); }
  else if (m) { e.preventDefault(); schedMore(m.dataset.schedmore); }
});
