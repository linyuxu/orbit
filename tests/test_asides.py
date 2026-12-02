"""Ask in place in a Markdown file (orbit/desk/asidefile.py): the answer written into the file, under the text."""

import json
import time
import unittest
from pathlib import Path

import test_skeleton
from orbit.desk import asidefile


class AsideFileTest(test_skeleton.SkeletonTest):
    def test_the_answer_goes_into_the_file_under_its_placeholder(self):
        """A question asked in a file (origin: aside, path): its placeholder callout is replaced when the request ends,
        the title's link the request's, the "*Answering…*" line the answer, quoted; the rest of the file as it was
        (an edit made meanwhile kept). A placeholder no longer there: nothing written."""
        s = self.new_session("aside-file")
        p = Path(self.work, "notes.md")
        p.write_text("# Notes\n\nRank IC is used here.\n\n> [!question] why rank? · [#…](orbit://aside/af1)\n> *Answering…*\n\nTail.\n")
        origin = {"kind": "aside", "id": "af1", "path": str(p), "lines": "3", "quote": "Rank IC is used here.", "ask": "why rank?"}
        code, c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "About notes.md:3 … why rank?", "origin": origin})
        self.assertEqual(code, 200, c)
        p.write_text(p.read_text().replace("Tail.", "Tail, edited meanwhile."))  # (the user typing on)
        self.wait_card(s["id"], c["id"], ("completed",))
        end = time.time() + 5
        while time.time() < end and "orbit://aside/af1" in p.read_text():
            time.sleep(0.05)
        text = p.read_text()
        self.assertIn(f"> [!question] why rank? · [#{c['id']}](orbit://session/{s['id']}#{c['id']})", text)
        self.assertIn("> answer: About notes.md:3", text)
        self.assertNotIn("Answering…", text)
        self.assertIn("Tail, edited meanwhile.", text)
        self.assertTrue(text.startswith("# Notes\n\nRank IC is used here.\n\n> [!question]"))
        # deleted before its answer: nothing written
        p.write_text("Nothing here.\n")
        o2 = {**origin, "id": "af2"}
        code, c2 = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "again", "origin": o2})
        self.wait_card(s["id"], c2["id"], ("completed",))
        time.sleep(0.5)
        self.assertEqual(p.read_text(), "Nothing here.\n")

    def test_an_aside_origin_is_an_answers_or_a_files(self):
        s = self.new_session("aside-origin")
        bad = {"kind": "aside", "id": "x1", "quote": "q", "ask": "?"}
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": bad})[0], 400)
        ok = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": {**bad, "path": "/tmp/x.md", "lines": "4-6"}})[1]
        self.assertEqual((ok["origin"]["path"], ok["origin"]["lines"]), ("/tmp/x.md", "4-6"))
        self.assertNotIn("card", ok["origin"])

    def test_a_pdfs_notes_are_found_by_its_source(self):
        """A PDF's notes: <vault>/PDF notes/<title>.md, made once with its title and source, found again by the source
        (not the title); a placeholder appended there only (no other file)."""
        src = "https://arxiv.org/pdf/2410.24210"
        code, n = self.req("POST", "/api/pdfnotes", {"source": src, "title": "Attention / Is All", "create": False})
        self.assertEqual((code, n["path"]), (200, ""))
        n = self.req("POST", "/api/pdfnotes", {"source": src, "title": "Attention / Is All", "create": True})[1]
        self.assertTrue(n["path"].endswith("/PDF notes/Attention Is All.md"), n["path"])
        self.assertIn(f"Source: {src}", n["text"])
        again = self.req("POST", "/api/pdfnotes", {"source": src, "title": "another title", "create": True})[1]
        self.assertEqual(again["path"], n["path"])
        code, r = self.req("POST", "/api/pdfnotes/append", {"path": n["path"], "text": "> [!question] q · [#…](orbit://aside/p1)\n> *Answering…*"})
        self.assertEqual(code, 200, r)
        self.assertTrue(Path(n["path"]).read_text().endswith("> *Answering…*\n"))
        self.assertEqual(self.req("POST", "/api/pdfnotes/append", {"path": str(Path(self.work, "x.md")), "text": "t"})[0], 400)

    def test_a_file_is_served_in_ranges(self):
        """/api/raw serves a byte range when asked (206, Content-Range; a big PDF's first page needs only its start),
        the last n bytes, and the whole file (Accept-Ranges) otherwise; a range past its end: the whole file."""
        import urllib.parse
        import urllib.request
        p = Path(self.work, "r.bin"); p.write_bytes(bytes(range(256)) * 4)  # 1024 bytes
        url = f"http://127.0.0.1:{self.port}/api/raw?path=" + urllib.parse.quote(str(p))
        def get(rng=None):
            rq = urllib.request.Request(url, headers={"Range": rng} if rng else {})
            with urllib.request.urlopen(rq, timeout=10) as r:
                return r.status, r.headers.get("Content-Range"), r.headers.get("Accept-Ranges"), r.read()
        st, cr, ar, body = get()
        self.assertEqual((st, cr, ar, len(body)), (200, None, "bytes", 1024))
        self.assertEqual(get("bytes=10-19")[:2] + (get("bytes=10-19")[3],), (206, "bytes 10-19/1024", bytes(range(10, 20))))
        self.assertEqual(get("bytes=1000-")[1], "bytes 1000-1023/1024")
        self.assertEqual(get("bytes=-4")[3], bytes([252, 253, 254, 255]))
        self.assertEqual(get("bytes=5000-6000")[0], 200)

    def test_apply_appends_when_the_waiting_line_was_edited(self):
        t = "a\n\n> [!question] q · [#…](orbit://aside/z9)\n> my own note\n\nb"
        out = asidefile.apply(t, "z9", "> [!question] q · [#3](orbit://session/S#3)", ["> ans"])
        self.assertEqual(out, "a\n\n> [!question] q · [#3](orbit://session/S#3)\n> my own note\n> ans\n\nb")


if __name__ == "__main__":
    unittest.main()
