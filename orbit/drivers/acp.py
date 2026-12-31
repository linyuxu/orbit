"""ACP harnesses: any agent that speaks the Agent Client Protocol (JSON-RPC 2.0 on stdio, as Zed drives them), one
harness per configured entry (Req #72). Gemini CLI (`gemini --experimental-acp`), Claude Code and Codex through their
ACP adapters, and any `<cli> acp` come in this way with Orbit's cards, steps, Stop, asks and restarts.

Entries are a JSON list in ~/.orbit/acp-agents.json ($ORBIT_ACP_AGENTS: another file), read again when it changes:

    [{"id": "gemini", "label": "Gemini", "command": ["gemini", "--experimental-acp"], "model_flag": "--model",
      "models": ["gemini-2.5-pro"], "modes": {"plan": "plan", "acceptEdits": "auto_edit", "bypassPermissions": "yolo"}}]

id names the harness (a built-in's id is refused); modes maps Orbit's modes to the agent's mode ids (session/set_mode).
Known ACP agents come without an entry when their program is installed (PRESETS: Grok, `grok agent stdio`, signed in
once with `grok login`); an entry of the same id replaces the preset.

The protocol, on the shared engine (process.py), one long-lived process per session:
- start: `initialize` (protocolVersion 1, no fs or terminal offered), then `session/load` for the linked conversation
  (when the agent can load; its replayed updates are not a turn) or `session/new {cwd, mcpServers: []}` (linked),
  then `session/set_mode` when Orbit's mode maps to one of the agent's;
- a request: `session/prompt`; its response's stopReason ends it;
- `session/update`: agent_message_chunk → delta (a block said before a tool call or at the end), agent_thought_chunk
  → thinking, tool_call / tool_call_update → tool steps, plan → activity, usage_update {used, size} → usage, window;
- context and window, where the agent says them outside the protocol (Grok, checked with grok 1.0.122): each model
  call's usage in `_x.ai/session_notification` response_completed (the context: its input, cache read and cache
  creation tokens), the window in the models list (initialize's `_meta.modelState`, session/new's `models`): the
  current model's `_meta.totalContextTokens`;
- Stop: `session/cancel` (a permission waiting is answered cancelled);
- `session/request_permission`: what the mode allows is answered at once (bypassPermissions: allowed; acceptEdits:
  file edits), the rest waits on the request's card (Driver.ask, the agent's own options as the buttons); a timeout or
  the process gone rejects it.
ACP has no history call: the driver keeps each finished request in <state>/acp/<session>.jsonl, the cards shown after a
restart of the server.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

from orbit.drivers.base import Driver, DriverEvent, HistoryCard, strip_orbit_line, tool_summary
from orbit.drivers.process import ProcessDriver

PROTOCOL = 1
OPEN_WAIT = 60.0  # seconds the agent has to answer initialize and open its session
ORBIT_MODES = ("default", "acceptEdits", "plan", "bypassPermissions")
ALLOW, REJECT = ("allow_once", "allow_always"), ("reject_once", "reject_always")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


# ACP's tool kinds, named as the other harnesses' steps are (their icons, their summaries): used when the agent's own
# title is a bare tool id (Grok: read_file, run_terminal_command), not a sentence of its own (Gemini's).
KIND_NAMES = {"read": "Read", "edit": "Edit", "delete": "Delete", "move": "Move", "search": "Grep", "execute": "Bash",
              "fetch": "WebFetch", "think": "Think"}
_BARE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")


def _tool_name(u: dict) -> str:
    title, kind = str(u.get("title") or ""), str(u.get("kind") or "")
    if kind in KIND_NAMES and (not title or _BARE.fullmatch(title)):
        return KIND_NAMES[kind]
    return title or kind or "tool"


# ACP agents offered without an entry when their program is on PATH ("detect"); an entry with the same id wins.
# Grok: its --model goes before `stdio` (Orbit puts the model flag last), hence the sh.
PRESETS = [{"id": "grok", "label": "Grok", "detect": "grok", "command": ["sh", "-c", 'exec grok agent "$@" stdio', "grok"],
            "model_flag": "--model", "models": ["grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5"]}]


def config_path() -> Path:
    v = os.environ.get("ORBIT_ACP_AGENTS", "").strip()
    if v:
        return Path(v).expanduser()
    from orbit.home import home
    return home() / "acp-agents.json"


def entries(builtin: set[str] = frozenset()) -> list[dict]:
    """The configured agents, each checked: [{id, label, command, model_flag, models, modes}] (a bad one skipped, said)."""
    p = config_path()
    try:
        raw = json.loads(p.read_text())
    except FileNotFoundError:
        raw = []
    except (OSError, ValueError) as e:
        print(f"orbit: {p}: {e}", file=sys.stderr, flush=True)
        return []
    raw = raw.get("agents", []) if isinstance(raw, dict) else raw
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        hid, cmd = str(e.get("id") or ""), e.get("command")
        if isinstance(cmd, str):
            import shlex
            cmd = shlex.split(cmd)
        why = ("an id of lower-case letters, digits, - and _" if not _ID.fullmatch(hid) else
               f"{hid!r} is a built-in harness" if hid in builtin else f"{hid!r} twice" if hid in seen else
               "a command (a list: the program and its arguments)" if not (isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)) else "")
        if why:
            print(f"orbit: {p}: an ACP agent skipped: it needs {why}", file=sys.stderr, flush=True)
            continue
        seen.add(hid)
        modes = {k: str(v) for k, v in (e.get("modes") or {}).items() if k in ORBIT_MODES and v} if isinstance(e.get("modes"), dict) else {}
        models = [m if isinstance(m, dict) else {"value": str(m), "label": str(m)} for m in e.get("models") or []
                  if isinstance(m, (str, dict))]
        out.append({"id": hid, "label": str(e.get("label") or hid), "command": list(cmd),
                    "model_flag": str(e.get("model_flag") or ""), "models": models, "modes": modes})
    import shutil
    for pre in PRESETS:
        if pre["id"] not in seen and pre["id"] not in builtin and shutil.which(pre["detect"]):
            out.append({"id": pre["id"], "label": pre["label"], "command": list(pre["command"]), "model_flag": pre["model_flag"],
                        "models": [{"value": m, "label": m} for m in pre["models"]], "modes": {}})
    return out


_REG: dict[str, Any] = {"key": None, "ids": set()}
_REG_LOCK = threading.Lock()


def register(drivers: dict[str, type[Driver]]) -> None:
    """Put the configured agents in drivers (the Desk's harnesses), again when the file changed (or another is set)."""
    p = config_path()
    try:
        key = (str(p), p.stat().st_mtime_ns)
    except OSError:
        key = (str(p), None)
    with _REG_LOCK:
        if key == _REG["key"]:
            return
        for k in _REG["ids"]:
            drivers.pop(k, None)
        builtin = set(drivers)
        ids = set()
        for e in entries(builtin):
            drivers[e["id"]] = harness_class(e)
            ids.add(e["id"])
        _REG.update(key=key, ids=ids)


def harness_class(entry: dict) -> type["AcpDriver"]:
    modes = tuple(m for m in ORBIT_MODES if m != "plan" or "plan" in entry["modes"])  # (plan only when the agent has one)
    return type(f"AcpDriver_{entry['id']}", (AcpDriver,), {"harness": entry["id"], "label": entry["label"],
                                                          "entry": entry, "modes": modes})


class AcpDriver(ProcessDriver):
    entry: dict = {"command": [], "model_flag": "", "models": [], "modes": {}}
    native_fork = False  # ACP cannot fork: a fork's first request carries the conversation over (Desk)
    agent_hint = ""

    def __init__(self, **kw):
        super().__init__(**kw)
        self._rid = 0
        self._calls: dict[int, str] = {}
        self._sid = ""  # the agent's session, once open
        self._queued: str | None = None  # a request written before the session opened
        self._loading = False  # session/load replays the conversation: not a turn
        self._prompt: int | None = None  # the running session/prompt's id
        self._block: list[str] = []  # the message being written since the last tool call
        self._thinking = False
        self._perms: dict[Any, str] = {}  # a permission request's id → its ask
        self._model_id = ""  # the agent's current model, when its models list says
        self._window = 0  # its context window, when the agent says (a window event when it changes)
        self._card: dict | None = None  # the request as kept for history (text, time, steps)

    @classmethod
    def models(cls) -> list[dict[str, str]]:
        return list(cls.entry.get("models") or [])

    @classmethod
    def usage(cls):
        """Grok's, when it is the Grok preset (services/usage.py grok_usage); other ACP agents report nothing."""
        if cls.entry.get("id") != "grok":
            return None
        from orbit.services.usage import grok_usage
        return grok_usage()

    # ------------------------------------------------------------------ process
    def program(self) -> list[str]:
        return list(self.entry["command"])

    def command(self) -> list[str]:
        cmd = self.program()
        if self.model and self.entry.get("model_flag"):
            cmd += [self.entry["model_flag"], self.model]
        return cmd

    def _line(self, msg: dict) -> str:
        return json.dumps({"jsonrpc": "2.0", **msg}, ensure_ascii=False)

    def _rpc(self, method: str, params: dict) -> str:
        with self.lock:
            self._rid += 1
            self._calls[self._rid] = method
            return self._line({"id": self._rid, "method": method, "params": params})

    def _put(self, line: str) -> None:
        p = self.proc
        if p is None:
            return
        try:
            self._write(p, line)
        except RuntimeError:
            pass  # its reader reports how the process ended

    def spawned(self, proc) -> None:
        with self.lock:
            self._calls, self._sid, self._loading, self._prompt, self._perms = {}, "", False, None, {}
        self._put(self._rpc("initialize", {"protocolVersion": PROTOCOL, "clientInfo": {"name": "orbit", "title": "Orbit", "version": "1"},
                                           "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}))
        t = threading.Timer(OPEN_WAIT, self._open_late, args=(proc,))
        t.daemon = True
        t.start()

    def _open_late(self, proc) -> None:
        if proc is self.proc and not self._sid and proc.poll() is None and not self.closing:
            self._fail(f"{self.label} did not open its session in {OPEN_WAIT:g} s")

    def _fail(self, why: str) -> None:
        """The session could not open: the request fails, the session is not ready (the next request starts a new
        driver), and this process goes."""
        self.stderr_tail.append(why)
        with self.lock:
            self.failed, self._queued, p = True, None, self.proc
        self.finish(False, "", error=why)
        self.emit(DriverEvent("state", {"state": "not ready", "error": why}))
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass

    # ------------------------------------------------------------------ requests
    def send(self, text: str) -> None:
        self._card = {"text": strip_orbit_line(text), "time": time.time(), "steps": []}
        try:
            super().send(text)
        except RuntimeError:
            self._card = None
            raise

    def begin(self) -> None:
        self._block, self._thinking = [], False

    def _prompt_line(self, text: str) -> str:
        line = self._rpc("session/prompt", {"sessionId": self._sid, "prompt": [{"type": "text", "text": text}]})
        self._prompt = json.loads(line)["id"]
        return line

    def request_line(self, text: str) -> str:
        with self.lock:
            if not self._sid:  # still opening: sent once it is open
                self._queued = text
                return ""
            return self._prompt_line(text)

    def interrupt_line(self) -> str | None:
        with self.lock:
            if self._queued is not None:  # not sent yet: dropped
                self._queued = None
                threading.Thread(target=self.finish, args=(False, ""), kwargs={"cancelled": True}, daemon=True).start()
                return ""
            sid = self._sid
        waiting = list(self._perms.values())  # (the protocol: a permission waiting is answered cancelled; outside the lock)
        if waiting:
            threading.Thread(target=lambda: [self._ask_timeout(a, "stopped") for a in waiting], daemon=True).start()
        return self._line({"method": "session/cancel", "params": {"sessionId": sid}}) if sid else ""

    def apply_settings(self, model: str | None = None, effort: str | None = None, mode: str | None = None) -> bool:
        if (model is not None and model != self.model) or (effort is not None and effort != self.effort):
            return False  # (the model is the command's: a new process)
        if mode is not None and mode != self.mode:
            want, had = self.entry["modes"].get(mode), self.entry["modes"].get(self.mode)
            if want is None and had is not None:
                return False  # (the agent's own mode cannot be set back to "none")
            self.mode = mode
            if want and self._sid:
                self._put(self._rpc("session/set_mode", {"sessionId": self._sid, "modeId": want}))
        return True

    # ------------------------------------------------------------------ the stream
    def handle(self, msg: dict) -> None:
        if "method" in msg and "id" in msg:
            self._request(msg)
        elif "id" in msg:
            self._response(msg)
        elif msg.get("method") == "session/update":
            self._update(msg.get("params") or {})
        elif msg.get("method") == "_x.ai/session_notification":  # (Grok's own: each model call's usage)
            p = msg.get("params") or {}
            u = p.get("update") or {}
            if u.get("sessionUpdate") == "response_completed" and not self._loading \
                    and not (self._sid and p.get("sessionId") not in (None, self._sid)):
                us = u.get("usage") or {}
                self._context(sum(int(us.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")))

    def _context(self, used: int, size: int = 0) -> None:
        """The context the last model call read (and the window, when said with it)."""
        if size > 0 and size != self._window:
            self._window = size
            self.emit(DriverEvent("window", {"window": size}))
        if used > 0:
            self.emit(DriverEvent("usage", {"context": used, "model": self._model_id or self.model}))

    def _models(self, res: Any) -> None:
        """The current model and its window, from the agent's models list (initialize's _meta.modelState, session/new's
        or session/load's models), when it gives them."""
        if not isinstance(res, dict):
            return
        ms = res.get("models") or (res.get("_meta") or {}).get("modelState")
        if not isinstance(ms, dict):
            return
        cur = str(ms.get("currentModelId") or "")
        self._model_id = cur or self._model_id
        m = next((x for x in ms.get("availableModels") or [] if isinstance(x, dict) and x.get("modelId") == cur), {})
        win = (m.get("_meta") or {}).get("totalContextTokens")
        if isinstance(win, int) and win > 0:
            self._context(0, win)

    def _response(self, msg: dict) -> None:
        with self.lock:
            method = self._calls.pop(msg["id"], "") if isinstance(msg.get("id"), int) else ""
        res, err = msg.get("result"), msg.get("error")
        why = str((err or {}).get("message") or err) if err is not None else ""
        if method in ("initialize", "session/new", "session/load") and err is None:
            self._models(res)
        if method == "initialize":
            if err is not None:
                return self._fail(f"{self.label} refused initialize: {why}")
            caps = (res or {}).get("agentCapabilities") or {}
            own = self.linked()
            if own and caps.get("loadSession"):
                self._loading = True
                self._put(self._rpc("session/load", {"sessionId": own, "cwd": self.cwd, "mcpServers": []}))
            else:
                self._put(self._rpc("session/new", {"cwd": self.cwd, "mcpServers": []}))
        elif method == "session/load":
            self._loading = False
            if err is not None:  # (its conversation is gone: a new one)
                self.stderr_tail.append(f"orbit: session/load: {why}")
                self._put(self._rpc("session/new", {"cwd": self.cwd, "mcpServers": []}))
            else:
                self._opened(self.linked())
        elif method == "session/new":
            sid = str((res or {}).get("sessionId") or "")
            if err is not None or not sid:
                return self._fail(f"{self.label} could not open a session: {why or 'no sessionId'}")
            self.link(sid)
            self._opened(sid)
        elif method == "session/prompt":
            with self.lock:
                self._prompt = None
            self._flush()
            reason = str((res or {}).get("stopReason") or "")
            if err is not None:
                self.finish(False, cancelled=True) if self.stopping else self.finish(False, error=why or "error")
            elif reason == "cancelled" or self.stopping:
                self.finish(False, cancelled=True)
            elif reason in ("end_turn", ""):
                self.finish(True)
            else:  # max_tokens, max_turn_requests, refusal
                self.finish(False, error=f"{self.label} stopped: {reason.replace('_', ' ')}")
        elif err is not None:
            self.stderr_tail.append(f"orbit: {method}: {why}")

    def _opened(self, sid: str) -> None:
        mode = self.entry["modes"].get(self.mode)
        with self.lock:
            self._sid = sid
            if mode:
                self._put(self._rpc("session/set_mode", {"sessionId": sid, "modeId": mode}))
            text, self._queued = self._queued, None
            if text is not None and self.busy and not self.stopping:
                self._put(self._prompt_line(text))
        if self.model:
            self.emit(DriverEvent("info", {"model": self.model}))

    def _update(self, p: dict) -> None:
        if self._loading or (self._sid and p.get("sessionId") not in (None, self._sid)):
            return
        u = p.get("update") or {}
        kind = u.get("sessionUpdate")
        content = u.get("content") if isinstance(u.get("content"), dict) else {}
        if kind == "agent_message_chunk" and content.get("type") == "text" and content.get("text"):
            self._thinking = False
            self._block.append(content["text"])
            self.emit(DriverEvent("delta", {"text": content["text"]}))
        elif kind == "agent_thought_chunk" and content.get("type") == "text" and content.get("text"):
            if not self._thinking:
                self._thinking = True
                self.emit(DriverEvent("thinking", {"text": "", "start": True}))
            self.emit(DriverEvent("thinking", {"text": content["text"]}))
        elif kind == "tool_call":
            self._tool_start(u)
            if u.get("status") in ("completed", "failed"):
                self._tool_end(u)
        elif kind == "tool_call_update":
            if u.get("kind"):  # (Grok says the call's kind only here, after its tool_call: its step named by it now)
                self._tool_kind(u)
            if u.get("status") in ("completed", "failed"):
                self._tool_end(u)
        elif kind == "usage_update":  # (ACP's own, where the agent sends it: used and size in tokens)
            self._context(int(u.get("used") or 0), int(u.get("size") or 0))
        elif kind == "plan":
            todo = next((e for e in u.get("entries") or [] if isinstance(e, dict) and e.get("status") != "completed"), None)
            if todo and todo.get("content"):
                self.emit(DriverEvent("activity", {"detail": str(todo["content"])[:200]}))

    def _flush(self) -> None:
        """The message written so far, as a whole block (narration before a tool call, or the answer)."""
        text, self._block = "".join(self._block).strip(), []
        if text:
            self.said(text)
            if self._card is not None:
                self._card["steps"].append({"id": "", "kind": "note", "name": "", "summary": text[:300], "text": text,
                                            "done": True, "error": False})

    def _tool_start(self, u: dict) -> None:
        tid = str(u.get("toolCallId") or "")
        if self._card is not None and any(s["id"] == tid for s in self._card["steps"]):
            return
        self._flush()
        locs = [x.get("path") for x in u.get("locations") or [] if isinstance(x, dict) and x.get("path")]
        step = {"id": tid, "name": _tool_name(u),
                "summary": tool_summary(u.get("rawInput") or {}) or (locs[0] if locs else "")}
        self._thinking = False
        self.tool_started(step)
        if self._card is not None:
            self._card["steps"].append({**step, "kind": "tool", "done": False, "error": False})

    def _tool_kind(self, u: dict) -> None:
        tid = str(u.get("toolCallId") or "")
        for s in (self._card or {}).get("steps", []):
            if s["id"] == tid and s.get("kind") == "tool":
                name = _tool_name({"title": s["name"], "kind": u.get("kind")})
                if name != s["name"]:
                    s["name"] = name
                    self.emit(DriverEvent("tool_update", {"id": tid, "name": name}))
                return

    def _tool_end(self, u: dict) -> None:
        tid = str(u.get("toolCallId") or "")
        if self._card is not None and not any(s["id"] == tid for s in self._card["steps"]):
            self._tool_start(u)  # (an update for a call it never announced)
        err = u.get("status") == "failed"
        self.emit(DriverEvent("tool_end", {"id": tid, "error": err}))
        for s in (self._card or {}).get("steps", []):
            if s["id"] == tid:
                s["done"], s["error"] = True, err

    # ------------------------------------------------------------------ the agent asks
    def _request(self, msg: dict) -> None:
        rid, method, p = msg["id"], msg.get("method"), msg.get("params") or {}

        def answer(result=None, error=None):
            self._perms.pop(rid, None)
            self._put(self._line({"id": rid, **({"error": error} if error else {"result": result})}))
        if method != "session/request_permission":
            return answer(error={"code": -32601, "message": f"Orbit does not offer {method}"})
        tc = p.get("toolCall") or {}
        opts = [o for o in p.get("options") or [] if isinstance(o, dict) and o.get("optionId")]
        pick = lambda kinds: next((o["optionId"] for o in opts if o.get("kind") in kinds), None)
        chosen = lambda oid: answer({"outcome": {"outcome": "selected", "optionId": oid}})
        cancelled = lambda: answer({"outcome": {"outcome": "cancelled"}})
        allow, reject = pick(ALLOW[:1]) or pick(ALLOW), pick(REJECT[:1]) or pick(REJECT)
        if allow and (self.mode == "bypassPermissions" or (self.mode == "acceptEdits" and tc.get("kind") == "edit")):
            return chosen(allow)
        locs = [x.get("path") for x in tc.get("locations") or [] if isinstance(x, dict) and x.get("path")]
        detail = tool_summary(tc.get("rawInput") or {}) or "\n".join(locs)
        spec = {"kind": {"edit": "edit", "execute": "command"}.get(tc.get("kind"), "permission"),
                "title": str(tc.get("title") or "Allow this?"), "detail": detail[:1500], "text": False,
                "options": [{"id": o["optionId"], "label": str(o.get("name") or o["optionId"])} for o in opts],
                "default": reject or ""}
        self._perms[rid] = self.ask(spec, lambda a: chosen(a.get("option")) if a.get("option") in {o["optionId"] for o in opts} else cancelled(),
                                    lambda: cancelled() if self.stopping or not reject else chosen(reject))

    # ------------------------------------------------------------------ history: the requests it ran, kept
    def _hist_path(self, sid: str | None = None) -> Path | None:
        return Path(self.state_dir) / "acp" / f"{sid or self.session_id}.jsonl" if self.state_dir else None

    def finish(self, ok: bool, text: str | None = None, **kw) -> bool:
        card, was = self._card, self.busy
        answer = self.answer_so_far() if text is None else text
        done = super().finish(ok, text, **kw)
        if done and was and card is not None:
            self._card = None
            state = "completed" if ok else "cancelled" if kw.get("cancelled") else "error"
            self._keep({**card, "answer": answer, "finished": time.time(), "state": state})
        return done

    def _keep(self, card: dict) -> None:
        p = self._hist_path()
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a") as f:
                f.write(json.dumps(card, ensure_ascii=False) + "\n")
        except OSError as e:
            self.stderr_tail.append(f"orbit: could not keep the request: {e}")

    def _cards(self, sid: str | None = None) -> list[HistoryCard]:
        p = self._hist_path(sid)
        out = []
        try:
            lines = p.read_text().splitlines() if p else []
        except OSError:
            return []
        for ln in lines:
            try:
                c = json.loads(ln)
            except ValueError:
                continue
            out.append(HistoryCard(text=str(c.get("text") or ""), time=c.get("time"), steps=list(c.get("steps") or []),
                                   answer=str(c.get("answer") or ""), finished=c.get("finished"),
                                   state=str(c.get("state") or "completed")))
        return out

    def history(self) -> list[HistoryCard]:
        cards = self._cards()
        if self.fork_from:  # a fork shows its source's cards from before it
            first = cards[0].time if cards and cards[0].time else None
            cards = [c for c in self._cards(self.fork_from) if first is None or (c.time or 0) <= first] + cards
        return cards
