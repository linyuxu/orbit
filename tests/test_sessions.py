"""Build step 2 (Sessions): groups, tab order, close / reopen with names, clone, resume.

Run: uv run python -m unittest discover -s tests -v
"""

import json
import urllib.request
import time
import unittest
from pathlib import Path

import test_skeleton


class SessionsTest(test_skeleton.SkeletonTest):
    # Reuse the server fixture; skip the skeleton tests themselves.
    def _all(self, closed=False):
        _, d = self.req("GET", "/api/sessions" + ("?closed=1" if closed else ""))
        return d

    def wait_ask(self, sid, n=1):
        end = time.time() + 10
        while time.time() < end:
            c = next((x for x in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"] if x.get("asks")), None)
            asks = (c or {}).get("asks") or []
            if len(asks) >= n and not asks[n - 1]["done"]:
                return asks[n - 1]
            time.sleep(0.05)
        self.fail(f"question {n} never came")

    def test_any_driver_can_ask(self):
        """The ask machinery is Driver's (an agent spoken to over its own protocol, not a ProcessDriver, asks too): an
        answer goes back once; no answer in time: the fallback; each settled with ask_done."""
        from orbit.drivers import base
        got, events = [], []

        class Plain(base.Driver):
            harness = "plain"
        d = Plain(session_id="x", cwd="/tmp", model="", mode="default", emit=events.append, resume=False)
        aid = d.ask({"title": "Allow?", "options": [{"id": "y", "label": "Yes"}, {"id": "n", "label": "No"}], "default": "n"},
                    got.append, lambda: got.append("fallback"), timeout=5)
        self.assertTrue(d.answer_ask(aid, {"option": "y"}))
        self.assertFalse(d.answer_ask(aid, {"option": "y"}))
        d.ask({"title": "Again?", "options": [{"id": "n", "label": "No"}], "default": "n"}, got.append,
              lambda: got.append("fallback"), timeout=0.2)
        time.sleep(0.5)
        self.assertEqual(got, [{"option": "y"}, "fallback"])
        self.assertEqual([(e.kind, e.data.get("answer"), e.data.get("by")) for e in events if e.kind == "ask_done"],
                         [("ask_done", "Yes", "user"), ("ask_done", "No", "timeout")])

    def test_claude_asks_on_the_card(self):
        """Claude Code runs with --permission-prompt-tool stdio: a tool its mode does not allow, and AskUserQuestion,
        come to Orbit (can_use_tool) and are asked on the card; the answer goes back as the host's (allow, allow for
        this session with its rules made the session's, deny; the questions' answers in its input); none in time: denied."""
        from orbit.drivers import base as process  # (the ask machinery: any Driver)
        s = self.new_session("claude-asks")
        self.assertIn("--permission-prompt-tool", self.desk.get(s["id"]).driver.command())
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "permask"})
        a = self.wait_ask(s["id"])
        self.assertEqual((a["kind"], a["title"]), ("command", "Allow Bash?"))
        self.assertIn("$ rm -rf build", a["detail"])
        self.assertEqual([o["id"] for o in a["options"]], ["allow", "session", "deny"])
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "session"})
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertTrue(c["answer"].startswith("answer: allow "), c["answer"])
        self.assertEqual(json.loads(c["answer"][len("answer: allow "):])[0]["destination"], "session")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "askuser"})
        a, end = None, time.time() + 10  # (the second card's question)
        while time.time() < end and a is None:
            c2 = next((x for x in self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"] if x["id"] == 2), None)
            a = next((x for x in (c2 or {}).get("asks") or [] if not x["done"]), None)
            time.sleep(0.05)
        self.assertEqual((a["kind"], a["title"], [o["label"] for o in a["options"]]), ("question", "Which color?", ["Red", "Blue"]))
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "1"})
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], 'answer: allow {"Which color?": "Blue"}')
        process.ASK_TIMEOUT_S, old = 1.0, process.ASK_TIMEOUT_S
        try:
            self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "permask"})
            c3 = self.wait_card(s["id"], 3, ("completed",))
        finally:
            process.ASK_TIMEOUT_S = old
        self.assertEqual(c3["answer"], "answer: deny []")
        self.assertEqual([(x["answer"], x["by"]) for x in c3["asks"]], [("Deny", "timeout")])

    def test_subagents_show_under_their_agent_step(self):
        """A subagent's text and tool calls go under the Agent step that started it, with its type and its report:
        live, and again from <session>/subagents/ when the cards are rebuilt."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "subagent please"})
        c = self.wait_card(sid, 1, "completed")
        agent = next(st for st in c["steps"] if st.get("agent"))
        self.assertEqual((agent["name"], agent["agent"], agent["summary"]), ("Agent", "Explore", "Find the parser"))
        self.assertEqual([(x["kind"], x.get("name") or x.get("text")) for x in agent["sub"]],
                         [("note", "Looking for the parser."), ("tool", "Grep"), ("note", "Found it in a.py.")])
        self.assertTrue(all(x["done"] for x in agent["sub"]))
        self.assertIn("returns early on empty input", agent["result"])
        self.assertNotIn("Looking for the parser.", c["answer"])  # the subagent's words are not the main answer
        from orbit.drivers.claude import ClaudeDriver
        hist = ClaudeDriver(session_id=sid, cwd=self.work, model="", mode="default", emit=lambda e: None,
                            resume=True).history()
        h = next(st for st in hist[-1].steps if st.get("agent"))
        self.assertEqual(h["agent"], "Explore")
        self.assertEqual([x.get("name") or x.get("text") for x in h["sub"]], ["Looking for the parser.", "Grep", "Found it in a.py."])
        self.assertIn("returns early on empty input", h["result"])

    def test_notes_sit_by_time_when_the_cards_are_rebuilt(self):
        """Rebuilt from the harness's history (a restart), the requests may be numbered short of what Orbit numbered
        live; a call's note card goes after the request it followed in time, not by its old number (12-05: a day's
        calls at the foot, under the next requests)."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "notes by time"})[1]["id"]
        for i, t in enumerate(("one", "two", "three"), 1):
            self.req("POST", f"/api/sessions/{sid}/send", {"text": t})
            self.wait_card(sid, i, "completed")
            time.sleep(1.1)
        s = self.desk.get(sid)
        t1, t2 = s.cards[0]["time"], s.cards[1]["time"]
        s.notes = [{"id": 9.001, "text": "Voice call · late number", "time": (t1 + t2) / 2, "answer": ""}]
        s.cards, s.loaded = [], False
        self.desk._ensure_loaded(s)
        self.assertEqual([(c["id"], c.get("kind", "")) for c in s.cards], [(1, ""), (1.001, "note"), (2, ""), (3, "")])
        self.assertEqual(s.next_id(), 4)

    def test_whoami_finds_the_session_by_its_agents_process(self):
        """(Req #70) An orbit-agent with no $ORBIT_SESSION (a harness that keeps its own environment) is the session
        whose agent process is among its ancestors: GET /api/whoami?pids=… asks every driver (owns_pid: its process);
        the CLI sends its ancestors once and keeps the answer; none found: no session."""
        import os, subprocess, sys
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "hello"})
        self.wait_card(sid, 1, "completed")
        pid = self.desk.sessions[sid].driver.proc.pid
        self.assertEqual(self.req("GET", f"/api/whoami?pids=999999,{pid}")[1], {"sid": sid})
        self.assertEqual(self.req("GET", "/api/whoami?pids=999999")[1], {"sid": ""})
        self.assertEqual(self.req("GET", "/api/whoami")[1], {"sid": ""})
        # the CLI: its ancestors (this test's process among them) sent once; the answer is its session
        real = self.desk.whoami
        self.desk.whoami = lambda pids: sid if os.getpid() in pids else ""
        self.addCleanup(setattr, self.desk, "whoami", real)
        env = {k: v for k, v in os.environ.items() if k != "ORBIT_SESSION"}
        env["ORBIT_PORT"] = str(self.port)
        r = subprocess.run([sys.executable, "-c", "from orbit.cli import agent; print(agent.me()); print(agent.me())"],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.stdout.split(), [sid, sid], r.stderr)
        env["ORBIT_SESSION"] = ""  # (set, though empty: no lookup)
        r = subprocess.run([sys.executable, "-c", "from orbit.cli import agent; print(repr(agent.me()))"], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.stdout.strip(), "''", r.stderr)

    def test_a_note_card_is_deleted(self):
        """A note card deleted (POST …/delnote {cid}): hidden on every screen, out of the session's notes, so not back
        when the cards are rebuilt; a request's id is not a note's."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "note deleted"})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "one"})
        self.wait_card(sid, 1, "completed")
        n = self.req("POST", f"/api/sessions/{sid}/note", {"title": "On the side · q", "text": "**q**\n\na"})[1]
        self.assertEqual(self.req("POST", f"/api/sessions/{sid}/delnote", {"cid": 1})[1], {"ok": False})
        self.assertEqual(self.req("POST", f"/api/sessions/{sid}/delnote", {"cid": n["id"]})[1], {"ok": True})
        self.assertEqual([c["id"] for c in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"] if not c.get("hidden")], [1])
        n2 = self.req("POST", f"/api/sessions/{sid}/note", {"title": "On the side · r", "text": "b"})[1]
        self.assertNotEqual(n2["id"], n["id"])  # (a screen would take a reused id for the deleted card's old revision)
        s = self.desk.get(sid)
        self.assertEqual([x.get("gone", False) for x in s.notes], [True, False])
        s.cards, s.loaded = [], False
        self.desk._ensure_loaded(s)
        self.assertEqual([(c["id"], bool(c.get("hidden"))) for c in s.cards], [(1, False), (n["id"], True), (n2["id"], False)])

    def test_resume_command(self):
        """Copy resume command: cd to the folder, then the harness's own resume; none before anything was asked."""
        import shlex
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        code, d = self.req("GET", f"/api/sessions/{sid}/resume-command")
        self.assertEqual(code, 400)
        self.assertIn("nothing to resume", d["error"])
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "hello"})
        self.wait_card(sid, 1, "completed")
        code, d = self.req("GET", f"/api/sessions/{sid}/resume-command")
        self.assertEqual(code, 200, d)
        self.assertTrue(d["command"].startswith(f"cd {shlex.quote(self.work)} && "))
        self.assertTrue(d["command"].endswith(f" --resume {sid}"))
        self.assertEqual(self.req("GET", "/api/sessions/nope/resume-command")[0], 404)

    def test_a_background_command_runs_on_and_ends(self):
        """A Bash call run in the background: running past its request (the session's `bg_commands`), its output's end
        readable while it runs (GET …/bgout, only the file its step names), done when its task notification comes."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "bgcmd please"})
        c = self.wait_card(sid, 1, "completed")
        st = next(x for x in c["steps"] if x.get("task"))
        self.assertEqual((st["task"], st["background"], st["done"]), ("bc1", True, False))
        self.assertTrue(st["output"].endswith("bc1.output"))
        sess = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)
        self.assertEqual(sess()["bg_commands"], 1)
        self.assertEqual(self.req("GET", f"/api/sessions/{sid}/bgout?step=nope")[0], 404)
        end = time.time() + 10
        while time.time() < end:
            st = next(x for x in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"][0]["steps"] if x.get("task"))
            if st["done"]:
                break
            time.sleep(0.1)
        self.assertEqual((st["done"], st["error"], st["status"]), (True, False, "completed"))
        d = self.req("GET", f"/api/sessions/{sid}/bgout?step={st['id']}")[1]
        self.assertEqual((d["tail"], d["done"]), ("collected 3 items\n3 passed in 0.1s\n", True))
        self.assertEqual(sess()["bg_commands"], 0)

    def test_a_background_command_stopped_ends(self):
        """TaskStop on a background command: when it answers, that command has ended (killed)."""
        from orbit.drivers.claude import ClaudeDriver
        evs = []
        d = ClaudeDriver(session_id="x", cwd=self.work, model="", mode="default", emit=evs.append, resume=False)
        d.handle({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                  "input": {"command": "sleep 99", "description": "Wait", "run_in_background": True}}]}})
        d.handle({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1",
                  "content": "Command running in background with ID: k9. Output is being written to: /tmp/k9.output. You will be notified."}]},
                  "tool_use_result": {"backgroundTaskId": "k9"}})
        end = [e.data for e in evs if e.kind == "tool_end"][-1]
        self.assertEqual((end["background"], end["task"], end["output"]), (True, "k9", "/tmp/k9.output"))
        d.handle({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "TaskStop", "input": {"task_id": "k9"}}]}})
        d.handle({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "stopped"}]}})
        self.assertEqual([e.data for e in evs if e.kind == "bg_done"], [{"id": "t1", "status": "killed"}])
        self.assertEqual(d.bg_calls, {})

    def test_background_subagent_reports_later(self):
        """A subagent run in the background: its launch is no report; it stays running past its request, and its
        work and report (a task notification) land on its Agent step; rebuilt, the report is its last words."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "bgagent please"})
        c = self.wait_card(sid, 1, "completed")
        agent = next(st for st in c["steps"] if st.get("agent"))
        self.assertTrue(agent["background"])
        self.assertNotIn("Async agent launched", agent.get("result", ""))
        end = time.time() + 10
        while time.time() < end:
            c = self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"][0]
            agent = next(st for st in c["steps"] if st.get("agent"))
            if agent["done"]:
                break
            time.sleep(0.1)
        self.assertTrue(agent["done"])
        self.assertFalse(agent["error"])
        self.assertIn("returns early on empty input", agent["result"])
        self.assertEqual([x.get("name") or x.get("text") for x in agent["sub"]][:3], ["Looking for the parser.", "Grep", "Found it in a.py."])
        from orbit.drivers.claude import ClaudeDriver
        hist = ClaudeDriver(session_id=sid, cwd=self.work, model="", mode="default", emit=lambda e: None,
                            resume=True).history()
        h = next(st for st in hist[-1].steps if st.get("agent"))
        self.assertIn("returns early on empty input", h["result"])
        self.assertNotIn("Async agent launched", h["result"])

    def test_a_subagent_resumed_by_a_message_shows_at_work(self):
        """A finished background subagent sent a message (SendMessage) works again: that call's step is the subagent,
        running (counted in the session's agents), its work (named by its first Agent call) under it, then its
        report. Also after a restart, its first call found in its .meta.json."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        info = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)
        cards = lambda: self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "bgagent please"})
        self.wait_card(sid, 1, "completed")
        self._wait(lambda: next(st for st in cards()[0]["steps"] if st.get("agent"))["done"])
        for n, restart in ((2, False), (3, True)):
            if restart:
                self.req("POST", f"/api/sessions/{sid}/restart", {})
            self.req("POST", f"/api/sessions/{sid}/send", {"text": "resumeagent please"})
            self.wait_card(sid, n, "completed")
            step = lambda: next(st for st in cards()[n - 1]["steps"] if st["name"] == "SendMessage")
            self._wait(lambda: any(x.get("name") == "Edit" for x in step().get("sub", [])))
            st = step()
            self.assertEqual((st["agent"], st["summary"], st["done"], st["background"], st.get("resumed")),
                             ("Explore", "Find the parser", False, True, True), restart)
            self.assertEqual(info()["agents"], 1)
            first = next(x for x in cards()[0]["steps"] if x.get("agent"))
            self.assertNotIn("Adding tabs.", [x.get("text") for x in first.get("sub", [])])  # (not on the old step)
            self._wait(lambda: step()["done"])
            self.assertEqual((step()["result"], step()["error"], info()["agents"]), (
                "The parser now also handles tabs.", False, 0))

    def test_a_subagent_resumed_and_waited_for_is_done(self):
        """A message (SendMessage) that waits for the subagent it resumed: its report comes back in that call's
        result. The step is done with that report at once, not left running in the background forever."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        cards = lambda: self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
        info = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "bgagent please"})
        self.wait_card(sid, 1, "completed")
        self._wait(lambda: next(st for st in cards()[0]["steps"] if st.get("agent"))["done"])
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "resumeinline please"})
        self.wait_card(sid, 2, "completed")
        st = next(st for st in cards()[1]["steps"] if st["name"] == "SendMessage")
        self.assertEqual((st.get("agent"), st["done"], bool(st.get("background")), st.get("result")),
                         ("Explore", True, False, "Tabs work now too."))
        self.assertEqual(info()["agents"], 0)

    def _wait(self, ok, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if ok():
                return
            time.sleep(0.1)
        self.fail("timed out")

    def test_a_background_subagent_ends_with_its_process(self):
        """A background subagent still at work when its agent's process goes (a restart): it is marked ended (lost),
        never left running forever."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "bgslow please"})
        self.wait_card(sid, 1, "completed")
        agent = lambda: next(st for st in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"][0]["steps"] if st.get("agent"))
        end = time.time() + 10
        while time.time() < end and not any(x.get("name") == "Read" for x in agent().get("sub", [])):
            time.sleep(0.1)
        a = agent()
        self.assertEqual((a["done"], a["background"]), (False, True))  # at work, past its request
        info = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)
        self.assertEqual((info()["state"], info()["agents"]), ("ready", 1))  # not "working" (a request runs at once), but at work
        self.req("POST", f"/api/sessions/{sid}/restart", {})
        self.assertEqual(info()["agents"], 0)
        a = agent()
        self.assertEqual((a["done"], a["error"], a.get("lost")), (True, True, True))
        self.assertIn("ended when its agent's process did", a["result"])
        self.assertTrue(all(x["done"] for x in a["sub"]))

    def test_a_turn_of_its_own_gets_a_card(self):
        """A background subagent's report wakes the agent for a turn no request started (tests/fake_claude.py "wake"):
        that turn is a card of its own (kind auto, titled by what woke it), with what it said, its Read, and the
        background subagent it launched, whose work and report land on that card's Agent step; a request sent
        meanwhile queues behind it (never into it) and then runs; requests keep their numbers; and the cards rebuilt
        from the transcript (a restart) show the same turn the same way."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "wake please"})
        self.wait_card(sid, 1, "completed")
        cards = lambda: self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
        end = time.time() + 10
        while time.time() < end and not any(c.get("kind") == "auto" and any(st["kind"] == "tool" for st in c["steps"])
                                            for c in cards()):
            time.sleep(0.05)
        auto = next(c for c in cards() if c.get("kind") == "auto")
        self.assertEqual(auto["id"], 1.501)  # after request #1, not a request number
        self.assertIn(auto["state"], ("thinking", "running"))
        self.assertEqual(auto["text"], "After a background agent finished: Find the parser")
        self.assertEqual(auto["auto"], {"why": "after a background agent finished", "what": "Find the parser"})
        first = next(c for c in cards() if c["id"] == 1)
        self.assertEqual(first["followups"], [])  # what it said before its first step moved into its own card
        info = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)
        self.assertEqual(info()["state"], "working")
        q = self.req("POST", f"/api/sessions/{sid}/send", {"text": "hello"})[1]
        self.assertEqual((q["id"], q["state"]), (2, "queued"))  # behind the turn, as behind a request
        auto = self.wait_card(sid, 1.501, "completed")
        self.assertEqual(auto["answer"], "I started an agent to check the tests.")  # (nothing was folded into it)
        self.assertEqual([(st["kind"], st.get("name") or st.get("text")) for st in auto["steps"]],
                         [("note", "The parser agent reported back; checking the file it named."), ("tool", "Read"),
                          ("tool", "Agent")])
        c2 = self.wait_card(sid, 2, "completed")
        self.assertEqual(c2["answer"], "answer: hello")
        end = time.time() + 10
        while time.time() < end and not next(st for st in self.wait_card(sid, 1.501, "completed")["steps"] if st.get("agent"))["done"]:
            time.sleep(0.05)
        agent = next(st for st in self.wait_card(sid, 1.501, "completed")["steps"] if st.get("agent"))
        self.assertEqual((agent["summary"], agent["background"], agent["done"], agent["error"]), ("Check the tests", True, True, False))
        self.assertEqual([x.get("name") or x.get("text") for x in agent["sub"]][:3], ["Looking for the parser.", "Grep", "Found it in a.py."])
        self.assertIn("returns early on empty input", agent["result"])
        live = [(c["id"], c.get("kind", ""), c["text"]) for c in cards()]
        type(self)._unserve()  # a restart: the cards come from Claude Code's transcript
        type(self)._serve()
        got = cards()
        self.assertEqual([(c["id"], c.get("kind", ""), c["text"]) for c in got], live)
        h = next(c for c in got if c.get("kind") == "auto")
        self.assertEqual((h["auto"], h["answer"], h["state"]), (auto["auto"], auto["answer"], "completed"))
        self.assertEqual([(st["kind"], st.get("name") or st.get("text")) for st in h["steps"]],
                         [(st["kind"], st.get("name") or st.get("text")) for st in auto["steps"]])
        ha = next(st for st in h["steps"] if st.get("agent"))
        self.assertEqual([x.get("name") or x.get("text") for x in ha["sub"]][:3], ["Looking for the parser.", "Grep", "Found it in a.py."])
        self.assertIn("returns early on empty input", ha["result"])
        self.assertEqual(got[0]["followups"], [])
        self.assertEqual(self.req("POST", f"/api/sessions/{sid}/send", {"text": "again"})[1]["id"], 3)

    def test_stop_stops_a_turn_of_its_own(self):
        """Stop while a turn of its own runs: the harness's interrupt ends it (cancelled), the requests queued behind
        it are dropped as Stop always does, and the process stays (no restart)."""
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"FAKE_WAKE_SLOW": "30"}):
            sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
            self.req("POST", f"/api/sessions/{sid}/send", {"text": "wake please"})
            self.wait_card(sid, 1, "completed")
            self.wait_card(sid, 1.501, "running")
        q = self.req("POST", f"/api/sessions/{sid}/send", {"text": "hello"})[1]
        self.assertEqual(q["state"], "queued")
        pid = self.desk.sessions[sid].driver.proc.pid
        self.req("POST", f"/api/sessions/{sid}/stop", {})
        self.assertEqual(self.wait_card(sid, 1.501, ("cancelled",), timeout=4)["state"], "cancelled")  # (before the 5 s grace)
        self.assertEqual(self.wait_card(sid, 2, ("cancelled",))["state"], "cancelled")
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "again"})
        self.assertEqual(self.wait_card(sid, 3, ("completed",))["answer"], "answer: again")
        self.assertEqual(self.desk.sessions[sid].driver.proc.pid, pid)

    def test_what_the_agent_says_between_tools_is_kept_whole(self):
        """Every text the agent writes between tool calls stays in the card, whole (not cut to a summary), in order:
        live, and again when the cards are rebuilt from the transcript."""
        sid = self.req("POST", "/api/sessions", {"cwd": self.work})[1]["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "narrate please"})
        c = self.wait_card(sid, 1, "completed")
        notes = [st for st in c["steps"] if st["kind"] == "note"]
        said = [n["text"] for n in notes]  # tests/fake_claude.py NARRATE
        self.assertEqual(len(said), 2)
        self.assertTrue(said[0].startswith("**First** I'll read `a.py`") and len(said[0]) > 300, said[0][:80])
        self.assertEqual(said[1], "Found it: the key is built before the locale is set.\n\n- fix the key\n- add a test")
        kinds = [st["kind"] for st in c["steps"]]
        self.assertEqual(kinds, ["note", "tool", "note", "tool", "tool", "tool"])
        self.assertEqual(c["answer"], "answer: narrate please")
        from orbit.drivers.claude import ClaudeDriver  # rebuilt from the transcript (after a restart): the same
        hist = ClaudeDriver(session_id=sid, cwd=self.work, model="", mode="default", emit=lambda e: None,
                            resume=True).history()
        self.assertEqual([st["text"] for st in hist[-1].steps if st["kind"] == "note"], said)

    def test_cards_a_part_at_a_time_and_gzipped(self):
        """?last=N (&before=ID): a session's latest N cards (before that one) and whether earlier ones are left; without
        it, all of them. A big answer goes gzipped to a client that takes gzip, as it is to one that does not."""
        import gzip
        s = self.new_session("paged")
        ids = []
        for k in range(5):
            code, c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": f"request {k}"}); self.assertEqual(code, 200, c)
            ids.append(c["id"]); self.wait_card(s["id"], c["id"], {"completed", "error"})
        _, all_ = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertNotIn("more", all_)
        _, last = self.req("GET", f"/api/sessions/{s['id']}/cards?last=2")
        self.assertEqual(([c["id"] for c in last["cards"]], last["more"]), (ids[-2:], True))
        _, before = self.req("GET", f"/api/sessions/{s['id']}/cards?last=2&before={ids[-2]}")
        self.assertEqual(([c["id"] for c in before["cards"]], before["more"]), (ids[1:3], True))
        _, first = self.req("GET", f"/api/sessions/{s['id']}/cards?last=5&before={ids[1]}")
        self.assertEqual(([c["id"] for c in first["cards"]], first["more"]), (ids[:1], False))
        # gzip: a big answer to a client that asks for it
        from orbit.server.handler import Handler
        old, Handler.GZIP_MIN = Handler.GZIP_MIN, 10
        try:
            r = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/sessions/{s['id']}/cards", headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(r, timeout=10) as resp:
                self.assertEqual(resp.headers.get("Content-Encoding"), "gzip")
                self.assertEqual(json.loads(gzip.decompress(resp.read()))["cards"], all_["cards"])
            self.assertEqual(self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"], all_["cards"])  # (no gzip asked: none)
        finally:
            Handler.GZIP_MIN = old
        self.req("POST", f"/api/sessions/{s['id']}/close")

    def test_default_group_and_create_in_group(self):
        d = self._all()
        self.assertTrue(d["groups"])
        _, g = self.req("POST", "/api/groups", {"name": "Work"})
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "group": g["id"]})
        self.assertEqual(code, 200)
        self.assertEqual(s["group"], g["id"])
        _, s2 = self.req("POST", "/api/sessions", {"cwd": self.work, "group": "nope"})
        self.assertEqual(s2["group"], self._all()["groups"][0]["id"])  # unknown group → first group

    def test_group_rename_move_delete(self):
        _, a = self.req("POST", "/api/groups", {"name": "A"})
        _, b = self.req("POST", "/api/groups", {"name": "B"})
        self.assertEqual(self.req("POST", "/api/groups", {"name": " "})[0], 400)
        self.req("POST", f"/api/groups/{a['id']}/rename", {"name": "A2"})
        self.req("POST", f"/api/groups/{b['id']}/move", {"delta": -1})
        names = [g["name"] for g in self._all()["groups"]]
        self.assertLess(names.index("B"), names.index("A2"))
        _, s = self.req("POST", "/api/sessions", {"cwd": self.work, "group": b["id"]})
        self.req("POST", f"/api/groups/{b['id']}/delete")
        d = self._all(closed=True)
        self.assertNotIn("B", [g["name"] for g in d["groups"]])
        moved = next(x for x in d["sessions"] if x["id"] == s["id"])
        self.assertEqual(moved["group"], d["groups"][0]["id"])

    def test_group_names_are_unique(self):
        _, a = self.req("POST", "/api/groups", {"name": "Research  Notes"})
        self.assertEqual(a["name"], "Research Notes")  # (inner spaces as one)
        for taken in ("research notes", " RESEARCH   NOTES ", "ResearchNotes", "research notes", "fleet"):
            code, r = self.req("POST", "/api/groups", {"name": taken})
            self.assertEqual(code, 400, taken)
            self.assertIn("already", r["error"])
        _, b = self.req("POST", "/api/groups", {"name": "Drafts"})
        self.assertEqual(self.req("POST", f"/api/groups/{b['id']}/rename", {"name": "research NOTES"})[0], 400)
        self.assertEqual(self.req("POST", f"/api/groups/{a['id']}/rename", {"name": "Research notes"})[0], 200)  # itself
        self.assertEqual([g["name"] for g in self._all()["groups"]].count("Research notes"), 1)

    def test_auto_mode_only_where_the_harness_has_it(self):
        from orbit.drivers.claude import ClaudeDriver
        from orbit.drivers.codex import CodexDriver
        self.assertIn("auto", ClaudeDriver.modes)
        self.assertNotIn("auto", CodexDriver.modes)
        d = ClaudeDriver(session_id="x", cwd=self.work, model="", mode="auto", resume=False, emit=lambda e: None)
        cmd = d.command()
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "auto")
        self.assertNotIn("--permission-mode", ClaudeDriver(session_id="y", cwd=self.work, model="", mode="default",
                                                           resume=False, emit=lambda e: None).command())  # (the user's own)
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "mode": "auto"})
        self.assertEqual((code, s["mode"]), (200, "auto"))
        code, r = self.req("POST", "/api/sessions", {"cwd": self.work, "harness": "codex", "mode": "auto"})
        self.assertEqual(code, 400)
        self.assertIn("no auto mode", r["error"])
        _, c = self.req("POST", "/api/sessions", {"cwd": self.work, "harness": "codex", "mode": "plan"})
        code, r = self.req("POST", f"/api/sessions/{c['id']}/mode", {"mode": "auto"})
        self.assertEqual(code, 400)
        _, h = self.req("GET", "/api/harnesses")
        self.assertEqual({x["id"]: "auto" in x["modes"] for x in h["harnesses"] if x["id"] in ("claude", "codex")},
                         {"claude": True, "codex": False})

    def test_last_group_cannot_be_deleted(self):
        for g in self._all()["groups"][1:]:
            self.req("POST", f"/api/groups/{g['id']}/delete")
        only = self._all()["groups"]
        self.assertEqual(len(only), 1)
        self.assertEqual(self.req("POST", f"/api/groups/{only[0]['id']}/delete")[0], 400)

    def test_move_group(self):
        s = self.new_session()
        _, g = self.req("POST", "/api/groups", {"name": "Fav"})
        _, s = self.req("POST", f"/api/sessions/{s['id']}/update", {"group": g["id"]})
        self.assertEqual(s["group"], g["id"])
        self.assertNotIn("favorite", s)  # (no ★ Favorites view any more)
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/update", {"group": "nope"})[0], 400)

    def test_tab_order(self):
        a, b, c = self.new_session("a"), self.new_session("b"), self.new_session("c")
        self.req("POST", f"/api/sessions/{c['id']}/move", {"before": a["id"]})
        ids = [x["id"] for x in self._all()["sessions"]]
        self.assertLess(ids.index(c["id"]), ids.index(a["id"]))
        self.req("POST", f"/api/sessions/{c['id']}/move", {"before": None})
        self.assertEqual([x["id"] for x in self._all()["sessions"]][-1], c["id"])

    def test_close_keeps_name_and_reopen(self):
        s = self.new_session("keeper")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "hello"})
        self.wait_card(s["id"], 1, ("completed",))
        self.req("POST", f"/api/sessions/{s['id']}/close")
        self.assertNotIn(s["id"], [x["id"] for x in self._all()["sessions"]])
        closed = next(x for x in self._all(closed=True)["sessions"] if x["id"] == s["id"])
        self.assertTrue(closed["closed"] and closed["named"])
        self.assertEqual(closed["name"], "keeper")
        self.assertEqual(closed["last"]["text"], "answer: hello")
        self.assertIsNotNone(closed["closed_at"])
        _, r = self.req("POST", f"/api/sessions/{s['id']}/reopen")
        self.assertFalse(r["closed"])
        self.assertEqual(r["name"], "keeper")
        _, c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "again"})
        self.assertEqual(c["id"], 2)
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: again")

    def test_close_while_working_cancels(self):
        s = self.new_session()
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "slow"})
        self.wait_card(s["id"], 1, ("running",))
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "queued"})
        self.req("POST", f"/api/sessions/{s['id']}/close")
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual([c["state"] for c in d["cards"]], ["cancelled", "cancelled"])

    def test_rename_sets_and_clears_named(self):
        s = self.new_session("")
        self.assertFalse(s["named"])
        self.assertEqual(s["name"], "unnamed")  # (no name given: a quick start)
        _, r = self.req("POST", f"/api/sessions/{s['id']}/rename", {"name": "Named"})
        self.assertTrue(r["named"])
        _, r = self.req("POST", f"/api/sessions/{s['id']}/rename", {"name": ""})
        self.assertFalse(r["named"])
        self.assertEqual(r["name"], "unnamed")

    def test_clone_forks_conversation(self):
        s = self.new_session("orig")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "first"})
        self.wait_card(s["id"], 1, ("completed",))
        self.req("POST", f"/api/sessions/{s['id']}/model", {"model": "opus", "effort": "high"})
        self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "plan"})
        _, c = self.req("POST", f"/api/sessions/{s['id']}/fork")
        self.assertEqual(c["name"], "orig (fork)")
        src = next(x for x in self._all()["sessions"] if x["id"] == s["id"])
        for k in ("cwd", "harness", "model", "effort", "mode", "group"):  # every setting goes with it
            self.assertEqual(c[k], src[k], k)
        _, named = self.req("POST", f"/api/sessions/{s['id']}/fork", {"name": "try B"})
        self.assertEqual((named["name"], named["named"]), ("try B", True))
        self.req("POST", f"/api/sessions/{named['id']}/close")
        ids = [x["id"] for x in self._all()["sessions"]]
        self.assertEqual(ids.index(c["id"]), ids.index(s["id"]) + 1)  # right after the original
        _, d = self.req("GET", f"/api/sessions/{c['id']}/cards")
        self.assertEqual([x["text"] for x in d["cards"]], ["first"])
        self.req("POST", f"/api/sessions/{c['id']}/send", {"text": "second"})
        self.wait_card(c["id"], 2, ("completed",))
        argv = [json.loads(l) for l in (Path(self.tmp.name) / "projects" / "argv.log").read_text().splitlines()]
        fork = [a for a in argv if "--fork-session" in a]
        self.assertTrue(any(a[a.index("--resume") + 1] == s["id"] and a[a.index("--session-id") + 1] == c["id"]
                            for a in fork))
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual(len(d["cards"]), 1)  # the original is untouched

    def test_resume_starts_process(self):
        s = self.new_session()
        self.req("POST", f"/api/sessions/{s['id']}/close")
        self.req("POST", f"/api/sessions/{s['id']}/reopen")
        _, r = self.req("POST", f"/api/sessions/{s['id']}/resume")
        end = time.time() + 5
        while time.time() < end:
            st = next(x for x in self._all()["sessions"] if x["id"] == s["id"])["state"]
            if st == "ready":
                break
            time.sleep(0.05)
        self.assertEqual(st, "ready")


    def test_mode_change_restarts_on_the_same_conversation(self):
        """A mode the process refuses in place (bypass: not allowed at its launch): the agent restarts with it, on the
        same conversation. (Plan, accept edits: in place, test_init_reports_model_and_commands.)"""
        s = self.new_session("moded")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "first"})
        self.wait_card(s["id"], 1, ("completed",))
        code, r = self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "bypassPermissions"})
        self.assertEqual(code, 200)
        self.assertEqual(r["mode"], "bypassPermissions")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "second"})
        self.wait_card(s["id"], 2, ("completed",))
        argv = [json.loads(l) for l in (Path(self.tmp.name) / "projects" / "argv.log").read_text().splitlines()]
        mine = [a for a in argv if s["id"] in a]
        last = mine[-1]
        self.assertEqual(last[last.index("--permission-mode") + 1], "bypassPermissions")
        self.assertEqual(last[last.index("--resume") + 1], s["id"])  # the same conversation
        # Orbit's own skills as a Claude Code plugin, unless `orbit tools install` put the skill in ~/.claude/skills
        self.assertEqual("--plugin-dir" in last, not (Path.home() / ".claude" / "skills" / "orbit-agents").exists())
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "nope"})[0], 400)

    def test_steer_that_crosses_the_end_of_the_turn_becomes_a_request(self):
        """The turn ends between the check and the steer (the driver says nothing runs): a request, not an error."""
        s = self.new_session("crossing")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "slow job"})
        end = time.time() + 5
        while time.time() < end:
            _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
            if d["cards"] and d["cards"][0]["steps"]:
                break
            time.sleep(0.05)
        drv = self.desk.sessions[s["id"]].driver

        def ended(text):
            raise RuntimeError("no request is running")
        drv.steer = ended
        code, c = self.req("POST", f"/api/sessions/{s['id']}/steer", {"text": "and then this"})
        self.assertEqual(code, 200, c)
        self.assertFalse(c["steered"])
        self.assertEqual((c["id"], c["text"], c["state"]), (2, "and then this", "queued"))  # its own request, next

    def test_a_steer_cuts_into_a_tool_never_into_the_model(self):
        """A steer goes as priority "now" only while one of the turn's tools runs (a foreground command goes to the
        background, the message is read at once). While the model works (a request, its thinking) or the CLI compacts,
        "next": "now" aborted it (error_during_execution, the card cancelled, the turn again from the top)."""
        from orbit.drivers.claude import ClaudeDriver
        evs = []
        d = ClaudeDriver(session_id="x", cwd=self.work, model="", mode="default", emit=evs.append, resume=False)
        prio = lambda: json.loads(d.steer_line("m"))["priority"]
        d.handle({"type": "system", "subtype": "status", "status": "requesting"})
        self.assertEqual(prio(), "next")  # (the model thinking)
        d.handle({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "sleep 9"}}]}})
        self.assertEqual(prio(), "now")  # (a command running)
        d.handle({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "tu1", "content": "ok"}]}})
        self.assertEqual(prio(), "next")
        d.handle({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "tu2", "name": "Bash", "input": {}}]}})
        d.handle({"type": "system", "subtype": "status", "status": "compacting"})
        d.handle({"type": "system", "subtype": "status", "status": "compacting"})  # (every 30 s while it lasts)
        self.assertEqual(prio(), "next")
        d.handle({"type": "system", "subtype": "status", "status": None})
        self.assertEqual([e.data["detail"] for e in evs if e.kind == "activity"], ["Compacting the conversation", ""])

    def test_steer_joins_the_running_request(self):
        s = self.new_session("steered")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "slow job"})
        end = time.time() + 5
        while time.time() < end:  # until the tool step runs
            _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
            if d["cards"] and d["cards"][0]["steps"]:
                break
            time.sleep(0.05)
        code, c = self.req("POST", f"/api/sessions/{s['id']}/steer", {"text": "use the cache"})
        self.assertEqual(code, 200)
        self.assertTrue(c["steered"])
        self.assertEqual(c["id"], 1)
        done = self.wait_card(s["id"], 1, ("completed",))
        self.assertIn("steered: use the cache", done["answer"])
        self.assertEqual([x["text"] for x in done["steers"]], ["use the cache"])
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual(len(d["cards"]), 1)  # no second request
        from orbit.drivers.claude import ClaudeDriver  # rebuilt from the transcript (after a restart): still one card
        hist = ClaudeDriver(session_id=s["id"], cwd=self.work, model="", mode="default", emit=lambda e: None,
                            resume=True).history()
        self.assertEqual(len(hist), 1)
        self.assertEqual([x["text"] for x in hist[0].steers], ["use the cache"])
        # nothing running: a steer is an ordinary request
        _, c2 = self.req("POST", f"/api/sessions/{s['id']}/steer", {"text": "and now this"})
        self.assertFalse(c2["steered"])
        self.assertEqual(c2["id"], 2)

    def test_init_reports_model_and_commands(self):
        s = self.new_session("info")
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "hi"})
        self.wait_card(s["id"], 1, ("completed",))
        _, r = self.req("POST", "/api/resolve-session", {"ref": s["id"]})
        self.assertEqual(r["model_seen"], "fake-1")
        self.assertEqual(r["commands"], ["compact", "context", "model", "review"])  # doctor is terminal-only
        _, h = self.req("GET", "/api/harnesses")
        claude = next(x for x in h["harnesses"] if x["id"] == "claude")
        self.assertEqual(claude["default_seen"], "fake-1")  # "Default" resolved, for the ⌘N dialog
        self.assertIn("claude-opus-5-5", [m["value"] for m in claude["models"]])
        self.assertIn("high", claude["efforts"])
        runs = lambda: [json.loads(l) for l in (Path(self.tmp.name) / "projects" / "argv.log").read_text().splitlines() if s["id"] in l]
        before = len(runs())
        code, r = self.req("POST", f"/api/sessions/{s['id']}/model", {"model": "claude-haiku-5-5", "effort": "low"})
        self.assertEqual((code, r["model"], r["effort"]), (200, "claude-haiku-5-5", "low"))
        ctl = [json.loads(l)["request"] for l in (Path(self.tmp.name) / "projects" / "controls.log").read_text().splitlines() if s["id"] in l]
        self.assertIn({"subtype": "set_model", "model": "claude-haiku-5-5"}, ctl)  # (in place: no restart)
        self.assertIn({"subtype": "apply_flag_settings", "settings": {"effortLevel": "low"}}, ctl)
        self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "again"})
        self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(len(runs()), before)
        # a mode in place; bypass, which the process refuses (not allowed at launch): a restart with it
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "acceptEdits"})[1]["mode"], "acceptEdits")
        self.assertEqual(len(runs()), before)
        self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "bypassPermissions"})
        t = time.time()
        while len(runs()) <= before and time.time() - t < 10:
            time.sleep(0.1)
        last = runs()[-1]
        self.assertEqual((last[last.index("--model") + 1], last[last.index("--effort") + 1]), ("claude-haiku-5-5", "low"))

    def test_attach_a_terminal_conversation(self):
        import uuid
        conv = str(uuid.uuid4())
        d = Path(self.tmp.name) / "projects" / "-term"
        d.mkdir(parents=True, exist_ok=True)
        lines = [{"type": "user", "cwd": self.work, "message": {"role": "user", "content": "explain the build"},
                  "timestamp": "2026-11-21T10:00:00Z"},
                 {"type": "custom-title", "customTitle": "old name", "sessionId": conv},
                 {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "it builds"}]},
                  "timestamp": "2026-11-21T10:00:05Z"},
                 {"type": "ai-title", "aiTitle": "Build explained", "sessionId": conv},
                 {"type": "custom-title", "customTitle": "nightly report", "sessionId": conv}]  # /rename there: the last counts
        (d / f"{conv}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        ids = self.state / "harness-ids.json"  # a Codex session here: its thread is Orbit's, not offered
        ids.write_text(json.dumps({"codex": {"some-session": "some-thread"}}))
        try:
            code, ext = self.req("GET", "/api/external-sessions")
        finally:
            ids.unlink()
        self.assertEqual(code, 200, ext)
        hit = next(x for x in ext["sessions"] if x["id"] == conv)
        self.assertEqual((hit["harness"], hit["first"], hit["name"], hit["title"]),
                         ("claude", "explain the build", "nightly report", "Build explained"))
        code, s = self.req("POST", "/api/attach-session", {"harness": "claude", "id": conv, "cwd": self.work, "name": hit["name"]})
        self.assertEqual(code, 200)
        self.assertEqual((s["id"], s["name"], s["named"]), (conv, "nightly report", True))  # its name comes along
        _, cards = self.req("GET", f"/api/sessions/{conv}/cards")
        self.assertEqual([(c["text"], c["answer"]) for c in cards["cards"]], [("explain the build", "it builds")])
        self.req("POST", f"/api/sessions/{conv}/send", {"text": "and test it"})
        self.wait_card(conv, 2, ("completed",))
        with open(Path(self.tmp.name) / "projects" / "argv.log") as f:
            last = [json.loads(l) for l in f if conv in l][-1]
        self.assertEqual(last[last.index("--resume") + 1], conv)  # continues the terminal's conversation
        _, ext = self.req("GET", "/api/external-sessions")
        self.assertNotIn(conv, [x["id"] for x in ext["sessions"]])  # attached: no longer offered

    def test_create_only_save(self):
        p = Path(self.work) / "mine.md"
        code, _ = self.req("POST", "/api/file", {"path": str(p), "text": "x", "base_hash": None, "create_only": True})
        self.assertEqual(code, 200)
        code, d = self.req("POST", "/api/file", {"path": str(p), "text": "y", "base_hash": None, "create_only": True})
        self.assertEqual(code, 409)  # Save mine as a copy picks the next free name
        self.assertEqual(p.read_text(), "x")

# Do not run the inherited skeleton tests twice.
for name in [n for n in dir(test_skeleton.SkeletonTest) if n.startswith("test_")]:
    if name not in SessionsTest.__dict__:
        setattr(SessionsTest, name, None)

class MessageOriginTest(test_skeleton.SkeletonTest):
    def test_who_a_message_is_from_and_steers_now(self):
        """Claude Code's user messages carry who they are from: the user's own words (typed, voice, aside, relayed)
        "human"; another session's "peer" with its permission class when it is the recipient's (else none: a peer of
        another class is held by a recipient that runs without asking); a webhook's none. A steer carries its words."""
        from orbit.desk.requests import msg_origin
        from orbit.drivers.claude import ClaudeDriver
        a, b = self.new_session("origin a"), self.new_session("origin b")
        to = self.desk.get(a["id"])
        self.assertEqual(msg_origin(self.desk, None, to), {"kind": "human"})
        self.assertEqual(msg_origin(self.desk, {"label": "Voice", "data": {"live": "x"}}, to), {"kind": "human"})
        self.assertIsNone(msg_origin(self.desk, {"label": "Slack"}, to))
        peer = msg_origin(self.desk, {"kind": "agent", "from": {"sid": b["id"], "name": "origin b"}}, to)
        self.assertEqual((peer["kind"], peer["fromSession"], peer["fromMode"], peer["name"]), ("peer", b["id"], "prompting", "origin b"))
        self.desk.get(b["id"]).mode = "bypassPermissions"
        self.assertIsNone(msg_origin(self.desk, {"kind": "agent", "from": {"sid": b["id"]}}, to))  # (another class: none)
        self.assertIsNone(msg_origin(self.desk, {"kind": "agent", "from": {"sid": "x", "machine": "box"}}, to))
        # a side question: answered, nothing added to the conversation
        self.req("POST", f"/api/sessions/{a['id']}/send", {"text": "first"})
        self.wait_card(a["id"], 1, ("completed",))
        code, r = self.req("POST", f"/api/sessions/{a['id']}/sidequestion", {"question": "how far?"})
        self.assertEqual((code, r.get("answer")), (200, "aside: how far?"))
        self.assertEqual(len(self.req("GET", f"/api/sessions/{a['id']}/cards")[1]["cards"]), 1)
        import subprocess, sys, os
        r = subprocess.run([sys.executable, "-m", "orbit.cli.agent", "side", "origin a", "where", "now?"], capture_output=True, text=True,
                           env={**os.environ, "ORBIT_PORT": str(self.port), "ORBIT_SESSION": ""}, timeout=60)
        self.assertEqual(r.stdout.strip(), "aside: where now?", r.stderr)
        d = ClaudeDriver(session_id="x", cwd=self.work, model="", mode="default", emit=lambda e: None, resume=False)
        d.msg_origin = {"kind": "human"}
        req, steer = json.loads(d.request_line("hi")), json.loads(d.steer_line("also"))
        self.assertEqual((req["origin"], "priority" in req), ({"kind": "human"}, False))
        self.assertEqual((steer["priority"], steer["message"]["content"][0]["text"]), ("next", "also"))  # (no tool running: next)


class TurnOfItsOwnTest(unittest.TestCase):
    """A turn Claude Code begins itself, without a process: the engine's events, and history from a transcript."""

    def driver(self, emit):
        from orbit.drivers.claude import ClaudeDriver
        return ClaudeDriver(session_id="s1", cwd="/w", model="", mode="default", emit=emit, resume=True)

    def test_the_engine_announces_and_ends_it(self):
        """Idle, the first thing only a turn says begins a turn of its own: `auto` first (what woke it: the
        notification names an earlier Agent call), its end a result marked auto; a request's result is not marked."""
        evs = []
        d = self.driver(evs.append)
        d.ready = True
        d.handle({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Agent",
                                                                 "input": {"description": "Find the parser", "prompt": "?", "run_in_background": True}}]}})
        d.finish(True, "first turn")  # (a turn of its own already: idle when it began)
        evs.clear()
        d.handle({"type": "system", "subtype": "task_notification", "tool_use_id": "t1", "status": "completed",
                  "summary": "the report", "summary_is_report": True})
        d.handle({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "thinking"}}})
        d.handle({"type": "assistant", "message": {"content": [{"type": "text", "text": "looking"}]}})
        d.handle({"type": "result", "subtype": "success", "result": "done on its own"})
        kinds = [e.kind for e in evs]
        self.assertEqual(kinds[:3], ["agent_done", "auto", "thinking"])
        self.assertEqual(evs[1].data, {"why": "after a background agent finished", "what": "Find the parser"})
        res = evs[-1]
        self.assertEqual((res.kind, res.data.get("auto"), res.data["ok"], res.data["text"]), ("result", True, True, "done on its own"))
        self.assertFalse(d.auto)
        d.handle({"type": "result", "subtype": "success", "result": "again"})  # idle, no turn: nothing
        self.assertEqual(evs[-1], res)

    def test_history_rebuilds_it(self):
        """A transcript turn that starts with a user-role task notification: a card of kind auto when it ran a tool
        (titled by the call it names), follow-ups on the card before when it only talked."""
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "p").mkdir()
            rows = [
                {"type": "user", "message": {"role": "user", "content": "go"}},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "b1", "name": "Bash",
                                                               "input": {"command": "make", "description": "Build it", "run_in_background": True}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b1", "content": "started"}]}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "building"}]}},
                {"type": "user", "message": {"role": "user", "content": "<task-notification>\n<tool-use-id>b1</tool-use-id>\n<status>completed</status>\n<summary>Background command \"Build it\" completed (exit code 0)</summary>\n</task-notification>"},
                 "origin": {"kind": "task-notification"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "The build passed."}]}},
                {"type": "user", "message": {"role": "user", "content": "<task-notification>\n<tool-use-id>zz</tool-use-id>\n<status>failed</status>\n<summary>Agent \"Check docs\" failed</summary>\n</task-notification>"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me look."}]}},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": "/w/x"}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r1", "content": "..."}]}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fixed."}]}},
                {"type": "user", "message": {"role": "user", "content": "next"}},
            ]
            (Path(t) / "p" / "s1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            import os
            from unittest import mock
            with mock.patch.dict(os.environ, {"ORBIT_CLAUDE_PROJECTS": t}):
                hist = self.driver(lambda e: None).history()
        self.assertEqual([(h.kind, h.text) for h in hist],
                         [("", "go"), ("auto", "After a background agent failed: Check docs"), ("", "next")])
        self.assertEqual((hist[0].answer, hist[0].followups), ("building", ["The build passed."]))
        auto = hist[1]
        self.assertEqual(auto.auto, {"why": "after a background agent failed", "what": "Check docs"})
        self.assertEqual([(st["kind"], st.get("name") or st.get("text")) for st in auto.steps], [("note", "Let me look."), ("tool", "Read")])
        self.assertEqual(auto.answer, "Fixed.")


if __name__ == "__main__":
    unittest.main()
