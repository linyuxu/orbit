"""OpenCode driver: one long-lived `opencode serve` per session (its HTTP server on 127.0.0.1, on a port of its own,
with a password made for it), on the shared engine (process.py). Design: builddoc/opencode.md. OpenCode 2.x's API
(2.4.3, 2026-12: every route under /api/, answers as {"data": …}, events as {type, data}).

The process says its address on stdout (`server listening on http://127.0.0.1:PORT`, read by plain_line); the rest is
HTTP with basic auth (OPENCODE_SERVER_PASSWORD, in its environment). The driver subscribes to `GET /api/event` (SSE)
first, then opens the session's OpenCode session: its own (`GET /api/session/:id`, linked by base.Driver.link), a fork
of the source's for a clone (`POST /api/session/:id/fork`), else a new one (`POST /api/session`), and sets its model
(`POST …/model`, {model: {id, providerID}}: a prompt's own model is not read) and its agent (`POST …/agent`: plan in
plan mode, else build). A request is `POST …/prompt` {text} (it answers at once; the turn streams); one that names one
of OpenCode's commands (`GET /api/command`) is `POST …/command` {name, text}, and `/compact` is `POST …/compact`. Stop is
`POST …/interrupt` (then, as for every harness, SIGINT and kill).

Events (data.sessionID says whose): `session.execution.started` → the request runs; `session.text.delta` → delta,
`session.text.ended` → text (keyed by its message and ordinal); `session.reasoning.*` → thinking; `session.tool.input
.started` names a call, `session.tool.called` (its input) → tool_start, `session.tool.success` / `failed` → tool_end;
`session.step.ended` → usage (the call's input, cache read and cache write); `session.compaction.ended` → compaction.
A `subagent` call is an Agent step that runs in the background: its child session (`session.created` with our id as
parentID, or the call's progress metadata) streams under it, and the child's execution end is the step's end
(agent_done, its last words the report). The request ends with `session.execution.succeeded` / `failed` (its error) /
`interrupted` (cancelled). A background result OpenCode feeds back by itself is a turn of its own (the engine's auto).

Permissions: OpenCode asks (`permission.asked`) only what its config says to ask. bypassPermissions answers every ask
"once", acceptEdits the `edit` ones; any other ask, and every question (`form.created`, the question tool), is asked on
the request's card (Driver.ask) and waits in OpenCode's own TUI too, answered either place: the session's terminal
(⌘T) is `opencode --server … --session …` on this server; the session's attention mark says what it asks until it is
answered there. Replies: `POST …/permission/:id/reply` {decision}, `POST …/form/:id/reply` {answer: {key: value}}.

Hand-off (builddoc/harness-server.md): the server runs in the Harness Server like any agent; its address, password
and what this request has shown are in the checkpoint. The next server subscribes again and catches up from
`GET …/message` (the turn's content, through the same handlers: each shown once), `GET …/permission` and
`GET /api/session/active` (a request that ended in between ends now).

The conversation lives in OpenCode's store (`~/.local/share/opencode/opencode.db`, SQLite; 2.x: session_v2,
session_message, session_part, the 1.x conversations migrated into them; 1.x stores: session, message, part). History
and the conversations to resume are read from it, read-only.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import secrets
import shlex
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from orbit.drivers.base import DriverEvent, HistoryCard, strip_orbit_line, tool_summary
from orbit.drivers.process import ProcessDriver


LISTENING = re.compile(r"listening on (https?://\S+)")
CONNECT_WAIT = 20.0  # s the server has to open its event stream once it said its address
ABORTED = "MessageAbortedError"  # (1.x's: its store's old conversations)
# OpenCode's tool names, as the other harnesses' steps are named (an MCP tool, server_tool, stays as it is).
TOOL_NAMES = {"shell": "Bash", "bash": "Bash", "read": "Read", "edit": "Edit", "multiedit": "Edit", "patch": "Edit",
              "apply_patch": "Edit", "write": "Write", "glob": "Glob", "grep": "Grep", "list": "LS", "webfetch": "WebFetch",
              "websearch": "WebSearch", "codesearch": "CodeSearch", "todowrite": "TodoWrite", "todoread": "TodoRead",
              "subagent": "Task", "task": "Task", "skill": "Skill", "question": "Question", "lsp": "LSP", "invalid": "Invalid"}
SUBAGENT = ("subagent", "task")  # the tool that starts a subagent (2.x, 1.x)
TASK_RESULT = re.compile(r"<task_result>\s*(.*?)\s*</task_result>", re.S)
TASK_ID = re.compile(r'<task id="([^"]+)"')
CHILD_ID = re.compile(r"\b(ses_[A-Za-z0-9]+)")
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1: never through a proxy


def db_path() -> str:
    if os.environ.get("ORBIT_OPENCODE_DB"):
        return os.environ["ORBIT_OPENCODE_DB"]
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return os.path.join(data, "opencode", "opencode.db")


def _ro(path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)  # (never written: OpenCode's own store)


def _error_text(err: Any) -> str:
    """OpenCode's error (2.x {type, message}; 1.x {name, data: {message}}) as one line."""
    if not isinstance(err, dict):
        return str(err or "error")
    data = err.get("data") if isinstance(err.get("data"), dict) else {}
    return str(err.get("message") or data.get("message") or err.get("type") or err.get("name") or "error")


def _tool_name(name: Any) -> str:
    return TOOL_NAMES.get(str(name or ""), str(name or "tool"))


def _summary(state: dict) -> str:
    return tool_summary(state.get("input") or {}) or str(state.get("title") or "")[:200]


def _content_text(content: Any) -> str:
    """A tool's content (2.x: [{type: text, text}]) as text."""
    if isinstance(content, list):
        return "\n".join(str(c.get("text") or "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return str(content or "")


def _task_result(state: dict) -> str:
    """A 1.x task's report: the subagent's last words, without the <task> wrapper OpenCode put around them."""
    if state.get("status") == "error":
        return _error_text(state.get("error"))
    out = str(state.get("output") or "")
    m = TASK_RESULT.search(out)
    return m.group(1) if m else out.strip()


def _task_session(state: dict) -> str:
    """The child session a subagent call started: its metadata (2.x progress, 1.x), else named in its output."""
    meta = state.get("metadata") if isinstance(state.get("metadata"), dict) else {}
    for k in ("sessionID", "sessionId"):
        if isinstance(meta.get(k), str) and meta[k]:
            return meta[k]
    out = str(state.get("output") or "") + _content_text(state.get("content"))
    m = TASK_ID.search(out) or CHILD_ID.search(out)
    return m.group(1) if m else ""


class HTTPFail(RuntimeError):
    def __init__(self, code: int, text: str):
        super().__init__(f"OpenCode answered {code}: {text}" if text else f"OpenCode answered {code}")
        self.code = code


OPENCODE_ASK_S = 12 * 3600.0  # an ask waits this long on the card (OpenCode itself waits until it is answered)


class OpenCodeDriver(ProcessDriver):
    harness = "opencode"
    label = "OpenCode"
    modes = ("default", "acceptEdits", "plan", "bypassPermissions")
    reattachable = True  # a restart of the server hands its process off (the next server subscribes again)
    _models: list[dict[str, str]] | None = None

    def __init__(self, **kw):
        super().__init__(**kw)
        self.base = ""  # the server's address, as its stdout said it
        self.password = secrets.token_urlsafe(24)  # its basic-auth password: only this driver (and ⌘T) knows it
        self.conv = ""  # the OpenCode session
        self.commands: list[str] = []
        self.model_seen = ""
        self.terminal = []
        self._open = False  # subscribed and the session open: requests go out
        self._queued: str | None = None  # a request sent before that
        self._connected = threading.Event()  # this process's event stream is open
        self._ask_ids: dict[str, str] = {}  # OpenCode's permission / form id → the ask on the card (Driver.ask)
        self._subs: dict[str, str] = {}  # a subagent's session → the Agent step it works under (outlives a request)
        self._child_of: dict[str, str] = {}  # an Agent step → its subagent's own session (whose end is the step's)
        self._sub_last: dict[str, str] = {}  # a subagent's session → its last words (its report)
        self._turn_reset()

    def _turn_reset(self) -> None:
        self._sent = False  # the request was posted
        self._busy_seen = False  # its execution started (its end then ends the request)
        self._compact = False  # the request is /compact
        self._error = ""
        self._aborted = False
        self._turn_msg = ""  # the request's user message
        self._said: set[str] = set()  # text blocks shown whole ("message:ordinal")
        self._names: dict[str, str] = {}  # tool call → its tool
        self._started: set[str] = set()  # tool calls shown as steps
        self._ended: set[str] = set()
        self._thinking: set[str] = set()

    # ------------------------------------------------------------------ the class
    @classmethod
    def models(cls) -> list[dict[str, str]]:
        if cls._models is None:
            try:
                out = subprocess.run(shlex.split(os.environ.get("ORBIT_OPENCODE_BIN", "opencode")) + ["models"],
                                     capture_output=True, text=True, timeout=20).stdout
            except (OSError, subprocess.TimeoutExpired):
                return []
            models = [{"value": x, "label": x} for x in (l.strip() for l in out.splitlines())
                      if re.fullmatch(r"[\w.@-]+/\S+", x)]
            if models:
                cls._models = models
            return models
        return cls._models

    @classmethod
    def external_sessions(cls, limit, skip):
        return conversations(limit, skip)

    @classmethod
    def skill_dirs(cls, folder):
        # OpenCode reads its own skills and commands (either spelling of the folder) and Claude Code's skills.
        home, cfg = Path.home(), Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
        out = []
        for base, source in ((folder / ".opencode", "folder"), (cfg, "user")):
            out += [(base / d, kind, source) for d, kind in (("skills", "skills"), ("skill", "skills"),
                                                               ("commands", "commands"), ("command", "commands"))]
        return out + [(folder / ".claude" / "skills", "skills", "folder"), (home / ".claude" / "skills", "skills", "user")]

    # ------------------------------------------------------------------ process
    def program(self) -> list[str]:
        return shlex.split(os.environ.get("ORBIT_OPENCODE_BIN", "opencode"))

    def command(self) -> list[str]:
        return self.program() + ["serve", "--hostname", "127.0.0.1", "--port", "0"]

    def env(self) -> dict[str, str]:
        env = {**super().env(), "OPENCODE_SERVER_PASSWORD": self.password}
        env.pop("OPENCODE_SERVER_USERNAME", None)  # (the default user, "opencode")
        return env

    @property
    def terminal_env(self) -> dict[str, str]:
        """⌘T's environment: the TUI reads the password from it (in argv, ps would show it)."""
        return {"OPENCODE_SERVER_PASSWORD": self.password}

    def terminal_command(self) -> list[str] | None:
        own = self.conv or self.linked()
        return self.program() + ["--session", own] if own else None

    def spawned(self, proc) -> None:
        self.base, self._open, self._connected = "", False, threading.Event()

    def plain_line(self, line: str) -> None:
        m = LISTENING.search(line)
        if m and not self.base:
            self.base = m.group(1).rstrip("/")
            threading.Thread(target=self._connect, args=(self.proc, self._connected), daemon=True,
                             name="opencode open").start()
            return
        super().plain_line(line)

    def begin(self) -> None:
        self._turn_reset()

    def close(self) -> None:
        """End the server. It does not end with its input (the engine's way): SIGINT at once, then TERM, KILL."""
        self.closing = True
        p = self.proc
        if p is None or p.poll() is not None:
            self.emit(DriverEvent("state", {"state": "stopped"}))
            return
        if self.busy:
            self.stopping = True
        self._sigint(p)
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()

    # ------------------------------------------------------------------ HTTP
    def _headers(self) -> dict[str, str]:
        auth = base64.b64encode(f"opencode:{self.password}".encode()).decode()
        return {"Authorization": f"Basic {auth}", "Content-Type": "application/json", "Accept": "application/json"}

    def _call(self, method: str, path: str, body: Any = None, timeout: float | None = 30) -> Any:
        """A call to /api/<path>: its answer's data ({"data": …} unwrapped), None for none."""
        if not self.base:
            raise RuntimeError("OpenCode's server is not up")
        req = urllib.request.Request(self.base + "/api" + path, method=method, headers=self._headers(),
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                data, kind = r.read(), r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            text = ""
            try:
                text = e.read().decode("utf-8", "replace")
                d = json.loads(text)
                text = _error_text(d.get("error") if isinstance(d, dict) and "error" in d else d)
            except (OSError, ValueError, AttributeError):
                pass
            raise HTTPFail(e.code, str(text)[:300]) from None
        except (OSError, http.client.HTTPException) as e:
            raise RuntimeError(f"OpenCode's server: {e}") from None
        if not data.strip():
            return None
        if "html" in kind:  # (a route this OpenCode has not: its web app answers)
            raise RuntimeError(f"OpenCode has no {path} (its version: `opencode --version`; Orbit speaks 2.x)")
        d = json.loads(data)
        return d["data"] if isinstance(d, dict) and "data" in d else d

    def _later(self, fn, *args) -> None:
        """An HTTP call off the caller's thread (the engine's hooks run under its lock)."""
        threading.Thread(target=fn, args=args, daemon=True).start()

    # ------------------------------------------------------------------ opening
    def _connect(self, proc, connected: threading.Event) -> None:
        """The server is up: subscribe to its events, open the session, send a request that waited."""
        threading.Thread(target=self._listen, args=(proc, connected, False), daemon=True, name="opencode events").start()
        try:
            if not connected.wait(CONNECT_WAIT):
                raise RuntimeError("its event stream did not open (GET /api/event: is it OpenCode 2.x? "
                                   "`opencode --version`)")
            self._open_session()
            cmds = self._call("GET", "/command") or []
            self.commands = sorted({str(c.get("name")) for c in cmds if isinstance(c, dict) and c.get("name")} | {"compact"})
        except (RuntimeError, OSError, ValueError, KeyError, TypeError) as e:
            if proc is self.proc:
                self.stderr_tail.append(f"OpenCode: {e}")
                self.finish(False, error=f"OpenCode: {e}")  # (a request that waited for it)
                try:
                    proc.terminate()  # its reader reports the error
                except OSError:
                    pass
            return
        self.terminal = self.program() + ["--server", self.base, "--session", self.conv]  # (its password: terminal_env)
        self.emit(DriverEvent("info", {"model": self.model or self.model_seen, "commands": self.commands,
                                       "terminal": True}))
        with self.lock:
            if proc is not self.proc:
                return
            self._open = True
            text, self._queued = self._queued, None
        if text is not None:
            self.emit(DriverEvent("activity", {"detail": ""}))
            self._send_request(text)

    def _open_session(self) -> None:
        info = None
        own = self.conv or self.linked()
        if own:
            try:
                info = self._call("GET", f"/session/{own}")
            except HTTPFail as e:
                if e.code not in (400, 404):
                    raise
        src = self.linked(self.fork_from) if self.fork_from and not info else ""
        if src:
            try:
                info = self._call("POST", f"/session/{src}/fork", {})
            except HTTPFail as e:
                if e.code not in (400, 404):
                    raise
        if not info:
            info = self._call("POST", "/session", {})
        self.conv = str(info["id"])
        self.link(self.conv)
        model = self.model or ""
        if model:  # (its model is the session's: a prompt's own is not read)
            if "/" not in model:
                raise RuntimeError(f"OpenCode names a model provider/model, not {model!r}")
            p, mid = model.split("/", 1)
            self._call("POST", f"/session/{self.conv}/model", {"model": {"id": mid, "providerID": p}})
            self.model_seen = model
        # (the session keeps its agent: a mode changed back from plan needs build said)
        self._call("POST", f"/session/{self.conv}/agent", {"agent": "plan" if self.mode == "plan" else "build"})

    # ------------------------------------------------------------------ requests
    def request_line(self, text: str) -> str:
        with self.lock:
            waits = not self._open
            if waits:  # sent once the session is open
                self._queued = text
        if waits:  # (its server can take a while to come up: the card says so, not a bare "Thinking")
            self.emit(DriverEvent("activity", {"detail": "Starting OpenCode…"}))
            return ""
        self._later(self._send_request, text)
        return ""

    def _request(self, text: str) -> tuple[str, dict]:
        bare = strip_orbit_line(text).strip()
        m = re.fullmatch(r"/([\w:.-]+)(?:\s+(.*))?", bare, re.S)
        if m and m.group(1) == "compact":
            self._compact = True
            return f"/session/{self.conv}/compact", {}
        if m and m.group(1) in self.commands:
            return f"/session/{self.conv}/command", {"name": m.group(1), "text": m.group(2) or ""}
        return f"/session/{self.conv}/prompt", {"text": text}

    def _send_request(self, text: str) -> None:
        path, body = self._request(text)
        self._sent = True
        try:
            got = self._call("POST", path, body)
        except (RuntimeError, OSError) as e:
            self.finish(False, error=str(e))
            return
        if isinstance(got, dict) and got.get("type") == "user" and got.get("id"):
            self._turn_msg = str(got["id"])
        with self.lock:  # (it answers at once, the turn queued: after the engine's own acked = False)
            self.acked = True

    def interrupt_line(self) -> str:
        with self.lock:
            if self._queued is not None:  # never sent: dropped
                self._queued = None
                self._later(lambda: self.finish(False, cancelled=True))
                return ""
        if self.conv and self._open:
            self._later(self._abort)
        return ""

    def _abort(self) -> None:
        try:
            self._call("POST", f"/session/{self.conv}/interrupt", {})
        except (RuntimeError, OSError):
            pass  # (the engine sends SIGINT if nothing ends the request)

    # ------------------------------------------------------------------ the event stream
    def _gone(self, proc) -> bool:
        return proc is not self.proc or proc.poll() is not None or getattr(proc, "detached", False) or self.closing

    def _listen(self, proc, connected: threading.Event, catch_up: bool) -> None:
        """The events, for as long as this process is this driver's; if the stream drops, subscribed again and
        caught up."""
        while not self._gone(proc):
            try:
                req = urllib.request.Request(self.base + "/api/event",
                                             headers={**self._headers(), "Accept": "text/event-stream"})
                with _OPENER.open(req, timeout=None) as r:
                    if "event-stream" not in (r.headers.get("Content-Type") or ""):
                        raise OSError("not an event stream")  # (another OpenCode: its web app answers)
                    for raw in r:
                        if self._gone(proc):
                            return
                        line = raw.decode("utf-8", "replace").strip()
                        if not line.startswith("data:"):
                            continue
                        try:
                            e = json.loads(line[5:])
                        except ValueError:
                            continue
                        if not isinstance(e, dict):
                            continue
                        try:
                            if e.get("type") == "server.connected":
                                if catch_up:
                                    self._catch_up()
                                catch_up = True  # (a later reconnect catches up)
                                connected.set()
                            else:
                                self._event(e)
                        except Exception as x:  # noqa: BLE001 - a bad event must not end the stream
                            self.stderr_tail.append(f"orbit: {type(x).__name__}: {x}")
            except (OSError, http.client.HTTPException):
                pass
            if self._gone(proc):
                return
            time.sleep(0.5)
            catch_up = True

    def _event(self, e: dict) -> None:
        t, p = str(e.get("type") or ""), e.get("data") or {}
        if not isinstance(p, dict):
            return
        if t == "session.created":
            par, sid = p.get("parentID"), str(p.get("sessionID") or "")
            if sid and par and (par == self.conv or par in self._subs) and sid not in self._subs:
                # a subagent's session: under the open Agent step that started it (its progress names it too); a
                # nested one under its top one's step
                step = self._subs.get(par) or next((s for s in reversed(list(self._child_of)) if not self._child_of[s]), "")
                if step:
                    self._subs[sid] = step
                    if par == self.conv and not self._child_of.get(step):
                        self._child_of[step] = sid
            return
        form = p.get("form") if isinstance(p.get("form"), dict) else {}
        sid = str(p.get("sessionID") or form.get("sessionID") or "")
        mine = bool(sid) and sid == self.conv
        if not mine and sid not in self._subs:
            return
        if t == "permission.asked":
            self._permission(p)
        elif t == "form.created":
            self._form(form)
        elif t in ("permission.replied", "form.replied", "form.cancelled"):
            aid = self._ask_ids.pop(str(p.get("requestID") or p.get("id") or form.get("id") or ""), None)
            if aid:
                self.ask_settled(aid)  # (answered in OpenCode's own TUI, or by Orbit: the card says so either way)
        elif t.startswith("session.execution."):
            self._execution(t.rsplit(".", 1)[1], p, mine, sid)
        elif t == "session.step.started" and mine:
            m = p.get("model") if isinstance(p.get("model"), dict) else {}
            if m.get("id") and m.get("providerID"):
                self.model_seen = f"{m['providerID']}/{m['id']}"
        elif t == "session.step.ended" and mine:
            tok = p.get("tokens") or {}
            cache = tok.get("cache") or {}
            ctx = int(tok.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
            if ctx:
                self.emit(DriverEvent("usage", {"context": ctx, "model": self.model_seen or self.model}))
        elif t == "session.step.failed" and mine:
            err = p.get("error") if isinstance(p.get("error"), dict) else {}
            if err.get("type") == "aborted":
                self._aborted = True
            elif err:
                self._error = _error_text(err)
        elif t == "session.retry.scheduled" and mine and self.busy:
            self.emit(DriverEvent("activity", {"detail": f"retrying: {_error_text(p.get('error')) if p.get('error') else ''}"[:160]}))
        elif t == "session.text.delta":
            d = p.get("delta")
            if mine and isinstance(d, str) and d and self._key(p) not in self._said:
                self.emit(DriverEvent("delta", {"text": d}))
        elif t == "session.text.ended":
            self._text(self._key(p), str(p.get("text") or ""), mine, sid)
        elif t in ("session.reasoning.started", "session.reasoning.delta") and mine:
            key = self._key(p)
            if key not in self._thinking:
                self._thinking.add(key)
                self.emit(DriverEvent("thinking", {"text": "", "start": True}))
            if isinstance(p.get("delta"), str) and p["delta"]:
                self.emit(DriverEvent("thinking", {"text": p["delta"]}))
        elif t == "session.tool.input.started":
            self._names[str(p.get("id") or "")] = str(p.get("name") or "tool")
        elif t == "session.tool.called":
            self._tool_start(str(p.get("id") or ""), p.get("input") or {}, mine, sid)
        elif t == "session.tool.progress" and mine:
            meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
            cid, child = str(p.get("id") or ""), str(meta.get("sessionID") or "")
            if child and self._names.get(cid) in SUBAGENT:
                self._subs[child] = cid
                self._child_of[cid] = child
        elif t in ("session.tool.success", "session.tool.failed"):
            self._tool_end(str(p.get("id") or ""), t.endswith("failed"), p, mine, sid)
        elif t == "session.compaction.ended" and mine:
            self.emit(DriverEvent("compaction", {}))
            if self._compact and self.busy:
                self._busy_seen = True
                self._idle()
        elif t == "session.compaction.failed" and mine and self._compact and self.busy:
            self._error = _error_text(p.get("error")) if p.get("error") else "compaction failed"
            self._busy_seen = True
            self._idle()

    @staticmethod
    def _key(p: dict) -> str:
        return f"{p.get('assistantMessageID') or p.get('messageID') or ''}:{p.get('ordinal', 0)}"

    def _text(self, key: str, text: str, mine: bool, sid: str) -> None:
        text = text.strip()
        if not text or key in self._said:
            return
        self._said.add(key)
        if mine:
            self.said(text)
        else:
            self._sub_last[sid] = text
            self.emit(DriverEvent("sub_text", {"parent": self._subs[sid], "text": text}))

    def _tool_start(self, cid: str, inp: dict, mine: bool, sid: str) -> None:
        if not cid or cid in self._started:
            return
        self._started.add(cid)
        name = self._names.get(cid, "tool")
        step: dict[str, Any] = {"id": cid, "name": _tool_name(name), "summary": _summary({"input": inp})}
        if mine:
            if name in SUBAGENT:
                step.update(agent=str(inp.get("agent") or inp.get("subagent_type") or "general"), sub=[], result="")
                if str(inp.get("description") or "").strip():
                    step["summary"] = str(inp["description"]).strip()[:200]
                self._child_of.setdefault(cid, "")
            self.tool_started(step)
        else:
            self.emit(DriverEvent("sub_tool_start", {"parent": self._subs[sid], **step, "kind": "tool", "done": False,
                                                     "error": False}))

    def _tool_end(self, cid: str, failed: bool, p: dict, mine: bool, sid: str) -> None:
        if not cid or cid in self._ended:
            return
        if cid not in self._started:  # (its call was not seen: a reconnect)
            self._tool_start(cid, {}, mine, sid)
        self._ended.add(cid)
        if not mine:
            self.emit(DriverEvent("sub_tool_end", {"parent": self._subs[sid], "id": cid, "error": failed}))
            return
        d: dict[str, Any] = {"id": cid, "error": failed}
        if self._names.get(cid) in SUBAGENT:
            if failed:
                d["result"] = _error_text(p.get("error"))
            else:  # it runs on in the background: its child's end is the step's (agent_done)
                d["background"] = True
                child = _task_session({"metadata": p.get("metadata"), "content": p.get("content")})
                if child and child not in self._subs:
                    self._subs[child], self._child_of[cid] = cid, child
        self.emit(DriverEvent("tool_end", d))

    def _execution(self, what: str, p: dict, mine: bool, sid: str) -> None:
        if not mine:  # a subagent's session: its own end is its Agent step's
            step = self._subs.get(sid, "")
            if what != "started" and step and self._child_of.get(step) == sid:
                self.emit(DriverEvent("agent_done", {"id": step, "status": "completed" if what == "succeeded" else "failed",
                                                     "result": self._sub_last.get(sid, "")}))
            return
        if what == "started":
            if self.busy and self._sent and not self._busy_seen:
                self._busy_seen = True
                with self.lock:
                    self.acked = True
            return
        if what == "failed":
            self._error = _error_text(p.get("error")) if p.get("error") else (self._error or "failed")
        elif what == "interrupted":
            self._aborted = True
        self._idle(ended=True)

    def _idle(self, ended: bool = False) -> None:
        if not self.busy and self.auto:  # a turn OpenCode began itself is over (the engine ends its card)
            self.finish(not self._error, error=self._error or "")
            self._error = ""
            return
        if not (self.busy and self._sent) or not (self._busy_seen or ended or self._error or self._aborted):
            return  # (an end from before this request)
        if self._ask_ids:  # (the turn is over: what it asked is moot)
            for aid in list(self._ask_ids.values()):
                if aid:
                    self.ask_settled(aid, "gone")
            self._ask_ids.clear()
        if self.stopping or self._aborted:
            for pid in sorted(self._started - self._ended):  # steps the stop cut short: not done, whatever OpenCode says
                self._ended.add(pid)
                self.emit(DriverEvent("tool_end", {"id": pid, "error": True}))
            self.finish(False, cancelled=True)
        elif self._error:
            self.finish(False, error=self._error)
        else:
            self.finish(True)

    # ------------------------------------------------------------------ asks
    def _permission(self, p: dict) -> None:
        """OpenCode asks a permission: what the mode allows is answered at once ("once"); anything else is asked on the
        request's card (it also waits in OpenCode's own TUI, ⌘T; answered either place)."""
        rid, sid = str(p.get("id") or ""), str(p.get("sessionID") or self.conv)
        action = str(p.get("action") or p.get("permission") or "")
        if not rid or rid in self._ask_ids:
            return
        edit = action in ("edit", "write", "patch", "apply_patch")
        if self.mode == "bypassPermissions" or (self.mode == "acceptEdits" and edit):
            self._later(self._reply, sid, rid, "once")
            return
        pats = "\n".join(str(x) for x in p.get("resources") or p.get("patterns") or [] if x)
        self._ask_ids[rid] = self.ask(
            {"kind": "edit" if edit else "permission", "title": f"Allow {action or 'this'}?", "detail": pats,
             "options": [{"id": "once", "label": "Allow once"}, {"id": "always", "label": "Always allow"},
                         {"id": "reject", "label": "Deny"}], "default": "", "text": False},
            lambda a: self._reply(sid, rid, a.get("option") if a.get("option") in ("once", "always", "reject") else "reject"),
            lambda: None, timeout=OPENCODE_ASK_S)

    def _reply(self, sid: str, rid: str, decision: str = "once") -> None:
        try:
            self._call("POST", f"/session/{sid}/permission/{rid}/reply", {"decision": decision})
        except (RuntimeError, OSError) as e:
            self.stderr_tail.append(f"OpenCode: answering a permission: {e}")

    def _form(self, form: dict) -> None:
        """OpenCode's question tool (a form): each field asked in turn on the card (its options, or a typed answer);
        the answers go back together."""
        fid, sid = str(form.get("id") or ""), str(form.get("sessionID") or self.conv)
        fields = [f for f in form.get("fields") or [] if isinstance(f, dict) and f.get("key")]
        if not fid or fid in self._ask_ids or not fields:
            return
        self._ask_ids[fid] = ""
        self._next_field(sid, fid, fields, {})

    def _next_field(self, sid: str, fid: str, fields: list[dict], got: dict[str, str]) -> None:
        if fid not in self._ask_ids:  # (answered in the TUI meanwhile)
            return
        if not fields:
            self._ask_ids.pop(fid, None)
            try:
                self._call("POST", f"/session/{sid}/form/{fid}/reply", {"answer": got})
            except (RuntimeError, OSError) as e:
                self.stderr_tail.append(f"OpenCode: answering a question: {e}")
            return
        f, rest = fields[0], fields[1:]
        opts = [{"id": str(k), "label": str(o.get("label") or o.get("value") or ""), "value": str(o.get("value") or o.get("label") or "")}
                for k, o in enumerate(f.get("options") or []) if isinstance(o, dict)]

        def answered(a: dict) -> None:
            val = str(a["text"]) if a.get("text") is not None else next((o["value"] for o in opts if o["id"] == a.get("option")), "")
            self._next_field(sid, fid, rest, {**got, str(f["key"]): val})
        self._ask_ids[fid] = self.ask(
            {"kind": "question", "title": str(f.get("description") or f.get("title") or "OpenCode asks"),
             "detail": "\n".join(f'{o.get("label")}: {o.get("description")}' for o in f.get("options") or []
                                 if isinstance(o, dict) and o.get("description")),
             "options": [{"id": o["id"], "label": o["label"]} for o in opts], "default": "",
             "text": f.get("custom", True) is not False},
            answered, lambda: None, timeout=OPENCODE_ASK_S)

    # ------------------------------------------------------------------ a restart of the server (hand-off)
    def can_hand_off(self) -> bool:
        """Only with the session open, no request waiting for it, and a running request taken by the server."""
        with self.lock:
            return super().can_hand_off() and self._open and self._queued is None and bool(self.base)

    def checkpoint(self) -> dict[str, Any]:
        return {**super().checkpoint(), "base": self.base, "password": self.password, "conv": self.conv,
                "commands": list(self.commands), "model_seen": self.model_seen, "terminal": list(self.terminal),
                "sent": self._sent, "busy_seen": self._busy_seen, "compact": self._compact, "error": self._error,
                "aborted": self._aborted, "turn_msg": self._turn_msg, "said": sorted(self._said),
                "names": dict(self._names), "started": sorted(self._started), "ended": sorted(self._ended),
                "thinking": sorted(self._thinking), "subs": dict(self._subs), "child_of": dict(self._child_of),
                "sub_last": dict(self._sub_last)}

    def restore(self, cp: dict[str, Any]) -> None:
        super().restore(cp)
        self.base, self.password, self.conv = str(cp.get("base") or ""), str(cp.get("password") or ""), str(cp.get("conv") or "")
        self.commands = [str(x) for x in cp.get("commands") or []]
        self.model_seen = str(cp.get("model_seen") or "")
        self.terminal = [str(x) for x in cp.get("terminal") or []]
        self._sent, self._busy_seen = bool(cp.get("sent")), bool(cp.get("busy_seen"))
        self._compact = bool(cp.get("compact"))
        self._error, self._aborted = str(cp.get("error") or ""), bool(cp.get("aborted"))
        self._turn_msg = str(cp.get("turn_msg") or "")
        self._said = {str(x) for x in cp.get("said") or []}
        self._names = {str(k): str(v) for k, v in (cp.get("names") or {}).items()}
        self._started, self._ended = {str(x) for x in cp.get("started") or []}, {str(x) for x in cp.get("ended") or []}
        self._thinking = {str(x) for x in cp.get("thinking") or []}
        self._subs = {str(k): str(v) for k, v in (cp.get("subs") or {}).items()}
        self._child_of = {str(k): str(v) for k, v in (cp.get("child_of") or {}).items()}
        self._sub_last = {str(k): str(v) for k, v in (cp.get("sub_last") or {}).items()}
        self._ask_ids = {}  # (what it asked is asked again: catching up reads its permissions)
        self._open = bool(self.base and self.conv)

    def attach(self, proc, checkpoint: dict[str, Any], busy: bool) -> None:
        super().attach(proc, checkpoint, busy)
        self._connected = threading.Event()
        threading.Thread(target=self._listen, args=(proc, self._connected, True), daemon=True,
                         name="opencode events").start()

    def _replay(self, sid: str, mine: bool, msgs: list[dict]) -> str:
        """A session's messages (oldest first) through the event handlers: each text and call shown once. Its last
        idle's outcome ("" when it has none after them)."""
        outcome = ""
        for m in msgs:
            kind = m.get("type")
            if kind == "assistant":
                outcome = ""
                mid = str(m.get("id") or "")
                for i, c in enumerate(m.get("content") or []):
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "text":
                        self._text(f"{mid}:{i}", str(c.get("text") or ""), mine, sid)
                    elif c.get("type") == "tool":
                        cid, st = str(c.get("id") or ""), c.get("state") or {}
                        self._names.setdefault(cid, str(c.get("name") or "tool"))
                        self._tool_start(cid, st.get("input") or {}, mine, sid)
                        if st.get("status") in ("completed", "error"):
                            self._tool_end(cid, st.get("status") == "error",
                                           {"error": st.get("error"), "metadata": st.get("metadata"), "content": st.get("content")}, mine, sid)
                if isinstance(m.get("error"), dict):
                    if m["error"].get("type") == "aborted":
                        self._aborted = self._aborted or mine
                    elif mine:
                        self._error = _error_text(m["error"])
            elif kind == "idle":
                outcome = str(m.get("outcome") or "")
                if mine and outcome == "failed" and m.get("error"):
                    self._error = _error_text(m["error"])
        return outcome

    def _catch_up(self) -> None:
        """What happened while nobody listened (a hand-off, a dropped stream): this request's content and its
        subagents' (each shown once), the asks still open, and its end if it ended meanwhile."""
        if not self.conv:
            return
        if self.busy and self._sent:
            msgs = list(reversed(self._call("GET", f"/session/{self.conv}/message") or []))  # (it lists newest first)
            start = next((i for i, m in enumerate(msgs) if m.get("id") == self._turn_msg), None)
            if start is None:  # (its message not seen yet: the turn is what follows the last request)
                start = max((i for i, m in enumerate(msgs) if m.get("type") == "user"), default=-1)
            outcome = self._replay(self.conv, True, msgs[start + 1:])
            for child in list(self._subs):
                try:
                    self._replay(child, False, list(reversed(self._call("GET", f"/session/{child}/message") or [])))
                except HTTPFail:
                    pass
            active = self._call("GET", "/session/active") or {}
            if self.conv not in active:  # it ran, and it is done
                if outcome == "interrupted":
                    self._aborted = True
                self._busy_seen = True
                self._idle(ended=True)
        for sid in [self.conv, *self._subs]:
            try:
                asks = self._call("GET", f"/session/{sid}/permission") or []
            except HTTPFail:
                continue
            for ask in asks:
                if isinstance(ask, dict):
                    self._permission(ask)

    # ------------------------------------------------------------------ history
    def history(self) -> list[HistoryCard]:
        conv = self.conv or self.linked()
        return cards(db_path(), conv) if conv else []


# ---------------------------------------------------------------------- OpenCode's store (read-only)
def _has(db: sqlite3.Connection, table: str) -> bool:
    return db.execute("select 1 from sqlite_master where type = 'table' and name = ?", (table,)).fetchone() is not None


def _note(text: str) -> dict:
    return {"id": "", "kind": "note", "name": "", "summary": text[:300], "text": text, "done": True, "error": False}


def _v2_rows(db: sqlite3.Connection, sid: str) -> tuple[list[tuple[str, str, int, dict]], dict[str, list[dict]]]:
    """2.x: a session's messages in order (id, type, created, data) and each one's parts (its content) in order."""
    msgs = [(mid, kind, t, json.loads(d)) for mid, kind, t, d in
            db.execute("select id, type, time_created, data from session_message where session_id = ? order by seq", (sid,))]
    parts: dict[str, list[dict]] = {}
    for mid, d in db.execute("select message_id, data from session_part where session_id = ? order by message_id, ordinal", (sid,)):
        parts.setdefault(mid, []).append(json.loads(d))
    return msgs, parts


def _v2_content(info: dict, parts: list[dict]) -> list[dict]:
    """An assistant message's content: its parts, else what its data holds."""
    return parts or [c for c in info.get("content") or [] if isinstance(c, dict)]


def _v2_step(db: sqlite3.Connection, c: dict, depth: int) -> dict:
    st = c.get("state") or {}
    step = {"id": str(c.get("id") or ""), "kind": "tool", "name": _tool_name(c.get("name")), "summary": _summary(st),
            "done": True, "error": st.get("status") == "error"}
    if c.get("name") in SUBAGENT:
        inp = st.get("input") or {}
        child = _task_session(st)
        sub = _v2_sub_steps(db, child, depth + 1)
        said = [x["text"] for x in sub if x["kind"] == "note"]
        step.update(agent=str(inp.get("agent") or inp.get("subagent_type") or "general"), sub=sub,
                    result=_error_text(st.get("error")) if step["error"] else (said[-1] if said else ""))
        if str(inp.get("description") or "").strip():
            step["summary"] = str(inp["description"]).strip()[:200]
    return step


def _v2_sub_steps(db: sqlite3.Connection, sid: str, depth: int = 0) -> list[dict]:
    """A subagent's steps and words (its own subagents' steps flattened into them)."""
    out: list[dict] = []
    if not sid or depth > 3:
        return out
    msgs, parts = _v2_rows(db, sid)
    for mid, kind, _t, info in msgs:
        if kind != "assistant":
            continue
        for c in _v2_content(info, parts.get(mid, [])):
            if c.get("type") == "text" and str(c.get("text") or "").strip():
                out.append(_note(c["text"].strip()))
            elif c.get("type") == "tool":
                step = _v2_step(db, c, depth)
                sub = step.pop("sub", None)
                for k in ("agent", "result"):
                    step.pop(k, None)
                out.append(step)
                out += sub or []
    return out


def _v2_cards(db: sqlite3.Connection, sid: str) -> list[HistoryCard] | None:
    """2.x: a session's requests as cards; None: the session is not in the 2.x tables."""
    msgs, parts = _v2_rows(db, sid)
    if not msgs:
        return None
    out: list[HistoryCard] = []
    cur: HistoryCard | None = None
    texts: list[str] = []
    for mid, kind, created, info in msgs:
        if kind == "user":
            text = strip_orbit_line(str(info.get("text") or ""))
            if not text.strip():
                continue
            if cur is not None:
                cur.answer = "\n\n".join(texts)
            cur, texts = HistoryCard(text=text, time=created / 1000), []
            out.append(cur)
            continue
        if cur is None:
            continue
        if kind == "compaction":
            cur.compactions += 1
        elif kind == "idle":
            cur.finished = created / 1000
            cur.state = {"failed": "error", "interrupted": "cancelled"}.get(str(info.get("outcome") or ""), cur.state)
        elif kind == "assistant":
            t = info.get("time") or {}
            cur.finished = (t.get("completed") or created) / 1000
            for c in _v2_content(info, parts.get(mid, [])):
                if c.get("type") == "text" and str(c.get("text") or "").strip():
                    texts.append(c["text"].strip())
                elif c.get("type") == "tool":
                    cur.steps += [_note(x) for x in texts]  # text before a tool call is narration
                    texts = []
                    cur.steps.append(_v2_step(db, c, 0))
    if cur is not None:
        cur.answer = "\n\n".join(texts)
    return out


def cards(path: str, sid: str) -> list[HistoryCard]:
    """A session's requests as cards, from OpenCode's store (2.x, else 1.x's tables)."""
    if not os.path.isfile(path):
        return []
    try:
        db = _ro(path)
        try:
            if _has(db, "session_message"):
                got = _v2_cards(db, sid)
                if got is not None:
                    return got
            return _v1_cards(db, sid) if _has(db, "message") else []
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        return []


def conversations(limit: int, skip: set[str] | None = None) -> list[dict[str, Any]]:
    """OpenCode's sessions to resume (⌘P → Other sessions), newest first: top-level ones (not a subagent's), not
    archived, with a request."""
    path = db_path()
    if not os.path.isfile(path):
        return []
    skip = skip or set()
    out: list[dict[str, Any]] = []
    try:
        db = _ro(path)
        try:
            if not _has(db, "session_v2"):
                return _v1_conversations(db, limit, skip)
            rows = db.execute("select id, directory, title, time_updated from session_v2 where parent_id is null and "
                              "time_archived is null order by time_updated desc limit ?", (limit + len(skip),)).fetchall()
            for sid, cwd, title, updated in rows:
                if sid in skip:
                    continue
                first = ""
                for (d,) in db.execute("select data from session_message where session_id = ? and type = 'user' "
                                       "order by seq limit 4", (sid,)):
                    first = strip_orbit_line(str(json.loads(d).get("text") or "")).strip()
                    if first:
                        break
                if not first:
                    continue
                out.append({"harness": "opencode", "id": sid, "cwd": cwd, "first": first[:300], "name": "",
                            "title": str(title or "")[:200], "time": (updated or 0) / 1000, "live": None})
                if len(out) >= limit:
                    break
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        return out
    return out


# ---------------------------------------------------------------------- 1.x's store (sessions not migrated)
def _rows(db: sqlite3.Connection, sid: str) -> tuple[list[tuple[str, int, dict]], dict[str, list[dict]]]:
    msgs = [(mid, t, json.loads(d)) for mid, t, d in
            db.execute("select id, time_created, data from message where session_id = ? order by time_created, id", (sid,))]
    parts: dict[str, list[dict]] = {}
    for pid, mid, d in db.execute("select id, message_id, data from part where session_id = ? order by id", (sid,)):
        parts.setdefault(mid, []).append({**json.loads(d), "id": pid})  # (the ids are columns, not in the data)
    return msgs, parts


def _sub_steps(db: sqlite3.Connection, sid: str, depth: int = 0) -> list[dict]:
    """A 1.x subagent's steps and words (its own subagents' steps flattened into them)."""
    out: list[dict] = []
    if not sid or depth > 3:
        return out
    msgs, parts = _rows(db, sid)
    for mid, _t, info in msgs:
        if info.get("role") != "assistant":
            continue
        for p in parts.get(mid, []):
            if p.get("type") == "text" and str(p.get("text") or "").strip() and not p.get("synthetic"):
                out.append(_note(p["text"].strip()))
            elif p.get("type") == "tool":
                st = p.get("state") or {}
                out.append({"id": str(p.get("id") or ""), "kind": "tool", "name": _tool_name(p.get("tool")),
                            "summary": _summary(st), "done": True, "error": st.get("status") == "error"})
                if p.get("tool") == "task":
                    out += _sub_steps(db, _task_session(st), depth + 1)
    return out


def _v1_cards(db: sqlite3.Connection, sid: str) -> list[HistoryCard]:
    msgs, parts = _rows(db, sid)
    out: list[HistoryCard] = []
    cur: HistoryCard | None = None
    texts: list[str] = []
    for mid, created, info in msgs:
        ps = parts.get(mid, [])
        if info.get("role") == "user":
            if any(p.get("type") == "compaction" for p in ps):
                if cur is not None:
                    cur.compactions += 1
                continue
            text = strip_orbit_line("\n".join(str(p.get("text") or "") for p in ps if p.get("type") == "text"
                                              and not p.get("synthetic") and not p.get("ignored")))
            if not text.strip():
                continue
            if cur is not None:
                cur.answer = "\n\n".join(texts)
            cur, texts = HistoryCard(text=text, time=created / 1000), []
            out.append(cur)
            continue
        if cur is None or info.get("summary"):  # (a compaction's summary is not an answer)
            continue
        t = info.get("time") or {}
        cur.finished = (t.get("completed") or created) / 1000
        err = info.get("error")
        if isinstance(err, dict):
            cur.state = "cancelled" if err.get("name") == ABORTED else "error"
        for p in ps:
            if p.get("type") == "text" and str(p.get("text") or "").strip() and not p.get("synthetic"):
                texts.append(p["text"].strip())
            elif p.get("type") == "tool":
                cur.steps += [_note(x) for x in texts]  # text before a tool call is narration
                texts = []
                st = p.get("state") or {}
                step = {"id": str(p.get("id") or ""), "kind": "tool", "name": _tool_name(p.get("tool")),
                        "summary": _summary(st), "done": True, "error": st.get("status") == "error"}
                if p.get("tool") == "task":
                    step.update(agent=str((st.get("input") or {}).get("subagent_type") or "general"),
                                sub=_sub_steps(db, _task_session(st)), result=_task_result(st))
                cur.steps.append(step)
    if cur is not None:
        cur.answer = "\n\n".join(texts)
    return out


def _v1_conversations(db: sqlite3.Connection, limit: int, skip: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    q = "select id, directory, title, time_updated from session where parent_id is null{} order by time_updated desc limit ?"
    try:
        rows = db.execute(q.format(" and time_archived is null"), (limit + len(skip),)).fetchall()
    except sqlite3.OperationalError:  # (an older store: nothing archived)
        rows = db.execute(q.format(""), (limit + len(skip),)).fetchall()
    for sid, cwd, title, updated in rows:
        if sid in skip:
            continue
        first = ""
        for (d,) in db.execute("select p.data from part p join message m on m.id = p.message_id where "
                               "m.session_id = ? and json_extract(m.data, '$.role') = 'user' "
                               "order by m.time_created, p.id limit 8", (sid,)):
            p = json.loads(d)
            if p.get("type") == "text" and not p.get("synthetic") and str(p.get("text") or "").strip():
                first = strip_orbit_line(p["text"]).strip()
                break
        if not first:
            continue
        out.append({"harness": "opencode", "id": sid, "cwd": cwd, "first": first[:300], "name": "",
                    "title": str(title or "")[:200], "time": (updated or 0) / 1000, "live": None})
        if len(out) >= limit:
            break
    return out
