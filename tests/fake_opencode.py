"""A stand-in for OpenCode 2.x's `opencode serve --hostname 127.0.0.1 --port 0` (and `opencode models`).

Speaks the subset of OpenCode 2.4's HTTP API the driver uses, under /api (anything else answers the web app's HTML, as
the real server does): basic auth (OPENCODE_SERVER_PASSWORD, user "opencode"); the SSE stream `GET /api/event`
(`{"id", "type", "data"}`, server.connected first); sessions (create, get, fork, model, agent, prompt, command,
compact, interrupt, messages, permissions, forms, `GET /api/session/active`); `GET /api/command`; replies to
permissions (`{"decision"}`) and forms (`{"answer": {key: value}}`). Responses are `{"data": …}`; errors
`{"_tag", "message"}`. It says its address on stdout as OpenCode does, and keeps its sessions in a SQLite store shaped
like OpenCode 2's (session_v2, session_message, session_part) at $ORBIT_OPENCODE_DB. Behaviour per request text
(after the [orbit] line):
  "slow [N]"   narration, then a shell step that runs N s (10) unless interrupted (the turn then ends interrupted)
  "split N"    an answer streamed in two deltas N s apart
  "fail"       the execution fails ("boom")
  "die"        the process exits in the middle of the request
  "ask" / "edit"  a permission ask (shell / edit) that waits for its reply: "answer: allowed" or "answer: refused"
  "question"   a question form that waits for its reply: "answer: <the answers>"
  "task"       a subagent step: a child session that runs `make test` and says "checker: all good", in the
               background (its tool answers at once), its result back as a synthetic message; then "answer: task"
  "think"      reasoning (two deltas), then the answer
  anything else: one shell step (echo hi), then "answer: <text>"
$FAKE_OPENCODE_BOOT s (0) before it says its address: a slow start.
Logs beside the store: argv.log, inputs.log (each request: conv, text, model as provider/id, agent, command, pid),
http.log (each call).
"""

import base64
import json
import os
import queue
import random
import signal
import sqlite3
import string
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

args = sys.argv[1:]
if args[:1] == ["models"]:
    print("fake/one")
    print("fake/two")
    sys.exit(0)
DB = os.environ["ORBIT_OPENCODE_DB"]
LOGS = os.path.dirname(DB)
os.makedirs(LOGS, exist_ok=True)


def log(name, obj):
    with open(os.path.join(LOGS, name), "a") as f:
        f.write(json.dumps({**obj, "pid": os.getpid()}) + "\n")


log("argv.log", {"argv": args})
assert args[:1] == ["serve"], args
PASSWORD = os.environ.get("OPENCODE_SERVER_PASSWORD", "")
CWD = os.path.realpath(os.getcwd())
PROJECT = "fakeproject"
HTML = b'<!doctype html>\n<html lang="en"><head><title>OpenCode</title></head><body></body></html>\n'

db = sqlite3.connect(DB, check_same_thread=False, timeout=10, isolation_level=None)
db.execute("pragma journal_mode=wal")
db.execute("create table if not exists session_v2 (id text primary key, project_id text not null, parent_id text, "
           "slug text not null, directory text not null, title text, version text not null, time_created integer not null, "
           "time_updated integer not null, time_archived integer)")
db.execute("create table if not exists session_message (id text primary key, session_id text not null, type text not null, "
           "seq integer not null, time_created integer not null, time_updated integer not null, data text not null)")
db.execute("create table if not exists session_part (message_id text not null, session_id text not null, "
           "ordinal integer not null, type text not null, call_id text, time_created integer not null, "
           "time_updated integer not null, data text not null, primary key (message_id, ordinal))")
dblock = threading.RLock()
_n = [0]


def now():
    return int(time.time() * 1000)


def new_id(prefix):
    with dblock:
        _n[0] += 1
        return f"{prefix}_{now():012x}{_n[0]:04x}" + "".join(random.choices(string.ascii_letters, k=8))


# ---------------------------------------------------------------------- events
clients: list[queue.Queue] = []
clock = threading.Lock()


def emit(kind, data):
    e = {"id": new_id("evt"), "created": now(), "type": kind, "data": data}
    with clock:
        for q in clients:
            q.put(e)


# ---------------------------------------------------------------------- the store
MODELS: dict[str, dict] = {}  # session → {"id", "providerID"} (POST …/model)
AGENTS: dict[str, str] = {}  # session → its agent (POST …/agent)
DEFAULT_MODEL = {"id": "one", "providerID": "fake"}


def session_info(sid):
    r = db.execute("select id, parent_id, directory, title, time_created, time_updated from session_v2 where id = ?",
                   (sid,)).fetchone()
    if not r:
        return None
    info = {"id": r[0], "projectID": PROJECT, "title": r[3], "time": {"created": r[4], "updated": r[5]},
            "location": {"directory": r[2]}}
    if r[1]:
        info["parentID"] = r[1]
    return info


def create_session(parent=None, title="New session", model=None, agent="build"):
    sid, t = new_id("ses"), now()
    with dblock:
        db.execute("insert into session_v2 values (?, ?, ?, 'fake', ?, ?, '2.4.3', ?, ?, null)",
                   (sid, PROJECT, parent, CWD, title, t, t))
    MODELS[sid], AGENTS[sid] = dict(model or DEFAULT_MODEL), agent
    data = {"sessionID": sid, "slug": "fake", "version": "2.4.3", "projectID": PROJECT, "location": {"directory": CWD},
            "subpath": "", "title": title}
    if parent:
        data.update(parentID=parent, agent=agent, model={**MODELS[sid], "variant": "default"})
    emit("session.created", data)
    return session_info(sid)


def put_message(sid, mid, kind, data):
    """A message row (its data without its id); a new one takes the session's next seq."""
    t = now()
    with dblock:
        row = db.execute("select seq, time_created from session_message where id = ?", (mid,)).fetchone()
        if row:
            db.execute("update session_message set data = ?, time_updated = ? where id = ?", (json.dumps(data), t, mid))
        else:
            seq = (db.execute("select max(seq) from session_message where session_id = ?", (sid,)).fetchone()[0] or 0) + 1
            created = (data.get("time") or {}).get("created") or t
            db.execute("insert into session_message values (?, ?, ?, ?, ?, ?, ?)",
                       (mid, sid, kind, seq, created, t, json.dumps(data)))
        db.execute("update session_v2 set time_updated = ? where id = ?", (t, sid))


def put_part(sid, mid, ordinal, data):
    t = now()
    with dblock:
        db.execute("insert or replace into session_part values (?, ?, ?, ?, ?, coalesce((select time_created from "
                   "session_part where message_id = ? and ordinal = ?), ?), ?, ?)",
                   (mid, sid, ordinal, data["type"], data.get("id") if data["type"] == "tool" else None,
                    mid, ordinal, t, t, json.dumps(data)))


def messages(sid, limit=None):
    """The session's items, newest first, as GET /api/session/:id/message gives them."""
    out = []
    for mid, kind, d in db.execute("select id, type, data from session_message where session_id = ? order by seq desc",
                                   (sid,)).fetchall():
        data = json.loads(d)
        item = {"id": mid, **data, "type": kind}
        if kind == "assistant":
            item["content"] = [json.loads(pd) for (pd,) in db.execute(
                "select data from session_part where message_id = ? order by ordinal", (mid,)).fetchall()]
        out.append(item)
    return out[:limit] if limit else out


# ---------------------------------------------------------------------- a turn
busy: dict[str, bool] = {}
aborts: dict[str, threading.Event] = {}
turn_locks: dict[str, threading.Lock] = {}
pending: dict[str, dict] = {}  # permission / form id → {"kind", "sid", "ask", "event", "reply"}


class Aborted(Exception):
    pass


class Failed(Exception):
    def __init__(self, err):
        super().__init__(err.get("message"))
        self.err = err


def modelstr(sid):
    m = MODELS.get(sid) or DEFAULT_MODEL
    return f"{m['providerID']}/{m['id']}"


class Step:
    """An assistant message: its parts by ordinal."""

    def __init__(self, turn, sid):
        self.turn, self.sid, self.id, self.n = turn, sid, new_id("msg"), 0
        self.data = {"time": {"created": now()}, "agent": AGENTS.get(sid, "build"),
                     "model": {**(MODELS.get(sid) or DEFAULT_MODEL), "variant": "default"}, "content": []}
        put_message(sid, self.id, "assistant", self.data)
        emit("session.step.started", {"sessionID": sid, "agent": self.data["agent"], "model": self.data["model"],
                                      "assistantMessageID": self.id, "snapshot": "fake", "started": now()})
        self.first = False

    def ev(self, kind, **kw):
        if not self.first:
            self.first = True
            emit("session.step.first-token", {"sessionID": self.sid, "assistantMessageID": self.id})
        emit(kind, {"sessionID": self.sid, "assistantMessageID": self.id, **kw})

    def ordinal(self):
        self.n += 1
        return self.n - 1

    def text(self, words, pause=0.0, kind="text"):
        o = self.ordinal()
        self.ev(f"session.{kind}.started", ordinal=o)
        half = len(words) // 2
        for i, chunk in enumerate((words[:half], words[half:])):
            if i and pause:
                time.sleep(pause)
            if chunk:
                self.ev(f"session.{kind}.delta", ordinal=o, delta=chunk)
        self.ev(f"session.{kind}.ended", ordinal=o, text=words)
        put_part(self.sid, self.id, o, {"type": kind, "text": words})

    def tool(self, name, inp, secs=0.0, output="ok\n", ask=None):
        o, tid = self.ordinal(), new_id("toolu")
        t0 = now()
        part = {"type": "tool", "id": tid, "name": name, "executed": False, "time": {"created": t0}}
        self.ev("session.tool.input.started", id=tid, name=name)
        self.ev("session.tool.input.ended", id=tid, text=json.dumps(inp))
        self.ev("session.tool.called", id=tid, input=inp, executed=False)
        put_part(self.sid, self.id, o, {**part, "state": {"status": "running", "input": inp, "metadata": {}}})

        def failed(err):
            self.ev("session.tool.failed", id=tid, error=err, executed=False)
            put_part(self.sid, self.id, o, {**part, "state": {"status": "error", "input": inp, "error": err},
                                            "time": {"created": t0, "completed": now()}})
        if ask:
            try:
                reply = self.turn.wait("permission", self.sid, {
                    "sessionID": self.sid, **ask, "source": {"type": "tool", "messageID": self.id, "id": tid}})
            except Aborted:
                failed({"type": "tool.execution", "message": "Command interrupted by the user before it started."})
                raise
            if reply == "reject":
                failed({"type": "permission.rejected", "message": "The user rejected permission to use this tool."})
                return False
        if name == "shell":
            self.ev("session.tool.progress", id=tid, metadata={"shellID": new_id("sh")})
        end = time.time() + secs
        while time.time() < end:
            if self.turn.abort.is_set():
                failed({"type": "tool.execution", "message": "Command interrupted by the user."})
                raise Aborted
            time.sleep(0.05)
        content = [{"type": "text", "text": output}]
        meta = {"status": "completed", "truncated": False, "exit": 0}
        self.ev("session.tool.success", id=tid, content=content, metadata=meta, executed=False)
        put_part(self.sid, self.id, o, {**part, "state": {"status": "completed", "input": inp, "content": content,
                                                          "metadata": meta},
                                        "time": {"created": t0, "completed": now()}})
        return True

    def done(self, finish="stop", error=None):
        tokens = {"input": 300, "output": 5, "reasoning": 0, "cache": {"read": 700, "write": 0}}
        self.data = {**self.data, "time": {**self.data["time"], "completed": now()}, "finish": "error" if error else finish,
                     "tokens": tokens, "cost": 0}
        if error:
            self.data["error"] = error
        put_message(self.sid, self.id, "assistant", self.data)
        if error:
            self.ev("session.step.failed", error=error, tokens=tokens, cost=0, snapshot="fake", files=[])
        else:
            self.ev("session.step.ended", finish=finish, rawFinish=finish, tokens=tokens, cost=0, snapshot="fake", files=[])
        emit("session.usage.updated", {"sessionID": self.sid, "cost": 0, "tokens": tokens})


class Turn:
    def __init__(self, sid):
        self.sid = sid
        self.abort = aborts.setdefault(sid, threading.Event())
        self.cur: Step | None = None

    def check(self):
        if self.abort.is_set():
            raise Aborted

    def step(self, sid=None):
        s = Step(self, sid or self.sid)
        if (sid or self.sid) == self.sid:
            self.cur = s
        return s

    def wait(self, kind, sid, body):
        """A permission ask or a form: waits for its reply (or the turn's interrupt)."""
        rid = new_id("per" if kind == "permission" else "frm")
        ev = threading.Event()
        body = {"id": rid, **body}
        pending[rid] = {"kind": kind, "sid": sid, "ask": body, "event": ev, "reply": None}
        if kind == "permission":
            emit("permission.asked", body)
        else:
            emit("form.created", {"form": body})
        try:
            while not ev.wait(0.05):
                self.check()
        finally:
            r = pending.pop(rid, None)
        return r["reply"] if r else None

    def run(self, behave):
        lock = turn_locks.setdefault(self.sid, threading.Lock())
        with lock:
            busy[self.sid] = True
            self.abort.clear()
            emit("session.execution.started", {"sessionID": self.sid})
            outcome, err = "succeeded", None
            try:
                behave(self)
            except Aborted:
                outcome = "interrupted"
                if self.cur is not None and "completed" not in self.cur.data["time"]:
                    self.cur.done(error={"type": "aborted", "message": "Step interrupted"})
            except Failed as f:
                outcome, err = "failed", f.err
            busy.pop(self.sid, None)
            idle = {"time": {"created": now()}, "outcome": outcome}
            if err:
                idle["error"] = err
            put_message(self.sid, new_id("msg"), "idle", idle)
            if outcome == "interrupted":
                emit("session.execution.interrupted", {"sessionID": self.sid, "reason": "user"})
            elif outcome == "failed":
                emit("session.execution.failed", {"sessionID": self.sid, "error": err})
            else:
                emit("session.execution.succeeded", {"sessionID": self.sid})

    def behave(self, raw):
        text = raw.split("\n\n", 1)[1] if raw.startswith("[orbit] ") and "\n\n" in raw else raw
        words = text.split()
        secs = float(words[1]) if len(words) > 1 and words[1].replace(".", "", 1).isdigit() else 10.0
        if text.startswith("fail"):
            raise Failed({"type": "provider.api", "message": "boom"})
        am = self.step()
        if text.startswith("slow"):
            am.text("Working on it.")
            am.tool("shell", {"command": f"sleep {secs:g}"}, secs)
            am.done("tool-calls")
            am = self.step()
            am.text("slept")
            am.done()
        elif text.startswith("split"):
            am.text("first half, second half", pause=secs)
            am.done()
        elif text.startswith("die"):
            am.text("half way")
            os._exit(3)
        elif text.startswith(("ask", "edit")):
            if text.startswith("ask"):
                ok = am.tool("shell", {"command": "rm -rf build"},
                             ask={"action": "shell", "resources": ["rm -rf build"], "save": ["rm *"]})
            else:
                ok = am.tool("edit", {"filePath": "notes.txt"},
                             ask={"action": "edit", "resources": ["notes.txt"], "save": ["notes.txt"]})
            am.done("tool-calls")
            am = self.step()
            am.text("answer: allowed" if ok else "answer: refused")
            am.done()
        elif text.startswith("question"):
            o, tid = am.ordinal(), new_id("toolu")
            inp = {"questions": [{"question": "Which color?", "header": "Color",
                                  "options": [{"label": "red"}, {"label": "blue"}]}]}
            am.ev("session.tool.input.started", id=tid, name="question")
            am.ev("session.tool.called", id=tid, input=inp, executed=False)
            got = self.wait("form", self.sid, {
                "sessionID": self.sid, "title": "Questions",
                "metadata": {"kind": "question", "tool": {"messageID": am.id, "id": tid}},
                "fields": [{"key": "q0", "title": "Color", "description": "Which color?", "type": "string",
                            "options": [{"value": "red", "label": "red", "description": "The colour red"},
                                        {"value": "blue", "label": "blue", "description": "The colour blue"}],
                            "custom": True}]})
            answers = ",".join(str(v) for v in (got or {}).values())
            content = [{"type": "text", "text": f'User has answered your questions: "Which color?"="{answers}".'}]
            am.ev("session.tool.success", id=tid, content=content, metadata={"answers": [[answers]]}, executed=False)
            put_part(self.sid, am.id, o, {"type": "tool", "id": tid, "name": "question", "executed": False,
                                          "state": {"status": "completed", "input": inp, "content": content}})
            am.done("tool-calls")
            am = self.step()
            am.text(f"answer: {answers}")
            am.done()
        elif text.startswith("task"):
            self.subagent(am, {"agent": "checker", "description": "check things", "prompt": "run the tests"})
            am.done("tool-calls")
            am = self.step()
            am.text("answer: task")
            am.done()
        elif text.startswith("think"):
            am.text("Let me think.", kind="reasoning")
            am.text("answer: thought")
            am.done()
        else:
            am.tool("shell", {"command": "echo hi"}, output="hi\n")
            am.done("tool-calls")
            am = self.step()
            am.text(f"answer: {text}")
            am.done()

    def subagent(self, am, inp):
        """A subagent step: its tool answers at once (it runs in the background); its child session does the work,
        and its result comes back to the parent as a synthetic message."""
        o, tid = am.ordinal(), new_id("toolu")
        t0 = now()
        am.ev("session.tool.input.started", id=tid, name="subagent")
        am.ev("session.tool.input.ended", id=tid, text=json.dumps(inp))
        am.ev("session.tool.called", id=tid, input=inp, executed=False)
        c = create_session(parent=self.sid, title=inp["description"], model=MODELS.get(self.sid), agent=inp["agent"])
        child = c["id"]
        am.ev("session.tool.progress", id=tid, metadata={"sessionID": child, "status": "running"})
        content = [{"type": "text", "text": f"The subagent is working in the background (sessionID: {child}). You will "
                                            "receive a <background-result kind=\"subagent\"> message when it goes idle."}]
        am.ev("session.tool.success", id=tid, content=content, metadata={"sessionID": child, "status": "running"},
              executed=False)
        put_part(self.sid, am.id, o, {"type": "tool", "id": tid, "name": "subagent", "executed": False,
                                      "state": {"status": "completed", "input": inp, "content": content,
                                                "metadata": {"sessionID": child, "status": "completed"}},
                                      "time": {"created": t0, "completed": now()}})
        # the child's own turn
        emit("session.execution.started", {"sessionID": child})
        sub = self.step(child)
        sub.tool("shell", {"command": "make test"})
        sub.text("checker: all good")
        sub.done()
        put_message(child, new_id("msg"), "idle", {"time": {"created": now()}, "outcome": "succeeded"})
        emit("session.execution.succeeded", {"sessionID": child})
        put_message(self.sid, new_id("msg"), "synthetic", {
            "time": {"created": now()}, "description": inp["description"],
            "metadata": {"source": "subagent", "childID": child, "agent": inp["agent"], "state": "completed"},
            "text": f'<background-result kind="subagent" sessionID="{child}" state="completed" '
                    f'description="{inp["description"]}">\nchecker: all good\n</background-result>'})


def start_turn(sid, text, behave=None, command=None):
    entry = {"conv": sid, "text": text, "model": modelstr(sid), "agent": AGENTS.get(sid, "build")}
    if command:
        entry["command"] = command
    log("inputs.log", entry)
    mid, t = new_id("msg"), now()
    put_message(sid, mid, "user", {"time": {"created": t}, "text": text})
    item = {"id": mid, "sessionID": sid, "time": {"created": t}, "type": "user", "payload": {"text": text},
            "delivery": "steer"}
    emit("session.inbox.enqueued", {"inboxID": mid, "sessionID": sid, "item": {"type": "user", "payload": {"text": text},
                                                                               "delivery": "steer"}})
    turn = Turn(sid)

    def go():
        try:
            emit("session.inbox.delivered", {"sessionID": sid, "inboxID": mid})
            turn.run(behave or (lambda t: t.behave(text)))
        except Exception as e:  # noqa: BLE001
            log("errors.log", {"error": repr(e)})
    threading.Thread(target=go, daemon=True).start()
    return item


# ---------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _authed(self):
        if not PASSWORD:
            return True
        want = "Basic " + base64.b64encode(f"opencode:{PASSWORD}".encode()).decode()
        return self.headers.get("Authorization") == want

    def _send(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        if obj is None:
            return self._send(204, b"")
        self._send(code, json.dumps(obj).encode())

    def _data(self, obj):
        return self._json({"data": obj})

    def _err(self, code, tag, message):
        return self._json({"_tag": tag, "message": message}, code)

    def _missing(self, key):
        return self._err(400, "InvalidRequestError", f'Missing key\n  at ["{key}"]')

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        log("http.log", {"method": method, "path": path})
        body = self._body() if method == "POST" else {}
        if not path.startswith("/api/"):
            return self._send(200, HTML, "text/html")  # (the web app: OpenCode 1's paths land here)
        if not self._authed():
            return self._err(401, "UnauthorizedError", "Authentication required")
        parts = path.strip("/").split("/")[1:]  # (after "api")
        if method == "GET" and parts == ["event"]:
            return self._events()
        if method == "GET" and parts == ["command"]:
            return self._json({"location": {"directory": CWD},
                               "data": [{"name": "review", "description": "review changes"}]})
        if method == "GET" and parts == ["session", "active"]:
            return self._data({sid: {"type": "running"} for sid in busy})
        if method == "GET" and parts == ["permission", "request"]:
            return self._json({"location": {"directory": CWD},
                               "data": [p["ask"] for p in pending.values() if p["kind"] == "permission"]})
        if method == "POST" and parts == ["session"]:
            return self._data(create_session())
        if parts[:1] != ["session"] or len(parts) < 2:
            return self._err(404, "NotFoundError", f"Not found: {method} {path}")
        sid, rest = parts[1], parts[2:]
        info = session_info(sid)
        if info is None:
            return self._err(404, "NotFoundError", f"Session not found: {sid}")
        if method == "GET" and not rest:
            return self._data(info)
        if method == "GET" and rest == ["message"]:
            return self._data(messages(sid, int(qs["limit"][0]) if "limit" in qs else None))
        if method == "GET" and rest == ["permission"]:
            return self._data([p["ask"] for p in pending.values() if p["kind"] == "permission" and p["sid"] == sid])
        if method == "GET" and rest == ["form"]:
            return self._data([p["ask"] for p in pending.values() if p["kind"] == "form" and p["sid"] == sid])
        if method == "POST" and rest == ["model"]:
            m = body.get("model")
            if not isinstance(m, dict):
                return self._missing("model")
            if not m.get("id"):
                return self._err(400, "InvalidRequestError", 'Missing key\n  at ["model"]["id"]')
            if not m.get("providerID"):
                return self._err(400, "InvalidRequestError", 'Missing key\n  at ["model"]["providerID"]')
            MODELS[sid] = {"id": m["id"], "providerID": m["providerID"]}
            emit("session.model.selected", {"sessionID": sid, "model": MODELS[sid]})
            return self._json(None)
        if method == "POST" and rest == ["agent"]:
            if not isinstance(body.get("agent"), str):
                return self._missing("agent")
            AGENTS[sid] = body["agent"]
            emit("session.agent.selected", {"sessionID": sid, "agent": body["agent"]})
            return self._json(None)
        if method == "POST" and rest == ["fork"]:
            new = create_session(title=(info.get("title") or "") + " (fork)", model=MODELS.get(sid),
                                 agent=AGENTS.get(sid, "build"))
            with dblock:
                for mid, kind, seq, t, d in db.execute("select id, type, seq, time_created, data from session_message "
                                                       "where session_id = ? order by seq", (sid,)).fetchall():
                    nm = new_id("msg")
                    db.execute("insert into session_message values (?, ?, ?, ?, ?, ?, ?)", (nm, new["id"], kind, seq, t, t, d))
                    for o, pk, call, pd in db.execute("select ordinal, type, call_id, data from session_part where "
                                                      "message_id = ? order by ordinal", (mid,)).fetchall():
                        db.execute("insert into session_part values (?, ?, ?, ?, ?, ?, ?, ?)",
                                   (nm, new["id"], o, pk, call, t, t, pd))
            return self._data(new)
        if method == "POST" and rest == ["interrupt"]:
            aborts.setdefault(sid, threading.Event()).set()
            return self._json({"interrupted": sid in busy})
        if method == "POST" and rest == ["prompt"]:
            if not isinstance(body.get("text"), str):
                return self._missing("text")
            return self._data(start_turn(sid, body["text"]))
        if method == "POST" and rest == ["command"]:
            if not isinstance(body.get("name"), str):
                return self._missing("name")
            if not isinstance(body.get("text"), str):
                return self._missing("text")
            name, arg = body["name"], body["text"]

            def ran(t):
                am = t.step()
                am.text(f"ran {name}: {arg}")
                am.done()
            return self._data(start_turn(sid, f"/{name} {arg}".strip(), ran, command=name))
        if method == "POST" and rest == ["compact"]:
            log("inputs.log", {"conv": sid, "text": "(compact)", "model": modelstr(sid), "agent": AGENTS.get(sid, "build")})
            mid, t = new_id("msg"), now()
            put_message(sid, mid, "compaction", {"time": {"created": t}, "payload": {}})

            def compact(_t):
                emit("session.compaction.started", {"sessionID": sid})
                emit("session.compaction.delta", {"sessionID": sid, "delta": "a summary"})
                emit("session.compaction.ended", {"sessionID": sid, "text": "a summary"})
            threading.Thread(target=lambda: Turn(sid).run(compact), daemon=True).start()
            return self._data({"id": mid, "sessionID": sid, "time": {"created": t}, "type": "compaction", "payload": {},
                               "delivery": "steer"})
        if method == "POST" and len(rest) == 3 and rest[0] in ("permission", "form") and rest[2] == "reply":
            p = pending.get(rest[1])
            if not p or p["kind"] != rest[0]:
                return self._err(404, "NotFoundError", f"No such request: {rest[1]}")
            key = "decision" if rest[0] == "permission" else "answer"
            if key not in body:
                return self._missing(key)
            log("replies.log", {"id": rest[1], "kind": rest[0], "body": body})
            p["reply"] = body[key]
            p["event"].set()
            if rest[0] == "permission":
                emit("permission.replied", {"sessionID": p["sid"], "requestID": rest[1], "reply": body[key]})
            else:
                emit("form.replied", {"id": rest[1], "sessionID": p["sid"], "answer": body[key]})
            return self._json(None)
        return self._err(404, "NotFoundError", f"Not found: {method} {path}")

    def _events(self):
        q: queue.Queue = queue.Queue()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with clock:
            clients.append(q)
        try:
            hello = {"id": new_id("evt"), "type": "server.connected", "data": {"stream": new_id("stream")}}
            self.wfile.write(f"data: {json.dumps(hello)}\n\n".encode())
            self.wfile.flush()
            quiet = 0
            while True:
                try:
                    e = q.get(timeout=1)
                except queue.Empty:
                    quiet += 1
                    if quiet >= 5:
                        quiet = 0
                        self.wfile.write(b": heartbeat\n\n")
                        self.wfile.flush()
                    continue
                self.wfile.write(f"data: {json.dumps(e)}\n\n".encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with clock:
                clients.remove(q)
        self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True


def main():
    signal.signal(signal.SIGINT, lambda *_: os._exit(130))  # (OpenCode ends on SIGINT; its input closing does nothing)
    srv = Server(("127.0.0.1", 0), Handler)
    time.sleep(float(os.environ.get("FAKE_OPENCODE_BOOT", "0")))  # (a slow start, as on a loaded machine)
    print(f"server listening on http://127.0.0.1:{srv.server_address[1]}", flush=True)
    srv.serve_forever()


main()
