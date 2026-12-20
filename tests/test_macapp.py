"""The Mac app for another Mac (Settings → Machines → Mac app…): GET /mac/install.sh (this server's address and token in
it) and /mac/Orbit.zip (dist/Orbit.app, zipped by ditto); the script run end to end with HOME in a temporary folder:
the app in ~/Applications, app.json showing this server, the app opened (`open` stubbed; a running Orbit not touched).

Run: uv run python -m unittest discover -s tests -p test_macapp.py -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import test_skeleton


@unittest.skipUnless(sys.platform == "darwin", "the Mac app: on a Mac")
class MacAppTest(unittest.TestCase):
    req = test_skeleton.SkeletonTest.req
    _serve = classmethod(test_skeleton.SkeletonTest._serve.__func__)
    _unserve = classmethod(test_skeleton.SkeletonTest._unserve.__func__)

    @classmethod
    def setUpClass(cls):
        test_skeleton.SkeletonTest.setUpClass.__func__(cls)
        t = Path(cls.tmp.name)
        app = t / "dist" / "Orbit.app"  # (a stand-in build: an executable and a plist)
        (app / "Contents" / "MacOS").mkdir(parents=True)
        exe = app / "Contents" / "MacOS" / "Orbit"
        exe.write_text("#!/bin/sh\necho orbit\n")
        exe.chmod(0o755)
        (app / "Contents" / "Info.plist").write_text("<plist></plist>\n")
        from orbit.server import handler
        cls.patch = mock.patch.object(handler, "MACAPP", app)
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        test_skeleton.SkeletonTest.tearDownClass.__func__(cls)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=30) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def test_the_script_and_the_app(self):
        code, ctype, body = self.get("/mac/install.sh")
        self.assertEqual(code, 200)
        script = body.decode()
        from orbit.machines import remote
        self.assertIn(f"BASE='http://127.0.0.1:{self.port}'", script)
        self.assertIn(f"TOKEN='{remote.token(self.desk.state_dir)}'", script)
        code, ctype, z = self.get("/mac/Orbit.zip")
        self.assertEqual((code, ctype), (200, "application/zip"))
        self.assertTrue(z.startswith(b"PK"))

    def test_installed_end_to_end_in_a_home_of_its_own(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, home, True)
        stubs = home / "stubs"; stubs.mkdir()
        for name, text in (("open", f'#!/bin/sh\necho "$@" > "{home}/opened"\n'), ("pgrep", "#!/bin/sh\nexit 1\n")):
            (stubs / name).write_text(text); (stubs / name).chmod(0o755)
        (home / ".orbit").mkdir()
        (home / ".orbit" / "app.json").write_text(json.dumps({"keep": 1}))
        env = {"HOME": str(home), "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin"}
        r = subprocess.run(f"curl -fsSL 'http://127.0.0.1:{self.port}/mac/install.sh' | sh", shell=True, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        exe = home / "Applications" / "Orbit.app" / "Contents" / "MacOS" / "Orbit"
        self.assertTrue(exe.is_file() and os.access(exe, os.X_OK))
        cfg = json.loads((home / ".orbit" / "app.json").read_text())
        from orbit.machines import remote
        self.assertEqual(cfg, {"keep": 1, "server": f"http://127.0.0.1:{self.port}/?token={remote.token(self.desk.state_dir)}"})
        self.assertEqual(oct((home / ".orbit" / "app.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual((home / "opened").read_text().strip(), str(home / "Applications" / "Orbit.app"))
        self.assertIn("connected to", r.stdout)

    def test_no_app_built(self):
        from orbit.server import handler
        with mock.patch.object(handler, "MACAPP", Path(self.tmp.name) / "none.app"):
            code, _ = self.req("GET", "/mac/install.sh")
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()
