"""Gemini Live as a voice provider (Settings → Voice → Provider: Gemini): the server holds the session (a WebSocket to
Google; the key stays here) and the audio goes through it as the watch's does (server/watch.py: the page's RelayPC
posts the microphone, plays the down stream).

GeminiSocket stands in for the GPT Live WebSocket transport (session.py Call.create_ws, _ws_reader): it takes GPT Live's
client events and sends Gemini's, and gives back Gemini's server messages as GPT Live's events, so a call's transcript,
delegations, results, idle hang-up and notes work as they do with GPT Live:

  session.start {session: {instructions, input}}  → setup (systemInstruction, one tool: hand_to_agent, transcription
                                                     both ways, resumption, a sliding context window), then the
                                                     input as clientContent turns (history: no reply; the phone's
                                                     announce: a reply)
  session.input_audio.append {audio}               → realtimeInput.audio (PCM 16-bit, 24 kHz)
  session.thinking.append {delegation_id, content} → the tool call's response, SILENT (the first for a delegation),
                                                     else context (clientContent, turnComplete false)
  session.commentary.append {delegation_id, content} → said now: the tool call's response (WHEN_IDLE) if it has
                                                     none yet, else a clientContent turn that asks for it
  session.instructions.append                      → context
  session.close                                    → the socket closes; session.closed

  setupComplete                       → session.started
  serverContent.modelTurn inlineData  → session.output_audio.delta
  serverContent.input/outputTranscription → session.input/output_transcript.delta (start_ms: the call's clock)
  serverContent.interrupted           → orbit.flush (the relay's queued audio goes)
  toolCall hand_to_agent              → session.delegation.created (offset_ms: now; Orbit takes the user's words
                                        from the transcript, as with GPT Live)
  goAway                              → a new connection, resumed with the last handle (the call goes on)
  usageMetadata                       → session.usage.updated

Gemini has no standby (it bills audio by the token: $0.005 a minute in, $0.018 out, config.GEMINI_RATES).
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from typing import Any

from orbit.services.live import ws as wsock

GEMINI_WS = os.environ.get("ORBIT_GEMINI_WS", "wss://generativelanguage.googleapis.com")
PATH = "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
RATE = 24000
ACK_WAIT_S = 0.6  # a delegation's response waits this long for Orbit's word (an empty thinking: no "on it")
TOOL = "hand_to_agent"
NOTE = f"""
# How you act here (Gemini)
You are the voice; an agent does the work. Whenever the user asks for anything to be done, checked, found, changed,
switched, or answered from their work (code, sessions, files, runs), and when they ask to hang up, call {TOOL} at once
(no arguments needed: Orbit takes their words from the conversation). Never do the work or invent a result yourself.
Messages that start with "[Orbit]" come from Orbit, not from the user: follow them; never read them out as they are.
When one says to tell the user something, say it in your own words, briefly, in the user's language."""
_CLOSED = object()


def url(key: str) -> str:
    return f"{GEMINI_WS}{PATH}?key={key}"


class GeminiSocket:
    """GPT Live's WebSocket transport, spoken to Gemini Live (see the module's doc). send / recv / abort / close."""

    def __init__(self, key: str, model: str, voice: str = "", language: str = "", log=None):
        self.key, self.model, self.voice, self.language = key, model, voice, language
        self.log = log or (lambda *a, **k: None)
        self.q: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.n = 0
        self.ws = None
        self.setup: dict = {}
        self.handle = ""
        self.ended = False
        self.started = False
        self.dels: dict[str, dict] = {}  # function call id → {name, answered}
        self.ws = self._open()  # (a refused key: wsock.HandshakeError, as OpenAI's)

    # ------------------------------------------------------------------ the transport's surface
    def recv(self) -> str:
        m = self.q.get()
        if m is _CLOSED:
            self.q.put(_CLOSED)
            raise wsock.Closed(1000, "gemini closed")
        return m

    def send(self, msg: str) -> None:
        ev = json.loads(msg) if isinstance(msg, str) else msg
        t = ev.get("type", "")
        if t == "session.start":
            return self._start(ev.get("session") or {})
        if t == "session.input_audio.append":
            return self._out({"realtimeInput": {"audio": {"data": ev.get("audio") or "", "mimeType": f"audio/pcm;rate={RATE}"}}})
        did, text = str(ev.get("delegation_id") or ""), str(ev.get("content") or "")
        if t == "session.thinking.append":
            if did in self.dels and not self.dels[did]["answered"]:
                return self._answer(did, text or "Orbit passed it to the agent; its result comes later as an [Orbit] message.", "SILENT")
            if text:
                self._context(text)
            return
        if t == "session.commentary.append":
            if did in self.dels and not self.dels[did]["answered"]:
                return self._answer(did, f"Tell the user now: {text}", "WHEN_IDLE")
            return self._say(text)
        if t == "session.instructions.append":
            return self._context(text)
        if t == "session.close":
            self._emit({"type": "session.closed", "reason": "client"})
            self.close()

    def abort(self) -> None:
        self.ended = True
        ws = self.ws
        if ws is not None:
            ws.abort()
        self.q.put(_CLOSED)

    def close(self, code: int = 1000, reason: str = "") -> None:
        self.ended = True
        ws = self.ws
        if ws is not None:
            try:
                ws.close(code, reason)
            except OSError:
                ws.abort()
        self.q.put(_CLOSED)

    # ------------------------------------------------------------------ to Gemini
    def _open(self, handle: str = ""):
        ws = wsock.connect(url(self.key), timeout=15)
        threading.Thread(target=self._reader, args=(ws,), daemon=True, name="gemini-reader").start()
        if self.setup:  # (a reconnect: the same setup, resumed)
            s = json.loads(json.dumps(self.setup))
            s["setup"]["sessionResumption"] = {"handle": handle} if handle else {}
            ws.send(json.dumps(s))
        return ws

    def _out(self, m: dict) -> None:
        ws = self.ws
        if ws is None or self.ended:
            return
        try:
            ws.send(json.dumps(m))
        except OSError:
            pass

    def _start(self, se: dict) -> None:
        sys_text = str(se.get("instructions") or "") + "\n" + NOTE
        gen: dict[str, Any] = {"responseModalities": ["AUDIO"]}
        speech: dict[str, Any] = {}
        if self.voice:
            speech["voiceConfig"] = {"prebuiltVoiceConfig": {"voiceName": self.voice}}
        if self.language:
            speech["languageCode"] = self.language
        if speech:
            gen["speechConfig"] = speech
        self.setup = {"setup": {
            "model": f"models/{self.model}",
            "generationConfig": gen,
            "systemInstruction": {"parts": [{"text": sys_text}]},
            "tools": [{"functionDeclarations": [{
                "name": TOOL, "behavior": "NON_BLOCKING",
                "description": "Hand what the user just asked to Orbit's agent (any task, check, question about their "
                               "work, switching sessions, hanging up). Orbit takes their words from the conversation; "
                               "the result comes back later as an [Orbit] message."}]}],
            "realtimeInputConfig": {"automaticActivityDetection": {"silenceDurationMs": 700, "prefixPaddingMs": 200}},
            "inputAudioTranscription": {}, "outputAudioTranscription": {},
            "sessionResumption": {}, "contextWindowCompression": {"slidingWindow": {}},
        }}
        self._out(self.setup)
        turns, speak = [], False
        for it in se.get("input") or []:
            if not isinstance(it, dict) or it.get("type") != "message":
                continue
            text = "\n".join(str(c.get("text") or "") for c in it.get("content") or [] if isinstance(c, dict)).strip()
            if not text:
                continue
            role = it.get("role")
            if role == "assistant":
                turns.append({"role": "model", "parts": [{"text": text}]})
            else:
                turns.append({"role": "user", "parts": [{"text": ("[Orbit] " if role == "developer" else "") + text}]})
                speak = speak or (role == "developer" and "As soon as the call connects" in text)  # (the phone's announce)
        self.pending = {"clientContent": {"turns": turns, "turnComplete": speak}} if turns else None

    def _answer(self, did: str, result: str, scheduling: str) -> None:
        d = self.dels.get(did)
        if not d or d["answered"]:
            return
        d["answered"] = True
        self._out({"toolResponse": {"functionResponses": [{"id": did, "name": d["name"],
                                                           "response": {"result": result, "scheduling": scheduling}}]}})

    def _context(self, text: str) -> None:
        self._out({"clientContent": {"turns": [{"role": "user", "parts": [{"text": f"[Orbit] (context, do not reply) {text}"}]}],
                                     "turnComplete": False}})

    def _say(self, text: str) -> None:
        self._out({"clientContent": {"turns": [{"role": "user", "parts": [{"text": f"[Orbit] Tell the user now: {text}"}]}],
                                     "turnComplete": True}})

    # ------------------------------------------------------------------ from Gemini
    def _ms(self) -> int:
        return int((time.time() - self.t0) * 1000)

    def _emit(self, ev: dict) -> None:
        with self.lock:
            self.n += 1
            ev.setdefault("event_id", f"g{self.n}")
        self.q.put(json.dumps(ev, ensure_ascii=False))

    def _reader(self, ws) -> None:
        try:
            while True:
                m = ws.recv()
                try:
                    msg = json.loads(m.decode() if isinstance(m, bytes) else m)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(msg, dict):
                    self._on(msg)
        except wsock.Closed as e:
            why = f"{e.code} {e.reason}".strip()
        except OSError as e:
            why = str(e)
        if ws is not self.ws or self.ended:
            return  # (an old connection after a resume, or ours closed)
        if self.handle and self.started:  # (the connection's ~10 min lifetime, or a drop: resumed, the call goes on)
            self.log("gemini_resume", why=why[:200])
            try:
                self.ws = self._open(self.handle)
                return
            except OSError as e:
                why = f"resume failed: {e}"
        if not self.started:
            self._emit({"type": "error", "error": {"message": f"Gemini: {why}"[:300]}})
        self.ended = True
        self.q.put(_CLOSED)

    def _on(self, m: dict) -> None:
        if "setupComplete" in m:
            first = not self.started
            self.started = True
            if first:
                self._emit({"type": "session.started", "session": {"id": f"gemini-{int(self.t0)}"}})
                if getattr(self, "pending", None):
                    self._out(self.pending)
                    self.pending = None
            return
        if "sessionResumptionUpdate" in m:
            u = m["sessionResumptionUpdate"] or {}
            if u.get("resumable") and u.get("newHandle"):
                self.handle = u["newHandle"]
            return
        if "goAway" in m:
            self.log("gemini_goaway", time_left=str((m["goAway"] or {}).get("timeLeft")))
            if self.handle and not self.ended:  # (before it closes: a new connection, resumed)
                old = self.ws
                try:
                    self.ws = self._open(self.handle)
                    if old is not None:
                        old.abort()
                except OSError as e:
                    self.log("gemini_resume_failed", error=str(e)[:200])
            return
        if "toolCall" in m:
            for fc in (m["toolCall"] or {}).get("functionCalls") or []:
                did = str(fc.get("id") or "")
                if not did or did in self.dels:
                    continue
                self.dels[did] = {"name": fc.get("name") or TOOL, "answered": False}
                self._emit({"type": "session.delegation.created", "delegation": {"id": did, "target": "client"},
                            "offset_ms": self._ms()})
                tm = threading.Timer(ACK_WAIT_S, self._answer, args=(did, "Orbit passed it to the agent. Tell the "
                                     "user briefly that you are on it; the result comes later as an [Orbit] message.", "WHEN_IDLE"))
                tm.daemon = True
                tm.start()
            return
        if "toolCallCancellation" in m:
            self.log("gemini_tool_cancelled", ids=(m["toolCallCancellation"] or {}).get("ids"))
            return
        if "usageMetadata" in m:
            self._emit({"type": "session.usage.updated", "usage": {"gemini": m["usageMetadata"]}})
        sc = m.get("serverContent")
        if not isinstance(sc, dict):
            return
        if sc.get("interrupted"):
            self._emit({"type": "orbit.flush"})
        for part in (sc.get("modelTurn") or {}).get("parts") or []:
            d = part.get("inlineData") if isinstance(part, dict) else None
            if d and str(d.get("mimeType", "")).startswith("audio/") and d.get("data"):
                self.q.put(json.dumps({"type": "session.output_audio.delta", "delta": d["data"]}))
        for key, typ in (("inputTranscription", "session.input_transcript.delta"),
                         ("outputTranscription", "session.output_transcript.delta")):
            tr = sc.get(key)
            if isinstance(tr, dict) and tr.get("text"):
                now = self._ms()
                self._emit({"type": typ, "delta": tr["text"], "start_ms": max(0, now - 200), "end_ms": now})
