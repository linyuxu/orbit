"""Gemini Live as GPT Live's transport (services/live/gemini.py): GPT Live's client events become Gemini's messages and
Gemini's server messages GPT Live's events, so session.py's call works unchanged. A fake socket stands in for Google."""

from __future__ import annotations

import json
import queue
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orbit.services.live import gemini  # noqa: E402
from orbit.services.live import ws as wsock  # noqa: E402


class FakeWS:
    def __init__(self):
        self.sent: list[dict] = []
        self.inbox: queue.Queue = queue.Queue()
        self.aborted = False

    def send(self, m):
        self.sent.append(json.loads(m))

    def recv(self):
        m = self.inbox.get()
        if m is None:
            raise wsock.Closed(1000, "bye")
        return m if isinstance(m, (bytes, str)) else json.dumps(m).encode()  # (Google sends binary frames)

    def abort(self):
        self.aborted = True
        self.inbox.put(None)

    def close(self, *a):
        self.abort()


class GeminiSocketTest(unittest.TestCase):
    def setUp(self):
        self.socks: list[FakeWS] = []
        self.urls: list[str] = []
        self._connect = wsock.connect

        def connect(url, headers=None, timeout=15.0):
            self.urls.append(url)
            s = FakeWS()
            self.socks.append(s)
            return s
        wsock.connect = connect
        self.logs: list = []
        self.g = gemini.GeminiSocket("AIzaTESTKEY", "gemini-4-live", "Kore", "cmn-CN", log=lambda *a, **k: self.logs.append((a, k)))

    def tearDown(self):
        wsock.connect = self._connect
        self.g.abort()

    def next_ev(self, timeout=2.0):
        t = time.time() + timeout
        while time.time() < t:
            try:
                return json.loads(self.g.q.get(timeout=0.1))
            except queue.Empty:
                continue
        raise AssertionError("no event")

    def wait_sent(self, sock, pred, timeout=2.0):
        t = time.time() + timeout
        while time.time() < t:
            hit = [m for m in sock.sent if pred(m)]
            if hit:
                return hit
            time.sleep(0.02)
        raise AssertionError(f"not sent: {sock.sent}")

    def start(self, announce=False):
        inp = [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "Session: alpha"}]},
               {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "earlier answer"}]}]
        if announce:
            inp.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "As soon as the call connects, say who"}]})
        self.g.send(json.dumps({"type": "session.start", "session": {"instructions": "Be Orbit's voice.", "input": inp}}))
        ws = self.socks[0]
        ws.inbox.put({"setupComplete": {}})
        ev = self.next_ev()
        self.assertEqual(ev["type"], "session.started")
        return ws

    def test_setup_history_and_audio(self):
        ws = self.start()
        self.assertIn("key=AIzaTESTKEY", self.urls[0])
        s = ws.sent[0]["setup"]
        self.assertEqual(s["model"], "models/gemini-4-live")
        self.assertEqual(s["generationConfig"]["responseModalities"], ["AUDIO"])
        self.assertEqual(s["generationConfig"]["speechConfig"], {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}, "languageCode": "cmn-CN"})
        self.assertIn("Be Orbit's voice.", s["systemInstruction"]["parts"][0]["text"])
        fd = s["tools"][0]["functionDeclarations"][0]
        self.assertEqual((fd["name"], fd["behavior"]), ("hand_to_agent", "NON_BLOCKING"))
        for k in ("inputAudioTranscription", "outputAudioTranscription", "sessionResumption", "contextWindowCompression"):
            self.assertIn(k, s)
        # the history after setupComplete: no reply asked
        cc = self.wait_sent(ws, lambda m: "clientContent" in m)[0]["clientContent"]
        self.assertEqual([t["role"] for t in cc["turns"]], ["user", "model"])
        self.assertTrue(cc["turns"][0]["parts"][0]["text"].startswith("[Orbit] "))
        self.assertFalse(cc["turnComplete"])
        self.g.send(json.dumps({"type": "session.input_audio.append", "audio": "AAAA"}))
        self.assertEqual(ws.sent[-1], {"realtimeInput": {"audio": {"data": "AAAA", "mimeType": "audio/pcm;rate=24000"}}})

    def test_announce_asks_for_a_reply(self):
        ws = self.start(announce=True)
        self.assertTrue(self.wait_sent(ws, lambda m: "clientContent" in m)[0]["clientContent"]["turnComplete"])

    def test_server_content_becomes_gpt_live_events(self):
        ws = self.start()
        ws.inbox.put({"serverContent": {"inputTranscription": {"text": "看一下 v23"}}})
        ev = self.next_ev()
        self.assertEqual((ev["type"], ev["delta"]), ("session.input_transcript.delta", "看一下 v23"))
        self.assertLessEqual(ev["start_ms"], ev["end_ms"])
        ws.inbox.put({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": "UklG"}}]},
                                        "outputTranscription": {"text": "好的"}}})
        a, b = self.next_ev(), self.next_ev()
        self.assertEqual((a["type"], a["delta"]), ("session.output_audio.delta", "UklG"))
        self.assertEqual((b["type"], b["delta"]), ("session.output_transcript.delta", "好的"))
        ws.inbox.put({"serverContent": {"interrupted": True}})
        self.assertEqual(self.next_ev()["type"], "orbit.flush")
        ws.inbox.put({"usageMetadata": {"totalTokenCount": 42}})
        self.assertEqual(self.next_ev()["usage"]["gemini"]["totalTokenCount"], 42)

    def test_tool_call_is_a_delegation_answered_by_orbit(self):
        ws = self.start()
        ws.inbox.put({"toolCall": {"functionCalls": [{"id": "fc1", "name": "hand_to_agent", "args": {}}]}})
        ev = self.next_ev()
        self.assertEqual((ev["type"], ev["delegation"]), ("session.delegation.created", {"id": "fc1", "target": "client"}))
        self.assertIsInstance(ev["offset_ms"], int)
        # Orbit's empty thinking (no "on it"): the call's response, silent
        self.g.send(json.dumps({"type": "session.thinking.append", "delegation_id": "fc1", "content": ""}))
        tr = self.wait_sent(ws, lambda m: "toolResponse" in m)
        r = tr[0]["toolResponse"]["functionResponses"][0]
        self.assertEqual((r["id"], r["name"], r["response"]["scheduling"]), ("fc1", "hand_to_agent", "SILENT"))
        # the result later: said now (a turn that asks for it); context: no reply
        self.g.send(json.dumps({"type": "session.thinking.append", "delegation_id": "fc1", "content": "request #3 done"}))
        self.assertFalse(ws.sent[-1]["clientContent"]["turnComplete"])
        self.g.send(json.dumps({"type": "session.commentary.append", "delegation_id": "fc1", "content": "v23 is at 61%"}))
        cc = ws.sent[-1]["clientContent"]
        self.assertTrue(cc["turnComplete"])
        self.assertIn("v23 is at 61%", cc["turns"][0]["parts"][0]["text"])
        self.assertEqual(len([m for m in ws.sent if "toolResponse" in m]), 1)  # (one response per call)

    def test_no_word_from_orbit_acks_when_idle(self):
        ws = self.start()
        ws.inbox.put({"toolCall": {"functionCalls": [{"id": "fc2", "name": "hand_to_agent"}]}})
        self.next_ev()
        r = self.wait_sent(ws, lambda m: "toolResponse" in m, timeout=gemini.ACK_WAIT_S + 1.5)[0]["toolResponse"]["functionResponses"][0]
        self.assertEqual(r["response"]["scheduling"], "WHEN_IDLE")

    def test_go_away_resumes_with_the_handle(self):
        ws = self.start()
        ws.inbox.put({"sessionResumptionUpdate": {"newHandle": "h-1", "resumable": True}})
        ws.inbox.put({"goAway": {"timeLeft": "5s"}})
        t = time.time() + 2
        while len(self.socks) < 2 and time.time() < t:
            time.sleep(0.02)
        self.assertEqual(len(self.socks), 2)
        s2 = self.socks[1]
        self.assertEqual(s2.sent[0]["setup"]["sessionResumption"], {"handle": "h-1"})
        self.assertTrue(ws.aborted)
        self.g.send(json.dumps({"type": "session.input_audio.append", "audio": "BBBB"}))
        self.assertEqual(s2.sent[-1]["realtimeInput"]["audio"]["data"], "BBBB")  # (the audio goes to the new one)

    def test_close_says_closed(self):
        self.start()
        self.g.send(json.dumps({"type": "session.close"}))
        self.assertEqual(self.next_ev()["type"], "session.closed")
        with self.assertRaises(wsock.Closed):
            for _ in range(5):
                self.g.recv()

    def test_a_refused_setup_is_an_error_before_start(self):
        self.g.send(json.dumps({"type": "session.start", "session": {"instructions": "x", "input": []}}))
        self.socks[0].inbox.put(None)  # (Google closed it: a bad model, a bad field)
        ev = self.next_ev()
        self.assertEqual(ev["type"], "error")
        self.assertIn("Gemini", ev["error"]["message"])


if __name__ == "__main__":
    unittest.main()
