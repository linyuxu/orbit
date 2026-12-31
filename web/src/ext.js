"use strict";
/* ===================================================================== extension points (Req #55, #73)
   What a build adds to the page without editing Orbit's files: its web/build/*.js call window.orbit.register… (the
   contract: builddoc/features/build.md). Each hook is read where Orbit draws that thing (left.js, tabs.js, finder.js,
   side.js, live.js, notes.js, calview.js); one that throws is the build's error, logged and skipped. */
const EXT = { panelTabs: [], views: [], finderTabs: [], urlLeads: [], live: new Map(), quoteSources: [], sessionMenus: [] };
const extTry = (what, fn, fallback) => {
  try { return fn(); } catch (e) { console.error(`orbit build: ${what}`, e); if (typeof logPage === "function") logPage("error", { message: `build ${what}: ${e && e.message || e}` }); return fallback; }
};
window.orbit = {
  registerPanelTab(spec) { EXT.panelTabs.push(spec); if (document.readyState === "complete") renderLeft(); },  // (registered later: drawn now)
  registerView(prefix, spec) { EXT.views.push({ prefix, ...spec }); },
  registerFinderTab(spec) { EXT.finderTabs.push(spec); },
  registerUrlLead(fn) { EXT.urlLeads.push(fn); },
  onLiveEvent(type, fn) { if (!EXT.live.has(type)) EXT.live.set(type, []); EXT.live.get(type).push(fn); },
  registerQuoteSource(fn) { EXT.quoteSources.push(fn); },
  registerSessionMenu(fn) { EXT.sessionMenus.push(fn); },  // (Req room #77: session => menu items, after Rename)
  calendar: { people: null, related: null, prepContext: null },
};
const extPanelTab = id => EXT.panelTabs.find(t => t.id === id) || null;
const extView = p => typeof p === "string" ? EXT.views.find(v => p.startsWith(v.prefix)) || null : null;
function extLive(m) { for (const fn of EXT.live.get(m.t) || []) extTry(`live event ${m.t}`, () => fn(m)); }
/* A session's menu items from the builds (registerSessionMenu): after Rename in its menu (commands.js tabMenu), for a
   session of this machine, not in a side tab and not a Fleet helper. Each provider gets the session (as the page has
   it) and returns menu items ({label, run, key?, sub?}); [] or nothing adds none; one that throws is skipped. */
function extSessionMenu(s) {
  if (!s || s.remote || s.fleet || EMBED || !EXT.sessionMenus.length) return [];
  const out = [];
  for (const fn of EXT.sessionMenus) {
    const xs = extTry("session menu", () => fn(s), []);
    for (const it of Array.isArray(xs) ? xs : []) if (it && typeof it.label === "string" && (it.run || it.sub)) out.push(it);
  }
  return out;
}
function extQuote() {
  for (const fn of EXT.quoteSources) { const q = extTry("quote source", fn); if (q !== undefined) return q; }  // (null: its view, nothing selected)
  return undefined;
}
const extViewInfo = p => { const v = extView(p); return { title: extTry(`view ${v.prefix} title`, () => v.title ? v.title(p) : p, p) || p, icon: v.icon || "panel" }; };
/* The main pane's build view: mounted when its tab shows (drawn again each time it comes back); mount may return a
   function, called when the pane leaves it. */
const EXTV = { path: null, done: null };
function extMount(path, v) {
  if (path === EXTV.path) return;
  if (EXTV.done) extTry(`view ${EXTV.path} unmount`, EXTV.done);
  EXTV.path = path; EXTV.done = null;
  const el = document.getElementById("extview");
  if (!el) return;
  el.innerHTML = "";
  if (!path) return;
  const done = extTry(`view ${v.prefix}`, () => v.mount(path, el));
  if (typeof done === "function") EXTV.done = done;
}
/* The Calendar's hooks. People's pictures: asked for once per name (a batch per drawing), drawn again when they come. */
const EXT_PEOPLE = { got: new Map(), asked: new Set(), batch: new Set(), tm: 0 };
function extAvatar(name) {
  const cal = window.orbit.calendar;
  if (!name || typeof cal.people !== "function") return null;
  if (EXT_PEOPLE.got.has(name)) return EXT_PEOPLE.got.get(name);
  if (!EXT_PEOPLE.asked.has(name)) {
    EXT_PEOPLE.asked.add(name); EXT_PEOPLE.batch.add(name);
    clearTimeout(EXT_PEOPLE.tm);
    EXT_PEOPLE.tm = setTimeout(async () => {
      const names = [...EXT_PEOPLE.batch]; EXT_PEOPLE.batch.clear();
      let got = null;
      try { got = await cal.people(names); } catch (e) { extTry("calendar people", () => { throw e; }); }
      let any = false;
      for (const n of names) { const a = got && got[n] && got[n].avatar || null; EXT_PEOPLE.got.set(n, a); any = any || !!a; }
      if (any && typeof xKind === "function" && xKind() === "calendar") renderX();
    }, 0);
  }
  return null;
}
const extRelated = ev => { const f = window.orbit.calendar.related; return typeof f === "function" ? extTry("calendar related", () => f(ev), []) || [] : []; };
async function extPrepContext(ev) {
  const f = window.orbit.calendar.prepContext;
  if (typeof f !== "function") return "";
  try { const t = await f(ev); return typeof t === "string" ? t : ""; } catch (e) { extTry("calendar prepContext", () => { throw e; }); return ""; }
}
