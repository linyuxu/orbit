"""The ⌘J shells of a window, over one stream (GET /api/shells/stream).

A browser keeps 6 connections to a server; a stream per shell (the window's, each side tab's) left the requests too few,
and the shell froze. A window opens one stream; its first event names it ({"t": "mux", "mid"}); a shell is added to it
(POST /api/shells/mux/MID/watch {key, id}) and taken off (…/unwatch {key}). Each of its events (screen, data, reset,
exit) comes tagged with the key the page gave (one per viewer: two views of a shell each get its screen). "gone": the
shell is not there (the server restarted: the page makes a new one). Another machine's shell (NAME~ID) comes through
here: this server reads that server's stream for it.
"""

from __future__ import annotations

import base64
import json
import queue
import threading
import uuid

from orbit.machines import federation, remote

MUXES: dict[str, "Mux"] = {}
LOCK = threading.Lock()


class Mux:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.q: queue.Queue = queue.Queue()
        self.watches: dict[str, object] = {}  # key → what stops it (a local shell's sink, a remote reader)
        self.lock = threading.Lock()

    def stop(self, key: str) -> None:
        with self.lock:
            w = self.watches.pop(key, None)
        if w is not None:
            w.stop()

    def close(self) -> None:
        with self.lock:
            ws, self.watches = list(self.watches.values()), {}
        for w in ws:
            w.stop()


class _Local:
    """A shell of this server: its events into the mux, tagged."""

    def __init__(self, mux: Mux, key: str, sh) -> None:
        self.mux, self.key, self.sh = mux, key, sh
        with sh.lock:  # (its screen first, then what it writes: nothing between them is lost or doubled)
            sh.subs.append(self)
            mux.q.put({"t": "screen", "d": base64.b64encode(bytes(sh.buf)).decode(), **sh.public(), "key": key})
        if not sh.alive:
            mux.q.put({"t": "exit", "code": sh.code, "key": key})

    def put(self, ev: dict) -> None:  # (the shell's subscriber interface: Shell._emit)
        self.mux.q.put({**ev, "key": self.key})

    def stop(self) -> None:
        self.sh.unsubscribe(self)


class _Remote:
    """A shell of another machine: its stream read there (server to server), its events into the mux, tagged."""

    def __init__(self, mux: Mux, key: str, state_dir, ref: str) -> None:
        self.mux, self.key, self.stopped, self.up = mux, key, False, None
        name, shid = federation.split(ref) or ("", "")
        info = remote.load(state_dir).get(name) if name else None
        if not info:
            raise KeyError(ref)
        self.url, self.token = f"{info['url']}/api/shell/{shid}/stream", info["token"]
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.url, headers={"Authorization": f"Bearer {self.token}"})
        try:
            self.up = urllib.request.urlopen(req, timeout=60)  # (a ping every 15 s keeps it going)
            for line in self.up:
                if self.stopped:
                    break
                if line.startswith(b"data: "):
                    try:
                        ev = json.loads(line[6:])
                    except ValueError:
                        continue
                    self.mux.q.put({**ev, "key": self.key})
        except (urllib.error.HTTPError, OSError, ValueError):
            pass
        finally:
            if not self.stopped:  # its stream ended there (that server restarted, the shell went): gone
                self.mux.q.put({"t": "gone", "key": self.key})
            try:
                self.up and self.up.close()
            except OSError:
                pass

    def stop(self) -> None:
        self.stopped = True
        try:
            if self.up is not None:
                self.up.fp.raw._sock.shutdown(2)  # (its read ends now, not at the next ping)
        except (AttributeError, OSError):
            pass


def new() -> Mux:
    m = Mux()
    with LOCK:
        MUXES[m.id] = m
    return m


def drop(m: Mux) -> None:
    with LOCK:
        MUXES.pop(m.id, None)
    m.close()


def watch(desk, mid: str, key: str, shid: str) -> tuple[dict, int]:
    with LOCK:
        m = MUXES.get(mid)
    if m is None:
        return {"error": "no such shell stream"}, 410
    if not key or not shid:
        return {"error": "key and id are required"}, 400
    m.stop(key)
    try:
        if "~" in shid:
            w = _Remote(m, key, desk.state_dir, shid)
        else:
            w = _Local(m, key, desk.shells.get(shid))
    except KeyError:
        return {"error": "no such shell"}, 404
    with m.lock:
        m.watches[key] = w
    return {"ok": True}, 200


def unwatch(mid: str, key: str) -> tuple[dict, int]:
    with LOCK:
        m = MUXES.get(mid)
    if m is not None:
        m.stop(key)
    return {"ok": True}, 200
