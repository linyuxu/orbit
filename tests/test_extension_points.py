"""Extension points a customized build uses instead of patching core files (req room #29): Driver.end() on a close,
$ORBIT_HOME and the old folder moved only when asked, `orbit-agent` / `orbit` finding the server of their state folder,
the Fleet's harness and model, the week note's template.

Run: uv run python -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import test_skeleton
from orbit import home
from orbit.server.run import take_server_lock
from orbit.workspace import notes


class HomeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.t)}, clear=False)
        self.env.start()
        for k in ("ORBIT_HOME", "ORBIT_PORT", "ORBIT_STATE_DIR"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_orbit_home_and_the_old_folder_moved_only_when_asked(self):
        self.assertEqual(home.home(), self.t / ".orbit")
        old = home.legacy_home()
        old.mkdir()
        (old / "settings.json").write_text("{}")
        self.assertEqual(home.home(), self.t / ".orbit")
        self.assertFalse((self.t / ".orbit").exists())  # (home() moves nothing)
        self.assertTrue(home.needs_migration())
        os.environ["ORBIT_HOME"] = str(self.t / "second")
        self.assertEqual(home.home(), self.t / "second")
        self.assertFalse(home.needs_migration())
        self.assertIn("ORBIT_HOME is set", home.migrate())
        self.assertTrue(old.is_dir() and not old.is_symlink())  # (another instance never touches it)
        del os.environ["ORBIT_HOME"]
        self.assertIn("moved", home.migrate())
        self.assertTrue(old.is_symlink() and (self.t / ".orbit" / "settings.json").is_file())
        self.assertIn("nothing to move", home.migrate())

    def test_the_server_port_of_a_state_folder(self):
        st = self.t / "state"
        st.mkdir()
        self.assertEqual(home.server_port(st), 8770)  # (nothing there)
        (st / "server.json").write_text(json.dumps({"pid": 1, "port": 8791, "started": 0}))
        self.assertEqual(home.server_port(st), 8770)  # (no server holds the lock: an old file)
        fd = take_server_lock(st)
        try:
            self.assertEqual(home.server_port(st), 8791)
            os.environ["ORBIT_STATE_DIR"] = str(st)
            self.assertEqual(home.server_port(), 8791)  # (orbit-agent in a terminal: its state folder's server)
            os.environ["ORBIT_PORT"] = "8792"
            self.assertEqual(home.server_port(st), 8792)  # ($ORBIT_PORT first)
        finally:
            os.close(fd)
        del os.environ["ORBIT_PORT"]
        self.assertEqual(home.server_port(st), 8770)
        os.environ["ORBIT_HOME"] = str(st)
        del os.environ["ORBIT_STATE_DIR"]
        self.assertEqual(home.state_dir(), st)


class DeskPointsTest(test_skeleton.SkeletonTest):
    def setUp(self):
        self.req("POST", "/api/settings", {"fleet_harness": "", "fleet_model": "", "week_template": ""})

    def test_close_calls_end_restarts_call_close(self):
        s = self.new_session("Ends")
        sess = self.desk.get(s["id"])
        calls = []

        class Fake:
            def close(self):
                calls.append("close")

            def end(self):
                calls.append("end")
        sess.driver = Fake()
        self.req("POST", f"/api/sessions/{s['id']}/close", {})
        for _ in range(50):
            if calls:
                break
            time.sleep(0.02)
        self.assertEqual(calls, ["end"])
        from orbit.drivers.base import Driver
        d = mock.Mock(spec=Driver)
        Driver.end(d)  # the default: close()
        d.close.assert_called_once_with()

    def test_agents_that_outlive_the_server(self):
        """(#31) link_alive: at start, a session whose agent still runs is followed (started with resume, no new
        agent); a stopped one stays stopped. end_link: closing a session with no driver still ends its agent."""
        from orbit.desk.session import DRIVERS
        from orbit.drivers.base import Driver
        running, asked, ended = set(), [], []

        class Mux(DRIVERS["claude"]):
            @classmethod
            def link_alive(cls, link, session_id="", state_dir=""):
                asked.append((link, session_id))
                return session_id in running

            @classmethod
            def end_link(cls, link, session_id="", state_dir=""):
                ended.append((link, session_id))
        a, b = self.new_session("runs on"), self.new_session("stopped")
        for x in (a, b):
            self.desk.get(x["id"]).driver = None
        running.add(a["id"])
        (self.state / "harness-ids.json").write_text(json.dumps({"claude": {a["id"]: "conv-a"}}))
        with mock.patch.dict(DRIVERS, {"claude": Mux}), mock.patch.object(self.desk, "_start") as start:
            followed = self.desk.follow_living()
            self.assertEqual(followed, [a["id"]])
            start.assert_called_once_with(self.desk.get(a["id"]), resume=True)
            self.assertIn(("conv-a", a["id"]), asked)  # (the linked conversation id; else the session's own)
            self.assertIn((b["id"], b["id"]), asked)
            self.req("POST", f"/api/sessions/{b['id']}/close", {})
            for _ in range(50):
                if ended:
                    break
                time.sleep(0.02)
        self.assertEqual(ended, [(b["id"], b["id"])])
        self.assertFalse(Driver.link_alive("x"))  # (the defaults: not followed, nothing ended)
        self.assertIsNone(Driver.end_link("x"))
        with mock.patch.object(self.desk, "_start") as start:
            self.desk.follow_living()  # (a driver without link_alive is not asked)
            start.assert_not_called()
        (self.state / "harness-ids.json").unlink()

    def test_the_fleet_harness_and_model(self):
        code, e = self.req("POST", "/api/settings", {"fleet_harness": "nope"})
        self.assertEqual(code, 400)
        self.assertIn("fleet_harness is one of", e["error"])
        _, st = self.req("POST", "/api/settings", {"fleet_harness": "codex", "fleet_model": " gpt-x "})
        self.assertEqual((st["fleet_harness"], st["fleet_model"]), ("codex", "gpt-x"))
        with mock.patch.object(self.desk, "_start"), mock.patch.object(self.desk, "send", return_value={"id": 1}):
            r = self.desk.fleet_ask("hello", self.work)
            again = self.desk.fleet_ask("again", self.work)
            self.req("POST", "/api/settings", {"fleet_harness": "", "fleet_model": ""})
            other = self.desk.fleet_ask("third", self.work)
        h = self.desk.get(r["session"]["id"])
        self.assertEqual((h.harness, h.model, h.fleet), ("codex", "gpt-x", True))
        self.assertEqual(again["session"]["id"], h.id)  # (an idle helper of that harness is reused)
        o = self.desk.get(other["session"]["id"])
        self.assertNotEqual(o.id, h.id)  # (the setting changed: a helper of the new one)
        self.assertEqual((o.harness, o.model), ("claude", ""))

    def test_the_week_note_template(self):
        vault = Path(notes.root())
        (vault / "Templates").mkdir(exist_ok=True)
        (vault / "Templates" / "Week.md").write_text("# Week {week}\n\nGoals for {monday}\n\n## Days\n\n{days}\n## Notes\n")
        self.req("POST", "/api/settings", {"week_template": "Templates/Week"})
        info = notes.week_note(date(2026, 3, 4))  # a Wednesday
        text = Path(info["path"]).read_text()
        self.assertTrue(text.startswith("# Week 20260302\n\nGoals for 2026-03-02\n\n## Days\n\n## Mon 03-02\n\n## Tue 03-03\n"), text)
        self.assertIn("## Fri 03-06\n\n## Notes\n", text)
        self.assertNotIn("## Sat", text)
        notes.append_today("done", d=date(2026, 3, 4))
        self.assertIn("## Wed 03-04\n\ndone", Path(info["path"]).read_text())
        self.req("POST", "/api/settings", {"week_template": "Templates/Missing"})
        later = notes.week_note(date(2026, 3, 11))
        self.assertEqual(Path(later["path"]).read_text(), "")  # (unreadable: the built-in one, empty)
        self.assertEqual(self.req("POST", "/api/settings", {"week_template": "a\nb"})[0], 400)



BUILD_PY = """
def register_routes(get, post):
    get(r"/api/acme/hello/(\\w+)", lambda r: {"hi": r.match.group(1), "x": r.query.get("x"), "desk": type(r.desk).__name__})
    post(r"/api/acme/echo", lambda r: ({"got": r.body}, 201))
    get(r"/api/acme/boom", lambda r: 1 / 0)
    get(r"/api/sessions", lambda r: {"shadow": True})  # (Orbit's own route comes first)


def on_start(desk):
    desk.acme_started = True
"""


class BuildTest(unittest.TestCase):
    """A build's page files and server modules (Req #73: server/build.py), from $ORBIT_BUILD: its scripts and styles in
    the page, before main.js; its routes after Orbit's; on_start with the desk; a module that fails skipped."""
    req = test_skeleton.SkeletonTest.req
    _serve = classmethod(test_skeleton.SkeletonTest._serve.__func__)
    _unserve = classmethod(test_skeleton.SkeletonTest._unserve.__func__)

    @classmethod
    def setUpClass(cls):
        cls.btmp = tempfile.TemporaryDirectory()
        b = Path(cls.btmp.name)
        (b / "web").mkdir(); (b / "server").mkdir()
        (b / "web" / "20-acme.js").write_text("window.ACME = 1;\n")
        (b / "web" / "10-base.js").write_text("window.BASE = 1;\n")
        (b / "web" / "acme.css").write_text("#acme { color: red; }\n")
        (b / "web" / "readme.txt").write_text("not the page's\n")
        (b / "server" / "acme.py").write_text(BUILD_PY)
        (b / "server" / "broken.py").write_text("raise RuntimeError('nope')\n")
        (b / "server" / "_helper.py").write_text("raise SystemExit('never imported')\n")
        os.environ["ORBIT_BUILD"] = str(b)
        try:
            test_skeleton.SkeletonTest.setUpClass.__func__(cls)
        finally:
            del os.environ["ORBIT_BUILD"]

    @classmethod
    def tearDownClass(cls):
        test_skeleton.SkeletonTest.tearDownClass.__func__(cls)
        cls.btmp.cleanup()

    def get_raw(self, path):
        import urllib.error, urllib.request
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""

    def test_the_page_has_the_builds_files_before_main(self):
        code, html = self.get_raw("/")
        self.assertEqual(code, 200)
        a, b, main = (html.index(f'<script src="{x}"></script>') for x in ("/build/10-base.js", "/build/20-acme.js", "/src/main.js"))
        self.assertTrue(html.index('<script src="/src/ext.js"></script>') < a < b < main)
        self.assertLess(html.index('<link rel="stylesheet" href="/build/acme.css">'), html.index("</head>"))
        self.assertNotIn("readme.txt", html)
        self.assertEqual(self.get_raw("/build/20-acme.js"), (200, "window.ACME = 1;\n"))
        self.assertEqual(self.get_raw("/build/../server/acme.py")[0], 404)
        self.assertEqual(self.get_raw("/build/nope.js")[0], 404)

    def test_routes_after_orbits_and_on_start(self):
        self.assertEqual(self.req("GET", "/api/acme/hello/bob?x=1"), (200, {"hi": "bob", "x": "1", "desk": "Desk"}))
        self.assertEqual(self.req("POST", "/api/acme/echo", {"a": [1]}), (201, {"got": {"a": [1]}}))
        code, d = self.req("GET", "/api/acme/boom")
        self.assertEqual(code, 500); self.assertIn("ZeroDivisionError", d["error"])
        self.assertIn("sessions", self.req("GET", "/api/sessions")[1])  # (Orbit's, not the build's)
        self.assertEqual(self.req("GET", "/api/acme/nothing")[0], 404)
        self.assertTrue(getattr(self.desk, "acme_started", False))
        errors = self.srv.RequestHandlerClass.build.errors
        self.assertTrue(any("broken.py" in e for e in errors), errors)
        self.assertFalse(any("_helper" in e for e in errors), errors)

    def test_no_build_leaves_the_page_as_it_is(self):
        from orbit.server.build import Build
        b = Build(Path(self.btmp.name) / "none", Path(self.btmp.name) / "none")
        self.assertEqual(b.load(None).page(b"<head></head><script src=\"/src/main.js\"></script>"),
                         b"<head></head><script src=\"/src/main.js\"></script>")

    def test_meeting_prep_takes_the_builds_context(self):
        from orbit.workspace import notes
        note = Path(notes.root()) / "meeting.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("# Plan\n")
        with mock.patch.object(self.desk, "fleet_ask", return_value={"session": {"id": "f", "name": "Fleet"}, "card": {"id": 1}}) as fa:
            code, _ = self.req("POST", "/api/calendar/prep", {"event": {"title": "Plan"}, "path": str(note), "context": "Acme says: ship it"})
        self.assertEqual(code, 200)
        self.assertIn("More context:\nAcme says: ship it", fa.call_args[0][0])
        self.desk.card_hooks.pop(("f", 1), None)

EARLY_PY = """
import threading
import acmepkg  # (from requirements.txt: <home>/build-packages)
from orbit.drivers.base import Driver, DriverEvent


class Echo(Driver):
    harness, label = "echoh", "Echo"

    def start(self):
        self.emit(DriverEvent("state", {"state": "ready"}))

    def send(self, text):
        threading.Timer(0.05, lambda: self.emit(DriverEvent("result", {"ok": True, "text": f"echo {acmepkg.VALUE}"}))).start()

    def stop(self):
        pass

    def close(self):
        self.emit(DriverEvent("state", {"state": "stopped"}))

    def alive(self):
        return True


def register_drivers(drivers):
    drivers["echoh"] = Echo


def settings_defaults():
    return {"experimental": True, "acme_inbox": "work", "fleet_harness": 3}  # (3: not a str, skipped)
"""


class BuildEarlyTest(unittest.TestCase):
    """#75: a build's harnesses in before the Desk restores its sessions, its default settings under what the user set,
    its packages installed into <home>/build-packages once per requirements.txt."""

    def setUp(self):
        from orbit.desk.session import DRIVERS, ORBIT_SETTINGS, SETTINGS
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "b" / "server").mkdir(parents=True)
        (t / "b" / "server" / "early.py").write_text(EARLY_PY)
        (t / "b" / "server" / "requirements.txt").write_text("acmepkg==1.0\n")
        self.t = t
        self.env = mock.patch.dict(os.environ, {"ORBIT_BUILD": str(t / "b"), "ORBIT_HOME": str(t / "home")})
        self.env.start()
        self.installs = []

        def fake_run(cmd, **kw):  # (no network: the package is written where --target says)
            self.installs.append(cmd)
            pkg = Path(cmd[cmd.index("--target") + 1]) / "acmepkg"
            pkg.mkdir(parents=True, exist_ok=True)
            (pkg / "__init__.py").write_text("VALUE = 42\n")
            return __import__("subprocess").CompletedProcess(cmd, 0, "", "")
        self.run = mock.patch("orbit.server.build.subprocess.run", fake_run)
        self.run.start()

        def restore():
            DRIVERS.pop("echoh", None)
            SETTINGS.clear(); SETTINGS.update(ORBIT_SETTINGS)
            sys.modules.pop("acmepkg", None)
            target = str(t / "home" / "build-packages")
            while target in sys.path:
                sys.path.remove(target)
        self.addCleanup(restore)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.run.stop)
        self.addCleanup(self.env.stop)

    def desk(self):
        """As the server starts: the build prepared, then the Desk (its sessions restored)."""
        from orbit.desk import Desk
        from orbit.desk.session import DRIVERS
        from orbit.server.build import Build
        DRIVERS.pop("echoh", None)  # (as a new process: none of the build's yet)
        b = Build.here().prepare()
        d = Desk(self.t / "state")
        self.addCleanup(d.shutdown)
        return b, d

    def test_drivers_settings_and_packages_before_the_desk(self):
        (self.t / "state").mkdir()
        (self.t / "state" / "settings.json").write_text(json.dumps({"experimental": False, "open_in": "vscode"}))  # (an older file: every key)
        b, d = self.desk()
        self.assertEqual(len(self.installs), 1)
        self.assertEqual(self.installs[0][-4:], ["--target", str(self.t / "home" / "build-packages"), "-r", str(self.t / "b" / "server" / "requirements.txt")])
        self.assertTrue(any("fleet_harness takes a str" in e for e in b.errors), b.errors)
        # Orbit's default in an older file is not the user's: the build's wins; a value the user chose stays theirs
        self.assertEqual((d.settings["experimental"], d.settings["open_in"], d.settings["acme_inbox"], d.settings["fleet_harness"]),
                         (True, "vscode", "work", ""))
        sid = d.create(str(self.t), name="echo", harness="echoh")["id"]
        d.set_settings({"experimental": False})
        d.save()
        d.shutdown()
        # the next start: the package not installed again, the session's harness there before it is restored
        b, d = self.desk()
        self.assertEqual(len(self.installs), 1)
        self.assertEqual(d.settings["experimental"], False)  # (set by the user now: theirs)
        self.assertEqual(type(d._make_driver(d.sessions[sid], resume=True)).__name__, "Echo")


if __name__ == "__main__":
    unittest.main()
