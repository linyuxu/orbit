"""A voice call with Gemini Live (Settings → Voice → Provider: Gemini; services/live/gemini.py): the page starts it as
any call (/api/live/start), the server holds Google's session and relays the audio as the watch's (up: PCM posts;
down: frames). A fake Gemini Live server (a WebSocket speaking its JSON) stands in for Google: setup, the user's words
transcribed, a tool call becoming a request with those words, the voice's audio down, an interruption flushing it,
the hang-up into a note card. Never calls Google.
"""

import base64
import hashlib
import json
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fake_live
import test_skeleton
from test_live_watch import Down, pcm, wait
from orbit.services import keys
from orbit.services.live import gemini

GKEY = "AIza" + "g" * 35
GUID = fake_live.GUID


class FakeGemini:
    """Google's Live API, as much as a call needs: one connection at a time."""

    def __init__(self):
        self.got: list[dict] = []
        self.sock = None
        self.lock = threading.Lock()
        self.paths: list[str] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.paths.append(self.path)
                if f"key={GKEY}" not in self.path:
                    self.send_response(400)
                    self.end_headers()
                    return
                accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + GUID).encode()).digest()).decode()
                self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                                  f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
                self.wfile.flush()
                self.close_connection = True
                fake.serve(self.request)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base(self):
        return f"ws://127.0.0.1:{self.srv.server_address[1]}"

    def serve(self, sock: socket.socket):
        with self.lock:
            self.sock = sock
        try:
            while True:
                fin, op, data, masked = fake_live.read_client_frame(sock)
                if op == 0x8:
                    break
                if op not in (0x1, 0x2):
                    continue
                m = json.loads(data)
                with self.lock:
                    self.got.append(m)
                if "setup" in m:
                    self.send({"setupComplete": {}})
        except (ConnectionError, OSError, ValueError):
            pass
        finally:
            with self.lock:
                if self.sock is sock:
                    self.sock = None

    def send(self, m: dict):
        with self.lock:
            if self.sock is not None:
                self.sock.sendall(fake_live.server_frame(0x2, json.dumps(m).encode()))  # (binary, as Google's)

    def of(self, key):
        with self.lock:
            return [m[key] for m in self.got if key in m]

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


class LiveGeminiTest(test_skeleton.SkeletonTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.g = FakeGemini()
        cls._ws, gemini.GEMINI_WS = gemini.GEMINI_WS, cls.g.base
        keys.set_key(cls.state, "gemini", GKEY)
        cls.desk.set_settings({"live_provider": "gemini", "live_ack": False, "live_gemini_voice": "Kore"})

    @classmethod
    def tearDownClass(cls):
        gemini.GEMINI_WS = cls._ws
        cls.g.stop()
        super().tearDownClass()

    def tearDown(self):
        c = self.desk.live.call
        if c is not None and not c.ended:
            c.hang_up()

    def test_a_gemini_call_end_to_end(self):
        s = self.new_session("Gem")
        code, r = self.req("POST", "/api/live/start", {"sid": s["id"], "sdp": "relay"})
        self.assertEqual(code, 200, r)
        self.assertEqual((r["relay"], r["sdp"], r["rate"]), (True, "", 24000))
        setup = self.g.of("setup")[0]
        self.assertEqual(setup["model"], "models/gemini-4-live")
        self.assertEqual(setup["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Kore")
        self.assertIn('session named "Gem"', setup["systemInstruction"]["parts"][0]["text"])
        self.assertTrue(wait(lambda: self.g.of("clientContent")))  # (the session's state and history, after setup)
        st = self.req("GET", "/api/live")[1]
        self.assertEqual((st["call"], st["phase"]), (r["call"], "listening"))

        down = Down(self.port, r["call"])
        self.assertEqual(down.status, 200)
        import http.client
        up = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        up.request("POST", f"/api/live/watch/{r['call']}/up", body=pcm(2400, 300), headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(up.getresponse().status, 204)
        ri = wait(lambda: self.g.of("realtimeInput"))
        self.assertEqual(ri[0]["audio"]["mimeType"], "audio/pcm;rate=24000")
        self.assertEqual(len(base64.b64decode(ri[0]["audio"]["data"])), 4800)

        # the user's words, then the voice hands them over: a request with those words
        self.g.send({"serverContent": {"inputTranscription": {"text": "帮我看一下 rel014 的结果"}}})
        time.sleep(0.3)
        self.g.send({"toolCall": {"functionCalls": [{"id": "fc-1", "name": "hand_to_agent", "args": {}}]}})
        cards = wait(lambda: [c for c in self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"] if "rel014" in (c.get("text") or "") and c.get("kind") != "note"], timeout=15)
        self.assertTrue(cards, "no request card")
        self.assertIn("rel014", cards[0]["text"])
        tr = wait(lambda: self.g.of("toolResponse"))
        self.assertEqual(tr[0]["functionResponses"][0]["id"], "fc-1")

        # the voice's audio down; spoken over: flushed
        self.g.send({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000",
                                                                               "data": base64.b64encode(pcm(2400, 900)).decode()}}]},
                                       "outputTranscription": {"text": "好的"}}})
        self.assertTrue(wait(lambda: down.audio()))
        self.g.send({"serverContent": {"interrupted": True}})
        self.assertTrue(wait(lambda: [f for t, f in down.frames if t == b"j" and f.get("t") == "flush"]))

        # hang up: Google's socket closes; the call ends with a note card
        code, st = self.req("POST", "/api/live/stop", {"call": r["call"]})
        self.assertEqual(code, 200, st)
        self.assertTrue(wait(lambda: self.desk.live.call.ended))
        self.assertTrue(wait(lambda: self.g.sock is None))
        notes = wait(lambda: [c for c in self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"] if c.get("kind") == "note"], timeout=10)
        self.assertTrue(notes)
        self.assertTrue(down.done.wait(5))

    def test_an_app_offer_stays_gpt_live(self):
        """The phone's side button: the app's own WebRTC offer cannot relay; with Gemini chosen it still goes to GPT
        Live (here: no OpenAI key, so it says that one is missing, not Gemini's)."""
        s = self.new_session("SideButton")
        code, r = self.req("POST", "/api/live/start", {"sid": s["id"], "sdp": "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n"})
        self.assertEqual((code, r.get("need")), (400, "openai-key"), r)

    def test_no_gemini_key_says_which(self):
        keys.set_key(self.state, "gemini", None)
        try:
            s = self.new_session("NoKey")
            code, r = self.req("POST", "/api/live/start", {"sid": s["id"], "sdp": "relay"})
            self.assertEqual((code, r.get("need")), (400, "gemini-key"), r)
        finally:
            keys.set_key(self.state, "gemini", GKEY)


if __name__ == "__main__":
    unittest.main()
