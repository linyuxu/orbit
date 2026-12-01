"""Places: folders the user added to the Files panel (Files → Places: "Go to a folder…", a file opened outside every
session's folder), kept by the server so every screen has the same ones, and searched by ⌘P → All Files with the
open sessions' folders (workspace/findfiles.py). A place is a path as typed: /…, ~/…, or /@MACHINE/… (another
machine's: searched there). Kept in <state>/places.json, sent to every page as {"t": "places", "places"}.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

PLACES_MAX = 100
PATH_MAX = 1000


def split_remote(p: str) -> tuple[str, str] | None:
    """/@NAME/rest → (NAME, the path there: /rest, or ~/… for /@NAME/~/…); None: this machine's."""
    if not p.startswith("/@"):
        return None
    name, _, rest = p[2:].partition("/")
    if not name:
        return None
    rest = "/" + rest
    return name, ("~" + rest[2:] if rest == "/~" or rest.startswith("/~/") else rest)


class Places:
    """Desk methods: the user's places (see the module)."""

    def _places_file(self) -> Path:
        return self.state_dir / "places.json"

    def places(self) -> list[str]:
        try:
            d = json.loads(self._places_file().read_text())
        except (OSError, ValueError):
            return []
        return [p for p in d if isinstance(p, str)] if isinstance(d, list) else []

    def set_places(self, places: object) -> list[str]:
        """The whole list, as a page has it now. ValueError: not a list of folder paths."""
        if not isinstance(places, list) or any(not isinstance(p, str) for p in places):
            raise ValueError("places is a list of folder paths")
        clean: list[str] = []
        for p in places:
            p = p.strip()
            if len(p) > 1:
                p = p.rstrip("/")
            if not p or len(p) > PATH_MAX or not p.startswith(("/", "~")) or "\0" in p:
                raise ValueError(f"not a folder path: {p[:80]}")
            if p not in clean:
                clean.append(p)
        if len(clean) > PLACES_MAX:
            raise ValueError(f"at most {PLACES_MAX} places")
        with self.lock:
            f = self._places_file()
            tmp = f.with_name(f"places.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(clean))
            tmp.replace(f)
        self.broadcast({"t": "places", "places": clean})
        return clean

    def local_places(self) -> list[str]:
        """This machine's places, ~ expanded."""
        return [os.path.expanduser(p) for p in self.places() if split_remote(p) is None]

    def remote_places(self) -> dict[str, list[str]]:
        """Another machine's places, by its name, as paths there."""
        out: dict[str, list[str]] = {}
        for p in self.places():
            r = split_remote(p)
            if r:
                out.setdefault(r[0], []).append(r[1])
        return out
