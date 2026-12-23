"""HTTPS by Tailscale (machines/https.py), the guard that sends plain network HTTP to it, and the phone's app routes."""

import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from orbit.machines import https, remote

TS_HOST = "box.tail0000.ts.net"


class HttpsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from orbit.desk import Desk
        from orbit.server import make_server
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.state = t / "state"
        cls.desk = Desk(cls.state)
        cls.srv = make_server(0, cls.desk, schedules=t / "schedules.json")
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass.port = cls.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.token = remote.token(cls.state)
        # A tailscale that answers like a machine whose serve hands :8443 to this server (or nothing: TS_OFF)
        cls.fake = t / "tailscale"
        cls.fake.write_text(f"""#!/bin/sh
case "$*" in
  "status --json") echo '{{"Self": {{"DNSName": "{TS_HOST}."}}, "CertDomains": ["{TS_HOST}"]}}' ;;
  "serve status --json")
    if [ -f "{t}/on" ]; then
      echo '{{"Web": {{"{TS_HOST}:8443": {{"Handlers": {{"/": {{"Proxy": "http://127.0.0.1:{cls.port}"}}}}}}}}}}'
    else echo '{{}}'; fi ;;
  "serve --bg --https=8443 http://127.0.0.1:{cls.port}") touch "{t}/on" ;;
  "serve --https=8443 off") rm -f "{t}/on" ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
""")
        cls.fake.chmod(cls.fake.stat().st_mode | stat.S_IEXEC)
        cls._env = os.environ.get("ORBIT_TAILSCALE")
        os.environ["ORBIT_TAILSCALE"] = str(cls.fake)

    @classmethod
    def tearDownClass(cls):
        if cls._env is None:
            os.environ.pop("ORBIT_TAILSCALE", None)
        else:
            os.environ["ORBIT_TAILSCALE"] = cls._env
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.desk.shutdown()
        cls.tmp.cleanup()

    def tearDown(self):
        https.save(self.state, {"on": False})

    def raw(self, path, method="GET", headers=None, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers or {},
                                     data=json.dumps(body).encode() if body is not None else None)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_switch_on_and_off(self):
        st = self.raw("/api/sharing?fresh=1")
        self.assertEqual(st[0], 200)
        h = json.loads(st[2])["https"]
        self.assertEqual((h["available"], h["on"], h["host"], h["error"]), (True, False, TS_HOST, ""))
        code, _, b = self.raw("/api/https", "POST", body={"on": True})
        on = json.loads(b)
        self.assertEqual(code, 200, b)
        self.assertEqual((on["on"], on["url"], on["port"]), (True, f"https://{TS_HOST}:8443", 8443))
        self.assertEqual(on["phone_url"], f"https://{TS_HOST}:8443/m/?token={self.token}")
        self.assertEqual(on["ipad_url"], f"https://{TS_HOST}:8443/?token={self.token}")  # (Settings → Machines → Tablet…)
        self.assertEqual(https.saved_url(self.state), f"https://{TS_HOST}:8443")  # what the guard reads
        off = json.loads(self.raw("/api/https", "POST", body={"on": False})[2])
        self.assertFalse(off["on"])
        self.assertEqual(https.saved_url(self.state), "")
        # another machine may not switch it
        code, _, _ = self.raw("/api/https", "POST", {"Host": f"{TS_HOST}:8443", "X-Forwarded-Proto": "https",
                                                      "Authorization": f"Bearer {self.token}"}, {"on": True})
        self.assertEqual(code, 403)

    def test_plain_http_from_the_network_goes_to_https(self):
        https.save(self.state, {"on": True, "url": f"https://{TS_HOST}:8443"})
        net = {"Host": f"100.64.0.9:{self.port}", "Authorization": f"Bearer {self.token}"}
        code, h, _ = self.raw("/api/version?x=1", headers=net)
        self.assertEqual((code, h.get("Location")), (308, f"https://{TS_HOST}:8443/api/version?x=1"))
        self.assertEqual(self.raw("/api/sessions", "POST", net, {})[0], 421)  # a body is not sent on: refused
        # through Tailscale's HTTPS: served (with the token), refused without it
        tls = {"Host": f"{TS_HOST}:8443", "X-Forwarded-Proto": "https"}
        self.assertEqual(self.raw("/api/version", headers={**tls, "Authorization": f"Bearer {self.token}"})[0], 200)
        self.assertEqual(self.raw("/api/version", headers=tls)[0], 401)
        # this machine itself: plain HTTP as before
        self.assertEqual(self.raw("/api/version")[0], 200)

    def test_without_https_nothing_is_redirected(self):
        code, _, _ = self.raw("/api/version", headers={"Host": f"100.64.0.9:{self.port}", "Authorization": f"Bearer {self.token}"})
        self.assertEqual(code, 200)

    def test_the_ipad_app(self):
        """The full page as an iPad's home-screen app: its manifest starts it at /?app=1 with the token (its own storage),
        and that start is the page itself with the cookie, no redirect (the browser's link still redirects)."""
        tls = {"Host": f"{TS_HOST}:8443", "X-Forwarded-Proto": "https"}
        code, _, b = self.raw("/manifest.webmanifest", headers={**tls, "Cookie": f"orbit_token={self.token}"})
        self.assertEqual(code, 200, b)
        m = json.loads(b)
        self.assertEqual((m["start_url"], m["scope"], m["id"], m["display"]), (f"/?app=1&token={self.token}", "/", "/", "standalone"))
        self.assertEqual(self.raw("/manifest.webmanifest", headers=tls)[0], 401)
        code, h, b = self.raw(f"/?app=1&token={self.token}", headers=tls)
        self.assertEqual(code, 200)
        self.assertIn(self.token, h.get("Set-Cookie", ""))
        self.assertIn(b'rel="manifest" href="/manifest.webmanifest"', b)
        self.assertIn(b'apple-mobile-web-app-capable', b)
        code, h, _ = self.raw(f"/?token={self.token}", headers=tls)  # (a browser's link: to the address without it)
        self.assertEqual((code, h.get("Location")), (302, "/"))

    def test_the_phone_app(self):
        tls = {"Host": f"{TS_HOST}:8443", "X-Forwarded-Proto": "https"}
        # the link: the page itself (it keeps the token and takes it out of the address), and the cookie
        code, h, b = self.raw(f"/m/?token={self.token}", headers=tls)
        self.assertEqual(code, 200)
        self.assertIn(self.token, h.get("Set-Cookie", ""))
        self.assertIn(f'manifest.webmanifest?token={self.token}'.encode(), b)
        code, h, _ = self.raw(f"/m?token={self.token}", headers=tls)  # /m: to /m/, the query kept
        self.assertEqual((code, h.get("Location")), (301, f"/m/?token={self.token}"))
        # the home-screen app keeps its own storage: its manifest starts it with the token
        code, _, b = self.raw("/m/manifest.webmanifest", headers={**tls, "Cookie": f"orbit_token={self.token}"})
        self.assertEqual(code, 200, b)
        m = json.loads(b)
        self.assertEqual((m["start_url"], m["scope"], m["display"]), (f"/m/?token={self.token}", "/m/", "standalone"))
        self.assertEqual(self.raw("/m/manifest.webmanifest", headers=tls)[0], 401)
        # a browser that opens the address without the link: a page that says how to get it
        code, h, b = self.raw("/m/", headers={**tls, "Accept": "text/html"})
        self.assertEqual((code, h.get("Content-Type")), (401, "text/html; charset=utf-8"))
        self.assertIn("Settings → Machines → Phone…".encode(), b)
        self.assertIn(b"Orbit on box", b)
        # icons: fetched without the cookie
        for icon in ("/m/icon-192.png", "/m/icon-512.png", "/m/apple-touch-icon.png", "/vendor/fonts/Inter-latin.woff2"):
            code, h, _ = self.raw(icon, headers=tls)
            self.assertEqual(code, 200, icon)
            self.assertIn(h.get("Content-Type"), ("image/png", "font/woff2"), icon)
        self.assertEqual(self.raw("/vendor/fonts/../../index.html", headers=tls)[0], 401)  # (only the font files)

    def test_the_android_app_downloads(self):
        """The APK android/install.sh builds (dist/Orbit.apk): with the token (the Android app… code), as a download
        Chrome installs; without it, refused; not built, a 404 that says how."""
        from orbit.server import handler
        tls = {"Host": f"{TS_HOST}:8443", "X-Forwarded-Proto": "https"}
        old = handler.APK
        try:
            handler.APK = Path(self.state) / "Orbit.apk"
            self.assertEqual(self.raw(f"/android/Orbit.apk?token={self.token}", headers=tls)[0], 404)
            handler.APK.write_bytes(b"PK\x03\x04 an apk")
            code, h, b = self.raw(f"/android/Orbit.apk?token={self.token}", headers=tls)
            self.assertEqual((code, h.get("Content-Type"), b), (200, "application/vnd.android.package-archive", b"PK\x03\x04 an apk"))
            self.assertIn("attachment", h.get("Content-Disposition", ""))
            self.assertEqual(self.raw("/android/Orbit.apk", headers=tls)[0], 401)
            st = json.loads(self.raw("/api/https", "POST", body={"on": True})[2])
            self.assertEqual((st["android_url"], st["android_built"]), (f"https://{TS_HOST}:8443/android/Orbit.apk?token={self.token}", True))
        finally:
            handler.APK = old
            self.raw("/api/https", "POST", body={"on": False})
        # the built-in Chinese: every slice its stylesheet names is there, and served
        import re
        css = (Path(__file__).resolve().parent.parent / "web/vendor/fonts/orbit-cjk.css").read_text()
        files = re.findall(r"url\(/vendor/fonts/([\w-]+\.woff2)\)", css)
        self.assertGreater(len(files), 50)
        for f in files:
            self.assertTrue((Path(__file__).resolve().parent.parent / "web/vendor/fonts" / f).is_file(), f)
        self.assertEqual(self.raw(f"/vendor/fonts/{files[0]}", headers=tls)[0], 200)
        self.assertNotIn("1F680", css)  # (emoji: the system's colour ones)


if __name__ == "__main__":
    unittest.main()


class MacAppCliTest(unittest.TestCase):
    """The macOS app's binary is its CLI only when SHLVL is set; a server Orbit.app started has none."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.state.mkdir()
        self.fake = Path(self.tmp.name) / "Tailscale"
        self.saved = {k: os.environ.get(k) for k in ("ORBIT_TAILSCALE", "SHLVL")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        os.environ["ORBIT_TAILSCALE"] = str(self.fake)
        os.environ.pop("SHLVL", None)  # as under Orbit.app (launchd)

    def tailscale(self, body: str):
        self.fake.write_text("#!/bin/sh\n" + body)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IEXEC)

    def test_called_as_a_cli_without_a_shell(self):
        # (Python, not sh: sh sets SHLVL itself)
        self.fake.write_text(f"""#!{sys.executable}
import json, os, sys
if not os.environ.get("SHLVL"):
    print("The Tailscale GUI failed to start: (Tailscale.CLIError error 3.)")
elif sys.argv[1:] == ["status", "--json"]:
    print(json.dumps({{"Self": {{"DNSName": "{TS_HOST}."}}, "CertDomains": ["{TS_HOST}"]}}))
elif sys.argv[1:] == ["serve", "status", "--json"]:
    print("{{}}")
""")
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IEXEC)
        st = https.status(self.state, 8770, fresh=True)
        self.assertEqual((st["host"], st["on"], st["error"]), (TS_HOST, False, ""))

    def test_an_answer_that_is_not_json_is_its_error(self):
        self.tailscale('echo "The Tailscale GUI failed to start: (Tailscale.CLIError error 3.)"\n')
        st = https.status(self.state, 8770, fresh=True)
        self.assertEqual(st["error"], "tailscale: The Tailscale GUI failed to start: (Tailscale.CLIError error 3.)")
        self.tailscale("exit 0\n")
        self.assertEqual(https.status(self.state, 8770, fresh=True)["error"], "tailscale: no answer")

    def test_a_renamed_machine_is_served_at_its_new_name(self):
        """Tailscale keeps what it serves by the machine's name: renamed, only the old name was served and told."""
        on = Path(self.tmp.name) / "served"
        both = f'{{"Handlers": {{"/": {{"Proxy": "http://127.0.0.1:8770"}}}}}}'
        self.tailscale(f"""case "$*" in
  "status --json") echo '{{"Self": {{"DNSName": "{TS_HOST}."}}, "CertDomains": ["{TS_HOST}"]}}' ;;
  "serve status --json") if [ -f "{on}" ]; then echo '{{"Web": {{"{TS_HOST}:8443": {both}, "old.tail.ts.net:8443": {both}}}}}'
    else echo '{{"Web": {{"old.tail.ts.net:8443": {both}}}}}'; fi ;;
  "serve --bg --https=8443 http://127.0.0.1:8770") touch "{on}" ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
""")
        for _ in range(2):  # (healed, then found so: the old name still listed beside it)
            st = https.status(self.state, 8770, fresh=True)
            self.assertEqual((st["on"], st["url"], st["error"]), (True, f"https://{TS_HOST}:8443", ""))
            self.assertTrue(on.exists())
        self.assertEqual(https.saved_url(self.state), f"https://{TS_HOST}:8443")
