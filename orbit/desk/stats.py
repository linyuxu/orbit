"""A group's statistics for its home page (the Stats, Activity and Agent time widgets, web/src/homestats.js).

Every request of the group's sessions (its subgroups' too, closed ones included; another machine's from that server)
as a compact record [session index, asked at, started, finished or None, state, source]; the page buckets them by its
own local day, so a day is the user's wherever a server runs. A source says who asked:

  you       typed here (or the user's words relayed by another session, or an @@ mention of the user's)
  voice     a voice call's request
  agents    another session or a terminal agent (orbit-agent send)
  schedule  a schedule or a wake (orbit-agent schedule / wake)
  external  sent from elsewhere through the API (a chat, a webhook: its origin's label)
  auto      the agent's own turn (a background task's report)

A request from another agent carries its sender as a sixth field [sid, name, machine] (the card's origin when
orbit-agent sent it with one, else the name in its "(from session …)" prefix): the group's collaboration ("edges", the
most frequent sender → receiver pairs of the last EDGE_DAYS days where either end is in the group).

Built from the cards Orbit reads from each harness's transcript: no counting of its own, so the history is the
harness's, as far back as it keeps it.

The same records, one object per request with the words, are the export `orbit-agent stats` reads (`requests`,
GET /api/requests): every session of every machine (another's from its server, `local=1`; an older server's from its
compact records, without the words), and the pushes this server sent (push/log.jsonl), for a retrospective.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

SOURCES = ("you", "voice", "agents", "schedule", "external", "auto")
DAYS_MAX = 400
FINAL = ("completed", "error", "cancelled", "paused")
EDGE_DAYS, EDGES_MAX = 30, 8
PREFIX = re.compile(r'\(from session "([^"]*)"(?: on ([\w.-]+))?\)')


def source(c: dict) -> str:
    o = c.get("origin") or {}
    text = c.get("text") or ""
    if c.get("kind") in ("auto", "checkpoint"):  # (a bot's checkpoint: Orbit's own turn)
        return "auto"
    if o.get("label") == "Voice":
        return "voice"
    if o.get("kind") == "agent":
        return "agents"
    if o.get("kind") == "user-relay" or text.startswith("The user mentioned you from"):
        return "you"
    if o.get("label"):
        return "external"
    if text.startswith(('(schedule "', "(wake")):
        return "schedule"
    if text.startswith(("(from session ", "(from a terminal session", "Note from @@")):
        return "agents"
    return "you"


def sender(c: dict) -> list | None:
    """Another agent's request: who sent it, [sid ("" when only its name is known), name, machine]."""
    o = c.get("origin") or {}
    if o.get("kind") == "agent":
        f = o.get("from") or {}
        return [str(f.get("sid") or ""), str(f.get("name") or ""), str(f.get("machine") or "")]
    m = PREFIX.match(c.get("text") or "")
    return ["", m.group(1), m.group(2) or ""] if m else None


def records(desk, sid: str, since: float) -> list[list]:
    """This server's session: its requests asked since `since` (epoch s)."""
    s = desk.get(sid)
    desk._ensure_loaded(s)
    with desk.lock:
        cards = [dict(c) for c in s.cards]
    out = []
    for c in cards:
        if c.get("kind") == "note":
            continue
        t = c.get("time") or c.get("started")
        if not t or t < since:
            continue
        st = str(c.get("state") or "")
        end = c.get("finished") if st in FINAL else None
        src = source(c)
        r = [round(float(t), 1), round(float(c.get("started") or t), 1), round(float(end), 1) if end else None, st, src]
        who = sender(c) if src == "agents" else None
        out.append(r + [who] if who else r)
    return out


def subtree(desk, gid: str) -> set[str]:
    ids, grew = {gid}, True
    while grew:
        grew = False
        for g in desk.all_groups():  # (another machine's groups too: NAME~GID, their parents so)
            if g.get("parent") in ids and g["id"] not in ids:
                ids.add(g["id"])
                grew = True
    return ids


def group(desk, gid: str, days: int, folder: str = "") -> dict:
    """The group's sessions ({id, name, harness, remote?}) and their requests of the last `days` days."""
    days = max(1, min(int(days), DAYS_MAX))
    now = time.time()
    since = now - days * 86400
    if folder:
        from orbit.machines.federation import split
        fed = split(gid)
        if fed and desk.federation:
            from urllib.parse import urlencode
            code, data = desk.federation.call(fed[0], "GET", f"/api/groups/{fed[1]}/stats?" + urlencode({"days": days, "folder": folder}))
            if code != 200:
                raise ValueError((data or {}).get("error", "folder stats unavailable"))
            return data
    root = str(desk.folder_path(gid, folder)) if folder else ""
    ids = subtree(desk, gid)
    sessions, recs, partial = [], [], []
    with desk.lock:
        local = [s for s in desk.sessions.values() if s.group in ids and not s.fleet and (not root or desk.in_folder(s.cwd, root))]
    for s in local:
        try:
            rs = records(desk, s.id, since)
        except Exception:  # noqa: BLE001 - a transcript that cannot be read: the others still count
            continue
        sessions.append({"id": s.id, "name": s.name, "harness": s.harness})
        recs += [[len(sessions) - 1, *r] for r in rs]
    fed = desk.federation
    if fed is not None:
        from orbit.machines.federation import split
        far = [x for x in fed.list() if x.get("group") in ids]

        def get(x: dict):
            name, rsid = split(x["id"])
            code, d = fed.call(name, "GET", f"/api/sessions/{rsid}/stats?since={since:.0f}", rewrite=False, timeout=10)
            return x, name, (d or {}).get("records") if code == 200 and isinstance(d, dict) else None

        with ThreadPoolExecutor(max_workers=8) as pool:
            for x, name, rs in pool.map(get, far):
                if rs is None:
                    if name not in partial:
                        partial.append(name)
                    continue
                sessions.append({"id": x["id"], "name": x.get("name", ""), "harness": x.get("harness", ""), "remote": name})
                recs += [[len(sessions) - 1, *r] for r in rs if isinstance(r, list) and len(r) in (5, 6)]  # (an older server: 5)
    edges = collab(desk, ids, sessions, recs, now - EDGE_DAYS * 86400)
    for r in recs:  # (the sender went into the edges; the page gets the five fields)
        del r[6:]
    return {"now": now, "since": since, "days": days, "sources": SOURCES, "sessions": sessions, "records": recs,
            "partial": partial, "edges": edges, "folder": folder}


def collab(desk, ids: set[str], sessions: list[dict], recs: list[list], cut: float) -> list[dict]:
    """The most frequent sender → receiver pairs since `cut`: requests to the group's sessions (its records), and from
    them to this server's open sessions elsewhere. A sender is named by its session where one is known (here, or another
    machine's as NAME~ID), else by the name its prefix gave."""
    known: dict[str, tuple[str, str]] = {}  # an id as its own server writes it → (the id here, its name)
    with desk.lock:
        for s in desk.sessions.values():
            known[s.id] = (s.id, s.name)
    for x in (desk.federation.list() if desk.federation is not None else []):
        known[x["id"].split("~", 1)[-1]] = (x["id"], x.get("name", ""))

    by_name: dict[str, list] = {}
    for sid_, nm in known.values():
        by_name.setdefault(nm, []).append(sid_)

    def who(snd: list) -> tuple[str, str]:
        hit = known.get(snd[0]) if snd[0] else None
        if hit:
            return hit
        same = by_name.get(snd[1]) or []
        return (same[0], snd[1]) if len(same) == 1 else ("", snd[1])  # (by its name, when only one session has it)

    n: Counter = Counter()
    for r in recs:
        if len(r) > 6 and r[6] and r[1] >= cut:
            to = sessions[r[0]]
            n[(who(r[6]), (to["id"], to["name"]))] += 1
    mine = {s["id"] for s in sessions}
    with desk.lock:
        elsewhere = [s for s in desk.sessions.values() if s.group not in ids and not s.fleet and not s.closed]
    for s in elsewhere:
        try:
            desk._ensure_loaded(s)
        except Exception:  # noqa: BLE001
            continue
        with desk.lock:
            cards = [dict(c) for c in s.cards if (c.get("time") or 0) >= cut]
        for c in cards:
            snd = sender(c) if source(c) == "agents" else None
            if not snd:
                continue
            frm = who(snd)
            if frm[0] in mine:  # (only a sender known to be the group's: a bare name can be another session's)
                n[(frm, (s.id, s.name))] += 1
    return [{"from": {"sid": f[0], "name": f[1]}, "to": {"sid": t[0], "name": t[1]}, "n": k}
            for (f, t), k in n.most_common(EDGES_MAX)]


# ------------------------------------------------------------------ the export (orbit-agent stats, GET /api/requests)
TEXT_MAX, EXCERPT = 4000, 200


def local_requests(desk, since: float, until: float = 0) -> list[dict]:
    """This server's requests asked in [since, until) (until 0: now), every session but the Fleet's (as the home page's
    Stats), closed ones too: one object each, the user's words when they asked (you, voice) and the answer's start."""
    with desk.lock:
        ss = [s for s in desk.sessions.values() if not s.fleet]
    out = []
    for s in ss:
        try:
            desk._ensure_loaded(s)
        except Exception:  # noqa: BLE001 - a transcript that cannot be read: the others still count
            continue
        with desk.lock:
            cards = [dict(c) for c in s.cards]
        for c in cards:
            if c.get("kind") == "note":
                continue
            t = c.get("time") or c.get("started")
            if not t or t < since or (until and t >= until):
                continue
            st = str(c.get("state") or "")
            end = c.get("finished") if st in FINAL else None
            src = source(c)
            who = sender(c) if src == "agents" else None
            answer = " ".join(str(c.get("answer") or "").split())
            out.append({"sid": s.id, "session": s.name, "harness": s.harness, "group": s.group, "cid": c.get("id"),
                        "asked_at": round(float(t), 1), "started": round(float(c.get("started") or t), 1),
                        "finished": round(float(end), 1) if end else None, "state": st, "source": src,
                        "sender": dict(zip(("sid", "name", "machine"), who)) if who else None,
                        "text": str(c.get("text") or "")[:TEXT_MAX] if src in ("you", "voice") else None,
                        "answer": answer[:EXCERPT] or None})
    return out


def pushes(desk, since: float, until: float = 0) -> list[dict]:
    """The notifications this server sent to the phone (push/log.jsonl: reminders, orbit-agent notify, forwarded
    from other machines), one per device: when, its title, the session it opens, who sent it, how it went. A server
    with no phone of its own hands its pushes to the phone's (outcome "forwarded"): counted again there."""
    from orbit.services import push as pushmod
    try:
        log = pushmod.of(desk).log()
    except Exception:  # noqa: BLE001 - no push here: none sent
        log = []
    out = []
    for r in log:
        at = r.get("at") or 0
        if at >= since and (not until or at < until):
            out.append({k: r.get(k) for k in ("at", "title", "sid", "via", "outcome", "key")})
    return out


def requests(desk, since: float, until: float = 0, machine: str = "all", sid: str = "", gid: str = "") -> dict:
    """The export: this server's requests and (machine "all" or NAME) every other machine's, as `local_requests`
    writes them, their sessions and groups named as this server lists them (NAME~ID); filtered to a session (`sid`)
    or a group with its subgroups (`gid`). A machine that did not answer is in `partial`; one whose server is older
    gives its compact records (times, state, source; no words) and is in `no_words`."""
    from orbit.machines.federation import origin, split
    here = origin()
    rows = [] if machine not in ("all", "here", "", here) else [dict(r, machine=here) for r in local_requests(desk, since, until)]
    partial, no_words, far_pushes = [], [], []
    fed = desk.federation
    if fed is not None and machine not in ("here", here):
        names = [m["name"] for m in fed.machines() if machine in ("all", "", m["name"])]
        q = f"since={since:.0f}" + (f"&until={until:.0f}" if until else "")

        def get(name: str):
            code, d = fed.call(name, "GET", f"/api/requests?{q}&local=1", rewrite=False, timeout=20)
            if code == 200 and isinstance(d, dict) and isinstance(d.get("requests"), list):
                far_pushes.extend(dict(x, machine=name) for x in d.get("pushes") or [] if isinstance(x, dict))
                return name, d["requests"], True
            if code != 404:
                return name, None, True
            got = []  # (an older server: its sessions' compact records)
            for x in fed.list():
                sp = split(x["id"])
                if not sp or sp[0] != name or x.get("fleet"):
                    continue
                c2, d2 = fed.call(name, "GET", f"/api/sessions/{sp[1]}/stats?since={since:.0f}", rewrite=False, timeout=10)
                for r in ((d2 or {}).get("records") or []) if c2 == 200 and isinstance(d2, dict) else []:
                    if isinstance(r, list) and len(r) >= 5 and (not until or r[0] < until):
                        got.append({"sid": sp[1], "session": x.get("name", ""), "harness": x.get("harness", ""),
                                    "group": str(x.get("group", "")).split("~", 1)[-1], "cid": None, "asked_at": r[0], "started": r[1],
                                    "finished": r[2], "state": r[3], "source": r[4],
                                    "sender": dict(zip(("sid", "name", "machine"), r[5])) if len(r) > 5 and r[5] else None,
                                    "text": None, "answer": None})
            return name, got, False

        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, rs, words in pool.map(get, names):
                if rs is None:
                    partial.append(name)
                    continue
                if not words:
                    no_words.append(name)
                for r in rs:
                    if isinstance(r, dict):
                        rows.append(dict(r, sid=f"{name}~{r.get('sid')}", group=f"{name}~{r.get('group')}" if r.get("group") else "",
                                         machine=name))
    if sid:
        rows = [r for r in rows if r["sid"] == sid or r["sid"].split("~", 1)[-1] == sid]
    if gid:
        ids = subtree(desk, gid)
        rows = [r for r in rows if r.get("group") in ids]
    rows.sort(key=lambda r: r["asked_at"])
    sent = sorted([dict(x, machine=here) for x in pushes(desk, since, until)] + far_pushes, key=lambda x: x.get("at") or 0)
    if sid:
        sent = [x for x in sent if (x.get("sid") or "").split("~", 1)[-1] == sid.split("~", 1)[-1]]
    return {"now": time.time(), "since": since, "until": until or None, "machine": here, "sources": SOURCES,
            "requests": rows, "pushes": sent, "partial": partial, "no_words": no_words}
