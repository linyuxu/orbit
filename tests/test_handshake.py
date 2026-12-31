"""A process that starts slowly (Req room #77): while its driver's handshake runs (it said "starting", alive() still
false), a second request and a Continue wait in the queue, which moves at ready, rather than start a second process.
Run: uv run python -m unittest discover -s tests -p test_handshake.py -v
"""
import threading
import time
import unittest

import test_skeleton
from orbit.desk.session import DRIVERS
from orbit.drivers.base import Driver, DriverEvent


class SlowDriver(Driver):
    """A harness whose handshake takes HANDSHAKE_S on a thread (as a protocol agent's initialize can): ready after."""
    harness = "slow"
    label = "Slow"
    HANDSHAKE_S = 0.6
    made: list = []

    def __init__(self, **kw):
        super().__init__(**kw)
        self.ready = False
        self.sent: list = []
        SlowDriver.made.append(self)

    def start(self):
        self.emit(DriverEvent("state", {"state": "starting"}))

        def shake():
            time.sleep(self.HANDSHAKE_S)
            self.ready = True
            self.emit(DriverEvent("state", {"state": "ready"}))
        threading.Thread(target=shake, daemon=True).start()

    def alive(self):
        return self.ready

    def send(self, text):
        self.sent.append(text)
        self.emit(DriverEvent("result", {"ok": True, "text": "done"}))

    def stop(self):
        pass

    def close(self):
        self.ready = False


class HandshakeTest(test_skeleton.SkeletonTest):
    @classmethod
    def setUpClass(cls):
        DRIVERS["slow"] = SlowDriver
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        DRIVERS.pop("slow", None)

    def test_requests_during_the_handshake_wait_for_ready(self):
        SlowDriver.made.clear()
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "slow one", "harness": "slow"})
        self.assertEqual(code, 200, s)
        sid = s["id"]
        n0 = len(SlowDriver.made)  # (made at creation: its handshake runs now)
        for text in ("first", "second"):
            code, c = self.req("POST", f"/api/sessions/{sid}/send", {"text": text})
            self.assertEqual(code, 200, c)
        self.assertEqual(len(SlowDriver.made), n0, "a request during the handshake started another process")
        self.wait_card(sid, 2, ("completed",))
        self.assertEqual(len(SlowDriver.made), n0)
        self.assertEqual([t.rsplit("\n", 1)[-1] for t in SlowDriver.made[-1].sent], ["first", "second"])

    def test_a_handshake_stuck_too_long_may_start_again(self):
        from orbit.desk import driving
        SlowDriver.made.clear()
        code, s = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "stuck one", "harness": "slow"})
        sid = s["id"]
        n0 = len(SlowDriver.made)
        self.desk.get(sid).starting_since -= driving.STARTING_MAX_S + 1
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "go"})
        self.assertEqual(len(SlowDriver.made), n0 + 1)


if __name__ == "__main__":
    unittest.main()
