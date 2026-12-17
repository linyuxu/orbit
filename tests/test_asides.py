"""Ask in place in a Markdown file (orbit/desk/asidefile.py): the answer written into the file, under the text."""

import json
import re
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
        self.assertIn(f"> [!question]- why rank? · [#{c['id']}](orbit://session/{s['id']}#{c['id']})", text)  # (answered: folded)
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

    def test_a_follow_up_is_answered_in_its_callout(self):
        """A follow-up's placeholder is a line in its question's callout: answered, its words stay, its link is the
        request's, its "*Answering…*" line the answer; the head is untouched."""
        t = ("a\n\n> [!question]- q · [#3](orbit://session/S#3)\n> first answer\n>\n"
             "> **Follow-up:** and? · [#…](orbit://aside/f2)\n> *Answering…*\n\nb")
        out = asidefile.apply(t, "f2", asidefile.title_line("and?", "S", 4), ["> second", "> answer"], asidefile.link("S", 4))
        self.assertEqual(out, "a\n\n> [!question]- q · [#3](orbit://session/S#3)\n> first answer\n>\n"
                              "> **Follow-up:** and? · [#4](orbit://session/S#4)\n> second\n> answer\n\nb")

    def test_an_aside_origin_is_an_answers_or_a_files(self):
        s = self.new_session("aside-origin")
        bad = {"kind": "aside", "id": "x1", "quote": "q", "ask": "?"}
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": bad})[0], 400)
        ok = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": {**bad, "path": "/tmp/x.md", "lines": "4-6"}})[1]
        self.assertEqual((ok["origin"]["path"], ok["origin"]["lines"]), ("/tmp/x.md", "4-6"))
        self.assertNotIn("card", ok["origin"])
        auto = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": {**bad, "card": 168.504}})  # (in a turn of its own)
        self.assertEqual((auto[0], auto[1]["origin"]["card"]), (200, 168.504), auto)
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": {**bad, "card": True}})[0], 400)

    def test_an_aside_is_deleted(self):
        """Deleted: its requests hidden (kept so over restarts: the session's hidden list); refused while one runs."""
        s = self.new_session("aside-delete")
        o = {"kind": "aside", "id": "d1", "card": 1, "quote": "q", "ask": "?"}
        c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "slow job", "origin": o})[1]
        self.wait_card(s["id"], c["id"], ("running",))
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/aside", {"id": "d1", "delete": True})[0], 400)
        self.req("POST", f"/api/sessions/{s['id']}/stop")
        self.wait_card(s["id"], c["id"], ("cancelled",))
        code, r = self.req("POST", f"/api/sessions/{s['id']}/aside", {"id": "d1", "delete": True})
        self.assertEqual((code, r["hidden"]), (200, [c["id"]]), r)
        self.assertTrue(next(x for x in self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"] if x["id"] == c["id"]).get("hidden"))
        self.assertIn(c["id"], self.desk.get(s["id"]).hidden)
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/aside", {"id": "nope", "delete": True})[0], 400)

    def test_a_files_answered_question_is_removed_by_its_request(self):
        """A file's answered callout names its request (SID#CID), not its aside: delete by {cid} hides that aside's
        requests, and they stay hidden over a server restart (its card and folded line gone after it too)."""
        s = self.new_session("aside-remove")
        p = Path(self.work, "rm.md")
        p.write_text("Rank IC.\n\n> [!question] why? · [#…](orbit://aside/rm1)\n> *Answering…*\n")
        o = {"kind": "aside", "id": "rm1", "path": str(p), "lines": "1", "quote": "Rank IC.", "ask": "why?"}
        c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "About rm.md:1 why?", "origin": o})[1]
        plain = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "a plain one"})[1]
        self.wait_card(s["id"], plain["id"], ("completed",))
        self.assertEqual(self.req("POST", f"/api/sessions/{s['id']}/aside", {"cid": plain["id"], "delete": True})[0], 400)  # (not an aside)
        code, r = self.req("POST", f"/api/sessions/{s['id']}/aside", {"cid": c["id"], "delete": True})
        self.assertEqual((code, r["hidden"]), (200, [c["id"]]), r)
        type(self)._unserve()
        type(self)._serve()
        cards = {x["id"]: x for x in self.req("GET", f"/api/sessions/{s['id']}/cards")[1]["cards"]}
        self.assertTrue(cards[c["id"]].get("hidden"), cards[c["id"]])
        self.assertFalse(cards[plain["id"]].get("hidden"))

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
        # a Note taken out (deleted, or turned into a question): its lines and the blank lines before them; nothing else
        note = "> [!note] mine\n> *p.2* › “text”"
        self.req("POST", "/api/pdfnotes/append", {"path": n["path"], "text": note})
        before = Path(n["path"]).read_text()
        code, r = self.req("POST", "/api/pdfnotes/remove", {"path": n["path"], "block": note})
        self.assertEqual(code, 200, r)
        after = Path(n["path"]).read_text()
        self.assertNotIn("[!note]", after)
        self.assertEqual(after, before.replace("\n\n" + note, ""))
        self.assertEqual(self.req("POST", "/api/pdfnotes/remove", {"path": n["path"], "block": note})[0], 400)  # (not there)
        self.assertEqual(self.req("POST", "/api/pdfnotes/remove", {"path": str(Path(self.work, "x.md")), "block": "t"})[0], 400)
        # a conversation's notes (kind "session"): <vault>/Session notes/<its name>.md, found by its orbit:// source
        sn = self.req("POST", "/api/pdfnotes", {"kind": "session", "source": "orbit://session/abc", "title": "My session", "create": True})[1]
        self.assertTrue(sn["path"].endswith("/Session notes/My session.md"), sn["path"])
        self.assertEqual(self.req("POST", "/api/pdfnotes", {"kind": "session", "source": "orbit://session/abc", "title": "", "create": False})[1]["path"], sn["path"])

    def test_save_image_goes_to_downloads(self):
        """The documents' menu, Save image: the bytes into Downloads ($ORBIT_DOWNLOADS here), never over a file there
        ("name (2).png"); the name cut to a file's name; nothing to save refused."""
        import base64, os, tempfile
        d = tempfile.mkdtemp()
        os.environ["ORBIT_DOWNLOADS"] = d
        self.addCleanup(os.environ.pop, "ORBIT_DOWNLOADS", None)
        data = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
        a = self.req("POST", "/api/downloads", {"name": "../../etc/chart.png", "data": data})[1]
        b = self.req("POST", "/api/downloads", {"name": "chart.png", "data": data})[1]
        self.assertEqual(a["path"], os.path.join(d, "chart.png"))
        self.assertEqual(b["path"], os.path.join(d, "chart (2).png"))
        self.assertEqual(Path(a["path"]).read_bytes(), b"\x89PNG\r\n\x1a\nfake")
        self.assertEqual(self.req("POST", "/api/downloads", {"name": "x.png", "data": ""})[0], 400)

    def test_a_pages_notes_are_kept_beside_the_pdfs(self):
        """A page's notes (kind "page"): <vault>/Page notes/<title>.md, found by the source, as a PDF's; an unknown kind
        refused; a placeholder appended there too; an aside origin may say which page (html)."""
        src = "/tmp/report.html"
        n = self.req("POST", "/api/pdfnotes", {"kind": "page", "source": src, "title": "Report", "create": True})[1]
        self.assertTrue(n["path"].endswith("/Page notes/Report.md"), n["path"])
        self.assertIn(f"Source: {src}", n["text"])
        self.assertEqual(self.req("POST", "/api/pdfnotes", {"kind": "page", "source": src, "title": "", "create": False})[1]["path"], n["path"])
        self.assertEqual(self.req("POST", "/api/pdfnotes", {"source": src, "title": "", "create": False})[1]["path"], "")  # (not a PDF's)
        self.assertEqual(self.req("POST", "/api/pdfnotes", {"kind": "doc", "source": src, "title": "x", "create": True})[0], 400)
        code, _ = self.req("POST", "/api/pdfnotes/append", {"path": n["path"], "text": "> [!question] q · [#…](orbit://aside/h1)\n> *Answering…*"})
        self.assertEqual(code, 200)
        s = self.new_session("page-origin")
        o = {"kind": "aside", "id": "h1", "quote": "q", "ask": "?", "path": n["path"], "html": src}
        c = self.req("POST", f"/api/sessions/{s['id']}/send", {"text": "t", "origin": o})[1]
        self.assertEqual(c["origin"]["html"], src)

    def test_a_shown_page_carries_its_source_and_the_ask_script(self):
        """A page shown (orbit-agent show, or an .html file shown as a page) is served with pageasides.js and its source:
        the file's path, else its text's hash (the same text again: the same source, its notes found again). quiet:
        stored, no event."""
        import urllib.request
        def page(pid):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/show/{pid}", timeout=10) as r:
                return r.read().decode()
        p = Path(self.work, "r.html"); p.write_text("<html><head><title>R</title></head><body><p>Hi</p></body></html>")
        r = self.req("POST", "/api/show", {"path": str(p), "title": "R", "quiet": True})[1]
        body = page(r["id"])
        self.assertIn("/* Orbit: Ask Anywhere in this page */", body)
        m = re.search(r"window\.__ORBIT_PAGE__ = (\{.*?\});", body)
        self.assertEqual(json.loads(m.group(1).replace("<\\/", "</"))["source"], str(p.resolve()))
        h1 = self.req("POST", "/api/show", {"html": "<p>same</p>", "title": "A"})[1]
        h2 = self.req("POST", "/api/show", {"html": "<p>same</p>", "title": "B"})[1]
        src = lambda pid: re.search(r'"source": "(page:[0-9a-f]+)"', page(pid)).group(1)
        self.assertEqual(src(h1["id"]), src(h2["id"]))
        self.assertEqual(page(h1["id"]).count("/* Orbit: Ask Anywhere in this page */"), 1)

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
