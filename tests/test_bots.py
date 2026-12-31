"""Bots (orbit/desk/bots.py): a folder's long-lived main session, its memory in the folder (MEMORY.md, HANDOFF.md).

The flag (API, CLI, toggled), its files (made, never overwritten), the memory injected (first request of a process,
after a compaction, after a harness switch; the card shows the user's words), the read-only memory of a regular session
in a bot's folder, checkpoints ((a) after 50k new, (b) idle, (c) before /compact and close), and three fixes the memory
experiment found: slash commands sent unprefixed, `context` after a compaction, the hand-over in English.

Run: uv run python -m unittest discover -s tests -p test_bots.py -v
"""

import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path

import test_skeleton

HERE = Path(__file__).resolve().parent


class BotsTest(test_skeleton.SkeletonTest):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls._agy = tempfile.TemporaryDirectory()  # (a second harness, for the switch)
        os.environ["ORBIT_AGY_BIN"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(HERE / 'fake_agy.py'))}"
        os.environ["ORBIT_AGY_CONVERSATIONS"] = cls._agy.name
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._agy.cleanup()

    # ------------------------------------------------------------------ helpers
    def folder(self, name):
        d = Path(self.work, name)
        d.mkdir(exist_ok=True)
        return str(d.resolve())

    def new(self, cwd, name="b", bot=True, harness="claude"):
        code, s = self.req("POST", "/api/sessions", {"cwd": cwd, "name": name, "harness": harness, **({"bot": True} if bot else {})})
        self.assertEqual(code, 200, s)
        return s

    def send(self, sid, text):
        code, c = self.req("POST", f"/api/sessions/{sid}/send", {"text": text})
        self.assertEqual(code, 200, c)
        return c

    def inputs(self, sid):
        log = Path(self.tmp.name) / "projects" / "inputs.log"
        return [d["text"] for d in map(json.loads, log.read_text().splitlines()) if d["sid"] == sid] if log.exists() else []

    def cards(self, sid):
        return self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]

    def until(self, f, timeout=10, what="it"):
        end = time.time() + timeout
        while time.time() < end:
            v = f()
            if v:
                return v
            time.sleep(0.05)
        self.fail(f"{what} never happened")

    def checkpoints(self, sid):
        return [c for c in self.cards(sid) if c.get("kind") == "checkpoint"]

    def agent(self, *args, session=""):
        env = {**os.environ, "ORBIT_PORT": str(self.port), "ORBIT_SESSION": session}
        return subprocess.run([sys.executable, "-m", "orbit.cli.agent", *args], env=env, capture_output=True, text=True, timeout=60)

    # ------------------------------------------------------------------ the flag, the files
    def test_the_flag_by_api_and_cli_and_toggled(self):
        """bot: true at creation (API) and --bot (CLI) make the folder's bot, kept over a restart; Make it a bot on a
        second session there gives it a handoff of its own (HANDOFF.<name>.md); Stop being a bot keeps the files."""
        d = self.folder("flag")
        s = self.new(d, "Main bot")
        self.assertEqual((s.get("bot"), s.get("handoff")), (True, "HANDOFF.md"))
        r = self.agent("new", d, "--name", "cli bot", "--bot")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("as its bot", r.stdout)
        cli = next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["name"] == "cli bot")
        self.assertEqual((cli.get("bot"), cli.get("handoff")), (True, "HANDOFF.cli-bot.md"))  # (a second bot there)
        plain = self.new(d, "Side Work", bot=False)
        self.assertNotIn("bot", plain)
        code, on = self.req("POST", f"/api/sessions/{plain['id']}/update", {"bot": True})
        self.assertEqual((code, on.get("bot"), on.get("handoff")), (200, True, "HANDOFF.side-work.md"))
        self.assertTrue(Path(d, "HANDOFF.side-work.md").is_file())
        code, off = self.req("POST", f"/api/sessions/{plain['id']}/update", {"bot": False})
        self.assertEqual((code, off.get("bot")), (200, None))
        self.assertTrue(Path(d, "HANDOFF.side-work.md").is_file())  # (the files stay)
        type(self)._unserve()
        type(self)._serve()
        ss = {x["id"]: x for x in self.req("GET", "/api/sessions")[1]["sessions"]}
        self.assertEqual((ss[s["id"]].get("bot"), ss[cli["id"]].get("handoff"), ss[plain["id"]].get("bot")), (True, "HANDOFF.cli-bot.md", None))

    def test_its_files_are_made_never_overwritten(self):
        """A bot's MEMORY.md and handoff are made with a one-line header where absent; an existing file (theirs,
        AGENTS.md, CLAUDE.md) is never touched."""
        d = self.folder("files")
        mine = {"MEMORY.md": "- 2026-12-01: keep me\n", "AGENTS.md": "# agents\n", "CLAUDE.md": "# claude\n"}
        for k, v in mine.items():
            Path(d, k).write_text(v)
        s = self.new(d, "files bot")
        for k, v in mine.items():
            self.assertEqual(Path(d, k).read_text(), v, k)
        h = Path(d, "HANDOFF.md").read_text()
        self.assertTrue(h.startswith("<!-- HANDOFF.md:") and h.count("\n") == 1, h)
        self.req("POST", f"/api/sessions/{s['id']}/update", {"bot": False})
        Path(d, "HANDOFF.md").write_text("Now: x\n")
        self.req("POST", f"/api/sessions/{s['id']}/update", {"bot": True})  # (again: still nothing overwritten)
        self.assertEqual(Path(d, "HANDOFF.md").read_text(), "Now: x\n")
        e = self.folder("files-empty")
        self.new(e, "fresh bot")
        self.assertTrue(Path(e, "MEMORY.md").read_text().startswith("<!-- MEMORY.md:"))

    # ------------------------------------------------------------------ injection
    def test_memory_goes_with_the_first_request_and_after_a_compaction(self):
        """The bot's first request of a process carries the discipline, MEMORY.md and HANDOFF.md (the card shows the
        request as written, marked "memory"); the next does not; a /compact reaches the agent as written (behind a
        checkpoint), `context` is the compacted size at once, and the next request carries the memory again; after a
        restart the cards still show the user's words, the marks kept, and the new process gets the memory again."""
        d = self.folder("inject")
        Path(d, "MEMORY.md").write_text("<!-- m -->\n- 2026-12-01: the API key lives in Vault\n")
        Path(d, "HANDOFF.md").write_text("Now: wiring the parser\n")
        s = self.new(d, "inject bot")
        sid = s["id"]
        self.send(sid, "hello")
        c1 = self.wait_card(sid, 1, ("completed",))
        self.assertEqual((c1["text"], c1.get("memory")), ("hello", "bot"))
        got = self.inputs(sid)[0]
        self.assertTrue(got.startswith("[orbit] You run inside Orbit"), got[:80])
        for want in ("[orbit-memory]", "You are this folder's long-lived bot.", "Disk wins over your context.",
                     "Records your instructions (AGENTS.md) keep elsewhere stay there", "a fact lives in one place",
                     "the API key lives in Vault", "Now: wiring the parser", "Progress: HANDOFF.md"):
            self.assertIn(want, got)
        self.assertTrue(got.endswith("[/orbit-memory]\n\nhello"), got[-60:])
        self.assertNotIn("condense", got)
        self.send(sid, "second")
        c2 = self.wait_card(sid, 2, ("completed",))
        self.assertEqual((self.inputs(sid)[1], c2.get("memory")), ("second", None))
        self.send(sid, "/compact")
        cc = self.until(lambda: next((c for c in self.cards(sid) if c["text"] == "/compact" and c["state"] == "completed"), None),
                        what="the /compact")
        self.assertIn("/compact", self.inputs(sid))  # (as written: no [orbit] line, no memory)
        self.assertEqual(self.desk.get(sid).context, 3000)  # the compacted size, before any next turn
        self.assertEqual(next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == sid)["context"], 3000)
        self.send(sid, "after")
        ca = self.wait_card(sid, cc["id"] + 1, ("completed",))
        self.assertEqual((ca["text"], ca.get("memory")), ("after", "bot"))
        self.assertTrue(self.inputs(sid)[-1].startswith("[orbit-memory]\nYou are this folder's long-lived bot."))
        type(self)._unserve()
        type(self)._serve()
        cards = self.cards(sid)
        self.assertFalse([c["text"] for c in cards if "[orbit" in c["text"]])
        self.assertEqual(next(c for c in cards if c["text"] == "hello").get("memory"), "bot")
        self.send(sid, "again")
        self.until(lambda: self.inputs(sid)[-1].endswith("\n\nagain"), what="again")
        self.assertIn("[orbit-memory]", self.inputs(sid)[-1])

    def test_an_agents_md_edited_while_the_bot_is_idle_goes_with_its_next_request(self):
        """A running harness does not read AGENTS.md / CLAUDE.md again (Claude Code, checked 2026-12-30), so an edit
        made while the bot was idle goes with its next request, once (marked "soul"); the first request of a process
        carries none (the harness read the file as it started); a file removed is said so."""
        d = self.folder("soul")
        Path(d, "AGENTS.md").write_text("You are a math tutor.\n")
        sid = self.new(d, "soul bot")["id"]
        self.send(sid, "hello")
        self.wait_card(sid, 1, ("completed",))
        self.assertNotIn("math tutor", self.inputs(sid)[0])  # (its process read it)
        Path(d, "AGENTS.md").write_text("You are a math tutor. Answer in at most 120 words.\n")
        t = time.time() + 5; os.utime(Path(d, "AGENTS.md"), (t, t))
        self.send(sid, "next")
        c2 = self.wait_card(sid, 2, ("completed",))
        got = self.inputs(sid)[1]
        self.assertEqual((c2["text"], c2.get("memory")), ("next", "soul"))
        self.assertIn("AGENTS.md (this folder's instructions: your role) changed since you read it", got)
        self.assertIn("at most 120 words", got)
        self.assertTrue(got.endswith("[/orbit-memory]\n\nnext"), got[-40:])
        self.send(sid, "third")
        c3 = self.wait_card(sid, 3, ("completed",))
        self.assertEqual((self.inputs(sid)[2], c3.get("memory")), ("third", None))  # (once)
        Path(d, "AGENTS.md").unlink()
        self.send(sid, "fourth")
        self.wait_card(sid, 4, ("completed",))
        self.assertIn("AGENTS.md (this folder's instructions) was removed", self.inputs(sid)[3])

    def test_an_agents_md_above_the_folder_edited_goes_too(self):
        """The harness loads the instructions of the folders above, up to the git root (a project's principles, then a
        team's rules, then the bot's role): an edit to one of them while the bot is idle goes with its next request,
        named by its path from the bot's folder; above the git root, nothing is watched."""
        top = Path(self.folder("layers"))
        (top / "AGENTS.md").write_text("Outside the repository.\n")
        repo = top / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / "AGENTS.md").write_text("Principles: safety first.\n")
        d = repo / "subjects" / "physics"
        d.mkdir(parents=True)
        (d / "AGENTS.md").write_text("You teach physics.\n")
        os.symlink("AGENTS.md", d / "CLAUDE.md")
        sid = self.new(str(d), "layered bot")["id"]
        self.send(sid, "hello")
        self.wait_card(sid, 1, ("completed",))
        t = time.time() + 5
        (repo / "AGENTS.md").write_text("Principles: safety first. Health before study.\n"); os.utime(repo / "AGENTS.md", (t, t))
        (top / "AGENTS.md").write_text("Still outside.\n"); os.utime(top / "AGENTS.md", (t, t))
        self.send(sid, "next")
        c2 = self.wait_card(sid, 2, ("completed",))
        got = self.inputs(sid)[1]
        self.assertEqual(c2.get("memory"), "soul")
        self.assertIn("../../AGENTS.md (instructions from a folder above this one, which you follow too) changed", got)
        self.assertIn("Health before study.", got)
        self.assertNotIn("Still outside", got)  # (above the git root)
        self.assertNotIn("You teach physics", got)  # (not changed; its CLAUDE.md link counted once)

    def test_history_strips_the_memory(self):
        """Rebuilt from a harness's own store, a request shows without the [orbit] line and the memory block."""
        from orbit.drivers.base import strip_orbit_line
        from orbit.drivers.claude import _user_text
        sent = "[orbit] You run inside Orbit …\n\n[orbit-memory]\nYou are this folder's long-lived bot.\n\nMEMORY.md:\n- x\n[/orbit-memory]\n\nfix the parser"
        self.assertEqual(strip_orbit_line(sent), "fix the parser")
        self.assertEqual(_user_text(sent), "fix the parser")
        self.assertEqual(_user_text([{"type": "text", "text": sent[sent.index("[orbit-memory]"):]}]), "fix the parser")

    def test_memory_over_its_budget_asks_to_condense(self):
        d = self.folder("condense")
        Path(d, "MEMORY.md").write_text("".join(f"- 2026-12-01: fact {i}\n" for i in range(230)))
        s = self.new(d, "big bot")
        self.send(s["id"], "hi")
        self.wait_card(s["id"], 1, ("completed",))
        self.assertIn("MEMORY.md has 230 lines, over its budget of 200: condense it", self.inputs(s["id"])[0])

    def test_a_regular_session_in_a_bots_folder_reads_its_memory(self):
        """A regular session in a folder with a bot gets MEMORY.md read-only at its first request (not the bot's
        discipline, not the handoff); elsewhere nothing."""
        d = self.folder("readonly")
        self.new(d, "the bot")
        with open(Path(d, "MEMORY.md"), "a") as f:
            f.write("- 2026-12-02: deploys go through staging\n")
        Path(d, "HANDOFF.md").write_text("Now: secret progress\n")
        r = self.new(d, "helper", bot=False)
        self.send(r["id"], "what do you know")
        c = self.wait_card(r["id"], 1, ("completed",))
        self.assertEqual((c["text"], c.get("memory")), ("what do you know", "read"))
        got = self.inputs(r["id"])[0]
        self.assertIn("Don't edit MEMORY.md or the handoff; report findings in your answer.", got)
        self.assertIn("deploys go through staging", got)
        self.assertNotIn("long-lived bot. Long-term memory", got)
        self.assertNotIn("secret progress", got)
        self.send(r["id"], "and now")
        self.wait_card(r["id"], 2, ("completed",))
        self.assertEqual(self.inputs(r["id"])[1], "and now")
        o = self.new(self.folder("nobot"), "elsewhere", bot=False)
        Path(self.work, "nobot", "MEMORY.md").write_text("- not a bot's\n")
        self.send(o["id"], "hi")
        self.assertIsNone(self.wait_card(o["id"], 1, ("completed",)).get("memory"))
        self.assertNotIn("[orbit-memory]", self.inputs(o["id"])[0])

    def test_a_harness_switch_checkpoints_then_hands_over_with_the_memory(self):
        """Fork a bot into another harness: the source checkpoints first, then the new session (the bot now; the
        source no longer) gets the hand-over, in English, with the memory in front; its card and history show the
        hand-over alone."""
        d = self.folder("switch")
        src = self.new(d, "switch bot")
        self.send(src["id"], "remember kumquat")
        self.wait_card(src["id"], 1, ("completed",))
        code, f = self.req("POST", f"/api/sessions/{src['id']}/fork", {"harness": "agy"})
        self.assertEqual(code, 200, f)
        self.assertEqual((f.get("bot"), f.get("handoff")), (True, "HANDOFF.md"))
        self.assertIsNone(next(x for x in self.req("GET", "/api/sessions")[1]["sessions"] if x["id"] == src["id"]).get("bot"))
        ck = self.until(lambda: next((c for c in self.checkpoints(src["id"]) if c["state"] == "completed"), None), what="the checkpoint")
        self.assertEqual(ck["checkpoint"]["why"], "switch")
        h = self.wait_card(f["id"], 1, ("completed",), timeout=15)
        self.assertGreaterEqual(h["started"], ck["finished"])  # (after the checkpoint)
        self.assertTrue(h["text"].startswith('You are taking over Orbit session "switch bot"'), h["text"])
        self.assertIn("wait for my instructions", h["text"])
        self.assertEqual(h.get("memory"), "bot")
        log = Path(self._agy.name) / "inputs.log"
        sent = next(json.loads(x)["text"] for x in log.read_text().splitlines() if "You are taking over" in x)
        self.assertIn("[orbit-memory]\nYou are this folder's long-lived bot.", sent)
        type(self)._unserve()
        type(self)._serve()
        c = self.cards(f["id"])[0]
        self.assertTrue(c["text"].startswith("You are taking over") and "[orbit-memory]" not in c["text"], c["text"][:80])

    # ------------------------------------------------------------------ checkpoints
    def test_a_checkpoint_after_50k_new_tokens(self):
        """(a) A turn that leaves ≥50k new context since the last checkpoint: a checkpoint once the bot has been idle
        3 min, not right after the turn (a reply within them goes first: a lesson is not held up); a folded card of
        Orbit's ("saved", what it wrote is in MEMORY.md); nothing new after, no second one."""
        d = self.folder("tokens")
        s = self.new(d, "token bot")
        sid = s["id"]
        mine = lambda now=None: [x for x in self.desk.bots_tick(now) if x == sid]
        self.send(sid, "ctx 60000 read the whole repo")
        self.wait_card(sid, 1, ("completed",))
        time.sleep(0.3)
        self.assertEqual(self.checkpoints(sid), [])  # (not right after the turn)
        self.assertEqual(mine(time.time() + 60), [])  # (a reply may still come)
        self.assertEqual(mine(time.time() + 3 * 60 + 5), [sid])
        ck = self.wait_card(sid, 2, ("completed",))
        self.assertEqual((ck.get("kind"), ck["checkpoint"]["why"], ck["checkpoint"]["outcome"]), ("checkpoint", "tokens", "saved"))
        self.assertTrue(ck["text"].startswith("Checkpoint: is there anything since the last checkpoint that will still be true next week?"))
        for want in ("in the records your instructions keep", "the rest in MEMORY.md", "Rewrite HANDOFF.md (pointing to those records",
                     "If nothing, reply exactly: nothing."):
            self.assertIn(want, ck["text"])
        self.assertIn("a fact from turn", Path(d, "MEMORY.md").read_text())
        self.assertEqual(self.desk.get(sid).bot_state["new"], 0)
        self.assertEqual(self.desk.get(sid).last["id"], 1)  # (the preview stays the request's)
        self.send(sid, "a small one")
        self.wait_card(sid, 3, ("completed",))
        self.assertEqual(mine(time.time() + 3 * 60 + 5), [])  # (under 50k new: the 30 min rule's)
        self.assertEqual(len(self.checkpoints(sid)), 1)
        type(self)._unserve()
        type(self)._serve()
        c = next(x for x in self.cards(sid) if x["id"] == 2)
        self.assertEqual((c.get("kind"), c["checkpoint"]["outcome"]), ("checkpoint", "saved"))

    def test_near_the_window_a_checkpoint_right_after_the_turn(self):
        """(d) A turn that leaves the context at ≥85% of the model's window (the fake's: 200000) checkpoints right after
        it, without waiting to settle (a compaction may come with the next turn); once, until the context falls back."""
        d = self.folder("window")
        sid = self.new(d, "window bot")["id"]
        self.send(sid, "ctx 175000 a long one")
        self.wait_card(sid, 1, ("completed",))
        ck = self.wait_card(sid, 2, ("completed",))
        self.assertEqual((ck.get("kind"), ck["checkpoint"]["why"]), ("checkpoint", "window"))
        self.assertEqual(self.desk.get(sid).window, 200000)
        self.send(sid, "ctx 178000 another")
        self.wait_card(sid, 3, ("completed",))
        time.sleep(0.3)
        self.assertEqual(len(self.checkpoints(sid)), 1)  # (once near it)

    def test_an_idle_bot_checkpoints_once(self):
        """(b) Idle ≥30 min with ≥1k new: one checkpoint ("nothing" here); idle for days after it, none; a bot with
        nothing new, none."""
        d = self.folder("idle")
        Path(d, ".fake-ckpt-nothing").write_text("")
        s = self.new(d, "idle bot")
        sid = s["id"]
        quiet = self.new(self.folder("idle-quiet"), "quiet bot")
        mine = lambda now=None: [x for x in self.desk.bots_tick(now) if x in (sid, quiet["id"])]  # (other tests' bots idle too)
        self.assertEqual(mine(time.time() + 3 * 86400), [])  # (nothing new yet)
        self.send(sid, "hi")
        self.wait_card(sid, 1, ("completed",))
        self.assertEqual(mine(), [])  # (not idle yet)
        self.assertEqual(mine(time.time() + 31 * 60), [sid])
        ck = self.wait_card(sid, 2, ("completed",))
        self.assertEqual((ck["checkpoint"]["why"], ck["checkpoint"]["outcome"]), ("idle", "nothing"))
        self.assertEqual(mine(time.time() + 5 * 86400), [])
        self.assertEqual(len(self.checkpoints(sid)), 1)
        self.assertFalse(self.cards(quiet["id"]))

    def test_a_compact_waits_for_a_checkpoint(self):
        """(c) A user's /compact to a bot with something new: a checkpoint first, then the /compact, as written."""
        d = self.folder("compact")
        s = self.new(d, "compact bot")
        sid = s["id"]
        self.send(sid, "hi")
        self.wait_card(sid, 1, ("completed",))
        self.send(sid, "/compact")
        ck, cp = self.wait_card(sid, 2, ("completed",)), self.wait_card(sid, 3, ("completed",))
        self.assertEqual((ck.get("kind"), ck["checkpoint"]["why"], cp["text"]), ("checkpoint", "compact", "/compact"))
        self.assertGreaterEqual(cp["started"], ck["finished"])
        self.assertEqual(self.inputs(sid)[2], "/compact")
        self.send(sid, "/compact")  # (nothing new since: no checkpoint)
        self.wait_card(sid, 4, ("completed",))
        self.assertEqual(len(self.checkpoints(sid)), 1)

    def test_closing_a_bot_checkpoints_first(self):
        """(c) Closing a bot with something new: the checkpoint runs, then it closes; a regular session closes at once."""
        d = self.folder("close")
        s = self.new(d, "close bot")
        sid = s["id"]
        self.send(sid, "hi")
        self.wait_card(sid, 1, ("completed",))
        code, r = self.req("POST", f"/api/sessions/{sid}/close")
        self.assertEqual((code, r.get("checkpoint")), (200, 2))
        self.until(lambda: self.desk.get(sid).closed, what="the close")
        ck = next(c for c in self.desk.get(sid).cards if c["id"] == 2)
        self.assertEqual((ck["state"], ck["checkpoint"]["why"]), ("completed", "close"))
        self.assertLessEqual(ck["finished"], self.desk.get(sid).closed_at)
        p = self.new(d, "plain", bot=False)
        self.send(p["id"], "hi")
        self.wait_card(p["id"], 1, ("completed",))
        self.assertEqual(self.req("POST", f"/api/sessions/{p['id']}/close")[1], {"ok": True})
        self.assertTrue(self.desk.get(p["id"]).closed)

    # ------------------------------------------------------------------ fixes
    def test_a_slash_command_from_another_session_reaches_the_harness_as_one(self):
        """orbit-agent send / steer of a slash command: no "(from session …)" in front (the harness would read it as
        text), and no [orbit] line either; who sent it is kept in the card's origin. A plain text keeps its prefix."""
        a, b = self.new(self.work, "sender", bot=False), self.new(self.folder("slash"), "target", bot=False)
        r = self.agent("send", b["id"], "/compact", session=a["id"])
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.wait_card(b["id"], 1, ("completed",))
        self.assertEqual((c["text"], c["origin"]["kind"], c["origin"]["from"]["sid"]), ("/compact", "agent", a["id"]))
        self.assertEqual(self.inputs(b["id"]), ["/compact"])
        r = self.agent("steer", b["id"], "/compact", session=a["id"])  # (idle: a request)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.until(lambda: len(self.inputs(b["id"])) == 2, what="the steer")
        self.assertEqual(self.inputs(b["id"])[1], "/compact")
        r = self.agent("send", b["id"], "/compact")  # (a terminal: its folder is the sender)
        self.until(lambda: len(self.inputs(b["id"])) == 3, what="the terminal's")
        self.assertEqual(self.inputs(b["id"])[2], "/compact")
        self.assertEqual(self.cards(b["id"])[-1]["origin"]["from"]["sid"], "")
        self.agent("send", b["id"], "look at this", session=a["id"])
        self.until(lambda: len(self.inputs(b["id"])) == 4, what="the plain one")
        last = self.inputs(b["id"])[3]
        self.assertTrue(last.startswith("[orbit] ") and last.endswith('(from session "sender") look at this'), last[-60:])
        from orbit.drivers.base import is_command
        self.assertEqual([is_command(x) for x in ("/compact", " /review this", "/Users/me/x is broken", "a /b")], [True, True, False, False])


if __name__ == "__main__":
    unittest.main()
