"use strict";
/* Muted groups (a group's menu → Mute on the Mac and iPad, a long-press on the phone): this device's own choice, in its
   localStorage (MUTED_KEY; the Mac's windows share it): a group muted on the phone may be open on the Mac. A
   muted group is one greyed row: its sessions, its subgroups and their sessions are not listed, searched, opened or
   counted here. Only what is shown changes: a session in it runs on, its requests and schedules go on as before.
   Loaded before state.js (the Mac) and m-core.js (the phone): S.sessions is a SessionMap, whose iteration leaves a
   muted group's sessions out (get() still finds one, so an event about it lands), so every list and search built
   from it leaves them out with no change of its own. */
const MUTED_KEY = location.pathname.startsWith("/m/") ? "orbit.m.mutedGroups" : "orbit.mutedGroups";  // (the Mac's windows and side panes: one)
function mutedGids() { try { return new Set(JSON.parse(localStorage.getItem(MUTED_KEY) || "[]")); } catch { return new Set(); } }
function groupMuted(gid, muted = mutedGids()) {
  if (!muted.size || typeof S === "undefined") return false;
  for (let g = gid, n = 0; g && n < 8; n++) {  // (it, or a group it is in)
    if (muted.has(g)) return true;
    g = ((S.groups || []).find(x => x.id === g) || {}).parent;
  }
  return false;
}
const sessionMuted = (s, muted) => !!s && !s.fleet && groupMuted(s.group, muted);
class SessionMap extends Map {
  *entries() { const m = mutedGids(); for (const e of super.entries()) if (!m.size || !sessionMuted(e[1], m)) yield e; }
  *values() { for (const e of this.entries()) yield e[1]; }
  *keys() { for (const e of this.entries()) yield e[0]; }
  [Symbol.iterator]() { return this.entries(); }
  forEach(f, that) { for (const [k, v] of this.entries()) f.call(that, v, k, this); }
  get size() { let n = 0; for (const _ of this.entries()) n++; return n; }
}
/* Mute or unmute a group on this device; the list redraws (mutedChanged: the Mac's left.js, the phone's m-list.js). */
function setGroupMuted(gid, on) {
  const cur = [...mutedGids()].filter(g => g !== gid);
  try { localStorage.setItem(MUTED_KEY, JSON.stringify(on ? [...cur, gid] : cur)); } catch {}
  if (typeof mutedChanged === "function") mutedChanged();
}
addEventListener("storage", e => {  // (another window of this app muted one)
  if (e.key === MUTED_KEY && typeof mutedChanged === "function") mutedChanged();
});
