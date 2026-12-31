"""A fake ACP agent (Agent Client Protocol: JSON-RPC 2.0 on stdio) for drivers/acp.py, on the conventions of the
other fakes (tests/test_harnesses.py): its argv appended to $FAKE_ACP_STORE/argv.log, each prompt to inputs.log
({conv, text}), every message it gets to messages.log.

What a prompt says decides what it does (its last line, the [orbit] line aside):
- "slow": narration, then a command (running) until session/cancel (stopReason cancelled);
- "fail": the prompt's error "boom";
- "die": a chunk, then the process exits;
- "perm" / "edit": asks permission for a command / an edit and says which option it got ("allowed: <id>",
  "rejected: <id>"), or ends cancelled;
- "think": a thought, then the answer;
- "refuse": stopReason refusal;
- "usage": Grok's usage of a model call (_x.ai/session_notification response_completed), then the answer;
  "usage-acp": ACP's usage_update (used, size), then the answer;
- anything else: a command step (echo hi), then "answer: <text>" in two chunks.
session/load replays an old answer first (not a turn).
"""

import json
import os
import sys
import uuid
from pathlib import Path

STORE = Path(os.environ.get("FAKE_ACP_STORE") or ".")
STORE.mkdir(parents=True, exist_ok=True)
with (STORE / "argv.log").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
state = {"sid": None, "perm": None, "slow": None}
next_id = [1000]


def log(name, obj):
    with (STORE / name).open("a") as f:
        f.write(json.dumps(obj) + "\n")


def out(msg):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
    sys.stdout.flush()


def update(u):
    out({"method": "session/update", "params": {"sessionId": state["sid"], "update": u}})


def say(text):
    update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def tool(tid, title, kind, raw, status):
    update({"sessionUpdate": "tool_call", "toolCallId": tid, "title": title, "kind": kind, "status": status, "rawInput": raw})


def done(rid, reason="end_turn"):
    out({"id": rid, "result": {"stopReason": reason}})


def prompt(rid, text):
    lines = text.split("\n")
    if lines and lines[0].startswith("[orbit] "):
        lines = lines[1:]
    text = "\n".join(lines).strip()
    log("inputs.log", {"conv": state["sid"], "text": text})
    last = text.split("\n")[-1]
    if last == "grok":  # (Grok's way: a tool_call titled by its id, no kind; the kind in its first update)
        update({"sessionUpdate": "tool_call", "toolCallId": "t-g", "title": "read_file", "rawInput": {"target_file": "a.txt"}})
        update({"sessionUpdate": "tool_call_update", "toolCallId": "t-g", "kind": "read", "title": "Read `a.txt`",
                "locations": [{"path": "a.txt"}]})
        update({"sessionUpdate": "tool_call_update", "toolCallId": "t-g", "status": "completed"})
        say("read it")
        done(rid)
    elif last == "slow":
        say("Working on it")
        tool("t-slow", "Bash", "execute", {"command": "sleep 100"}, "in_progress")
        state["slow"] = rid
    elif last == "fail":
        out({"id": rid, "error": {"code": -32000, "message": "boom"}})
    elif last == "die":
        say("about to go")
        sys.exit(3)
    elif last in ("perm", "edit"):
        kind = "edit" if last == "edit" else "execute"
        title = "Write a.txt" if kind == "edit" else "Run rm -rf build"
        tool("t-perm", title, kind, {"path": "a.txt"} if kind == "edit" else {"command": "rm -rf build"}, "pending")
        next_id[0] += 1
        state["perm"] = (next_id[0], rid)
        out({"id": next_id[0], "method": "session/request_permission", "params": {
            "sessionId": state["sid"], "toolCall": {"toolCallId": "t-perm", "title": title, "kind": kind},
            "options": [{"optionId": "yes", "name": "Allow once", "kind": "allow_once"},
                        {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]}})
    elif last == "think":
        update({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "Thinking it over"}})
        say("thought: done")
        done(rid)
    elif last == "refuse":
        done(rid, "refusal")
    elif last == "usage":
        out({"method": "_x.ai/session_notification", "params": {"sessionId": state["sid"], "update": {
            "sessionUpdate": "response_completed", "usage": {"input_tokens": 1000, "output_tokens": 50,
                                                            "cache_read_input_tokens": 20000, "cache_creation_input_tokens": 500}}}})
        say("counted")
        done(rid)
    elif last == "usage-acp":
        update({"sessionUpdate": "usage_update", "used": 30000, "size": 128000})
        say("counted")
        done(rid)


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    log("messages.log", msg)
    m, rid, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if m == "initialize":
        out({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}, "authMethods": []}})
    elif m == "session/new":
        state["sid"] = "fake-" + uuid.uuid4().hex[:8]
        out({"id": rid, "result": {"sessionId": state["sid"], "models": {"currentModelId": "m-1", "availableModels": [
            {"modelId": "m-1", "name": "M 1", "_meta": {"totalContextTokens": 256000}},
            {"modelId": "m-2", "name": "M 2", "_meta": {"totalContextTokens": 500000}}]}}})
    elif m == "session/load":
        state["sid"] = p.get("sessionId")
        say("an old answer, replayed")
        out({"id": rid, "result": None})
    elif m == "session/set_mode":
        out({"id": rid, "result": {}})
    elif m == "session/prompt":
        text = " ".join(x.get("text", "") for x in p.get("prompt") or [])
        lines = text.split("\n")
        body = "\n".join(lines[1:] if lines and lines[0].startswith("[orbit] ") else lines).strip()
        if body.split("\n")[-1] in ("slow", "fail", "die", "perm", "edit", "think", "refuse", "grok", "usage", "usage-acp"):
            prompt(rid, text)
        else:
            log("inputs.log", {"conv": state["sid"], "text": body})
            tid = "t-" + uuid.uuid4().hex[:6]
            tool(tid, "Bash", "execute", {"command": "echo hi"}, "pending")
            update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "completed"})
            say("answer: ")
            say(body)
            done(rid)
    elif m == "session/cancel":
        if state["slow"] is not None:
            update({"sessionUpdate": "tool_call_update", "toolCallId": "t-slow", "status": "failed"})
            done(state["slow"], "cancelled")
            state["slow"] = None
        if state["perm"]:
            done(state["perm"][1], "cancelled")
            state["perm"] = None
    elif rid is not None and m is None:
        if state["perm"] and rid == state["perm"][0]:
            _, prid = state["perm"]
            state["perm"] = None
            o = (msg.get("result") or {}).get("outcome") or {}
            if o.get("outcome") == "selected":
                ok = o.get("optionId") in ("yes", "always")
                update({"sessionUpdate": "tool_call_update", "toolCallId": "t-perm", "status": "completed" if ok else "failed"})
                say(("allowed: " if ok else "rejected: ") + o.get("optionId"))
                done(prid)
            else:
                done(prid, "cancelled")
    elif rid is not None and m:
        out({"id": rid, "error": {"code": -32601, "message": f"no {m}"}})
