"""Claude Code driver: one long-lived `claude -p --input-format stream-json --output-format stream-json` per session
(on the shared engine, process.py: this file is the command line, the stream's events and the history).

The conversation lives in Claude Code's own store (`~/.claude/projects/<cwd>/<session id>.jsonl`); Orbit only keeps
the session id and re-reads that file for history. `--session-id` names a new conversation, `--resume` continues one.
"""

from __future__ import annotations

import glob
import json
import re
import os
import shlex
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from orbit import ROOT
from orbit.drivers.base import auto_title, DriverEvent, HistoryCard, strip_orbit_line
from orbit.drivers.process import ProcessDriver


# Prefixes of user-role text that Claude Code writes itself (slash commands, background notices): not requests.
_NOT_A_REQUEST = ("<local-command", "<command-", "Caveat:", "<task-notification", "<system-reminder")


def tool_summary(name: str, inp: dict[str, Any]) -> str:
    """One short line naming what a tool call works on."""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt", "notebook_path"):
        v = inp.get(key)
        if isinstance(v, str) and v.strip():
            line = v.strip().splitlines()[0]
            home = str(Path.home())
            if line.startswith(home):
                line = "~" + line[len(home):]
            return line[:200]
    return ""


CMD_MAX = 4000  # a Bash step's whole command, at most (a step's input is not kept: a Write's file would ride along)
AGENT_TOOLS = ("Agent", "Task")  # the tool that starts a subagent (its later name, and the earlier one)


def _step(b: dict) -> dict:
    """A tool call as a card step; a subagent's call also carries its type and, filled as it works, its steps."""
    name, inp = b.get("name", "tool"), b.get("input") or {}
    st = {"id": b.get("id", ""), "kind": "tool", "name": name, "summary": tool_summary(name, inp), "done": False, "error": False}
    if name in AGENT_TOOLS:
        st.update(agent=str(inp.get("subagent_type") or "general-purpose"), sub=[], result="")
    if name == "Bash" and isinstance(inp.get("command"), str) and inp["command"].strip():
        st["cmd"] = inp["command"].strip()[:CMD_MAX]  # (the whole command: summary is its first line, for one-line rows)
    if name == "Bash" and isinstance(inp.get("description"), str) and inp["description"].strip():
        st["desc"] = inp["description"].strip()[:200]  # (what it does, in words: a background command's row says it)
    return st


ASYNC_LAUNCH = "Async agent launched"  # an Agent call run in the background answers this at once


def _launched(tool_result: dict, extra: Any = None) -> bool:
    """A background Agent call's immediate answer (its report comes later, in a task notification)."""
    if isinstance(extra, dict) and extra.get("status") == "async_launched":
        return True
    return _result_text(tool_result.get("content")).lstrip().startswith(ASYNC_LAUNCH)


def _inline_report(tool_result: dict, extra: Any = None) -> str:
    """A message (SendMessage) that resumed a subagent and waited for it: its report came back in the call's own
    result (toolUseResult.inlineHandback), not later in a task notification. "" when it runs on in the background."""
    h = extra.get("inlineHandback") if isinstance(extra, dict) else None
    if isinstance(h, dict):
        said = "".join(str(x.get("text") or "") for x in (h.get("content") or []) if isinstance(x, dict))
        if said.strip():
            return said
    text = _result_text(tool_result.get("content"))
    return text if "final report follows" in text[:300] else ""


NOTE_RE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
OUTPUT_RE = re.compile(r"Output is being written to: (\S+?\.output)")


def _bg_task(tool_use_result: Any) -> str:
    """A Bash call that runs on in the background (asked so, or moved there when its time ran out): its task id."""
    return str(tool_use_result.get("backgroundTaskId") or "") if isinstance(tool_use_result, dict) else ""


def _notifications(obj: Any) -> list[dict]:
    """Task notifications anywhere in a message: {id (the Agent call), status, result}."""
    out: list[dict] = []
    def walk(v: Any) -> None:
        if isinstance(v, str):
            if "<task-notification>" in v:
                for body in NOTE_RE.findall(v):
                    tag = lambda k: (re.search(rf"<{k}>(.*?)</{k}>", body, re.S) or [None, ""])[1].strip()
                    if tag("tool-use-id"):
                        out.append({"id": tag("tool-use-id"), "status": tag("status"), "result": tag("result")})
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(obj)
    return out


def _tool_label(b: dict) -> list[str]:
    """A tool call as [name, what it does]: what a turn it wakes later is titled by (a Bash call's description, else
    the line its step shows)."""
    name, inp = b.get("name", "tool"), b.get("input") or {}
    desc = inp.get("description") if isinstance(inp.get("description"), str) else ""
    return [name, (desc.strip() or tool_summary(name, inp))[:200]]


_NOTE_SUMMARY = re.compile(r'\s*(Agent|Background command|Background task|Task|Command)\s+"(.+?)"', re.S)


def _woke(label: list[str] | None, status: str = "", summary: str = "") -> dict[str, str]:
    """What woke Claude Code for a turn of its own, from the task notification it got: {why, what}, e.g. "after a
    background agent finished", "Find the parser". label: the finished call's _tool_label when known; summary: the
    notification's own line ('Agent "Find the parser" completed'), when it is not the report itself."""
    name, what = (label or ["", ""])[:2]
    m = _NOTE_SUMMARY.match(summary or "")
    if name in AGENT_TOOLS or (not name and m and m.group(1) == "Agent"):
        kind = "agent"
    elif name == "Bash" or (not name and m and "ommand" in m.group(1)):
        kind = "command"
    else:
        kind = "task"
    done = {"failed": "failed", "error": "failed", "killed": "was stopped", "stopped": "was stopped"}.get(status, "finished")
    return {"why": f"after a background {kind} {done}", "what": (what or (m.group(2) if m else "")).strip()[:200]}


def _notice_turn(content: Any) -> dict[str, str] | None:
    """A user-role message that is a task notification (Claude Code begins a turn of its own with it): what woke it."""
    text = content if isinstance(content, str) else "\n".join(
        b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text") if isinstance(content, list) else ""
    if not text.lstrip().startswith("<task-notification"):
        return None
    body = (NOTE_RE.findall(text) or [""])[0]
    tag = lambda k: (re.search(rf"<{k}>(.*?)</{k}>", body, re.S) or [None, ""])[1].strip()
    return {"id": tag("tool-use-id"), "status": tag("status"), "summary": tag("summary")}


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _sub_steps(path: Path) -> list[dict]:
    """A subagent's own transcript (<session>/subagents/agent-*.jsonl) as steps: what it said, the tools it ran."""
    steps: list[dict] = []
    open_: dict[str, dict] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return steps
    for line in lines:
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = (d.get("message") or {}).get("content")
        if d.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") == "text" and b.get("text", "").strip():
                    steps.append({"id": "", "kind": "note", "name": "", "summary": b["text"][:300], "text": b["text"].strip(), "done": True, "error": False})
                elif b.get("type") == "tool_use":
                    st = _step(b); steps.append(st); open_[st["id"]] = st
        elif d.get("type") == "user" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in open_:
                    st = open_.pop(b["tool_use_id"]); st["done"], st["error"] = True, bool(b.get("is_error"))
    for st in steps:
        st["done"] = True
    return steps


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _user_text(content: Any) -> str | None:
    """The request text of a user-role message, or None if it is a tool result or a harness notice."""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        if not parts and any(isinstance(b, dict) and b.get("type") == "image" for b in content):
            parts = ["[image]"]
        text = "\n".join(parts)
    else:
        return None
    text = strip_orbit_line(text)  # what Orbit adds for the agent (the [orbit] line, a bot's memory); the user did not write it
    if not text.strip() or text.lstrip().startswith(_NOT_A_REQUEST):
        return None
    return text



PLUGIN = ROOT / "plugin"  # <repo>/plugin: .claude-plugin/plugin.json + skills/

class ClaudeDriver(ProcessDriver):
    harness = "claude"
    label = "Claude Code"

    efforts = ("low", "medium", "high", "xhigh", "max")
    steers = True  # a user message written mid-turn joins that turn (stream-json input): one result at the end
    identity = "orbit-id"  # the conversation is the Orbit session's id (--session-id)
    reattachable = True  # a restart of the server hands its process off (the Harness Server keeps it running)
    # auto: Claude Code's own classifier approves what is safe (--permission-mode auto); default passes no flag, so
    # the user's settings decide (their permissions.defaultMode)
    modes = ("default", "acceptEdits", "auto", "plan", "bypassPermissions")

    @classmethod
    def external_sessions(cls, limit, skip):
        from orbit.drivers import external
        return external.claude_sessions(limit, skip=skip)

    @classmethod
    def external_files(cls):
        from orbit.drivers import external
        return external.claude_files()

    @classmethod
    def external_row(cls, path):
        from orbit.drivers import external
        return external.claude_row(path)

    @classmethod
    def external_extra(cls):
        from orbit.drivers import external
        live = external.claude_live()
        return {k: {"live": v} for k, v in live.items()}

    @classmethod
    def usage(cls):
        from orbit.services.usage import claude_usage
        return claude_usage()

    @classmethod
    def skill_dirs(cls, folder):
        home = Path.home()
        return [(folder / ".claude" / "skills", "skills", "folder"), (folder / ".claude" / "commands", "commands", "folder"),
                (home / ".claude" / "skills", "skills", "user"), (home / ".claude" / "commands", "commands", "user")]

    # The models by full name; an alias (opus …) resolves to the newest, which Orbit learns from each start-up
    # (the init event names the model) and shows in the ⌘N dialog.
    KNOWN = [("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
             ("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-fable-5-2", "Claude Fable 5.2")]

    @classmethod
    def models(cls) -> list[dict[str, str]]:
        return [{"value": v, "label": f"{label} · {v}"} for v, label in cls.KNOWN]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.agent_calls: set[str] = set()  # this session's Agent tool calls (their results are subagents' reports)
        self.bg_calls: dict[str, str] = {}  # Bash calls running in the background: tool call id → its task id
        self.stops: dict[str, str] = {}  # TaskStop calls not answered yet: tool call id → the task it stops
        self.labels: dict[str, list[str]] = {}  # recent tool calls: [name, what] (a turn their end wakes is titled by it)
        self.first_call: dict[str, str] = {}  # background subagents: task id → the Agent call that started it
        self.resumed: dict[str, str] = {}  # a subagent resumed by a message: its Agent call → the call now showing it
        self.resume_calls: set[str] = set()  # the calls (SendMessage) that resumed a subagent
        self.compacting = False  # the CLI is compacting the conversation (system status "compacting")
        self.tools_open: set[str] = set()  # the turn's own tool calls running now (a steer may cut into one, not into the model)

    # ------------------------------------------------------------------ process
    def program(self) -> list[str]:
        return shlex.split(os.environ.get("ORBIT_CLAUDE_BIN", "claude"))

    def command(self) -> list[str]:
        cmd = self.program() + ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        if self.model:
            cmd += ["--model", self.model]
        if self.mode and self.mode != "default":
            cmd += ["--permission-mode", self.mode]
        if self.effort:
            cmd += ["--effort", self.effort]
        cmd += ["--include-partial-messages"]  # text and thinking as they are written (the card streams them)
        cmd += ["--permission-prompt-tool", "stdio"]  # what would prompt comes to Orbit (can_use_tool), asked on the card
        # Orbit's own skills (orbit:orbit-agents …) as a plugin, unless `orbit tools install` already put the skill in
        # ~/.claude/skills (then every Claude Code has it, and loading it twice would list it twice).
        if PLUGIN.is_dir() and not (Path.home() / ".claude" / "skills" / "orbit-agents").exists():
            cmd += ["--plugin-dir", str(PLUGIN)]
        if self.resume and self.transcript():
            cmd += ["--resume", self.session_id]
        elif self.fork_from and self.transcript(self.fork_from):
            cmd += ["--resume", self.fork_from, "--fork-session", "--session-id", self.session_id]
        else:
            cmd += ["--session-id", self.session_id]
        return cmd

    def spawned(self, proc) -> None:
        self.resume = True  # later processes continue this conversation

    def checkpoint(self) -> dict[str, Any]:
        return {**super().checkpoint(), "agent_calls": sorted(self.agent_calls), "labels": self.labels, "bg_calls": self.bg_calls}

    def restore(self, cp: dict[str, Any]) -> None:
        super().restore(cp)
        self.agent_calls = {str(x) for x in cp.get("agent_calls") or []}
        self.bg_calls = {str(k): str(v) for k, v in (cp.get("bg_calls") or {}).items()}
        self.labels = {str(k): [str(x) for x in v][:2] for k, v in (cp.get("labels") or {}).items() if isinstance(v, list)}

    def terminal_command(self) -> list[str] | None:
        return self.program() + ["--resume", self.session_id] if self.transcript() else None

    def _user(self, text: str, **more: Any) -> str:
        """A user message; its origin (who it is from: the user, or a peer session) when Orbit knows (msg_origin,
        set by the desk for the message about to go: Claude Code reads a human's words, and a peer's, as such)."""
        o = getattr(self, "msg_origin", None)
        return json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]},
                           **({"origin": o} if o else {}), **more})

    def request_line(self, text: str) -> str:
        return self._user(text)

    def steer_line(self, text: str) -> str:
        """Mid-turn: the message joins the running turn. While a tool runs, priority "now": a command in the foreground
        goes to the background and the turn reads the message at once. Otherwise "next": "now" aborts what the model
        is doing (its request, thinking for a minute; a compaction): the turn ends in error_during_execution, the card
        cancelled, and the CLI starts it again from the top (a duplicate card, the thinking lost). "next" joins the
        turn at its next step."""
        return self._user(text, priority="now" if self.tools_open and not self.compacting else "next")

    def interrupt_line(self) -> str:
        return json.dumps({"type": "control_request", "request_id": uuid.uuid4().hex, "request": {"subtype": "interrupt"}})

    # ------------------------------------------------------------------ stream
    # ------------------------------------------------------------------ what would prompt: asked on the card
    def _can_use_tool(self, msg: dict) -> None:
        """A tool the permission mode does not allow, or AskUserQuestion (--permission-prompt-tool stdio): asked of the
        user on the request's card (Driver.ask), the answer sent back as the SDK host's (control_response).
        No answer in time: denied, as print mode did before. (Probed against Claude Code 2.1.330, 2026-12-02.)"""
        rid, r = msg.get("request_id"), msg.get("request") or {}
        tool, inp = str(r.get("tool_name") or ""), dict(r.get("input") or {})

        def respond(res: dict) -> None:
            line = json.dumps({"type": "control_response", "response": {"subtype": "success", "request_id": rid, "response": res}})
            try:
                if self.proc is not None:
                    self._write(self.proc, line)
            except (RuntimeError, OSError) as e:
                self.stderr_tail.append(f"answering a permission prompt: {e}")
        deny = lambda why="The user gave no answer in time (Orbit).": respond({"behavior": "deny", "message": why})
        if tool == "AskUserQuestion":
            qs = [q for q in inp.get("questions") or [] if isinstance(q, dict) and q.get("question")]
            return self._ask_questions(qs, {}, inp, respond, deny)
        if tool == "Bash":
            detail = f"$ {inp.get('command', '')}"
        elif inp.get("file_path"):
            detail = str(inp["file_path"])
        else:
            detail = json.dumps(inp, ensure_ascii=False)[:1200]
        if r.get("description") and tool != "Bash":
            detail = f"{r['description']}\n{detail}"
        elif r.get("description"):
            detail += f"\n{r['description']}"
        session_rules = [dict(x, destination="session") for x in r.get("permission_suggestions") or []
                         if isinstance(x, dict) and x.get("type") in ("addRules", "addDirectories")]

        def answered(a: dict) -> None:
            o = a.get("option")
            if o == "allow":
                respond({"behavior": "allow", "updatedInput": inp})
            elif o == "session":
                respond({"behavior": "allow", "updatedInput": inp, "updatedPermissions": session_rules})
            else:
                deny("The user denied this.")
        self.ask({"kind": "command" if tool == "Bash" else "edit" if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") else "permission",
                  "title": f"Allow {r.get('display_name') or tool}?", "detail": detail, "default": "deny", "text": False,
                  "options": [{"id": "allow", "label": "Allow once"}]
                  + ([{"id": "session", "label": "Allow for this session"}] if session_rules else [])
                  + [{"id": "deny", "label": "Deny"}]},
                 answered, deny)

    def _ask_questions(self, qs: list[dict], got: dict, inp: dict, respond, deny) -> None:
        if not qs:
            return respond({"behavior": "allow", "updatedInput": {**inp, "answers": got}})
        q, rest = qs[0], qs[1:]
        opts = [{"id": str(k), "label": str(o.get("label") or "")} for k, o in enumerate(q.get("options") or []) if isinstance(o, dict)]

        def answered(a: dict) -> None:
            val = str(a["text"]) if a.get("text") is not None else next((o["label"] for o in opts if o["id"] == a.get("option")), "")
            self._ask_questions(rest, {**got, q["question"]: val}, inp, respond, deny)
        self.ask({"kind": "question", "title": str(q["question"]), "default": "", "text": True, "options": opts,
                  "detail": "\n".join(f'{o.get("label")}: {o.get("description")}' for o in q.get("options") or []
                                      if isinstance(o, dict) and o.get("description"))},
                 answered, lambda: deny("The user gave no answer in time (Orbit)."))

    def control(self, req: dict, timeout: float = 8) -> dict:
        """A control request to the running process and its answer (RuntimeError: refused, or no answer)."""
        p = self.proc
        if p is None or p.poll() is not None or getattr(self, "per_request", False):
            raise RuntimeError("no process")
        rid = uuid.uuid4().hex
        ev, slot = threading.Event(), {}
        self.ctl_waits = getattr(self, "ctl_waits", {})
        self.ctl_waits[rid] = (ev, slot)
        try:
            self._write(p, json.dumps({"type": "control_request", "request_id": rid, "request": req}))
            if not ev.wait(timeout):
                raise RuntimeError(f"{req.get('subtype')}: no answer")
        finally:
            self.ctl_waits.pop(rid, None)
        r = slot.get("r") or {}
        if r.get("subtype") != "success":
            raise RuntimeError(str(r.get("error") or f"{req.get('subtype')} refused"))
        return r.get("response") or {}

    def side_question(self, question: str) -> str:
        """Claude Code's side_question: answered from the conversation (the running turn too), not added to it."""
        r = self.control({"subtype": "side_question", "question": question}, timeout=180)
        return str(r.get("response") or "(no answer: ask it in the conversation)")

    def apply_settings(self, model: str | None = None, effort: str | None = None, mode: str | None = None) -> bool:
        """In place, with control requests (set_model, apply_flag_settings effortLevel, set_permission_mode): from
        the next step on, mid-turn too. Refused (bypass needs a process started allowing it): restart."""
        try:
            if model is not None:
                self.control({"subtype": "set_model", "model": model or "default"})
                self.model = model
            if effort is not None:
                self.control({"subtype": "apply_flag_settings", "settings": {"effortLevel": effort or None}})
                self.effort = effort
            if mode is not None:
                self.control({"subtype": "set_permission_mode", "mode": mode})
                self.mode = mode
        except RuntimeError:
            return False
        return True

    def handle(self, msg: dict) -> None:
        t, st = msg.get("type"), msg.get("subtype")
        if t == "control_response":  # (an answer to Orbit's own control request: control())
            r = msg.get("response") or {}
            w = getattr(self, "ctl_waits", {}).get(r.get("request_id"))
            if w:
                w[1]["r"] = r
                w[0].set()
            return
        if t == "control_request" and (msg.get("request") or {}).get("subtype") == "can_use_tool":
            return self._can_use_tool(msg)
        if t == "system" and st == "task_started" and msg.get("task_type") == "local_agent":
            return self._task_started(msg)
        if t == "system" and st == "task_notification":  # a background subagent finished: its status and report
            tid = str(msg.get("tool_use_id") or "")  # (Claude Code may begin a turn of its own on it: titled by it)
            self.woke = _woke(self.labels.get(tid), str(msg.get("status") or ""),
                              "" if msg.get("summary_is_report") else str(msg.get("summary") or ""))
            if tid in self.agent_calls:
                self.emit(DriverEvent("agent_done", {"id": msg["tool_use_id"], "status": str(msg.get("status") or ""),
                                                     "result": str(msg.get("summary") or "")}))
            elif tid in self.bg_calls:  # a background command ended
                self.bg_calls.pop(tid, None)
                self.emit(DriverEvent("bg_done", {"id": tid, "status": str(msg.get("status") or "")}))
            return
        if (self.agent_calls or self.bg_calls) and t != "assistant":  # the same as a <task-notification> text (older versions)
            for n in _notifications(msg):
                if n["id"] in self.agent_calls:
                    self.emit(DriverEvent("agent_done", n))
                elif n["id"] in self.bg_calls:
                    self.bg_calls.pop(n["id"], None)
                    self.emit(DriverEvent("bg_done", {"id": n["id"], "status": n["status"]}))
                self.woke = self.woke or _woke(self.labels.get(n["id"]), n["status"])
        if t == "stream_event":  # --include-partial-messages: deltas of the block being written
            if msg.get("parent_tool_use_id"):
                return  # a subagent's inner turn
            ev = msg.get("event") or {}
            if ev.get("type") == "content_block_delta":
                dl = ev.get("delta") or {}
                if dl.get("type") == "text_delta" and dl.get("text"):
                    self.emit(DriverEvent("delta", {"text": dl["text"]}))
                elif dl.get("type") == "thinking_delta" and dl.get("thinking"):
                    self.emit(DriverEvent("thinking", {"text": dl["thinking"]}))
            elif ev.get("type") == "content_block_start" and (ev.get("content_block") or {}).get("type") == "thinking":
                self.emit(DriverEvent("thinking", {"text": "", "start": True}))
            return
        if t == "assistant":
            m = msg.get("message") or {}
            parent = self._parent(msg.get("parent_tool_use_id"))
            if not parent:  # (the turn's own calls: running from now until their results)
                self.tools_open.update(str(b.get("id")) for b in m.get("content") or [] if b.get("type") == "tool_use")
            if parent:  # a subagent's turn: what it says and runs goes under its Agent step
                for b in m.get("content") or []:
                    if b.get("type") == "text" and b.get("text", "").strip():
                        self.emit(DriverEvent("sub_text", {"parent": parent, "text": b["text"]}))
                    elif b.get("type") == "tool_use":
                        self.emit(DriverEvent("sub_tool_start", {"parent": parent, **_step(b)}))
                return
            for b in m.get("content") or []:
                bt = b.get("type")
                if bt == "text" and b.get("text", "").strip():
                    self.said(b["text"])
                elif bt == "tool_use":
                    st = _step(b)
                    if "agent" in st:
                        self.agent_calls.add(st["id"])
                    if b.get("name") == "TaskStop":  # (stopping a background command: it ends when this answers)
                        inp = b.get("input") or {}
                        self.stops[st["id"]] = str(inp.get("task_id") or inp.get("shell_id") or "")
                    self.labels[st["id"]] = _tool_label(b)
                    if len(self.labels) > 300:  # (the newest are the ones a notification names)
                        self.labels.pop(next(iter(self.labels)))
                    self.tool_started(st)
            u = m.get("usage") or {}
            ctx = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                     "cache_creation_input_tokens"))
            if ctx:
                self.emit(DriverEvent("usage", {"context": ctx, "model": m.get("model", "")}))
        elif t == "user":
            content = (msg.get("message") or {}).get("content")
            parent = self._parent(msg.get("parent_tool_use_id"))
            if isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        tid = b.get("tool_use_id", "")
                        self.tools_open.discard(tid)
                        if parent:
                            self.emit(DriverEvent("sub_tool_end", {"parent": parent, "id": tid, "error": bool(b.get("is_error"))}))
                            continue
                        ev = {"id": tid, "error": bool(b.get("is_error"))}
                        task = _bg_task(msg.get("tool_use_result")) if tid not in self.agent_calls else ""
                        inline = _inline_report(b, msg.get("tool_use_result")) if tid in self.resume_calls else ""
                        if tid in self.agent_calls and not inline and (_launched(b, msg.get("tool_use_result")) or tid in self.resume_calls):
                            ev["background"] = True  # it runs on; its report comes in a task notification
                        elif tid in self.agent_calls:  # a subagent's report (a resumed one's, when it waited for it)
                            ev["result"] = (inline or _result_text(b.get("content")))[:20000]
                        elif task:  # a command running on in the background: it ends in a task notification
                            out = OUTPUT_RE.search(_result_text(b.get("content")))
                            ev.update(background=True, task=task, output=out.group(1) if out else "")
                            self.bg_calls[tid] = task
                        self.emit(DriverEvent("tool_end", ev))
                        stopped = self.stops.pop(tid, None)
                        if stopped and not b.get("is_error"):  # TaskStop answered: that command ended
                            for k, v in list(self.bg_calls.items()):
                                if v == stopped:
                                    self.bg_calls.pop(k)
                                    self.emit(DriverEvent("bg_done", {"id": k, "status": "killed"}))
        elif t == "system" and st == "status":
            if msg.get("status") == "requesting":  # (a model request: no tool of the turn's runs now)
                self.tools_open.clear()
            was, self.compacting = self.compacting, msg.get("status") == "compacting"
            if self.compacting != was:
                self.emit(DriverEvent("activity", {"detail": "Compacting the conversation" if self.compacting else ""}))
        elif t == "system" and st == "compact_boundary":
            self.compacting = False
            cm = msg.get("compact_metadata") or msg.get("compactMetadata") or {}
            post = cm.get("post_tokens") or cm.get("postTokens") if isinstance(cm, dict) else 0
            self.emit(DriverEvent("compaction", {"context": int(post)} if isinstance(post, int) and post > 0 else {}))
        elif t == "system" and st == "init":  # the model in use (an alias resolved) and the slash commands it takes
            term = set(msg.get("terminal_slash_commands") or [])
            cmds = [c for c in (msg.get("slash_commands") or []) if isinstance(c, str) and c not in term
                    and not c.startswith("__")]
            self.emit(DriverEvent("info", {"model": str(msg.get("model") or ""), "commands": cmds,
                                           "skills": [x for x in (msg.get("skills") or []) if isinstance(x, str)]}))
        elif t == "system" and st == "task_summary" and msg.get("detail"):
            self.emit(DriverEvent("activity", {"detail": str(msg["detail"])[:200]}))
        elif t == "result":
            self.compacting = False
            self.tools_open.clear()
            win = max((int(u.get("contextWindow") or 0) for u in (msg.get("modelUsage") or {}).values()
                       if isinstance(u, dict) and isinstance(u.get("contextWindow"), int)), default=0)
            if win:  # (the largest: the main model's, beside a small helper model's)
                self.emit(DriverEvent("window", {"window": win}))
            text = msg.get("result")
            if not isinstance(text, str) or not text:
                text = self.answer_so_far()
            cancelled = st == "error_during_execution" or msg.get("stop_reason") in ("interrupted", "cancelled")
            ok = not msg.get("is_error") and st == "success"
            self.finish(ok, text, cancelled=cancelled, error=text or st or "error",
                        paused=st == "error_max_turns")  # out of turns: Continue gives it more

    # ------------------------------------------------------------------ history
    def _task_started(self, msg: dict) -> None:
        """A subagent set to work. Started by an Agent call: noted (its task id). Started by another call, a message
        (SendMessage) to a subagent that had finished: it works again in the background, its report comes later in a
        task notification naming that call, so that call's step becomes the subagent's (shown at work, counted as
        running). What it says and runs still names its first Agent call (parent_tool_use_id): passed to the new one."""
        tid, task = str(msg.get("tool_use_id") or ""), str(msg.get("task_id") or "")
        if not tid or not task:
            return
        if tid in self.agent_calls:
            self.first_call.setdefault(task, tid)
            return
        first = self.first_call.get(task) or self._first_call_on_disk(task)
        if first:
            self.first_call[task] = first
            self.resumed[first] = tid
        self.agent_calls.add(tid)
        self.resume_calls.add(tid)
        self.labels[tid] = ["Agent", str(msg.get("description") or "")]
        self.emit(DriverEvent("agent_resumed", {"id": tid, "agent": str(msg.get("subagent_type") or "general-purpose"),
                                                "summary": str(msg.get("description") or "")[:200]}))

    def _first_call_on_disk(self, task: str) -> str:
        """The Agent call that started a subagent, from its .meta.json beside the transcript (one started before this
        process: Orbit restarted since)."""
        path = self.transcript()
        if not path:
            return ""
        try:
            m = json.loads((Path(path).with_suffix("") / "subagents" / f"agent-{task}.meta.json").read_text())
        except (OSError, ValueError):
            return ""
        return str(m.get("toolUseId") or "")

    def _parent(self, parent: str | None) -> str | None:
        """A subagent's message's parent call: the call that resumed it, if a message did."""
        return self.resumed.get(parent, parent) if parent else parent

    def transcript(self, sid: str | None = None) -> str | None:
        root = os.environ.get("ORBIT_CLAUDE_PROJECTS", str(Path.home() / ".claude" / "projects"))
        hits = glob.glob(os.path.join(glob.escape(root), "*", f"{sid or self.session_id}.jsonl"))
        return max(hits, key=os.path.getmtime) if hits else None

    def history(self) -> list[HistoryCard]:
        # A clone that has not run yet has no transcript of its own: show the conversation it forks.
        path = self.transcript() or (self.transcript(self.fork_from) if self.fork_from else None)
        if not path:
            return []
        cards: list[HistoryCard] = []
        cur: HistoryCard | None = None
        texts: list[str] = []  # text since the last tool call, the candidate answer
        open_steps: dict[str, dict] = {}
        labels: dict[str, list[str]] = {}  # tool calls: [name, what] (a turn a notification begins is titled by it)

        def settle():
            if cur is None:
                return
            cur.answer = "\n\n".join(texts)
            if cur.kind == "auto" and not cur.steps:  # a turn of its own that only talked: follow-ups (as live)
                cards.remove(cur)
                if cards:
                    cards[-1].followups.extend(t for t in texts if t.strip())

        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = d.get("type")
                if d.get("isSidechain"):
                    continue
                if t == "user":
                    content = (d.get("message") or {}).get("content")
                    if d.get("isMeta") or d.get("isCompactSummary"):
                        continue
                    text = _user_text(content)
                    note = _notice_turn(content) if text is None else None
                    if text is not None:
                        settle()
                        cur = HistoryCard(text=text, time=_ts(d.get("timestamp")))
                        cards.append(cur)
                        texts, open_steps = [], {}
                    elif note is not None:  # a background task finished and Claude Code began a turn of its own
                        settle()
                        woke = _woke(labels.get(note["id"]), note["status"], note["summary"])
                        cur = HistoryCard(text=auto_title(woke["why"], woke["what"]), time=_ts(d.get("timestamp")),
                                          kind="auto", auto=woke)
                        cards.append(cur)
                        texts, open_steps = [], {}
                    elif cur is not None and isinstance(content, list):
                        for b in content:
                            if isinstance(b, dict) and b.get("type") == "tool_result":
                                s = open_steps.pop(b.get("tool_use_id", ""), None)
                                if s:
                                    s["done"], s["error"] = True, bool(b.get("is_error"))
                                    if "agent" in s and _launched(b, d.get("toolUseResult")):
                                        s["background"] = True
                                    elif "agent" in s:  # a subagent's report
                                        s["result"] = _result_text(b.get("content"))[:20000]
                        cur.finished = _ts(d.get("timestamp")) or cur.finished
                elif t == "assistant" and cur is not None:
                    for b in (d.get("message") or {}).get("content") or []:
                        if b.get("type") == "text" and b.get("text", "").strip():
                            texts.append(b["text"])
                        elif b.get("type") == "tool_use":
                            for tx in texts:
                                cur.steps.append({"id": "", "kind": "note", "name": "", "summary": tx[:300], "text": tx.strip(),
                                                  "done": True, "error": False})
                            texts = []
                            s = _step(b)
                            labels[s["id"]] = _tool_label(b)
                            cur.steps.append(s)
                            open_steps[s["id"]] = s
                    cur.finished = _ts(d.get("timestamp")) or cur.finished
                elif t == "system" and d.get("subtype") == "compact_boundary" and cur is not None:
                    cur.compactions += 1
                elif t == "attachment" and cur is not None:  # a message sent mid-turn (a steer) is kept as a queued command
                    a = d.get("attachment") or {}
                    if a.get("type") == "queued_command":
                        text = _user_text(a.get("prompt"))
                        if text:
                            cur.steers.append({"text": text, "time": _ts(a.get("timestamp") or d.get("timestamp"))})
        settle()
        subs = Path(path).with_suffix("") / "subagents"  # <session>.jsonl → <session>/subagents/agent-*.jsonl (+ .meta.json)
        if subs.is_dir():
            by_id = {s["id"]: s for c in cards for s in c.steps if "agent" in s}
            for meta in subs.glob("*.meta.json"):
                try:
                    m = json.loads(meta.read_text())
                except (OSError, ValueError):
                    continue
                st = by_id.get(m.get("toolUseId", ""))
                if st is not None:
                    st["sub"] = _sub_steps(meta.with_name(meta.name[:-len(".meta.json")] + ".jsonl"))
                    st["agent"] = m.get("agentType") or st["agent"]
                    if st.get("background") and not st.get("result"):  # its report: its last words
                        said = [x for x in st["sub"] if x["kind"] == "note"]
                        st["result"] = said[-1]["text"] if said else ""
        for c in cards:
            for s in c.steps:
                s["done"] = True
        return cards
