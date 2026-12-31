"""The Codex, agy and OpenCode drivers behind the same Desk: send → card, stop, errors, paused, restart, clone — against fakes.

Run: uv run python -m unittest discover -s tests -v
"""

import json
import os
import shlex
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


class HarnessCases:
    HARNESS = ""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        py = shlex.quote(sys.executable)
        os.environ["ORBIT_CODEX_BIN"] = f"{py} {shlex.quote(str(HERE / 'fake_codex.py'))}"
        os.environ["ORBIT_AGY_BIN"] = f"{py} {shlex.quote(str(HERE / 'fake_agy.py'))}"
        os.environ["ORBIT_CODEX_SESSIONS"] = str(t / "codex" / "sessions")
        os.environ["CODEX_HOME"] = str(t / "codex")
        os.environ["ORBIT_AGY_CONVERSATIONS"] = str(t / "agy")
        os.environ["ORBIT_OPENCODE_BIN"] = f"{py} {shlex.quote(str(HERE / 'fake_opencode.py'))}"
        os.environ["ORBIT_OPENCODE_DB"] = str(t / "opencode" / "opencode.db")
        (t / "codex").mkdir()
        (t / "codex" / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "fake-5", "display_name": "Fake 5", "visibility": "list"},
            {"slug": "hidden", "display_name": "Hidden", "visibility": "hide"}]}))
        (t / "work").mkdir()
        cls.work = str((t / "work").resolve())
        cls.state = t / "state"
        cls.store = Path({"codex": os.environ["ORBIT_CODEX_SESSIONS"], "agy": os.environ["ORBIT_AGY_CONVERSATIONS"],
                          "opencode": str(t / "opencode")}.get(cls.HARNESS) or t / cls.HARNESS)
        from orbit.workspace import notes
        os.environ.pop("ORBIT_VAULT", None)
        notes.configure(str(t / "data"))
        cls._serve()

    def wait_ask(self, sid, n=1):
        """The card's n-th question for the user, once it waits."""
        def got():
            c = next((x for x in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"] if x.get("asks")), None)
            asks = (c or {}).get("asks") or []
            return asks[n - 1] if len(asks) >= n and not asks[n - 1]["done"] else None
        end = time.time() + 10
        while time.time() < end:
            v = got()
            if v:
                return v
            time.sleep(0.05)
        self.fail(f"question {n} never came")

    @classmethod
    def _serve(cls):
        from orbit.desk import Desk
        from orbit.server import make_server

        cls.desk = Desk(cls.state)
        cls.srv = make_server(0, cls.desk)
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass.port = cls.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def _unserve(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.desk.shutdown()

    @classmethod
    def tearDownClass(cls):
        cls._unserve()
        cls.tmp.cleanup()

    # ------------------------------------------------------------------ helpers
    def req(self, method, path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                   headers={"Content-Type": "application/json"},
                                   data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait_card(self, sid, cid, states, timeout=10):
        end, c = time.time() + timeout, None
        while time.time() < end:
            _, d = self.req("GET", f"/api/sessions/{sid}/cards")
            c = next((c for c in d["cards"] if c["id"] == cid), None)
            if c and c["state"] in states:
                return c
            time.sleep(0.05)
        self.fail(f"card {cid} never reached {states}: {c}")

    def new_session(self, name="t", mode="default", model=""):
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "name": name, "harness": self.HARNESS,
                                                      "mode": mode, "model": model})
        self.assertEqual(code, 200, s)
        self.assertEqual(s["harness"], self.HARNESS)
        return s

    def send(self, sid, text):
        code, c = self.req("POST", f"/api/sessions/{sid}/send", {"text": text})
        self.assertEqual(code, 200, c)
        return c

    def argv(self):
        return [json.loads(l) for l in (self.store / "argv.log").read_text().splitlines()]

    # ------------------------------------------------------------------ tests
    def test_listed_with_models(self):
        _, d = self.req("GET", "/api/harnesses")
        h = {x["id"]: x for x in d["harnesses"]}
        from orbit.desk.session import DRIVERS
        self.assertEqual(set(h), set(DRIVERS))  # (every registered one: a build may add its own)
        self.assertLessEqual({"claude", "codex", "agy", "opencode"}, set(h))  # (the built-ins at least)
        self.assertEqual(h["codex"]["label"], "Codex")
        self.assertEqual([m["value"] for m in h["codex"]["models"]], ["fake-5"])
        self.assertEqual([m["value"] for m in h["agy"]["models"]], ["fake-pro", "fake-flash"])
        self.assertEqual([m["value"] for m in h["opencode"]["models"]], ["fake/one", "fake/two"])
        self.assertEqual(h["opencode"]["modes"], ["default", "acceptEdits", "plan", "bypassPermissions"])

    def test_send_to_card(self):
        s = self.new_session()
        c = self.send(s["id"], "hello")
        self.assertEqual(c["id"], 1)
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: hello")
        self.assertEqual([(st["kind"], st["summary"], st["done"]) for st in c["steps"]], [("tool", "echo hi", True)])
        self.assertIsNotNone(c["finished"])
        _, d = self.req("GET", "/api/sessions")
        me = next(x for x in d["sessions"] if x["id"] == s["id"])
        self.assertGreater(me["context"], 0)

    def test_queue_resumes_one_conversation(self):
        s = self.new_session()
        for t in ("one", "two", "three"):
            self.send(s["id"], t)
        self.assertEqual(self.wait_card(s["id"], 3, ("completed",))["answer"], "answer: three")
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual([c["state"] for c in d["cards"]], ["completed"] * 3)
        convs = self.conversations()
        self.assertEqual(len(convs), 1, convs)  # every request went to the same harness conversation

    def test_stop_cancels_then_continues(self):
        s = self.new_session()
        self.send(s["id"], "slow")
        c = self.wait_card(s["id"], 1, ("running",))
        self.assertEqual(c["steps"][0]["kind"], "note")  # narration before the tool became a step
        self.send(s["id"], "queued behind")
        self.req("POST", f"/api/sessions/{s['id']}/stop")
        self.wait_card(s["id"], 1, ("cancelled",))
        self.assertIsNone(self.wait_card(s["id"], 2, ("cancelled",))["started"])
        # The session stays usable and keeps its conversation.
        self.send(s["id"], "after stop")
        self.assertEqual(self.wait_card(s["id"], 3, ("completed",))["answer"], "answer: after stop")
        _, d = self.req("GET", "/api/sessions")
        self.assertEqual(next(x for x in d["sessions"] if x["id"] == s["id"])["state"], "ready")
        self.assertEqual(len(self.conversations()), 1)

    def test_error(self):
        s = self.new_session()
        self.send(s["id"], "fail")
        self.assertEqual(self.wait_card(s["id"], 1, ("error",))["error"], "boom")
        self.send(s["id"], "fine")
        self.wait_card(s["id"], 2, ("completed",))

    def test_paused_then_continue(self):
        s = self.new_session()
        self.send(s["id"], "die")
        c = self.wait_card(s["id"], 1, ("paused",))
        self.assertTrue(c["error"])
        code, _ = self.req("POST", f"/api/sessions/{s['id']}/continue", {"cid": 1})
        self.assertEqual(code, 200)
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["text"], "Continue request #1 where you stopped.")
        self.assertEqual(len(self.conversations()), 1)

    def test_died_request_retries_by_itself(self):
        """Its agent died mid-request: after a short wait the request goes on by itself (Continue, automatically)."""
        from unittest import mock
        from orbit.desk import driving
        s = self.new_session("retry")
        with mock.patch.object(driving, "RETRY_WAIT", 0.2):
            self.send(s["id"], "die")
            c = self.wait_card(s["id"], 1, ("paused",))
            self.assertIn("retrying in", c["error"])
            nxt = self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual((nxt["text"], nxt.get("retry")), ("Continue request #1 where you stopped.", 1))

    def test_request_cut_off_by_a_restart_goes_on(self):
        """The server stops while a request runs: after the restart the agent is asked to go on with it."""
        s = self.new_session("cut")
        self.send(s["id"], "slow")
        self.wait_card(s["id"], 1, ("running",))
        type(self)._unserve()
        saved = {x["id"]: x for x in json.loads((self.state / "sessions.json").read_text())["sessions"]}
        self.assertTrue(saved[s["id"]].get("interrupted"))  # remembered across the restart
        type(self)._serve()
        self.desk.resume_interrupted()
        _, cards = self.req("GET", f"/api/sessions/{s['id']}/cards")
        last = cards["cards"][-1]
        self.assertIn("server restarted", last["text"])
        self.wait_card(s["id"], last["id"], ("completed",))
        self.assertFalse(self.desk.sessions[s["id"]].interrupted)

    def test_history_survives_restart(self):
        s = self.new_session("keep")
        self.send(s["id"], "remember me")
        self.wait_card(s["id"], 1, ("completed",))
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual(d["cards"][0]["text"], "remember me")  # the [orbit] line is not part of the card
        self.assertEqual(d["cards"][0]["answer"], "answer: remember me")
        self.assertEqual(d["cards"][0]["steps"][0]["summary"], "echo hi")
        c = self.send(s["id"], "again")
        self.assertEqual(c["id"], 2)
        self.wait_card(s["id"], 2, ("completed",))
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual([c["text"] for c in d["cards"]], ["remember me", "again"])
        self.assertEqual(len(self.conversations()), 1)

    def test_clone_keeps_cards(self):
        s = self.new_session("src")
        self.send(s["id"], "before clone")
        self.wait_card(s["id"], 1, ("completed",))
        _, c = self.req("POST", f"/api/sessions/{s['id']}/clone")
        self.send(c["id"], "in the clone")
        self.wait_card(c["id"], 2, ("completed",))
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{c['id']}/cards")
        self.assertEqual([x["text"] for x in d["cards"]], ["before clone", "in the clone"])

    def test_mode_and_model_flags(self):
        s = self.new_session(mode="plan", model="m-1")
        self.send(s["id"], "flags")
        self.wait_card(s["id"], 1, ("completed",))
        a = self.argv()[-1]
        self.assertIn("m-1", a)
        self.assertIn("read-only" if self.HARNESS == "codex" else "plan", a)

    def inputs(self):
        f = self.store / "inputs.log"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def setUp(self):
        self.mark = len(self.inputs())

    def conversations(self):
        """The harness conversations this test's requests went to (as the fake recorded them)."""
        return {x.get("thread") or x.get("conv") for x in self.inputs()[self.mark:]}


class CodexTest(HarnessCases, unittest.TestCase):
    """Codex on `codex app-server`: one long-lived process per session, requests as turns (JSON-RPC)."""
    HARNESS = "codex"

    def rpc(self, method=None):
        f = self.store / "rpc.log"
        rows = [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []
        return [r for r in rows if method is None or r["method"] == method]

    def pids(self, thread):
        return {x["pid"] for x in self.inputs()[self.mark:] if x.get("thread") == thread and "text" in x}

    def thread_of(self, sid):
        return self.desk.get(sid).driver.linked()

    def wait_for(self, check, timeout=10, what="it"):
        end = time.time() + timeout
        while time.time() < end:
            v = check()
            if v:
                return v
            time.sleep(0.05)
        self.fail(f"{what} never happened")

    def test_side_question_and_settings_in_place(self):
        """A side question: thread/sample as of the last finished turn, nothing added (no card, no turn). The model,
        the effort and a mode go with the next turn/start, no restart; "default" (the user's own config) restarts."""
        s = self.new_session(mode="bypassPermissions")
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/sidequestion", {"question": "how far?"})[0], 400)  # (no turn yet)
        self.send(s["id"], "one")
        self.wait_card(s["id"], 1, ("completed",))
        code, r = self.req("POST", f"/api/sessions/{s['id']}/sidequestion", {"question": "how far?"})
        self.assertEqual((code, r.get("answer")), (200, "sample: how far?"), r)
        self.assertEqual(len(self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"]), 1)
        self.assertEqual(self.rpc("thread/sample")[-1]["params"]["expectedTurnId"], self.desk.get(s["id"]).driver._last_turn)
        procs = len(self.argv())
        self.req("POST", f"/api/sessions/{s['id']}/model", {"model": "gpt-x", "effort": "low"})
        self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "plan"})
        self.send(s["id"], "two")
        self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(len(self.argv()), procs)  # (no restart)
        t = self.rpc("turn/start")[-1]["params"]
        self.assertEqual((t.get("model"), t.get("effort"), t.get("sandboxPolicy"), t.get("approvalPolicy")),
                         ("gpt-x", "low", {"type": "readOnly"}, "never"))
        self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "default"})
        self.wait_for(lambda: len(self.argv()) > procs, what="the restart for default")

    def test_command_shape(self):
        """One `codex app-server` per session: both requests are turns on its one thread, in one process."""
        s = self.new_session(mode="bypassPermissions")
        self.send(s["id"], "one")
        self.wait_card(s["id"], 1, ("completed",))
        self.send(s["id"], "two")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: two")
        self.assertEqual(self.argv()[-1], ["app-server", "--listen", "stdio://"])
        th = self.thread_of(s["id"])
        self.assertTrue(th)
        self.assertEqual(len(self.pids(th)), 1)  # one spawn, two requests
        start = next(r for r in self.rpc("thread/start") if r["pid"] in self.pids(th))
        self.assertEqual((start["params"]["sandbox"], start["params"]["approvalPolicy"]), ("danger-full-access", "never"))
        self.assertEqual(len([r for r in self.rpc("turn/start") if r["params"]["threadId"] == th]), 2)

    def runtime_config(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"CODEX_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        config = Path(tmp.name) / "config.toml"
        config.write_text('[mcp_servers.control]\ncommand = "version-one"\n')
        return config

    def test_runtime_update_resumes_without_replaying_or_affecting_another_session(self):
        config = self.runtime_config()
        s = self.new_session("updated runtime")
        other = self.new_session("left running")
        self.send(s["id"], "one")
        self.wait_card(s["id"], 1, ("completed",))
        other_proc = self.desk.get(other["id"]).driver.proc
        thread = self.thread_of(s["id"])
        config.write_text('[mcp_servers.control]\ncommand = "version-two"\n')
        self.send(s["id"], "two")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: two")
        self.assertEqual(self.thread_of(s["id"]), thread)
        self.assertEqual(len(self.pids(thread)), 2)
        self.assertEqual(len([r for r in self.inputs()[self.mark:] if r.get("thread") == thread]), 2)
        self.assertIs(self.desk.get(other["id"]).driver.proc, other_proc)
        self.assertIsNone(other_proc.poll())
        self.send(s["id"], "three")
        self.wait_card(s["id"], 3, ("completed",))
        self.assertEqual(len(self.pids(thread)), 2)  # not a restart every turn

    def test_runtime_update_waits_for_a_running_request_and_preserves_its_queue(self):
        config = self.runtime_config()
        s = self.new_session("queued runtime")
        self.send(s["id"], "slow 0.6")
        self.wait_for(lambda: self.desk.get(s["id"]).driver._turn, what="the running turn")
        proc = self.desk.get(s["id"]).driver.proc
        config.write_text('[mcp_servers.control]\ncommand = "version-two"\n')
        self.send(s["id"], "after")
        self.assertIsNone(proc.poll())
        self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["state"], "completed")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: after")
        self.assertEqual(len(self.pids(self.thread_of(s["id"]))), 2)

    def test_runtime_update_does_not_kill_background_work(self):
        config = self.runtime_config()
        with mock.patch.dict(os.environ, {"FAKE_BG_END": "1.5"}):
            s = self.new_session("background runtime")
            self.send(s["id"], "bgterm")
            self.wait_card(s["id"], 1, ("completed",))
            config.write_text('[mcp_servers.control]\ncommand = "version-two"\n')
            self.send(s["id"], "while background runs")
            self.wait_card(s["id"], 2, ("completed",))
            self.assertEqual(len(self.pids(self.thread_of(s["id"]))), 1)
            self.wait_for(lambda: not self.desk.get(s["id"]).driver._cmds, what="background completion")
            self.send(s["id"], "after background")
            self.wait_card(s["id"], 3, ("completed",))
            self.assertEqual(len(self.pids(self.thread_of(s["id"]))), 2)

    def test_control_failure_refreshes_only_once_and_preserves_diagnostics_on_handoff(self):
        self.runtime_config()
        s = self.new_session("control recovery")
        self.send(s["id"], "controlfail")
        card = self.wait_card(s["id"], 1, ("completed",))
        failed = next(st for st in card["steps"] if st["id"] == "control-fail")
        self.assertTrue(failed["error"])
        self.assertIn("no request is retried", failed["result"])
        driver = self.desk.get(s["id"]).driver
        self.assertTrue(driver.checkpoint()["control_failure"])
        self.send(s["id"], "controlfail")
        card = self.wait_card(s["id"], 2, ("completed",))
        failed = next(st for st in card["steps"] if st["id"] == "control-fail")
        self.assertIn("already refreshed", failed["result"])
        self.send(s["id"], "three")
        self.wait_card(s["id"], 3, ("completed",))
        self.assertEqual(len(self.pids(self.thread_of(s["id"]))), 2)
        self.assertEqual(len([r for r in self.inputs()[self.mark:] if r.get("thread") == self.thread_of(s["id"])]), 3)
        restored = type(driver)(session_id="restored", cwd=self.work, model="", mode="default", emit=lambda ev: None,
                                resume=True, state_dir=str(self.state))
        restored.restore(driver.checkpoint())
        self.assertEqual(restored._control_retry_stamp, driver._control_retry_stamp)

    def test_mode_and_model_flags(self):
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "flags", "harness": "codex", "mode": "plan",
                                                      "model": "m-1", "effort": "high"})
        self.assertEqual(code, 200, s)
        self.send(s["id"], "flags")
        self.wait_card(s["id"], 1, ("completed",))
        th = self.thread_of(s["id"])
        start = [r for r in self.rpc("thread/start") if r["pid"] in self.pids(th)][-1]["params"]
        self.assertEqual((start["model"], start["sandbox"], start["approvalPolicy"], start["cwd"]),
                         ("m-1", "read-only", "never", self.work))
        turn = [r for r in self.rpc("turn/start") if r["params"]["threadId"] == th][-1]["params"]
        self.assertEqual(turn["effort"], "high")
        _, d = self.req("GET", "/api/sessions")
        self.assertEqual(next(x for x in d["sessions"] if x["id"] == s["id"])["model_seen"], "m-1")  # info: the thread's model

    def test_stop_interrupts_the_turn(self):
        """Stop is turn/interrupt for the running turn; the process stays and takes the next request."""
        s = self.new_session()
        self.send(s["id"], "slow")
        self.wait_card(s["id"], 1, ("running",))
        self.req("POST", f"/api/sessions/{s['id']}/stop")
        self.wait_card(s["id"], 1, ("cancelled",))
        th = self.thread_of(s["id"])
        self.assertEqual([r["params"]["threadId"] for r in self.rpc("turn/interrupt")][-1], th)
        self.send(s["id"], "after")
        self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(len(self.pids(th)), 1)

    def test_steer_joins_the_running_turn(self):
        """A message sent mid-turn is turn/steer: the same card, no new request; history keeps it on that card."""
        s = self.new_session("steer")
        self.send(s["id"], "slow")
        self.wait_card(s["id"], 1, ("running",))
        code, r = self.req("POST", f"/api/sessions/{s['id']}/steer", {"text": "also this"})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["steered"])
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "steered: also this")
        self.assertEqual([x["text"] for x in c["steers"]], ["also this"])
        steer = self.rpc("turn/steer")[-1]["params"]
        self.assertEqual(steer["threadId"], self.thread_of(s["id"]))
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{s['id']}/cards")
        self.assertEqual([x["text"] for x in d["cards"]], ["slow"])
        self.assertEqual([x["text"] for x in d["cards"][0]["steers"]], ["also this"])

    def test_subagent_outlives_its_turn(self):
        """The app-server reports subagents. One still at work when the turn ends is a background step; it reports
        later on the same process (agent_done with its last words). Rebuilt from the rollouts, the same."""
        s = self.new_session("subs")
        os.environ["FAKE_SUB_PAUSE"] = "1.5"
        try:
            self.send(s["id"], "subagents please")
            c = self.wait_card(s["id"], 1, ("completed",))
            ag = {st["agent"]: st for st in c["steps"] if st.get("agent")}
            self.assertEqual(set(ag), {"checker", "straggler"})
            self.assertEqual((ag["checker"]["done"], ag["checker"]["error"], ag["checker"]["result"]),
                             (True, False, "checker: all good"))
            self.assertEqual([x["name"] for x in ag["checker"]["sub"] if x["kind"] == "tool"], ["Bash"])
            self.assertEqual((ag["straggler"]["done"], ag["straggler"].get("background")), (False, True))  # it runs on
            self.assertEqual(ag["straggler"]["sub"][0]["summary"], "sleep 600")

            def reported():
                cc = self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"][0]
                st = next(x for x in cc["steps"] if x.get("agent") == "straggler")
                return st if st["done"] else None
            st = self.wait_for(reported, what="the straggler's report")
        finally:
            os.environ.pop("FAKE_SUB_PAUSE", None)
        self.assertEqual((st["error"], st.get("lost"), st["result"]), (False, None, "straggler: done at last"))
        self.assertTrue(all(x["done"] for x in st["sub"]))
        self.assertIn("keep running after your turn ends", (self.store / "inputs.log").read_text())
        drv = self.desk.get(s["id"]).driver
        hist, _ = drv._cards(drv.rollout())
        hg = {x["agent"]: x for x in hist[-1].steps if x.get("agent")}
        self.assertEqual((hg["straggler"]["result"], hg["straggler"].get("lost")), ("straggler: done at last", None))
        self.assertEqual(hg["checker"]["result"], "checker: all good")

    def test_a_terminal_running_on_is_a_background_command(self):
        """A command in a terminal of its own (unified exec) that the model polls and that outlives its turn: a
        background step with its process (the session's `bg_commands`), its output's end readable while it runs (kept
        from the deltas), done when its item completes, a turn later, with no second step."""
        s = self.new_session("bgterm")
        os.environ["FAKE_BG_END"] = "1.5"
        try:
            self.send(s["id"], "bgterm please")
            c = self.wait_card(s["id"], 1, ("completed",))
            st = next(x for x in c["steps"] if x["id"] == "exec-bg")
            self.assertEqual((st["done"], st.get("background"), st.get("task")), (False, True, "777"))
            self.assertEqual(st.get("cmd"), "pytest -q")  # (its whole command, without the shell that runs it)
            sess = next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == s["id"])
            self.assertEqual(sess["bg_commands"], 1)
            self.assertEqual(self.req("GET", f"/api/sessions/{s['id']}/bgout?step=exec-bg")[1]["tail"], "collected 3 items\n")

            def ended():
                cc = self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"][0]
                x = next(y for y in cc["steps"] if y["id"] == "exec-bg")
                return cc if x["done"] else None
            cc = self.wait_for(ended, what="the command's end")
        finally:
            os.environ.pop("FAKE_BG_END", None)
        st = next(x for x in cc["steps"] if x["id"] == "exec-bg")
        self.assertEqual((st["error"], st["status"]), (False, "completed"))
        self.assertEqual(sum(1 for x in cc["steps"] if x["id"] == "exec-bg"), 1)
        self.assertEqual(len(self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"]), 1)  # (no card of its own)

    def test_subagent_lost_when_its_process_goes(self):
        """A background subagent still at work when the session's process ends (a restart) is marked lost."""
        s = self.new_session("lost")
        os.environ["FAKE_SUB_PAUSE"] = "60"
        try:
            self.send(s["id"], "subagents please")
            self.wait_card(s["id"], 1, ("completed",))
            self.req("POST", f"/api/sessions/{s['id']}/restart")
        finally:
            os.environ.pop("FAKE_SUB_PAUSE", None)
        c = self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"][0]
        st = next(x for x in c["steps"] if x.get("agent") == "straggler")
        self.assertEqual((st["done"], st["error"], st.get("lost")), (True, True, True))

    def test_resume_after_restart(self):
        """A restarted session's new process resumes its thread (thread/resume), and so does a thread the exec mode
        created (the same store)."""
        s = self.new_session("resume")
        self.send(s["id"], "first")
        self.wait_card(s["id"], 1, ("completed",))
        th = self.thread_of(s["id"])
        self.req("POST", f"/api/sessions/{s['id']}/restart")
        self.send(s["id"], "second")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: second")
        self.assertEqual(self.rpc("thread/resume")[-1]["params"]["threadId"], th)
        self.assertEqual(len(self.pids(th)), 2)
        self.assertEqual(self.conversations(), {th})
        os.environ["ORBIT_CODEX_EXEC"] = "1"  # a session whose thread `codex exec` started
        try:
            e = self.new_session("from exec")
            self.send(e["id"], "by exec")
            self.wait_card(e["id"], 1, ("completed",))
            self.assertEqual(self.argv()[-1][:2], ["exec", "--json"])
        finally:
            os.environ.pop("ORBIT_CODEX_EXEC")
        eth = self.thread_of(e["id"])
        self.req("POST", f"/api/sessions/{e['id']}/restart")
        self.send(e["id"], "by app-server")
        self.wait_card(e["id"], 2, ("completed",))
        self.assertEqual(self.rpc("thread/resume")[-1]["params"]["threadId"], eth)
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{e['id']}/cards")
        self.assertEqual([x["text"] for x in d["cards"]], ["by exec", "by app-server"])

    def test_approvals_by_mode_or_asked(self):
        """What the mode allows is answered at once (bypassPermissions: everything here); anything else is asked on
        the request's card and the user's answer goes back (default: allow the command, deny the edit); with no answer
        in time, the old answer by mode (acceptEdits: the command declined, the edit allowed at once)."""
        from orbit.drivers import base as process  # (the ask machinery: any Driver)
        s = self.new_session("approve bypass", mode="bypassPermissions")
        self.send(s["id"], "approve")
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: cmd=accept file=accept")
        self.assertFalse(c.get("asks"))  # (nothing asked)
        # default: both asked; the user answers on the card
        s = self.new_session("approve default", mode="default")
        self.send(s["id"], "approve")
        a = self.wait_ask(s["id"], 1)
        self.assertEqual((a["kind"], a["title"], a["default"]), ("command", "Run this command?", "decline"))
        self.assertIn("$ rm -rf /tmp/x", a["detail"])
        self.assertEqual([o["label"] for o in a["options"]], ["Allow once", "Allow for this session", "Deny"])
        self.assertIn("Run this command?", self.desk.get(s["id"]).attention)  # (the session's attention mark)
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "accept"})[0], 200)
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "accept"})[0], 409)  # (once)
        b = self.wait_ask(s["id"], 2)
        self.assertEqual(b["kind"], "edit")
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": b["id"], "option": "decline"})
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: cmd=accept file=decline")
        self.assertEqual([(x["answer"], x["by"]) for x in c["asks"]], [("Allow once", "user"), ("Deny", "user")])
        self.assertEqual(self.desk.get(s["id"]).attention, "")
        # acceptEdits: the command asked, no answer in time → declined as before; the edit allowed at once
        process.ASK_TIMEOUT_S, old = 1.0, process.ASK_TIMEOUT_S
        try:
            s = self.new_session("approve edits", mode="acceptEdits")
            self.send(s["id"], "approve")
            c = self.wait_card(s["id"], 1, ("completed",))
        finally:
            process.ASK_TIMEOUT_S = old
        self.assertEqual(c["answer"], "answer: cmd=decline file=accept")
        self.assertEqual([(x["kind"], x["answer"], x["by"]) for x in c["asks"]], [("command", "Deny", "timeout")])
        answers = [json.loads(l) for l in (self.store / "answers.log").read_text().splitlines()]
        self.assertEqual(answers[-1]["ask"], {"answers": {}})  # (no questions: answered at once)

    def test_the_agents_questions_are_asked(self):
        """request_user_input: each question asked in turn (its options as buttons; one that allows its own answer
        takes typed text); the answers go back together."""
        s = self.new_session("questions")
        self.send(s["id"], "askq")
        a = self.wait_ask(s["id"], 1)
        self.assertEqual((a["kind"], a["title"]), ("question", "Which database?"))
        self.assertEqual([o["label"] for o in a["options"]], ["Postgres", "SQLite"])
        self.assertIn("SQLite: a file", a["detail"])
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "1"})
        b = self.wait_ask(s["id"], 2)
        self.assertTrue(b["text"])
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": b["id"], "text": "orbit-db"})
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(json.loads(c["answer"][len("answer: "):]),
                         {"answers": {"db": {"answers": ["SQLite"]}, "name": {"answers": ["orbit-db"]}}})

    def test_falls_back_to_exec(self):
        """A codex without a working `app-server` (it exits at once): the session runs on `codex exec`."""
        from orbit.drivers.codex import CodexDriver
        os.environ["FAKE_CODEX_NO_APP"] = "1"
        try:
            s = self.new_session("old codex")
            self.send(s["id"], "hello")
            self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "answer: hello")
            self.assertEqual(self.argv()[-1][:2], ["exec", "--json"])
            self.assertFalse(self.desk.get(s["id"]).driver.steers)
        finally:
            os.environ.pop("FAKE_CODEX_NO_APP")
            CodexDriver._no_app.clear()


class CodexExecTest(HarnessCases, unittest.TestCase):
    """Codex on `codex exec --json`, one process per request (ORBIT_CODEX_EXEC=1, and the fallback)."""
    HARNESS = "codex"

    @classmethod
    def setUpClass(cls):
        os.environ["ORBIT_CODEX_EXEC"] = "1"
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        os.environ.pop("ORBIT_CODEX_EXEC", None)

    def test_command_shape(self):
        s = self.new_session(mode="bypassPermissions")
        self.send(s["id"], "one")
        self.wait_card(s["id"], 1, ("completed",))
        self.send(s["id"], "two")
        self.wait_card(s["id"], 2, ("completed",))
        first, second = self.argv()[-2:]
        self.assertEqual(first[:5], ["exec", "--json", "--skip-git-repo-check", "-C", self.work])
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", first)
        self.assertEqual(first[-1], "-")
        self.assertEqual(second[-3], "resume")

    def test_subagents_from_the_rollouts(self):
        """Codex's subagents (only in its rollouts, not in `exec --json`): live, each is an Agent step with its steps;
        one that reported has its report; one still at work when the turn ends is marked ended with it. The [orbit]
        line tells Codex to wait for them. Rebuilt from the rollouts, the same."""
        s = self.new_session()
        os.environ["FAKE_SUB_PAUSE"] = "1.2"
        try:
            self.send(s["id"], "subagents please")
            end, seen = time.time() + 8, None
            while time.time() < end and not seen:  # live: the straggler at work while the request runs
                c = self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"][0]
                seen = next((st for st in c["steps"] if st.get("agent") == "straggler" and st.get("sub") and not st["done"]), None)
                time.sleep(0.05)
            self.assertIsNotNone(seen, "the straggler was never shown at work")
            self.assertEqual(seen["sub"][0]["name"], "Bash")
            c = self.wait_card(s["id"], 1, ("completed",))
        finally:
            os.environ.pop("FAKE_SUB_PAUSE", None)
        ag = {st["agent"]: st for st in c["steps"] if st.get("agent")}
        self.assertEqual(set(ag), {"checker", "straggler"})
        self.assertEqual((ag["checker"]["done"], ag["checker"]["error"], ag["checker"]["result"]), (True, False, "checker: all good"))
        self.assertEqual([x["name"] for x in ag["checker"]["sub"] if x["kind"] == "tool"], ["Bash"])
        self.assertEqual((ag["straggler"]["done"], ag["straggler"]["error"], ag["straggler"].get("lost")), (True, True, True))
        self.assertIn("one process per request", ag["straggler"]["result"])
        self.assertIn("wait for them (wait_agent)", (self.store / "inputs.log").read_text())
        drv = self.desk.get(s["id"]).driver
        hist, _ = drv._cards(drv.rollout())
        hg = {st["agent"]: st for st in hist[-1].steps if st.get("agent")}
        self.assertEqual(hg["checker"]["result"], "checker: all good")
        self.assertTrue(hg["straggler"].get("lost"))


class AgyTest(HarnessCases, unittest.TestCase):
    HARNESS = "agy"

    def test_a_fork_carries_the_conversation(self):
        """agy cannot fork: the fork's first request carries the conversation so far (once), which the card and the
        rebuilt history never show."""
        s = self.new_session("src")
        self.send(s["id"], "remember the word kumquat")
        self.wait_card(s["id"], 1, ("completed",))
        _, f = self.req("POST", f"/api/sessions/{s['id']}/fork")
        self.assertEqual((f["name"], f["harness"]), ("src (fork)", "agy"))
        self.send(f["id"], "what was the word?")
        self.wait_card(f["id"], 2, ("completed",))
        self.send(f["id"], "and again")
        self.wait_card(f["id"], 3, ("completed",))
        sent = [x["text"] for x in self.inputs()[self.mark:]]
        first = next(t for t in sent if "what was the word?" in t)
        self.assertIn("[orbit-fork]", first)
        self.assertIn("remember the word kumquat", first)
        self.assertIn("answer: remember the word kumquat", first)
        self.assertNotIn("[orbit-fork]", next(t for t in sent if "and again" in t))  # once only
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{f['id']}/cards")
        self.assertEqual([x["text"] for x in d["cards"]], ["remember the word kumquat", "what was the word?", "and again"])


class OpenCodeTest(HarnessCases, unittest.TestCase):
    """OpenCode on `opencode serve`: one HTTP server per session (its own port and password), events over SSE."""
    HARNESS = "opencode"

    def test_a_fork_into_another_harness_hands_over(self):
        """Fork into another harness (this one out of quota, say): a new session there, nothing copied and no
        harness fork; its first request, sent at once, points at the source's turns and asks it to report and wait."""
        code, src = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "src", "harness": "agy"})
        self.assertEqual(code, 200, src)
        self.send(src["id"], "remember the word kumquat")
        self.wait_card(src["id"], 1, ("completed",))
        code, f = self.req("POST", f"/api/sessions/{src['id']}/fork", {"harness": "opencode"})
        self.assertEqual(code, 200, f)
        self.assertEqual((f["name"], f["harness"], f["fork_from"], f.get("fork_harness")),
                         ("src (OpenCode)", "opencode", src["id"], "agy"))
        c = self.wait_card(f["id"], 1, ("completed",))
        self.assertIn(f"orbit-agent history {src['id']} --last 50", c["text"])
        self.assertIn("wait for my instructions", c["text"])  # (in English: an English agent answered a Chinese hand-over in Chinese)
        sent = next(x for x in self.inputs()[self.mark:] if "orbit-agent history" in x["text"])
        self.assertNotIn("[orbit-fork]", sent["text"])  # (the turns are read, not carried)
        self.assertNotIn("kumquat", sent["text"])
        self.assertEqual(self.req("POST", f"/api/sessions/{src['id']}/fork", {"harness": "nope"})[0], 400)
        type(self)._unserve()
        type(self)._serve()
        _, d = self.req("GET", f"/api/sessions/{f['id']}/cards")
        self.assertEqual([x["id"] for x in d["cards"]], [1])
        self.assertIn("orbit-agent history", d["cards"][0]["text"])

    def http(self):
        f = self.store / "http.log"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def drv(self, sid):
        return self.desk.get(sid).driver

    def oc(self, sid, method, path, body=None):
        """A call to the session's OpenCode server, as its own TUI (⌘T) makes them."""
        d = self.drv(sid)
        r = urllib.request.Request(d.base + path, method=method, headers=d._headers(),
                                   data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(r, timeout=10) as resp:
            return json.loads(resp.read() or b"null")

    def session(self, sid):
        return next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)

    def wait_for(self, check, timeout=10, what="it"):
        end = time.time() + timeout
        while time.time() < end:
            v = check()
            if v:
                return v
            time.sleep(0.05)
        self.fail(f"{what} never happened")

    def test_command_shape(self):
        """One `opencode serve` per session, password-protected: both requests go to its one OpenCode session."""
        s = self.new_session()
        self.send(s["id"], "one")
        self.wait_card(s["id"], 1, ("completed",))
        self.send(s["id"], "two")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "answer: two")
        conv = self.drv(s["id"]).linked()
        self.assertTrue(conv.startswith("ses_"))
        got = [x for x in self.inputs()[self.mark:] if x["conv"] == conv]
        self.assertEqual(len({x["pid"] for x in got}), 1)  # one process, two requests
        argv = [json.loads(l) for l in (self.store / "argv.log").read_text().splitlines()]
        self.assertEqual(next(a["argv"] for a in argv if a["pid"] == got[0]["pid"]),
                         ["serve", "--hostname", "127.0.0.1", "--port", "0"])
        self.assertEqual([x["path"] for x in self.http() if x["pid"] == got[0]["pid"] and x["path"].endswith("/prompt")],
                         [f"/api/session/{conv}/prompt"] * 2)
        self.assertTrue(self.drv(s["id"]).password)
        d = self.drv(s["id"])
        with self.assertRaises(urllib.error.HTTPError) as e:  # (no password, no entry)
            urllib.request.urlopen(d.base + "/api/session/active", timeout=5)
        self.assertEqual(e.exception.code, 401)

    def test_mode_and_model_flags(self):
        """The model (provider/model) and plan mode's agent are set on the OpenCode session (POST /api/session/:id/model,
        /agent) before its requests; a model without a provider is refused."""
        s = self.new_session(mode="plan", model="fake/two")
        self.send(s["id"], "flags")
        self.wait_card(s["id"], 1, ("completed",))
        last = self.inputs()[-1]
        self.assertEqual((last["model"], last["agent"]), ("fake/two", "plan"))
        self.assertEqual(self.session(s["id"])["model_seen"], "fake/two")
        b = self.new_session(model="two")
        self.send(b["id"], "flags")
        self.assertIn("provider/model", self.wait_card(b["id"], 1, ("error",))["error"])

    def test_stop_aborts_the_session(self):
        """Stop is POST /api/session/:id/interrupt; the server stays and takes the next request."""
        s = self.new_session()
        self.send(s["id"], "slow")
        self.wait_card(s["id"], 1, ("running",))
        self.req("POST", f"/api/sessions/{s['id']}/stop")
        c = self.wait_card(s["id"], 1, ("cancelled",))
        self.assertEqual([(x["name"], x["error"]) for x in c["steps"] if x.get("kind") == "tool"], [("Bash", True)])  # (cut short)
        conv = self.drv(s["id"]).linked()
        self.assertIn(f"/api/session/{conv}/interrupt", [x["path"] for x in self.http()])
        self.send(s["id"], "after")
        self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(len({x["pid"] for x in self.inputs()[self.mark:] if x["conv"] == conv}), 1)

    def test_permissions_by_mode(self):
        """bypassPermissions answers every ask, acceptEdits the edit ones; any other is asked on the request's card and
        waits in the terminal too (⌘T: `opencode attach`), with the session's attention mark saying what it asks:
        answered in the terminal, the card says so; answered on the card, OpenCode gets it."""
        for mode, text in (("bypassPermissions", "ask"), ("acceptEdits", "edit")):
            s = self.new_session(f"perm {mode}", mode=mode)
            self.send(s["id"], text)
            self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "answer: allowed", mode)
        s = self.new_session("perm ask", mode="acceptEdits")
        self.send(s["id"], "ask")
        att = self.wait_for(lambda: self.session(s["id"])["attention"], what="the attention mark")
        self.assertEqual(att, "Allow shell?")
        a = self.wait_ask(s["id"])
        self.assertEqual(([o["id"] for o in a["options"]], a["detail"]), (["once", "always", "reject"], "rm -rf build"))
        me = self.session(s["id"])
        self.assertTrue(me["terminal"])
        d = self.drv(s["id"])
        self.assertEqual(d.terminal[-4:], ["--server", d.base, "--session", d.conv])  # (2.x: no attach; the TUI on this server)
        self.assertNotIn(d.password, " ".join(d.terminal))  # (ps shows argv: the password is in ⌘T's environment)
        self.assertEqual(d.terminal_env, {"OPENCODE_SERVER_PASSWORD": d.password})
        ask = self.oc(s["id"], "GET", f"/api/session/{d.conv}/permission")["data"][0]
        self.oc(s["id"], "POST", f"/api/session/{d.conv}/permission/{ask['id']}/reply", {"decision": "reject"})  # (answered in its TUI)
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: refused")
        self.assertEqual(self.session(s["id"])["attention"], "")
        self.assertEqual([(x["done"], x["by"]) for x in c["asks"]], [(True, "elsewhere")])
        # answered on the card
        s = self.new_session("perm card", mode="default")
        self.send(s["id"], "ask")
        a = self.wait_ask(s["id"])
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "once"})[0], 200)
        self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "answer: allowed")

    def test_question_waits_in_the_terminal(self):
        s = self.new_session("question", mode="bypassPermissions")
        self.send(s["id"], "question")
        self.assertEqual(self.wait_for(lambda: self.session(s["id"])["attention"], what="the attention mark"), "Which color?")
        conv = self.drv(s["id"]).conv
        form = self.oc(s["id"], "GET", f"/api/session/{conv}/form")["data"][0]  # (the question, as its TUI shows it)
        self.oc(s["id"], "POST", f"/api/session/{conv}/form/{form['id']}/reply", {"answer": {"q0": "blue"}})
        self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "answer: blue")
        self.assertEqual(self.session(s["id"])["attention"], "")
        # answered on the card: its option
        s = self.new_session("question card", mode="bypassPermissions")
        self.send(s["id"], "question")
        a = self.wait_ask(s["id"])
        self.assertEqual([o["label"] for o in a["options"]], ["red", "blue"])
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": a["id"], "option": "0"})
        self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "answer: red")

    def test_subagent_under_its_step(self):
        """A subagent call is an Agent step; its child session's steps and words go under it, its report (the child's
        last words) is the result. Rebuilt from OpenCode's store, the same."""
        s = self.new_session("task")
        self.send(s["id"], "task")
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: task")
        ag = next(st for st in c["steps"] if st.get("agent"))
        self.assertEqual((ag["agent"], ag["name"], ag["summary"], ag["result"], ag["done"], ag["error"]),
                         ("checker", "Task", "check things", "checker: all good", True, False))
        self.assertEqual([(x["kind"], x.get("name") or x.get("text")) for x in ag["sub"]],
                         [("tool", "Bash"), ("note", "checker: all good")])
        h = self.drv(s["id"]).history()[-1]
        hg = next(st for st in h.steps if st.get("agent"))
        self.assertEqual((hg["result"], [x["summary"] for x in hg["sub"]]), ("checker: all good", ["make test", "checker: all good"]))

    def test_commands_and_compact(self):
        """A request naming one of OpenCode's commands runs it (POST /api/session/:id/command); /compact compacts
        (POST /api/session/:id/compact)."""
        s = self.new_session("cmds")
        self.send(s["id"], "hello")
        self.wait_card(s["id"], 1, ("completed",))
        self.assertIn("review", self.session(s["id"])["commands"])
        self.send(s["id"], "/review src/app.py")
        self.assertEqual(self.wait_card(s["id"], 2, ("completed",))["answer"], "ran review: src/app.py")
        self.send(s["id"], "/compact")
        self.wait_card(s["id"], 3, ("completed",))
        self.assertEqual(self.session(s["id"])["compactions"], 1)
        conv = self.drv(s["id"]).linked()
        self.assertEqual([x["path"] for x in self.http() if x["path"].startswith(f"/api/session/{conv}/") and
                          x["method"] == "POST"][-2:], [f"/api/session/{conv}/command", f"/api/session/{conv}/compact"])

    def test_resume_an_opencode_session(self):
        """OpenCode's own sessions are offered to resume (read-only from its store); attached, the history shows
        and the next request continues that session."""
        from orbit.drivers.opencode import conversations
        s = self.new_session("elsewhere")
        self.send(s["id"], "started elsewhere")
        self.wait_card(s["id"], 1, ("completed",))
        conv = self.drv(s["id"]).linked()
        row = next(x for x in conversations(50) if x["id"] == conv)
        self.assertEqual((row["harness"], row["first"], row["cwd"]), ("opencode", "started elsewhere", self.work))
        self.desk.external(50)  # (OpenCode's list is asked for in the background)
        self.wait_for(lambda: "opencode" in self.desk.external_index.rows, what="OpenCode's list")
        self.assertNotIn(conv, [x["id"] for x in self.desk.external(50)])  # (Orbit's own: linked)
        self.req("POST", f"/api/sessions/{s['id']}/close")
        a = self.desk.attach("opencode", conv, self.work, name="resumed")
        _, d = self.req("GET", f"/api/sessions/{a['id']}/cards")
        self.assertEqual([(x["text"], x["answer"]) for x in d["cards"]], [("started elsewhere", "answer: started elsewhere")])
        c = self.send(a["id"], "and on")
        self.wait_card(a["id"], c["id"], ("completed",))
        self.assertEqual(self.inputs()[-1]["conv"], conv)


if __name__ == "__main__":
    unittest.main()


class AcpTest(HarnessCases, unittest.TestCase):
    """A configured ACP agent (drivers/acp.py, Req #72) through every harness case, on tests/fake_acp.py."""
    HARNESS = "fakeacp"

    @classmethod
    def setUpClass(cls):
        cls.acp_tmp = tempfile.TemporaryDirectory()
        a = Path(cls.acp_tmp.name)
        py = shlex.quote(sys.executable)
        (a / "agents.json").write_text(json.dumps([
            {"id": "fakeacp", "label": "Fake ACP", "command": [sys.executable, str(HERE / "fake_acp.py")], "model_flag": "--model",
             "models": ["m-1", {"value": "m-2", "label": "Model Two"}], "modes": {"plan": "plan-mode", "bypassPermissions": "yolo"}},
            {"id": "claude", "command": ["x"]}, {"id": "Bad Id", "command": ["x"]}, {"id": "nocmd"}]))
        os.environ["ORBIT_ACP_AGENTS"] = str(a / "agents.json")
        os.environ["FAKE_ACP_STORE"] = str(a / "store")
        super().setUpClass()
        cls.store = a / "store"

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        for k in ("ORBIT_ACP_AGENTS", "FAKE_ACP_STORE"):
            os.environ.pop(k, None)
        from orbit.desk.session import DRIVERS
        from orbit.drivers import acp
        acp.register(DRIVERS)  # (its agents gone again)
        cls.acp_tmp.cleanup()

    def ask_on(self, sid, cid):
        """Card cid's question, once it waits."""
        end = time.time() + 10
        while time.time() < end:
            c = next((x for x in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"] if x["id"] == cid), {})
            q = next((a for a in c.get("asks") or [] if not a["done"]), None)
            if q:
                return q
            time.sleep(0.05)
        self.fail(f"card {cid} asked nothing")

    def messages(self, method):
        f = self.store / "messages.log"
        return [m for m in (json.loads(l) for l in f.read_text().splitlines()) if m.get("method") == method]

    def test_grok_comes_when_installed(self):
        """A known ACP agent (Grok) is a harness without an entry when its program is on PATH; none without it; an
        entry of its id replaces the preset."""
        import tempfile
        from orbit.drivers import acp
        with tempfile.TemporaryDirectory() as d:
            cfg, bin_ = Path(d, "agents.json"), Path(d, "bin")
            bin_.mkdir()
            old = {k: os.environ.get(k) for k in ("ORBIT_ACP_AGENTS", "PATH")}
            try:
                os.environ["ORBIT_ACP_AGENTS"], os.environ["PATH"] = str(cfg), str(bin_)
                self.assertNotIn("grok", [e["id"] for e in acp.entries()])
                g = bin_ / "grok"; g.write_text("#!/bin/sh\n"); g.chmod(0o755)
                e = next(e for e in acp.entries() if e["id"] == "grok")
                self.assertEqual((e["label"], e["command"][:2], e["model_flag"], e["models"][0]["value"]),
                                 ("Grok", ["sh", "-c"], "--model", "grok-4.7"))
                cfg.write_text(json.dumps([{"id": "grok", "label": "My Grok", "command": ["grok", "agent", "stdio"]}]))
                self.assertEqual([(e["id"], e["label"]) for e in acp.entries() if e["id"] == "grok"], [("grok", "My Grok")])
            finally:
                for k, v in old.items():
                    if v is None: os.environ.pop(k, None)
                    else: os.environ[k] = v

    def test_a_bare_tool_id_is_named_by_its_kind(self):
        """Grok titles a tool call with its id (read_file, run_terminal_command): the step is named by ACP's kind, as
        the other harnesses' are; a title of the agent's own words stays."""
        from orbit.drivers.acp import _tool_name
        self.assertEqual(_tool_name({"title": "read_file", "kind": "read"}), "Read")
        self.assertEqual(_tool_name({"title": "run_terminal_command", "kind": "execute"}), "Bash")
        self.assertEqual(_tool_name({"title": "Reading a.txt", "kind": "read"}), "Reading a.txt")
        self.assertEqual(_tool_name({"title": "x_keyword_search", "kind": "other"}), "x_keyword_search")
        self.assertEqual(_tool_name({"kind": "fetch"}), "WebFetch")
        s = self.new_session("grokish")  # (the kind only in the call's first update: the step renamed then)
        self.send(s["id"], "grok")
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual([(st["name"], st["done"]) for st in c["steps"] if st["kind"] == "tool"], [("Read", True)])

    def test_context_and_window(self):
        """The context and window an ACP agent says: Grok's way (its models list's totalContextTokens, each model call's
        usage in _x.ai/session_notification) and ACP's usage_update."""
        s = self.new_session("ctx")
        me = lambda: next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == s["id"])

        def wait_for(check, what):
            end = time.time() + 10
            while time.time() < end and not check():
                time.sleep(0.05)
            self.assertTrue(check(), f"{what} never came")
        self.send(s["id"], "usage")
        self.wait_card(s["id"], 1, ("completed",))
        wait_for(lambda: me()["context"] == 21500, "Grok's usage")
        self.assertEqual(me().get("window"), 256000)  # (the current model's, m-1)
        self.send(s["id"], "usage-acp")
        self.wait_card(s["id"], 2, ("completed",))
        wait_for(lambda: (me()["context"], me().get("window")) == (30000, 128000), "ACP's usage_update")

    def test_listed_with_models(self):
        super().test_listed_with_models()
        h = {x["id"]: x for x in self.req("GET", "/api/harnesses")[1]["harnesses"]}
        self.assertEqual((h["fakeacp"]["label"], h["fakeacp"]["models"]),
                         ("Fake ACP", [{"value": "m-1", "label": "m-1"}, {"value": "m-2", "label": "Model Two"}]))
        self.assertEqual(h["fakeacp"]["modes"], ["default", "acceptEdits", "plan", "bypassPermissions"])
        self.assertEqual(h["claude"]["label"], "Claude Code")  # (a built-in's id is not an ACP agent's)
        self.assertNotIn("nocmd", h)

    def test_send_to_card(self):
        s = self.new_session()
        self.send(s["id"], "hello")
        c = self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(c["answer"], "answer: hello")
        self.assertEqual([(st["kind"], st["name"], st["summary"], st["done"]) for st in c["steps"]], [("tool", "Bash", "echo hi", True)])
        init = self.messages("initialize")[-1]["params"]
        self.assertEqual((init["protocolVersion"], init["clientCapabilities"]["terminal"]), (1, False))
        self.assertEqual(self.messages("session/new")[-1]["params"], {"cwd": self.work, "mcpServers": []})
        self.send(s["id"], "think")
        c = self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(c["answer"], "thought: done")
        self.send(s["id"], "refuse")
        self.assertEqual(self.wait_card(s["id"], 3, ("error",))["error"], "Fake ACP stopped: refusal")

    def test_mode_and_model_flags(self):
        s = self.new_session(mode="plan", model="m-1")
        self.send(s["id"], "flags")
        self.wait_card(s["id"], 1, ("completed",))
        self.assertEqual(self.argv()[-1][-2:], ["--model", "m-1"])
        self.assertEqual(self.messages("session/set_mode")[-1]["params"]["modeId"], "plan-mode")
        # a mode changed in place: set_mode, no new process
        n = len(self.argv())
        self.req("POST", f"/api/sessions/{s['id']}/mode", {"mode": "bypassPermissions"})
        self.send(s["id"], "again")
        self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual(self.messages("session/set_mode")[-1]["params"]["modeId"], "yolo")
        self.assertEqual(len(self.argv()), n)

    def test_permissions_by_mode_or_asked(self):
        s = self.new_session("asks")
        self.send(s["id"], "perm")
        q = self.ask_on(s["id"], 1)
        self.assertEqual((q["kind"], q["title"], q["default"]), ("command", "Run rm -rf build", "no"))
        self.assertEqual([o["label"] for o in q["options"]], ["Allow once", "Always allow", "Reject"])
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": q["id"], "option": "always"})
        self.assertEqual(self.wait_card(s["id"], 1, ("completed",))["answer"], "allowed: always")
        self.send(s["id"], "edit")
        q = self.ask_on(s["id"], 2)
        self.req("POST", f"/api/sessions/{s['id']}/answer", {"id": q["id"], "option": "no"})
        c = self.wait_card(s["id"], 2, ("completed",))
        self.assertEqual((c["answer"], c["steps"][0]["error"]), ("rejected: no", True))
        # Stop while it asks: answered cancelled, the request cancelled
        self.send(s["id"], "perm")
        self.ask_on(s["id"], 3)
        self.req("POST", f"/api/sessions/{s['id']}/stop")
        self.wait_card(s["id"], 3, ("cancelled",))
        self.assertEqual(self.messages("session/cancel")[-1]["params"]["sessionId"], self.conversations().pop())
        # acceptEdits: an edit allowed at once, a command still asked; bypassPermissions: everything allowed
        e = self.new_session("edits", mode="acceptEdits")
        self.send(e["id"], "edit")
        self.assertEqual(self.wait_card(e["id"], 1, ("completed",))["answer"], "allowed: yes")
        self.send(e["id"], "perm")
        q = self.ask_on(e["id"], 2)
        self.req("POST", f"/api/sessions/{e['id']}/answer", {"id": q["id"], "option": "yes"})
        self.wait_card(e["id"], 2, ("completed",))
        b = self.new_session("bypass", mode="bypassPermissions")
        self.send(b["id"], "perm")
        self.assertEqual(self.wait_card(b["id"], 1, ("completed",))["answer"], "allowed: yes")

    def test_the_file_read_again_when_it_changes(self):
        from orbit.desk.session import DRIVERS
        f = Path(os.environ["ORBIT_ACP_AGENTS"])
        was = f.read_text()
        try:
            f.write_text(json.dumps([*json.loads(was), {"id": "other", "label": "Other", "command": "other-acp --stdio"}]))
            os.utime(f, (time.time() + 5, time.time() + 5))
            h = {x["id"]: x for x in self.req("GET", "/api/harnesses")[1]["harnesses"]}
            self.assertEqual(h["other"]["label"], "Other")
            self.assertEqual(DRIVERS["other"].entry["command"], ["other-acp", "--stdio"])
        finally:
            f.write_text(was)
            os.utime(f, (time.time() + 10, time.time() + 10))
            self.req("GET", "/api/harnesses")
        self.assertNotIn("other", DRIVERS)


class CodexNamesTest(unittest.TestCase):
    def test_codex_thread_names(self):
        """Codex's conversations to resume carry the thread's name (session_index.jsonl: the last line counts)."""
        import tempfile
        from unittest import mock
        from orbit.drivers import external
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "sessions" / "2026" / "11").mkdir(parents=True)
            rows = [{"type": "session_meta", "payload": {"id": "t-1", "cwd": "/w"}},
                    {"type": "event_msg", "payload": {"type": "user_message", "message": "tune the model"}}]
            (home / "sessions" / "2026" / "11" / "rollout-a.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")
            (home / "session_index.jsonl").write_text("\n".join(map(json.dumps, [
                {"id": "t-1", "thread_name": "Tune"}, {"id": "t-2", "thread_name": "other"},
                {"id": "t-1", "thread_name": "nightly report"}])) + "\n")
            with mock.patch.dict(os.environ, {"CODEX_HOME": tmp, "ORBIT_CODEX_SESSIONS": str(home / "sessions")}):
                got = external.codex_sessions(10)
        self.assertEqual([(x["id"], x["first"], x["name"]) for x in got], [("t-1", "tune the model", "nightly report")])


class CodexUnrecordedRequestsTest(unittest.TestCase):
    def test_turns_whose_request_is_not_recorded(self):
        """A rollout whose requests reached only the model's input (Codex Desktop's VS Code extension: no UserMessage
        item) still shows its work: a card per turn the user's input started; a turn that goes on (a tool's output)
        stays on the card before; recorded requests are as before."""
        import tempfile
        from orbit.drivers.codex import CodexDriver, NO_REQUEST

        def ev(t, **p):
            return {"type": "event_msg", "timestamp": "2026-10-06T22:05:42Z", "payload": {"type": t, **p}}

        def item(t, **kw):
            return ev("item_completed", item={"type": t, **kw})

        def user_input(text):
            return {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}

        rows = [{"type": "session_meta", "payload": {"id": "t-9", "cwd": "/w"}},
                ev("task_started"), user_input("<environment_context>…</environment_context>"),
                item("AgentMessage", content=[{"type": "text", "text": "first answer"}]), ev("task_complete"),
                ev("task_started"), item("FunctionCallOutput"),  # goes on: the same card
                item("AgentMessage", content=[{"type": "text", "text": "more of it"}]), ev("task_complete"),
                ev("task_started"), user_input("<environment_context>…</environment_context>"), item("FunctionCallOutput"),
                item("AgentMessage", content=[{"type": "text", "text": "second answer"}]), ev("task_complete"),
                ev("task_started"), item("UserMessage", content=[{"type": "text", "text": "a real request"}]),
                item("AgentMessage", content=[{"type": "text", "text": "third answer"}]), ev("task_complete")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout-x-t-9.jsonl"
            path.write_text("\n".join(map(json.dumps, rows)) + "\n")
            drv = CodexDriver(session_id="s", cwd=tmp, model="", mode="default", emit=lambda e: None, resume=True)
            cards, _ = drv._cards(str(path))
        self.assertEqual([(c.text, c.answer) for c in cards], [(NO_REQUEST, "first answer\n\nmore of it"),
                                                              (NO_REQUEST, "second answer"),
                                                              ("a real request", "third answer")])
