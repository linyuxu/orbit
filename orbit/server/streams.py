"""Server-Sent Events: the page's live updates and the ⌘J shells' output."""

from __future__ import annotations

import json
import queue
from pathlib import Path


class Streams:
    """Handler methods that stream."""

    def _sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        from urllib.parse import parse_qs, urlparse
        q = self.desk.subscribe(delta=parse_qs(urlparse(self.path).query).get("delta") == ["1"])  # (card patches)
        try:
            self._sse_write({"t": "hello", "sessions": self.desk.all_sessions(), "groups": self.desk.all_groups(),
                             "home": str(Path.home()),  # (the page writes it as ~)
                             "machines": self.desk.federation.machines() if self.desk.federation else []})
            while not self.desk.shells.closed:  # (the server shutting down: the stream ends, the page connects again)
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._sse_write(ev)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.desk.unsubscribe(q)

    def _shell_stream(self, shid: str) -> None:
        try:
            sh = self.desk.shells.get(shid)
        except KeyError:
            return self._json({"error": "no such shell"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q, screen = sh.subscribe()
        try:
            import base64
            self._sse_write({"t": "screen", "d": base64.b64encode(screen).decode(), **sh.public()})
            if not sh.alive:
                self._sse_write({"t": "exit", "code": sh.code})
            while not self.desk.shells.closed:  # (the server shutting down: the stream ends, the page connects again)
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._sse_write(ev)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            sh.unsubscribe(q)
            self.close_connection = True  # (an event stream has no length: it ends only with its connection)

    def _shell_mux(self) -> None:
        """GET /api/shells/stream: a window's ⌘J shells over one stream (shellmux.py)."""
        from orbit.server import shellmux
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        m = shellmux.new()
        try:
            self._sse_write({"t": "mux", "mid": m.id})
            while not self.desk.shells.closed:
                try:
                    ev = m.q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._sse_write(ev)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            shellmux.drop(m)
            self.close_connection = True

    def _sse_write(self, ev: dict | str) -> None:
        data = ev if isinstance(ev, str) else json.dumps(ev, ensure_ascii=False)
        self.wfile.write(b"data: " + data.encode() + b"\n\n")
        self.wfile.flush()
