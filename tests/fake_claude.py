"""A stand-in for `claude -p --input-format stream-json --output-format stream-json`.

Speaks the same protocol and writes a transcript under $ORBIT_CLAUDE_PROJECTS, so tests exercise the real driver
without spending API calls. Behaviour per request text:
  "slow ..."  a tool step that runs 10 s unless interrupted
  "fail ..."  an error result
  "die ..."   the process exits in the middle of the request (paused); "die 2": after a Bash step of 2 s
  "deaf ..."  like slow, but it ignores an interrupt (a Stop stays in progress)
  "flood ..." lots of output: $FAKE_FLOOD (40) rounds of a long text (UTF-8 across frame boundaries) and a Bash
              step, 0.05 s apart, one 200 KB text in the middle (longer than a pipe read), then the answer
  "maxturns ..." out of turns (paused)
  "follow ..." an answer, then a follow-up message 0.3 s later
  "narrate ..." text between its tool calls (a long one, then a list)
  "subagent ..." an Agent call whose subagent says something, greps, and reports back (also in subagents/)
  "bgagent ..." the same in the background: launched at once, the answer, then the subagent works and a task
                notification brings its report
  "resumeagent ..." a SendMessage to the background subagent "x1" (bgagent's) after it finished: resumed (task_started
                names the SendMessage call), the answer, then it works again (its messages name its first Agent call)
                and a task notification naming the SendMessage call brings its report
  "bgslow ..." a background subagent that greps, then works on for $FAKE_BG_SLOW s (60) before it reports
  "bgcmd ..." a Bash call run in the background: answered at once with its task and output file, the answer, then
              the command writes two lines ($FAKE_BG_CMD s apart, 0.5) and a task notification says it completed
  "wake ..."  like bgagent, but the subagent's task notification wakes it for a turn of its own (no request): it
              says something, reads a file ($FAKE_WAKE_SLOW s, 1.5), launches a background subagent of its own
              (which works and reports after that turn) and answers; a message sent meanwhile is folded into it
  "ctx N ..." from now on its turns read N tokens of context (usage), its window $FAKE_WINDOW (200000)
  "/compact"  compacts (status compacting, compact_boundary with post_tokens 3000: the context is 3000 after)
  "Checkpoint: ..." a bot's checkpoint: "nothing" when its folder has .fake-ckpt-nothing, else a dated line added to
              MEMORY.md and "Saved."
  anything else: one Bash step, then "answer: <text>"
$FAKE_SCRIPT (a JSON file: [{"match", "steps": [{"tool", "input", "out"} | {"text"}], "answer", "hold"}]): a request
whose text starts with a "match" plays that instead (docs/make_screenshots.py: the README's pictures); $FAKE_MODEL
names its model (fake-1).
Its init event names its pid; inputs.log records each message it received with its pid.
"""

import json
import os
import queue
import sys
import threading
import time
from datetime import datetime, timezone

args = sys.argv[1:]
sid = args[args.index("--session-id") + 1] if "--session-id" in args else args[args.index("--resume") + 1]
root = os.environ["ORBIT_CLAUDE_PROJECTS"]
os.makedirs(os.path.join(root, "fake"), exist_ok=True)
transcript = os.path.join(root, "fake", f"{sid}.jsonl")
if "--fork-session" in args:  # a fork starts with a copy of the source conversation
    src = os.path.join(root, "fake", f"{args[args.index('--resume') + 1]}.jsonl")
    if os.path.exists(src) and not os.path.exists(transcript):
        with open(src) as f, open(transcript, "w") as g:
            g.write(f.read())
with open(os.path.join(root, "argv.log"), "a") as f:
    f.write(json.dumps(args) + "\n")
out_lock = threading.Lock()
interrupted = threading.Event()
inbox: queue.Queue = queue.Queue()
host_answers: dict = {}  # control_response by request id (--permission-prompt-tool stdio: Orbit answers can_use_tool)
host_got = threading.Condition()


def can_use_tool(tool, inp, **extra):
    """Ask the host (Orbit) as Claude Code does with --permission-prompt-tool stdio; its answer (None: none in 30 s)."""
    rid = f"req_{time.time_ns()}"
    out({"type": "control_request", "request_id": rid, "request": {"subtype": "can_use_tool", "tool_name": tool,
                                                                    "display_name": tool, "input": inp, **extra}})
    with host_got:
        host_got.wait_for(lambda: rid in host_answers, timeout=30)
        return host_answers.pop(rid, None)
running = threading.Event()  # a turn is in progress: a user message now steers it (as Claude Code does)
steered: list = []


NARRATE = ["**First** I'll read `a.py` to see how the parser handles empty input. " + "It matters because the cache key ignores the locale, so two requests in different languages share an entry. " * 3,
           "Found it: the key is built before the locale is set.\n\n- fix the key\n- add a test"]


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def out(obj):
    with out_lock:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


def log(obj):
    obj.setdefault("timestamp", now())
    with open(transcript, "a") as f:
        f.write(json.dumps(obj) + "\n")


CTX = [1000]  # the context its turns read ("ctx N" sets it)


def assistant(content):
    m = {"type": "assistant", "message": {"role": "assistant", "model": os.environ.get("FAKE_MODEL", "fake-1"), "content": content,
                                          "usage": {"input_tokens": 10, "cache_read_input_tokens": CTX[0]}},
         "parent_tool_use_id": None, "session_id": sid}
    out(m)
    log({"type": "assistant", "message": m["message"]})


def tool_result(tid, text, err=False):
    c = [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]
    out({"type": "user", "message": {"role": "user", "content": c}, "parent_tool_use_id": None})
    log({"type": "user", "message": {"role": "user", "content": c}})


SUB_REPORT = "The parser lives in `a.py`: `parse()` returns early on empty input."


def subagent(tid, background=False, slow=False, agent="x1", what="Find the parser", wakes=False):
    """An Agent call: the subagent's turn streams with parent_tool_use_id (and goes to <session>/subagents/)."""
    assistant([{"type": "tool_use", "id": tid, "name": "Agent",
                "input": {"subagent_type": "Explore", "description": what, "prompt": "Where is the parser?",
                          **({"run_in_background": True} if background else {})}}])
    sub_dir = os.path.join(root, "fake", sid, "subagents")
    os.makedirs(sub_dir, exist_ok=True)
    with open(os.path.join(sub_dir, f"agent-{agent}.meta.json"), "w") as f:
        json.dump({"agentType": "Explore", "description": what, "toolUseId": tid,
                   "requestShape": "background" if background else "foreground"}, f)
    if background:  # answered at once; the work and the report come after
        launch = [{"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": f"Async agent launched successfully. agentId: {agent}"}]}]
        out({"type": "user", "message": {"role": "user", "content": launch}, "parent_tool_use_id": None,
             "tool_use_result": {"isAsync": True, "status": "async_launched"}})
        log({"type": "user", "message": {"role": "user", "content": launch}, "toolUseResult": {"isAsync": True, "status": "async_launched"}})
        return lambda: subagent_work(tid, sub_dir, background=True, slow=slow, agent=agent, what=what, wakes=wakes)
    subagent_work(tid, sub_dir)


def subagent_work(tid, sub_dir, background=False, slow=False, agent="x1", what="Find the parser", wakes=False):
    def sub(msg):
        out({**msg, "parent_tool_use_id": tid, "session_id": sid})
        with open(os.path.join(sub_dir, f"agent-{agent}.jsonl"), "a") as f:
            f.write(json.dumps({**msg, "isSidechain": True, "agentId": agent, "timestamp": now()}) + "\n")
    sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Looking for the parser."}]}})
    sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid + "g", "name": "Grep", "input": {"pattern": "def parse"}}]}})
    sub({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid + "g", "content": "a.py:3"}]}})
    if slow:  # still at work: reading a file, for a while
        sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid + "r", "name": "Read", "input": {"file_path": "/src/parser/a.py"}}]}})
        time.sleep(float(os.environ.get("FAKE_BG_SLOW", "60")))
        sub({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid + "r", "content": "..."}]}})
    sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Found it in a.py."}]}})
    if background:  # its report arrives as a task notification (a queued command for the main agent)
        sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": SUB_REPORT}]}})
        note = (f"<task-notification>\n<task-id>{agent}</task-id>\n<tool-use-id>{tid}</tool-use-id>\n<status>completed</status>\n"
                f"<summary>Agent \"{what}\" finished</summary>\n<result>{SUB_REPORT}</result>\n</task-notification>")
        out({"type": "system", "subtype": "task_notification", "task_id": agent, "tool_use_id": tid, "status": "completed",
             "summary": SUB_REPORT, "summary_is_report": True, "session_id": sid})  # as Claude Code sends it
        if wakes:  # it begins a turn of its own: the notification is that turn's user-role message
            log({"type": "user", "message": {"role": "user", "content": note}, "origin": {"kind": "task-notification"},
                 "turnOrigin": "task_notification", "promptSource": "system"})
        else:
            log({"type": "attachment", "attachment": {"type": "queued_command", "prompt": note}})
        return
    tool_result(tid, [{"type": "text", "text": SUB_REPORT}])


RESUMED_REPORT = "The parser now also handles tabs."


def resume_agent(tid, agent="x1", what="Find the parser"):
    """SendMessage to a finished background subagent, as Claude Code 2.1 does it: task_started names this call; the
    subagent's messages still name the Agent call that first started it (from its .meta.json)."""
    sub_dir = os.path.join(root, "fake", sid, "subagents")
    with open(os.path.join(sub_dir, f"agent-{agent}.meta.json")) as f:
        first = json.load(f)["toolUseId"]
    assistant([{"type": "tool_use", "id": tid, "name": "SendMessage", "input": {"to": agent, "message": "Handle tabs too."}}])
    out({"type": "system", "subtype": "task_started", "task_id": agent, "tool_use_id": tid, "description": what,
         "subagent_type": "Explore", "is_backgrounded": True, "task_type": "local_agent", "prompt": "Handle tabs too.",
         "session_id": sid})
    tool_result(tid, json.dumps({"success": True, "message": f"Resuming agent {agent}", "resumedAgentId": agent}))

    def work():
        def sub(msg):
            out({**msg, "parent_tool_use_id": first, "session_id": sid})
        sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Adding tabs."}]}})
        sub({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid + "e", "name": "Edit", "input": {"file_path": "/src/a.py"}}]}})
        sub({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid + "e", "content": "ok"}]}})
        time.sleep(float(os.environ.get("FAKE_RESUME_SLOW", "1.5")))
        out({"type": "system", "subtype": "task_notification", "task_id": agent, "tool_use_id": tid, "status": "completed",
             "summary": RESUMED_REPORT, "summary_is_report": True, "session_id": sid})
    return work


INLINE_REPORT = "Tabs work now too."


def resume_inline(tid, agent="x1", what="Find the parser"):
    """SendMessage that waits for the subagent (Claude Code 2.1.3xx): task_started names this call, its report comes
    back in the call's own result (toolUseResult.inlineHandback), no task notification later."""
    assistant([{"type": "tool_use", "id": tid, "name": "SendMessage", "input": {"to": agent, "message": "Tabs too?"}}])
    out({"type": "system", "subtype": "task_started", "task_id": agent, "tool_use_id": tid, "description": what,
         "subagent_type": "Explore", "task_type": "local_agent", "prompt": "Tabs too?", "session_id": sid})
    c = [{"type": "tool_result", "tool_use_id": tid, "content": '{"success":true,"message":"Resumed agent. Its final report follows this JSON, framed by the harness."}\n' + INLINE_REPORT}]
    res = {"success": True, "message": "Resumed agent. Its final report is not in this message.",
           "inlineHandback": {"displayName": agent, "content": [{"type": "text", "text": INLINE_REPORT}]}}
    out({"type": "user", "message": {"role": "user", "content": c}, "parent_tool_use_id": None, "tool_use_result": res})
    log({"type": "user", "message": {"role": "user", "content": c}, "toolUseResult": res})


def bg_command(tid, task="bc1", what="Run the suite"):
    """A Bash call run in the background: its result names its task and output file at once; returns its run."""
    assistant([{"type": "tool_use", "id": tid, "name": "Bash",
                "input": {"command": "cd tests &&\n  pytest -q", "description": what, "run_in_background": True}}])
    path = os.path.join(root, "fake", sid, "tasks", f"{task}.output")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()
    text = (f"Command running in background with ID: {task}. Output is being written to: {path}. "
            "You will be notified when it completes.")
    res = {"stdout": "", "stderr": "", "interrupted": False, "backgroundTaskId": task}
    out({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]},
         "parent_tool_use_id": None, "tool_use_result": res})
    log({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]},
         "toolUseResult": res})

    def run():
        for line in ("collected 3 items", "3 passed in 0.1s"):
            time.sleep(float(os.environ.get("FAKE_BG_CMD", "0.5")))
            with open(path, "a") as f:
                f.write(line + "\n")
        out({"type": "system", "subtype": "task_notification", "task_id": task, "tool_use_id": tid, "status": "completed",
             "summary": f'Background command "{what}" completed (exit code 0)', "session_id": sid})
    return run


def result(text, ok=True, subtype=None):
    out({"type": "result", "subtype": subtype or ("success" if ok else "error_during_execution"),
         "is_error": not ok, "result": text, "session_id": sid,
         "modelUsage": {os.environ.get("FAKE_MODEL", "fake-1"): {"contextWindow": int(os.environ.get("FAKE_WINDOW", "200000"))}}})


def scripted(text):
    path = os.environ.get("FAKE_SCRIPT")
    if not path:
        return None
    with open(path) as f:
        return next((x for x in json.load(f) if text.startswith(x["match"])), None)


def handle(text, n):
    running.set()
    try:
        _handle(text, n)
    finally:
        running.clear()


def _handle(text, n):
    interrupted.clear()
    log({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}})
    out({"type": "system", "subtype": "init", "session_id": sid, "cwd": os.getcwd(), "model": os.environ.get("FAKE_MODEL", "fake-1"), "pid": os.getpid(),
         "slash_commands": ["compact", "context", "model", "doctor", "review"], "terminal_slash_commands": ["doctor"]})
    tid = f"toolu_{n}"
    play = scripted(text)
    if play is not None:
        for i, st in enumerate(play.get("steps") or []):
            if "text" in st:
                assistant([{"type": "text", "text": st["text"]}])
                continue
            k = f"{tid}_{i}"
            assistant([{"type": "tool_use", "id": k, "name": st["tool"], "input": st.get("input") or {}}])
            time.sleep(st.get("sleep", 0.1))
            tool_result(k, st.get("out", ""))
        if play.get("hold"):  # (still at work when the picture is taken)
            for _ in range(int(play["hold"] * 10)):
                if interrupted.is_set():
                    break
                time.sleep(0.1)
        assistant([{"type": "text", "text": play["answer"]}])
        result(play["answer"])
        return
    if text.startswith("ctx "):  # its context from now on
        try:
            CTX[0] = int(text.split()[1])
        except (IndexError, ValueError):
            pass
    if text.strip() == "/compact":  # as Claude Code: compacting, the boundary (its size after), the result
        out({"type": "system", "subtype": "status", "status": "compacting", "session_id": sid})
        time.sleep(0.2)
        pre, CTX[0] = CTX[0], 3000
        b = {"type": "system", "subtype": "compact_boundary", "session_id": sid,
             "compact_metadata": {"trigger": "manual", "pre_tokens": pre, "post_tokens": 3000}}
        out(b)
        log(b)
        out({"type": "system", "subtype": "status", "status": None, "session_id": sid})
        result("")
        return
    if text.startswith("Checkpoint: "):  # a bot's checkpoint (orbit/desk/bots.py)
        if os.path.exists(".fake-ckpt-nothing"):
            answer = "nothing"
        else:
            with open("MEMORY.md", "a") as f:
                f.write(f"- {datetime.now().date()}: a fact from turn {n}\n")
            answer = "Saved."
        assistant([{"type": "text", "text": answer}])
        result(answer)
        return
    if text.startswith("permask"):  # a Bash call the mode does not allow: the host answers
        r = can_use_tool("Bash", {"command": "rm -rf build", "description": "Remove build"}, description="Remove build",
                         permission_suggestions=[{"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": "rm -rf build"}],
                                                  "behavior": "allow", "destination": "localSettings"}])
        res = (r or {}).get("response") or {}
        ans = f"answer: {res.get('behavior')} {json.dumps(res.get('updatedPermissions') or [], sort_keys=True)}"
        assistant([{"type": "text", "text": ans}])
        result(ans)
        return
    if text.startswith("askuser"):  # AskUserQuestion: the host's answers come in its updatedInput
        r = can_use_tool("AskUserQuestion", {"questions": [{"question": "Which color?", "header": "Color", "multiSelect": False,
                                                           "options": [{"label": "Red", "description": "warm"},
                                                                       {"label": "Blue", "description": "cool"}]}]},
                         requires_user_interaction=True)
        res = (r or {}).get("response") or {}
        ans = f"answer: {res.get('behavior')} {json.dumps((res.get('updatedInput') or {}).get('answers'), sort_keys=True)}"
        assistant([{"type": "text", "text": ans}])
        result(ans)
        return
    if text.startswith("deaf"):  # a Stop never reaches it: the request ends in its own time
        assistant([{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "sleep 10"}}])
        time.sleep(10)
        tool_result(tid, "")
        result("deaf")
        return
    if text.startswith("flood"):
        for k in range(int(os.environ.get("FAKE_FLOOD", "40"))):
            size = 200_000 if k == 20 else 8000
            assistant([{"type": "text", "text": f"round {k}: " + ("é中x" * (size // 3))}])
            assistant([{"type": "tool_use", "id": f"{tid}_{k}", "name": "Bash", "input": {"command": f"echo {k}"}}])
            tool_result(f"{tid}_{k}", str(k))
            time.sleep(0.05)
        assistant([{"type": "text", "text": "flooded"}])
        result("flooded")
        return
    if text.startswith("slow"):
        assistant([{"type": "text", "text": "Working on it."}])
        assistant([{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "sleep 10"}}])
        for _ in range(100):
            if interrupted.is_set():
                tool_result(tid, "interrupted", True)
                result("", ok=False)
                return
            if steered:  # a message mid-turn: folded into this turn, one result
                time.sleep(0.2)
                tool_result(tid, "")
                for x in steered:  # Claude Code keeps a mid-turn message as a queued-command attachment
                    log({"type": "attachment", "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": x}]}})
                answer = "slept; steered: " + ", ".join(steered)
                steered.clear()
                assistant([{"type": "text", "text": answer}])
                result(answer)
                return
            time.sleep(0.1)
        tool_result(tid, "")
        assistant([{"type": "text", "text": "slept"}])
        result("slept")
        return
    if text.startswith("fail"):
        result("boom", ok=False, subtype="error")
        return
    if text.startswith("maxturns"):
        result("", ok=False, subtype="error_max_turns")
        return
    if text.startswith("die"):
        wait = text.split()[1:2]
        if wait and wait[0].replace(".", "", 1).isdigit():  # at work for a while first
            assistant([{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": f"sleep {wait[0]}"}}])
            time.sleep(float(wait[0]))
        assistant([{"type": "text", "text": "half way"}])
        sys.stdout.flush()
        os._exit(3)
    later = None
    if text.startswith("subagent"):
        subagent(tid + "s")
    if text.startswith("bgagent"):
        later = subagent(tid + "s", background=True)
    if text.startswith("resumeagent"):
        later = resume_agent(tid + "m")
    if text.startswith("resumeinline"):
        resume_inline(tid + "i")
    if text.startswith("wake"):
        later = subagent(tid + "s", background=True, wakes=True)
    if text.startswith("bgcmd"):
        later = bg_command(tid + "c")
    if text.startswith("bgslow"):  # (on its own thread: the next requests are not held up)
        work = subagent(tid + "s", background=True, slow=True)
        later = lambda: threading.Thread(target=work, daemon=True).start()
    if text.startswith("narrate"):  # a turn that talks between its tools (the card shows all of it)
        assistant([{"type": "text", "text": NARRATE[0]}])
        assistant([{"type": "tool_use", "id": tid + "a", "name": "Read", "input": {"file_path": "/tmp/a.py"}}])
        tool_result(tid + "a", "...")
        assistant([{"type": "text", "text": NARRATE[1]}])
        for k in "bc":
            assistant([{"type": "tool_use", "id": tid + k, "name": "Bash", "input": {"command": f"pytest -k {k}"}}])
            tool_result(tid + k, "ok")
    assistant([{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "echo hi"}}])
    tool_result(tid, "hi")
    answer = f"answer: {text}"
    assistant([{"type": "text", "text": answer}])
    result(answer)
    if later:  # a background subagent works on after the answer
        running.clear()  # (idle: a message now is a request of its own)
        time.sleep(0.3)
        later()
    if text.startswith("wake") and inbox.empty():  # its report woke it: a turn of its own (no request)
        woken(tid)
    if text.startswith("follow"):
        time.sleep(0.3)
        if inbox.empty():  # like the real harness: a spontaneous turn only while no request is waiting
            assistant([{"type": "text", "text": "a follow-up"}])
            result("a follow-up")  # (a turn of its own ends with a result too)


WAKE_SAID = "The parser agent reported back; checking the file it named."
WAKE_ANSWER = "I started an agent to check the tests."


def woken(tid):
    """A turn Claude Code begins itself after a background task's notification: thinking, a word, a Read, a background
    subagent of its own, the answer, its result; that subagent works and reports after the turn."""
    running.set()
    out({"type": "system", "subtype": "init", "session_id": sid, "cwd": os.getcwd(), "model": os.environ.get("FAKE_MODEL", "fake-1"), "pid": os.getpid(),
         "slash_commands": ["compact"], "terminal_slash_commands": []})
    out({"type": "stream_event", "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
         "parent_tool_use_id": None, "session_id": sid})
    out({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                           "delta": {"type": "thinking_delta", "thinking": "The report is in."}},
         "parent_tool_use_id": None, "session_id": sid})
    assistant([{"type": "text", "text": WAKE_SAID}])
    assistant([{"type": "tool_use", "id": tid + "wr", "name": "Read", "input": {"file_path": "/src/parser/a.py"}}])
    interrupted.clear()
    end = time.time() + float(os.environ.get("FAKE_WAKE_SLOW", "1.5"))
    while time.time() < end:
        if interrupted.is_set():  # Stop: the interrupt ends this turn too
            tool_result(tid + "wr", "interrupted", True)
            result("", ok=False)
            running.clear()
            return
        time.sleep(0.05)
    tool_result(tid + "wr", "def parse(): ...")
    work = subagent(tid + "wa", background=True, agent="x2", what="Check the tests")
    answer = WAKE_ANSWER + ("" if not steered else " steered: " + ", ".join(steered))
    steered.clear()
    assistant([{"type": "text", "text": answer}])
    result(answer)
    running.clear()
    threading.Thread(target=lambda: (time.sleep(0.3), work()), daemon=True).start()


def worker():
    n = 0
    while True:
        text = inbox.get()
        if text is None:
            return
        n += 1
        handle(text, n)


def main():
    # Turns run one at a time, as in Claude Code; the reader stays free for interrupts.
    w = threading.Thread(target=worker)
    w.start()
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("type") == "control_request":
            req = msg.get("request") or {}
            sub, rid = req.get("subtype"), msg.get("request_id")
            if sub in ("set_model", "apply_flag_settings", "set_permission_mode"):  # in place, logged
                with open(os.path.join(root, "controls.log"), "a") as f:
                    f.write(json.dumps({"sid": sid, "request": req, "pid": os.getpid()}) + "\n")
                res = {"model": req.get("model")} if sub == "set_model" else {"mode": req.get("mode")} if sub == "set_permission_mode" else None
                if sub == "set_permission_mode" and req.get("mode") == "bypassPermissions":  # (as the CLI: not allowed at launch)
                    out({"type": "control_response", "response": {"subtype": "error", "request_id": rid, "error": "bypass not allowed"}})
                else:
                    out({"type": "control_response", "response": {"subtype": "success", "request_id": rid, **({"response": res} if res else {})}})
            elif sub == "side_question":  # a question aside: answered, nothing in the conversation
                out({"type": "control_response", "response": {"subtype": "success", "request_id": rid,
                     "response": {"response": "aside: " + str(req.get("question") or ""), "synthetic": False}}})
            else:
                interrupted.set()
        elif msg.get("type") == "control_response":  # the host's answer to a can_use_tool
            r = msg.get("response") or {}
            with host_got:
                host_answers[r.get("request_id")] = r
                host_got.notify_all()
        elif msg.get("type") == "user":
            raw = "".join(b.get("text", "") for b in msg["message"]["content"])
            with open(os.path.join(root, "inputs.log"), "a") as f:  # what the agent really received
                f.write(json.dumps({"sid": sid, "text": raw, "pid": os.getpid()}) + "\n")
            # Like a model, act on the user's text; the [orbit] context line comes first, then a bot's memory.
            if raw.startswith("[orbit] ") and "\n\n" in raw:
                raw = raw.split("\n\n", 1)[1]
            if raw.startswith("[orbit-memory]") and "[/orbit-memory]" in raw:
                raw = raw.split("[/orbit-memory]", 1)[1].lstrip("\n")
            if running.is_set():
                steered.append(raw)
            else:
                inbox.put(raw)
    inbox.put(None)
    w.join()


main()
