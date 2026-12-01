"""The Calendar's meetings: where a meeting's note is (the `meeting_notes` setting, POST /api/calendar/note), and what
Prep asks a Fleet helper.

Run: uv run python -m unittest discover -s tests -v
"""

import json
import os
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import test_skeleton
from orbit.desk import meetings
from orbit.workspace import notes

class MeetingsTest(test_skeleton.SkeletonTest):
    def setUp(self):
        self.req("POST", "/api/settings", {"meeting_notes": "{vault}/Meetings/{date} {title}.md"})

    def event(self, title="Design review: v2/Plan", **kw):
        start = datetime(2026, 11, 24, 14, 30).timestamp()
        return {"id": "e1", "title": title, "start": start, "end": start + 3600, "organizer": "Alice Chen",
                "people": ["Bob Li"], "guests": [{"name": "Bob Li", "status": "accepted"}], "link": "https://zoom.us/j/1",
                "notes": "x" * 9000, **kw}

    # ------------------------------------------------------------------ the note's place
    def test_default_note_is_in_the_vault_and_made_once(self):
        code, d = self.req("POST", "/api/calendar/note", {"event": self.event()})
        self.assertEqual(code, 200, d)
        want = Path(os.path.realpath(notes.root())) / "Meetings" / "2026-11-24 Design review v2 Plan.md"
        self.assertEqual((d["path"], d["exists"], d["created"]), (str(want), False, False))
        self.assertNotIn("text", d)
        self.assertFalse(want.exists())  # (asking does not make it)
        d = self.req("POST", "/api/calendar/note", {"event": self.event(), "create": True})[1]
        self.assertTrue(d["created"] and d["exists"])
        text = want.read_text()
        self.assertTrue(text.startswith("# Design review: v2/Plan\n"), text)
        for line in ("- **When** Tue 2026-11-24 14:30–15:30", "- **Organizer** Alice Chen", "- **With** Bob Li",
                     "- **Join** https://zoom.us/j/1", "## Notes"):
            self.assertIn(line, text)
        self.assertEqual(d["text"], text)
        want.write_text(text + "mine\n")
        d = self.req("POST", "/api/calendar/note", {"event": self.event(), "create": True})[1]
        self.assertEqual((d["created"], d["text"].endswith("mine\n")), (False, True))  # (an existing note is kept)

    def test_the_setting_moves_it_under_the_data_root(self):
        code, st = self.req("POST", "/api/settings", {"meeting_notes": " {data}/calendar_notes/{YYYYMM}/{DD}_{HHMM}_{title}.md "})
        self.assertEqual((code, st["meeting_notes"]), (200, "{data}/calendar_notes/{YYYYMM}/{DD}_{HHMM}_{title}.md"))
        d = self.req("POST", "/api/calendar/note", {"event": self.event(title="1:1"), "create": True})[1]
        want = Path(os.path.realpath(notes.data_root())) / "calendar_notes" / "202611" / "24_1430_1 1.md"
        self.assertEqual(d["path"], str(want))
        self.assertTrue(want.is_file())
        for bad, says in (("/etc/x.md", "starts with"), ("{vault}/../x.md", ". or .."), ("{vault}/{who}.md", "no {who}"),
                          ("{vault}/x.txt", "ends with .md"), ("{vault}/", "a path"), ("{data}/a//b.md", ". or ..")):
            code, e = self.req("POST", "/api/settings", {"meeting_notes": bad})
            self.assertEqual(code, 400, bad)
            self.assertIn(says, e["error"], bad)
        self.assertEqual(self.req("GET", "/api/settings")[1]["meeting_notes"], st["meeting_notes"])  # (unchanged)

    def test_a_title_cannot_leave_the_folder(self):
        for title in ("../../etc/passwd", "..", "/abs/olute", "a\\b", "\x00\n"):
            p = meetings.note_path("{vault}/Meetings/{title}.md", self.event(title=title))
            self.assertEqual(p.parent, Path(os.path.realpath(notes.root())) / "Meetings", title)
        self.assertEqual(meetings.note_path("{vault}/{title}.md", self.event(title="..")).name, "Meeting.md")
        self.assertEqual(self.req("POST", "/api/calendar/note", {"event": {"title": "x"}})[0], 400)  # (no start)

    # ------------------------------------------------------------------ Prep
    def test_prep_asks_a_helper_with_the_meeting(self):
        path = self.req("POST", "/api/calendar/note", {"event": self.event(), "create": True})[1]["path"]
        asked = []
        fake = lambda text, cwd: asked.append(text) or {"session": {"id": "s", "name": "Helper"}, "card": {"id": 1}}
        with mock.patch.object(self.desk, "fleet_ask", side_effect=fake):
            code, d = self.req("POST", "/api/calendar/prep", {"event": self.event(), "path": path})
        self.assertEqual(code, 200, d)
        self.desk.card_hooks.pop(("s", 1), None)
        self.assertIn("- Title: Design review: v2/Plan", asked[0])
        self.assertIn(f"notes in {os.path.realpath(notes.root())}", asked[0])


if __name__ == "__main__":
    unittest.main()
