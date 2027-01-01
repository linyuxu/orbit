"""The page itself, in real browsers (Chromium and WebKit): the paths that broke before and that only a browser shows.
A group's home stays in front after a reload; ⌘- goes back across groups; the icon picker searches (Chinese too) and
Enter takes the first match; a home widget is dragged by its head without selecting text; Space folds a group in the
left panel; the phone's conversation wears its group's tint.

Skipped without Playwright or its browsers. Run:
  uv run --with playwright python -m unittest discover -s tests -p test_ui_smoke.py -v
  (first time: uv run --with playwright playwright install chromium webkit)
ORBIT_UI_BROWSERS=chromium (or webkit) runs one of them.
"""

import json
import re
import shlex
import sys
import urllib.parse
from urllib.parse import quote
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import test_skeleton

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # (the suite runs without it: these are skipped)
    sync_playwright = None

ED = "#fbody .host:not([hidden]) .cm-content"  # (the file in front's editor; the composer has one too)
def png(path, w, h):
    """A plain PNG of w×h (a gradient), for the image viewer."""
    import struct, zlib
    rows = b"".join(b"\x00" + b"".join(bytes([x * 255 // w, y * 255 // h, 160]) for x in range(w)) for y in range(h))
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


READY = "() => typeof S !== 'undefined' && S.groups && S.groups.length > 0"  # (the groups come with the sessions)


def text_pdf(path, pages):
    """A small PDF with a line of text on each page (Helvetica): PDF.js lays it over the page, selectable."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        body = ("BT /F1 18 Tf 72 700 Td " + " 0 -24 Td ".join(f"({ln}) Tj" for ln in text.split("\n")) + " ET").encode()  # (a line each)
        objs.append(f"<< /Length {len(body)} >>\nstream\n{body.decode()}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    Path(path).write_bytes(bytes(out))


def form_pdf(path, text, fields=20):
    """A one-page PDF form: a line of text at the top, then `fields` text fields (AcroForm widgets) under it, listed from
    the bottom of the page up: PDF.js draws them as inputs over the page, each with a z-index higher than the last, so
    the fields right under the text have the highest."""
    body = f"BT /F1 18 Tf 72 740 Td ({text}) Tj ET".encode()
    n0 = 6  # (the widgets' first object number)
    widgets = [f"<< /Type /Annot /Subtype /Widget /FT /Tx /T (f{i}) /Rect [72 {130 + i * 30} 540 {154 + i * 30}] /F 4 /P 5 0 R /DA (/Helv 12 Tf 0 g) >>"
               for i in range(fields)]
    refs = " ".join(f"{n0 + i} 0 R" for i in range(fields))
    objs = [f"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [{refs}] /DA (/Helv 12 Tf 0 g) /DR << /Font << /Helv 3 0 R >> >> /NeedAppearances true >> >>",
            "<< /Type /Pages /Kids [5 0 R] /Count 1 >>", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            f"<< /Length {len(body)} >>\nstream\n{body.decode()}\nendstream",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /Helv 3 0 R >> >> /Contents 4 0 R /Annots [{refs}] >>",
            *widgets]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    Path(path).write_bytes(bytes(out))


@unittest.skipIf(sync_playwright is None, "Playwright is not installed (uv run --with playwright …)")
class UiSmokeTest(test_skeleton.SkeletonTest):
    maxDiff = None
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pw = sync_playwright().start()
        cls.browsers = {}
        for name in os.environ.get("ORBIT_UI_BROWSERS", "chromium,webkit").split(","):
            try:
                cls.browsers[name.strip()] = getattr(cls.pw, name.strip()).launch()
            except Exception:  # (not installed: `playwright install …`)
                pass
        if not cls.browsers:
            cls.pw.stop()
            super().tearDownClass()
            raise unittest.SkipTest("no Playwright browser installed (playwright install chromium webkit)")
        # Silent pages: Playwright mutes Chromium, not WebKit, whose dictation and chime tests were heard on the Mac.
        # Every element plays at volume 0, every Web Audio graph through a gain of 0 (what is asserted is what plays).
        mute = """(() => { const P = HTMLMediaElement.prototype, play = P.play; P.play = function () { try { this.volume = 0; } catch (e) {} return play.call(this); };
          if (window.AudioNode) { const C = AudioNode.prototype.connect; AudioNode.prototype.connect = function (d, ...a) {
            if (window.AudioDestinationNode && d instanceof AudioDestinationNode && !this.__mute) { const g = this.context.createGain(); g.__mute = true; g.gain.value = 0; C.call(this, g); return C.call(g, d); }
            return C.call(this, d, ...a); }; } })()"""
        for b in cls.browsers.values():
            make = b.new_context
            def muted(*a, _make=make, **k):
                ctx = _make(*a, **k)
                ctx.add_init_script(mute)
                return ctx
            b.new_context = muted

    @classmethod
    def tearDownClass(cls):
        for b in cls.browsers.values():
            b.close()
        cls.pw.stop()
        super().tearDownClass()

    # ------------------------------------------------------------------ helpers
    def each(self):
        """(browser name, a fresh page on Orbit) per browser: its own context, so nothing is remembered between them.
        A failure names its browser (the page's title says which)."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1280, "height": 860})
            page = ctx.new_page()
            errors = []
            # (a ResizeObserver loop is the browser's note under load, no error of the page's: scriptguard.js ignores it too)
            page.on("pageerror", lambda e: errors.append(str(e)) if "ResizeObserver loop" not in str(e) else None)
            try:
                yield name, page
            finally:
                ctx.close()
            self.assertEqual(errors, [], f"page errors in {name}")

    def open(self, page, path="/"):
        page.goto(f"http://127.0.0.1:{self.port}{path}")
        page.wait_for_function(READY if path == "/" else "() => typeof S !== 'undefined'", timeout=15000)
        page.wait_for_timeout(300)

    def experimental(self, on):
        """Settings → Experimental shown and Ask Anywhere on there (or both off), for every screen of this server."""
        self.req("POST", "/api/settings", {"experimental": on, "exp_ask": on})
        if on:
            self.addCleanup(lambda: self.req("POST", "/api/settings", {"experimental": False, "exp_ask": False}))

    def group(self, name, **style):
        code, g = self.req("POST", "/api/groups", {"name": name})
        self.assertEqual(code, 200, g)
        if style:
            self.req("POST", f"/api/groups/{g['id']}/style", style)
        return g["id"]

    def session_in(self, gid, name):
        s = self.new_session(name)
        self.req("POST", f"/api/sessions/{s['id']}/update", {"group": gid})
        return s["id"]

    def groups(self):
        return {g["id"]: g for g in self.req("GET", "/api/sessions")[1]["groups"]}

    # ------------------------------------------------------------------ tests
    def test_skill_picker_uses_each_harness_invocation_in_same_folder(self):
        folder = Path(self.work) / "skill-completion"
        skill = folder / ".agents" / "skills" / "finance-review"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: finance-review\ndescription: Review finance records\n---\n")
        (folder / ".claude").mkdir()
        (folder / ".claude" / "skills").symlink_to("../.agents/skills", target_is_directory=True)
        sessions = {}
        for harness in ("codex", "claude"):
            code, session = self.req("POST", "/api/sessions", {"cwd": str(folder), "harness": harness, "name": harness + " skills"})
            self.assertEqual(code, 200, session)
            sessions[harness] = session["id"]
        for name, page in self.each():
            with self.subTest(browser=name):
                self.open(page)
                for harness, expected in (("codex", "$finance-review "), ("claude", "/finance-review ")):
                    page.evaluate("sid => switchTo(sid)", sessions[harness])
                    editor = page.locator("#inputhost .cm-content")
                    editor.click()
                    page.keyboard.type("/finance-review")
                    row = page.locator("#mentionpop .row").filter(has_text="/finance-review")
                    row.wait_for(state="visible")
                    row.click()
                    self.assertEqual(page.evaluate("input.value"), expected)

    def test_codex_picker_offers_enabled_desktop_plugin_skill(self):
        folder = Path(self.work) / "plugin-completion"
        folder.mkdir()
        codex_home = Path(self.work) / "plugin-codex"
        marketplace = Path(self.work) / "plugin-marketplace"
        skill = marketplace / "plugins" / "chrome" / "skills" / "control-chrome"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: control-chrome\ndescription: Control existing Chrome tabs\n---\n")
        codex_home.mkdir()
        (codex_home / "config.toml").write_text(
            f'[marketplaces.bundled]\nsource_type = "local"\nsource = "{marketplace}"\n'
            '[plugins."chrome@bundled"]\nenabled = true\n')
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            code, session = self.req("POST", "/api/sessions", {"cwd": str(folder), "harness": "codex", "name": "plugin skills"})
            self.assertEqual(code, 200, session)
            for name, page in self.each():
                with self.subTest(browser=name):
                    self.open(page)
                    page.evaluate("sid => switchTo(sid)", session["id"])
                    page.locator("#inputhost .cm-content").click()
                    page.keyboard.type("/chrome:control-chrome")
                    row = page.locator("#mentionpop .row").filter(has_text="chrome:control-chrome")
                    row.wait_for(state="visible")
                    row.click()
                    self.assertEqual(page.evaluate("input.value"), "$chrome:control-chrome ")

    def test_composer_enter_send_preference(self):
        sid = self.new_session("enter send")['id']
        for name, page in self.each():
            with self.subTest(browser=name):
                self.open(page)
                page.evaluate(f"switchTo({json.dumps(sid)})")
                editor = page.locator("#inputhost .cm-content")
                editor.wait_for()
                editor.click()
                page.keyboard.type("first")
                page.keyboard.press("Enter")
                page.keyboard.type("second")
                self.assertEqual(page.evaluate("input.value"), "first\nsecond")
                shortcut = page.locator("#send-shortcut")
                self.assertEqual(shortcut.evaluate("el => getComputedStyle(el).opacity"), "0")
                page.locator("#send").hover()
                self.assertEqual(shortcut.evaluate("el => getComputedStyle(el).opacity"), "1")
                shortcut.click()
                page.locator(".menu .row").filter(has_text="⇧⏎ new line").click()
                self.assertIn("⏎", page.locator("#runhint").inner_text())
                editor.click()
                page.keyboard.press("Shift+Enter")
                page.keyboard.type("third")
                self.assertEqual(page.evaluate("input.value"), "first\nsecond\nthird")
                with page.expect_request(lambda r: r.method == "POST" and f"/api/sessions/{sid}/send" in r.url) as request:
                    page.keyboard.press("Enter")
                self.assertEqual(request.value.post_data_json["text"], "first\nsecond\nthird")
                page.reload()
                page.wait_for_function(READY, timeout=15000)
                self.assertTrue(page.evaluate("enterSends()"))
                shortcut.focus()
                self.assertEqual(shortcut.evaluate("el => getComputedStyle(el).opacity"), "1")
                page.keyboard.press("Enter")
                page.locator(".menu .row").filter(has_text="⌘⏎ to send").click()
                self.assertFalse(page.evaluate("enterSends()"))

    def test_chinese_font_and_code_in_answers(self):
        """Settings → Appearance → Chinese font (corp, Req #56): PingFang SC by default, right after each stack's first
        (Latin) font; a system font's stack (-apple-system) has it first; "Each font's own" leaves the stacks as they
        were; the list offers the built-in Noto Sans SC and the installed Chinese families only. Code in answers
        follows Code size (1 px smaller)."""
        for name, page in self.each():
            self.open(page)
            css = "(v => getComputedStyle(document.documentElement).getPropertyValue(v).trim())"
            try:
                self.assertTrue(page.evaluate(f"{css}('--font')").startswith('"Orbit Sans","PingFang SC","Orbit CJK"'), name)
                self.assertTrue(page.evaluate(f"{css}('--mono')").startswith('"Orbit Mono","PingFang SC"'), name)
                page.evaluate("setPref('cjkFont', 'Songti SC'); setPref('uiFont', 'SF Pro'); 0")
                self.assertTrue(page.evaluate(f"{css}('--font')").startswith('"Songti SC",-apple-system'), name)
                page.evaluate("setPref('cjkFont', ''); 0")
                self.assertEqual(page.evaluate(f"{css}('--font')"), page.evaluate("fontStack('SF Pro')"), name)
                page.evaluate("setPref('uiFont', 'Inter'); setPref('codeSize', 16); 0")
                self.assertEqual(page.evaluate(f"{css}('--font')"), '"Orbit Sans","Orbit CJK",sans-serif', name)
                fs = page.evaluate("""(() => { const d = document.createElement('div'); d.className = 'md';
                  d.innerHTML = '<div class="pre"><pre><code>x</code></pre></div>'; document.body.append(d);
                  const v = getComputedStyle(d.querySelector('pre')).fontSize; d.remove(); return v; })()""")
                self.assertEqual(fs, "15px", name)
                page.evaluate("settingsDialog('appearance'); 0")
                page.wait_for_selector(".settings-modal .fontbtn", timeout=5000)
                btn = page.locator(".settings-modal .set-row", has_text="Chinese font").locator(".fontbtn")
                self.assertIn("Each font's own", btn.inner_text(), name)
                btn.click()
                page.wait_for_function("() => [...document.querySelectorAll('.fontbox:not([hidden]) .fr')].some(r => /Noto Sans SC/.test(r.textContent))", timeout=5000)
                rows = page.evaluate("[...document.querySelectorAll('.fontbox:not([hidden]) .fr[data-i]')].map(r => r.textContent)")
                self.assertTrue(rows[0].startswith("Each font's own") and "Noto Sans SC" in rows[1], rows[:3])
                self.assertFalse([r for r in rows if r.startswith(("Inter", "Helvetica", "Menlo"))], name)
                page.keyboard.press("Escape"); page.evaluate("closeModal && closeModal(); 0")
            finally:
                page.evaluate("const p = readPrefs(); delete p.cjkFont; p.uiFont = 'Inter'; p.codeSize = 14; LS.set('prefs', p); applyPrefs(); 0")

    def test_home_stays_in_front_after_reload(self):
        gid = self.group("Reloaded", color="#2a78d6")
        self.session_in(gid, "a session")
        state = "() => ({file: S.file, group: S.group, home: !!document.querySelector('#xview.home'), pill: document.querySelector('#grouppill').classList.contains('active')})"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)})")
            page.wait_for_timeout(400)
            want = {"file": "orbit:home", "group": gid, "home": True, "pill": True}
            self.assertEqual(page.evaluate(state), want)
            page.reload()
            page.wait_for_function(READY, timeout=15000)
            page.wait_for_timeout(800)  # (the tabs' layout comes from the server after the page: it must not drop it)
            self.assertEqual(page.evaluate(state), want)

    def test_home_statistics(self):
        """A group's home starts with its statistics: this week's numbers and who asked, the days with requests, agent
        time by session; a hover on a day says its count."""
        gid = self.group("Counted home")
        sid = self.session_in(gid, "busy one")
        helper = self.session_in(gid, "helper")
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "count the files"})
        self.assertTrue(self.wait_card(sid, 1, ("completed",)))
        self.req("POST", f"/api/sessions/{sid}/send", {"text": '(from session "helper") and the folders',
                                                       "origin": {"kind": "agent", "from": {"sid": helper, "name": "helper"}}})
        self.assertTrue(self.wait_card(sid, 2, ("completed",)))
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"HS.data.clear(); openHome({json.dumps(gid)})")
            page.wait_for_selector(".kpis .kpi", timeout=10000)
            got = page.evaluate("""() => ({tiles: document.querySelectorAll('.kpis .kpi').length,
                first: document.querySelector('.kpis .kv').textContent, who: !!document.querySelector('.sbar .sseg'),
                days: document.querySelectorAll('svg.heat rect.hc').length, lit: document.querySelectorAll('svg.heat rect.hc:not(.s0)').length,
                titles: [...document.querySelectorAll('.hw header .t')].slice(0, 3).map(e => e.textContent)})""")
            self.assertEqual(got["titles"], ["This week", "Activity", "Agent time"], name)
            self.assertEqual((got["tiles"], got["first"], got["who"]), (5, "2", True), name)
            row = page.evaluate("[document.querySelector('.collab .crow').innerText.replace(/\\s+/g, ' '), document.querySelector('.collab .clink').dataset.hopen]")
            self.assertEqual(row, ["helper → busy one ×1", helper], name)  # (agents working together; a click opens the sender)
            self.assertGreater(got["days"], 70, name)
            self.assertEqual(got["lit"], 1, name)  # (today)
            cell = page.query_selector("svg.heat rect.hc:not(.s0)")
            bb = cell.bounding_box()
            page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
            page.wait_for_timeout(200)
            self.assertIn("2 requests", page.evaluate("document.querySelector('#ctip').textContent"), name)

    def test_windows_each_look_at_their_own_group(self):
        """Several windows (?win=, the app's New Window): the tabs are shared, what a window looks at is its own and
        stays its own after a reload; ?group= starts it there. ⌘1 is the left panel; ⌘2 no longer switches groups."""
        a, b = self.group("Win A"), self.group("Win B")
        self.session_in(a, "in A"), self.session_in(b, "in B")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(a)})")
            page.wait_for_timeout(300)
            other = page.context.new_page()
            other.goto(f"http://127.0.0.1:{self.port}/?win=w7&group={b}")
            other.wait_for_function(READY, timeout=15000)
            other.wait_for_timeout(500)
            self.assertEqual(other.evaluate("[S.group, WIN, location.search]"), [b, "w7", "?win=w7"], name)  # (the address forgets the group)
            self.assertEqual(page.evaluate("S.group"), a, name)
            for p in (page, other):
                p.reload()
                p.wait_for_function(READY, timeout=15000)
                p.wait_for_timeout(500)
            self.assertEqual((page.evaluate("S.group"), other.evaluate("S.group")), (a, b), name)
            with page.context.expect_page() as opened:  # (a browser's new window: a tab of its own)
                page.evaluate("newWindow()")
            nw = opened.value
            nw.wait_for_function(READY, timeout=15000)
            nw.wait_for_timeout(400)
            self.assertEqual(nw.evaluate("S.group"), a, name)
            self.assertTrue(nw.evaluate("WIN.startsWith('w')"), name)
            nw.close(); other.close()
            shown = page.evaluate("S.left.shown")
            page.evaluate("deskKey('M:Digit1')")
            page.wait_for_timeout(200)
            self.assertNotEqual(page.evaluate("S.left.shown"), shown, name)
            page.evaluate("deskKey('M:Digit2')")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("S.group"), a, name)

    def test_ipad_touch(self):
        """On a touch screen (an iPad: Chromium emulating one, its touches sent as a finger's): a long press is the menu,
        held then moved a mouse's press-and-move (a drag), a double tap a double-click; upright, the left panel floats
        over the work and a tap on the scrim puts it away. A Mac (no touch) runs none of it."""
        gid = self.group("Touch")
        self.session_in(gid, "touched one")
        ua = "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
        ctx = self.browsers["chromium"].new_context(viewport={"width": 834, "height": 1194}, is_mobile=True, has_touch=True, user_agent=ua)
        try:
            page = ctx.new_page()
            cdp = ctx.new_cdp_session(page)
            touch = lambda kind, x, y: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})
            self.open(page)
            self.assertEqual(page.evaluate("[location.pathname, document.body.classList.contains('touch'), document.body.classList.contains('tnarrow')]"), ["/", True, True])
            page.evaluate(f"switchGroup({json.dumps(gid)}); S.left.shown = true; S.left.tab = 'sessions'; applyLeft(); renderLeft(); 0")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#left')).position"), "absolute")
            page.evaluate("document.querySelector('#plist .prow.ss.cur').scrollIntoView({ block: 'center' })")  # (its own: earlier tests' groups and sessions above it)
            page.wait_for_timeout(100)
            bb = page.query_selector("#plist .prow.ss.cur").bounding_box()
            x, y = bb["x"] + 60, bb["y"] + bb["height"] / 2
            touch("touchStart", x, y); page.wait_for_timeout(650); touch("touchEnd", x, y); page.wait_for_timeout(300)
            self.assertTrue(page.evaluate("!!document.querySelector('.menu .row')"))  # (a long press: the row's menu)
            page.keyboard.press("Escape")
            page.evaluate("window.__ev = []; for (const t of ['mousedown', 'mousemove', 'mouseup']) addEventListener(t, e => { if (!e.isTrusted) __ev.push(t) }, true)")
            touch("touchStart", x, y); page.wait_for_timeout(650)
            for k in range(1, 5):
                touch("touchMove", x, y + k * 12); page.wait_for_timeout(30)
            touch("touchEnd", x, y + 48); page.wait_for_timeout(400)
            ev = page.evaluate("__ev")
            self.assertEqual((ev.count("mousedown"), ev.count("mouseup")), (1, 1), ev)
            self.assertGreaterEqual(ev.count("mousemove"), 3, ev)
            page.evaluate("S.left.shown = true; applyLeft(); 0"); page.wait_for_timeout(200)
            page.touchscreen.tap(800, 600); page.wait_for_timeout(300)  # (the scrim)
            self.assertFalse(page.evaluate("S.left.shown"))
            page.evaluate("window.__dd = 0; document.querySelector('#tabs').addEventListener('dblclick', () => __dd++)")
            tb = page.query_selector("#tabs .tab").bounding_box()
            tx, ty = tb["x"] + 30, tb["y"] + tb["height"] / 2
            page.touchscreen.tap(tx, ty); page.wait_for_timeout(120); page.touchscreen.tap(tx, ty); page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("__dd"), 1)  # (a double tap: one double-click)
        finally:
            ctx.close()
        for name, page in self.each():  # (a Mac: nothing of it)
            self.open(page)
            self.assertEqual(page.evaluate("[document.body.classList.contains('touch'), !!document.querySelector('#lscrim')]"), [False, False], name)

    def test_tablet_without_keys(self):
        """A tablet with no keyboard reaches what the keys do: the title bar's Open and Commands (every action by name,
        a tap runs it, the last used first), the left panel's filter a text field. A Mac: no buttons; ⌘⇧P opens the same
        Commands."""
        gid = self.group("Tablet")
        sid = self.session_in(gid, "tablet one")
        ua = "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
        ctx = self.browsers["chromium"].new_context(viewport={"width": 1180, "height": 820}, is_mobile=True, has_touch=True, user_agent=ua)
        try:
            ctx.add_init_script("window.ORBIT_EDGE_SWIPE = true")  # (as the installed app: Safari's own edge swipe is Back)
            page = ctx.new_page()
            errs = []; page.on("pageerror", lambda e: errs.append(str(e)))
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(gid)}); S.left.shown = false; applyLeft(); 0"); page.wait_for_timeout(300)
            cdp0 = ctx.new_cdp_session(page)
            for k, xx in enumerate((4, 40, 90, 140)):  # a swipe in from the left edge: the left panel
                cdp0.send("Input.dispatchTouchEvent", {"type": "touchStart" if k == 0 else "touchMove", "touchPoints": [{"x": xx, "y": 400}]}); page.wait_for_timeout(30)
            cdp0.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); page.wait_for_timeout(200)
            self.assertTrue(page.evaluate("S.left.shown"))
            page.evaluate("S.left.shown = false; applyLeft(); 0")
            self.assertTrue(page.is_visible("#tbcmds") and page.is_visible("#tbopen"))
            page.tap("#tbcmds"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("modal && modal.kind"), "palette")
            self.assertEqual(page.evaluate("document.querySelector('.dialog input').getAttribute('inputmode')"), "none")  # (no keyboard yet)
            n = page.evaluate("document.querySelectorAll('.palette .cr').length")
            self.assertGreater(n, 40)
            labels = page.evaluate("[...document.querySelectorAll('.palette .cn')].map(x => x.textContent)")
            for want in ("Open", "Quick ask", "Reopen the last closed tab", "Back (visited tabs)", "Find", "Close every panel beside the main one"):
                self.assertIn(want, labels)
            page.fill(".dialog input", "left panel"); page.wait_for_timeout(150)
            self.assertEqual(page.evaluate("document.querySelector('.palette .cn').textContent"), "Left panel")
            shown = page.evaluate("S.left.shown")
            page.tap(".palette .cr"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("[!!modal, S.left.shown]"), [False, not shown])
            page.tap("#tbcmds"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("document.querySelector('.palette h4').textContent"), "Recent")
            self.assertEqual(page.evaluate("document.querySelector('.palette .cn').textContent"), "Left panel")
            page.evaluate("closeModal()")
            page.tap("#tbopen"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("modal && modal.kind"), "finder")
            page.evaluate("closeModal(); S.left.shown = true; S.left.tab = 'sessions'; applyLeft(); renderLeft(); 0"); page.wait_for_timeout(200)
            self.assertTrue(page.evaluate("!!document.querySelector('#pfbox input#pfin')"))
            page.fill("#pfin", "tablet"); page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("S.filter"), "tablet")
            self.assertTrue(page.evaluate("[...document.querySelectorAll('#plist .prow.ss')].some(r => r.textContent.includes('tablet one'))"))
            page.fill("#pfin", "zzzqqq"); page.wait_for_timeout(200)
            self.assertIn("Nothing matches", page.inner_text("#plist"))
            page.fill("#pfin", ""); page.evaluate("S.left.shown = false; applyLeft(); 0")
            # An answer's ⋯: its menu (quote, the journal, pin); the composer's ↑ history while the input is empty
            self.req("POST", f"/api/sessions/{sid}/send", {"text": "hello"}); self.wait_card(sid, 1, ("completed",))
            page.wait_for_timeout(500)
            self.assertTrue(page.is_visible("#histbtn"))
            page.tap(".ans .amenu"); page.wait_for_timeout(200)
            rows = page.evaluate("[...document.querySelectorAll('.menu .row')].map(r => r.textContent)")
            self.assertTrue(any(r.startswith("Quote into the input") for r in rows) and any(r.startswith("Add to") for r in rows), rows)
            page.evaluate("[...document.querySelectorAll('.menu .row')].find(r => r.textContent.startsWith('Quote into')).click()"); page.wait_for_timeout(300)
            self.assertIn("> tablet one #1", page.evaluate("input.value"))
            self.assertFalse(page.is_visible("#histbtn"))
            page.evaluate("input.value = ''; updateSend(); 0")
            # A selection in an answer: a bar under it (Quote, Quote to…, Journal, Copy)
            page.evaluate("""(() => { const md = document.querySelector('.ans .md'), r = document.createRange(); r.selectNodeContents(md);
              const s = getSelection(); s.removeAllRanges(); s.addRange(r); document.dispatchEvent(new Event('selectionchange')); })()""")
            page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#selbar.show button')].map(b => b.textContent)"), ["Quote", "Quote to…", "Journal", "Copy"])  # (no Ask: Experimental, off)
            self.assertFalse(page.evaluate("document.querySelector('#quotebtn').classList.contains('show')"))
            page.tap("#selbar [data-sb=quote]"); page.wait_for_timeout(300)
            self.assertIn("answer: hello", page.evaluate("input.value"))
            # A long press on Send: Send, Send to another session (⌘⏎ ⌘⌥⏎ without keys)
            cdp = ctx.new_cdp_session(page)
            bb = page.query_selector("#send").bounding_box(); x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]}); page.wait_for_timeout(650)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); page.wait_for_timeout(300)
            rows = page.evaluate("[...document.querySelectorAll('.menu .row')].map(r => r.textContent)")
            self.assertTrue(rows and rows[0].startswith("Send") and any(r.startswith("Send to another session") for r in rows), rows)
            page.evaluate("closeModal(); input.value = ''; updateSend(); 0")
            # The shell's keys and the editor's: there on a touch screen
            self.assertEqual(page.evaluate("[getComputedStyle(document.querySelector('#shkeys')).display !== 'none', document.querySelectorAll('#shkeys button').length]"), [True, 10])
            f = os.path.join(self.work, "tablet.py"); Path(f).write_text("x = 1\n")
            page.evaluate(f"openFile({json.dumps(f)}, {{ pinned: true }})"); page.wait_for_selector("#fhead .ttools [data-ek=indent]", timeout=5000)
            self.assertTrue(page.is_visible("#fhead .ttools [data-ek=undo]"))
            page.evaluate(f"EDITORS.get({json.dumps(f)}).ed.focus()")
            page.tap("#fhead [data-ek=indent]"); page.wait_for_timeout(200)
            doc = page.evaluate(f"EDITORS.get({json.dumps(f)}).ed.getDoc()")
            self.assertNotEqual(doc, "x = 1\n")
            page.tap("#fhead [data-ek=undo]"); page.wait_for_timeout(200)
            self.assertEqual(page.evaluate(f"EDITORS.get({json.dumps(f)}).ed.getDoc()"), "x = 1\n")
            self.assertEqual(errs, [])
        finally:
            ctx.close()
        for name, page in self.each():  # (a Mac: no buttons, the filter drawn; ⌘⇧P the same Commands)
            self.open(page)
            self.assertEqual(page.evaluate("[getComputedStyle(document.querySelector('#tbtools')).display, !!document.querySelector('#pfin')]"), ["none", False], name)
            page.evaluate("focusMain()")
            page.keyboard.press("Meta+Shift+KeyP"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("[modal && modal.kind, document.activeElement.getAttribute('inputmode')]"), ["palette", None], name)
            page.keyboard.type("reopen"); page.wait_for_timeout(150)
            self.assertEqual(page.evaluate("document.querySelector('.palette .cr.sel .cn').textContent"), "Reopen the last closed tab", name)
            page.keyboard.press("Escape")
            self.assertEqual(page.evaluate("[document.body.classList.contains('tch'), getComputedStyle(document.querySelector('#shkeys')).display, getComputedStyle(document.querySelector('#histbtn')).display]"), [False, "none", "none"], name)

    def test_site_beside_keeps_orbit_keys(self):
        """A site in a side tab (another origin: its keys never reach Orbit's page) with framekeys.js in it, as the Mac
        app puts it in every frame: ⌃N ⌃P ⌃V ⌥⇧. scroll it as everywhere in Orbit (the page, or its own scrolling box),
        not in its text field; ⌘⇧O takes the keyboard back to the main panel."""
        import http.server, socketserver, threading
        site = Path(self.work, "site"); site.mkdir(exist_ok=True)
        rows = "".join(f"<p>row {i}</p>" for i in range(300))
        (site / "page.html").write_text(f"<!doctype html><body><input id=q>{rows}</body>")
        (site / "inner.html").write_text("<!doctype html><body style='margin:0;overflow:hidden'><div id=box style='height:100vh;overflow:auto'>" + rows + "</div></body>")
        h = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(site), **k)
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        srv = socketserver.TCPServer(("127.0.0.1", 0), h); threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://localhost:{srv.server_address[1]}"  # (localhost: another origin than Orbit's 127.0.0.1)
        keys = (Path(__file__).parent.parent / "web" / "src" / "framekeys.js").read_text()
        gid = self.group("Beside"); self.session_in(gid, "with a site")
        try:
            for name, page in self.each():
                page.context.add_init_script(keys)
                self.open(page)
                page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(300)
                for path, where in (("page.html", "document.scrollingElement.scrollTop"), ("inner.html", "document.getElementById('box').scrollTop")):
                    page.evaluate(f"openSide({{ kind: 'web', url: {json.dumps(base + '/' + path)}, title: 'site' }})")
                    fr = None
                    for _ in range(50):
                        fr = next((f for f in page.frames if f.url.endswith(path)), None)
                        if fr and fr.evaluate("document.readyState") == "complete": break
                        page.wait_for_timeout(100)
                    page.wait_for_timeout(300)
                    fr.evaluate("document.body.click(); window.focus()")
                    page.evaluate("focusSide()"); page.wait_for_timeout(200)
                    page.keyboard.press("Control+KeyN"); page.keyboard.press("Control+KeyN"); page.wait_for_timeout(150)
                    self.assertEqual(fr.evaluate(where), 80, (name, path))
                    page.keyboard.press("Control+KeyV"); page.wait_for_timeout(150)
                    self.assertGreater(fr.evaluate(where), 200, (name, path))
                    page.keyboard.press("Alt+Shift+Comma"); page.wait_for_timeout(150)
                    self.assertEqual(fr.evaluate(where), 0, (name, path))
                    if path == "page.html":  # (in its text field ⌃N is the field's)
                        fr.focus("#q"); page.keyboard.press("Control+KeyN"); page.wait_for_timeout(150)
                        self.assertEqual(fr.evaluate(where), 0, name)
                    self.assertTrue(page.evaluate("sideFocused()"), (name, path))
                    page.keyboard.press("Meta+Shift+KeyO"); page.wait_for_timeout(300)
                    self.assertFalse(page.evaluate("sideFocused()"), (name, path))
                    page.evaluate("closeSide()")
        finally:
            srv.shutdown(); srv.server_close()

    def test_find_in_a_site_beside(self):
        """⌘F in a site beside (another origin; framekeys.js in it, as the app and the server put it): a find bar of its
        own at its top right, every match marked, ⏎ / ⇧⏎ / ⌘G move through them, Esc closes. A page that takes ⌘F itself
        keeps it."""
        import http.server, socketserver, threading
        site = Path(self.work, "findsite"); site.mkdir(exist_ok=True)
        rows = "".join(f"<p>row {i} gene</p>" for i in range(200))
        (site / "page.html").write_text(f"<!doctype html><body>{rows}</body>")
        (site / "own.html").write_text("<!doctype html><body><p>gene</p><script>addEventListener('keydown', e => { if (e.metaKey && e.code === 'KeyF') { e.preventDefault(); window.ownFind = 1; } })</script></body>")
        h = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(site), **k)
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        srv = socketserver.TCPServer(("127.0.0.1", 0), h); threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://localhost:{srv.server_address[1]}"
        keys = (Path(__file__).parent.parent / "web" / "src" / "framekeys.js").read_text()
        gid = self.group("Find beside"); self.session_in(gid, "with a site to search")
        try:
            for name, page in self.each():
                page.context.add_init_script(keys)
                self.open(page)
                page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(300)
                for path in ("page.html", "own.html"):
                    page.evaluate(f"openSide({{ kind: 'web', url: {json.dumps(base + '/' + path)}, title: 'site' }})")
                    fr = None
                    for _ in range(50):
                        fr = next((f for f in page.frames if f.url.endswith(path)), None)
                        if fr and fr.evaluate("document.readyState") == "complete": break
                        page.wait_for_timeout(100)
                    page.wait_for_timeout(300)
                    fr.evaluate("document.body.click(); window.focus()")
                    page.evaluate("focusSide()"); page.wait_for_timeout(200)
                    page.keyboard.press("Meta+KeyF"); page.wait_for_timeout(200)
                    if path == "own.html":
                        self.assertEqual(fr.evaluate("[window.ownFind, document.querySelector('orbit-find')]"), [1, None], name)
                        page.evaluate("closeSide()"); continue
                    self.assertTrue(fr.evaluate("!!document.querySelector('orbit-find') && !document.querySelector('orbit-find').hidden"), name)
                    page.keyboard.type("row 1"); page.wait_for_timeout(200)  # (row 1, row 10–19, row 100–199: 111)
                    count = "CSS.highlights.get('orbit-find') ? CSS.highlights.get('orbit-find').size : -1"
                    if fr.evaluate("!!(window.CSS && CSS.highlights)"):
                        self.assertEqual(fr.evaluate(count), 111, name)
                    top0 = fr.evaluate("document.scrollingElement.scrollTop")
                    for _ in range(30): page.keyboard.press("Enter")
                    page.wait_for_timeout(200)
                    self.assertGreater(fr.evaluate("document.scrollingElement.scrollTop"), top0, name)  # (it went down the page)
                    page.keyboard.press("Escape"); page.wait_for_timeout(150)
                    self.assertTrue(fr.evaluate("document.querySelector('orbit-find').hidden"), name)
                    if fr.evaluate("!!(window.CSS && CSS.highlights)"):
                        self.assertFalse(fr.evaluate("CSS.highlights.has('orbit-find')"), name)
                    page.evaluate("closeSide()")
        finally:
            srv.shutdown(); srv.server_close()

    def test_open_types_a_url_or_a_path(self):
        """⌘P with a web address or a path: opened as a tab (a site: a main tab of its own, kept with the group's tabs) or
        beside (⌘⌃P: beside first); a folder shows in the Files panel; a site beside can become a main tab."""
        gid = self.group("Typed")
        self.session_in(gid, "typed one")
        sub = Path(self.work, "typed"); sub.mkdir(exist_ok=True)
        f = sub / "t.py"; f.write_text("a = 1\nb = 2\n")
        rows = lambda page: page.evaluate("[...document.querySelectorAll('.finder .frow .fl')].map(x => x.textContent)")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(300)
            page.evaluate("focusMain()"); page.keyboard.press("Meta+KeyP"); page.wait_for_timeout(300)
            self.assertIn("URL or path", page.get_attribute(".finder .fq", "placeholder"), name)  # (said where it is typed)
            page.fill(".finder .fq", "ml-docker:8765/#/home"); page.wait_for_timeout(200)
            self.assertEqual(rows(page)[:3], ["Open as a tab", "Open beside", "Open in the browser"], name)
            page.keyboard.press("Enter"); page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("[S.file, !document.querySelector('#webtab').hidden, document.querySelector('#webframes iframe').getAttribute('src')]"),
                             ["web:http://ml-docker:8765/#/home", True, "http://ml-docker:8765/#/home"], name)
            self.assertIn("ml-docker:8765", page.inner_text("#tabs"))
            self.assertEqual(page.input_value("#webbar .sw-url"), "http://ml-docker:8765/#/home", name)  # (its address, editable)
            page.evaluate("closeFile(S.file)"); page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("[S.file, document.querySelectorAll('#webframes iframe').length]"), [None, 0], name)
            # ⌘⌃P: beside first
            page.evaluate("focusMain()"); page.keyboard.press("Meta+Control+KeyP"); page.wait_for_timeout(300)
            page.fill(".finder .fq", "https://example.com/x"); page.wait_for_timeout(200)
            self.assertEqual(rows(page)[:2], ["Open beside", "Open as a tab"], name)
            page.keyboard.press("Escape")
            # a path: a file as a tab (at its line), a folder in the Files panel
            page.evaluate("focusMain()"); page.keyboard.press("Meta+KeyP"); page.wait_for_timeout(300)
            page.fill(".finder .fq", f"{f}:2"); page.wait_for_timeout(200)
            self.assertEqual(rows(page)[:2], ["Open as a tab", "Open beside"], name)
            page.keyboard.press("Enter"); page.wait_for_timeout(800)
            self.assertIn(page.evaluate("S.file"), (str(f), os.path.realpath(f)), name)
            page.evaluate("closeFile(S.file)"); page.wait_for_timeout(200)
            page.evaluate("focusMain()"); page.keyboard.press("Meta+KeyP"); page.wait_for_timeout(300)  # a file:// URL: its path
            page.fill(".finder .fq", "file://" + quote(str(f))); page.wait_for_timeout(200)
            self.assertEqual(rows(page)[:2], ["Open as a tab", "Open beside"], name)
            page.keyboard.press("Enter"); page.wait_for_timeout(800)
            self.assertIn(page.evaluate("S.file"), (str(f), os.path.realpath(f)), name)
            page.evaluate("closeFile(S.file)"); page.wait_for_timeout(200)
            page.click("#addtab", button="right"); page.wait_for_timeout(200)  # + 's menu: a new session, or open one
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.menu .row')].map(r => r.innerText.split('\\n')[0])"), ["New session", "Open a URL or path…"], name)
            page.keyboard.press("Escape")
            page.evaluate("focusMain()"); page.keyboard.press("Meta+KeyP"); page.wait_for_timeout(300)
            page.fill(".finder .fq", str(sub) + "/"); page.wait_for_timeout(200)
            page.keyboard.press("Enter"); page.wait_for_timeout(600)
            self.assertEqual(page.evaluate("[S.left.shown, S.left.tab]"), [True, "files"], name)
            self.assertIn("t.py", page.inner_text("#plist"))
            page.evaluate("S.left.shown = false; applyLeft(); 0")
            # a site beside → a main tab (its menu)
            page.evaluate("openSide({ kind: 'web', url: 'https://example.com/y', title: 'ex' })"); page.wait_for_timeout(300)
            page.evaluate("sideTabMenu(sideEntry().i, { anchor: document.querySelector('#sidetabs .stab.active') })"); page.wait_for_timeout(200)
            page.evaluate("[...document.querySelectorAll('.menu .row')].find(r => r.textContent.startsWith('Open as a main tab')).click()"); page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("[S.file, !!S.side]"), ["web:https://example.com/y", False], name)
            page.evaluate("closeFile(S.file)"); page.wait_for_timeout(800)  # (the group's tabs are the server's: gone before the next browser)

    def test_back_goes_across_groups(self):
        a, b = self.group("Hist A"), self.group("Hist B")
        sa, sb = self.session_in(a, "in A"), self.session_in(b, "in B")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(a)})")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("[S.group, S.current]"), [a, sa])
            page.evaluate(f"switchGroup({json.dumps(b)})")
            page.wait_for_timeout(300)
            page.evaluate(f"openHome({json.dumps(b)})")
            page.wait_for_timeout(300)
            page.evaluate("focusMain()")
            page.keyboard.press("Meta+Minus")  # (B's home → B's session)
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("[S.group, S.file, S.current]"), [b, None, sb])
            page.keyboard.press("Meta+Minus")  # (→ back into A)
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("[S.group, S.current]"), [a, sa])
            page.keyboard.press("Meta+Equal")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("S.group"), b)

    def test_icon_picker_searches_and_enter_picks(self):
        gid = self.group("Icons")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)})")
            page.wait_for_timeout(400)
            page.click("#xbody [data-hact=style]")
            page.wait_for_selector(".ej", timeout=10000)
            self.assertGreater(page.evaluate("document.querySelectorAll('.ej').length"), 1000)
            self.assertIn("Suggested", page.evaluate("[...document.querySelectorAll('.ej-chip')].map(x => x.textContent).join(' ')"))
            for q, first in (("火箭", "🚀"), ("rocket", "🚀"), ("股票", "💹")):
                page.fill(".ej-q", q)
                page.wait_for_timeout(250)
                self.assertEqual(page.evaluate("document.querySelector('.ej').textContent"), first, q)
            page.fill(".ej-q", "猫")
            page.wait_for_timeout(250)
            self.assertNotIn("🔥", page.evaluate("[...document.querySelectorAll('.ej')].map(x => x.textContent).join('')"))
            page.fill(".ej-q", "火箭")
            page.wait_for_timeout(250)
            page.press(".ej-q", "Enter")  # (the first match, the dialog still open)
            page.wait_for_timeout(200)
            self.assertTrue(page.is_visible(".dialog"))
            self.assertEqual(page.inner_text(".ej-cur"), "🚀")
            page.click(".dialog [data-ok]")
            page.wait_for_timeout(600)
            self.assertEqual(self.groups()[gid].get("icon"), "🚀")
            self.req("POST", f"/api/groups/{gid}/style", {"icon": ""})

    def test_widget_drag_by_its_head_selects_no_text(self):
        gid = self.group("Dragged")
        self.session_in(gid, "a session")
        start = [{"id": "sessions", "kind": "sessions", "span": 3}, {"id": "activity", "kind": "activity", "span": 3},
                 {"id": "pins", "kind": "pins", "span": 6}]
        for name, page in self.each():
            self.req("POST", f"/api/groups/{gid}/home", {"widgets": start})
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)})")
            page.wait_for_timeout(500)
            head = page.locator('#xbody .hw[data-w="sessions"] > header').bounding_box()
            other = page.locator('#xbody .hw[data-w="activity"]').bounding_box()
            x, y = head["x"] + 40, head["y"] + head["height"] / 2
            page.mouse.move(x, y)
            page.mouse.down()
            to = other["x"] + other["width"] * 0.8
            for i in range(1, 21):  # (through the text of the cards on the way, ending on the head's line)
                page.mouse.move(x + (to - x) * i / 20, y + (0 if i == 20 else (i % 3) * 20))
                page.wait_for_timeout(15)
            self.assertEqual(page.evaluate("String(getSelection())"), "", "text got selected while dragging")
            page.mouse.up()
            page.wait_for_timeout(600)
            order = [w["id"] for w in self.groups()[gid]["home"]["widgets"]]
            self.assertEqual(order, ["activity", "sessions", "pins"], name)

    def test_a_card_gets_its_own_look(self):
        gid = self.group("Looks")
        self.session_in(gid, "a session")
        start = [{"id": "sessions", "kind": "sessions", "span": 3}, {"id": "pins", "kind": "pins", "span": 3, "icon": "📌", "color": "#1baf7a"}]
        for name, page in self.each():
            self.req("POST", f"/api/groups/{gid}/home", {"widgets": start})
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)})")
            page.wait_for_timeout(500)
            pins = '#xbody .hw[data-w="pins"]'
            self.assertIn("wtint", page.get_attribute(pins, "class"))
            self.assertEqual(page.inner_text(f"{pins} header .gicon"), "📌")
            page.click('#xbody .hw[data-w="sessions"] [data-wmenu]')
            page.click("text=Icon and background…")
            page.wait_for_selector(".ej", timeout=10000)
            page.fill(".ej-q", "火箭")
            page.wait_for_timeout(250)
            page.press(".ej-q", "Enter")
            page.click('.dialog .lk-c[data-c="#eb6834"]')
            page.click(".dialog [data-ok]")
            page.wait_for_timeout(700)
            w = next(x for x in self.groups()[gid]["home"]["widgets"] if x["id"] == "sessions")
            self.assertEqual((w.get("icon"), w.get("color")), ("🚀", "#eb6834"), name)
            self.assertEqual(page.inner_text('#xbody .hw[data-w="sessions"] header .gicon'), "🚀")

    def test_a_card_resizes_with_the_mouse(self):
        gid = self.group("Resized")
        self.session_in(gid, "a session")
        start = [{"id": "sessions", "kind": "sessions", "span": 3}, {"id": "pins", "kind": "pins", "span": 3}]
        card = '#xbody .hw[data-w="sessions"]'
        widget = lambda: next(x for x in self.groups()[gid]["home"]["widgets"] if x["id"] == "sessions")
        for name, page in self.each():
            self.req("POST", f"/api/groups/{gid}/home", {"widgets": start})
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)})")
            page.wait_for_timeout(500)
            b = page.locator(card).bounding_box()
            x, y = b["x"] + b["width"] - 1, b["y"] + b["height"] / 2  # (its right edge, to the row's end)
            page.mouse.move(x, y)
            page.mouse.down()
            for i in range(1, 16):
                page.mouse.move(x + 560 * i / 15, y + (i % 3) * 5)
                page.wait_for_timeout(10)
            self.assertEqual(page.evaluate(f"document.querySelector('{card}').dataset.size"), "The whole row")
            self.assertEqual(page.evaluate("String(getSelection())"), "")
            page.mouse.up()
            page.wait_for_timeout(600)
            self.assertEqual(widget()["span"], 6, name)
            b = page.locator(card).bounding_box()
            x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] - 1  # (its bottom edge, down 150px)
            h0 = page.evaluate(f"document.querySelector('{card} .wb').offsetHeight")
            page.mouse.move(x, y)
            page.mouse.down()
            for i in range(1, 11):
                page.mouse.move(x, y + 150 * i / 10)
                page.wait_for_timeout(10)
            page.mouse.up()
            page.wait_for_timeout(600)
            self.assertAlmostEqual(widget()["h"], h0 + 150, delta=3)
            page.dblclick(f"{card} .hrz.y")  # (its natural height again)
            page.wait_for_timeout(600)
            self.assertNotIn("h", widget())

    def test_quote_from_a_file_goes_to_the_session_beside(self):
        gid = self.group("Quoting")
        main, beside = self.session_in(gid, "Main one"), self.session_in(gid, "Beside one")
        f = os.path.join(self.work, "quoted.md")
        Path(f).write_text("line one\nline two\nline three\n")
        side_input = "(() => { const fr = sideFrame(); return fr ? fr.contentWindow.eval('typeof input === \\'undefined\\' ? null : input.value') : null; })()"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(gid)}); openFile({json.dumps(f)}, {{pinned: true}})")
            page.wait_for_timeout(1000)
            page.evaluate("closeAllSides()")  # (the tabs' layout is shared: the other browser's side tabs are here too)
            page.evaluate(f"openSide({{kind: 'session', sid: {json.dumps(beside)}}}, {{focus: false}})")
            page.wait_for_timeout(2500)
            page.evaluate(f"(() => {{ const v = EDITORS.get({json.dumps(f)}).ed.view; v.focus(); v.dispatch({{selection: {{anchor: 9, head: 17}}}}); }})()")
            page.wait_for_timeout(400)
            page.dispatch_event("#quotebtn", "mousedown")  # (the Quote button at the selection)
            page.wait_for_timeout(1000)
            self.assertEqual(page.evaluate(side_input), "> quoted.md:2\n> line two\n\n".replace("quoted.md", page.evaluate(f"agentPath({json.dumps(f)})")), name)
            self.assertTrue(page.evaluate("sideFocused()"))
            self.assertEqual(page.evaluate(f"S.drafts[{json.dumps(main)}] || ''"), "")  # (not the main session's)
            page.evaluate(f"(() => {{ const v = EDITORS.get({json.dumps(f)}).ed.view; v.focus(); v.dispatch({{selection: {{anchor: 0, head: 8}}}}); }})()")
            page.wait_for_timeout(300)
            page.keyboard.press("Meta+KeyL")  # (⌘L: the same, from the keyboard)
            page.wait_for_timeout(1000)
            self.assertTrue(page.evaluate(side_input).endswith("> quoted.md:1\n> line one\n\n".replace("quoted.md", page.evaluate(f"agentPath({json.dumps(f)})"))), name)
            page.evaluate("closeAllSides()")  # none beside: a menu; the chosen one opens beside with the quote
            page.wait_for_timeout(400)
            page.evaluate("quoteBeside({text: 'line three', ref: 'quoted.md:3', at: () => null, file: true})")
            page.wait_for_timeout(300)
            page.click(".menu >> text=Main one")
            page.wait_for_timeout(3000)
            self.assertEqual(page.evaluate("S.side && S.side.sid"), main)
            self.assertEqual(page.evaluate(side_input), "> quoted.md:3\n> line three\n\n", name)

    def test_lightbox_zooms_pans_and_closes(self):
        pic = os.path.join(self.tmp.name, "wide.png")
        png(pic, 1600, 400)  # (wide: zoomed in a little, dark above and below it)
        state = "[+LB.s.toFixed(3), +LB.fit.toFixed(3), lbOn()]"
        wheel = "LB.el.dispatchEvent(new WheelEvent('wheel', {deltaX: %s, deltaY: %s, ctrlKey: %s, clientX: 400, clientY: 300, bubbles: true, cancelable: true}))"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openLightbox(rawUrl({json.dumps(pic)}))")
            page.wait_for_timeout(500)
            s, fit, on = page.evaluate(state)
            self.assertEqual((s, on), (fit, True))
            page.evaluate(wheel % (0, -100, "true"))  # (a pinch: ctrl + wheel)
            s2 = page.evaluate("LB.s")
            self.assertGreater(s2, fit * 2)
            x0 = page.evaluate("LB.x")
            page.evaluate(wheel % (50, 0, "false"))  # (two fingers: a pan)
            self.assertLess(page.evaluate("LB.x"), x0)
            # WebKit's pinch: gesture events, and the ctrl + wheel twins ignored meanwhile (once, not twice)
            ratio = page.evaluate("""(() => { const ev = n => { const e = new Event(n, {bubbles: true, cancelable: true});
                Object.defineProperty(e, 'scale', {value: 1.5}); Object.defineProperty(e, 'clientX', {value: 300}); Object.defineProperty(e, 'clientY', {value: 200}); return e; };
                const s0 = LB.s; LB.el.dispatchEvent(ev('gesturestart')); LB.el.dispatchEvent(ev('gesturechange'));
                LB.el.dispatchEvent(new WheelEvent('wheel', {deltaY: -100, ctrlKey: true, clientX: 300, clientY: 200, bubbles: true, cancelable: true}));
                LB.el.dispatchEvent(ev('gestureend')); return +(LB.s / s0).toFixed(3); })()""")
            self.assertEqual(ratio, 1.5)
            page.mouse.click(640, 430)  # (on the zoomed picture: it stays)
            page.wait_for_timeout(400)
            self.assertTrue(page.evaluate("lbOn()"))
            page.keyboard.press("Digit0")
            self.assertEqual(page.evaluate(state)[:2], [fit, fit])
            page.keyboard.press("Equal")
            self.assertGreater(page.evaluate("LB.s"), fit)
            page.keyboard.press("Digit0")
            page.mouse.dblclick(640, 430)  # (fit ↔ 2.5×)
            page.wait_for_timeout(400)
            self.assertAlmostEqual(page.evaluate("LB.s"), fit * 2.5, places=2)
            page.keyboard.press("Minus")
            page.keyboard.press("Minus")
            page.keyboard.press("Minus")
            page.wait_for_timeout(100)
            page.mouse.click(3, 3)  # (the dark area: closes, zoomed or not)
            page.wait_for_timeout(500)
            self.assertFalse(page.evaluate("lbOn()"), name)
            page.evaluate(f"openLightbox(rawUrl({json.dumps(pic)}))")
            page.wait_for_timeout(300)
            page.keyboard.press("Escape")
            self.assertFalse(page.evaluate("lbOn()"))

    def test_lightbox_pinches_and_pans_on_a_touch_screen(self):
        """A tablet (the full page on a touch screen): two fingers pinch the picture around their middle, one finger pans
        it zoomed, a double tap goes back to fitted, a tap on the dark area closes; the page does not zoom or scroll."""
        pic = os.path.join(self.tmp.name, "tall.png")
        png(pic, 1200, 900)
        ua = "Mozilla/5.0 (Linux; Android 16; SM-X520) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 OrbitAndroid/1"
        ctx = self.browsers["chromium"].new_context(viewport={"width": 1180, "height": 820}, is_mobile=True, has_touch=True, user_agent=ua)
        page = ctx.new_page()
        try:
            self.open(page)
            cdp = page.context.new_cdp_session(page)
            touch = lambda kind, pts: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(pts)]})
            page.evaluate(f"openLightbox(rawUrl({json.dumps(pic)}))"); page.wait_for_timeout(500)
            fit = page.evaluate("LB.fit")
            # pinch out, 100 → 300 px apart around (590, 410): about 3× fitted, that point of the picture kept under it
            before = page.evaluate("[(590 - LB.x) / LB.s, (410 - LB.y) / LB.s]")
            touch("touchStart", [(540, 410), (640, 410)])
            for d in range(60, 160, 20):
                touch("touchMove", [(590 - d, 410), (590 + d, 410)]); page.wait_for_timeout(30)
            touch("touchMove", [(440, 410), (740, 410)]); page.wait_for_timeout(50)
            touch("touchEnd", []); page.wait_for_timeout(100)
            s = page.evaluate("LB.s")
            self.assertAlmostEqual(s / fit, 3, delta=0.15)
            after = page.evaluate("[(590 - LB.x) / LB.s, (410 - LB.y) / LB.s]")
            self.assertLess(abs(after[0] - before[0]) + abs(after[1] - before[1]), 6, (before, after))  # (around the fingers)
            self.assertEqual(page.evaluate("[visualViewport.scale, scrollY]"), [1, 0])  # (the page did not zoom or scroll)
            # one finger pans it
            x0 = page.evaluate("LB.x")
            touch("touchStart", [(600, 400)])
            for x in range(580, 480, -20):
                touch("touchMove", [(x, 400)]); page.wait_for_timeout(20)
            touch("touchEnd", []); page.wait_for_timeout(100)
            self.assertAlmostEqual(page.evaluate("LB.x") - x0, -100, delta=2)  # (600 → 500)
            # a double tap: fitted again; a tap on the dark area: closed
            for _ in range(2):
                touch("touchStart", [(590, 410)]); touch("touchEnd", []); page.wait_for_timeout(80)
            page.wait_for_timeout(150)
            self.assertEqual(page.evaluate("[+(LB.s / LB.fit).toFixed(3), lbOn()]"), [1, True])
            touch("touchStart", [(30, 30)]); touch("touchEnd", []); page.wait_for_timeout(500)
            self.assertFalse(page.evaluate("lbOn()"))
        finally:
            ctx.close()

    def test_a_picture_window_open_in_the_app_shows_in_the_lightbox(self):
        pic = os.path.join(self.tmp.name, "small.png")
        png(pic, 200, 100)
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1280, "height": 860})
            ctx.add_init_script("window.__ORBIT_APP__ = true;")  # (as in the Mac app's WebView, where window.open does nothing)
            page = ctx.new_page()
            try:
                self.open(page)
                page.evaluate(f"window.open(rawUrl({json.dumps(pic)}))")
                page.wait_for_timeout(400)
                self.assertTrue(page.evaluate("lbOn()"), name)
                self.assertIn("small.png", page.evaluate("LB.img.src"))
            finally:
                ctx.close()

    def test_a_file_tab_moves_to_another_group(self):
        a, b = self.group("Tabs A"), self.group("Tabs B")
        self.session_in(a, "in A")
        self.session_in(b, "in B")
        f = os.path.join(self.work, "moved.txt")
        Path(f).write_text("hello\n")
        tabs = lambda page, g: page.evaluate(f"(S.ftabs[{json.dumps(g)}] || []).map(t => t.path)")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(a)}); openFile({json.dumps(f)}, {{pinned: true}})")
            page.wait_for_timeout(800)
            page.evaluate(f"moveFileTab({json.dumps(f)}, {json.dumps(a)}, {json.dumps(b)})")  # (its menu's Move to)
            page.wait_for_timeout(300)
            self.assertEqual((tabs(page, a), tabs(page, b)), ([], [f]), name)
            self.assertNotEqual(page.evaluate("S.file"), f)  # (it left the group in front)
            # by a drag in the Groups panel: its row under the other group's head
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); focusPanel()")
            page.wait_for_timeout(300)
            row = page.locator(f"#plist .prow[data-k={json.dumps('f:' + b + ':' + f)}]")
            head = page.locator(f"#plist .prow[data-k={json.dumps('g:' + a)}]")
            rb, hb = row.bounding_box(), head.bounding_box()
            page.mouse.move(rb["x"] + 60, rb["y"] + rb["height"] / 2)
            page.mouse.down()
            ty = hb["y"] + hb["height"] * 0.9
            for i in range(1, 16):
                page.mouse.move(rb["x"] + 60, rb["y"] + rb["height"] / 2 + (ty - rb["y"] - rb["height"] / 2) * i / 15)
                page.wait_for_timeout(15)
            page.mouse.up()
            page.wait_for_timeout(600)
            self.assertEqual((tabs(page, a), tabs(page, b)), ([f], []), name)
            page.evaluate(f"closeGroupTab({{gid: {json.dumps(a)}, path: {json.dumps(f)}}})")  # (the next browser starts as this one did)

    def test_open_finds_notes_by_title_and_text(self):
        code, n = self.req("POST", "/api/notes/create", {"name": "Projects/Quarterly plan"})
        self.assertEqual(code, 200, n)
        self.req("POST", "/api/file", {"path": n["path"], "text": "# Quarterly plan\n\nShip the zebra migration first.\n", "force": True})
        for name, page in self.each():
            self.open(page)
            page.evaluate("openFinder('Notes')")
            page.wait_for_selector(".finder .ptab.cur")
            self.assertEqual(page.inner_text(".finder .ptab.cur"), "Notes")
            page.fill(".finder .fq", "quarterly")
            page.wait_for_timeout(300)
            self.assertIn("Quarterly plan", page.inner_text(".finder .flist .frow"), name)
            page.fill(".finder .fq", "zebra")  # (in its text only: the server's search)
            page.wait_for_timeout(900)
            self.assertIn("Search in Notes", page.inner_text(".finder .flist"))
            self.assertIn("zebra", page.inner_text(".finder .flist").lower())
            page.press(".finder .fq", "Escape")
            page.evaluate("BINDINGS.get('MS:KeyF')()")
            page.wait_for_selector(".finder .ptab.cur")
            self.assertEqual(page.inner_text(".finder .ptab.cur"), "History")  # (⌘⇧F still opens History)
            page.press(".finder .fq", "Escape")

    def test_a_site_beside_with_its_bar(self):
        site = f"http://localhost:{self.port}/api/version"  # (another origin than the page's 127.0.0.1)
        for name, page in self.each():
            self.open(page)
            page.evaluate("closeAllSides()")
            page.evaluate("openFinder(0, { side: true })")
            page.wait_for_selector(".finder .fq")
            self.assertEqual(page.evaluate("urlLead('example.com/a').map(x => x.detail)"), ["https://example.com/a"] * 3)  # (a bare host: https)
            self.assertEqual(page.evaluate("urlLead('notes.md').length"), 0)  # (a file's name is no address)
            page.fill(".finder .fq", site)  # (a web address typed in ⌘⌃P: Open beside first)
            page.wait_for_timeout(300)
            self.assertEqual(page.inner_text(".finder .flist .frow .fl"), "Open beside")
            page.press(".finder .fq", "Enter")
            page.wait_for_timeout(1200)
            self.assertEqual(page.evaluate("S.side && [S.side.kind, S.side.url]"), ["web", site])
            page.evaluate("closeAllSides()")
            page.evaluate(f"openSide({{kind: 'web', url: {json.dumps(site)}, title: 'localhost'}}, {{focus: false}})")
            page.wait_for_timeout(1200)
            fr = page.locator("#sideframes iframe:not([hidden])")
            self.assertIn("allow-same-origin", fr.get_attribute("sandbox"))  # (a site keeps its own origin: its sign-in)
            self.assertEqual(fr.get_attribute("referrerpolicy"), "no-referrer")
            self.assertTrue(page.is_visible("#sideweb"))
            self.assertEqual(page.input_value("#sideweb .sw-url"), site)
            # Its address is editable as a browser's: ⏎ loads what was typed (a bare host: https; words: a search)
            self.assertEqual(page.evaluate("[urlTyped('example.com/a'), urlTyped('localhost:8080/x'), urlTyped('two words')]"),
                             ["https://example.com/a", "http://localhost:8080/x", "https://www.google.com/search?q=two%20words"], name)
            other = f"http://localhost:{self.port}/api/version?x=1"
            page.fill("#sideweb .sw-url", other); page.press("#sideweb .sw-url", "Enter"); page.wait_for_timeout(800)
            self.assertEqual((page.evaluate("document.querySelector('#sideframes iframe:not([hidden])').getAttribute('src')"), page.evaluate("S.side.url")), (other, other), name)
            self.assertEqual(page.evaluate("document.activeElement.tagName"), "IFRAME", name)  # (the site has the keyboard)
            page.fill("#sideweb .sw-url", "junk"); page.press("#sideweb .sw-url", "Escape"); page.wait_for_timeout(200)
            self.assertEqual(page.input_value("#sideweb .sw-url"), other, name)  # (Esc: the address back)
            sub = next(f for f in page.frames if f.url.startswith(f"http://localhost:{self.port}/api/version"))
            sub.evaluate("parent.postMessage({orbit: 'web-key', combo: 'M:KeyL', text: '', url: location.href, title: ''}, '*')")
            page.wait_for_timeout(200)  # ⌘L with nothing selected in it: to its address, selected
            self.assertEqual(page.evaluate("[document.activeElement.className, document.activeElement.selectionEnd - document.activeElement.selectionStart]"), ["sw-url", len(other)], name)
            page.keyboard.press("Escape")
            # Orbit's panel keys work from inside the site (framekeys.js in it, as the app and the server put it there):
            # ⌃⌥H ⌃⌥L move the side panel's edge, ⌃X 1 closes every panel beside the main one
            sub = next(f for f in page.frames if f.url.startswith(f"http://localhost:{self.port}/api/version"))
            sub.evaluate(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "src", "framekeys.js")).read() + "; 0")
            page.evaluate("document.querySelector('#sideframes iframe:not([hidden])').focus()"); sub.evaluate("document.body.tabIndex = -1; document.body.focus()")
            w0 = page.evaluate("S.sideW")
            page.keyboard.press("Control+Alt+KeyH"); page.wait_for_timeout(200)
            self.assertGreater(page.evaluate("S.sideW"), w0, name)  # (the edge moved left: the side panel wider)
            page.keyboard.press("Control+Alt+KeyL"); page.wait_for_timeout(200)
            self.assertAlmostEqual(page.evaluate("S.sideW"), w0, 3, name)
            # its edge dragged (Req #59): a clear shield takes the mouse, the frames' pointer-events are never touched;
            # the drag ends on mouseup, on a move with no button (let go outside the window), on the window's blur
            box = page.locator("#ssplit").bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x - 60, y, steps=4)
            self.assertEqual(page.locator(".dragshield").count(), 1, name)
            self.assertEqual(page.evaluate("document.querySelector('#sideframes').style.pointerEvents"), "", name)
            self.assertGreater(page.evaluate("S.sideW"), w0, name)
            page.mouse.up()
            self.assertEqual(page.locator(".dragshield").count(), 0, name)
            page.mouse.move(x - 60, y); page.mouse.down(); page.mouse.move(x - 40, y)
            page.evaluate("dispatchEvent(new MouseEvent('mousemove', { clientX: 10, clientY: 10, buttons: 0, bubbles: true })); 0")
            self.assertEqual(page.locator(".dragshield").count(), 0, name)  # (let go outside: no mouseup came)
            page.mouse.up()
            page.mouse.move(x - 40, y); page.mouse.down(); page.mouse.move(x - 30, y)
            page.evaluate("dispatchEvent(new Event('blur')); 0")
            self.assertEqual(page.locator(".dragshield").count(), 0, name)
            page.mouse.up()
            page.evaluate(f"S.sideW = {w0}; applySideWidth(); 0")
            page.evaluate("window.__copied = null; copyText = t => { window.__copied = t; }")
            page.click("#sideweb [data-sw=copy]")
            self.assertEqual(page.evaluate("window.__copied"), other, (name, page.evaluate("[document.activeElement.className, S.side && S.side.url, !!document.querySelector('.menu')]")))  # (where it is now)
            # ⌘L with a selection in the site (framekeys.js in it sends it): quoted with its title and address, into the main input
            page.evaluate("window.__q = null; quoteTo = q => { window.__q = [q.text, q.ref, !!q.file]; }; 0")
            sub.evaluate("parent.postMessage({orbit: 'web-key', combo: 'M:KeyL', text: 'the version', url: location.href, title: 'Version'}, '*')")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("window.__q"), ["the version", f"Version — {other}", False], name)
            page.evaluate("document.querySelector('#sideframes iframe:not([hidden])').focus()"); sub.evaluate("document.body.focus()")
            page.keyboard.press("Control+KeyX"); page.keyboard.press("Digit1"); page.wait_for_timeout(300)  # ⌃X 1 in it
            self.assertEqual(page.evaluate("S.side"), None, name)
            page.evaluate("openSide({kind: 'web', url: 'https://example.invalid/pdf/2410.24210', title: 'Paper'}, {focus: false})")  # a PDF:
            page.wait_for_timeout(500)  # (drawn here by PDF.js, through the server: no frame)
            self.assertEqual(page.evaluate("document.querySelectorAll('#sideframes iframe:not([hidden])').length"), 0, name)
            self.assertTrue(page.is_visible("#sideframes .pdfhost .pdfbar"), name)
            self.assertEqual(page.inner_text("#sideweb .sw-note"), "PDF", name)
            page.evaluate("closeAllSides()")
            code = self.req("POST", "/api/show", {"html": "<p>mine</p>", "title": "Mine"})[1]  # (an agent's page: the strict sandbox, no bar)
            page.evaluate(f"openSide({{kind: 'web', url: {json.dumps(code['url'])}, title: 'Mine'}}, {{focus: false}})")
            page.wait_for_timeout(800)
            self.assertNotIn("allow-same-origin", page.locator("#sideframes iframe:not([hidden])").get_attribute("sandbox"))
            self.assertFalse(page.is_visible("#sideweb"), name)
            page.evaluate("closeAllSides()")

    def test_a_background_command_in_the_agent_bar(self):
        """A command running on in the background shows above the input as a subagent does: shell, what it runs, its
        output's last line; opened, the command whole (every line) and its output's end; gone when it ends. The session's
        mark says it is at work. Output sent to a file (`> f`, `| tee f`): the row says where."""
        os.environ["FAKE_BG_CMD"] = "2"
        try:
            gid = self.group("Shells")
            sid = self.session_in(gid, "with a shell")
            for name, page in self.each():
                self.open(page)
                page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(300)
                self.req("POST", f"/api/sessions/{sid}/send", {"text": f"bgcmd {name}"})
                page.wait_for_selector("#agentbar .agrow.bgcmd", timeout=10000)
                self.assertIn("shell", page.inner_text("#agentbar .agrow.bgcmd .agtype"), name)
                self.assertIn("Run the suite", page.inner_text("#agentbar .agrow.bgcmd .agtask"), name)
                self.assertIn("in the background", page.evaluate(f"sessionStatus(S.sessions.get({json.dumps(sid)})).title"), name)
                page.click("#agentbar .agrow.bgcmd")
                self.assertEqual(page.inner_text("#agentbar .bgcmdline"), "$ cd tests &&\n  pytest -q", name)
                got = page.evaluate("""["uv run x > /tmp/all.log 2>&1; grep a /tmp/all.log", "make 2>&1 | tee -a b.log", "ls >/dev/null", "echo hi"].map(bgRedirect)""")
                self.assertEqual(got, ["/tmp/all.log", "b.log", "", ""], name)
                page.wait_for_function("(document.querySelector('#agentbar .bgtail') || {}).textContent?.includes('collected 3 items')", timeout=10000)
                page.screenshot(path=f"/tmp/orbit-bgcmd-{name}.png")
                page.wait_for_selector("#agentbar .agrow.bgcmd", state="detached", timeout=15000)  # (it ended: gone)
        finally:
            os.environ.pop("FAKE_BG_CMD", None)

    def test_the_footer_sets_the_model_and_the_effort(self):
        """The input's footer says the model and the effort (default said too, where the harness takes one); a click
        offers both, each a submenu with the current one marked."""
        gid = self.group("Effort")
        self.session_in(gid, "effortful")
        for name, page in self.each():
            self.open(page)
            page.wait_for_function("S.harnesses.some(h => h.efforts && h.efforts.length)")  # (/api/harnesses, fetched at start)
            page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(400)
            self.assertIn("effort: default", page.inner_text("#runon"), name)
            page.click("#runon"); page.wait_for_timeout(200)
            rows = lambda: page.eval_on_selector_all(".menu .row", "es => es.map(e => e.innerText.split('\\n')[0])")
            self.assertEqual([r.split(":")[0] for r in rows()], ["Model", "Effort"], name)
            page.click(".menu .row >> nth=1"); page.wait_for_timeout(200)
            self.assertEqual(rows()[-5:], ["low", "medium", "high", "xhigh", "max"], name)
            page.keyboard.press("Escape"); page.keyboard.press("Escape")

    def test_a_pdf_is_drawn_selectable_quoted_and_found(self):
        """A PDF (a file; a site serving one, beside) is drawn by PDF.js in Orbit's page: its text selectable, quoted with
        its page (path p.N), found by ⌘F; a site that turns out to serve a PDF beside gets the PDF's block."""
        pdf = os.path.join(self.work, "paper.pdf")
        text_pdf(pdf, ["Hello quoting world on page one", "Attention lives on page two"])
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("document.querySelectorAll('#fbody .textLayer span').length >= 1", timeout=20000)
            page.wait_for_timeout(500)
            self.assertIn("p. 1 / 2", page.inner_text("#fbody .pdfbar"), name)
            q = page.evaluate("""() => { const s = [...document.querySelectorAll('#fbody .page[data-page-number="1"] .textLayer span')].find(x => x.textContent.includes('quoting'));
              const r = document.createRange(); r.selectNodeContents(s); getSelection().removeAllRanges(); getSelection().addRange(r);
              const q = quoteSource(); return q && [q.ref, q.text, q.file]; }""")
            self.assertTrue(q[0].endswith("paper.pdf p.1"), (name, q))
            self.assertIn("quoting world", q[1], name)
            page.evaluate("getSelection().removeAllRanges(); openFind('attention')")
            page.wait_for_function("document.querySelector('#findn').textContent === '1/1'", timeout=10000)
            if os.environ.get("ORBIT_SHOT"):
                page.screenshot(path=f"/tmp/pdf_{name}.png")
            page.evaluate("closeFind(false)")
            # Its keys while it has the keyboard, as a browser's: ⌘= ⌘− zoom, ⌘0 the page's width, ⌘R reloads (kept where it was)
            zoom = lambda: int(page.inner_text("#fbody .pdfzoom").rstrip("%"))
            page.click("#fbody .pdfscroll .page[data-page-number='1']"); page.wait_for_timeout(100)
            z0, f0 = zoom(), page.evaluate("S.file")
            page.keyboard.press("Meta+Equal"); page.wait_for_timeout(200)
            self.assertGreater(zoom(), z0, name)
            page.keyboard.press("Meta+Minus"); page.keyboard.press("Meta+Minus"); page.wait_for_timeout(200)
            self.assertLess(zoom(), z0, name)
            z1 = zoom()
            page.keyboard.press("Meta+r"); page.wait_for_timeout(300)
            page.wait_for_function("document.querySelectorAll('#fbody .textLayer span').length >= 1", timeout=20000); page.wait_for_timeout(300)
            self.assertEqual((zoom(), page.evaluate("S.file"), page.evaluate("!!document.querySelector('.finder')")), (z1, f0, False), name)  # (not ⌘R's Recent)
            self.assertTrue(page.evaluate("!!document.activeElement.closest('#fbody .pdfwrap')"), name)  # (the keyboard stays in it)
            page.keyboard.press("Meta+0"); page.wait_for_timeout(200)
            self.assertEqual(zoom(), z0, name)
            # the same keys from the Mac app's Go menu (deskKey: they never pass onKey): the PDF's still, not Orbit's ⌘= ⌘−
            tabs0 = page.evaluate("S.file")
            page.evaluate("deskKey('M:Equal'); 0"); page.wait_for_timeout(200)
            self.assertGreater(zoom(), z0, name)
            page.evaluate("deskKey('M:Digit0'); deskKey('M:Minus'); 0"); page.wait_for_timeout(200)
            self.assertLess(zoom(), z0, name)
            self.assertEqual(page.evaluate("S.file"), tabs0, name)  # (not ⌘−'s back through visited tabs)
            page.evaluate("deskKey('M:Digit0'); 0"); page.wait_for_timeout(200)
            page.evaluate("closeFile(S.file)")
            url = f"http://127.0.0.1:{self.port}/api/raw?path={quote(pdf)}"  # (an address not named .pdf: asked)
            page.evaluate(f"openSide({{kind: 'web', url: {json.dumps(url)}, title: 'Paper'}}, {{focus: false}}); 0")
            page.wait_for_function("document.querySelectorAll('#sideframes .pdfhost .textLayer span').length >= 1", timeout=20000)
            self.assertEqual(page.evaluate("document.querySelectorAll('#sideframes iframe:not([hidden])').length"), 0, name)
            page.evaluate("closeAllSides()")

    def test_a_site_in_the_app_is_a_webview_of_its_own(self):
        """In the app a site beside is not a frame but a webview the app lays over the page's place for it (nativeweb.js,
        app/src/browser.rs): the page asks it open there (its rect), hides it while a menu is over it, moves it back,
        sends Back, and says where the site went and its title. (The app's bridge is replaced here.)"""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1400, "height": 860})
            asks = []
            def shell(r, *_):
                from urllib.parse import urlparse, parse_qs
                u = urlparse(r.request.url)
                asks.append((u.path.replace("/browser-", ""), {k: v[0] for k, v in parse_qs(u.query).items()}))
                r.abort()
            ctx.route("http://orbit-shell.invalid/**", shell)
            ctx.add_init_script("window.__ORBIT_APP__ = true")
            try:
                page = ctx.new_page()
                self.open(page)
                page.evaluate("closeAllSides(); openSide({kind: 'web', url: 'https://www.google.com', title: 'Google'}, {focus: false})")
                page.wait_for_timeout(700)
                self.assertEqual(page.evaluate("document.querySelectorAll('#sideframes iframe:not([hidden])').length"), 0, name)
                r = page.evaluate("(() => { const b = document.querySelector('#sideframes .nativeweb').getBoundingClientRect(); return [b.left, b.top, b.width, b.height].map(Math.round); })()")
                op, q = asks[-1]
                self.assertEqual((op, q["url"], [int(q[k]) for k in "xywh"]), ("open", "https://www.google.com", r), name)
                sid = q["id"]
                page.evaluate(f"deskBrowser({{id: {json.dumps(sid)}, url: 'https://www.google.com/search?q=x', title: 'x - Google Search', loading: false}})")
                self.assertIn("x - Google Search", page.inner_text("#sideweb"), name)
                n = len(asks)
                page.evaluate("menu([{label: 'x', run: () => {}}], {at: {x: %d, y: %d}})" % (r[0] + 40, r[1] + 40)); page.wait_for_timeout(500)
                self.assertEqual([a[0] for a in asks[n:]], ["hide"], name)
                page.keyboard.press("Escape"); page.wait_for_timeout(500)
                self.assertEqual(asks[-1][0], "bounds", name)
                n = len(asks)  # a popover over it (the status bar's Usage): hidden too, back when it closes
                page.evaluate("usagePop(); const p = document.getElementById('usagepop'); p.style.left = '%dpx'; p.style.top = '%dpx'" % (r[0] - 100, r[1] + 20)); page.wait_for_timeout(500)
                self.assertEqual([a[0] for a in asks[n:]], ["hide"], name)
                page.evaluate("usagePop()"); page.wait_for_timeout(500)
                self.assertEqual(asks[-1][0], "bounds", name)
                page.click("#sideweb [data-sw=back]"); page.wait_for_timeout(200)
                self.assertEqual((asks[-1][0], asks[-1][1].get("op")), ("nav", "back"), name)
                # Its zoom: its own, per host (⌘− in it, the bar's %), times the page's
                self.assertEqual(q.get("z"), "1", name)
                page.evaluate("window.__q = null; quoteTo = q => { window.__q = [q.text, q.ref, !!q.file]; }; 0")
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyL', {{text: ' Hello world ', url: 'https://www.google.com/search?q=x', title: 'x - Google Search'}})")
                self.assertEqual(page.evaluate("window.__q"), ["Hello world", "x - Google Search — https://www.google.com/search?q=x", False], name)  # ⌘L in it: quoted
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyL', {{text: ''}})"); page.wait_for_timeout(100)  # ⌘L, none selected: its address
                self.assertEqual(page.evaluate("document.activeElement.className"), "sw-url", name)
                self.assertIn("page", [a[0] for a in asks[-3:]], name)  # (the keyboard to the page: typing goes there)
                page.keyboard.type("example.org/x"); page.keyboard.press("Enter"); page.wait_for_timeout(200)
                self.assertIn(("go", "https://example.org/x"), [(a[0], a[1].get("url")) for a in asks[-3:]], name)
                self.assertIn(("focus", sid), [(a[0], a[1].get("id")) for a in asks[-3:]], name)  # (then the site has it)
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyR')"); page.wait_for_timeout(100)  # ⌘R in it: it reloads
                self.assertEqual((asks[-1][0], asks[-1][1].get("op")), ("nav", "reload"), name)
                n = len(asks)
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:Minus')"); page.wait_for_timeout(100)
                self.assertEqual([(a[0], a[1].get("z")) for a in asks[n:]], [("zoom", "0.9")], name)  # (the keyboard stays in the site: no "page")
                self.assertIn("90%", page.inner_text("#sideweb"), name)
                self.assertEqual(page.evaluate("LS.get('siteZoom', {})['example.org']"), 0.9, name)  # (its host now)
                page.click("#sideweb [data-sw=zoom]"); page.wait_for_selector(".menu")
                page.click(".menu .row:has-text('100%')"); page.wait_for_timeout(100)
                self.assertEqual((asks[-1][0], asks[-1][1].get("z")), ("zoom", "1"), name)
                self.assertEqual(page.evaluate("'example.org' in LS.get('siteZoom', {})"), False, name)
                # The keyboard: into the site when the page focuses its place; Orbit's keys in it come back as from beside
                page.evaluate("focusMain(); focusSide()"); page.wait_for_timeout(200)
                self.assertIn(("focus", sid), [(a[0], a[1].get("id")) for a in asks], name)
                # A dialog is modal: ⌘P over the site hides it, the keyboard back to the page (hidden, a webview keeps
                # it), and a key still coming from the site is the finder's (⌘⇧] its next tab, not the main tabs')
                f0, n = page.evaluate("S.file"), len(asks)
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyP')"); page.wait_for_selector(".finder"); page.wait_for_timeout(500)
                self.assertIn("hide", [a[0] for a in asks[n:]], name)
                t0 = page.evaluate("document.querySelector('.finder [data-t].cur').dataset.t")
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'MS:BracketRight')"); page.wait_for_timeout(200)
                self.assertIn("page", [a[0] for a in asks[n:]], name)
                self.assertEqual(page.evaluate("S.file"), f0, name)
                self.assertNotEqual(page.evaluate("document.querySelector('.finder [data-t].cur').dataset.t"), t0, name)
                t1 = page.evaluate("document.querySelector('.finder [data-t].cur').dataset.t")
                page.evaluate("deskKey('MS:BracketRight')"); page.wait_for_timeout(200)  # (the app's menu took it: the finder's too)
                self.assertNotEqual(page.evaluate("document.querySelector('.finder [data-t].cur').dataset.t"), t1, name)
                self.assertEqual(page.evaluate("S.file"), f0, name)
                page.mouse.click(5, 400); page.wait_for_timeout(300)  # (a click outside it: gone)
                self.assertEqual(page.evaluate("!!document.querySelector('.finder')"), False, name)
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyQ')")  # (not one of Orbit's: nothing)
                self.assertTrue(page.evaluate("!!S.side"), name)
                n = len(asks)
                page.evaluate(f"deskSiteKey({json.dumps(sid)}, 'M:KeyW')"); page.wait_for_timeout(300)
                self.assertEqual(page.evaluate(f"(S.side || {{}}).id === {json.dumps(sid)}"), False, name)
                self.assertIn("close", [a[0] for a in asks[n:]], name)
                self.assertIn("page", [a[0] for a in asks[n:]], name)  # (the keyboard back to the page: the site is gone)  # ⌘W in the site: its side tab closed
                # A site as a main tab: ⌘W in it closes that tab
                page.evaluate("openWebTab('https://example.org/')"); page.wait_for_timeout(700)
                self.assertEqual(page.evaluate("S.file"), "web:https://example.org/", name)
                tid = page.evaluate("webTabId('web:https://example.org/')")
                self.assertIn(("open", tid), [(a[0], a[1].get("id")) for a in asks], name)
                page.evaluate(f"deskSiteKey({json.dumps(tid)}, 'M:KeyW')"); page.wait_for_timeout(300)
                self.assertNotEqual(page.evaluate("S.file"), "web:https://example.org/", name)
                page.evaluate("closeAllSides()")
            finally:
                ctx.close()

    def test_folder_fields_complete_and_pick(self):
        """A folder field (Add a folder to Places, New session, a schedule's) completes as typed, and its folder button
        opens the system's picker (the server's, on this Mac: replaced here) and takes the folder it gives, ~ for the
        home; New session's on another machine says to type it."""
        picked = os.path.join(os.path.expanduser("~"), "picked", "here")
        for name, page in self.each():
            page.route("**/api/choose-folder", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"path": picked})))
            self.open(page)
            page.evaluate("gotoFolder(); 0"); page.wait_for_selector(".dialog .field input")
            page.fill(".dialog .field input", self.work[:-1]); page.wait_for_timeout(500)
            self.assertIn(self.work + "/", page.inner_text("body"), name)  # (its completion)
            page.click(".dialog .pickbtn"); page.wait_for_timeout(300)
            self.assertEqual(page.input_value(".dialog .field input"), "~/picked/here", name)
            page.mouse.click(5, 400); page.wait_for_timeout(200)  # (a click outside a dialog: as Cancel)
            self.assertEqual(page.evaluate("!!document.querySelector('.dialog')"), False, name)
            page.evaluate("newSession(); 0"); page.wait_for_selector(".dialog .field.pick .pickbtn")
            page.click(".dialog .field.pick .pickbtn"); page.wait_for_timeout(300)
            self.assertEqual(page.input_value(".dialog .field.pick input"), "~/picked/here", name)
            page.keyboard.press("Escape"); page.keyboard.press("Escape")

    def test_all_files_finds_other_folders_and_the_places(self):
        from orbit.workspace import findfiles
        home = Path(self.tmp.name) / "findhome"
        (home / "papers").mkdir(parents=True, exist_ok=True)
        (home / "papers" / "home_only_draft.txt").write_text("from home\n")
        other = Path(self.tmp.name) / "otherproj"
        (other / "src").mkdir(parents=True, exist_ok=True)
        (other / "src" / "other_feature.py").write_text("x = 1\n")
        self.session_in(self.group("Elsewhere"), "here")
        code, s2 = self.req("POST", "/api/sessions", {"cwd": str(other), "name": "Other project"})
        self.assertEqual(code, 200, s2)
        code, n = self.req("POST", "/api/notes/create", {"name": "Finder note"})
        os.environ[findfiles.HOME_ENV] = str(home)  # (never the real home)
        findfiles._TREES.clear()
        try:
            for name, page in self.each():
                self.open(page)
                page.evaluate("openFinder('All Files')")
                page.wait_for_selector(".finder .ptab.cur")
                self.assertEqual(page.inner_text(".finder .ptab.cur"), "All Files")
                page.fill(".finder .fq", "other_feature")  # (another session's folder)
                page.wait_for_selector(".finder .flist .frow .fl")
                page.wait_for_timeout(500)
                self.assertEqual(page.inner_text(".finder .flist .frow .fl"), "other_feature.py", name)
                page.press(".finder .fq", "Enter")
                page.wait_for_timeout(800)
                self.assertEqual(page.evaluate("S.file"), os.path.realpath(other / "src" / "other_feature.py"))
                page.evaluate("openFinder('All Files')")
                page.wait_for_selector(".finder .fq")
                page.fill(".finder .fq", "home_only")  # (the home: not searched)
                page.wait_for_timeout(900)
                self.assertEqual(page.eval_on_selector_all(".finder .flist .frow .fl", "es => es.length"), 0, name)
                page.press(".finder .fq", "Escape")
                page.evaluate(f"setPlaces([{json.dumps(str(home / 'papers'))}])"); page.wait_for_timeout(300)  # (a place: searched)
                page.evaluate("openFinder('All Files')")
                page.wait_for_selector(".finder .fq")
                page.fill(".finder .fq", "home_only")
                page.wait_for_timeout(900)
                self.assertEqual(page.inner_text(".finder .flist .frow .fl"), "home_only_draft.txt")
                self.assertIn("place", page.inner_text(".finder .flist .frow .tag"))
                page.press(".finder .fq", "Enter")
                page.wait_for_timeout(800)
                self.assertEqual(page.evaluate("S.file"), os.path.realpath(home / "papers" / "home_only_draft.txt"))
                page.evaluate("BINDINGS.get('MS:KeyF')()")  # (⌘⇧F: still History)
                page.wait_for_selector(".finder .ptab.cur")
                self.assertEqual(page.inner_text(".finder .ptab.cur"), "History")
                page.press(".finder .fq", "Escape")
                page.evaluate(f"openFile({json.dumps(n['path'])}, {{pinned: true}})")  # (⌘P in a note: Notes)
                page.wait_for_timeout(800)
                page.evaluate("BINDINGS.get('M:KeyP')()")
                page.wait_for_selector(".finder .ptab.cur")
                self.assertEqual(page.inner_text(".finder .ptab.cur"), "Notes")
                page.press(".finder .fq", "Escape")
                page.evaluate("setPlaces([])")
        finally:
            os.environ.pop(findfiles.HOME_ENV, None)

    def test_the_files_panel_has_every_folder_and_the_places(self):
        a, b = self.group("Files A"), self.group("Files B")
        roots = {}
        for name, g in (("fa-one", a), ("fa-two", a), ("fb-three", b)):
            d = Path(self.work) / name
            (d / "src").mkdir(parents=True, exist_ok=True)
            (d / "src" / f"{name}.py").write_text("x = 1\n")
            (d / "README.md").write_text("# r\n")
            code, sess = self.req("POST", "/api/sessions", {"cwd": str(d), "name": name})
            self.req("POST", f"/api/sessions/{sess['id']}/update", {"group": g})
            roots[name] = (sess["id"], str(d))
        kinds = lambda page: page.evaluate("PROWS.filter(r => r.kind === 'root' || r.kind === 'fsec').map(r => r.kind === 'fsec' ? '#' + r.name : r.name + (r.open ? '+' : ''))")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(roots['fa-one'][0])})")
            page.wait_for_timeout(400)
            page.evaluate("S.follow = true; S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel()")
            page.wait_for_timeout(1200)
            ks = kinds(page)
            self.assertEqual(ks[:3], ["#Files A", "fa-one+", "fa-two"], name)  # (the group's folders, the current one first and open)
            self.assertIn("#Other groups", ks)
            self.assertNotIn("fb-three", ks)  # (folded)
            self.assertIn("#Places", ks)
            self.assertIn("Home", ks)
            page.click("#plist .prow.fsec.fold")  # (Other groups unfolds)
            page.wait_for_timeout(500)
            self.assertIn("fb-three", kinds(page))
            two = roots["fa-two"][1]
            page.evaluate(f"S.pcursor = 'r:' + {json.dumps(two)}; renderLeft()")
            page.keyboard.press("ArrowRight")  # (open its tree)
            page.wait_for_timeout(800)
            self.assertEqual(page.evaluate(f"PROWS.filter(r => r.root === {json.dumps(two)} && r.kind !== 'root').map(r => r.rel)"), ["src", "README.md"])
            page.keyboard.press("ArrowDown")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Enter")  # (its file opens: another session's folder)
            page.wait_for_timeout(800)
            self.assertEqual(page.evaluate("S.file"), os.path.realpath(two) + "/src/fa-two.py")
            page.evaluate("focusPanel()")
            page.keyboard.press("ArrowLeft")
            self.assertTrue(page.evaluate("S.pcursor").endswith("|src"))  # (← up a level)
            page.evaluate("focusMain(); followPanel()")  # (follow: the file in front, in its root)
            self.assertEqual(page.evaluate("S.pcursor"), "f:" + os.path.realpath(two) + "|src/fa-two.py")
            page.evaluate("focusPanel()")
            page.evaluate("S.pcursor = 'r:~'; renderLeft()")
            page.keyboard.press("ArrowRight")  # (this Mac's home: a level at a time)
            page.wait_for_timeout(1200)
            self.assertGreater(page.evaluate("PROWS.filter(r => r.kind === 'ldir' || r.kind === 'lfile').length"), 0)
            page.keyboard.press("ArrowLeft")
            page.keyboard.type("fa-")  # (the open folders' files together, each with its root)
            page.wait_for_timeout(400)
            hits = page.evaluate("PROWS.map(r => r.rel)")
            self.assertIn("src/fa-one.py", hits)
            self.assertIn("src/fa-two.py", hits)
            page.keyboard.press("Escape")

    def test_follow_follows_the_focused_pane(self):
        g = self.group("Follow")
        roots = {}
        for name in ("fo-main", "fo-side"):
            d = Path(self.work) / name
            (d / "docs").mkdir(parents=True, exist_ok=True)
            (d / "docs" / "communication.md").write_text("# c\n\nhello\n")
            code, sess = self.req("POST", "/api/sessions", {"cwd": str(d), "name": name})
            self.req("POST", f"/api/sessions/{sess['id']}/update", {"group": g})
            roots[name] = (sess["id"], os.path.realpath(d))
        side_file = roots["fo-side"][1] + "/docs/communication.md"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(roots['fo-main'][0])})")
            page.wait_for_timeout(400)
            page.evaluate("closeAllSides(); S.follow = true; S.left.shown = true; applyLeft(); setPanelTab('files')")
            page.wait_for_timeout(800)
            page.evaluate("focusMain(); followPanel()")
            self.assertEqual(page.evaluate("S.pcursor"), "r:" + roots["fo-main"][1], name)  # (the main session's folder)
            page.evaluate(f"openSide({{kind: 'file', path: {json.dumps(side_file)}}}, {{focus: true}})")  # (a file beside, with the keyboard)
            page.wait_for_timeout(2000)
            self.assertTrue(page.evaluate("sideFocused()"))
            self.assertEqual(page.evaluate("S.pcursor"), "f:" + roots["fo-side"][1] + "|docs/communication.md", name)
            self.assertEqual(page.evaluate("filesRoots().cur"), roots["fo-side"][1])
            page.click("#ptabs [data-ptab=files]")  # (from the side tab to the left panel: the side's file stays the one shown)
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate("S.pcursor"), "f:" + roots["fo-side"][1] + "|docs/communication.md", name)
            page.evaluate("focusMain()")  # (back to the main pane: its folder again)
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate("S.pcursor"), "r:" + roots["fo-main"][1], name)
            page.evaluate("setPanelTab('sessions')")  # (the Groups tab: the session beside, when it has the keyboard)
            page.evaluate(f"openSide({{kind: 'session', sid: {json.dumps(roots['fo-side'][0])}}}, {{focus: true}})")
            page.wait_for_timeout(2000)
            self.assertEqual(page.evaluate("S.pcursor"), f"s:{g}:{roots['fo-side'][0]}", name)
            page.evaluate("closeAllSides(); setPanelTab('files')")

    def test_cmd_shift_o_goes_to_an_agent_page_beside_and_back(self):
        g = self.group("Side keys")
        sid = self.session_in(g, "main")
        url = self.req("POST", "/api/show", {"html": "<h1>agent page</h1>", "title": "Agent page"})[1]["url"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); closeAllSides()")
            page.wait_for_timeout(300)
            page.evaluate(f"openSide({{kind: 'web', url: {json.dumps(url)}, title: 'Agent page'}}, {{focus: false}})")
            page.wait_for_timeout(1200)
            page.evaluate("focusMain()")
            page.keyboard.press("Meta+Shift+KeyO")
            page.wait_for_timeout(300)
            self.assertTrue(page.evaluate("sideFocused()"), name)
            page.keyboard.press("Meta+Shift+KeyO")  # (pressed in the agent's page: its key bridge brings it to Orbit)
            page.wait_for_timeout(300)
            self.assertFalse(page.evaluate("sideFocused()"), name)
            page.evaluate("closeAllSides()")

    def test_open_files_has_every_session_folder(self):
        a, b = self.group("Open A"), self.group("Open B")
        roots = {}
        for name, g in (("op-here", a), ("op-there", b)):
            d = Path(self.work) / name
            (d / "lib").mkdir(parents=True, exist_ok=True)
            (d / "lib" / "shared_util.py").write_text("x = 1\n")
            (d / f"{name}-only.txt").write_text("y\n")
            (d / f"{name.replace('-', '')}_pkg" / "mod").mkdir(parents=True, exist_ok=True); (d / f"{name.replace('-', '')}_pkg" / "mod" / "m.py").write_text("z\n")
            code, sess = self.req("POST", "/api/sessions", {"cwd": str(d), "name": name})
            self.req("POST", f"/api/sessions/{sess['id']}/update", {"group": g})
            roots[name] = (sess["id"], os.path.realpath(d))
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(roots['op-here'][0])})")
            page.wait_for_timeout(400)
            page.evaluate("openFinder('Files & Folders')")
            page.wait_for_selector(".finder .ptab.cur")
            page.wait_for_timeout(800)
            page.fill(".finder .fq", "op-there-only")  # (a file of another group's session folder)
            page.wait_for_timeout(300)
            self.assertIn("op-there-only.txt", page.inner_text(".finder .flist .frow"), name)
            page.fill(".finder .fq", "shared_util")  # (in both: this session's folder first)
            page.wait_for_timeout(300)
            self.assertIn("op-here/lib", page.inner_text(".finder .flist .frow"))
            page.fill(".finder .fq", "op-there shared")  # (the folder's name counts)
            page.wait_for_timeout(300)
            self.assertIn("op-there/lib", page.inner_text(".finder .flist .frow"))
            page.press(".finder .fq", "Enter")
            page.wait_for_timeout(800)
            self.assertEqual(page.evaluate("S.file"), roots["op-there"][1] + "/lib/shared_util.py")
            # a folder: the Files panel on it, open, the keyboard there
            page.evaluate(f"switchTo({json.dumps(roots['op-here'][0])}); openFinder('Files & Folders')")
            page.wait_for_timeout(600)
            page.fill(".finder .fq", "mod")
            page.wait_for_timeout(300)
            self.assertIn("folder", page.inner_text(".finder .flist .frow"), name)
            self.assertIn("ophere_pkg", page.inner_text(".finder .flist .frow"), name)  # (this session's folder first)
            page.press(".finder .fq", "Enter")
            here, k = roots["op-here"][1], f"d:{roots['op-here'][1]}|ophere_pkg/mod"
            page.wait_for_function(f"() => S.left.shown && S.left.tab === 'files' && S.pcursor === {json.dumps(k)}", timeout=5000)  # (under this session's folder, nested in another's or not)
            page.wait_for_selector(f"#plist .prow.kc[data-k={json.dumps(k)}]")
            self.assertTrue(page.evaluate(f"PROWS.some(r => r.k === {json.dumps(f'f:{here}|ophere_pkg/mod/m.py')})"), name)  # (open, its folders on the way too)
            self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "plist", name)

    def test_send_the_input_to_another_session(self):
        g = self.group("Send to")
        a, b = self.session_in(g, "st-source"), self.session_in(g, "st-target")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(a)})")
            page.wait_for_timeout(400)
            words = f"喝杯水 · {name}"
            page.evaluate(f"input.focus(); input.insertAt({json.dumps(words)}, 0)")
            page.keyboard.press("Meta+Alt+Enter")  # (to another session: a menu of them)
            page.wait_for_selector(".menu")
            page.click(".menu >> text=st-target")
            page.wait_for_timeout(800)
            card = self.req("GET", f"/api/sessions/{b}/cards")[1]["cards"][-1]
            self.assertEqual(card["text"], words, name)  # (as typed: no "(from session …)")
            self.assertEqual(card["origin"]["label"], "You, from st-source")
            self.assertEqual(page.evaluate("[S.current, input.value]"), [a, ""])  # (this tab stays; its input is empty)
            page.evaluate(f"input.insertAt('second', 0)")
            page.click("#send", button="right")  # (the send button's right-click: the same menu)
            page.wait_for_selector(".menu")
            self.assertIn("st-target", page.inner_text(".menu"))
            page.keyboard.press("Escape")
            page.evaluate("input.value = ''; saveDraft()")

    def test_a_muted_group_is_its_name_alone(self):
        """Mute (a group's menu; a long-press on the phone): this device's own (localStorage), its row greyed, its
        sessions not listed, found by the filter, opened or counted; they run on (UI only). The phone's is its own: a
        group muted on the Mac is open there. Unmute brings them back."""
        gid = self.group("Hush")
        sid = self.session_in(gid, "quiet one")
        row = f"#plist .prow[data-k='s:{gid}:{sid}']"
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions')")
            self.assertTrue(page.is_visible(row))
            page.evaluate(f"setGroupMuted({json.dumps(gid)}, true)")
            page.wait_for_selector(row, state="detached")
            self.assertTrue(page.locator(f"#plist .prow.grp.muted[data-k='g:{gid}']").is_visible())
            self.assertFalse(page.evaluate(f"[...S.sessions.keys()].includes({json.dumps(sid)})"))
            page.evaluate("S.filter = 'quiet'; renderLeft()")
            self.assertFalse(page.query_selector(row))
            page.evaluate("S.filter = ''; renderLeft()")
            page.evaluate(f"switchTo({json.dumps(sid)})")
            self.assertNotEqual(page.evaluate("S.current"), sid)  # (nothing in it opens)
            page.evaluate("groupSwitcher()")  # (⌘⇧E, the group pill's menu: greyed, "muted", not picked)
            item = page.locator(".menu .row").filter(has_text="Hush")
            self.assertEqual(item.locator(".k").inner_text(), "muted")
            self.assertEqual(item.get_attribute("style"), "opacity:.45")
            page.keyboard.press("Escape")
            other = page.context.new_page()  # another window of the Mac: the same choice
            self.open(other)
            self.assertTrue(other.evaluate(f"groupMuted({json.dumps(gid)})"))
            other.close()
            phone = page.context.new_page()  # the phone's page: its own choice, the group open there
            self.open(phone, "/m/")
            phone.wait_for_selector(f"#slist [data-open='{sid}']")
            phone.evaluate(f"setGroupMuted({json.dumps(gid)}, true)")
            phone.wait_for_selector(f"#slist [data-muted='{gid}']")
            self.assertFalse(phone.query_selector(f"#slist [data-open='{sid}']"))
            phone.close()
            page.evaluate(f"setGroupMuted({json.dumps(gid)}, false)")
            page.wait_for_selector(row)
        self.assertFalse(self.desk.get(sid).closed)  # (the server's session as it was)

    def test_an_empty_folder_shows_in_notes(self):
        """A folder made in the vault with nothing in it yet shows in the Notes tree (it listed folders from its notes
        only), as in Files; a hidden one (.obsidian, .trash) does not."""
        root = self.req("GET", "/api/notes/info")[1]["root"]
        Path(root, "Projects", "Empty plans").mkdir(parents=True, exist_ok=True)
        Path(root, ".trash", "gone").mkdir(parents=True, exist_ok=True)
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('notes')")
            page.wait_for_selector("#plist .prow.dir", timeout=5000)
            page.evaluate("refreshTree(panelRoot(), true)")
            page.wait_for_function("() => PROWS.some(r => r.kind === 'dir' && r.rel === 'Projects')", timeout=5000)
            page.evaluate("toggleDir('Projects', true, panelRoot())")
            page.wait_for_function("() => PROWS.some(r => r.kind === 'dir' && r.rel === 'Projects/Empty plans')", timeout=5000)
            self.assertFalse(page.evaluate("PROWS.some(r => (r.rel || '').startsWith('.trash'))"), name)

    def test_a_folder_made_here_shows_at_once(self):
        """New folder in the vault (its folder menu) while a session's folder is the context: a row with a name field
        opens in its folder, as a file manager's; ⏎ makes it and the Notes tree shows it at once, not at the next 5 s
        poll (it refreshed the context's tree only). Esc drops a field; a name taken stays on the row as an error."""
        root = self.req("GET", "/api/notes/info")[1]["root"]
        Path(root, "Here").mkdir(parents=True, exist_ok=True)
        sid = self.new_session("ctx")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('notes')")
            page.wait_for_function("() => PROWS.some(r => r.kind === 'dir' && r.rel === 'Here')", timeout=5000)
            here = json.dumps(root + "/Here")
            page.evaluate(f"newFolderIn({here}); 0")  # (Here shut: opened for the new row)
            page.wait_for_function("() => document.activeElement && document.activeElement.classList.contains('newname')", timeout=1500)
            i = page.evaluate("PROWS.findIndex(r => r.kind === 'new')")
            self.assertEqual(page.evaluate(f"PROWS[{i} - 1].rel"), "Here")
            self.assertEqual(page.evaluate(f"PROWS[{i}].depth"), page.evaluate(f"PROWS[{i} - 1].depth") + 1)
            made = f"Made-{name}"
            page.keyboard.type(made)
            page.evaluate("renderLeft()")  # (a redraw while typing keeps the field, its text, the keyboard)
            self.assertEqual(page.evaluate("document.activeElement.value"), made)
            page.keyboard.press("Enter")
            page.wait_for_function(f"() => PROWS.some(r => r.kind === 'dir' && r.rel === 'Here/{made}')", timeout=1500)
            self.assertTrue(Path(root, "Here", made).is_dir())
            self.assertFalse(page.query_selector("input.newname"))
            page.evaluate(f"newFolderIn({here}); 0")  # a name taken: the error on the row, the field kept
            page.wait_for_selector("input.newname", timeout=1500)
            page.keyboard.type(made)
            page.keyboard.press("Enter")
            page.wait_for_selector(".newrow .newerr", timeout=1500)
            page.keyboard.press("Escape")  # Esc: dropped, the keyboard back in the panel
            page.wait_for_function("() => !document.querySelector('input.newname') && document.activeElement === plist", timeout=1500)
            self.assertFalse(page.evaluate("PROWS.some(r => r.kind === 'new')"))

    def test_a_new_file_is_named_in_the_files_tree(self):
        """New file in the Files tab: the field in its folder; ⏎ makes the file (a/b.txt makes a) and opens it."""
        for name, page in self.each():
            d = Path(self.work) / f"nf-{name}"
            d.mkdir(parents=True, exist_ok=True)
            code, s = self.req("POST", "/api/sessions", {"cwd": str(d), "name": f"nf-{name}"})
            self.assertEqual(code, 200, s)
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(s['id'])}); S.left.shown = true; applyLeft(); setPanelTab('files'); 0")
            page.wait_for_function(f"() => S.trees.has({json.dumps(str(d))})", timeout=5000)
            page.evaluate(f"newFileIn({json.dumps(str(d))}); 0")
            page.wait_for_function("() => document.activeElement && document.activeElement.classList.contains('newname')", timeout=1500)
            self.assertEqual(page.evaluate("(PROWS[PROWS.findIndex(r => r.kind === 'new') - 1] || {}).root"), str(d))
            page.keyboard.type("sub/x.txt")
            page.keyboard.press("Enter")
            page.wait_for_function(f"() => S.file === {json.dumps(str(d / 'sub' / 'x.txt'))}", timeout=3000)
            self.assertTrue((d / "sub" / "x.txt").is_file())

    def test_space_folds_a_group_in_the_left_panel(self):
        gid = self.group("Foldme")
        sid = self.session_in(gid, "inside")
        row = f"#plist .prow[data-k='s:{gid}:{sid}']"
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); focusPanel()")  # (a fresh profile: the panel is hidden)
            page.evaluate(f"S.pcursor = 'g:' + {json.dumps(gid)}; renderLeft()")
            self.assertTrue(page.is_visible(row))
            page.keyboard.press("Space")
            page.wait_for_timeout(150)
            self.assertFalse(page.query_selector(row))
            self.assertEqual(page.evaluate("S.filter"), "")  # (not typed into the filter)
            page.keyboard.press("Space")
            page.wait_for_timeout(150)
            self.assertTrue(page.is_visible(row))
            page.evaluate(f"S.pcursor = {json.dumps(f's:{gid}:{sid}')}; renderLeft()")
            page.keyboard.press("Space")  # (on a row in it: its group folds, the cursor on the group)
            page.wait_for_timeout(150)
            self.assertFalse(page.query_selector(row))
            self.assertEqual(page.evaluate("S.pcursor"), "g:" + gid)

    def test_a_file_made_outside_shows_in_the_files_panel_at_once(self):
        """A file made in the session's folder by something else (an agent's shell, Finder): the server watches the
        folder (FSEvents here) and tells the page, which lists it within a couple of seconds (its own poll: every 30 s)."""
        import tempfile
        root = Path(tempfile.mkdtemp(prefix="watched-"))
        self.addCleanup(__import__("shutil").rmtree, root, True)
        (root / "first.txt").write_text("1")
        sid = self.req("POST", "/api/sessions", {"cwd": str(root), "name": "watched"})[1]["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('files'); 0")
            page.wait_for_selector('#plist .prow[data-k$="first.txt"]', timeout=8000)
            page.wait_for_timeout(600)  # (the folder watched since the page asked)
            made = root / f"made-{name}.txt"
            made.write_text("x"); t0 = time.time()
            page.wait_for_selector(f'#plist .prow[data-k$="made-{name}.txt"]', timeout=5000)
            self.assertLess(time.time() - t0, 4, name)
            made.unlink()
            page.wait_for_function(f"() => !document.querySelector('#plist .prow[data-k$=\"made-{name}.txt\"]')", timeout=5000)

    def test_files_and_folders_come_as_each_folder_is_read(self):
        """⌘P → Files & Folders: each folder's files show as soon as it is read, with a line saying which folders are
        still being read (it showed nothing till the slowest was: 6 s for a big folder on another machine); the
        session folders and the Places (Files → Add a folder…)."""
        import tempfile
        root = Path(tempfile.mkdtemp(prefix="ffread-"))  # (not under the work folder: a session there would read these with it)
        self.addCleanup(__import__("shutil").rmtree, root, True)
        for d, f in (("quick", "quick_one.py"), ("slowroot", "slow_one.py"), ("placeroot", "place_one.md")):
            (root / d).mkdir(parents=True, exist_ok=True); (root / d / f).write_text("x\n")
        self.req("POST", "/api/sessions", {"cwd": str(root / "quick"), "name": "ff quick"})
        self.req("POST", "/api/sessions", {"cwd": str(root / "slowroot"), "name": "ff slow"})
        labels = "[...document.querySelectorAll('.finder .frow .fl')].map(x => x.textContent)"
        status = "(e => e ? e.textContent : '')(document.querySelector('.finder .fstatus'))"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"""(() => {{ setPlaces([...FILES.places, {json.dumps(str(root / 'placeroot'))}]); for (const k of [...S.trees.keys()]) S.trees.delete(k);
              const orig = api; window.__release = null;
              api = (m, p, b) => p.startsWith('/api/tree?root=') && decodeURIComponent(p).includes('slowroot') && !window.__released
                ? new Promise(r => {{ window.__release = () => {{ window.__released = true; r(orig(m, p, b)); }}; }}) : orig(m, p, b); }})()""")
            page.evaluate("openFinder('Files & Folders')")
            page.wait_for_function(f"() => {labels}.includes('quick_one.py') && {labels}.includes('place_one.md')", timeout=8000)
            self.assertNotIn("slow_one.py", page.evaluate(labels), name)
            st = page.evaluate(status)
            self.assertTrue(st.startswith("Reading folders:") and "slowroot" in st, (name, st))
            page.evaluate("window.__release()")
            page.wait_for_function(f"() => {labels}.includes('slow_one.py') && !{status}.startsWith('Reading')", timeout=8000)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.finder .frow')].filter(r => r.querySelector('.fl').textContent === 'placeroot').map(r => r.querySelector('.tag') && r.querySelector('.tag').textContent)"), ["place"], name)  # (a Place: said so)
            page.keyboard.press("Escape")
            page.evaluate(f"setPlaces(FILES.places.filter(p => p !== {json.dumps(str(root / 'placeroot'))})); 0")

    def test_sessions_by_working_folder(self):
        """The Groups tab by working folder (its header's folder button): a head per folder the sessions work in (its
        name, where it is, working/all; folds), its sessions under it, whatever their groups; a click opens one as
        always; the folder's menu starts a session there; the choice is kept; the button again: by group."""
        root = Path(self.work) / "byfolder"
        (root / "alpha").mkdir(parents=True, exist_ok=True); (root / "beta").mkdir(exist_ok=True)
        ga, gb = self.group("BF one"), self.group("BF two")
        a1 = self.req("POST", "/api/sessions", {"cwd": str(root / "alpha"), "name": "bf alpha 1", "group": ga})[1]["id"]
        a2 = self.req("POST", "/api/sessions", {"cwd": str(root / "alpha"), "name": "bf alpha 2", "group": gb})[1]["id"]
        b1 = self.req("POST", "/api/sessions", {"cwd": str(root / "beta"), "name": "bf beta 1", "group": ga})[1]["id"]
        heads = "[...document.querySelectorAll('#plist .prow.dirgrp .nm')].map(x => x.textContent)"
        under = lambda folder: page.evaluate(f"""(() => {{ const out = []; let on = false;
          for (const r of document.querySelectorAll('#plist .prow')) {{ if (r.matches('.dirgrp')) on = r.querySelector('.nm').textContent === {json.dumps(folder)}; else if (on && r.matches('.ss')) out.push(r.dataset.tip); }}
          return out; }})()""")
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; S.left.byFolder = false; applyLeft(); setPanelTab('sessions'); 0"); page.wait_for_timeout(200)
            self.assertTrue(page.is_visible("#pbyfolder"), name)
            self.assertEqual(page.evaluate(heads), [], name)
            page.click("#pbyfolder")
            page.wait_for_function("() => document.querySelector('#pbyfolder').classList.contains('on') && document.querySelectorAll('#plist .prow.dirgrp').length > 0", timeout=5000)
            hs = page.evaluate(heads)
            self.assertIn("alpha", hs, name); self.assertIn("beta", hs, name)
            self.assertEqual(sorted(under("alpha")), ["bf alpha 1", "bf alpha 2"], name)  # (two groups, one folder)
            self.assertEqual(under("beta"), ["bf beta 1"], name)
            # its head folds; a session row opens it
            page.click("#plist .prow.dirgrp:has(.nm:text-is('alpha'))"); page.wait_for_timeout(150)
            self.assertEqual(under("alpha"), [], name)
            page.click("#plist .prow.dirgrp:has(.nm:text-is('alpha'))"); page.wait_for_timeout(150)
            page.click(f"#plist .prow.ss[data-k$={json.dumps(':' + b1)}]"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("S.current"), b1, name)
            self.assertTrue(page.evaluate(f"document.querySelector('#plist .prow.ss[data-k$={json.dumps(':' + b1)}]').classList.contains('cur')"), name)
            # the folder's menu
            page.click("#plist .prow.dirgrp:has(.nm:text-is('beta'))", button="right")
            labels = page.evaluate("[...document.querySelectorAll('.menu .row')].map(x => x.textContent)")
            self.assertTrue(any("New session here" in x for x in labels), (name, labels))
            page.keyboard.press("Escape"); page.wait_for_timeout(250)
            if name == "chromium":
                page.screenshot(path="/tmp/byfolder.png", clip={"x": 0, "y": 0, "width": 420, "height": 520})
            # kept across a reload; the button again: by group
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); 0"); page.wait_for_timeout(200)
            page.wait_for_function(f"() => {heads}.includes('alpha')", timeout=5000)  # (kept)
            page.click("#pbyfolder")
            page.wait_for_function(f"() => {heads}.length === 0 && !S.left.byFolder", timeout=5000)

    def test_languages_by_name_and_by_their_first_line(self):
        """Files are highlighted by their extension or name (some 50 languages), a script with none by its #! line; in a
        shell script its commands, $VARs and keywords each have a colour (its $VARs only: a Python name defined stays
        ink); a Markdown file's ```bash block is highlighted as shell."""
        d = Path(self.work) / "langs"
        d.mkdir(exist_ok=True)
        files = {"run.sh": 'set -e\nif [ -n "$X" ]; then echo hi; fi\n', "deploy": "#!/usr/bin/env python3\nprint(1)\n",
                 "Dockerfile": "FROM python:3\n", "x.rb": "def hi\nend\n", ".env": "KEY=v\n", "a.kt": "fun main() {}\n",
                 "b.swift": "let x = 1\n", "c.proto": "message A {}\n", "d.xyz": "plain\n", "v.py": "total = 1\n",
                 "n.md": "# T\n\n```bash\nif true; then echo x; fi\n```\n"}
        for k, v in files.items():
            (d / k).write_text(v)
        want = {"run.sh": "Shell", "deploy": "Python", "Dockerfile": "Dockerfile", "x.rb": "Ruby", ".env": "Config", "a.kt": "Kotlin",
                "b.swift": "Swift", "c.proto": "Protobuf", "d.xyz": "Plain text", "v.py": "Python", "n.md": "Markdown"}
        color = "(t => [...document.querySelectorAll('#fbody .host:not([hidden]) .cm-line span')].filter(s => s.textContent.trim() === t).map(s => getComputedStyle(s).color)[0] || '')"
        var = "(n => getComputedStyle(document.documentElement).getPropertyValue(n).trim())"
        for name, page in self.each():
            self.open(page)
            rgb = lambda css: page.evaluate(f"(c => {{ const e = document.createElement('i'); e.style.color = c; document.body.append(e); const v = getComputedStyle(e).color; e.remove(); return v; }})({json.dumps(css)})")
            kw, fn, ty = (rgb(page.evaluate(f"{var}('{n}')")) for n in ("--hl-kw", "--hl-fn", "--hl-type"))
            for f, lang in want.items():
                page.evaluate(f"openFile({json.dumps(str(d / f))}, {{pinned: true}}); 0"); page.wait_for_timeout(350)
                self.assertEqual(page.evaluate("EDITORS.get(S.file).ed.language"), lang, (name, f))
                if f == "run.sh":
                    self.assertEqual(page.evaluate(f"{color}('echo')"), fn, name)
                    self.assertEqual(page.evaluate(f"{color}('$X')"), ty, name)
                    self.assertEqual(page.evaluate(f"{color}('then')"), kw, name)
                if f == "v.py":
                    self.assertNotEqual(page.evaluate(f"{color}('total')"), ty, name)  # (a Python name: not the shell's colour)
                if f == "n.md":
                    self.assertEqual(page.evaluate(f"{color}('then')"), kw, name)  # (the ```bash block, as shell)

    def test_extend_selection_as_pycharm(self):
        """⌃⌥W (⌃⌥; too) extends the selection as PyCharm's Extend Selection: the word, a string's or brackets' inside,
        then the whole, the statement, the line, the document; ⌃⌥⇧W goes back the same way. In a file's editor, and in
        the input (the same editor). Sent as playwright presses it and as a Mac does (key "∑", keyCode 87)."""
        f = Path(self.work) / "extend.py"
        f.write_text("def f():\n    total = compute(alpha_beta, 'two words')\n    return total\n")
        sid = self.new_session("extend")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(f))}, {{pinned: true}}); 0")
            page.wait_for_selector("#fbody .cm-content"); page.wait_for_timeout(400)
            V = f"EDITORS.get({json.dumps(str(f))}).ed.view"
            sel = lambda: page.evaluate(f"(() => {{ const v = {V}, r = v.state.selection.main; return v.state.sliceDoc(r.from, r.to); }})()")
            at = lambda off: page.evaluate(f"(() => {{ const v = {V}; v.focus(); const i = v.state.doc.toString().indexOf('alpha_beta') + {off}; v.dispatch({{selection: {{anchor: i}}}}); }})()")
            at(3)
            seen = []
            for _ in range(12):  # (pressed till it holds the document: each press a bigger one)
                page.keyboard.press("Control+Alt+KeyW"); seen.append(sel())
                if seen[-1] == f.read_text():
                    break
            self.assertEqual(seen[:6], ["alpha_beta", "alpha_beta, 'two words'", "(alpha_beta, 'two words')", "compute(alpha_beta, 'two words')",
                                        "total = compute(alpha_beta, 'two words')", "    total = compute(alpha_beta, 'two words')"], name)
            self.assertEqual(seen[-1], f.read_text(), name)  # (at last the document)
            self.assertTrue(all(len(x) < len(y) for x, y in zip(seen, seen[1:])), (name, seen))
            page.keyboard.press("Control+Alt+Shift+KeyW"); page.keyboard.press("Control+Alt+Shift+KeyW")
            self.assertEqual(sel(), seen[-3], name)  # (back the way it came)
            for _ in range(10):
                page.keyboard.press("Control+Alt+Shift+KeyW")
            self.assertEqual(sel(), "", name)  # (back to the cursor it started from)
            # a string's inside first; and as a Mac sends it (⌃⌥W: key "∑", keyCode 87) and ⌃⌥;
            page.evaluate(f"(() => {{ const v = {V}; v.focus(); const i = v.state.doc.toString().indexOf('two words') + 5; v.dispatch({{selection: {{anchor: i}}}}); }})()")
            mac = lambda key, code, kc: page.evaluate(f"""(() => {{ const v = {V}; const e = new KeyboardEvent('keydown', {{ key: {json.dumps(key)}, code: {json.dumps(code)}, ctrlKey: true, altKey: true, bubbles: true, cancelable: true }});
              Object.defineProperty(e, 'keyCode', {{ get: () => {kc} }}); v.contentDOM.dispatchEvent(e); return e.defaultPrevented; }})()""")
            self.assertTrue(mac("∑", "KeyW", 87), name); self.assertEqual(sel(), "words", name)
            self.assertTrue(mac("…", "Semicolon", 186), name); self.assertEqual(sel(), "two words", name)
            page.keyboard.press("Control+Alt+Semicolon"); self.assertEqual(sel(), "'two words'", name)
            page.evaluate("closeFile(S.file)")
            # the input: the same editor
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(200)
            page.evaluate("input.focus(); inputEd.view.dispatch({changes: {from: 0, to: inputEd.view.state.doc.length, insert: 'please refactor parse_config now'}, selection: {anchor: 12}}); 0")
            page.keyboard.press("Control+Alt+KeyW")
            self.assertEqual(page.evaluate("(r => inputEd.view.state.sliceDoc(r.from, r.to))(inputEd.view.state.selection.main)"), "refactor", name)
            page.evaluate("inputEd.view.dispatch({changes: {from: 0, to: inputEd.view.state.doc.length, insert: ''}}); 0")

    def test_emacs_option_keys_run_on_a_mac(self):
        """(Req #67) On a Mac ⌥ with a key types a character (⌥V "√"), and CodeMirror looks an ⌥ key up by it: the
        Emacs ⌥ keys never ran. Sent as a Mac sends them (key "√", code KeyV): ⌥⇧, ⌥⇧. go to the ends, ⌥V a page up,
        ⌥B ⌥F a word, ⌥D kills one; an ⌥ key with no binding (⌥E) is left to type. (Playwright's Alt+v sends key "v".)"""
        f = Path(self.work) / "altkeys.txt"
        for name, page in self.each():
            f.write_text("".join(f"line {i} alpha beta gamma\n" for i in range(1, 81)))
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(f))}, {{pinned: true}}); 0")
            page.wait_for_selector("#fbody .cm-content"); page.wait_for_timeout(400)
            V = f"EDITORS.get({json.dumps(str(f))}).ed.view"
            if not page.evaluate("/Mac/.test(navigator.platform)"):
                self.skipTest("not a Mac")
            line = lambda: page.evaluate(f"(() => {{ const v = {V}; return v.state.doc.lineAt(v.state.selection.main.head).number; }})()")
            col = lambda: page.evaluate(f"(() => {{ const v = {V}, h = v.state.selection.main.head; return h - v.state.doc.lineAt(h).from; }})()")
            def alt(key, code, shift=False):
                return page.evaluate(f"""(() => {{ const v = {V}; v.focus();
                  const e = new KeyboardEvent('keydown', {{ key: {json.dumps(key)}, code: {json.dumps(code)}, altKey: true, shiftKey: {json.dumps(shift)}, bubbles: true, cancelable: true }});
                  v.contentDOM.dispatchEvent(e); return e.defaultPrevented; }})()""")
            at = lambda n, c=0: page.evaluate(f"(() => {{ const v = {V}; v.focus(); v.dispatch({{selection: {{anchor: v.state.doc.line({n}).from + {c}}}}}); }})()")
            at(30)
            self.assertTrue(alt("¯", "Comma", True)); self.assertEqual(line(), 1, name)
            self.assertTrue(alt("˘", "Period", True)); self.assertGreaterEqual(line(), 80, name)
            at(70); alt("√", "KeyV"); self.assertLess(line(), 70, name)  # (a page up)
            at(5, 11); alt("∫", "KeyB"); self.assertEqual(col(), 7, name)  # ("line 5 alph|a": back to the start of "alpha")
            alt("ƒ", "KeyF"); self.assertEqual(col(), 12, name)  # (to its end)
            at(5, 7); alt("∂", "KeyD")
            self.assertTrue(page.evaluate(f"{V}.state.doc.line(5).text").startswith("line 5  beta"), name)
            self.assertFalse(alt("´", "KeyE"), name)  # (no binding: left to type)
            page.evaluate("closeFile(S.file)")

    def test_editor_vertical_motion_keeps_its_column(self):
        """⌃N ⌃P (↓ ↑) in the editors keep the column, in WebKit too (CodeMirror before 6.38 put ↑ at the line's end
        there: Safari's caretPositionFromPoint), in a Markdown note (its markup hidden) and in code; with the mark set
        they extend the region."""
        for ext in ["md", "txt"]:
            f = Path(self.work) / f"vertical.{ext}"
            f.write_text("Some **bold** words in a line\nsecond plain line here\nthird line of text\n")
            for name, page in self.each():
                self.open(page)
                page.evaluate(f"openFile({json.dumps(str(f))}, {{pinned: true}}); 0")
                page.wait_for_selector("#fbody .cm-content"); page.wait_for_timeout(400)
                V = f"EDITORS.get({json.dumps(str(f))}).ed.view"
                where = lambda: page.evaluate(f"(() => {{ const v = {V}, r = v.state.selection.main, l = v.state.doc.lineAt(r.head); return [l.number, r.head - l.from, r.anchor]; }})()")
                page.evaluate(f"(() => {{ const v = {V}; v.focus(); v.dispatch({{selection: {{anchor: v.state.doc.line(2).from + 3}}}}); }})()")
                page.keyboard.press("Control+n"); self.assertEqual(where()[:2], [3, 3], (ext, name))
                page.keyboard.press("Control+p"); self.assertEqual(where()[:2], [2, 3], (ext, name))  # (not the line's end)
                page.keyboard.press("ArrowDown"); page.keyboard.press("ArrowUp"); self.assertEqual(where()[:2], [2, 3], (ext, name))
                start = page.evaluate(f"{V}.state.selection.main.head")
                page.keyboard.press("Control+Space"); page.keyboard.press("Control+n")
                self.assertEqual(where(), [3, 3, start], (ext, name))  # (the region from the mark)
                page.keyboard.press("Control+g"); page.evaluate("closeFile(S.file)")

    def test_emacs_motion_keys_are_arrows_everywhere(self):
        """⌃F ⌃B ⌃P ⌃N are → ← ↑ ↓ in the lists and trees (the left panel, Schedules); where text is edited they stay
        the editor's (the composer with text, the code editor); the empty composer's ⌃P is its ↑ (earlier requests)."""
        gid = self.group("Emacs keys")
        sid = self.session_in(gid, "emacs-a")
        sid2 = self.session_in(gid, "emacs-b")
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "an earlier request"})
        self.wait_card(sid, 1, ("completed",))
        f = Path(self.work) / "emacs.txt"
        f.write_text("one\ntwo\nthree\n")
        row = f"#plist .prow[data-k='s:{gid}:{sid}']"
        x = self.req("POST", "/api/schedules", {"when": "every 2h", "text": "a", "name": "E1", "sid": sid})[1]
        y = self.req("POST", "/api/schedules", {"when": "every 3h", "text": "b", "name": "E2", "sid": sid})[1]
        p_ = self.req("POST", "/api/schedules", {"when": "daily 9am", "text": "c", "name": "E3", "sid": sid})[1]
        self.req("POST", f"/api/schedules/{p_['id']}/update", {"enabled": False})
        try:
            for name, page in self.each():
                page.add_init_script("try { localStorage.removeItem('orbit.schedFold'); } catch (e) {}")
                self.open(page)
                # the left panel: ⌃B folds the group, ⌃F unfolds it, ⌃N ⌃P move
                page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); focusPanel()")
                page.evaluate(f"S.pcursor = 'g:' + {json.dumps(gid)}; renderLeft()")
                self.assertTrue(page.is_visible(row), name)
                page.keyboard.press("Control+b"); page.wait_for_timeout(150)
                self.assertFalse(page.query_selector(row), name)
                page.keyboard.press("Control+f"); page.wait_for_timeout(150)
                self.assertTrue(page.is_visible(row), name)
                page.keyboard.press("Control+n"); page.wait_for_timeout(100)
                first = page.evaluate("S.pcursor")
                self.assertTrue(first.startswith(f"s:{gid}:"), first)
                page.keyboard.press("Control+n"); page.keyboard.press("Control+p"); page.wait_for_timeout(100)
                self.assertEqual(page.evaluate("S.pcursor"), first)
                self.assertEqual(page.evaluate("S.filter"), "")  # (nothing typed into the filter)
                # Schedules: ⌃N to the next card, ⌃F opens a fold
                page.evaluate("openFile('orbit:schedules', { pinned: true }); 0")
                page.wait_for_selector("#xbody .scard")
                page.evaluate(f"XV.cur = {json.dumps(x['id'])}; renderX(); document.querySelector('#xbody').focus(); 0")
                ks = page.evaluate("XV.rows.map(r => r.k)")
                page.keyboard.press("Control+n")
                self.assertEqual(page.evaluate("XV.cur"), ks[ks.index(x["id"]) + 1])
                page.evaluate("XV.cur = 'fold:off'; renderX(); document.querySelector('#xbody').focus(); 0")
                page.keyboard.press("Control+f")
                page.wait_for_selector(f"#xbody .scard[data-xk='{p_['id']}']", timeout=5000)
                # the composer: empty, ⌃P is ↑ (its earlier requests); with text, ⌃B is the text area's own
                page.evaluate(f"switchTo({json.dumps(sid)}); 0")
                page.wait_for_timeout(400)
                page.evaluate("input.value = ''; input.focus(); 0")
                page.keyboard.press("Control+p")
                page.wait_for_function("() => modal && modal.kind === 'bell'", timeout=5000)
                page.keyboard.press("Escape")
                page.evaluate("input.value = 'abc'; input.focus(); inputEd.view.dispatch({ selection: { anchor: 3 } }); 0")
                page.keyboard.press("Control+b")  # (the composer is an editor: its own ⌃B moves the caret)
                self.assertEqual(page.evaluate("inputEd.view.state.selection.main.head"), 2, name)
                self.assertFalse(page.evaluate("!!modal"))
                # the code editor: ⌃N is its own line down
                page.evaluate(f"openFile({json.dumps(str(f))}, {{pinned: true}}); 0")
                page.wait_for_function(f"() => EDITORS.get({json.dumps(str(f))}) && EDITORS.get({json.dumps(str(f))}).ed", timeout=8000)
                page.evaluate(f"(() => {{ const v = EDITORS.get({json.dumps(str(f))}).ed.view; v.focus(); v.dispatch({{selection: {{anchor: 0}}}}); }})()")
                page.keyboard.press("Control+n")
                self.assertEqual(page.evaluate(f"(() => {{ const v = EDITORS.get({json.dumps(str(f))}).ed.view; return v.state.doc.lineAt(v.state.selection.main.head).number; }})()"), 2, name)
        finally:
            for it in list(self.desk.scheduler.items):
                self.desk.scheduler.delete(it["id"])

    def test_a_folders_menu_makes_folders_and_sessions(self):
        """The Files tree's folder menu: New file, New folder, New session here (the dialog with that folder), Open in
        Terminal, Copy relative path."""
        base = Path(self.work) / "menu-dir"
        base.mkdir(exist_ok=True)
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"folderMenu({json.dumps(str(base))}, {{ at: {{ x: 300, y: 200 }} }}); 0")
            page.wait_for_selector(".menu .row")
            page.screenshot(path=f"/tmp/orbit-foldermenu-{name}.png", clip={"x": 250, "y": 150, "width": 360, "height": 420})
            labels = page.eval_on_selector_all(".menu .row .lbl", "els => els.map(e => e.textContent)")
            for want in ("New file…", "New folder…", "New session here…", "Open in Terminal", "Copy path", "Open in Finder"):
                self.assertIn(want, labels, name)
            page.click(".menu >> text=New folder…")
            page.wait_for_selector(".dialog input")
            page.fill(".dialog input", f"made-{name}")
            page.keyboard.press("Enter")
            for _ in range(50):
                if (base / f"made-{name}").is_dir():
                    break
                page.wait_for_timeout(100)
            self.assertTrue((base / f"made-{name}").is_dir(), name)
            page.evaluate(f"folderMenu({json.dumps(str(base))}, {{ at: {{ x: 300, y: 200 }} }}); 0")
            page.click(".menu >> text=New session here…")
            page.wait_for_selector(".dialog")
            page.wait_for_timeout(300)
            cwd = page.evaluate("[...document.querySelectorAll('.dialog input')].map(i => i.value).find(v => v.includes('menu-dir'))")
            self.assertTrue(cwd and cwd.rstrip("/").endswith("menu-dir"), (name, cwd))
            page.keyboard.press("Escape")
            # another machine's folder: that machine and its path written as there
            self.assertEqual(page.evaluate("(() => { let got; const old = newSession; newSession = (g, p) => { got = p; }; newSessionIn('/@gpu-box/home/me/proj'); newSession = old; return got; })()"),
                             {"machine": "gpu-box", "cwd": "~/proj"})

    def test_the_files_tree_is_a_file_manager(self):
        """The Files tab: ⌥W copy · ⌃W cut · ⌃Y paste into the cursor's folder; a file dragged onto a folder moves there; a
        closed folder held under a drag opens. (The Mac's clipboard is replaced: the user's is never touched.)"""
        from orbit.workspace import transfer
        old = transfer._jxa
        transfer._jxa = lambda script, args=None: {"count": 1, "paths": []} if args is None else {"count": 2}
        top = Path(self.work) / "fm"
        sid = None
        try:
            for name, page in self.each():
                d = top / name
                (d / "box").mkdir(parents=True, exist_ok=True)
                (d / "shut" / "inner").mkdir(parents=True, exist_ok=True)
                (d / "a.txt").write_text("A")
                (d / "b.txt").write_text("B")
                code, s = self.req("POST", "/api/sessions", {"cwd": str(d), "name": f"fm-{name}"})
                self.assertEqual(code, 200, s)
                self.open(page)
                page.evaluate(f"switchTo({json.dumps(s['id'])}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel(); 0")
                root = str(d)
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|a.txt')", timeout=8000)
                go = lambda k: page.evaluate(f"S.pcursor = {json.dumps(k)}; renderLeft(); focusPanel(); 0")
                # ⌥W on a.txt, ⌃Y on box: a copy in box
                go(f"f:{root}|a.txt"); page.keyboard.press("Alt+w")
                go(f"d:{root}|box"); page.keyboard.press("Control+y")  # (box is empty: the tree shows empty folders too)
                self.wait_disk(d / "box" / "a.txt")
                self.assertTrue((d / "a.txt").exists())
                # ⌃W on b.txt (dimmed), ⌃Y on box: moved
                go(f"f:{root}|b.txt"); page.keyboard.press("Control+w")
                page.wait_for_selector(".prow.cutrow")
                go(f"d:{root}|box"); page.keyboard.press("Control+y")
                self.wait_disk(d / "box" / "b.txt")
                self.wait_gone(d / "b.txt")
                # a drag: a.txt held over the closed folder "shut" opens it, dropped in its "inner": moved there
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|a.txt') && !PROWS.some(r => r.k === 'f:{root}|b.txt')", timeout=8000)
                page.evaluate(f"""(() => {{
                  const el = k => [...plist.querySelectorAll('.prow[data-k]')].find(x => x.dataset.k === k);
                  window.__dt = new DataTransfer();
                  el('f:{root}|a.txt').dispatchEvent(new DragEvent('dragstart', {{ bubbles: true, dataTransfer: window.__dt }}));
                  el('d:{root}|shut').dispatchEvent(new DragEvent('dragover', {{ bubbles: true, cancelable: true, dataTransfer: window.__dt }}));
                }})(); 0""")
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'd:{root}|shut/inner')", timeout=3000)  # (it opened)
                page.evaluate(f"""(() => {{
                  const t = [...plist.querySelectorAll('.prow[data-k]')].find(x => x.dataset.k === 'd:{root}|shut/inner');
                  t.dispatchEvent(new DragEvent('dragover', {{ bubbles: true, cancelable: true, dataTransfer: window.__dt }}));
                  t.dispatchEvent(new DragEvent('drop', {{ bubbles: true, cancelable: true, dataTransfer: window.__dt }}));
                }})(); 0""")
                self.wait_disk(d / "shut" / "inner" / "a.txt")
                self.wait_gone(d / "a.txt")
                self.assertEqual(sorted(os.listdir(d / "box")), ["a.txt", "b.txt"])
                if name == "chromium":
                    page.screenshot(path="/tmp/orbit-files-manager.png", clip={"x": 0, "y": 0, "width": 420, "height": 700})
        finally:
            transfer._jxa = old

    def test_the_files_tree_selects_many(self):
        """Multi-select in the Files tab: ⌘-click two files, drag them (a real mouse drag) onto a folder: both move; ⇧↓
        selects from the cursor, ⌥W ⌃Y copies them; ⌘⌫ sends the selection to the Trash (the test's own)."""
        from orbit.workspace import files as wfiles, transfer
        old_jxa, old_trash = transfer._jxa, wfiles.trash
        transfer._jxa = lambda script, args=None: {"count": 1, "paths": []} if args is None else {"count": 2}
        trash = Path(self.work) / "trash-many"; trash.mkdir(exist_ok=True)
        wfiles.trash = lambda p: os.rename(wfiles._abs(p), trash / f"{time.time_ns()}-{os.path.basename(p)}")
        try:
            for name, page in self.each():
                d = Path(self.work) / "many" / name
                (d / "box").mkdir(parents=True, exist_ok=True); (d / "copies").mkdir(exist_ok=True)
                for f in ("c.txt", "d.txt", "e.txt", "f.txt", "g.txt"):
                    (d / f).write_text(f)
                s = self.req("POST", "/api/sessions", {"cwd": str(d), "name": f"many-{name}"})[1]
                self.open(page)
                page.evaluate(f"switchTo({json.dumps(s['id'])}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel(); 0")
                root = str(d)
                row = lambda f: page.locator(f".prow[data-k='f:{root}|{f}']")
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|c.txt')", timeout=8000)
                row("c.txt").click(modifiers=["Meta"]); row("d.txt").click(modifiers=["Meta"])
                self.assertEqual(page.evaluate("FSEL.keys.size"), 2, name)
                self.assertEqual(page.locator(".prow.msel").count(), 2)
                row("c.txt").drag_to(page.locator(f".prow[data-k='d:{root}|box']"))  # (a real drag: the browser's own)
                self.wait_disk(d / "box" / "c.txt"); self.wait_disk(d / "box" / "d.txt")
                self.wait_gone(d / "c.txt"); self.wait_gone(d / "d.txt")
                # ⇧↓ from e.txt: e and f, copied into copies
                page.wait_for_function(f"() => !PROWS.some(r => r.k === 'f:{root}|c.txt') && PROWS.some(r => r.k === 'f:{root}|e.txt')", timeout=8000)
                page.evaluate(f"S.pcursor = 'f:{root}|e.txt'; renderLeft(); focusPanel(); 0")
                page.keyboard.press("Shift+ArrowDown")
                self.assertEqual(sorted(page.evaluate("[...FSEL.keys.values()].map(p => p.split('/').pop())")), ["e.txt", "f.txt"])
                page.keyboard.press("Alt+w")
                page.evaluate(f"S.pcursor = 'd:{root}|copies'; renderLeft(); focusPanel(); 0")
                page.keyboard.press("Control+y")
                self.wait_disk(d / "copies" / "e.txt"); self.wait_disk(d / "copies" / "f.txt")
                self.assertTrue((d / "e.txt").exists())
                # ⌘⌫ on a selection of two: one question, both to the Trash
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|g.txt')", timeout=8000)
                page.evaluate(f"selClear(); S.pcursor = 'f:{root}|f.txt'; renderLeft(); focusPanel(); 0")
                page.keyboard.press("Shift+ArrowDown")
                page.keyboard.press("Meta+Backspace")
                page.wait_for_selector(".dialog")
                self.assertIn("2 items", page.inner_text(".dialog .title"))
                page.click(".dialog [data-ok]")
                self.wait_gone(d / "f.txt"); self.wait_gone(d / "g.txt")
                self.assertTrue((d / "e.txt").exists())
                # ⌃D: the row to the Trash (asked first), in the filter too when the caret is at its end
                page.wait_for_function(f"() => !PROWS.some(r => r.k === 'f:{root}|g.txt')", timeout=8000)
                page.evaluate(f"S.filter = 'e.tx'; S.filterPos = 4; renderLeft(); S.pcursor = 'f:{root}|e.txt'; renderLeft(); focusPanel(); 0")
                page.keyboard.press("Control+d")
                page.wait_for_selector(".dialog")
                self.assertIn("e.txt", page.inner_text(".dialog .title"))
                page.click(".dialog [data-ok]")
                self.wait_gone(d / "e.txt")
                page.evaluate("S.filter = ''; renderLeft()")
                # and in the Notes tab
                n = self.req("POST", "/api/notes/create", {"name": f"Doomed {name}"})[1]["path"]
                page.evaluate("setPanelTab('notes'); focusPanel(); 0")
                page.wait_for_function(f"() => PROWS.some(r => r.rel === {json.dumps(f'Doomed {name}.md')})", timeout=8000)
                page.evaluate(f"S.pcursor = PROWS.find(r => r.rel === {json.dumps(f'Doomed {name}.md')}).k; renderLeft(); focusPanel(); 0")
                page.keyboard.press("Control+d")
                page.wait_for_selector(".dialog")
                page.click(".dialog [data-ok]")
                self.wait_gone(n)
        finally:
            transfer._jxa, wfiles.trash = old_jxa, old_trash

    def test_ctrl_g_cancels_like_esc(self):
        """⌃G is Esc (Emacs keyboard-quit): it closes a menu and a dialog, clears the Files selection; in an editor it is
        the editor's own (the selection dropped, the keyboard kept)."""
        d = Path(self.work) / "ctrlg"
        d.mkdir(exist_ok=True)
        for f in ("one.txt", "two.txt"):
            (d / f).write_text("line one\nline two\n")
        s = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "ctrl-g"})[1]
        root, f = str(d), str(d / "one.txt")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"folderMenu({json.dumps(root)}, {{ at: {{ x: 300, y: 200 }} }}); 0")
            page.wait_for_selector(".menu .row")
            page.keyboard.press("Control+g")
            page.wait_for_function("() => !document.querySelector('.menu')", timeout=3000)
            page.evaluate(f"newFolderIn({json.dumps(root)}); 0")
            page.wait_for_selector(".dialog input")
            page.fill(".dialog input", "never-made")
            page.keyboard.press("Control+g")
            page.wait_for_function("() => !document.querySelector('.dialog')", timeout=3000)
            self.assertFalse((d / "never-made").exists(), name)
            # the Files selection
            page.evaluate(f"switchTo({json.dumps(s['id'])}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel(); 0")
            page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|one.txt')", timeout=8000)
            page.locator(f".prow[data-k='f:{root}|one.txt']").click(modifiers=["Meta"])
            page.locator(f".prow[data-k='f:{root}|two.txt']").click(modifiers=["Meta"])
            self.assertEqual(page.evaluate("FSEL.keys.size"), 2)
            page.keyboard.press("Control+g")
            self.assertEqual(page.evaluate("FSEL.keys.size"), 0, name)
            # an editor: its own ⌃G (the selection dropped), the keyboard stays there
            page.evaluate(f"openFile({json.dumps(f)}, {{pinned: true}}); 0")
            page.wait_for_function(f"() => EDITORS.get({json.dumps(f)}) && EDITORS.get({json.dumps(f)}).ed", timeout=8000)
            page.evaluate(f"(() => {{ const v = EDITORS.get({json.dumps(f)}).ed.view; v.focus(); v.dispatch({{selection: {{anchor: 0, head: 8}}}}); }})()")
            page.keyboard.press("Control+g")
            self.assertEqual(page.evaluate(f"(() => {{ const m = EDITORS.get({json.dumps(f)}).ed.view.state.selection.main; return m.empty; }})()"), True, name)
            self.assertTrue(page.evaluate("!!(document.activeElement && document.activeElement.closest('.cm-editor'))"), name)

    def test_fork_to_opens_a_dialog(self):
        """The session menu's Fork to… opens the New session dialog as a fork: its name, folder and harness the
        source's; another folder makes a hand-over there (the new session reads the turns written for it)."""
        src = self.new_session("fork-src")
        self.req("POST", f"/api/sessions/{src['id']}/send", {"text": "the first request"})
        self.wait_card(src["id"], 1, ("completed",))
        for name, page in self.each():
            other = Path(self.work) / f"fork-dest-{name}"
            other.mkdir(exist_ok=True)
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(src['id'])}); tabMenu({json.dumps(src['id'])}, {{ at: {{ x: 400, y: 120 }} }}); 0")
            page.click(".menu >> text=Fork to…")
            page.wait_for_selector(".dialog .title")
            self.assertIn("Fork “fork-src” to", page.inner_text(".dialog .title"))
            vals = page.evaluate("[...document.querySelectorAll('.dialog input')].map(i => i.value)")
            self.assertIn("fork-src (fork)", vals)
            folder = page.locator(".dialog input").nth(1) if "fork-src (fork)" == vals[0] else None
            cwd_i = vals.index(next(v for v in vals if v.rstrip("/").endswith("work")))
            box = page.locator(".dialog input").nth(cwd_i)
            box.fill(str(other))
            page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => !document.querySelector('.dialog')", timeout=8000)
            page.wait_for_function(f"() => S.current && S.sessions.get(S.current) && S.sessions.get(S.current).name === 'fork-src (fork)' && S.current !== {json.dumps(src['id'])}", timeout=8000)
            new = page.evaluate("S.current")
            c = self.wait_card(new, 1, ("completed",))
            self.assertIn("handover", c["text"])
            self.assertEqual(os.path.realpath(self.desk.get(new).cwd), os.path.realpath(other))
            if name == "chromium":
                page.evaluate(f"tabMenu({json.dumps(src['id'])}, {{ at: {{ x: 400, y: 120 }} }}); 0")
                page.click(".menu >> text=Fork to…")
                page.wait_for_selector(".dialog .title")
                page.screenshot(path="/tmp/orbit-forkto.png")
                page.keyboard.press("Escape")

    def test_a_fork_shows_its_hand_over_at_once(self):
        """Fork to… another harness that is slow to come up (OpenCode, 3 s): the new session shows its first request
        (the hand-over) as soon as the dialog closes, "Starting OpenCode…" on it until the harness is up, then its
        answer. Its card came before the fork's answer did; the page took the session as having none (2026-12-19)."""
        env = {"ORBIT_OPENCODE_BIN": f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).parent / 'fake_opencode.py'))}",
               "ORBIT_OPENCODE_DB": str(Path(self.tmp.name) / "opencode" / "opencode.db"), "FAKE_OPENCODE_BOOT": "3"}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in saved.items()])
        src = self.new_session("slow-fork-src")
        self.req("POST", f"/api/sessions/{src['id']}/send", {"text": "the first request"})
        self.wait_card(src["id"], 1, ("completed",))
        for name, page in self.each():
            other = Path(self.work) / f"slow-fork-{name}"
            other.mkdir(exist_ok=True)
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(src['id'])}); newSession(undefined, {{ fork: {json.dumps(src['id'])} }}); 0")
            page.wait_for_selector(".dialog .title")
            box = page.locator(".dialog input").nth(1)
            box.fill(str(other))
            page.get_by_role("button", name="Claude Code", exact=True).click()
            page.locator(".menu >> text=OpenCode").first.click()
            t0 = time.time()
            page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => !document.querySelector('.dialog')", timeout=8000)
            page.wait_for_function(f"() => S.current && S.current !== {json.dumps(src['id'])}", timeout=8000)
            new = page.evaluate("S.current")
            page.wait_for_selector("#cards .card .ans .cur", timeout=2500)
            self.assertLess(time.time() - t0, 2.9, name)  # (before the harness is up)
            self.assertIn("Starting OpenCode", page.inner_text("#cards .card .ans .head"), name)
            self.assertIn("handover", page.inner_text("#cards .card .req"), name)
            self.wait_card(new, 1, ("completed",), timeout=20)
            page.wait_for_function("() => /Done/.test(document.querySelector('#cards .card .ans .head').innerText)", timeout=5000)
            self.assertNotIn("Starting", page.inner_text("#cards .card .ans .head"), name)

    def test_a_click_in_the_left_panel_keeps_the_keyboard_there(self):
        """A click on a row of the left panel opens it (a file: beside) and the keyboard stays in the panel (↓ moves
        there); a double-click goes into what it opened (the session's input, the file's editor in the main pane)."""
        gid = self.group("Clicks")
        a, b = self.session_in(gid, "click-a"), self.session_in(gid, "click-b")
        d = Path(self.work) / "clicks"; d.mkdir(exist_ok=True); (d / "k.txt").write_text("one\ntwo\n"); (d / "l.txt").write_text("x")
        files_sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "click-files"})[1]["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); 0")
            page.evaluate(f"switchGroup({json.dumps(gid)}); renderLeft(); 0")
            row = f"#plist .prow[data-k='s:{gid}:{b}']"
            page.wait_for_selector(row)
            page.click(row)
            page.wait_for_function(f"() => S.current === {json.dumps(b)}", timeout=5000)
            self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "plist", name)
            before = page.evaluate("S.pcursor")
            page.keyboard.press("ArrowUp")
            self.assertNotEqual(page.evaluate("S.pcursor"), before)  # (the key went to the panel)
            page.dblclick(row)
            page.wait_for_timeout(300)
            self.assertNotEqual(page.evaluate("document.activeElement && document.activeElement.id"), "plist", name)
            # the Files tab: a click opens the file, the keyboard stays; a double-click goes into its editor
            page.evaluate(f"switchTo({json.dumps(files_sid)}); setPanelTab('files'); focusPanel(); 0")
            frow = f"#plist .prow[data-k='f:{d}|k.txt']"
            page.wait_for_selector(frow)
            page.click(frow)  # (shown beside: test_a_file_clicked_in_the_tree_shows_beside)
            page.wait_for_function(f"() => S.side && S.side.path === {json.dumps(str(d / 'k.txt'))}", timeout=5000)
            self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "plist", name)
            page.dblclick(frow)
            page.wait_for_function(f"() => S.file === {json.dumps(str(d / 'k.txt'))}", timeout=5000)
            page.wait_for_function("() => !!(document.activeElement && document.activeElement.closest && document.activeElement.closest('.cm-editor'))", timeout=5000)

    def test_the_files_tree_answers_the_mouse_and_keeps_its_scroll(self):
        """A click opens a folder even from the composer (the panel taking the keyboard redrew the rows under the
        press: the click hit none), and while the panel redraws during the press (an agent's step); a double-click
        leaves it open. The tree scrolled away from its cursor stays there through redraws; a key brings the cursor back."""
        d = Path(self.work) / "mouse-tree"
        for i in range(70):
            (d / f"f{i:02d}.txt").parent.mkdir(parents=True, exist_ok=True); (d / f"f{i:02d}.txt").write_text("x")
        for n in ("alpha", "beta", "gamma"):
            (d / n).mkdir(exist_ok=True); (d / n / "inside.txt").write_text("i")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "mouse-tree"})[1]["id"]
        root = str(d)
        is_open = lambda page, n: page.evaluate(f"PROWS.some(r => r.k === {json.dumps(f'f:{root}|{n}/inside.txt')})")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('files'); 0")
            page.wait_for_function(f"() => PROWS.some(r => r.k === 'd:{root}|alpha')", timeout=8000)
            row = lambda n: f"#plist .prow[data-k='d:{root}|{n}']"
            page.evaluate("focusMain()")  # (the keyboard in the composer: the click moves it to the panel)
            page.click(row("alpha"))
            page.wait_for_timeout(150)
            self.assertTrue(is_open(page, "alpha"), name)
            box = page.locator(row("beta")).bounding_box()  # a redraw during the press
            page.mouse.move(box["x"] + 40, box["y"] + box["height"] / 2); page.mouse.down()
            page.evaluate("renderLeft()"); page.mouse.up()
            page.wait_for_timeout(150)
            self.assertTrue(is_open(page, "beta"), name)
            page.dblclick(row("gamma"))
            page.wait_for_timeout(250)
            self.assertTrue(is_open(page, "gamma"), name)
            # scrolled away from the cursor: redraws keep the place
            page.evaluate(f"S.pcursor = {json.dumps(f'd:{root}|alpha')}; renderLeft(); plist.scrollTop = plist.scrollHeight; 0")
            y = page.evaluate("plist.scrollTop")
            self.assertGreater(y, 200, name)
            page.evaluate(f"renderLeft(); refreshTree({json.dumps(root)}, true); 0")
            page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("plist.scrollTop"), y, name)
            page.evaluate("focusPanel()"); page.keyboard.press("ArrowDown")  # (a key: the cursor in view again)
            page.wait_for_timeout(100)
            self.assertLess(page.evaluate("plist.scrollTop"), y, name)

    def test_a_file_clicked_in_the_tree_shows_beside(self):
        """A click on a file in the Files panel shows it beside, a preview (the next click takes its place), the
        session staying in front and the keyboard in the panel; a double-click on the side tab keeps it; a double-click
        on the row opens it in the main pane (its preview beside gone). Side tabs wear their main tab's marks and have
        a menu. ⌘P's Sessions lists the groups; ⌘R names each tab's group and lists the group after its latest tab."""
        gid = self.group("Beside files")
        other = self.group("Elsewhere grp")
        d = Path(self.work) / "beside"
        d.mkdir(exist_ok=True)
        for n in ("one.py", "two.md", "three.txt"):
            (d / n).write_text(n + "\n")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "beside-s", "group": gid})[1]["id"]
        osid = self.session_in(other, "elsewhere-s")
        row = lambda n: f"#plist .prow[data-k='f:{d}|{n}']"
        tabs = "[...document.querySelectorAll('#sidetabs .stab')].map(t => t.querySelector('.nm').innerText.trim() + (t.classList.contains('preview') ? '*' : ''))"
        for name, page in self.each():
            page.add_init_script("try { localStorage.removeItem('orbit.recent'); } catch (e) {}")
            self.req("POST", f"/api/sessions/{sid}/side", {"op": "clear"})  # (the server's: the last browser's gone)
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(other)}); switchTo({json.dumps(osid)}); 0")
            page.wait_for_timeout(200)
            page.evaluate(f"switchGroup({json.dumps(gid)}); switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusMain(); 0")
            page.wait_for_selector(row("one.py"))
            page.click(row("one.py"))
            page.wait_for_function("() => S.side && S.side.path && S.side.path.endsWith('one.py')", timeout=5000)
            self.assertEqual(page.evaluate("[S.file, S.current]"), [None, sid], name)  # (the session stays in front)
            page.wait_for_timeout(600)  # (the frame loaded: the keyboard still in the panel)
            self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "plist", name)
            self.assertEqual(page.evaluate(tabs), ["one.py*"], name)
            page.click(row("two.md"))
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate(tabs), ["two.md*"], name)  # (in the preview's place)
            page.dblclick("#sidetabs .stab")
            page.wait_for_timeout(200)
            page.click(row("three.txt"))
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate(tabs), ["two.md", "three.txt*"], name)
            self.assertTrue(page.evaluate("!!document.querySelector('#sidetabs .stab .fi *')"), name)  # (its file mark)
            page.click("#sidetabs .stab.active", button="right")
            page.wait_for_selector(".menu >> text=Open as a main tab")
            page.keyboard.press("Escape")
            page.dblclick(row("one.py"))
            page.wait_for_function(f"() => S.file === {json.dumps(str(d / 'one.py'))}", timeout=5000)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(200)
            page.evaluate("openSide({ kind: 'session', sid: " + json.dumps(osid) + " }, { focus: false })")
            page.wait_for_timeout(200)
            self.assertTrue(page.evaluate("!!document.querySelector('#sidetabs .stab.active .smark .hlogo')"), name)  # (a session's mark: its agent, its state on it)
            # ⌘P: the groups among the sessions; chosen, that group in front
            page.evaluate("openFinder('Sessions')")
            page.wait_for_selector(".finder .frow")
            self.assertIn("group", page.inner_text(".finder .flist .frow"), name)  # (groups first)
            self.assertTrue(page.evaluate("!!document.querySelector('.finder .frow .gi .gicon')"), name)  # (a group's mark)
            self.assertTrue(page.evaluate("!!document.querySelector('.finder .frow .smark .hlogo')"), name)  # (a session: its agent, its state on it)
            page.keyboard.type("Elsewhere grp")
            page.wait_for_timeout(200)
            first = page.inner_text(".finder .flist .frow")
            self.assertIn("group", first, name)
            page.keyboard.press("Enter")
            page.wait_for_function(f"() => S.group === {json.dumps(other)} && S.current === {json.dumps(osid)}", timeout=3000)
            # ⌘R: the tab's group named, and the group itself after it
            page.evaluate("openRecent()")
            page.wait_for_selector(".finder .frow")
            rows = page.evaluate("[...document.querySelectorAll('.finder .frow')].map(r => r.innerText.replace(/\\s+/g, ' '))")
            self.assertTrue(any("Beside files" in r and "group" in r for r in rows), rows)
            self.assertIn("group", rows[0])  # (groups first)
            page.keyboard.press("Escape")
            page.click("#grouppill .gcaret")  # the group menu: each group with its mark, as in the Groups panel
            page.wait_for_selector(".menu .row .mic .gicon")
            page.keyboard.press("Escape")
            page.evaluate(f"closeGroupTab({{gid: {json.dumps(gid)}, path: {json.dumps(str(d / 'one.py'))}}})")
            page.wait_for_timeout(300)
        for s_ in (sid, osid):  # (the tests after this one see the panel as before)
            self.req("POST", f"/api/sessions/{s_}/close")
        for g in (gid, other):
            self.req("POST", f"/api/groups/{g}/delete")

    def test_a_filtered_files_tree_is_still_a_tree(self):
        """Filtering the Files panel keeps the tree: the matches under their folders, each folder on the way open, the
        rest gone; a folder matched by its name too; the cursor on the best match (⏎ opens it); a folder folded while
        filtering stays folded until the filter changes, and the tree without a filter is as it was."""
        d = Path(self.work) / "ftree"
        for rel in ("src/ui/fileops.js", "src/ui/left.js", "src/server/handler.py", "docs/fileops-notes.md", "tests/unit/test_x.py", "assets/fileopsicons/a.png"):
            (d / rel).parent.mkdir(parents=True, exist_ok=True); (d / rel).write_text("x")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "ftree"})[1]["id"]
        root = str(d)
        rows = "PROWS.filter(r => r.root === %s).map(r => r.kind[0] + ':' + (r.rel || '') + (r.open ? '+' : '') + '@' + r.depth)" % json.dumps(root)
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel(); 0")
            page.wait_for_function(f"() => PROWS.some(r => r.k === 'd:{root}|src')", timeout=8000)
            page.evaluate("S.filter = 'fileops'; renderLeft()")
            got = page.evaluate(rows)
            self.assertEqual(got, ["r:+@0", "d:assets+@1", "d:assets/fileopsicons+@2", "f:assets/fileopsicons/a.png@3", "d:docs+@1",
                                   "f:docs/fileops-notes.md@2", "d:src+@1", "d:src/ui+@2", "f:src/ui/fileops.js@3"], name)
            self.assertEqual(page.evaluate("S.pcursor"), f"f:{root}|src/ui/fileops.js", name)  # (the best match)
            self.assertIn("<b>", page.inner_html(f"#plist .prow[data-k='f:{root}|src/ui/fileops.js'] .nm"), name)
            page.evaluate(f"S.pcursor = 'd:{root}|src'; renderLeft()"); page.keyboard.press("ArrowLeft")  # folded, in this filtered tree
            self.assertNotIn("f:src/ui/fileops.js@3", page.evaluate(rows), name)
            self.assertIn("d:src@1", page.evaluate(rows), name)
            page.evaluate("S.filter = ''; renderLeft()")  # no filter: the tree as it was (src never opened by hand)
            self.assertIn("d:src@1", page.evaluate(rows), name)
            self.assertNotIn("d:src/ui@2", page.evaluate(rows), name)

    def test_the_week_note_is_empty_and_its_title_is_its_name(self):
        """⌘⇧D: this week's note, empty; its title (its name) above the text and apart from it (⌘A in the text never
        takes it); edited, the file is renamed, and ⌘⇧D still opens it."""
        info = self.req("POST", "/api/notes/week")[1]
        start = info["path"]
        for name, page in self.each():
            self.open(page)
            page.wait_for_function("() => !!S.vault && !!JOURNAL.folder", timeout=5000)
            page.evaluate("weekNote()")
            page.wait_for_selector("#fbody .host:not([hidden]) .ntitle")
            cur = page.evaluate("S.file")
            self.assertEqual(page.input_value("#fbody .host:not([hidden]) .ntitle"), Path(cur).stem, name)
            self.assertEqual(page.evaluate("EDITORS.get(S.file).ed.getDoc()"), "", name)  # (empty: no day headings)
            page.evaluate("EDITORS.get(S.file).ed.focus()")
            page.keyboard.type("plans")
            page.keyboard.press("Meta+a")
            page.keyboard.type("only this")  # (⌘A took the text, not the title)
            self.assertEqual(page.input_value("#fbody .host:not([hidden]) .ntitle"), Path(cur).stem, name)
            page.fill("#fbody .host:not([hidden]) .ntitle", f"Launch week {name}")
            page.press("#fbody .host:not([hidden]) .ntitle", "Enter")
            want = str(Path(cur).with_name(f"Launch week {name}.md"))
            page.wait_for_function(f"() => S.file === {json.dumps(want)}", timeout=5000)
            self.wait_disk(want)
            self.assertFalse(Path(cur).exists(), name)
            page.wait_for_timeout(1800)  # (saved)
            self.assertEqual(Path(want).read_text(), "only this", name)
            page.evaluate("closeFile(S.file)"); page.wait_for_timeout(200)
            page.evaluate("weekNote()")  # still this week's
            page.wait_for_function(f"() => S.file === {json.dumps(want)}", timeout=5000)
            page.evaluate("closeFile(S.file)")
            Path(want).write_text(""); os.rename(want, start)  # (the next browser starts as this one did)

    def test_recent_has_the_folders_opened_from_open(self):
        """A folder opened from ⌘P (Files & Folders) is in ⌘R; chosen there, the Files panel on it again. Moving
        through the Files panel adds none."""
        d = Path(self.work) / "recent-folders"
        (d / "deep" / "pkgfold").mkdir(parents=True, exist_ok=True); (d / "deep" / "pkgfold" / "a.py").write_text("a")
        (d / "other").mkdir(exist_ok=True); (d / "other" / "b.py").write_text("b")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "recent-folders"})[1]["id"]
        k = f"d:{os.path.realpath(d)}|deep/pkgfold"
        for name, page in self.each():
            page.add_init_script("try { localStorage.removeItem('orbit.recent'); } catch (e) {}")
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); openFinder('Files & Folders')")
            page.wait_for_timeout(600)
            page.fill(".finder .fq", "pkgfold"); page.wait_for_timeout(300)
            page.press(".finder .fq", "Enter")
            page.wait_for_function(f"() => S.pcursor === {json.dumps(k)}", timeout=5000)
            page.evaluate(f"S.pcursor = {json.dumps(f'd:{os.path.realpath(d)}|other')}; renderLeft(); openRow(prow())")  # (moving in the panel: none)
            page.evaluate("focusMain(); openRecent()")
            page.wait_for_selector(".finder .frow")
            rows = page.evaluate("[...document.querySelectorAll('.finder .frow')].map(r => r.innerText.replace(/\\s+/g, ' '))")
            self.assertTrue(any(r.startswith("pkgfold") and "folder" in r for r in rows), rows)
            self.assertFalse(any(r.startswith("other ") for r in rows), rows)
            page.fill(".finder .fq", "pkgfold"); page.wait_for_timeout(200)
            page.press(".finder .fq", "Enter")
            page.wait_for_function(f"() => S.pcursor === {json.dumps(k)} && document.activeElement.id === 'plist'", timeout=5000)

    def test_a_pasted_image_goes_into_attachments_beside_the_document(self):
        """An image (or any file) pasted or dropped into a Markdown document: into the attachments folder beside it,
        linked from it; a wiki link to an attachment opens it, never a new note."""
        d = Path(self.work) / "paste-doc"; d.mkdir(exist_ok=True)
        doc = d / "README.md"; doc.write_text("# Readme\n")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(doc))}, {{pinned: true}})")
            page.wait_for_function("() => EDITORS.get(S.file) && EDITORS.get(S.file).ed", timeout=5000)
            page.evaluate(f"""dropIntoEditor(S.file, null, [{{ file: new File([new Uint8Array([137,80,78,71,13,10,26,10,{len(name)}])], "shot-{name}.png", {{ type: "image/png" }}) }},
                                                      {{ file: new File(["%PDF-1.4"], "spec {name}.pdf", {{ type: "application/pdf" }}) }}])""")
            page.wait_for_function(f"() => EDITORS.get(S.file).ed.getDoc().includes('attachments/shot-{name}.png')", timeout=5000)
            text = page.evaluate("EDITORS.get(S.file).ed.getDoc()")
            self.assertIn(f"[spec {name}.pdf](<attachments/spec {name}.pdf>)", text, name)
            self.assertTrue((d / "attachments" / f"shot-{name}.png").exists(), name)
            self.assertTrue((d / "attachments" / f"spec {name}.pdf").exists(), name)
            # in the vault: a wiki link to an image opens it (no "x.png.md" note made)
            vault = Path(page.evaluate("S.vault"))
            n = self.req("POST", "/api/notes/create", {"name": f"Pics {name}"})[1]["path"]
            r = self.req("POST", "/api/attach", {"doc": n, "name": f"wiki-{name}.png", "data": "iVBORw0KGgo="})[1]
            page.evaluate(f"openWiki({json.dumps(f'wiki-{name}.png')}, {json.dumps(n)})")
            page.wait_for_function(f"() => S.file === {json.dumps(r['path'])}", timeout=5000)
            self.assertFalse(any(vault.rglob(f"wiki-{name}.png.md")), name)
            page.evaluate(f"openWiki('missing-{name}.png', {json.dumps(n)})"); page.wait_for_timeout(300)
            self.assertFalse(any(vault.rglob(f"missing-{name}.png.md")), name)

    def test_a_formula_is_not_styled_by_orbit(self):
        """KaTeX names its atoms .mopen .mrel .mbin …: no rule of Orbit's styles them (the Calendar's meeting panel was
        .mopen / .mrel: every ( and = of a formula became a grey flex box, 138 px in)."""
        for name, page in self.each():
            self.open(page)
            got = page.evaluate("""() => {
              const d = document.createElement('div'); d.className = 'md'; document.querySelector('#conv').append(d);
              d.innerHTML = renderMd('$$mix = \\text{RMSNorm}(\\text{shuffle}(tokens) + tokens)$$');
              const out = [...d.querySelectorAll('.mopen, .mrel, .mbin, .mclose')].map(e => { const c = getComputedStyle(e); return [e.className, c.display, c.paddingLeft, c.flexDirection]; });
              d.remove(); return out; }""")
            self.assertTrue(got, name)
            for cls, display, pad, _ in got:
                self.assertEqual((display == "flex", pad), (False, "0px"), (name, cls, display))

    def test_each_machine_is_a_section_of_its_groups(self):
        """With other machines, the Groups panel has a section per machine (this one first, then each by the name it was
        given), each with its groups as they are there; a section folds; a session's Move to offers its machine's groups
        only."""
        for name, page in self.each():
            self.open(page)
            page.evaluate("""() => {
              S.machines = [{ name: "betsy", label: "Betsy's Mac", ok: true, error: "" }];
              S.groups.push({ id: "betsy~g1", name: "VexAI2", remote: "betsy" }, { id: "betsy~g2", name: "Learning", remote: "betsy" });
              S.sessions.set("betsy~s1", { id: "betsy~s1", name: "jetson-dev", remote: "betsy", group: "betsy~g1", cwd: "/@betsy/home/z", state: "ready", harness: "claude" });
              S.left.shown = true; S.left.tab = "sessions"; S.machine = ""; applyLeft(); renderLeft(); }""")
            page.wait_for_timeout(200)
            heads = page.evaluate("[...document.querySelectorAll('#plist .prow.mhead .nm')].map(e => e.textContent)")
            self.assertEqual(heads, ["This Mac", "Betsy's Mac"], name)
            order = page.evaluate("[...document.querySelectorAll('#plist .prow')].map(e => e.dataset.k).filter(Boolean)")
            i, j = order.index("g:m:betsy"), order.index("g:betsy~g1")
            self.assertLess(i, j, name)
            self.assertIn("s:betsy~g1:betsy~s1", order[j:], name)
            self.assertLess(order.index("g:m:local"), i, name)
            self.assertIn("Betsy's Mac", page.inner_text("#pmach"), name)  # (the filter chip: its name)
            # ⌘P names a group with its machine and lists groups and sessions in the panel's order (this machine first)
            got = page.evaluate("""() => [groupPlace('betsy~g1'), groupsInOrder().map(g => g.id).slice(-2),
              sessionsInOrder([S.sessions.get('betsy~s1'), { id: 'x', group: S.groups.find(g => !g.remote).id }]).map(s => s.id), tilde('/@betsy/home/z/p')]""")
            self.assertEqual(got[:3], ["Betsy's Mac › VexAI2", ["betsy~g1", "betsy~g2"], ["x", "betsy~s1"]], name)
            self.assertTrue(got[3].startswith("Betsy's Mac:"), (name, got[3]))
            heads = page.evaluate("groupMenuItems(() => {}).filter(x => x.disabled && !x.run).map(x => x.label)")
            self.assertEqual(heads, ["This Mac", "Betsy's Mac"], name)  # (the group menu: each machine's under its name)
            # a session's Move to: its machine's groups only
            got = page.evaluate("groupMenuItems(() => {}, { machine: 'betsy' }).map(x => x.label)")
            self.assertEqual(got, ["VexAI2", "Learning"], name)
            # ← as in a file tree: a session → its group; an open group folds; a folded one → its machine's section; it folds
            page.evaluate("S.pcursor = 's:betsy~g1:betsy~s1'; focusPanel(); renderLeft(); 0")
            cur = lambda: page.evaluate("S.pcursor")
            page.keyboard.press("ArrowLeft"); page.wait_for_timeout(100)
            self.assertEqual(cur(), "g:betsy~g1", name)
            page.keyboard.press("ArrowLeft"); page.wait_for_timeout(100)
            self.assertTrue(page.evaluate("FOLDED.has('betsy~g1')"), name)
            page.keyboard.press("ArrowLeft"); page.wait_for_timeout(100)
            self.assertEqual(cur(), "g:m:betsy", name)
            page.keyboard.press("ArrowLeft"); page.wait_for_timeout(100)
            self.assertTrue(page.evaluate("FOLDED.has('m:betsy')"), name)
            page.evaluate("setFolded('m:betsy', false); setFolded('betsy~g1', false); 0")
            # the section folds
            page.click("#plist .prow[data-k='g:m:betsy']"); page.wait_for_timeout(150)
            self.assertFalse(page.evaluate("!!document.querySelector(\"#plist .prow[data-k='g:betsy~g1']\")"), name)
            page.click("#plist .prow[data-k='g:m:betsy']"); page.wait_for_timeout(150)
            page.evaluate("S.sessions.delete('betsy~s1'); S.groups = S.groups.filter(g => !g.remote); S.machines = []; renderLeft(); S.left.shown = false; applyLeft(); 0")

    def test_a_machine_is_renamed_in_place_and_turned_off(self):
        """Settings → Machines: Rename makes the name a field where it is (Settings stays open; ⏎ keeps it, Esc puts it
        back); the switch turns a machine off and on."""
        for name, page in self.each():
            posted = []
            rows = [{"name": "betsy", "label": "Betsy", "url": "https://betsy.example:8443", "ok": True, "enabled": True, "sessions": []}]
            def remotes(r, *_):
                if r.request.method == "POST":
                    posted.append((r.request.url.rsplit("/api/remotes/", 1)[1], json.loads(r.request.post_data or "{}")))
                    b = posted[-1][1]
                    if "label" in b: rows[0]["label"] = b["label"]
                    if "enabled" in b: rows[0]["enabled"] = b["enabled"]
                    return r.fulfill(status=200, content_type="application/json", body=json.dumps(rows[0]))
                r.fulfill(status=200, content_type="application/json", body=json.dumps({"remotes": rows}))
            page.route("**/api/remotes**", remotes)
            self.open(page)
            page.evaluate("settingsDialog('machines'); 0"); page.wait_for_selector(".set-row.machine[data-remote='betsy']")
            page.click(".set-row.machine [data-renremote]"); page.wait_for_selector(".set-row.machine input.mren")
            self.assertTrue(page.is_visible(".settings-modal"), name)  # (Settings stays: no dialog in its place)
            self.assertEqual(page.evaluate("!!document.querySelector('.dialog')"), False, name)
            page.fill(".set-row.machine input.mren", "Betsy's Mac"); page.keyboard.press("Enter"); page.wait_for_timeout(300)
            self.assertIn(("betsy/update", {"label": "Betsy's Mac"}), posted, name)
            self.assertIn("Betsy's Mac", page.inner_text(".set-row.machine .set-label"), name)
            self.assertTrue(page.is_visible(".settings-modal"), name)
            page.click(".set-row.machine [data-renremote]"); page.fill(".set-row.machine input.mren", "junk"); page.keyboard.press("Escape"); page.wait_for_timeout(300)
            self.assertNotIn(("betsy/update", {"label": "junk"}), posted, name)
            self.assertTrue(page.is_visible(".settings-modal"), name)  # (Esc: the name back, Settings stays)
            page.click(".set-row.machine .mtoggle .switch"); page.wait_for_timeout(300)
            self.assertIn(("betsy/update", {"enabled": False}), posted, name)
            self.assertIn("off", page.inner_text(".set-row.machine .set-desc"), name)
            page.keyboard.press("Escape")

    def test_every_tree_has_the_same_arrow_keys(self):
        """← folds an open node, else goes to its parent (← ← ← folds a tree up); → opens a folded node, else goes in;
        Space folds / opens (on a leaf: its folder folds): the Files tree as the Groups (Schedules' folds too)."""
        d = Path(self.work) / "keytree"
        (d / "src" / "ui").mkdir(parents=True, exist_ok=True); (d / "src" / "ui" / "a.js").write_text("x")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "keytree"})[1]["id"]
        root = str(d)
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); setPanelTab('files'); focusPanel(); 0")
            page.wait_for_function(f"() => PROWS.some(r => r.k === 'd:{root}|src')", timeout=8000)
            cur = lambda: page.evaluate("S.pcursor")
            isopen = lambda k: page.evaluate(f"!!(PROWS.find(r => r.k === {json.dumps(k)}) || {{}}).open")
            key = lambda k: (page.keyboard.press(k), page.wait_for_timeout(150))
            page.evaluate(f"S.pcursor = 'd:{root}|src'; renderLeft(); focusPanel(); 0")
            if isopen(f"d:{root}|src"): key("ArrowLeft")
            self.assertFalse(isopen(f"d:{root}|src"), name)
            key("ArrowRight"); page.wait_for_function(f"() => PROWS.some(r => r.k === 'd:{root}|src/ui')", timeout=5000)
            self.assertTrue(isopen(f"d:{root}|src"), name)
            key("ArrowRight"); self.assertEqual(cur(), f"d:{root}|src/ui", name)  # (open: → goes in)
            key("ArrowRight"); page.wait_for_function(f"() => PROWS.some(r => r.k === 'f:{root}|src/ui/a.js')", timeout=5000)
            key("ArrowRight"); self.assertEqual(cur(), f"f:{root}|src/ui/a.js", name)
            key("ArrowRight"); self.assertEqual(cur(), f"f:{root}|src/ui/a.js", name)  # (a leaf: nothing)
            key("Space"); self.assertEqual(cur(), f"d:{root}|src/ui", name)  # (on a leaf: its folder folds, the cursor on it)
            self.assertFalse(isopen(f"d:{root}|src/ui"), name)
            key("Space"); self.assertTrue(isopen(f"d:{root}|src/ui"), name)
            key("ArrowLeft"); self.assertFalse(isopen(f"d:{root}|src/ui"), name)  # ← ← ←: folded up to the root
            key("ArrowLeft"); self.assertEqual(cur(), f"d:{root}|src", name)
            key("ArrowLeft"); self.assertFalse(isopen(f"d:{root}|src"), name)
            key("ArrowLeft"); self.assertEqual(cur(), f"r:{root}", name)
        # Schedules: a fold's head as a folder; a card in it: ← to the head
        sched = self.new_session("keytree-s")["id"]
        p_ = self.req("POST", "/api/schedules", {"sid": sched, "when": "weekdays 9am", "text": "x", "name": "Paused tree"})[1]
        self.req("POST", f"/api/schedules/{p_['id']}/update", {"enabled": False})
        for name, page in self.each():
            page.add_init_script("try { localStorage.removeItem('orbit.schedFold'); } catch (e) {}")
            self.open(page)
            page.evaluate("openFile('orbit:schedules', { pinned: true }); 0")
            page.wait_for_selector("#xbody .sfold[data-fold=off]", timeout=8000)
            page.evaluate("XV.fold.off = true; XV.cur = 'fold:off'; renderX(); document.querySelector('#xbody').focus(); 0")
            shut = lambda: page.evaluate("!!XV.fold.off")
            page.keyboard.press("ArrowLeft"); self.assertTrue(shut(), name)  # (folded: ← has no parent to go to)
            page.keyboard.press("ArrowRight"); self.assertFalse(shut(), name)
            page.keyboard.press("ArrowRight"); self.assertNotEqual(page.evaluate("XV.cur"), "fold:off", name)  # (open: → goes in)
            page.evaluate(f"XV.cur = {json.dumps(p_['id'])}; renderX(); 0")
            page.keyboard.press("ArrowLeft"); self.assertEqual(page.evaluate("XV.cur"), "fold:off", name)
            page.keyboard.press("ArrowLeft"); self.assertTrue(shut(), name)

    def test_open_browse_and_switch_group_keys(self):
        """⌘P: the finder (Open); ⌘O: the open file's folders, breadcrumb (no file: the session's folder); ⌘⇧E: another
        group, every machine's under its heading, typing filters, ⏎ goes there; each key again closes what it opened."""
        d = Path(self.work) / "okeys"; (d / "sub").mkdir(parents=True, exist_ok=True); (d / "sub" / "x.txt").write_text("x")
        g1 = self.group("Okeys one"); g2 = self.group("Okeys two zebra")
        sid = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "okeys", "group": g1})[1]["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); focusMain(); 0"); page.wait_for_timeout(300)
            page.keyboard.press("Meta+KeyP"); page.wait_for_selector(".finder", timeout=5000)
            self.assertEqual(page.evaluate("modal && modal.opener"), "M:KeyP", name)
            page.keyboard.press("Meta+KeyP"); page.wait_for_timeout(200)
            self.assertFalse(page.evaluate("!!modal"), name)
            page.keyboard.press("Meta+KeyO"); page.wait_for_selector(".finder", timeout=5000)
            self.assertEqual(page.evaluate("modal && modal.opener"), "M:KeyO", name)
            page.wait_for_function("() => /sub/.test(document.querySelector('.finder').textContent)", timeout=5000)  # (the session's folder)
            page.keyboard.press("Escape"); page.wait_for_timeout(200)
            page.keyboard.press("Meta+Shift+KeyE"); page.wait_for_function("() => modal && modal.kind === 'groups'", timeout=5000)
            page.wait_for_timeout(200)
            page.screenshot(path=f"/tmp/orbit-groupswitch-{name}.png")
            page.keyboard.type("zebra"); page.wait_for_timeout(200)
            page.keyboard.press("Enter"); page.wait_for_timeout(400)
            self.assertEqual(page.evaluate("S.group"), g2, name)
            page.keyboard.press("Meta+Shift+KeyE"); page.wait_for_function("() => modal && modal.kind === 'groups'", timeout=5000)
            page.keyboard.press("Meta+Shift+KeyE"); page.wait_for_timeout(200)
            self.assertFalse(page.evaluate("!!modal"), name)

    def test_a_side_tab_opened_on_one_screen_shows_its_panel_there_only(self):
        """Two screens on one session: a side tab opened on one shows the panel there; the other has it in its list,
        its panel as it was (not shown). An agent's tab (no screen) shows where the user is (the focused screen)."""
        sid = self.new_session("two-screens")["id"]
        b = self.browsers["chromium"]
        ca, cb = b.new_context(viewport={"width": 1280, "height": 800}), b.new_context(viewport={"width": 1280, "height": 800})
        pa, pb = ca.new_page(), cb.new_page()
        try:
            for p in (pa, pb):
                self.open(p)
                p.evaluate(f"switchTo({json.dumps(sid)}); 0"); p.wait_for_timeout(400)
            shown = lambda p: p.evaluate("!document.querySelector('#side').hidden")
            self.assertFalse(shown(pa)); self.assertFalse(shown(pb))
            pa.evaluate("openSide({ kind: 'web', url: 'https://example.invalid/a', title: 'A' }); 0")
            pb.wait_for_function("() => (S.sides['s:' + S.current] || { list: [] }).list.some(x => x.title === 'A')", timeout=5000)
            pa.wait_for_timeout(300)
            self.assertTrue(shown(pa))
            self.assertFalse(shown(pb))  # (in its list; its panel not opened)
            # an agent's tab: where the user is
            st = self.req("GET", f"/api/sessions/{sid}/side")[1]
            agent = {**st, "rev": st["rev"] + 1, "items": st["items"] + [{"id": "zz", "kind": "web", "url": "https://example.invalid/b", "title": "B"}]}
            pb.evaluate(f"document.hasFocus = () => true; applySideState({json.dumps(sid)}, {json.dumps(agent)}, true); 0")
            self.assertTrue(shown(pb))
        finally:
            ca.close(); cb.close()

    def test_ask_in_place_in_a_markdown_file(self):
        """Ask in a Markdown file, as in an answer: text selected there → Ask → its card under the paragraph, the keyboard
        in it; ⌘⏎ → a placeholder callout there, saved; the answer is written into the file (on disk and in the open
        editor, no conflict) and stays open with the field under it, the keyboard still there: a follow-up goes in the
        same callout (its thread, as an answer's card); Esc folds it; Follow up opens the field again; the
        conversation's folded line goes there, the field open; Remove (asked first) takes the whole thread out of the
        file and the conversation. Rendered Markdown draws callouts too."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("md-asides")["id"]
        for name, page in self.each():
            p = Path(self.work) / f"plan-{name}.md"
            p.write_text("# Plan\n\nWe rank stocks by rank IC each month.\n\nNext paragraph.\n")
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"openFile({json.dumps(str(p))}, {{ pinned: true }}); 0")
            page.wait_for_function(f"() => {{ const e = EDITORS.get({json.dumps(str(p))}); return e && e.ed; }}", timeout=8000)
            ed = f"EDITORS.get({json.dumps(str(p))}).ed"
            page.evaluate(f"(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf('rank IC'); v.focus(); v.dispatch({{ selection: {{ anchor: i, head: i + 7 }} }}); }})()")
            self.assertEqual(page.evaluate("fileAskSource().quote"), "rank IC", name)
            page.evaluate("askFile(); 0")
            # its card under the paragraph, in the editor, the keyboard in it (as in an answer)
            page.wait_for_selector("#fbody .cm-content .afield .aed .cm-content", timeout=3000)
            in_field = "() => !!(document.activeElement && document.activeElement.closest('.afield'))"
            self.assertTrue(page.evaluate(in_field), name)
            page.keyboard.type("why rank?"); page.keyboard.press("Meta+Enter")
            page.wait_for_function(f"() => {ed}.getDoc().includes('orbit://session/')", timeout=10000)  # (answered: written in)
            text = p.read_text()
            self.assertRegex(text, r"each month\.\n\n> \[!question\]- why rank\? · \[#\d+\]\(orbit://session/[\w-]+#\d+\)\n> answer: About this part of")
            self.assertIn("\n\nNext paragraph.", text)
            self.assertEqual(page.evaluate(f"{ed}.getDoc()"), text, name)  # (the editor holds what the disk has)
            self.assertFalse(page.evaluate(f"!!EDITORS.get({json.dumps(str(p))}).conflict"), name)
            # still in its card: the answer open (though "-"), the field under it with the keyboard, for a follow-up
            page.wait_for_selector("#fbody .cm-lp-callout:not(.shut) .cm-lp-cbody", timeout=5000)
            self.assertIn("answer: About this part", page.inner_text("#fbody .cm-lp-callout"), name)
            self.assertTrue(page.evaluate(in_field), name)
            self.assertTrue(page.evaluate("""() => { const c = document.querySelector('#fbody .cm-lp-callout'), f = document.querySelector('#fbody .afield');
              return !!(c && f && (c.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING)) && !f.querySelector('.ahead'); }"""), name)
            page.screenshot(path=f"/tmp/orbit-md-aside-{name}.png")
            page.keyboard.type("and plain IC?"); page.keyboard.press("Meta+Enter")
            page.wait_for_function(f"() => {ed}.getDoc().split('orbit://session/').length === 3", timeout=10000)
            # the follow-up is in the same callout, its thread (as in an answer's card), the field still under it
            page.wait_for_function("() => document.querySelectorAll('#fbody .cm-lp-callout').length === 1 && document.querySelectorAll('#fbody .cm-lp-callout:not(.shut) .aitem').length === 2", timeout=5000)
            self.assertTrue(page.evaluate(in_field), name)
            t2 = p.read_text()
            self.assertEqual(t2.count("[!question]"), 1, name)
            self.assertRegex(t2, r"\n> answer: About[^\n]*(\n>[^\n]*)*\n>\n> \*\*Follow-up:\*\* and plain IC\? · \[#\d+\]\(orbit://session/[\w-]+#\d+\)\n> answer: Follow-up on")
            self.assertLess(t2.index("and plain IC?"), t2.index("Next paragraph."))
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#fbody .cm-lp-callout .aask')].map(x => x.textContent)"), ["why rank?", "and plain IC?"], name)
            self.assertIn("2 questions", page.inner_text("#fbody .cm-lp-callout .cm-lp-chead"), name)
            page.screenshot(path=f"/tmp/orbit-md-aside-follow-{name}.png")
            # Esc: the card folds, the keyboard back in the file
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('#fbody .afield') && document.querySelectorAll('#fbody .cm-lp-callout.shut').length === 1", timeout=3000)
            self.assertTrue(page.evaluate(f"{ed}.view.hasFocus"), name)
            # Follow up on a folded one: the field under it again, the keyboard in it
            page.wait_for_selector(".cm-lp-callout [data-cact^='follow:']", timeout=5000)
            page.dispatch_event(".cm-lp-callout [data-cact^='follow:']", "mousedown")
            page.wait_for_selector("#fbody .afield.afollow .aed .cm-content", timeout=3000)
            page.wait_for_function(in_field, timeout=3000)
            page.keyboard.press("Escape")
            # the conversation's folded line: names the file, goes there, its card open with the field
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            line = page.locator("#cards .aline", has_text=f"plan-{name}.md:3").first  # (this browser's; the other's are there too)
            self.assertIn("answered in the file", line.inner_text(), name)
            line.click()
            page.wait_for_function(f"() => S.file === {json.dumps(str(p))}", timeout=5000)
            page.wait_for_selector("#fbody .afield.afollow .aed .cm-content", timeout=5000)
            page.wait_for_function(in_field, timeout=3000)
            page.keyboard.press("Escape")
            # Remove, asked first: Cancel keeps it; Remove takes the callout (its thread) out of the file and the conversation
            cids = re.findall(r"orbit://session/[\w-]+#(\d+)\)", t2)
            rm = f".cm-lp-callout [data-cact='remove:{sid}#{cids[0]}']"
            page.wait_for_selector(rm, timeout=5000)
            page.dispatch_event(rm, "mousedown")
            page.wait_for_selector(".dialog button.danger[data-ok]", timeout=3000)
            self.assertIn("2 questions", page.inner_text(".dialog"), name)
            page.screenshot(path=f"/tmp/orbit-md-aside-remove-{name}.png")
            page.click(".dialog [data-cancel]")
            page.wait_for_timeout(300)
            self.assertEqual(p.read_text(), t2, name)
            page.dispatch_event(rm, "mousedown")
            page.click(".dialog button.danger[data-ok]")
            end = time.time() + 5
            while time.time() < end and "question" in p.read_text():
                time.sleep(0.1)
            self.assertEqual(p.read_text(), "# Plan\n\nWe rank stocks by rank IC each month.\n\nNext paragraph.\n", name)
            hidden = lambda: {str(x["id"]): x.get("hidden") for x in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]}
            end = time.time() + 5
            while time.time() < end and not all(hidden().get(c) for c in cids):
                time.sleep(0.1)
            self.assertTrue(all(hidden().get(c) for c in cids), name)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_function(f"() => {json.dumps(cids)}.every(c => !document.querySelector('#card-' + c))", timeout=5000)  # (their folded lines gone)
            page.reload(); page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(800)
            self.assertEqual(sum(page.locator(f"#card-{c}").count() for c in cids), 0, name)  # (and after a reload)
            # rendered Markdown (answers, notes, the phone): a callout box
            html = page.evaluate("renderMd('> [!question] Why? · [#3](orbit://session/x#3)\\n> Because.')")
            self.assertIn('class="callout callout-question"', html, name)
            self.assertIn('callout-title', html, name)
            self.assertIn("Because.", html, name)

    def test_ask_in_a_markdown_file_in_a_side_tab(self):
        """A Markdown file in a side tab (an embedded page) asks too: Ask beside its Quote; the session of the main tab
        it is beside answers; the answer is written into the file and into that side tab's editor."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("side-md-asides")["id"]
        for name, page in self.each():
            p = Path(self.work) / f"side-{name}.md"
            p.write_text("# Guide\n\nEverything Orbit does, in detail.\n\nSetup.\n")
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); openSide({{ kind: 'file', path: {json.dumps(str(p))} }}); 0")
            fr = None
            for _ in range(80):
                fr = next((f for f in page.frames if "embedtab" in f.url and f"side-{name}.md" in urllib.parse.unquote(f.url)), None)
                if fr and fr.evaluate(f"(() => {{ try {{ const e = EDITORS.get({json.dumps(str(p))}); return !!(e && e.ed); }} catch (x) {{ return false; }} }})()"): break
                page.wait_for_timeout(100)
            ed = f"EDITORS.get({json.dumps(str(p))}).ed"
            fr.evaluate(f"(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf('in detail'); v.focus(); v.dispatch({{ selection: {{ anchor: i, head: i + 9 }} }}); }})()")
            page.wait_for_timeout(300)
            self.assertEqual(fr.evaluate("fileAskSource().quote"), "in detail", name)
            fr.wait_for_selector("#askbtn.show", timeout=3000)  # (Ask beside Quote, in the side tab)
            fr.dispatch_event("#askbtn", "mousedown")
            fr.wait_for_selector(".afield .aed .cm-content", timeout=3000)
            fr.click(".afield .aed .cm-content"); page.keyboard.type("how much detail?"); page.keyboard.press("Meta+Enter")
            fr.wait_for_function(f"() => {ed}.getDoc().includes('orbit://session/{sid}#')", timeout=10000)
            self.assertIn(f"](orbit://session/{sid}#", p.read_text(), name)  # (the main tab's session answered)
            self.assertEqual(fr.evaluate(f"{ed}.getDoc()"), p.read_text(), name)
            page.evaluate("closeAllSides(); 0")

    def test_bare_session_links_open_their_session(self):
        """Req #66: orbit://session/<id>[#n] opens its session wherever it appears: bare in an answer (linkified), bare
        in a Markdown file (a link, ⌘-click), and in a page Orbit shows (sandboxed: its click is passed to Orbit)."""
        target = self.new_session("link target")["id"]
        sid = self.new_session("link host")["id"]
        md = os.path.join(self.work, "links.md")
        Path(md).write_text(f"See orbit://session/{target}#1 for the run.\n")
        for name, page in self.each():
            html = os.path.join(self.work, f"links-{name}.html")
            Path(html).write_text(f'<!doctype html><html><body><a id="go" href="orbit://session/{target}">the run</a></body></html>')
            self.open(page)
            # an answer: a bare link is a link
            got = page.evaluate(f"md.render('See orbit://session/{target}#1 now')")
            self.assertIn(f'href="orbit://session/{target}#1"', got, name)
            # a Markdown file: the bare link looks like one, and linkAt finds it
            page.evaluate(f"openFile({json.dumps(md)}, {{pinned: true}}); 0")
            page.wait_for_selector(".cm-lp-link", timeout=5000)
            self.assertIn(f"orbit://session/{target}#1", page.inner_text(".cm-lp-link"), name)
            # a page Orbit shows: a click on its link opens the session
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(200)
            page.evaluate(f"showAsPage({json.dumps(html)}); 0")
            fr = None
            for _ in range(80):
                fr = next((f for f in page.frames if "/show/" in f.url and
                           f.evaluate("window.__ORBIT_PAGE__ ? window.__ORBIT_PAGE__.source : ''") == html), None)
                if fr is not None and fr.evaluate("!!document.getElementById('go')"):
                    break
                page.wait_for_timeout(100)
            self.assertIsNotNone(fr, name)
            fr.click("#go")
            page.wait_for_function(f"() => S.current === {json.dumps(target)}", timeout=5000)

    def test_ask_anywhere_in_a_page(self):
        """Ask Anywhere in a page Orbit shows (an .html file shown as a page, beside): it runs in an origin of its own, so
        its script (pageasides.js) reports the selection → the Ask button over it → the question to the session, kept
        in the page's notes (<vault>/Page notes/<title>.md, found by the file's path) with the answer written in; the
        text highlighted in the page; a click on it shows the question and answer over the page, moving as the page
        scrolls; a press in the page or Esc puts it away. Off (Experimental), there is no Ask."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("page-asides")["id"]
        for name, page in self.each():
            html = os.path.join(self.work, f"report-{name}.html")
            filler = "".join(f"<p>Filler paragraph {i} about nothing in particular.</p>" for i in range(40))
            Path(html).write_text(f"<!doctype html><html><head><title>Report {name}</title></head><body>"
                                  f"<h1>Factor report</h1><p>Momentum works across asset classes and decades.</p>{filler}</body></html>")
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"showAsPage({json.dumps(html)}); 0")
            page.wait_for_function("[...document.querySelectorAll('#sideframes iframe')].some(f => /\\/show\\//.test(f.getAttribute('src') || ''))", timeout=8000)
            fr = None
            for _ in range(80):  # (this browser's page: the side tabs are the session's, the other browser's still there)
                fr = next((f for f in page.frames if "/show/" in f.url and
                           f.evaluate("window.__ORBIT_PAGE__ ? window.__ORBIT_PAGE__.source : ''") == html), None)
                if fr is not None and fr.evaluate("!!window.__orbitPageAsides"):
                    break
                page.wait_for_timeout(100)
            self.assertIsNotNone(fr, name)
            self.assertEqual(fr.evaluate("window.__ORBIT_PAGE__.source"), html, name)  # (its notes are found by its path)
            page.wait_for_timeout(300)
            select = """() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
              for (let n; (n = w.nextNode());) { const i = n.data.indexOf('across asset'); if (i < 0) continue;
                const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 'across asset'.length);
                getSelection().removeAllRanges(); getSelection().addRange(r); return; } }"""
            fr.evaluate(select)
            page.wait_for_selector("#askbtn.show", timeout=3000)
            self.assertEqual(page.evaluate("PAGE_SEL && PAGE_SEL.quote"), "across asset", name)
            # ❝ Quote beside Ask (Req #57): the page beside its session, so into that session's input, "title · source"
            self.assertTrue(page.evaluate("$('#quotebtn').classList.contains('show') && parseFloat($('#quotebtn').style.left) < parseFloat($('#askbtn').style.left)"), name)
            page.dispatch_event("#quotebtn", "mousedown")
            page.wait_for_function("() => input.value.includes('> across asset')", timeout=3000)
            self.assertIn(f" · {html}\n> across asset", page.evaluate("input.value"), name)
            page.evaluate("input.value = ''; saveDraft(); 0")
            # ⌘= ⌘- ⌘0 zoom the page (Req #58): its own keys in a browser, the Mac app's menu keys through deskKey;
            # kept per page source
            fr.focus("body")
            ok = fr.evaluate("(() => { const e = new KeyboardEvent('keydown', { code: 'Equal', key: '=', metaKey: true, bubbles: true, cancelable: true }); document.body.dispatchEvent(e); return e.defaultPrevented; })()")
            self.assertTrue(ok, name)  # (taken: the browser's own zoom does not run)
            self.assertEqual(fr.evaluate("document.documentElement.style.zoom"), "1.1", name)
            page.wait_for_function(f"() => (LS.get('pageZoom', {{}}) || {{}})[{json.dumps(html)}] === 1.1", timeout=3000)
            page.evaluate("[...document.querySelectorAll('#sideframes iframe')].find(f => /\\/show\\//.test(f.getAttribute('src') || '') && f.offsetParent).focus(); 0")
            self.assertTrue(page.evaluate("document.activeElement.tagName === 'IFRAME'"), name)  # (the keyboard in the page, as the app's menu key finds it)
            page.evaluate("deskKey('M:Equal'); 0")
            page.wait_for_function(f"() => (LS.get('pageZoom', {{}}) || {{}})[{json.dumps(html)}] === 1.21", timeout=3000)
            self.assertEqual(fr.evaluate("document.documentElement.style.zoom"), "1.21", name)
            page.evaluate("deskKey('M:Digit0'); 0")
            page.wait_for_function(f"() => !(LS.get('pageZoom', {{}}) || {{}})[{json.dumps(html)}]", timeout=3000)
            self.assertEqual(fr.evaluate("document.documentElement.style.zoom"), "", name)
            fr.evaluate(select)
            page.wait_for_selector("#askbtn.show", timeout=3000)
            page.dispatch_event("#askbtn", "mousedown")
            page.wait_for_selector(".afpop.apage .aed .cm-content", timeout=3000)
            in_card = "() => !!(document.activeElement && document.activeElement.closest('.afpop.anote'))"
            self.assertTrue(page.evaluate(in_card), name)
            page.keyboard.type("is that so?"); page.keyboard.press("Meta+Enter")
            # still in its card, as in an answer: the answer shows there, the keyboard in its field for a follow-up
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apage'); return c && /answer: About this part of the page/.test(c.innerText); }", timeout=10000)
            self.assertTrue(page.evaluate(in_card), name)
            page.screenshot(path=f"/tmp/orbit-page-aside-card-{name}.png")
            page.keyboard.type("and since when?"); page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apage'); return c && c.querySelectorAll('.aitem').length === 2 && /answer: Follow-up on/.test(c.innerText); }", timeout=10000)
            self.assertTrue(page.evaluate(in_card), name)
            self.assertIn("2 questions", page.inner_text(".afpop.apage .ast"), name)
            page.keyboard.press("Escape"); page.wait_for_timeout(150)
            self.assertEqual(page.locator(".afpop").count(), 0, name)
            notes = None
            for _ in range(100):
                notes = self.req("POST", "/api/pdfnotes", {"kind": "page", "source": html, "title": "", "create": False})[1]
                if notes.get("path") and "orbit://session/" in notes["text"]:
                    break
                page.wait_for_timeout(100)
            self.assertIn("/Page notes/", notes["path"], name)
            self.assertIn(f"Source: {html}", notes["text"], name)
            self.assertIn("> *page* › “across asset”", notes["text"], name)
            self.assertRegex(notes["text"], r"> \[!question\]- is that so\? · \[#\d+\]\(orbit://session/")
            self.assertIn("> answer: About this part of the page", notes["text"], name)
            fr.wait_for_selector("mark.orbit-ahl", timeout=5000)  # (highlighted in the page)
            self.assertEqual(fr.inner_text("mark.orbit-ahl"), "across asset", name)
            page.wait_for_function("[...PAGES.values()].some(i => i.notes && i.notes.asides.some(a => a.title.includes('orbit://session/')))", timeout=5000)
            fr.evaluate("getSelection().removeAllRanges(); 0")
            fr.click("mark.orbit-ahl")
            page.wait_for_selector(".afpop.apage", timeout=3000)
            self.assertIn("is that so?", page.inner_text(".afpop.apage"), name)
            self.assertIn("and since when?", page.inner_text(".afpop.apage"), name)  # (its thread: the follow-up too)
            self.assertEqual(page.locator(".afpop.apage .aed").count(), 1, name)  # (the field for the next one)
            page.screenshot(path=f"/tmp/orbit-page-aside-{name}.png")
            # it moves with the page as it scrolls
            y0 = page.evaluate("document.querySelector('.afpop.apage').getBoundingClientRect().top")
            fr.evaluate("window.scrollBy(0, 60); 0"); page.wait_for_timeout(250)
            self.assertAlmostEqual(page.evaluate("document.querySelector('.afpop.apage').getBoundingClientRect().top"), y0 - 60, delta=4, msg=name)
            # a press in the page: it stays (Req #68); Esc in the page closes it
            fr.evaluate("window.scrollTo(0, 0); 0"); page.wait_for_timeout(150)
            fr.click("h1"); page.wait_for_timeout(200)
            self.assertEqual(page.locator(".afpop.apage").count(), 1, name)
            fr.click("mark.orbit-ahl"); page.wait_for_timeout(200)
            self.assertEqual(page.locator(".afpop.apage").count(), 0, name)  # (a click on its highlight: collapsed, Req #71)
            fr.click("mark.orbit-ahl"); page.wait_for_selector(".afpop.apage", timeout=3000)  # (and again: open)
            fr.press("body", "Escape"); page.wait_for_timeout(200)
            self.assertEqual(page.locator(".afpop.apage").count(), 0, name)
            # off: no Ask for a selection in the page
            self.req("POST", "/api/settings", {"exp_ask": False}); page.wait_for_timeout(300)
            fr.evaluate(select); page.wait_for_timeout(500)
            self.assertFalse(page.evaluate("document.querySelector('#askbtn').classList.contains('show')"), name)
            self.req("POST", "/api/settings", {"exp_ask": True})
            fr.evaluate("getSelection().removeAllRanges(); 0")

    def test_ask_anywhere_in_a_pdf(self):
        """Ask Anywhere in a PDF: text selected on a page → Ask → the question goes to the session; it is kept in the PDF's
        notes (<vault>/PDF notes/<title>.md, found by its source) as a callout with its page and text, the answer written
        in; the card stays, as in an answer: the answer shows in it and the keyboard stays in its field for a follow-up;
        the text is highlighted on its page; a click shows that card again (its thread, the field, the notes)."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("pdf-asides")["id"]
        for name, page in self.each():
            pdf = os.path.join(self.work, f"ask-{name}.pdf")
            text_pdf(pdf, ["Momentum works across asset classes", "Value is the other factor"])
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("document.querySelectorAll('#fbody .page[data-page-number=\"1\"] .textLayer span').length >= 1", timeout=20000)
            page.wait_for_timeout(400)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#fbody .page[data-page-number="1"] .textLayer span')].find(x => x.textContent.includes('Momentum'));
              const n = s.firstChild, i = n.data.indexOf('across'); const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 'across asset'.length);
              getSelection().removeAllRanges(); getSelection().addRange(r); }""")
            src = page.evaluate("(() => { const s = pdfAskSource(); return s && [s.page, s.quote]; })()")
            self.assertEqual(src, [1, "across asset"], name)
            page.evaluate("askPdf(); 0")
            page.wait_for_selector(".afpop.apdf .aed .cm-content", timeout=3000)
            in_card = "() => !!(document.activeElement && document.activeElement.closest('.afpop.anote'))"
            self.assertTrue(page.evaluate(in_card), name)
            page.keyboard.type("does it hold?"); page.keyboard.press("Meta+Enter")
            # still in its card, as in an answer: the answer shows there, the keyboard in its field for a follow-up
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apdf'); return c && /answer: About this part of/.test(c.innerText); }", timeout=10000)
            self.assertTrue(page.evaluate(in_card), name)
            page.screenshot(path=f"/tmp/orbit-pdf-aside-card-{name}.png")
            page.keyboard.type("since when?"); page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apdf'); return c && c.querySelectorAll('.aitem').length === 2 && /answer: Follow-up on/.test(c.innerText); }", timeout=10000)
            self.assertTrue(page.evaluate(in_card), name)
            page.keyboard.press("Escape"); page.wait_for_timeout(100)
            self.assertEqual(page.locator(".afpop").count(), 0, name)
            notes = None
            for _ in range(100):
                notes = self.req("POST", "/api/pdfnotes", {"source": f"{pdf}", "title": "", "create": False})[1]
                if not notes.get("path"):
                    notes = self.req("POST", "/api/pdfnotes", {"source": page.evaluate("pdfShown().ref"), "title": "", "create": False})[1]
                if notes.get("path") and "orbit://session/" in notes["text"]:
                    break
                page.wait_for_timeout(100)
            self.assertIn("/PDF notes/", notes["path"], name)
            self.assertIn("> *p.1* › “across asset”", notes["text"], name)
            self.assertRegex(notes["text"], r"> \[!question\]- does it hold\? · \[#\d+\]\(orbit://session/")
            self.assertIn("> answer: About this part of", notes["text"], name)
            page.wait_for_selector("#fbody .page[data-page-number='1'] .textLayer mark.ahl[data-pdfaside]", timeout=5000)  # (highlighted)
            self.assertEqual(page.inner_text("#fbody .page[data-page-number='1'] .textLayer mark.ahl"), "across asset", name)
            self.assertFalse(page.evaluate("document.querySelector('#fbody [data-pz=notes]').hidden"), name)  # (Notes on its bar)
            page.wait_for_function("() => { const v = pdfShown(); return v && v.notes && v.notes.asides.some(a => a.title.includes('orbit://session/')); }", timeout=5000)  # (the page has the answer: aside_write)
            page.evaluate("getSelection().removeAllRanges(); 0")
            page.locator("#fbody .page[data-page-number='1'] .textLayer mark.ahl").locator("visible=true").first.click()
            page.wait_for_selector(".afpop.apdf", timeout=3000)
            self.assertIn("does it hold?", page.inner_text(".afpop.apdf"), name)
            self.assertIn("since when?", page.inner_text(".afpop.apdf"), name)  # (its thread: the follow-up too)
            self.assertEqual(page.locator(".afpop.apdf .aed").count(), 1, name)  # (the field for the next one)
            page.screenshot(path=f"/tmp/orbit-pdf-aside-{name}.png")
            # it moves with the page as it scrolls (in the PDF's pages, not over the screen)
            y0 = page.evaluate("document.querySelector('.afpop.apdf').getBoundingClientRect().top")
            page.evaluate("document.querySelector('#fbody .pdfscroll').scrollTop += 120; 0"); page.wait_for_timeout(100)
            self.assertAlmostEqual(page.evaluate("document.querySelector('.afpop.apdf').getBoundingClientRect().top"), y0 - 120, delta=3, msg=name)
            # a press on the PDF elsewhere: it stays (Req #68); Esc closes it
            box = page.evaluate("(() => { const r = document.querySelector('#fbody .page[data-page-number=\"1\"]').getBoundingClientRect(), sc = document.querySelector('#fbody .pdfscroll').getBoundingClientRect(); return [r.left + 20, Math.max(r.top, sc.top) + 20]; })()")
            self.assertTrue(page.evaluate(f"!!document.elementFromPoint({box[0]}, {box[1]}).closest('#fbody .page')"), name)  # (on the page as it shows, scrolled: not the title bar)
            page.mouse.click(box[0], box[1]); page.wait_for_timeout(150)
            self.assertEqual(page.locator(".afpop.apdf").count(), 1, name)
            page.evaluate("document.querySelector('#fbody .pdfscroll').scrollTop -= 120; 0"); page.wait_for_timeout(150)
            page.keyboard.press("Escape"); page.wait_for_timeout(100)
            self.assertEqual(page.locator(".afpop.apdf").count(), 0, name)
            page.locator("#fbody .page[data-page-number='1'] .textLayer mark.ahl").locator("visible=true").first.click(); page.wait_for_selector(".afpop.apdf", timeout=3000)
            page.click(".afpop.apdf [data-apnotes]")
            page.wait_for_function(f"() => S.file === {json.dumps(notes['path'])}", timeout=5000)

    def test_every_app_window_moves_by_its_tab_row(self):
        """In the app (__ORBIT_APP__ 2) a press on the tab row's empty part asks the shell to drag the window, a double
        click there to zoom it (app main.rs window_drag / window_zoom; not Tauri's drag script, by which a window
        after the first never moved); a press on a tab or a button asks nothing. An older app (true) keeps the script."""
        self.new_session("drag the window")
        for name, b in self.browsers.items():
            for app in (2, True):
                ctx = b.new_context(viewport={"width": 1280, "height": 860})
                ctx.add_init_script(f"window.__ORBIT_APP__ = {json.dumps(app)};")
                asks = []
                ctx.route("http://orbit-shell.invalid/**", lambda route: (asks.append(urllib.parse.urlparse(route.request.url).path), route.abort()))
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/?win=w2")
                    page.wait_for_function(READY, timeout=15000); page.wait_for_timeout(300)
                    self.assertEqual(page.evaluate("document.querySelector('#titlebar').hasAttribute('data-tauri-drag-region')"), app is True, name)
                    empty = page.evaluate("(() => { const r = document.querySelector('#tabs').getBoundingClientRect(); return [r.right - 6, r.top + r.height / 2]; })()")
                    self.assertEqual(page.evaluate(f"document.elementFromPoint({empty[0]}, {empty[1]}).id"), "tabs", name)
                    tab = page.evaluate("(() => { const r = document.querySelector('#tabs .tab').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
                    page.mouse.click(tab[0], tab[1]); page.wait_for_timeout(150)
                    page.mouse.click(empty[0], empty[1]); page.wait_for_timeout(150)
                    page.mouse.dblclick(empty[0], empty[1]); page.wait_for_timeout(300)
                    if app == 2:
                        self.assertEqual(asks, ["/window-drag", "/window-drag", "/window-zoom"], name)  # (the tab: none; the double click's first press drags)
                    else:
                        self.assertEqual(asks, [], name)
                finally:
                    ctx.close()

    def test_a_drag_opens_where_it_is_let_go(self):
        """One rule for every drag that opens something (dropto.js): Finder's files (the app's native drop), a session
        row of the left panel, a main tab, a Files row. The tab row: a tab at the line shown; the side panel: beside
        (files over a session beside: its input); no side panel: the main pane's right quarter, held, opens it; the
        session view: the input; a folder: the Files panel. A label by the pointer says which before it is let go."""
        d = Path(self.work) / "drops"
        d.mkdir(exist_ok=True)
        for f in ("one.md", "two.py", "three.txt", "four.txt"):
            (d / f).write_text(f + "\n")
        sid = self.new_session("drops")["id"]
        other = self.new_session("drops beside")["id"]
        lbl = "(() => { const l = document.getElementById('droplbl'); return l && !l.hidden ? l.textContent : ''; })()"
        center = lambda page, sel: page.evaluate(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); closeAllSides(); 0"); page.wait_for_timeout(200)
            native = lambda typ, x, y, paths=None: page.evaluate(f"orbitDrop({json.dumps({'type': typ, 'x': x, 'y': y, **({'paths': paths} if paths else {})})}); 0")
            # Finder → the tab row, before the session's tab: a tab there
            r = page.evaluate("(() => { const t = document.querySelector('#tabs .tab').getBoundingClientRect(); return [t.left + 4, t.top + t.height / 2]; })()")
            native("enter", r[0], r[1], [str(d / "one.md")])
            self.assertEqual(page.evaluate(lbl), "Open as tab", name)
            self.assertTrue(page.evaluate("!document.getElementById('dropcaret').hidden"), name)
            native("drop", r[0], r[1], [str(d / "one.md")])
            page.wait_for_function(f"() => S.file === {json.dumps(str(d / 'one.md'))}", timeout=5000)
            self.assertEqual(page.evaluate("allTabKeys()[0]"), "f:" + str(d / "one.md"), name)
            self.assertEqual(page.evaluate(lbl), "", name)  # (gone once let go)
            # Finder → the main pane's right quarter with no side panel: held, a zone opens it beside
            page.evaluate(f"switchTo({json.dumps(sid)}); closeAllSides(); 0")
            page.wait_for_function("() => !S.side && document.querySelector('#side').hidden", timeout=5000); page.wait_for_timeout(150)
            mc = page.evaluate("(() => { const r = document.querySelector('#maincol').getBoundingClientRect(); return [r.right - 40, r.top + r.height / 2]; })()")
            native("enter", mc[0], mc[1], [str(d / "two.py")])
            self.assertEqual(page.evaluate(lbl), "", name)  # (not yet: passing by opens nothing)
            page.wait_for_timeout(350); native("over", mc[0], mc[1])
            self.assertEqual(page.evaluate(lbl), "Open beside", name)
            self.assertTrue(page.evaluate("!document.getElementById('dropzone').hidden"), name)
            native("drop", mc[0], mc[1], [str(d / "two.py")])
            page.wait_for_function(f"() => S.side && S.side.path === {json.dumps(str(d / 'two.py'))}", timeout=5000)
            # Finder → the side panel (a file there): another side tab
            sc = center(page, "#sideframes")
            native("enter", sc[0], sc[1], [str(d / "three.txt")])
            self.assertEqual(page.evaluate(lbl), "Open beside", name)
            native("drop", sc[0], sc[1], [str(d / "three.txt")])
            page.wait_for_function(f"() => S.side && S.side.path === {json.dumps(str(d / 'three.txt'))}", timeout=5000)
            # Finder → a session beside: its input
            page.evaluate(f"openSide({{ kind: 'session', sid: {json.dumps(other)} }}, {{ focus: false }}); 0")
            page.wait_for_function(f"() => S.side && S.side.sid === {json.dumps(other)}", timeout=5000)
            fr = None
            for _ in range(80):
                fr = next((f for f in page.frames if other in urllib.parse.unquote(f.url)), None)
                if fr:
                    try:
                        if fr.evaluate("typeof insertPaths === 'function' && !!S.current"):
                            break
                    except Exception:
                        pass
                page.wait_for_timeout(100)
            native("enter", sc[0], sc[1], [str(d / "four.txt")])
            self.assertEqual(page.evaluate(lbl), "Add to its input", name)
            native("drop", sc[0], sc[1], [str(d / "four.txt")])
            fr.wait_for_function("() => (input.value || '').includes('four.txt')", timeout=5000)
            # Finder → the session view: the input (as before); a folder: the Files panel
            page.evaluate("closeAllSides(); 0"); page.wait_for_timeout(150)
            cv = center(page, "#conv")
            native("enter", cv[0], cv[1], [str(d / "one.md")])
            self.assertEqual(page.evaluate(lbl), "Add to input", name)
            native("drop", cv[0], cv[1], [str(d / "one.md")])
            self.assertRegex(page.evaluate("input.value"), r"(^|\s)@\S*drops/one\.md\s", name)  # (a file reference, as @ makes)
            page.evaluate("input.value = ''; saveDraft(); 0")
            r = page.evaluate("(() => { const t = document.querySelector('#tabs .tab').getBoundingClientRect(); return [t.left + 4, t.top + t.height / 2]; })()")
            page.evaluate("S.left.shown = false; applyLeft(); 0")
            native("enter", r[0], r[1], [str(d)])
            native("drop", r[0], r[1], [str(d)])
            page.wait_for_function("() => S.left.shown && S.left.tab === 'files'", timeout=5000)
            native("leave", 0, 0)
            # a session row of the left panel → the right quarter, held: beside
            page.evaluate("setPanelTab('sessions'); 0"); page.wait_for_timeout(200)
            row = f"#plist .prow.ss[data-k$={json.dumps(':' + other)}]"
            rc = center(page, row)
            page.mouse.move(rc[0], rc[1]); page.mouse.down()
            page.mouse.move(rc[0] + 30, rc[1], steps=3); page.mouse.move(mc[0], mc[1], steps=8)
            page.wait_for_timeout(350); page.mouse.move(mc[0] - 2, mc[1], steps=2)
            self.assertEqual(page.evaluate(lbl), "Open beside", name)
            page.mouse.up()
            page.wait_for_function(f"() => S.side && S.side.kind === 'session' && S.side.sid === {json.dumps(other)}", timeout=5000)
            page.wait_for_timeout(250)
            # a main file tab → the side panel: beside, out of the row
            page.evaluate(f"openFile({json.dumps(str(d / 'three.txt'))}, {{ pinned: true }}); 0"); page.wait_for_timeout(200)
            page.evaluate(f"openSide({{ kind: 'session', sid: {json.dumps(other)} }}, {{ focus: false }}); 0")  # (its own side panel: each main tab has one)
            page.wait_for_function("() => S.side && !document.querySelector('#side').hidden", timeout=5000); page.wait_for_timeout(200)
            tc = center(page, f"#tabs .tab[data-file={json.dumps(str(d / 'three.txt'))}]")
            sc = center(page, "#sideframes")
            page.mouse.move(tc[0], tc[1]); page.mouse.down()
            page.mouse.move(tc[0] + 20, tc[1] + 10, steps=3); page.mouse.move(sc[0], sc[1], steps=10)
            self.assertEqual(page.evaluate(lbl), "Open beside", name)
            page.mouse.up()
            page.wait_for_function(f"() => S.side && S.side.path === {json.dumps(str(d / 'three.txt'))}", timeout=5000)
            page.wait_for_timeout(250)
            self.assertNotIn("f:" + str(d / "three.txt"), page.evaluate("allTabKeys()"), name)
            page.evaluate("closeAllSides(); 0")
            # a row of the Files panel → the tab row (a drag of the page's own: out of the panel, it opens)
            page.evaluate(f"closeFile({json.dumps(str(d / 'one.md'))}); S.left.shown = true; applyLeft(); setPanelTab('files'); revealFile({json.dumps(str(d / 'one.md'))}); 0")
            page.wait_for_selector('#plist .prow[data-k$="one.md"]', timeout=5000)
            r = page.evaluate("(() => { const t = document.querySelector('#tabs .tab').getBoundingClientRect(); return [t.left + 4, t.top + t.height / 2]; })()")
            page.drag_and_drop('#plist .prow[data-k$="one.md"]', "#tabs", target_position={"x": 4, "y": r[1] - page.evaluate("document.querySelector('#tabs').getBoundingClientRect().top")})
            page.wait_for_function(f"() => S.file === {json.dumps(str(d / 'one.md'))} && allTabKeys()[0] === {json.dumps('f:' + str(d / 'one.md'))}", timeout=5000)
            self.assertEqual(page.evaluate(lbl), "", name)
            # Finder → a folder of the Files tree: copied into it
            (d / f"in-{name}").mkdir(exist_ok=True)
            page.evaluate(f"refreshTree(panelRoot(), true); revealFile({json.dumps(str(d / f'in-{name}' / 'x'))}); 0")
            page.wait_for_selector(f'#plist .prow[data-k$="in-{name}"]', timeout=5000)
            fc = center(page, f'#plist .prow[data-k$="in-{name}"]')
            native("enter", fc[0], fc[1], [str(d / "four.txt")])
            self.assertEqual(page.evaluate(lbl), f"Copy into in-{name}", name)
            native("drop", fc[0], fc[1], [str(d / "four.txt")])
            for _ in range(50):
                if (d / f"in-{name}" / "four.txt").exists():
                    break
                page.wait_for_timeout(100)
            self.assertTrue((d / f"in-{name}" / "four.txt").exists(), name)
            self.assertTrue((d / "four.txt").exists(), name)  # (a copy: Finder's stays)

    def test_a_browsers_file_drop_opens_where_it_is_let_go(self):
        """A browser's drop of files (File objects, no paths): where it is let go decides, as the app's. The tab row:
        a tab of an uploaded copy, at the line shown; the right quarter, held: beside; the session view: the input; a
        Python file open: its path into it."""
        sid = self.new_session("browser drops")["id"]
        lbl = "(() => { const l = document.getElementById('droplbl'); return l && !l.hidden ? l.textContent : ''; })()"
        drag = """([type, x, y, name]) => { const dt = new DataTransfer(); dt.items.add(new File([name + '\\n'], name, { type: 'text/plain' }));
          const el = document.elementFromPoint(x, y);
          const ev = new DragEvent(type, { dataTransfer: dt, clientX: x, clientY: y, bubbles: true, cancelable: true }); el.dispatchEvent(ev);
          return ev.defaultPrevented; }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); closeAllSides(); 0"); page.wait_for_timeout(200)
            d = lambda typ, xy, f: page.evaluate(drag, [typ, xy[0], xy[1], f])
            # the tab row: a tab of a copy, first
            r = page.evaluate("(() => { const t = document.querySelector('#tabs .tab').getBoundingClientRect(); return [t.left + 4, t.top + t.height / 2]; })()")
            self.assertTrue(d("dragover", r, "b1.py"), name)
            self.assertEqual(page.evaluate(lbl), "Open as tab", name)
            self.assertTrue(d("drop", r, "b1.py"), name)
            page.wait_for_function("() => S.file && S.file.endsWith('b1.py') && S.file.includes('uploads')", timeout=5000)
            self.assertTrue(page.evaluate("allTabKeys()[0]").endswith("b1.py"), name)
            self.assertEqual(page.evaluate(lbl), "", name)
            up = page.evaluate("S.file")
            # an editor (that Python file): its path into it
            page.wait_for_selector("#fbody .cm-content", timeout=5000)
            ec = page.evaluate("(() => { const r = document.querySelector('#fbody .cm-content').getBoundingClientRect(); return [r.left + 40, r.top + 8]; })()")
            d("dragover", ec, "b2.txt"); self.assertEqual(page.evaluate(lbl), "Insert path", name)
            d("drop", ec, "b2.txt")
            page.wait_for_function(f"() => EDITORS.get({json.dumps(up)}).ed.getDoc().includes('b2.txt')", timeout=5000)
            # the right quarter, held: beside
            page.evaluate(f"switchTo({json.dumps(sid)}); closeAllSides(); 0")
            page.wait_for_function("() => !S.side && !S.file", timeout=5000); page.wait_for_timeout(150)
            mc = page.evaluate("(() => { const r = document.querySelector('#maincol').getBoundingClientRect(); return [r.right - 40, r.top + r.height / 2]; })()")
            d("dragover", mc, "b3.txt"); page.wait_for_timeout(350); d("dragover", mc, "b3.txt")
            self.assertEqual(page.evaluate(lbl), "Open beside", name)
            d("drop", mc, "b3.txt")
            page.wait_for_function("() => S.side && (S.side.path || '').endsWith('b3.txt')", timeout=5000)
            # the session view: the input
            page.evaluate("closeAllSides(); 0"); page.wait_for_timeout(150)
            cv = page.evaluate("(() => { const r = document.querySelector('#conv').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
            d("dragover", cv, "b4.txt"); self.assertEqual(page.evaluate(lbl), "Add to input", name)
            d("drop", cv, "b4.txt")
            page.wait_for_function("() => (input.value || '').includes('b4.txt')", timeout=5000)
            self.assertRegex(page.evaluate("input.value"), r"(^|\s)@\S*b4\.txt\s", name)
            page.evaluate("input.value = ''; saveDraft(); 0")

    def test_notes_move_by_dragging_in_the_notes_tree(self):
        """The Notes tree's rows move as the Files tree's do: a note onto a folder of the vault goes into it, a folder
        too, and one let go under no row goes to the vault itself."""
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('notes'); 0")
            page.wait_for_function("() => S.vault && document.querySelector('#plist .prow')", timeout=5000)
            v = Path(page.evaluate("S.vault"))
            box, sub = v / f"box-{name}", v / f"sub-{name}"
            box.mkdir(exist_ok=True); sub.mkdir(exist_ok=True); (sub / "inside.md").write_text("# in\n"); (box / "keep.md").write_text("# keep\n")
            (v / f"dragme-{name}.md").write_text("# drag me\n")
            try:
                page.evaluate("refreshTree(S.vault, true); 0")
                k = lambda rel: ("f:" if rel.endswith(".md") else "d:") + rel  # (the Notes tree: one root, keys without it)
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps(k(f'dragme-{name}.md'))}) && PROWS.some(r => r.k === {json.dumps(k(f'sub-{name}'))})", timeout=8000)
                self.assertTrue(page.evaluate(f"[...plist.querySelectorAll('.prow[data-k]')].find(x => x.dataset.k === {json.dumps(k(f'sub-{name}'))}).draggable"), name)
                drag = lambda src, dst: page.evaluate(f"""(() => {{
                  const el = k => [...plist.querySelectorAll('.prow[data-k]')].find(x => x.dataset.k === k);
                  const dt = new DataTransfer(), t = {json.dumps(dst)} ? el({json.dumps(dst)}) : plist;
                  el({json.dumps(src)}).dispatchEvent(new DragEvent('dragstart', {{ bubbles: true, dataTransfer: dt }}));
                  t.dispatchEvent(new DragEvent('dragover', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
                  t.dispatchEvent(new DragEvent('drop', {{ bubbles: true, cancelable: true, dataTransfer: dt }}));
                  dispatchEvent(new DragEvent('dragend', {{ bubbles: true }}));
                }})(); 0""")
                drag(k(f"dragme-{name}.md"), k(f"box-{name}"))
                self.wait_disk(box / f"dragme-{name}.md"); self.wait_gone(v / f"dragme-{name}.md")
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps(k(f'sub-{name}'))}) && !PROWS.some(r => r.k === {json.dumps(k(f'dragme-{name}.md'))})", timeout=8000)
                drag(k(f"sub-{name}"), k(f"box-{name}"))
                self.wait_disk(box / f"sub-{name}" / "inside.md"); self.wait_gone(sub)
                page.evaluate(f"toggleDir({json.dumps(f'box-{name}')}, true, S.vault); 0")
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps(k(f'box-{name}/dragme-{name}.md'))})", timeout=8000)
                drag(k(f"box-{name}/dragme-{name}.md"), "")
                self.wait_disk(v / f"dragme-{name}.md"); self.wait_gone(box / f"dragme-{name}.md")
            finally:
                import shutil; shutil.rmtree(box, ignore_errors=True); shutil.rmtree(sub, ignore_errors=True)
                (v / f"dragme-{name}.md").unlink(missing_ok=True)

    def test_files_from_outside_dropped_on_notes_go_into_the_vault(self):
        """Finder's files (the app's drop) or a browser's over the Notes panel: copied into the vault (the folder under
        the pointer, if one of the vault's)."""
        d = Path(self.work) / "outside-notes" / "fromfinder.md"; d.parent.mkdir(exist_ok=True)
        d.write_text("# from finder\n")
        drag = """([type, x, y, name]) => { const dt = new DataTransfer(); dt.items.add(new File(['x\\n'], name, { type: 'text/plain' }));
          const ev = new DragEvent(type, { dataTransfer: dt, clientX: x, clientY: y, bubbles: true, cancelable: true });
          document.elementFromPoint(x, y).dispatchEvent(ev); return ev.defaultPrevented; }"""
        lbl = "(() => { const l = document.getElementById('droplbl'); return l && !l.hidden ? l.textContent : ''; })()"
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('notes'); 0")
            page.wait_for_function("() => S.vault && document.querySelector('#plist .prow')", timeout=5000)
            vault = page.evaluate("S.vault")
            xy = page.evaluate("(() => { const r = document.querySelector('#plist').getBoundingClientRect(); return [r.left + r.width / 2, r.bottom - 20]; })()")
            page.evaluate(f"orbitDrop({json.dumps({'type': 'enter', 'x': xy[0], 'y': xy[1], 'paths': [str(d)]})}); 0")
            self.assertTrue(page.evaluate(lbl).startswith("Copy into"), name)
            page.evaluate(f"orbitDrop({json.dumps({'type': 'drop', 'x': xy[0], 'y': xy[1], 'paths': [str(d)]})}); 0")
            for _ in range(50):
                if list(Path(vault).rglob("fromfinder*.md")): break
                page.wait_for_timeout(100)
            self.assertTrue(list(Path(vault).rglob("fromfinder*.md")), name)
            self.assertTrue(page.evaluate(drag, ["dragover", xy[0], xy[1], f"browser-{name}.txt"]), name)
            self.assertTrue(page.evaluate(lbl).startswith("Copy into"), name)
            page.evaluate(drag, ["drop", xy[0], xy[1], f"browser-{name}.txt"])
            for _ in range(50):
                if list(Path(vault).rglob(f"browser-{name}.txt")): break
                page.wait_for_timeout(100)
            self.assertTrue(list(Path(vault).rglob(f"browser-{name}.txt")), name)
            for f in list(Path(vault).rglob("fromfinder*.md")) + list(Path(vault).rglob("browser-*.txt")): f.unlink()

    def test_change_server_in_the_apps(self):
        """The iPhone, iPad and Android apps keep the servers (OrbitNative.servers): the phone's Settings, its offline
        bar and the full page's Settings → Machines open their list. In a browser there is none to open."""
        for name, b in self.browsers.items():
            for native in (True, False):
                ctx = b.new_context(viewport={"width": 390, "height": 844})
                try:
                    if native:
                        ctx.add_init_script("""window.OrbitNative = { call: true, servers: true, version: 4, app: 'ios' }; window.__ops = [];
                          window.webkit = { messageHandlers: { orbit: { postMessage: m => window.__ops.push(m.op) } } };""")
                    page = ctx.new_page()
                    page.goto(f"http://127.0.0.1:{self.port}/m/"); page.wait_for_function("() => S.online", timeout=10000)
                    page.evaluate("settingsSheet(); 0"); page.wait_for_selector("#st-machines")
                    self.assertEqual(page.locator(".lrow[data-chserver]").count(), int(native), name)
                    if native:
                        page.locator(".lrow[data-chserver]").click()
                        self.assertEqual(page.evaluate("__ops.filter(o => o === 'servers').length"), 1, name)
                        page.evaluate("closeSheets(); setOnline(false); 0"); page.wait_for_timeout(500)
                        page.locator(".offline-bar:visible").first.click()
                        self.assertEqual(page.evaluate("__ops.filter(o => o === 'servers').length"), 2, name)
                finally:
                    ctx.close()

    def test_an_at_at_mention_names_the_session_and_sends_it_nothing(self):
        """@@Name in a request: this session is told which session it is (id, agent, folder, how to read it); the
        named session gets nothing."""
        a = self.new_session("mention from")["id"]
        b = self.new_session("mention target")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(a)}); 0"); page.wait_for_timeout(200)
            posted = []
            page.on("request", lambda r: "/mention" in r.url and posted.append(r.url))
            n_b = len(self.req("GET", f"/api/sessions/{b}/cards")[1]["cards"])
            page.evaluate("input.value = 'look at @@mention-target ' + " + json.dumps(name) + "; 0")
            page.evaluate("send(); 0")
            page.wait_for_function(f"() => [...document.querySelectorAll('#conv .card')].some(c => c.textContent.includes('is session {b}'))", timeout=5000)
            page.wait_for_timeout(300)
            self.assertEqual(posted, [], name)
            self.assertEqual(len(self.req("GET", f"/api/sessions/{b}/cards")[1]["cards"]), n_b, name)

    def test_a_card_over_a_pdf_form_is_over_its_fields(self):
        """A PDF with a form: PDF.js gives each field a z-index one step over the last (0, 2, 4 …); in the PDF's own
        stacking they went over the card under the text (z 5 and up), which then could not be read or typed in. Each
        page keeps its layers to itself (isolation), so a card is over every field."""
        self.experimental(True)
        for name, page in self.each():
            pdf = os.path.join(self.work, f"form-{name}.pdf")
            form_pdf(pdf, "Fill in the application form")
            self.open(page)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("document.querySelectorAll('#fbody .annotationLayer input').length >= 20", timeout=20000)
            page.wait_for_function("[...document.querySelectorAll('#fbody .textLayer span')].some(x => x.textContent.includes('application'))", timeout=20000)
            page.wait_for_timeout(300)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#fbody .textLayer span')].find(x => x.textContent.includes('application'));
              const n = s.firstChild, i = n.data.indexOf('application'); const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 11);
              getSelection().removeAllRanges(); getSelection().addRange(r); }""")
            page.evaluate("askPdf(); 0")
            page.wait_for_selector(".afpop.apdf", timeout=5000); page.wait_for_timeout(200)
            top = page.evaluate("Math.max(...[...document.querySelectorAll('#fbody .annotationLayer section')].map(x => +x.style.zIndex || 0))")
            self.assertGreater(top, page.evaluate("+document.querySelector('.afpop.apdf').style.zIndex"), name)  # (the case: fields numbered over it)
            hits = page.evaluate("""(() => { const r = document.querySelector('.afpop.apdf').getBoundingClientRect(), out = [];
              for (const fx of [0.2, 0.5, 0.8]) for (const fy of [0.2, 0.5, 0.8]) { const e = document.elementFromPoint(r.left + r.width * fx, r.top + r.height * fy);
                out.push(!!(e && e.closest('.afpop'))); } return out; })()""")
            self.assertEqual(hits, [True] * 9, name)
            page.click(".afpop.apdf .cm-content"); page.keyboard.type("can I sign it?")
            self.assertIn("can I sign it?", page.evaluate("ASIDE_CARDS[0].ed.getDoc()"), name)

    def test_cards_over_a_pdf_stay_and_are_windows(self):
        """(Req #68, #69) Cards over a PDF stay until closed, several at once, the one pressed in front; one with
        something typed asks before it closes; its edges resize it (the size kept for the next card), its head moves it
        (a dashed line to its text then), a double click on the head puts it back under its text; a zoom keeps them."""
        self.experimental(True)
        for name, page in self.each():
            pdf = os.path.join(self.work, f"win-{name}.pdf")
            text_pdf(pdf, ["Momentum works across asset classes", "Value is the other factor"])
            self.open(page)
            page.evaluate("LS.set('asideSize', {}); 0")
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("[...document.querySelectorAll('#fbody .textLayer span')].some(x => x.textContent.includes('Value'))", timeout=20000)
            page.wait_for_timeout(400)
            def ask(word, quote):  # (the keyboard out of any card first, as a click in the PDF takes it: a focused editor keeps the selection its own)
                page.evaluate(f"""() => {{ document.activeElement && document.activeElement.blur && document.activeElement.blur(); const s = [...document.querySelectorAll('#fbody .textLayer span')].find(x => x.textContent.includes({json.dumps(word)}));
                  const n = s.firstChild, i = n.data.indexOf({json.dumps(quote)}); const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + {len(quote)});
                  getSelection().removeAllRanges(); getSelection().addRange(r); }}""")
                page.evaluate("askPdf(); 0")
            ask("Momentum", "across asset"); ask("Value", "other factor")
            self.assertEqual(page.locator(".afpop.apdf").count(), 2, name)  # (both open)
            ask("Momentum", "across asset")
            self.assertEqual(page.locator(".afpop.apdf").count(), 2, name)  # (the same text: its card to the front)
            front = "ASIDE_CARDS[ASIDE_CARDS.length - 1].ctx.quote"
            self.assertEqual(page.evaluate(front), "across asset", name)
            page.dispatch_event(".afpop.apdf >> nth=1", "mousedown")
            self.assertEqual(page.evaluate(front), "other factor", name)
            z = page.evaluate("ASIDE_CARDS.map(x => +x.pop.style.zIndex)")
            self.assertLess(z[0], z[1], name)
            # something typed: × asks first (Cancel keeps it); Esc in an empty one closes that one only
            c1 = "ASIDE_CARDS.find(x => x.ctx.quote === 'across asset')"
            page.evaluate(f"{c1}.ed.setDoc('half a question'); {c1}.pop.querySelector('[data-afclose]').click(); 0")
            page.wait_for_selector(".dialog", timeout=3000)
            page.click(".dialog button:text-is('Cancel')"); page.wait_for_timeout(150)
            self.assertEqual(page.locator(".afpop.apdf").count(), 2, name)
            page.evaluate("ASIDE_CARDS.find(x => x.ctx.quote === 'other factor').ed.focus(); 0")
            page.keyboard.press("Escape"); page.wait_for_timeout(150)
            self.assertEqual(page.evaluate("ASIDE_CARDS.map(x => x.ctx.quote)"), ["across asset"], name)
            # a window: resized from its corner (kept), moved by its head (a dashed line), back with a double click
            r0 = page.evaluate(f"(() => {{ const r = {c1}.pop.getBoundingClientRect(); return [r.right, r.bottom, r.width, r.height]; }})()")
            page.mouse.move(r0[0] - 2, r0[1] - 2); page.mouse.down(); page.mouse.move(r0[0] - 82, r0[1] + 58, steps=5); page.mouse.up()
            w1 = page.evaluate(f"{c1}.pop.getBoundingClientRect().width")
            self.assertAlmostEqual(w1, r0[2] - 80, delta=6, msg=name)
            self.assertAlmostEqual(page.evaluate("LS.get('asideSize').w"), w1, delta=2, msg=name)
            hd = page.evaluate(f"(() => {{ const r = {c1}.pop.querySelector('.aabout').getBoundingClientRect(); return [r.left + 5, r.top + r.height / 2]; }})()")
            self.assertEqual(page.evaluate(f"{c1}.pop._leader.style.display"), "none", name)
            self.assertFalse(page.evaluate(f"{c1}.pop.querySelector('.acaret').hidden"), name)  # (under its text: the caret)
            page.mouse.move(*hd); page.mouse.down(); page.mouse.move(hd[0] + 40, hd[1] + 160, steps=5); page.mouse.up()
            self.assertEqual(page.evaluate(f"{c1}.pop._leader.style.display"), "", name)  # (moved away: the line)
            self.assertTrue(page.evaluate(f"{c1}.pop.querySelector('.acaret').hidden"), name)
            page.dblclick(".afpop.apdf .aabout"); page.wait_for_timeout(100)
            self.assertEqual(page.evaluate(f"{c1}.pop._leader.style.display"), "none", name)
            # a zoom keeps it; then × with its text: Close
            page.evaluate("pdfZoom(pdfShown(), 1); 0"); page.wait_for_timeout(800)
            self.assertEqual(page.locator(".afpop.apdf").count(), 1, name)
            page.evaluate(f"{c1}.pop.querySelector('[data-afclose]').click(); 0")
            page.wait_for_selector(".dialog", timeout=3000)
            page.click(".dialog button:text-is('Collapse')"); page.wait_for_timeout(150)
            self.assertEqual(page.locator(".afpop").count(), 0, name)
            # the next card: the size kept
            ask("Value", "other factor")
            self.assertAlmostEqual(page.evaluate("document.querySelector('.afpop.apdf').getBoundingClientRect().width"), w1, delta=6, msg=name)
            page.evaluate("ASIDE_CARDS.slice().forEach(asideCardDrop); closeFile(S.file); 0")

    def test_notes_in_a_pdf_and_a_markdown_file(self):
        """(Req #68) A Note: a card's other kind, for yourself; nothing goes to an agent. In a PDF it is kept in the
        PDF's notes as a "> [!note]" callout with the text's page, its highlight in a tint of its own; Delete (asked
        first) takes it out; Ask about this turns it into a question (sent, answered under it). In a Markdown file it
        is a callout under the paragraph, with Ask about this on it."""
        self.experimental(True)
        sid = self.new_session("notes-kind")["id"]
        for name, page in self.each():
            pdf = os.path.join(self.work, f"note-{name}.pdf")
            text_pdf(pdf, ["Momentum works across asset classes"])
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("[...document.querySelectorAll('#fbody .textLayer span')].some(x => x.textContent.includes('Momentum'))", timeout=20000)
            page.wait_for_timeout(300)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#fbody .textLayer span')].find(x => x.textContent.includes('Momentum'));
              const n = s.firstChild, i = n.data.indexOf('across'); const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 12);
              getSelection().removeAllRanges(); getSelection().addRange(r); }""")
            n0 = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            page.evaluate("noteInPdf(); 0")
            page.wait_for_selector(".afpop.apdf.amode-note .aed .cm-content", timeout=3000)
            page.keyboard.type("check the 2008 drawdown"); page.keyboard.press("Meta+Enter")
            page.wait_for_selector(".afpop.apdf .aitem.anoteitem", timeout=5000)
            self.assertIn("check the 2008 drawdown", page.inner_text(".afpop.apdf .anoteitem"), name)
            notes = page.evaluate("pdfShown().notes")
            text = Path(notes["path"]).read_text()
            self.assertIn("> [!note] check the 2008 drawdown\n> *p.1* › “across asset”", text, name)
            self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), n0, name)  # (nothing sent)
            page.wait_for_selector("#fbody .textLayer mark.ahl.note", timeout=5000)  # (its own tint)
            # Delete (asked first)
            page.click(".afpop.apdf [data-andel]")
            page.wait_for_selector(".dialog", timeout=3000); page.click(".dialog button:text-is('Delete')")
            page.wait_for_function("() => !document.querySelector('.afpop.apdf .anoteitem')", timeout=5000)
            self.assertNotIn("[!note]", Path(notes["path"]).read_text(), name)
            # another, then Ask about this: a question now, answered
            page.evaluate("ASIDE_CARDS[0].ed.focus(); 0")
            page.keyboard.type("is it robust?"); page.keyboard.press("Meta+Enter")
            page.wait_for_selector(".afpop.apdf [data-anask]", timeout=5000)
            page.click(".afpop.apdf [data-anask]")
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apdf'); return c && /answer: About this part of/.test(c.innerText); }", timeout=10000)
            t2 = Path(notes["path"]).read_text()
            self.assertNotIn("[!note]", t2, name)
            self.assertRegex(t2, r"> \[!question\]-? is it robust\? · \[#\d+\]\(orbit://session/")
            self.assertFalse(page.evaluate("ASIDE_CARDS[0].pop.classList.contains('amode-note')"), name)
            page.evaluate("ASIDE_CARDS.slice().forEach(asideCardDrop); closeFile(S.file); 0")
            # a Markdown file: a callout under the paragraph, Ask about this on it
            p = Path(self.work) / f"note-{name}.md"
            p.write_text("# Plan\n\nWe rank stocks by rank IC each month.\n\nNext paragraph.\n")
            page.evaluate(f"openFile({json.dumps(str(p))}, {{ pinned: true }}); 0")
            page.wait_for_function(f"() => {{ const e = EDITORS.get({json.dumps(str(p))}); return e && e.ed; }}", timeout=8000)
            ed = f"EDITORS.get({json.dumps(str(p))}).ed"
            page.evaluate(f"(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf('rank IC'); v.focus(); v.dispatch({{ selection: {{ anchor: i, head: i + 7 }} }}); }})()")
            page.evaluate("noteInFile(); 0")
            page.wait_for_selector("#fbody .afield.amode-note .aed .cm-content", timeout=3000)
            page.wait_for_function("() => !!(document.activeElement && document.activeElement.closest('.afield'))", timeout=3000)
            page.keyboard.type("IC is noisy monthly"); page.keyboard.press("Meta+Enter")
            page.wait_for_function(f"() => {ed}.getDoc().includes('[!note]')", timeout=5000)
            for _ in range(50):
                if "[!note]" in p.read_text():
                    break
                page.wait_for_timeout(100)
            self.assertIn("each month.\n\n> [!note] IC is noisy monthly\n\nNext paragraph.", p.read_text(), name)
            page.evaluate(f"{ed}.view.dispatch({{ selection: {{ anchor: 0 }} }}); 0")
            page.wait_for_selector("#fbody .cm-lp-callout [data-cact='noteask']", timeout=5000)
            page.dispatch_event("#fbody .cm-lp-callout [data-cact='noteask']", "mousedown")
            page.wait_for_function(f"() => {ed}.getDoc().includes('orbit://session/')", timeout=10000)
            for _ in range(150):
                if "[!note]" not in p.read_text() and "answer: About" in p.read_text():
                    break
                page.wait_for_timeout(100)
            t3 = p.read_text()
            self.assertNotIn("[!note]", t3, (name, page.evaluate(f"[{ed}.getDoc(), EDITORS.get({json.dumps(str(p))}).dirty, !!EDITORS.get({json.dumps(str(p))}).conflict]")))
            self.assertRegex(t3, r"each month\.\n\n> \[!question\]-? IC is noisy monthly · \[#\d+\]\(orbit://session/[\w-]+#\d+\)\n> answer: About this part of")
            page.evaluate("closeFile(S.file); 0")

    def test_one_context_menu_in_every_document(self):
        """(Req #68) A right click gives the same items for the same thing in a PDF, a Markdown file, an answer and a
        page Orbit shows: on a selection Ask · Note · Quote · Quote to… · Copy · Copy as quote · Search in Orbit; on a
        link Open · Open beside · Copy link; with nothing selected the document's own (a PDF:
        zoom, go to page; a page: zoom). Its Note opens a note's card. (Copy is not pressed: the clipboard is left.)"""
        self.experimental(True)
        sid = self.new_session("docmenu")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "say [a link](https://example.com/x) here"})
        self.wait_card(sid, 1, "completed")
        labels = lambda: page.eval_on_selector_all(".menu .row .lbl", "els => els.map(e => e.textContent)")
        sel_items = ["Ask", "Note", "Copy", "Copy as quote", "Search in Orbit", "Quote to…"]
        def right_click_range(fr_or_page, js_range):  # (a right click in the middle of the selection's rect)
            r = fr_or_page.evaluate(f"(() => {{ const r = ({js_range})(); getSelection().removeAllRanges(); getSelection().addRange(r); const b = r.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }})()")
            return r
        for name, page in self.each():
            # a PDF
            pdf = os.path.join(self.work, f"menu-{name}.pdf")
            text_pdf(pdf, ["Momentum works across asset classes", "Second page"])
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("[...document.querySelectorAll('#fbody .textLayer span')].some(x => x.textContent.includes('Momentum'))", timeout=20000)
            page.wait_for_timeout(300)
            x, y = right_click_range(page, """() => { const s = [...document.querySelectorAll('#fbody .textLayer span')].find(x => x.textContent.includes('Momentum'));
              const n = s.firstChild, i = n.data.indexOf('across'), r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 12); return r; }""")
            page.mouse.click(x, y, button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in sel_items:
                self.assertIn(want, got, (name, "pdf", got))
            self.assertTrue(any(g.startswith("Quote ") and g != "Quote to…" for g in got), got)
            page.keyboard.press("n")  # (its key)
            page.wait_for_selector(".afpop.apdf.amode-note", timeout=3000)
            page.evaluate("ASIDE_CARDS.slice().forEach(asideCardDrop); getSelection().removeAllRanges(); 0")
            box = page.evaluate("(() => { const r = document.querySelector('#fbody .page[data-page-number=\"1\"]').getBoundingClientRect(), sc = document.querySelector('#fbody .pdfscroll').getBoundingClientRect(); return [r.left + 30, Math.min(r.bottom, sc.bottom) - 30]; })()")
            page.mouse.click(box[0], box[1], button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in ("Zoom in", "Zoom out", "Fit the width", "Go to page…"):
                self.assertIn(want, got, (name, "pdf nothing", got))
            page.keyboard.press("Escape"); page.evaluate("closeFile(S.file); 0")
            # a Markdown file: the selection, then a link
            md = Path(self.work) / f"menu-{name}.md"
            md.write_text("# Plan\n\nWe rank stocks by rank IC each month.\n\nSee [the docs](https://example.com/docs) for more.\n")
            page.evaluate(f"openFile({json.dumps(str(md))}, {{ pinned: true }}); 0")
            page.wait_for_function(f"() => {{ const e = EDITORS.get({json.dumps(str(md))}); return e && e.ed; }}", timeout=8000)
            ed = f"EDITORS.get({json.dumps(str(md))}).ed"
            page.evaluate(f"(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf('rank IC'); v.focus(); v.dispatch({{ selection: {{ anchor: i, head: i + 7 }} }}); }})()")
            page.wait_for_timeout(200)
            c = page.evaluate(f"(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf('rank IC') + 3, r = v.coordsAtPos(i); return [r.left, (r.top + r.bottom) / 2]; }})()")
            page.mouse.click(c[0], c[1], button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in sel_items:
                self.assertIn(want, got, (name, "md", got))
            page.evaluate("closeModal(); 0")
            page.evaluate(f"{ed}.view.dispatch({{ selection: {{ anchor: 0 }} }}); 0"); page.wait_for_timeout(500)  # (the last menu's close settled)
            lk = page.evaluate("(() => { const a = [...document.querySelectorAll('#fbody .cm-content *')].find(x => x.textContent === 'the docs' && !x.children.length); const r = a.getBoundingClientRect(); return [r.left + 5, r.top + r.height / 2]; })()")
            page.mouse.click(lk[0], lk[1], button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            self.assertEqual(labels(), ["Open", "Open beside", "Copy link"], name)
            page.keyboard.press("Escape")
            # nothing selected, on its blank part (under the text): editing, then the file's own menu (its tab's)
            bl = page.evaluate("(() => { const r = document.querySelector('#fbody .cm-content').getBoundingClientRect(), sc = document.querySelector('#fbody .cm-scroller').getBoundingClientRect(); return [r.left + 40, Math.min(sc.bottom - 20, r.bottom + 60)]; })()")
            page.mouse.click(bl[0], bl[1], button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            self.assertEqual(got[:3], ["Paste", "Select all", "Find…"], (name, got))
            for want in ("Copy path", "Open in Finder", "Rename…", "Reload from disk"):
                self.assertIn(want, got, (name, got))
            self.assertNotIn("Open", got, name)
            page.keyboard.press("Escape"); page.evaluate(f"closeFile(S.file); switchTo({json.dumps(sid)}); 0")
            # an answer: the selection, a link
            page.wait_for_selector("#cards .card .ans .md", timeout=8000)
            x, y = right_click_range(page, """() => { const w = document.createTreeWalker(document.querySelector('#cards .card .ans .md'), NodeFilter.SHOW_TEXT);
              for (let n; (n = w.nextNode());) { const i = n.data.indexOf('answer'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 6); return r; } } }""")
            page.mouse.click(x, y, button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in sel_items:  # (Note too: an answer's notes are the session's)
                self.assertIn(want, got, (name, "answer", got))
            page.keyboard.press("Escape"); page.evaluate("getSelection().removeAllRanges(); 0")
            page.click("#cards .card .ans a[href^='https://example.com']", button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            self.assertEqual(labels(), ["Open", "Open beside", "Copy link"], name)
            page.keyboard.press("Escape")
            # the rest of the conversation: a request (its own), its text selected (the selection's, no Ask: it is no
            # answer), the empty part (the session's menu)
            page.evaluate("closeModal(); getSelection().removeAllRanges(); 0")
            page.click("#card-1 .req", button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            self.assertEqual(labels(), ["Copy request", "Copy as quote", "Quote into docmenu", "Copy link", "Search in Orbit"], name)
            page.evaluate("closeModal(); 0")
            rx, ry = right_click_range(page, """() => { const w = document.createTreeWalker(document.querySelector('#card-1 .req'), NodeFilter.SHOW_TEXT);
              for (let n; (n = w.nextNode());) { const i = n.data.indexOf('link'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 4); return r; } } }""")
            page.mouse.click(rx, ry, button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            self.assertIn("Copy as quote", got, (name, got)); self.assertNotIn("Ask", got, (name, got))
            page.evaluate("closeModal(); getSelection().removeAllRanges(); 0")
            gap = page.evaluate("(() => { const c = $('#cards').getBoundingClientRect(), last = [...document.querySelectorAll('#cards .card')].pop().getBoundingClientRect(); return [c.left + 30, Math.min(c.bottom - 10, last.bottom + 30)]; })()")
            page.mouse.click(gap[0], gap[1], button="right")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in ("Rename", "Copy link"):
                self.assertIn(want, got, (name, "conversation", got))
            page.evaluate("closeModal(); 0")
            # a page Orbit shows: the selection; nothing selected: its zoom
            html = os.path.join(self.work, f"menu-{name}.html")
            Path(html).write_text("<!doctype html><html><head><title>Menu page</title></head><body><h1>Report</h1><p>Momentum works across asset classes.</p></body></html>")
            page.evaluate(f"showAsPage({json.dumps(html)}); 0")
            fr = None
            for _ in range(80):
                fr = next((f for f in page.frames if "/show/" in f.url and f.evaluate("window.__ORBIT_PAGE__ ? window.__ORBIT_PAGE__.source : ''") == html), None)
                if fr is not None and fr.evaluate("!!window.__orbitPageAsides"):
                    break
                page.wait_for_timeout(100)
            page.wait_for_timeout(300)
            fx, fy = right_click_range(fr, """() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
              for (let n; (n = w.nextNode());) { const i = n.data.indexOf('across asset'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 12); return r; } } }""")
            fr.evaluate(f"document.elementFromPoint({fx}, {fy}).dispatchEvent(new MouseEvent('contextmenu', {{ bubbles: true, cancelable: true, clientX: {fx}, clientY: {fy} }}))")
            page.wait_for_selector(".menu .row", timeout=3000)
            got = labels()
            for want in sel_items:
                self.assertIn(want, got, (name, "page", got))
            page.evaluate("closeModal(); 0"); page.wait_for_function("() => !document.querySelector('.menu')", timeout=3000)
            fr.evaluate("getSelection().removeAllRanges(); document.querySelector('h1').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 10, clientY: 10 }))")
            page.wait_for_selector(".menu .row", timeout=3000)
            self.assertEqual(labels()[:3], ["Zoom in", "Zoom out", "Actual size"], name)
            page.keyboard.press("Escape")
            page.evaluate("closeAllSides(); 0")

    def test_a_cards_highlight_toggles_it_and_delete_takes_it_out(self):
        """(Req #71) A PDF selection gets Note beside Ask (an answer's does not: no notes file); a click on a highlight
        opens its card and a click again collapses it; the head says Collapse and Delete; Delete (asked first, saying
        the answer goes too) takes the question and its answer out of the notes, the highlight with it."""
        self.experimental(True)
        sid = self.new_session("toggle-delete")["id"]
        for name, page in self.each():
            pdf = os.path.join(self.work, f"del-{name}.pdf")
            text_pdf(pdf, ["Momentum works across asset classes"])
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("[...document.querySelectorAll('#fbody .textLayer span')].some(x => x.textContent.includes('Momentum'))", timeout=20000)
            page.wait_for_timeout(300)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#fbody .textLayer span')].find(x => x.textContent.includes('Momentum'));
              const n = s.firstChild, i = n.data.indexOf('across'), r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 12);
              getSelection().removeAllRanges(); getSelection().addRange(r); document.dispatchEvent(new Event('selectionchange')); }""")
            page.wait_for_selector("#notebtn.show", timeout=3000)  # (Note beside Ask)
            self.assertGreater(page.evaluate("parseFloat($('#notebtn').style.left)"), page.evaluate("parseFloat($('#askbtn').style.left)"), name)
            page.dispatch_event("#askbtn", "mousedown")
            page.wait_for_selector(".afpop.apdf .aed .cm-content", timeout=3000)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.afpop.apdf .ahead .btn')].filter(b => !b.hidden).map(b => b.textContent)"), ["Collapse"], name)
            page.keyboard.type("does it hold?"); page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => { const c = document.querySelector('.afpop.apdf'); return c && /answer: About this part of/.test(c.innerText); }", timeout=10000)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.afpop.apdf .ahead .btn')].filter(b => !b.hidden).map(b => b.textContent)"), ["Notes", "Delete", "Collapse"], name)
            page.click(".afpop.apdf [data-afclose]"); page.wait_for_timeout(150)
            self.assertEqual(page.locator(".afpop").count(), 0, name)
            mark = "#fbody .page[data-page-number='1'] .textLayer mark.ahl"
            page.wait_for_selector(mark, timeout=5000)
            page.evaluate("getSelection().removeAllRanges(); 0")
            page.locator(mark).locator("visible=true").first.click(); page.wait_for_selector(".afpop.apdf", timeout=3000)
            page.locator(mark).locator("visible=true").first.click(); page.wait_for_timeout(200)
            self.assertEqual(page.locator(".afpop").count(), 0, name)  # (a click again: collapsed)
            page.locator(mark).locator("visible=true").first.click(); page.wait_for_selector(".afpop.apdf", timeout=3000)
            notes = page.evaluate("pdfShown().notes")["path"]
            page.click(".afpop.apdf [data-afdel]")
            page.wait_for_selector(".dialog", timeout=3000)
            self.assertIn("this question and its answer and the highlight", page.inner_text(".dialog").lower(), name)
            page.click(".dialog button:text-is('Delete')")
            page.wait_for_function("() => !document.querySelector('.afpop')", timeout=5000)
            for _ in range(50):
                if "[!question]" not in Path(notes).read_text():
                    break
                page.wait_for_timeout(100)
            self.assertNotIn("[!question]", Path(notes).read_text(), name)
            page.wait_for_function(f"() => !document.querySelector({json.dumps(mark)})", timeout=5000)  # (its highlight gone)
            page.evaluate("closeFile(S.file); 0")

    def test_a_page_of_no_known_session_opens_in_the_window_in_use(self):
        """(Req #70) An agent's page whose session is not known (no $ORBIT_SESSION, none found) opens beside the window
        in use only (the one focused last); every other window offers it in a toast, not a copy beside each."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1280, "height": 860})
            try:
                one, two = ctx.new_page(), ctx.new_page()
                for pg in (one, two):
                    self.open(pg)
                    pg.evaluate("document.hasFocus = () => false; removeEventListener('focus', markWinInUse); closeAllSides(); 0")  # (no stray focus: the test says which is in use)
                one.evaluate("localStorage.setItem('orbit.winInUse', WIN_ID); 0")  # (the window in use)
                m = {"t": "show", "id": "x1", "url": "https://example.com/report", "title": "Report", "by": "", "sid": ""}
                for pg in (one, two):
                    pg.evaluate(f"agentOpened({json.dumps(m)}); 0")
                one.wait_for_function("() => (sideEntry() || {list: []}).list.some(x => x.url === 'https://example.com/report')", timeout=3000)
                self.assertFalse(two.evaluate("(sideEntry() || {list: []}).list.some(x => x.url === 'https://example.com/report')"), name)
                self.assertIn("click to show it beside", two.inner_text("#toast"), name)
            finally:
                ctx.close()

    def test_a_note_on_an_answer(self):
        """A Note on an answer's text (in the conversation too): its field under the paragraph; kept in the session's
        notes (<vault>/Session notes/, a callout whose second line links the answer), nothing sent; the text
        highlighted in a tint of its own, its card folded to its first line until a click; Delete takes it out; Ask
        about this makes it a question asked in place."""
        self.experimental(True)
        sid = self.new_session("answer-notes")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "momentum across asset classes"})
        self.wait_card(sid, 1, "completed")
        root = self.req("GET", "/api/notes/info")[1]["root"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_selector("#card-1 .ans .md", timeout=5000)
            n0 = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            sel = """() => { const w = document.createTreeWalker(document.querySelector('#card-1 .ans .md'), NodeFilter.SHOW_TEXT);
              for (let n; (n = w.nextNode());) { const i = n.data.indexOf('asset'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 5);
                getSelection().removeAllRanges(); getSelection().addRange(r); return; } } }"""
            page.evaluate(sel); page.evaluate("document.dispatchEvent(new Event('selectionchange')); 0")
            page.wait_for_selector("#notebtn.show", timeout=3000)  # (Note beside Ask, in an answer too)
            page.dispatch_event("#notebtn", "mousedown")
            page.wait_for_selector("#card-1 [data-sndraft] .aed .cm-content", timeout=3000)
            page.wait_for_function("() => !!(document.activeElement && document.activeElement.closest('[data-sndraft]'))", timeout=3000)
            page.keyboard.type(f"check this {name}"); page.keyboard.press("Meta+Enter")
            page.wait_for_selector("#card-1 mark.ahl.note[data-snote]", timeout=5000)
            self.assertEqual(page.inner_text("#card-1 mark.ahl.note"), "asset", name)
            path = page.evaluate(f"SNOTES.get({json.dumps(sid)}).path")
            self.assertIn("/Session notes/", path, name)
            text = Path(path).read_text()
            self.assertIn(f"Source: orbit://session/{sid}", text, name)
            self.assertIn(f"> [!note] check this {name}\n> [#1](orbit://session/{sid}#1) › “asset”", text, name)
            self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), n0, name)  # (nothing sent)
            box = f"#card-1 .anotebox[data-snbox]"
            self.assertIn(f"check this {name}", page.inner_text(box), name)
            # just kept: open; a click on the highlight folds it, again opens it; Ask about this: a question asked in place
            page.wait_for_selector(f"{box}:not(.shut) [data-snask]", timeout=3000)
            page.evaluate("document.querySelector('#card-1 mark.ahl.note').click(); 0")
            page.wait_for_selector(f"{box}.shut", timeout=3000)
            page.click(f"{box} .ahead"); page.wait_for_selector(f"{box} [data-snask]", timeout=3000)
            page.click(f"{box} [data-snask]")
            page.wait_for_function(f"() => (S.cards.get({json.dumps(sid)}) || []).some(c => c.origin && c.origin.kind === 'aside' && c.origin.ask.includes('check this {name}'))", timeout=10000)
            for _ in range(50):
                if f"check this {name}" not in Path(path).read_text():
                    break
                page.wait_for_timeout(100)
            self.assertNotIn(f"check this {name}", Path(path).read_text(), name)
            # another, then Delete
            page.evaluate("document.activeElement && document.activeElement.blur(); 0")  # (out of the question's field, as a click in the answer)
            page.evaluate(sel); page.evaluate("noteInAnswer(); 0")
            page.wait_for_function("() => !!(document.activeElement && document.activeElement.closest('[data-sndraft]'))", timeout=3000)
            page.keyboard.type("to delete"); page.keyboard.press("Meta+Enter")
            page.wait_for_selector(f"{box}:not(.shut) [data-sndel]", timeout=5000)
            page.click(f"{box} [data-sndel]")
            page.wait_for_selector(".dialog", timeout=3000); page.click(".dialog button:text-is('Delete')")
            page.wait_for_function("() => !document.querySelector('#card-1 .anotebox')", timeout=5000)
            self.assertNotIn("to delete", Path(path).read_text(), name)

    def test_a_pdf_highlight_finds_a_word_split_at_a_line_end(self):
        """A PDF's question is highlighted though its text ran over a line's end with a hyphen: "retrieval-" / "augmented"
        on the page, "retrievalaugmented" as selected (hyphens are not compared, as whitespace is not)."""
        self.experimental(True)  # (Experimental: on for this test)
        for name, page in self.each():
            pdf = os.path.join(self.work, f"hyph-{name}.pdf")
            text_pdf(pdf, ["Transformers and retrieval-\naugmented methods are used"])
            self.open(page)
            page.evaluate(f"openFile({json.dumps(pdf)}, {{pinned: true}}); 0")
            page.wait_for_function("document.querySelectorAll('#fbody .page[data-page-number=\"1\"] .textLayer span').length >= 2", timeout=20000)
            ref = page.evaluate("pdfShown().ref")
            n = self.req("POST", "/api/pdfnotes", {"source": ref, "title": f"hyph {name}", "create": True})[1]
            self.req("POST", "/api/pdfnotes/append", {"path": n["path"], "text": "> [!question] why? · [#9](orbit://session/s1#9)\n> *p.1* › “retrievalaugmented methods”\n>\n> Because."})
            page.evaluate("pdfNotesLoad(pdfShown()); 0")
            page.wait_for_selector("#fbody .page[data-page-number='1'] .textLayer mark.ahl[data-pdfaside]", timeout=5000)
            got = page.evaluate("[...document.querySelectorAll('#fbody .page[data-page-number=\"1\"] .textLayer mark.ahl')].map(m => m.textContent).join('|')")
            self.assertIn("retrieval", got, name); self.assertIn("augmented", got, name)

    def test_a_side_tabs_file_fills_its_pane(self):
        """A file in a side tab has no reading column (the main pane keeps its 820px): its lines fill the pane; an image
        alone on its line scales with the pane, one inline with text keeps the small cap."""
        import base64, urllib.parse
        d = Path(self.work, "wide"); d.mkdir(exist_ok=True)
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
        (d / "big.png").write_bytes(png)
        md = d / "wide.md"
        md.write_text("# Wide\n\n" + "word " * 400 + "\n\n![big](big.png)\n\nInline ![small](big.png) here.\n")
        for name, page in self.each():
            page.set_viewport_size({"width": 1600, "height": 900})
            spec = urllib.parse.quote(json.dumps({"kind": "file", "path": str(md)}))
            page.goto(f"http://127.0.0.1:{self.port}/?embedtab={spec}")
            page.wait_for_selector("#fbody .cm-content .cm-lp-img.solo img", timeout=10000)
            page.wait_for_timeout(300)
            w = page.evaluate("[document.querySelector('#fbody .cm-content').getBoundingClientRect().width, innerWidth]")
            self.assertGreater(w[0], w[1] - 80, (name, w))  # (the pane's width, not 820px)
            solo = page.evaluate("getComputedStyle(document.querySelector('#fbody .cm-lp-img.solo img')).maxWidth")
            inline = page.evaluate("getComputedStyle(document.querySelector('#fbody .cm-lp-img:not(.solo) img')).maxWidth")
            self.assertEqual((solo, inline), ("100%", "260px"), name)
            page.screenshot(path=f"/tmp/orbit-side-wide-{name}.png")
            # the main pane keeps its reading column
            page.goto(f"http://127.0.0.1:{self.port}/")
            page.wait_for_function("() => typeof S !== 'undefined' && S.loaded !== false", timeout=10000)
            page.evaluate(f"openFile({json.dumps(str(md))}); 0")
            page.wait_for_selector("#fbody .cm-content", state="attached", timeout=10000)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#fbody .cm-content')).maxWidth"), "820px", name)

    def test_a_folded_callout_opens_on_its_head(self):
        """"> [!question]- …" (an answered aside is written so) is folded; a click on its head opens it, another folds it
        again (its widget is drawn anew each time: the open state is part of what it shows)."""
        md = Path(self.work, "folded.md")
        md.write_text("# Folded\n\n> [!question]- Why rank? · [#3](orbit://session/x#3)\n> Because ranks are robust.\n\nTail.\n")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(md))}); 0")
            page.wait_for_selector("#fbody .cm-lp-callout.shut", timeout=10000)
            self.assertEqual(page.locator("#fbody .cm-lp-cbody").count(), 0, name)
            page.dispatch_event("#fbody .cm-lp-chead", "mousedown")
            page.wait_for_selector("#fbody .cm-lp-callout:not(.shut) .cm-lp-cbody", timeout=3000)
            self.assertIn("Because ranks are robust", page.inner_text("#fbody .cm-lp-cbody"), name)
            page.dispatch_event("#fbody .cm-lp-chead", "mousedown")
            page.wait_for_selector("#fbody .cm-lp-callout.shut", timeout=3000)
            # the arrow itself (the title ends with a link right before it): a 24 px target that folds and opens
            self.assertGreaterEqual(page.evaluate("document.querySelector('#fbody .cm-lp-cfold').getBoundingClientRect().width"), 24, name)
            page.dispatch_event("#fbody .cm-lp-cfold", "mousedown")
            page.wait_for_selector("#fbody .cm-lp-callout:not(.shut) .cm-lp-cbody", timeout=3000)

    def test_the_agents_question_on_its_card(self):
        """What the agent asks shows on the running request's card: the question, what is at stake, its choices (a
        click, or 1–3 with the conversation in focus), a field when it takes a typed answer (⏎ sends; a redraw keeps
        what was typed); once answered, one line."""
        sid = self.new_session("asks-ui")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "slow job"})
        self.wait_card(sid, 1, ("running",))
        ask = {"id": "ask-1", "kind": "command", "title": "Run this command?", "detail": "$ rm -rf /tmp/x", "default": "decline",
               "options": [{"id": "accept", "label": "Allow once"}, {"id": "acceptForSession", "label": "Allow for this session"},
                           {"id": "decline", "label": "Deny"}], "text": False, "timeout": 600, "at": time.time(), "done": False}
        q = {"id": "ask-2", "kind": "question", "title": "What name?", "detail": "", "options": [], "text": True,
             "default": "", "timeout": 600, "at": time.time(), "done": False}
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_selector("#card-1", timeout=8000)
            page.evaluate(f"""() => {{ window.SENT = []; window.api = async (m, url, b) => {{ SENT.push([url, b]); return {{ok: true}}; }};
              const c = S.cards.get({json.dumps(sid)}).find(x => x.id === 1); c.asks = [{json.dumps(ask)}]; renderCard(c); }}""")
            page.wait_for_selector("#card-1 .needs [data-askopt=accept]", timeout=3000)
            self.assertIn("$ rm -rf /tmp/x", page.inner_text("#card-1 .needs"), name)
            page.screenshot(path=f"/tmp/orbit-ask-{name}.png")
            page.click("#card-1 .needs [data-askopt=accept]")
            page.wait_for_function("() => SENT.length === 1", timeout=3000)
            self.assertEqual(page.evaluate("SENT[0]"), [f"/api/sessions/{sid}/answer", {"id": "ask-1", "option": "accept"}], name)
            page.focus("#conv"); page.keyboard.press("3")
            page.wait_for_function("() => SENT.length === 2", timeout=3000)
            self.assertEqual(page.evaluate("SENT[1][1]"), {"id": "ask-1", "option": "decline"}, name)
            # a typed answer: kept across a redraw, ⏎ sends
            page.evaluate(f"() => {{ const c = S.cards.get({json.dumps(sid)}).find(x => x.id === 1); c.asks = [{{...c.asks[0], done: true, answer: 'Allow once', by: 'user'}}, {json.dumps(q)}]; renderCard(c); }}")
            page.click("#card-1 .ask-text"); page.keyboard.type("orbit-db")
            page.evaluate(f"renderCard(S.cards.get({json.dumps(sid)}).find(x => x.id === 1)); 0")
            self.assertEqual(page.input_value("#card-1 .ask-text"), "orbit-db", name)
            page.keyboard.press("Enter")
            page.wait_for_function("() => SENT.length === 3", timeout=8000)
            self.assertEqual(page.evaluate("SENT[2][1]"), {"id": "ask-2", "text": "orbit-db"}, name)
            self.assertIn("Allow once", page.inner_text("#card-1 .asked"), name)
        self.req("POST", f"/api/sessions/{sid}/stop")

    def test_a_question_never_sent_is_sent_again(self):
        """A placeholder in a file whose request was never made (the server restarting as it was asked: a real one,
        2026-12-02) is not left "Sending…": opening the file asks the server (GET /api/asides) and its head says Not
        sent, with Send again (to the session, a failed try retried) and Remove."""
        import urllib.parse
        self.experimental(True)
        sid = self.new_session("unsent")["id"]
        for name, page in self.each():
            aid = f"alost{name}"
            md = Path(self.work, f"unsent-{name}.md")
            md.write_text(f"# U\n\nRank IC is used here.\n\n> [!question] why rank? · [#…](orbit://aside/{aid})\n> *Answering…*\n\nTail.\n")
            self.assertEqual(self.req("GET", "/api/asides?path=" + urllib.parse.quote(str(md)))[1]["asides"], {}, name)
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.evaluate("""() => { const real = window.api; window.FAILS = 1;
              window.api = (m, url, b, o) => (m === "POST" && url.endsWith("/send") && FAILS-- > 0)
                ? Promise.reject(Object.assign(new Error("Bad Gateway"), { status: 502 })) : real(m, url, b, o); }""")
            page.evaluate(f"openFile({json.dumps(str(md))}); 0")
            page.wait_for_selector(f"#fbody .cm-lp-callout [data-cact='resend:{aid}']", timeout=10000)
            self.assertIn("Not sent", page.inner_text("#fbody .cm-lp-callout"), name)
            page.screenshot(path=f"/tmp/orbit-unsent-{name}.png")
            page.dispatch_event(f"#fbody .cm-lp-callout [data-cact='resend:{aid}']", "mousedown")
            end = time.time() + 15
            while time.time() < end and "orbit://session/" not in md.read_text():
                time.sleep(0.2)
            text = md.read_text()
            self.assertIn("> [!question]- why rank? · [#", text, name)  # (its own placeholder took the answer)
            self.assertIn("Rank IC is used here.", text.split("answer: About this part", 1)[1], name)  # (about the paragraph above)
            got = self.req("GET", "/api/asides?path=" + urllib.parse.quote(str(md)))[1]["asides"]
            self.assertEqual(list(got), [aid], name)

    def test_status_bar_usage_is_short(self):
        """The status bar's plan usage is short (its room is the status bar's): a name and a percent each, a bar only
        when something is used, when it resets only when it runs low; the title has every window and reset."""
        for name, page in self.each():
            self.open(page)
            page.evaluate("""() => { const at = Date.now() / 1000 + 4 * 86400 + 3 * 3600 + 60;
              USAGE = { harnesses: [
                { id: "claude", label: "Claude", limits: [{ used: 87, resets_at: at, label: "week" }] },
                { id: "codex", label: "Codex", limits: [{ used: 0, resets_at: at + 2 * 86400, label: "week" }] },
                { id: "agy", label: "Antigravity", limits: [{ used: 0.2, resets_at: at + 2 * 86400, label: "week" }] }],
                voice: { month: { calls: 3, cost: 3.2 } } };
              renderUsage(); }""")
            text = " ".join(page.inner_text("#sb-usage").split())
            self.assertEqual(text, "Claude 87% 4d3h Codex 0% agy 0% $3.20", name)
            self.assertEqual(page.locator("#sb-usage .ubar").count(), 1, name)  # (Claude's only)
            self.assertIn("Antigravity", page.get_attribute("#sb-usage", "title"), name)
            self.assertLess(page.evaluate("document.getElementById('sb-usage').scrollWidth"), 380, name)
            page.locator("#statusbar").screenshot(path=f"/tmp/orbit-usage-{name}.png")

    def test_ask_in_place_is_experimental(self):
        """Ask Anywhere is experimental: Settings has no Experimental page until its key (it opens Settings there; the
        key is listed nowhere); Ask is on with its switch there, and only while the page is shown: the key again hides
        it, and Ask is off."""
        sid = self.new_session("exp-ask")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "Lorem ipsum dolor sit amet"})
        self.wait_card(sid, 1, ("completed",))
        select = """() => { const md = document.querySelector('#card-1 .ans > .md'); const w = document.createTreeWalker(md, NodeFilter.SHOW_TEXT);
          for (let n; (n = w.nextNode());) { const i = n.data.indexOf('dolor'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 5);
            const s = getSelection(); s.removeAllRanges(); s.addRange(r); return true; } } return false; }"""
        asks = lambda page: page.evaluate("(() => { const a = asideAnchorFromSelection(); return a ? a.quote : null; })()")
        import base64; seal = base64.b64decode("TWV0YStDb250cm9sK0FsdCtTaGlmdCtLZXlF").decode()
        for name, page in self.each():
            self.experimental(False); self.req("POST", "/api/settings", {"exp_ask": False})
            self.addCleanup(lambda: self.req("POST", "/api/settings", {"experimental": False, "exp_ask": False}))
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_selector("#card-1 .ans > .md", timeout=8000)
            page.evaluate(select); page.wait_for_timeout(300)
            self.assertIsNone(asks(page), name)
            page.evaluate("settingsDialog('general'); 0"); page.wait_for_selector(".settings-modal", timeout=3000)
            self.assertEqual(page.locator('.settings-modal [data-sec="experimental"]').count(), 0, name)  # (hidden)
            page.keyboard.press("Escape"); page.wait_for_timeout(150)
            # the key: the page shown, Settings open on it; Ask still off until its switch
            page.keyboard.press(seal)
            page.wait_for_selector('.settings-modal .set-item.on[data-sec="experimental"]', timeout=3000)
            self.assertTrue(self.req("GET", "/api/settings")[1]["experimental"], name)
            self.assertIn("Ask Anywhere", page.inner_text(".settings-modal .set-pane"), name)
            page.screenshot(path=f"/tmp/orbit-experimental-{name}.png")
            page.locator('.settings-modal .set-pane [role="switch"]').first.click()
            page.wait_for_function("() => S.settings.exp_ask === true", timeout=3000)
            page.keyboard.press("Escape"); page.wait_for_timeout(150)
            page.evaluate(select); page.wait_for_timeout(300)
            self.assertEqual(asks(page), "dolor", name)
            page.wait_for_selector("#askbtn.show", timeout=3000)
            # the key again: hidden, Ask off (its switch kept, not in force)
            page.keyboard.press(seal)
            page.wait_for_function("() => S.settings.experimental === false", timeout=3000)
            self.assertTrue(self.req("GET", "/api/settings")[1]["exp_ask"], name)
            page.evaluate(select); page.wait_for_timeout(300)
            self.assertIsNone(asks(page), name)
            page.evaluate("settingsDialog('experimental'); 0"); page.wait_for_selector(".settings-modal", timeout=3000)
            self.assertEqual(page.locator('.settings-modal [data-sec="experimental"]').count(), 0, name)
            page.keyboard.press("Escape")
            page.evaluate("getSelection().removeAllRanges(); 0")

    def test_ask_in_place_answers_under_the_text(self):
        """Ask in place: text selected in an answer → Ask → a card under that paragraph; ⏎ sends it to the session (a
        request whose origin is the aside: its quote and what is around it); the conversation shows it as one folded
        line, its answer shows in the card; a follow-up goes on there; Resolve greys it; after a reload the text is
        found again (its 💬 opens the card with both); ⌘E lists it."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("asides")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "The quick brown fox jumps over the lazy dog"})
        self.wait_card(sid, 1, ("completed",))
        select = """() => { const md = document.querySelector('#card-1 .ans > .md'); const w = document.createTreeWalker(md, NodeFilter.SHOW_TEXT);
          for (let n; (n = w.nextNode());) { const i = n.data.indexOf('brown fox'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 9);
            const s = getSelection(); s.removeAllRanges(); s.addRange(r); return true; } } return false; }"""
        for name, page in self.each():
            n0 = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_selector("#card-1 .ans > .md", timeout=8000)
            self.assertTrue(page.evaluate(select), name)
            self.assertEqual(page.evaluate("asideAnchorFromSelection()")["quote"], "brown fox", name)
            page.evaluate("askHere(); 0")
            page.wait_for_selector("#card-1 .abox .aed .cm-content", timeout=3000)
            self.assertTrue(page.evaluate("!!document.activeElement.closest('.abox .aed')"), name)  # (the keyboard in its field: the input's editor)
            self.assertEqual(page.inner_text("#card-1 mark.ahl"), "brown fox", name)
            page.keyboard.type("why"); page.keyboard.press("Enter"); page.keyboard.type("brown?")  # (⏎: a new line, as in the input)
            n_before = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            self.assertEqual(n_before, n0, name)
            page.keyboard.press("Meta+Enter")  # (⌘⏎ sends, as the input: never the input's own send)
            c = self.wait_card(sid, n0 + 1, ("completed",))
            self.assertEqual((c["origin"]["kind"], c["origin"]["quote"], c["origin"]["ask"], c["origin"]["card"]), ("aside", "brown fox", "why\nbrown?", 1), name)
            self.assertIn("> brown fox", c["text"])
            page.wait_for_function(f"() => /About this part/.test((document.querySelector('#card-1 .abox .aans') || {{}}).textContent || '')", timeout=8000)
            self.assertIn("Asked about", page.inner_text(f"#card-{n0 + 1} .aline"), name)  # (one folded line in the conversation)
            self.assertEqual(page.locator(f"#card-{n0 + 1} .ans").count(), 0, name)
            page.screenshot(path=f"/tmp/orbit-aside-{name}.png")
            # a follow-up, in the card, with the input's ⏎ to send: ⏎ sends there too, ⇧⏎ a new line
            page.evaluate("LS.set('enterSend', true); renderEnterSend(); 0")
            page.click("#card-1 .abox .aed .cm-content"); page.keyboard.type("and the"); page.keyboard.press("Shift+Enter")
            page.keyboard.type("fox?")
            page.keyboard.press("Enter")
            c2 = self.wait_card(sid, n0 + 2, ("completed",))
            page.evaluate("LS.set('enterSend', false); renderEnterSend(); 0")
            self.assertEqual(c2["origin"]["ask"], "and the\nfox?", name)
            page.wait_for_function("() => document.querySelectorAll('#card-1 .abox .aitem').length === 2", timeout=8000)
            self.assertEqual(page.inner_text("#card-1 .abox .ast").strip(), "2 questions", name)
            self.assertEqual(len(page.evaluate("asidesMenuItems()[0].sub()")), 1, name)  # (⌘E → Asides; the first browser's was deleted at its end)
            # resolved: greyed and folded to its head (it stays under the text, as a file's callout); on the server
            page.click("#card-1 .abox [data-aresolve]")
            page.wait_for_selector("#card-1 .abox.done.shut", timeout=5000)
            self.assertTrue(page.evaluate("!!document.querySelector('#card-1 mark.ahl.done')"), name)
            self.assertTrue(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"][n0]["origin"].get("resolved"), name)
            # a reload: found again, folded (answered); its head opens it, its arrow folds it
            page.reload(); page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_selector("#card-1 .abox.shut", timeout=8000)
            self.assertEqual(page.locator("#card-1 .amark").count(), 0, name)  # (no marker: the card itself)
            page.click("#card-1 .abox .aabout")
            page.wait_for_function("() => document.querySelectorAll('#card-1 .abox .aitem').length === 2", timeout=5000)
            page.screenshot(path=f"/tmp/orbit-aside-open-{name}.png")
            page.click("#card-1 .abox .afoldbtn")
            page.wait_for_selector("#card-1 .abox.shut", timeout=3000)
            page.click(f"#card-{n0 + 1} .aline")  # (the folded line: to it, open)
            page.wait_for_selector("#card-1 .abox:not(.shut)", timeout=3000)
            # deleted: gone from the answer and the conversation, hidden on the server
            page.click("#card-1 .abox [data-adelete]")
            page.wait_for_selector("button.danger[data-ok]", timeout=3000)  # (asked first: it cannot be undone here)
            page.click("button.danger[data-ok]")
            page.wait_for_function("() => !document.querySelector('#card-1 .abox')", timeout=5000)
            self.assertEqual(page.locator(f"#card-{n0 + 1}").count(), 0, name)
            cards = self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
            self.assertTrue(all(x.get("hidden") for x in cards if (x.get("origin") or {}).get("id") == c["origin"]["id"]), name)
            page.evaluate("getSelection().removeAllRanges(); 0")

    def test_side_tabs_share_the_windows_event_stream(self):
        """Orbit pages in side tabs take the window's live events, no stream of their own (a browser keeps 6
        connections to a server: four streams and the ⌘J shell's left one for every request, and the shell froze);
        they start from the state as of then and follow what changes."""
        g = self.group("Shared stream")
        main, beside = self.session_in(g, "stream main"), self.session_in(g, "stream beside")
        p = Path(self.work) / "stream-side.md"
        p.write_text("# Side\n")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(main)}); closeAllSides(); 0")
            page.wait_for_timeout(1500)
            n0 = len(self.desk.clients)
            page.evaluate(f"openSide({{kind: 'session', sid: {json.dumps(beside)}}}); openSide({{kind: 'file', path: {json.dumps(str(p))}}}); 0")
            page.wait_for_function("() => [...document.querySelectorAll('#side iframe')].filter(f => { try { return f.contentWindow.eval('S.sessions.size') > 0; } catch { return false; } }).length >= 2", timeout=15000)
            page.wait_for_timeout(500)
            self.assertLessEqual(len(self.desk.clients), n0, name)  # (none more: the other browser's page may have gone)
            fr = page.frame(url=lambda u: "embed" in u and beside in urllib.parse.unquote(u))
            self.req("POST", f"/api/sessions/{beside}/rename", {"name": f"renamed {name}"})
            fr.wait_for_function(f"() => S.sessions.get({json.dumps(beside)}).name === {json.dumps('renamed ' + name)}", timeout=5000)

    def test_a_session_beside_has_its_own_shell_under_it(self):
        """A session in a side tab with the keyboard: ⌘J opens its own shell (its folder), under it and as wide as the side
        panel, not across both panes; the main page's shell stays as it was. ⌘⇧V there calls that session."""
        g = self.group("Side shell")
        main, beside = self.session_in(g, "shell main"), self.session_in(g, "shell beside")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(main)}); closeAllSides(); if (SH.shown) hideShell(); 0")
            page.evaluate(f"openSide({{kind: 'session', sid: {json.dumps(beside)}}}, {{focus: true}})")
            page.wait_for_function("() => { const f = sideFrame(); return f && f.contentWindow && f.contentDocument && f.contentDocument.querySelector('#inputhost .cm-content') && f.contentWindow.eval('typeof SH') !== 'undefined'; }", timeout=10000)
            page.wait_for_function("() => /Nothing asked yet/.test(sideFrame().contentDocument.body.innerText)", timeout=8000)  # (not "closed")
            page.evaluate("sideFrame().focus(); sideFrame().contentWindow.focusMain(); 0"); page.wait_for_timeout(200)
            page.keyboard.press("Meta+KeyJ")
            fr = page.frame(url=lambda u: "embedtab" in u)
            fr.wait_for_selector("#term .xterm-screen", timeout=10000); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("SH.shown"), False, name)  # (the main page's shell: as it was)
            self.assertEqual(fr.evaluate("[SH.shown, SH.key]"), [True, beside], name)  # (the session beside's own)
            side, shell = page.evaluate("""(() => { const s = $('#side').getBoundingClientRect(), f = sideFrame().getBoundingClientRect(),
              t = sideFrame().contentDocument.querySelector('#shell').getBoundingClientRect(), c = sideFrame().contentDocument.querySelector('#conv').getBoundingClientRect();
              return [[s.left, s.right], [f.left + t.left, f.left + t.right, f.top + t.top, f.top + c.bottom]]; })()""")
            self.assertGreaterEqual(shell[0], side[0] - 1, (name, side, shell))  # (within the side panel's width)
            self.assertLessEqual(shell[1], side[1] + 1, (name, side, shell))
            self.assertGreaterEqual(shell[2], shell[3] - 1, (name, side, shell))  # (under its conversation)
            # the main pane's shell: under it only, not across to the side panel
            page.evaluate("focusMain(); toggleShell(); 0")
            page.wait_for_selector("#shell:not([hidden]) #term .xterm-screen", timeout=10000); page.wait_for_timeout(300)
            ms = page.evaluate("(() => { const t = $('#shell').getBoundingClientRect(), p = $('#pane').getBoundingClientRect(), s = $('#side').getBoundingClientRect(); return [t.left, t.right, p.left, p.right, s.left, t.top, p.bottom]; })()")
            self.assertLessEqual(ms[1], ms[4] + 0.5, (name, ms))  # (it ends where the side panel starts)
            self.assertLessEqual(abs(ms[0] - ms[2]) + abs(ms[1] - ms[3]), 1, (name, ms))  # (as wide as the main pane)
            self.assertGreaterEqual(ms[5], ms[6] - 1, (name, ms))  # (under it)
            page.screenshot(path=f"/tmp/orbit-side-shell-{name}.png")
            page.evaluate("hideShell(); 0")
            # ⌘⇧V with the session beside in front: a call with it (startCall stubbed: no call)
            page.evaluate("window.__called = null; window.__sc0 = startCall; startCall = sid => { __called = sid; }; 0")
            page.evaluate("sideFrame().focus(); sideFrame().contentWindow.focusMain(); 0"); page.wait_for_timeout(100)
            page.keyboard.press("Meta+Shift+KeyV"); page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("__called"), beside, name)
            page.evaluate("startCall = __sc0; closeAllSides(); 0")
        for sid in (main, beside):
            self.req("POST", f"/api/sessions/{sid}/close")

    def test_a_windows_shells_share_one_stream(self):
        """The window's ⌘J shell and a side tab's go over one stream (a stream each, with the window's events, left too
        few of the browser's 6 connections for the requests: the shell froze after a few keys); both take keys and
        show what they print; hidden, a shell's view stays on it (its screen there when shown again)."""
        from orbit.server import shellmux
        g = self.group("Mux shells")
        main, beside = self.session_in(g, "mux main"), self.session_in(g, "mux beside")
        screen = lambda w: f"(() => {{ const b = {w}SH.term.buffer.active; let t = ''; for (let i = 0; i < b.length; i++) t += b.getLine(i).translateToString(true) + '\\n'; return t; }})()"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(main)}); closeAllSides(); 0"); page.wait_for_timeout(300)
            n0 = len(shellmux.MUXES)
            page.evaluate("showShell(true); 0")
            page.wait_for_function("() => SH.id && SH.unwatch && SHMUX.mid", timeout=15000)
            page.evaluate(f"openSide({{kind: 'session', sid: {json.dumps(beside)}}}, {{focus: true}})")
            page.wait_for_function("() => { const f = sideFrame(); try { return f.contentWindow.eval('typeof SH !== \"undefined\" && !!SH') && f.contentDocument.querySelector('#inputhost .cm-content'); } catch { return false; } }", timeout=10000)
            fr = page.frame(url=lambda u: "embedtab" in u and beside in urllib.parse.unquote(u))  # (this session's side page)
            fr.wait_for_function("() => typeof showShell === 'function' && S.current", timeout=10000)
            fr.evaluate("showShell(true); 0")
            fr.wait_for_function("() => SH.id && SH.unwatch", timeout=20000)
            self.assertEqual(len(shellmux.MUXES), n0 + 1, name)  # (one stream for the window: both shells on it)
            self.assertEqual(fr.evaluate("SHMUX.es"), None, name)  # (the side tab's page: none of its own)
            for i in range(6):  # (keys, one after another: none held up)
                page.evaluate(f"shellInput('printf %s-%s main {i}; echo\\r'); 0")
                fr.evaluate(f"shellInput('printf %s-%s side {i}; echo\\r'); 0")
            page.wait_for_function(f"() => {screen('')}.includes('main-5')", timeout=8000)
            fr.wait_for_function(f"() => {screen('')}.includes('side-5')", timeout=8000)
            self.assertNotIn("side-5", page.evaluate(screen("")))
            page.evaluate("hideShell(); 0")
            page.evaluate("shellInput('printf %s-%s while hidden; echo\\r'); 0")
            page.wait_for_timeout(500)
            page.evaluate("showShell(true); 0")
            page.wait_for_function(f"() => {screen('')}.includes('while-hidden')", timeout=8000)
            page.evaluate("hideShell(); closeAllSides(); 0")

    def test_the_shell_fits_its_panel(self):
        """The shell (⌘J) fits its panel at any zoom: its last row above the status bar, its last column inside the panel
        (xterm's fit reads the panel's size: its padding is the terminal's own, and the page's zoom is undone)."""
        sid = self.new_session("shell-fit")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(200)
            for z in (1.0, 1.2, 0.8):
                page.evaluate(f"setZoom({z}, false); 0")
                if not page.evaluate("SH.shown"):
                    page.evaluate("toggleShell(); 0")
                page.wait_for_selector("#term .xterm-screen", timeout=8000); page.wait_for_timeout(500)
                page.evaluate("fitShell(); 0"); page.wait_for_timeout(200)
                got = page.evaluate("""(() => { const t = document.querySelector('#term').getBoundingClientRect(), x = document.querySelector('#term .xterm-screen').getBoundingClientRect(),
                  sb = document.querySelector('#statusbar').getBoundingClientRect(); return [t.right - x.right, t.bottom - x.bottom, sb.top - x.bottom, SH.term.cols, SH.term.rows]; })()""")
                self.assertGreaterEqual(got[0], -0.5, (name, z, got))  # (the last column inside the panel)
                self.assertGreaterEqual(got[1], -0.5, (name, z, got))  # (the last row too)
                self.assertGreaterEqual(got[2], -0.5, (name, z, got))  # (above the status bar)
            page.evaluate("setZoom(1, false); 0")

    def test_dictation_on_a_tablet_leaves_the_keyboard_down(self):
        """On a touch screen (a tablet: the full page, body.touch) the 🎤 focuses nothing, as on the phone: an open
        keyboard goes when it starts listening, and the words go in without bringing it back."""
        sid = self.new_session("dictation tablet")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.route("**/api/dictate*", lambda route, request: route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"raw": "hello there", "text": "Hello there.", "level": "light"})))
            page.evaluate(mic)
            page.evaluate("document.body.classList.add('touch'); 0")
            page.click("#inputhost .cm-content")  # (the keyboard is up: the input has the focus)
            self.assertTrue(page.evaluate("document.activeElement === input"), name)
            page.click("#dictbtn")
            page.wait_for_selector("#dictbtn.rec", timeout=5000)
            self.assertFalse(page.evaluate("$('#inputhost').contains(document.activeElement)"), name)  # (it went down)
            page.wait_for_timeout(600)
            page.click("#dictbtn")
            page.wait_for_function("() => input.value.includes('Hello there.')", timeout=8000)
            self.assertFalse(page.evaluate("$('#inputhost').contains(document.activeElement)"), name)  # (not back up)
            page.evaluate("document.body.classList.remove('touch'); input.value = ''; 0")
            page.unroute("**/api/dictate*")
        self.req("POST", f"/api/sessions/{sid}/close")

    def test_dictation_into_the_input(self):
        """Dictation: the 🎤 tapped listens until tapped again (red, a pill with the time); ⌥Space held listens while it is
        down; the recording goes to /api/dictate with the session; the cleaned text goes in at the cursor, nothing is
        sent, and ⌘Z gives back the words as said, then what was there; Esc cancels (nothing sent). Every Ask field has
        a 🎤 too."""
        sid = self.new_session("dictation")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();  // (a fresh stream each time, as a microphone gives)
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            sent = []
            def answer(route, request):
                sent.append({"url": request.url, "type": request.headers.get("content-type", ""), "bytes": len(request.post_data_buffer or b"")})
                time.sleep(1.2)  # (the server's time: the bar runs meanwhile)
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"raw": "嗯 帮我看一下 gamma2，不对，gammarc2", "text": "帮我看一下 gammarc2。", "level": "light"}))
            page.route("**/api/dictate*", answer)
            page.evaluate(mic)
            page.evaluate("""() => { const f0 = window.fetch; window.__dict = [];  // (WebKit's route does not show a Blob body: its size, here)
              window.fetch = (u, o) => { if (String(u).includes('/api/dictate')) __dict.push(o && o.body ? o.body.size : 0); return f0(u, o); }; }""")
            self.assertFalse(page.evaluate("document.querySelector('#dictbtn').hidden"), name)
            page.click("#inputhost .cm-content"); page.keyboard.type("Hi ")
            # tapped: listens until tapped again
            box = page.locator("#dictbtn").bounding_box()
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.up()
            page.wait_for_selector("#dictbtn.rec", timeout=5000)
            page.wait_for_timeout(900)
            self.assertEqual(page.locator("#dictpill [data-dact]").all_inner_texts(), ["Done", "Cancel"], name)  # (a tablet has no key, no Esc)
            page.screenshot(path=f"/tmp/orbit-dictate-{name}.png")
            page.mouse.down(); page.mouse.up()
            # thinking: a bar runs while the words are written
            page.wait_for_function("() => /Thinking/.test((document.querySelector('#dictpill') || {}).textContent || '')", timeout=3000)
            page.wait_for_function("() => { const i = document.querySelector('#dictpill .bar i'); return i && i.getBoundingClientRect().width > 10; }", timeout=3000)
            page.screenshot(path=f"/tmp/orbit-dictate-thinking-{name}.png")
            page.wait_for_function("() => input.value === 'Hi 帮我看一下 gammarc2。'", timeout=8000)
            self.assertTrue(page.evaluate("document.querySelector('#dictpill').hidden"), name)
            self.assertEqual(len(sent), 1, name)
            self.assertIn(f"sid={sid}", sent[0]["url"])
            self.assertTrue(sent[0]["type"].startswith("audio/"), sent[0])
            self.assertGreater(page.evaluate("__dict[0]"), 0, name)  # (the recording)
            self.assertEqual(page.locator("#dictbtn.rec, #dictbtn.busy").count(), 0, name)
            self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), 0)  # (nothing sent)
            self.assertTrue(page.evaluate("document.activeElement === input"), name)  # (the keyboard stays in it)
            page.keyboard.press("Meta+z")
            self.assertEqual(page.evaluate("input.value"), "Hi 嗯 帮我看一下 gamma2，不对，gammarc2", name)  # (as said)
            page.keyboard.press("Meta+z")
            self.assertEqual(page.evaluate("input.value"), "Hi ", name)
            # right ⌥ held (the default key): listens while it is down
            page.keyboard.down("AltRight")
            page.wait_for_selector("#dictbtn.rec", timeout=5000)
            page.wait_for_timeout(700)
            self.assertIn("let go", page.inner_text("#dictpill"), name)
            page.keyboard.up("AltRight")
            page.wait_for_function("() => input.value === 'Hi 帮我看一下 gammarc2。'", timeout=8000)
            self.assertEqual(len(sent), 2, name)
            # right ⌥ with a letter is typing (⌥E): no dictation
            page.keyboard.down("AltRight"); page.keyboard.press("KeyE"); page.keyboard.up("AltRight")
            page.wait_for_timeout(500)
            self.assertEqual(page.locator("#dictbtn.rec, #dictbtn.busy").count(), 0, name)
            page.evaluate("input.value = 'Hi 帮我看一下 gammarc2。'; 0")
            # Esc cancels: nothing sent
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.up()
            page.wait_for_selector("#dictbtn.rec", timeout=5000)
            page.wait_for_timeout(600)
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.querySelector('#dictbtn.rec')", timeout=3000)
            page.wait_for_timeout(300)
            self.assertEqual(len(sent), 2, name)
            self.assertEqual(page.evaluate("input.value"), "Hi 帮我看一下 gammarc2。", name)
            # sent after an edit: the server learns the fix (as dictated → as sent; send() calls dictLearn)
            page.evaluate("dictLearn('Hi 帮我看一下 gammarc3。'); 0")
            for _ in range(50):
                fx = self.req("GET", "/api/dictate/dictionary")[1]["fixes"]
                if fx: break
                time.sleep(0.1)
            self.assertEqual([(f["heard"], f["meant"]) for f in fx], [("gammarc2", "gammarc3")], name)
            self.assertIsNone(page.evaluate("DICT.last"), name)  # (once)
            self.req("POST", "/api/dictate/dictionary", {"forget": "learned"})
            # every field that sends has one (Ask boxes, follow-ups)
            self.assertIn("data-dictate", page.evaluate("dictBtnHtml()"), name)
            # the keys are the user's: Settings → Voice → Keys takes the next key pressed; one taken is refused
            page.evaluate("settingsDialog('voice'); 0"); page.wait_for_selector(".settings-modal .keyrec", timeout=5000)
            page.wait_for_selector(".settings-modal .dictwords .dwmanual", timeout=5000)  # (Your words)
            rec = page.locator(".settings-modal .keyrec").first
            self.assertEqual(rec.inner_text(), "Right ⌥", name)
            rec.click(); page.keyboard.press("Meta+k")  # (⌘K is Quick ask's)
            page.wait_for_timeout(200)
            self.assertIn("taken", page.inner_text("#toast"), name)
            self.assertEqual(rec.inner_text(), "Right ⌥", name)
            rec.click(); page.keyboard.press("Control+Alt+KeyD")
            page.wait_for_function("() => S.settings.key_dictate === 'CA:KeyD'", timeout=5000)
            self.assertEqual(rec.inner_text(), "⌃⌥D", name)
            page.locator(".settings-modal .keyrec").nth(1).click(); page.keyboard.press("Control+Shift+KeyV")
            page.wait_for_function("() => S.settings.key_voice === 'CS:KeyV'", timeout=5000)
            page.screenshot(path=f"/tmp/orbit-dictate-keys-{name}.png")
            page.keyboard.press("Escape"); page.wait_for_timeout(200)
            if page.locator(".settings-modal").count(): page.evaluate("closeModal(); 0")
            self.assertTrue(page.evaluate("BINDINGS.get('CS:KeyV') === toggleCall || String(BINDINGS.get('CS:KeyV')).includes('toggleCall')"), name)
            self.assertFalse(page.evaluate("BINDINGS.has('MS:KeyV')"), name)
            self.assertIn("⌃⌥D", page.evaluate("SHORTCUTS.flatMap(g => g[1]).find(r => r[4] === 'Dictate')[0]"), name)
            page.click("#inputhost .cm-content")
            page.keyboard.down("AltRight"); page.wait_for_timeout(500)
            self.assertEqual(page.locator("#dictbtn.rec").count(), 0, name)  # (right ⌥ no longer)
            page.keyboard.up("AltRight")
            page.keyboard.down("Control"); page.keyboard.down("Alt"); page.keyboard.down("KeyD")
            page.wait_for_selector("#dictbtn.rec", timeout=5000); page.wait_for_timeout(600)
            page.keyboard.up("KeyD"); page.keyboard.up("Alt"); page.keyboard.up("Control")
            page.wait_for_function(f"() => {len(sent) + 1} && !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
            self.assertEqual(len(sent), 3, name)
            self.req("POST", "/api/settings", {"key_dictate": "AltRight", "key_voice": "MS:KeyV"})
            page.wait_for_function("() => S.settings.key_dictate === 'AltRight' && BINDINGS.has('MS:KeyV')", timeout=5000)
            page.unroute("**/api/dictate*")
            page.evaluate("input.value = ''; 0")

    def test_dictation_ticks_as_it_starts_and_stops(self):
        """Dictation's sounds (as Typeless): a rising tick as it starts listening, a falling one as it stops (softer
        when cancelled), through an element a tap unlocked; Settings → Voice → Dictation → Sounds off: none."""
        sid = self.new_session("dictation-ticks")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        played = """() => __snd.map(u => { const k = [...CHIME.urls].find(([, v]) => v === u); return k ? k[0] : u; })"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.route("**/api/dictate*", lambda route, req: route.fulfill(status=200, content_type="application/json",
                                                                              body=json.dumps({"raw": "x", "text": "x.", "level": "light"})))
            page.evaluate(mic)
            page.evaluate("""() => { window.__snd = []; DSND.el = new Audio(); DSND.el._open = true;
              DSND.el.play = function () { if (!this.muted) __snd.push(this.src); return Promise.resolve(); }; }""")
            try:
                page.click("#inputhost .cm-content")
                box = page.locator("#dictbtn").bounding_box(); cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                page.mouse.move(cx, cy); page.mouse.down(); page.mouse.up()
                page.wait_for_selector("#dictbtn.rec", timeout=5000); page.wait_for_timeout(600)
                page.mouse.down(); page.mouse.up()
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertEqual(page.evaluate(played), ["start:dict:", "end:dict:"], name)
                # cancelled: the falling tick, softer
                page.evaluate("__snd.length = 0; 0")
                page.mouse.down(); page.mouse.up(); page.wait_for_selector("#dictbtn.rec", timeout=5000); page.wait_for_timeout(500)
                page.keyboard.press("Escape")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec')", timeout=3000)
                self.assertEqual(page.evaluate(played), ["start:dict:", "end:dict:0.35"], name)
                # off: none
                self.req("POST", "/api/settings", {"live_dictate_sound": False})
                page.wait_for_function("() => S.settings.live_dictate_sound === false", timeout=5000)
                page.evaluate("__snd.length = 0; 0")
                page.mouse.down(); page.mouse.up(); page.wait_for_selector("#dictbtn.rec", timeout=5000); page.wait_for_timeout(500)
                page.mouse.down(); page.mouse.up()
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertEqual(page.evaluate("__snd.length"), 0, name)
            finally:
                self.req("POST", "/api/settings", {"live_dictate_sound": True})
                page.unroute("**/api/dictate*")
                page.evaluate("input.value = ''; 0")

    def test_the_call_chime_plays_as_the_voice_does(self):
        """The call's start / end chime is a sound file made here (it decodes: its length, its loudest at 0.75 / 0.55),
        played by an audio element the starting tap unlocked (the voice's route: on an iPhone in a call Web Audio is
        faint, the user heard no ding); each one logged to page.log (how it played). The default is G4, not G3, at
        0.9 / 0.8, harmonic partials only (0.75 with inharmonic ones was shrill, 0.5 was not heard)."""
        for name, page in self.each():
            self.open(page)
            got = page.evaluate("""async () => {
              const ctx = new (window.AudioContext || window.webkitAudioContext)();
              const info = async kind => { const b = await ctx.decodeAudioData(await (await fetch(chimeUrl(kind, 'orbit'))).arrayBuffer());
                const d = b.getChannelData(0); let m = 0; for (const x of d) m = Math.max(m, Math.abs(x));
                return [Math.round(b.duration * 100) / 100, Math.round(m * 100) / 100]; };
              return { start: await info('start'), end: await info('end'), note: CHIMES[CHIME_DEFAULT].notes[0] }; }""")
            self.assertEqual(got["note"], 392.0, name)
            self.assertTrue(1.4 < got["start"][0] < 1.9, (name, got))  # (longer: shorter ones were missed, 12-05)
            self.assertAlmostEqual(got["start"][1], 0.9, delta=0.03, msg=name)  # (loud, without the shrill partials: 12-05)
            self.assertAlmostEqual(got["end"][1], 0.8, delta=0.03, msg=name)
            logs = []
            page.route("**/api/log", lambda route, req: (logs.append(json.loads(req.post_data or "{}")), route.fulfill(status=200, body="{}")))
            page.evaluate("""() => { CHIME.el = new Audio(); window.__played = [];
              CHIME.el.play = function () { __played.push(this.src); return Promise.resolve(); }; }""")
            page.evaluate("chime('start', 'orbit', { log: true }); 0")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("__played.length"), 1, name)
            self.assertTrue(page.evaluate("__played[0].startsWith('blob:')"), name)
            chimes = [x for x in logs if x.get("kind") == "chime"]
            self.assertEqual([(x["what"], x["how"]) for x in chimes], [("start", "audio")], name)
            page.unroute("**/api/log")

    def test_a_call_shows_the_camera(self):
        """gpt-live-1.2: the call's offer carries a video slot (H.264) with no camera; Video puts the camera's track in
        it (no new offer) and tells the server, the preview shows it; Stop takes it out. gpt-live-1.1: no slot, no
        button. (A canvas stands in for the camera and the microphone; a local peer answers the offer.)"""
        sid = self.new_session("camera call")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate("""() => {
              const cv = document.createElement('canvas'); cv.width = 64; cv.height = 48;
              setInterval(() => { const g = cv.getContext('2d'); g.fillStyle = '#' + Math.floor(Math.random() * 4095).toString(16).padStart(3, '0'); g.fillRect(0, 0, 64, 48); }, 50);
              Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true, value: async c => {
                if (c.video) return cv.captureStream(10);
                const ac = new AudioContext(), d = ac.createMediaStreamDestination(); ac.createOscillator().connect(d); return d.stream; } });
              window.__api = api; window.__video = []; window.__offers = [];
              api = async (m, p, b) => {
                if (p === '/api/live/start') {
                  __offers.push(b.sdp);
                  const peer = new RTCPeerConnection(); await peer.setRemoteDescription({ type: 'offer', sdp: b.sdp });
                  await peer.setLocalDescription(await peer.createAnswer()); window.__peer = peer;
                  return { call: 'call-v1', sdp: peer.localDescription.sdp, chime: false };
                }
                if (p === '/api/live/video') { __video.push(b); return {}; }
                if (p === '/api/live/stop') return {};
                return __api(m, p, b);
              }; }""")
            page.evaluate("S.settings.live_provider = 'openai'; S.settings.live_model = 'gpt-live-1.2'; 0")
            page.evaluate(f"switchTo({json.dumps(sid)}); startCall({json.dumps(sid)}); 0")
            page.wait_for_function("VOICE.call === 'call-v1' && !VOICE.starting", timeout=8000)
            offer = page.evaluate("__offers[0]")
            self.assertIn("m=video", offer, name)
            self.assertIn("H264", offer, name)
            page.evaluate("setVoicePhase('listening'); renderCallBtn(); 0")
            cam = page.locator("#voiceorb .vcam")
            self.assertTrue(cam.is_visible(), name)
            page.evaluate("voiceCamera('camera'); 0")
            page.wait_for_function("!!VOICE.cam && !!VOICE.video.sender.track", timeout=5000)
            self.assertEqual(page.evaluate("__offers.length"), 1, name)  # (no new offer)
            self.assertEqual(page.evaluate("__video"), [{"call": "call-v1", "on": True, "kind": "camera"}], name)
            pre = page.locator("#vcampre")
            self.assertTrue(pre.is_visible(), name)
            small = pre.bounding_box()
            pre.click()  # (a tap: big, the flip on it)
            page.wait_for_timeout(350)
            self.assertIn("big", pre.get_attribute("class"), name)
            self.assertGreater(pre.bounding_box()["width"], small["width"] * 1.5, name)
            self.assertTrue(page.locator("#vcampre .vcflip").is_visible(), name)
            page.locator("#vcampre .vcsize").click()  # (⤡: small again)
            page.wait_for_timeout(350)
            self.assertNotIn("big", pre.get_attribute("class") or "", name)
            b0 = pre.bounding_box()
            page.mouse.move(b0["x"] + 40, b0["y"] + 40); page.mouse.down()
            page.mouse.move(b0["x"] - 160, b0["y"] + 200, steps=8); page.mouse.up()  # (dragged: it stays there)
            page.wait_for_timeout(100)
            b1 = pre.bounding_box()
            self.assertLess(abs(b1["x"] - (b0["x"] - 200)), 4, name); self.assertLess(abs(b1["y"] - (b0["y"] + 160)), 4, name)
            self.assertNotIn("big", pre.get_attribute("class") or "", name)  # (a drag is no tap)
            self.assertTrue(page.evaluate("!!localStorage.getItem('orbit.m.camPos') || !!localStorage.getItem('orbit.camPos') || Object.keys(localStorage).some(k => k.includes('camPos'))"), name)
            self.assertIn("Stop", cam.inner_text(), name)
            cam.click()
            page.wait_for_function("!VOICE.cam && !VOICE.video.sender.track", timeout=5000)
            self.assertEqual(page.evaluate("__video.at(-1)"), {"call": "call-v1", "on": False, "kind": ""}, name)
            self.assertEqual(page.locator("#vcampre").count(), 0, name)
            page.evaluate("hangUp(); 0")
            page.wait_for_function("VOICE.phase === 'idle' || VOICE.phase === 'ended'", timeout=4000)
            page.wait_for_function("VOICE.phase === 'idle'", timeout=6000)
            page.evaluate("S.settings.live_model = 'gpt-live-1.1'; 0")
            page.evaluate(f"startCall({json.dumps(sid)}); 0")
            page.wait_for_function("VOICE.call === 'call-v1' && !VOICE.starting", timeout=8000)
            self.assertNotIn("m=video", page.evaluate("__offers.at(-1)"), name)
            page.evaluate("setVoicePhase('listening'); renderCallBtn(); 0")
            self.assertFalse(cam.is_visible(), name)
            page.evaluate("hangUp(); api = __api; 0")

    def test_phone_call_flips_the_camera(self):
        """The phone's call view, the camera on: Flip shows, and switches front ⇄ back with the call going on (the
        iOS app's camera: asked of the app); the buttons fit the phone's width."""
        sid = self.new_session("flip call")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            ctx.add_init_script("""window.OrbitNative = { call: true, video: true, version: 4, app: 'ios' }; window.__msgs = [];
              window.webkit = { messageHandlers: { orbit: { postMessage(m) { __msgs.push(m);
                const more = m.op === 'offer' ? { sdp: 'v=0' } : {};
                if (m.id) setTimeout(() => window.__orbitNative({ t: 'reply', id: m.id, ok: true, ...more }), 20); } } } };""")
            page = ctx.new_page()
            page.route("**/api/live/start", lambda route, req: route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"call": "call-f1", "sdp": "v=0 answer", "chime": False})))
            page.route("**/api/live/video", lambda route, req: route.fulfill(status=200, content_type="application/json", body="{}"))
            page.route("**/api/live/stop", lambda route, req: route.fulfill(status=200, content_type="application/json", body="{}"))
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded && S.settings", timeout=15000)
                page.evaluate(f"S.settings.live_provider = 'openai'; S.settings.live_model = 'gpt-live-1.2'; openSession({json.dumps(sid)}); 0")
                page.wait_for_timeout(300)
                page.evaluate(f"startCall({json.dumps(sid)}); 0")
                page.wait_for_function("VOICE.call === 'call-f1' && !VOICE.starting", timeout=8000)
                self.assertTrue(page.evaluate("__msgs.find(m => m.op === 'offer').video"), name)
                page.evaluate("setVoicePhase('listening'); VOICE_UI.render(); 0")
                self.assertFalse(page.locator("#vcflip").is_visible(), name)
                page.tap("#vccam")
                page.wait_for_function("VOICE.cam === 'native'", timeout=5000)
                self.assertTrue(page.locator("#vcflip").is_visible(), name)
                self.assertEqual(page.evaluate("__msgs.filter(m => m.op === 'camera').map(m => [m.on, m.front])"), [[True, False]], name)
                page.tap("#vcflip")
                page.wait_for_function("__msgs.filter(m => m.op === 'camera').length === 2", timeout=5000)
                self.assertEqual(page.evaluate("__msgs.filter(m => m.op === 'camera').at(-1).front"), True, name)
                page.wait_for_function("document.querySelector('#vcflip .lbl').textContent === 'Back'", timeout=3000)
                box = page.evaluate("(() => { const r = [...document.querySelectorAll('.vcctl .vcb')].filter(b => !b.hidden).map(b => b.getBoundingClientRect()); return [Math.min(...r.map(x => x.left)), Math.max(...r.map(x => x.right))]; })()")
                self.assertGreaterEqual(box[0], 0, name); self.assertLessEqual(box[1], 390, name)
                page.screenshot(path=f"/tmp/orbit-phone-flip-{name}.png")
                # the app's small view tapped: the whole screen; the page see-through, its call buttons over it
                page.evaluate("__orbitNative({ t: 'camera', on: true, big: true }); 0")
                self.assertTrue(page.evaluate("document.body.classList.contains('camfull')"), name)
                self.assertTrue(page.locator("#vcamctl .vcsize").is_visible() and page.locator("#vcend").is_visible(), name)
                self.assertFalse(page.locator("#conv").is_visible(), name)
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#vconv')).backgroundColor"), "rgba(0, 0, 0, 0)", name)
                self.assertNotIn("cameraView", page.evaluate("__msgs.map(m => m.op)"), name)  # (the app knows: it asked)
                page.wait_for_timeout(300)  # (the buttons' discs fade to dark)
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#vcmute .disc')).backgroundColor"), "rgba(0, 0, 0, 0.42)", name)
                page.screenshot(path=f"/tmp/orbit-phone-camfull-{name}.png")
                page.tap("#vcamctl .vcsize")
                self.assertFalse(page.evaluate("document.body.classList.contains('camfull')"), name)
                self.assertEqual(page.evaluate("__msgs.filter(m => m.op === 'cameraView').at(-1)"), {"op": "cameraView", "big": False}, name)
                self.assertTrue(page.locator("#conv").is_visible(), name)
            finally:
                ctx.close()

    def test_a_call_in_the_ios_app_is_the_apps(self):
        """In the Orbit app for iOS (window.OrbitNative.call) the call's media is the app's (native WebRTC under CallKit,
        so it goes on in the background): the page asks the app for the offer, posts it to /api/live/start, hands the
        answer and the call back; mute and the hang-up go to the app; the app's events (connected, the data channel,
        an end on the lock screen) reach the call. No getUserMedia, no RTCPeerConnection."""
        sid = self.new_session("native call")["id"]
        for name, page in self.each():
            self.open(page)
            started, stopped = [], []
            page.route("**/api/live/start", lambda route, req: (started.append(json.loads(req.post_data)), route.fulfill(
                status=200, content_type="application/json", body=json.dumps({"call": "call-n1", "sdp": "v=0 answer", "chime": False}))))
            page.route("**/api/live/stop", lambda route, req: (stopped.append(json.loads(req.post_data)), route.fulfill(status=200, body="{}")))
            page.evaluate("""() => { window.__msgs = [];
              window.OrbitNative = { call: true, version: 1, app: 'ios' };
              window.webkit = { messageHandlers: { orbit: { postMessage(m) { __msgs.push(m);
                if (m.op === 'offer') setTimeout(() => __orbitNative({ t: 'reply', id: m.id, ok: true, sdp: 'v=0 offer' }), 10);
                if (m.op === 'answer') setTimeout(() => __orbitNative({ t: 'reply', id: m.id, ok: true }), 10); } } } };
              Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true, value: async () => { throw new Error('page mic'); } });
              window.RTCPeerConnection = function () { throw new Error('page WebRTC'); }; }""")
            page.evaluate(f"startCall({json.dumps(sid)}); 0")
            page.wait_for_function("VOICE.call === 'call-n1' && !VOICE.starting", timeout=5000)
            self.assertIn({"op": "phase", "phase": "Connecting…"}, page.evaluate("__msgs"), name)  # (the lock screen's)
            page.evaluate("__msgs = __msgs.filter(m => m.op !== 'phase'); 0")
            ops = page.evaluate("__msgs.map(m => m.op)")
            self.assertEqual(ops, ["offer", "answer"], name)
            off, ans = page.evaluate("[__msgs[0], __msgs[1]]")
            self.assertEqual((off["base"], off["name"], off["speaker"]), (page.evaluate("location.origin"), "native call", True), name)  # (the speaker by default)
            page.evaluate("appSpeaker(false); 0")  # (the receiver, chosen: the app is told, and it is kept)
            self.assertEqual(page.evaluate("[__msgs.filter(m => m.op !== 'phase').at(-1), localStorage.getItem('orbit.callSpeaker')]"), [{"op": "speaker", "on": False}, "0"], name)
            page.evaluate("__orbitNative({ t: 'route', out: 'Speaker', speaker: true }); 0")  # (iOS's own call screen chose the speaker)
            self.assertTrue(page.evaluate("APPCALL.speaker"), name)
            page.evaluate("localStorage.removeItem('orbit.callSpeaker'); __msgs.pop(); 0")
            self.assertEqual((ans["sdp"], ans["call"]), ("v=0 answer", "call-n1"), name)
            self.assertEqual((started[-1]["sid"], started[-1]["sdp"]), (sid, "v=0 offer"), name)
            page.evaluate("""__orbitNative({ t: 'state', state: 'connected' });
              __orbitNative({ t: 'dc', data: JSON.stringify({ type: 'session.output_transcript.delta', event_id: 'e1', delta: 'Hello there', start_ms: 1 }) }); 0""")
            self.assertEqual(page.evaluate("VOICE.pc.connectionState"), "connected", name)
            self.assertIn("Hello there", page.evaluate("JSON.stringify([...VOICE.caps.values()])"), name)
            page.evaluate("voiceMute(true); 0")
            self.assertEqual(page.evaluate("__msgs.filter(m => m.op !== 'phase').at(-1)"), {"op": "mute", "on": True}, name)
            page.evaluate("__orbitNative({ t: 'muted', on: false }); 0")  # (unmuted on the lock screen)
            self.assertFalse(page.evaluate("VOICE.muted"), name)
            page.evaluate("hangUp(); 0")
            page.wait_for_function("VOICE.phase === 'ended' || VOICE.phase === 'idle'", timeout=3000)
            page.wait_for_timeout(200)
            self.assertIn({"op": "end"}, page.evaluate("__msgs"), name)
            self.assertEqual(stopped[-1], {"call": "call-n1"}, name)
            # ended on the lock screen: the app told the server; the page ends without telling it again
            page.wait_for_function("VOICE.phase === 'idle'", timeout=4000)
            page.evaluate(f"startCall({json.dumps(sid)}); 0")
            page.wait_for_function("VOICE.call === 'call-n1' && !VOICE.starting", timeout=5000)
            n_stop, n_msgs = len(stopped), page.evaluate("__msgs.length")
            page.evaluate("__orbitNative({ t: 'ended' }); 0")
            self.assertEqual(page.evaluate("VOICE.phase"), "ended", name)
            page.wait_for_timeout(200)
            self.assertEqual(len(stopped), n_stop, name)
            self.assertNotIn({"op": "end"}, page.evaluate(f"__msgs.slice({n_msgs})"), name)
            # a call the app started (the Action button, Siri) while the page was away: the page takes it over
            page.wait_for_function("VOICE.phase === 'idle'", timeout=4000)
            page.evaluate(f"__orbitNative({{ t: 'adopt', call: 'call-a1', sid: {json.dumps(sid)}, speaker: true, muted: false }}); 0")
            self.assertEqual(page.evaluate("[VOICE.call, VOICE.sid, VOICE.phase, VOICE.pc.connectionState]"), ["call-a1", sid, "listening", "connected"], name)
            page.evaluate("__orbitNative({ t: 'dc', data: JSON.stringify({ type: 'session.input_transcript.delta', event_id: 'e9', delta: 'from the lock screen', start_ms: 2 }) }); 0")
            self.assertIn("from the lock screen", page.evaluate("JSON.stringify([...VOICE.caps.values()])"), name)
            page.evaluate("hangUp(); 0")
            page.wait_for_timeout(300)
            self.assertEqual(stopped[-1], {"call": "call-a1"}, name)
            page.unroute("**/api/live/start"); page.unroute("**/api/live/stop")
            page.evaluate("delete window.OrbitNative; delete window.webkit; 0")
        self.req("POST", f"/api/sessions/{sid}/close")  # (its row would push a later test's drag rows down the Groups panel)

    def test_the_call_state_follows_a_switch(self):
        """After "切到 X" the call's state under the input moves to X's conversation and leaves the old one's; a call
        another device holds shows there too ("· another device")."""
        a, b = self.new_session("switch from")["id"], self.new_session("switch to")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"""() => {{ switchTo({json.dumps(a)});
              VOICE.call = 'c-sw'; VOICE.sid = {json.dumps(a)}; VOICE.mic = {{ getAudioTracks: () => [], getTracks: () => [] }};
              VOICE.pc = {{ connectionState: 'connected', close() {{}} }}; VOICE.chimed = true; setVoicePhase('listening'); }}""")
            page.wait_for_timeout(200)
            self.assertFalse(page.evaluate("$('#voiceorb').hidden"), name)  # (the call's session in front: its orb)
            page.click("#voiceorb .vmute")  # (a tablet has no ⌘⇧A: the orb's Mute button, a tap on and a tap off)
            self.assertEqual(page.evaluate("[VOICE.muted, $('#voiceorb .vmute').getAttribute('aria-pressed'), $('#voiceorb').classList.contains('muted')]"), [True, "true", True], name)
            page.screenshot(path=f"/tmp/orbit-mute-{name}.png", clip={"x": 0, "y": 500, "width": 1280, "height": 400})
            page.click("#voiceorb .vmute")
            self.assertEqual(page.evaluate("VOICE.muted"), False, name)
            self.assertEqual(page.evaluate("[$('#voiceorb .vend').hidden, $('#voiceorb .vend').textContent]"), [False, "End"], name)  # (hang up beside Mute)
            page.evaluate(f"voiceEvent({{ t: 'live', kind: 'state', call: 'c-sw', state: {{ sid: {json.dumps(b)}, phase: 'listening' }} }}); 0")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("VOICE.sid"), b, name)
            self.assertEqual(page.evaluate("[$('#voiceorb').hidden, $('#callst').hidden]"), [True, True], name)  # (the old one: nothing)
            page.evaluate(f"switchTo({json.dumps(b)}); 0"); page.wait_for_timeout(300)
            self.assertFalse(page.evaluate("$('#voiceorb').hidden"), name)
            # another device's call, now with b: the state under b's input, none under a's
            page.evaluate("VOICE.call = null; VOICE.pc = VOICE.mic = null; VOICE.phase = 'idle'; renderCaps(); 0")
            page.evaluate(f"voiceEvent({{ t: 'live', kind: 'state', call: 'c-away', state: {{ sid: {json.dumps(b)}, phase: 'listening' }} }}); 0")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("[$('#callst').hidden, $('#callst').textContent]"), [False, "Listening · another device"], name)
            page.evaluate(f"switchTo({json.dumps(a)}); 0"); page.wait_for_timeout(300)
            self.assertTrue(page.evaluate("$('#callst').hidden"), name)
            page.evaluate("voiceEvent({ t: 'live', kind: 'state', call: 'c-away', state: { phase: 'ended' } }); 0")
            # Settings → Voice → Open the session it switches to: a switch over there brings it to the front here
            page.evaluate(f"""() => {{ S.settings.live_switch_focus = true;
              voiceEvent({{ t: 'live', kind: 'state', call: 'c-f', state: {{ sid: {json.dumps(a)}, phase: 'listening' }} }});
              voiceEvent({{ t: 'live', kind: 'state', call: 'c-f', state: {{ sid: {json.dumps(b)}, phase: 'listening' }} }}); }}""")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("S.current"), b, name)
            page.evaluate(f"voiceEvent({{ t: 'live', kind: 'state', call: 'c-f', state: {{ phase: 'ended', transfer: {{ sid: {json.dumps(a)} }} }} }}); 0")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("S.current"), a, name)  # (transferred: there too)
            page.evaluate("S.settings.live_switch_focus = false; 0")
        for sid in (a, b):
            self.req("POST", f"/api/sessions/{sid}/close")

    def test_a_side_question_by_btw(self):
        """/btw QUESTION in the input: the session answers on the side; the answer shows in a card right above the
        input, nothing added to the conversation; Keep puts it there as a note card; Esc in the empty input closes one."""
        sid = self.new_session("side q")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "first"})
        self.wait_card(sid, 1, ("completed",))
        for name, page in self.each():
            self.open(page)
            base = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.click("#inputhost .cm-content")
            page.keyboard.type("/btw where are you?")
            page.keyboard.press("Meta+Enter")
            page.wait_for_selector("#sidecards .sidecard:not(.pending) .md", timeout=8000)
            self.assertIn("aside: where are you?", page.inner_text("#sidecards .sidecard .md"), name)
            self.assertEqual(page.evaluate("input.value"), "", name)
            sc, cp = page.locator("#sidecards").bounding_box(), page.locator("#composer").bounding_box()
            self.assertLessEqual(sc["y"] + sc["height"], cp["y"] + 1, name)  # (right above the input)
            page.screenshot(path=f"/tmp/btw-{name}.png")
            self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), base, name)  # (nothing added)
            page.click("#sidecards [data-sqkeep]")
            page.wait_for_timeout(500)
            cards = self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
            self.assertEqual((cards[-1].get("kind"), cards[-1]["text"]), ("note", "On the side · where are you?"), name)
            self.assertTrue(page.evaluate("$('#sidecards').hidden"), name)
            note = page.locator(".vnote", has_text="On the side · where are you?")  # the kept note deleted: two clicks
            note.locator(".vhead").click()
            note.locator("[data-notedel]").click()
            self.assertEqual(note.locator("[data-notedel]").inner_text(), "delete?", name)
            note.screenshot(path=f"/tmp/note-del-{name}.png")
            note.locator("[data-notedel]").click()
            note.wait_for(state="detached", timeout=4000)
            cards = self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]
            self.assertFalse([c for c in cards if c["text"] == "On the side · where are you?" and not c.get("hidden")], name)
            page.click("#inputhost .cm-content"); page.keyboard.type("/btw again?"); page.keyboard.press("Meta+Enter")
            page.wait_for_selector("#sidecards .sidecard:not(.pending) .md", timeout=8000)
            page.click("#inputhost .cm-content"); page.keyboard.press("Escape")
            self.assertTrue(page.evaluate("$('#sidecards').hidden"), name)
        self.req("POST", f"/api/sessions/{sid}/close")

    def test_a_drag_at_the_lists_edge_scrolls_it(self):
        """Dragging a session in the Groups panel to its top (or past it): the list scrolls under it, faster the
        closer, so it can go on past what shows; the same for the bottom."""
        g = self.group("Edge scroll")
        ids = [self.session_in(g, f"edge {i:02d}") for i in range(14)]
        for name, page in self.each():
            page.set_viewport_size({"width": 1280, "height": 420})
            self.open(page)
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); focusPanel()")
            page.wait_for_timeout(300)
            box = page.locator("#plist")
            sc = page.evaluate("(() => { const p = $('#plist'); const s = scrollerOf(p) || p; s.scrollTop = s.scrollHeight; return s.scrollTop; })()")
            self.assertGreater(sc, 0, name)
            row = page.locator(f"#plist .prow[data-k$={json.dumps(ids[-1])}]").first
            rb, bb = row.bounding_box(), box.bounding_box()
            page.mouse.move(rb["x"] + 40, rb["y"] + rb["height"] / 2)
            page.mouse.down()
            page.mouse.move(rb["x"] + 40, rb["y"] - 10, steps=4)
            page.mouse.move(rb["x"] + 40, bb["y"] + 2, steps=8)  # (at the top edge: held there)
            page.wait_for_timeout(700)
            now = page.evaluate("(() => { const p = $('#plist'); return (scrollerOf(p) || p).scrollTop; })()")
            self.assertLess(now, sc - 40, (name, sc, now))
            page.keyboard.press("Escape")
            page.mouse.up()
        for sid in ids:
            self.req("POST", f"/api/sessions/{sid}/close")

    def close_file_tabs(self, prefix: str):
        """Close this test's file tabs on every page (a group's tabs are every screen's: one page's close alone is put
        back by the other's), so the next test's Groups panel is as it was."""
        for _, page in self.each():
            self.open(page)
            page.evaluate(f"""(() => {{ for (const [g, ts] of Object.entries(S.ftabs || {{}}))
              for (const t of [...ts]) if (t.path.split('/').pop().startsWith({json.dumps(prefix)})) closeGroupTab({{ gid: g, path: t.path }}); }})()""")
            page.evaluate("clearTimeout(LAYOUT.tm); layoutPush()")  # (the server's copy now, not after the page has gone)
            page.wait_for_timeout(300)

    def test_a_click_below_rendered_blocks_lands_on_its_line(self):
        """Under callouts, tables and a question's field (block widgets), a click on a line selects that line: their
        space around is padding CodeMirror measures, not margins it does not (12 callouts put a click a few lines off,
        2026-12-04)."""
        body = "".join(f"Para {i}.\n\n> [!question]- Q {i} · [#{i}](orbit://session/x#{i})\n> Because {i}.\n\n" for i in range(10))
        body += "| a | b |\n|---|---|\n| 1 | 2 |\n\n" + "".join(f"Tail line {i}.\n\n" for i in range(30))
        for name, page in self.each():
            p = Path(self.work) / f"drift-{name}.md"; p.write_text("# Drift\n\n" + body)
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(p))}, {{ pinned: true }}); 0")
            page.wait_for_function(f"() => {{ const e = EDITORS.get({json.dumps(str(p))}); return e && e.ed; }}", timeout=8000)
            ed = f"EDITORS.get({json.dumps(str(p))}).ed.view"
            check = f"""(() => {{ const v = {ed}, out = [];
              for (const el of v.contentDOM.querySelectorAll('.cm-line')) {{
                const t = el.textContent; if (!/^(Para|Tail line) \\d+\\.$/.test(t)) continue;
                const b = el.getBoundingClientRect(); if (b.top < 0 || b.bottom > innerHeight) continue;
                const pos = v.posAtCoords({{ x: b.left + 5, y: b.top + b.height / 2 }});
                out.push([t, pos == null ? null : v.state.doc.lineAt(pos).text]); }}
              return out; }})()"""
            for where in (0.25, 0.6, 0.95):  # (down the file: more blocks above)
                page.evaluate(f"(() => {{ const v = {ed}; v.dispatch({{ effects: CM.EditorView.scrollIntoView(Math.floor(v.state.doc.length * {where}), {{ y: 'center' }}) }}); }})()")
                page.wait_for_timeout(250)
                r = page.evaluate(check)
                self.assertTrue(r, (name, where))
                self.assertEqual([x for x in r if x[0] != x[1]], [], (name, where))
        self.close_file_tabs("drift-")

    def test_a_click_in_a_rendered_block_keeps_its_place(self):
        """A click in a rendered table brings its source back with the cursor in the cell clicked (its row, its column,
        about where in its text), and the row stays where it was on the screen (the source is not as tall: it jumped);
        a callout's source starts where its box was."""
        filler = "".join(f"Line {i} of the text before.\n\n" for i in range(40))
        table = "| Name | Value | Note |\n|---|---|---|\n| alpha | 1 | first |\n| beta | 22 | second row here |\n| gamma | 333 | third |\n"
        callout = "> [!note] A callout\n> Its body, on a line.\n> And another line.\n"
        for name, page in self.each():
            p = Path(self.work) / f"blocks-{name}.md"
            p.write_text("# Blocks\n\n" + filler + table + "\n" + "".join(f"Middle {i}.\n\n" for i in range(10)) + callout + "\n" + filler)
            self.open(page)
            page.evaluate(f"openFile({json.dumps(str(p))}, {{ pinned: true }}); 0")
            page.wait_for_function(f"() => {{ const e = EDITORS.get({json.dumps(str(p))}); return e && e.ed; }}", timeout=8000)
            ed = f"EDITORS.get({json.dumps(str(p))}).ed"
            go = lambda what: page.evaluate(f"""(() => {{ const v = {ed}.view, i = v.state.doc.toString().indexOf({json.dumps(what)});
              v.dispatch({{ effects: CM.EditorView.scrollIntoView(i, {{ y: "center" }}) }}); }})()""")  # (drawn only when in view)
            go("| Name |")
            page.wait_for_selector("#fbody .cm-lp-table td", timeout=8000); page.wait_for_timeout(300)
            cell = page.locator("#fbody .cm-lp-table td", has_text="second row here")
            box = cell.bounding_box()
            row_top = page.evaluate("[...document.querySelectorAll('#fbody .cm-lp-table td')].find(t => t.textContent === 'second row here').closest('tr').getBoundingClientRect().top")
            page.mouse.click(box["x"] + 30, box["y"] + box["height"] / 2)  # (in "second", a few letters in)
            page.wait_for_function("() => !document.querySelector('#fbody .cm-lp-table')", timeout=3000)
            page.wait_for_timeout(150)
            got = page.evaluate(f"""(() => {{ const v = {ed}.view, h = v.state.selection.main.head, l = v.state.doc.lineAt(h);
              return {{ line: l.text, col: h - l.from, top: v.coordsAtPos(h).top }}; }})()""")
            self.assertEqual(got["line"], "| beta | 22 | second row here |", name)
            start = got["line"].index("second")
            self.assertTrue(start <= got["col"] <= start + len("second row here"), (name, got))
            self.assertLess(abs(got["top"] - row_top), 8, (name, got["top"], row_top))  # (the row stayed in place)
            # a callout: its source starts where its box was
            page.evaluate(f"(() => {{ const v = {ed}.view; v.dispatch({{ selection: {{ anchor: 0 }} }}); }})()")
            go("> [!note]")
            page.wait_for_selector("#fbody .cm-lp-callout", timeout=3000); page.wait_for_timeout(300)
            cb = page.locator("#fbody .cm-lp-callout .cm-lp-cbody").bounding_box()
            top = page.evaluate("document.querySelector('#fbody .cm-lp-callout').getBoundingClientRect().top")
            page.mouse.click(cb["x"] + 20, cb["y"] + 5)
            page.wait_for_function("() => !document.querySelector('#fbody .cm-lp-callout')", timeout=3000)
            page.wait_for_timeout(150)
            ctop = page.evaluate(f"(() => {{ const v = {ed}.view; return v.coordsAtPos(v.state.selection.main.head).top; }})()")
            self.assertLess(abs(ctop - top), 10, (name, ctop, top))
        self.close_file_tabs("blocks-")

    def test_dictation_by_modifiers_alone(self):
        """A key of modifiers alone (⌃⌥⇧, as Typeless's fn): Settings takes it as they are let go (one alone: refused);
        held, dictation listens until they are let go; tapped, until the next tap; with a key (⌃⌥⇧K) it is a shortcut:
        nothing, and a recording the hold began is dropped. The voice call's chord: a tap."""
        sid = self.new_session("dictation-chord")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        chord = lambda page, up_after=0: (page.keyboard.down("Control"), page.keyboard.down("Alt"), page.keyboard.down("Shift"),
                                          page.wait_for_timeout(up_after) if up_after else None,
                                          page.keyboard.up("Shift"), page.keyboard.up("Alt"), page.keyboard.up("Control"))
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            sent = []
            page.route("**/api/dictate*", lambda route, req: (sent.append(1), route.fulfill(
                status=200, content_type="application/json", body=json.dumps({"raw": "x", "text": "chord.", "level": "light"}))))
            page.evaluate(mic)
            try:
                page.evaluate("settingsDialog('voice'); 0"); page.wait_for_selector(".settings-modal .keyrec", timeout=5000)
                rec = page.locator(".settings-modal .keyrec").first
                rec.click(); page.keyboard.down("AltLeft"); page.keyboard.up("AltLeft")  # (a left-hand one alone: typing's)
                page.wait_for_timeout(200)
                self.assertIn("right-hand", page.inner_text("#toast"), name)
                rec.click(); page.keyboard.down("MetaRight"); page.keyboard.up("MetaRight")  # (a right-hand one alone: taken)
                page.wait_for_function("() => S.settings.key_dictate === 'MetaRight'", timeout=5000)
                self.assertEqual(rec.inner_text(), "Right ⌘", name)
                rec.click(); chord(page)
                page.wait_for_function("() => S.settings.key_dictate === 'CAS:'", timeout=5000)
                self.assertEqual(rec.inner_text(), "⌃⌥⇧", name)
                page.evaluate("closeModal(); 0")
                page.click("#inputhost .cm-content")
                # held: listens until let go
                page.keyboard.down("Control"); page.keyboard.down("Alt"); page.keyboard.down("Shift")
                page.wait_for_selector("#dictbtn.rec", timeout=3000); page.wait_for_timeout(700)
                page.keyboard.up("Shift"); page.keyboard.up("Alt"); page.keyboard.up("Control")
                page.wait_for_function("() => input.value === 'chord.'", timeout=8000)
                self.assertEqual(len(sent), 1, name)
                # tapped: until the next tap
                chord(page)
                page.wait_for_selector("#dictbtn.rec", timeout=3000); page.wait_for_timeout(700)
                self.assertTrue(page.locator("#dictpill [data-dact='done']").is_visible(), name)
                chord(page)
                page.wait_for_function("() => input.value === 'chord. chord.' || input.value === 'chord.chord.'", timeout=8000)
                self.assertEqual(len(sent), 2, name)
                # with a key: a shortcut, no dictation
                page.keyboard.down("Control"); page.keyboard.down("Alt"); page.keyboard.down("Shift"); page.keyboard.press("KeyK")
                page.keyboard.up("Shift"); page.keyboard.up("Alt"); page.keyboard.up("Control")
                page.wait_for_timeout(600)
                self.assertEqual(page.locator("#dictbtn.rec, #dictbtn.busy").count(), 0, name)
                # a key after the hold began: that recording is dropped
                page.keyboard.down("Control"); page.keyboard.down("Alt"); page.keyboard.down("Shift")
                page.wait_for_selector("#dictbtn.rec", timeout=3000); page.wait_for_timeout(500)
                page.keyboard.press("KeyK")
                page.keyboard.up("Shift"); page.keyboard.up("Alt"); page.keyboard.up("Control")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=3000)
                page.wait_for_timeout(400)
                self.assertEqual(len(sent), 2, name)
                # the voice call's chord: a tap
                self.req("POST", "/api/settings", {"key_voice": "CS:"})
                page.wait_for_function("() => S.settings.key_voice === 'CS:'", timeout=5000)
                page.evaluate("window.__calls = 0; window.toggleCall = () => { window.__calls++; }; 0")
                page.keyboard.down("Control"); page.keyboard.down("Shift"); page.keyboard.up("Shift"); page.keyboard.up("Control")
                page.wait_for_function("() => window.__calls === 1", timeout=3000)
            finally:
                self.req("POST", "/api/settings", {"key_dictate": "AltRight", "key_voice": "MS:KeyV"})
                page.unroute("**/api/dictate*")
                page.evaluate("input.value = ''; 0")

    def test_a_side_question_on_the_phone(self):
        """/btw on the phone: the answer in a card right above the input, nothing sent; Keep puts it in the
        conversation as a note card."""
        sid = self.new_session("phone-btw")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "first"})
        self.wait_card(sid, 1, ("completed",))
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_function("() => typeof ta !== 'undefined' && S.current", timeout=8000)
                base = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
                page.evaluate("ta.value = '/btw how far?'; send(); 0")
                page.wait_for_selector("#sidecards .sidecard:not(.pending) .md", timeout=8000)
                self.assertIn("aside: how far?", page.inner_text("#sidecards .md"), name)
                sc, ty = page.locator("#sidecards").bounding_box(), page.evaluate("ta.getBoundingClientRect().top")
                self.assertLess(sc["y"], ty, name)  # (above the input)
                self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), base, name)
                page.screenshot(path=f"/tmp/btw-phone-{name}.png")
                page.click("#sidecards [data-sqkeep]")
                page.wait_for_timeout(500)
                self.assertEqual(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"][-1]["text"], "On the side · how far?", name)
                self.assertTrue(page.evaluate("$('#sidecards').hidden"), name)
            finally:
                ctx.close()
        self.req("POST", f"/api/sessions/{sid}/close")

    def test_dictation_on_the_phone(self):
        """The phone's input 🎤 turns the bar into voice input (no keyboard: the input is not focused): Keyboard · Talk ·
        Cancel under the input, listening at once; Talk tapped again, the cleaned text goes into the input (not sent);
        Cancel drops a recording; the mode stays (a reload too); Keyboard leaves it, the input focused."""
        sid = self.new_session("phone-dictation")["id"]
        for name, b in self.browsers.items():  # (no service worker: its fetches would pass the route by)
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate("LS.set('dictMode', false); 0")
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_selector("#dictbtn:not([hidden])", timeout=8000)
                sent = []
                page.route("**/api/dictate*", lambda route, req: (sent.append(1), route.fulfill(
                    status=200, content_type="application/json", body=json.dumps({"raw": "嗯 周三，不对，周四开会", "text": "周四开会。", "level": "light"}))))
                stub = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
                  Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
                    value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
                page.evaluate(stub)
                no_keyboard = "() => !(document.activeElement && document.activeElement.closest && document.activeElement.closest('.cm-editor'))"
                page.tap("#dictbtn")
                page.wait_for_selector("#foot.vdict #dictview:not([hidden]) #dvtalk.rec", timeout=5000)  # (voice input, listening)
                self.assertTrue(page.evaluate(no_keyboard), name)
                self.assertFalse(page.locator("#callbtn").is_visible(), name)
                page.wait_for_timeout(800)
                self.assertIn("tap again to finish", page.inner_text("#dictview .dvst"), name)
                self.assertTrue(page.locator("#dvcancel").is_visible(), name)
                page.screenshot(path=f"/tmp/orbit-phone-dictate-{name}.png")
                page.tap("#dvtalk")
                page.wait_for_function("() => ta.value === '周四开会。'", timeout=8000)
                self.assertTrue(page.evaluate(no_keyboard), name)
                self.assertTrue(page.evaluate("document.getElementById('foot').classList.contains('vdict')"), name)  # (it stays)
                self.assertEqual(len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]), 0, name)  # (nothing sent)
                page.screenshot(path=f"/tmp/orbit-phone-dictate-done-{name}.png")
                # Cancel drops a recording
                page.tap("#dvtalk"); page.wait_for_selector("#dvtalk.rec", timeout=5000); page.wait_for_timeout(600)
                page.tap("#dvcancel")
                page.wait_for_function("() => !document.querySelector('#dvtalk.rec, #dvtalk.busy')", timeout=3000)
                page.wait_for_timeout(300)
                self.assertEqual((len(sent), page.evaluate("ta.value")), (1, "周四开会。"), name)
                # it stays over a reload
                page.reload(); page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_selector("#foot.vdict #dictview:not([hidden])", timeout=5000)
                self.assertEqual(page.locator("#dvtalk.rec").count(), 0, name)
                # Keyboard leaves it: the input focused
                page.tap("#dvtype")
                page.wait_for_function("() => !document.getElementById('foot').classList.contains('vdict') && document.activeElement && document.activeElement.closest('.cm-editor')", timeout=3000)
                self.assertTrue(page.locator("#callbtn").is_visible(), name)
            finally:
                ctx.close()

    def test_dictation_and_call_keys_several(self):
        """Settings → Voice → Keys: + Add takes another key (any of them works), × removes one, Reset gives back the
        default; a key of the other's is refused. Both of dictation's start it; both of the call's are bound."""
        sid = self.new_session("several-keys")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.route("**/api/dictate*", lambda route, req: route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"raw": "hi", "text": "hi", "level": "light"})))
            page.evaluate(mic)
            try:
                page.evaluate("settingsDialog('voice'); 0"); page.wait_for_selector(".settings-modal .keyrec", timeout=5000)
                drow = page.locator(".settings-modal .set-row", has_text="Dictate").filter(has=page.locator(".keyadd")).first
                drow.locator(".keyadd").click(); page.keyboard.press("Control+Alt+KeyD")
                page.wait_for_function("() => S.settings.key_dictate === 'AltRight CA:KeyD'", timeout=5000)
                self.assertEqual(drow.locator(".keyrec").all_inner_texts(), ["Right ⌥", "⌃⌥D"], name)
                vrow = page.locator(".settings-modal .set-row", has_text="Voice call").filter(has=page.locator(".keyrec")).first
                vrow.locator(".keyadd").click(); page.keyboard.press("Control+Alt+KeyD")  # (dictation's: refused)
                page.wait_for_timeout(200)
                self.assertIn("dictation's", page.inner_text("#toast"), name)
                vrow.locator(".keyadd").click(); page.keyboard.press("Meta+Shift+KeyY")
                page.wait_for_function("() => S.settings.key_voice === 'MS:KeyV MS:KeyY'", timeout=5000)
                self.assertTrue(page.evaluate("BINDINGS.has('MS:KeyV') && BINDINGS.has('MS:KeyY')"), name)
                page.screenshot(path=f"/tmp/orbit-keys-several-{name}.png")
                vrow.locator(".keyx").nth(1).click()
                page.wait_for_function("() => S.settings.key_voice === 'MS:KeyV' && !BINDINGS.has('MS:KeyY')", timeout=5000)
                page.keyboard.press("Escape"); page.wait_for_timeout(200)
                if page.locator(".settings-modal").count(): page.evaluate("closeModal(); 0")
                # the added key dictates
                page.click("#inputhost .cm-content")
                page.keyboard.down("Control"); page.keyboard.down("Alt"); page.keyboard.down("KeyD")
                page.wait_for_selector("#dictbtn.rec", timeout=5000); page.wait_for_timeout(600)
                page.keyboard.up("KeyD"); page.keyboard.up("Alt"); page.keyboard.up("Control")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertIn("⌃⌥D", page.evaluate("document.querySelector('#dictbtn').title"), name)
            finally:
                self.req("POST", "/api/settings", {"key_dictate": "AltRight", "key_voice": "MS:KeyV"})
                page.wait_for_function("() => S.settings.key_dictate === 'AltRight' && S.settings.key_voice === 'MS:KeyV'", timeout=5000)
                page.unroute("**/api/dictate*"); page.evaluate("input.value = ''; 0")

    def test_fn_key_from_the_mac_app(self):
        """The fn key: the Mac app tells the page (fnkey.rs: orbitFn(down)). Settings records it ("Fn"); as dictation's,
        held it listens until let go, tapped until the next tap, with another key (fn ←) it does nothing; as the voice
        call's, a tap starts one."""
        sid = self.new_session("fn-key")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            sent = []
            page.route("**/api/dictate*", lambda route, req: (sent.append(1), route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"raw": "fn", "text": "fn", "level": "light"}))))
            page.evaluate(mic)
            try:
                page.evaluate("settingsDialog('voice'); 0"); page.wait_for_selector(".settings-modal .keyadd", timeout=5000)
                drow = page.locator(".settings-modal .set-row", has_text="Dictate").filter(has=page.locator(".keyadd")).first
                drow.locator(".keyadd").click()
                page.evaluate("orbitFn(true); orbitFn(false); 0")
                page.wait_for_function("() => S.settings.key_dictate === 'AltRight Fn'", timeout=5000)
                self.assertIn("fn", page.locator(".settings-modal .keyrec").all_inner_texts(), name)
                page.keyboard.press("Escape"); page.wait_for_timeout(200)
                if page.locator(".settings-modal").count(): page.evaluate("closeModal(); 0")
                page.click("#inputhost .cm-content")
                # held: listens until let go
                page.evaluate("orbitFn(true); 0"); page.wait_for_selector("#dictbtn.rec", timeout=5000)
                page.wait_for_timeout(800); page.evaluate("orbitFn(false); 0")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertEqual(len(sent), 1, name)
                # tapped: until the next tap
                page.evaluate("orbitFn(true); orbitFn(false); 0"); page.wait_for_selector("#dictbtn.rec", timeout=5000)
                page.wait_for_timeout(700)
                self.assertTrue(page.locator("#dictbtn.rec").count(), name)
                page.evaluate("orbitFn(true); orbitFn(false); 0")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertEqual(len(sent), 2, name)
                # fn with another key: that key, no dictation
                page.evaluate("orbitFn(true); 0"); page.keyboard.press("ArrowLeft"); page.wait_for_timeout(400)
                page.evaluate("orbitFn(false); 0"); page.wait_for_timeout(300)
                self.assertEqual(page.locator("#dictbtn.rec, #dictbtn.busy").count(), 0, name)
                # the voice call's
                self.req("POST", "/api/settings", {"key_dictate": "AltRight", "key_voice": "MS:KeyV Fn"})
                page.wait_for_function("() => S.settings.key_voice === 'MS:KeyV Fn'", timeout=5000)
                page.evaluate("window.__calls = 0; window.toggleCall = () => { window.__calls++; }; 0")
                page.evaluate("orbitFn(true); orbitFn(false); 0")
                self.assertEqual(page.evaluate("window.__calls"), 1, name)
            finally:
                self.req("POST", "/api/settings", {"key_dictate": "AltRight", "key_voice": "MS:KeyV"})
                page.wait_for_function("() => S.settings.key_voice === 'MS:KeyV'", timeout=5000)
                page.unroute("**/api/dictate*"); page.evaluate("input.value = ''; 0")

    def test_a_dictation_key_the_window_loses_is_dropped_quietly(self):
        """The modifiers alone or fn, then the window lost within 1.5 s (or a key's up whose down the page never had):
        a shortcut the system took (⌘⌃⇧4, fn C), not dictation: dropped with no sound, no "cancelled", nothing sent;
        page.log says what started it. Kept, the window there: as before."""
        sid = self.new_session("dict-drop")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        played = """() => __snd.map(u => { const k = [...CHIME.urls].find(([, v]) => v === u); return k ? k[0] : u; })"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            sent, logs = [], []
            page.route("**/api/dictate*", lambda route, req: (sent.append(1), route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"raw": "x", "text": "x", "level": "light"}))))
            page.on("request", lambda r: "/api/log" in r.url and logs.append(json.loads(r.post_data or "{}")))
            page.evaluate(mic)
            page.evaluate("""() => { window.__snd = []; DSND.el = new Audio(); DSND.el._open = true;
              DSND.el.play = function () { if (!this.muted) __snd.push(this.src); return Promise.resolve(); }; }""")
            try:
                self.req("POST", "/api/settings", {"key_dictate": "AltRight Fn"})
                page.wait_for_function("() => S.settings.key_dictate === 'AltRight Fn'", timeout=5000)
                page.click("#inputhost .cm-content")
                # tapped, then the window goes: dropped
                page.evaluate("orbitFn(true); orbitFn(false); 0"); page.wait_for_selector("#dictbtn.rec", timeout=5000)
                page.evaluate("window.dispatchEvent(new Event('blur')); 0")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=3000)
                page.wait_for_timeout(300)
                self.assertEqual(page.evaluate(played), ["start:dict:"], name)
                self.assertEqual(page.locator(".toast", has_text="cancelled").count(), 0, name)
                # held, a key's up the page never had down (fn C): dropped
                page.evaluate("__snd.length = 0; orbitFn(true); 0"); page.wait_for_selector("#dictbtn.rec", timeout=5000)
                page.evaluate("dispatchEvent(new KeyboardEvent('keyup', { key: 'c', code: 'KeyC' })); orbitFn(false); 0")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=3000)
                page.wait_for_timeout(300)
                self.assertEqual(page.evaluate(played), ["start:dict:"], name)
                self.assertEqual(sent, [], name)
                dl = [(l.get("what"), l.get("via"), l.get("why")) for l in logs if l.get("kind") == "dictation"]
                self.assertEqual(dl, [("start", "fn tap", None), ("dropped", "fn tap", "window left"),
                                      ("start", "fn held", None), ("dropped", "fn held", "another key")], name)
                # the window kept, past 1.5 s: a blur stops nothing
                page.evaluate("__snd.length = 0; orbitFn(true); orbitFn(false); 0"); page.wait_for_selector("#dictbtn.rec", timeout=5000)
                page.wait_for_timeout(1700); page.evaluate("window.dispatchEvent(new Event('blur')); 0"); page.wait_for_timeout(200)
                self.assertTrue(page.locator("#dictbtn.rec").count(), name)
                page.evaluate("orbitFn(true); orbitFn(false); 0")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=8000)
                self.assertEqual(page.evaluate(played), ["start:dict:", "end:dict:"], name)
                self.assertEqual(len(sent), 1, name)
            finally:
                self.req("POST", "/api/settings", {"key_dictate": "AltRight"})
                page.wait_for_function("() => S.settings.key_dictate === 'AltRight'", timeout=5000)
                page.unroute("**/api/dictate*"); page.evaluate("input.value = ''; 0")

    def test_dictation_and_call_buttons_on_a_tablet(self):
        """A tablet (the full page, touch: no keys, no Esc): dictating shows the time, Done and Cancel; Done puts the
        text in, Cancel nothing. In a call the orb has Mute and End beside it; End hangs up."""
        sid = self.new_session("tablet-buttons")["id"]
        mic = """() => { const ctx = new AudioContext(), o = ctx.createOscillator(); o.start();
          Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true,
            value: async () => { const d = ctx.createMediaStreamDestination(); o.connect(d); return d.stream; } }); }"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            sent = []
            page.route("**/api/dictate*", lambda route, req: (sent.append(1), route.fulfill(status=200, content_type="application/json",
                       body=json.dumps({"raw": "ok", "text": "ok", "level": "light"}))))
            page.evaluate(mic)
            page.evaluate("document.body.classList.add('touch'); input.value = ''; 0")
            try:
                tap = lambda sel: page.locator(sel).dispatch_event("pointerdown")
                page.click("#dictbtn")
                page.wait_for_selector("#dictpill [data-dact='done']", timeout=5000); page.wait_for_timeout(600)
                h = page.evaluate("$('#dictpill [data-dact=done]').getBoundingClientRect().height")
                self.assertGreaterEqual(h, 32, name)  # (a finger's)
                page.screenshot(path=f"/tmp/orbit-tablet-dictate-{name}.png")
                tap("#dictpill [data-dact='done']")
                page.wait_for_function("() => input.value === 'ok'", timeout=8000)
                page.click("#dictbtn")
                page.wait_for_selector("#dictpill [data-dact='cancel']", timeout=5000); page.wait_for_timeout(600)
                tap("#dictpill [data-dact='cancel']")
                page.wait_for_function("() => !document.querySelector('#dictbtn.rec, #dictbtn.busy')", timeout=5000)
                page.wait_for_timeout(300)
                self.assertEqual((len(sent), page.evaluate("input.value")), (1, "ok"), name)
                # a call: Mute and End under the orb
                page.evaluate("""() => { VOICE.call = 'c-tab'; VOICE.sid = S.current; VOICE.mic = { getAudioTracks: () => [], getTracks: () => [] };
                  VOICE.pc = { connectionState: 'connected', close() {} }; VOICE.chimed = true; setVoicePhase('listening');
                  window.__hung = 0; window.hangUp = () => { window.__hung++; }; }""")
                page.wait_for_selector("#voiceorb .vend:not([hidden])", timeout=3000)
                page.screenshot(path=f"/tmp/orbit-tablet-orb-{name}.png")
                page.click("#voiceorb .vend")
                self.assertEqual(page.evaluate("window.__hung"), 1, name)
            finally:
                page.evaluate("VOICE.call = null; VOICE.pc = VOICE.mic = null; VOICE.phase = 'idle'; renderCaps(); document.body.classList.remove('touch'); input.value = ''; 0")
                page.unroute("**/api/dictate*")

    def test_phone_long_message_takes_the_whole_width(self):
        """The phone's input: one line beside its buttons; a message longer than a line gets the field's whole width, the
        buttons (the photo's at the left) on a row under it; empty again: one row."""
        sid = self.new_session("phone-long")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_selector("#composer #inputhost .cm-content", timeout=8000)
                page.evaluate("ta.value = 'short'; renderComposer(); 0")
                self.assertFalse(page.evaluate("$('#composer').classList.contains('multi')"), name)
                page.evaluate("ta.value = '限制每次买的次数和最多持仓量吗？是不是也可以按照这规则，同时提高一个倍数？比如说在 training 阶段，它这个 weight 为原来的十倍，然后在 simulation 中，对它的持仓和也做个十倍'; renderComposer(); 0")
                page.wait_for_timeout(100)
                self.assertTrue(page.evaluate("$('#composer').classList.contains('multi') && $('#composer').contains($('#attach'))"), name)
                host, send, field = (page.locator(sel).bounding_box() for sel in ("#inputhost", "#send", "#composer"))
                self.assertGreater(host["width"], field["width"] - 4, name)  # (the text: the whole width)
                self.assertGreaterEqual(send["y"], host["y"] + host["height"] - 2, name)  # (the buttons: under it)
                page.screenshot(path=f"/tmp/orbit-phone-long-{name}.png")
                page.evaluate("ta.value = ''; renderComposer(); 0")
                self.assertFalse(page.evaluate("$('#composer').classList.contains('multi') || $('#composer').contains($('#attach'))"), name)
            finally:
                ctx.close()

    def test_a_scheduled_request_shows_as_the_schedulers(self):
        """A request the scheduler sent ((schedule "NAME") TEXT, its origin kind "schedule") shows as its own: a clock
        tile, Wake-up / Scheduled / Watch, the name and when, the text without the prefix, a watch's events as a list,
        the journal as one line with a link (the Mac and the phone). An older one without the origin reads from its text."""
        sid = self.new_session("scheduled one")["id"]
        code, job = self.req("POST", "/api/schedules", {"name": "daily runs", "when": "weekdays 9am", "text": "Summarize last night's runs.", "sid": sid})
        self.assertEqual(code, 200, job)
        self.addCleanup(lambda: self.req("POST", f"/api/schedules/{job['id']}/delete", {}))
        jr = str(Path(self.work, "journal-daily.md"))
        self.req("POST", f"/api/sessions/{sid}/send", {"text": '(schedule "daily runs") Summarize last night\'s runs.\n\nNew events (one per line):\nrun 41 done\nrun 42 failed'
                 f"\n\nThis job's journal is {jr}: read it first; before you finish, append one entry (the time, what you did, what the next run should know).",
                 "origin": {"kind": "schedule", "id": job["id"], "name": "daily runs", "when": "weekdays at 09:00", "watch": True}})
        self.wait_card(sid, 1, ("completed",))
        self.req("POST", f"/api/sessions/{sid}/send", {"text": '(schedule "wake: check the eval") check the eval timing'})
        self.wait_card(sid, 2, ("completed",))
        heads = "[...document.querySelectorAll('.req.sched .schedhead')].map(h => [...h.querySelectorAll('.sch-k, .sch-n, .sch-w')].map(x => x.textContent))"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_selector(".req.sched .schedhead")
            self.assertEqual(page.evaluate(heads), [["Watch", "daily runs", "weekdays at 09:00"], ["Wake-up"]], name)
            self.assertEqual(page.inner_text(".req.sched .rtext"), "Summarize last night's runs.", name)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.schedev li')].map(x => x.textContent)"), ["run 41 done", "run 42 failed"], name)
            self.assertEqual(page.get_attribute(".schedjr .fref", "data-fref"), jr, name)
            self.assertEqual(page.evaluate("document.querySelectorAll('.req.sched')[1].querySelector('.rtext').textContent"), "check the eval timing", name)
            # "Schedule ▾": that job unfolded at the bubble's foot; "More details": the Schedules beside, that job selected
            page.evaluate("document.querySelector('.req.sched .schedhead').scrollIntoView({ block: 'center' })"); page.wait_for_timeout(150)
            page.locator(".req.sched [data-schedtoggle]").first.dispatch_event("click"); page.wait_for_selector(".schedinfo .sp-grid")
            info = page.inner_text(".schedinfo")
            for want in ("on", "weekdays at 09:00", "Summarize last night's runs.", "More details"):
                self.assertIn(want, info, name)
            if name == "chromium":
                page.locator(".card:has(.req.sched)").first.screenshot(path="/tmp/orbit-sched-card.png")
            page.click(".schedinfo .sp-more"); page.wait_for_timeout(500)
            self.assertEqual(page.evaluate("XV.cur"), job["id"], name)
            page.evaluate("document.querySelector('.req.sched [data-schedtoggle]').click()"); page.wait_for_timeout(150)  # (folded again)
            self.assertEqual(page.locator(".schedinfo").count(), 0, name)
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0"); page.wait_for_selector(".req.sched .schedhead")
                self.assertEqual(page.evaluate(heads), [["Watch", "daily runs", "weekdays at 09:00"], ["Wake-up"]], name)
                page.evaluate("document.querySelector('.req.sched .schedhead').scrollIntoView({ block: 'center' })"); page.wait_for_timeout(150)
                page.locator(".req.sched [data-schedtoggle]").first.dispatch_event("click"); page.wait_for_selector(".schedinfo .sp-grid")
                self.assertIn("weekdays at 09:00", page.inner_text(".schedinfo"), name)
                if name == "webkit":
                    page.locator(".req.sched").first.screenshot(path="/tmp/orbit-sched-phone.png")
            finally:
                ctx.close()

    def test_a_build_adds_to_a_sessions_menu(self):
        """registerSessionMenu (Req room #77): a build's items come after Rename in a session's menu; one provider that
        throws is skipped (logged), the others' items still come; another machine's session or a Fleet helper asks none."""
        sid = self.new_session("menu by a build")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate("""orbit.registerSessionMenu(() => { throw new Error('a broken build'); });
              orbit.registerSessionMenu(s => s.harness === 'claude' ? [{ label: 'Switch to Codex', run: () => { window.switched = s.id; } }] : []); 0""")
            page.evaluate(f"tabMenu({json.dumps(sid)}, {{ at: {{ x: 400, y: 120 }} }}); 0"); page.wait_for_selector(".menu")
            labels = page.evaluate("[...document.querySelectorAll('.menu .row, .menu [data-i]')].map(r => r.textContent.trim()).filter(Boolean)")
            i = next(k for k, x in enumerate(labels) if x.startswith("Rename"))
            self.assertTrue(labels[i + 1].startswith("Switch to Codex"), (name, labels[:4]))
            page.click(".menu >> text=Switch to Codex"); page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("window.switched"), sid, name)
            self.assertEqual(page.evaluate("[extSessionMenu({ harness: 'claude', fleet: true }).length, extSessionMenu({ harness: 'claude', remote: 'gpu' }).length]"), [0, 0], name)

    def test_the_phone_attaches_a_video(self):
        """The phone's attach takes videos too (iOS: Take Photo or Video, the library): one goes up as itself
        (/api/upload/raw, streamed), [name](path) into the input, and the request shows it as a video to play; the Mac
        shows the same request's video too."""
        sid = self.new_session("a video")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
                self.assertEqual(page.get_attribute("#photo", "accept"), "image/*,video/*", name)
                page.set_input_files("#photo", files=[{"name": f"clip-{name}.mp4", "mimeType": "video/mp4", "buffer": b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 5000}])
                page.wait_for_function("ta.value.includes('.mp4')", timeout=10000)
                v = page.evaluate("ta.value")
                self.assertRegex(v, rf"^\[[^\]]*clip-{name}\.mp4\]\(/.+/uploads/.+clip-{name}\.mp4\) ?$", name)
                page.evaluate("send(); 0")
                page.wait_for_selector(".req video.rvid", timeout=10000)
                # a photo still goes as before (base64, a JPEG when big): ![name](path)
                import base64
                png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
                page.set_input_files("#photo", files=[{"name": "dot.png", "mimeType": "image/png", "buffer": png}])
                page.wait_for_function("ta.value.includes('dot.png')", timeout=10000)
                self.assertRegex(page.evaluate("ta.value"), r"^!\[[^\]]*dot\.png\]\(/.+dot\.png\) ?$", name)
                self.assertIn("/api/raw?path=", page.get_attribute(".req video.rvid", "src"), name)
            finally:
                ctx.close()
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_selector(".req video.rvid", timeout=10000)

    def test_new_session_or_bot_on_the_mac(self):
        """⌘N's dialog offers Session | Bot (Session chosen); Bot makes the folder's bot (its files there), marked
        "bot" in the left panel, and the session menu offers Stop being a bot (Make it a bot for a session)."""
        for name, page in self.each():
            d = Path(self.work) / f"mac-bot-{name}"
            d.mkdir(exist_ok=True)
            self.open(page)
            page.evaluate("newSession(); 0")
            page.wait_for_selector(".dialog .segc")
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.dialog .segc button')].map(b => b.textContent + (b.classList.contains('on') ? '*' : ''))"),
                             ["Session*", "Bot"], name)
            self.assertTrue(page.evaluate("document.querySelector('.dialog .field .fnote').hidden"), name)  # (a session: no note)
            page.click(".dialog .segc button:has-text('Bot')")
            self.assertIn("AGENTS.md", page.inner_text(".dialog .field .fnote"), name)  # (a bot: what it is, and where its role goes)
            vals = page.evaluate("[...document.querySelectorAll('.dialog input')].map(i => i.value)")
            page.locator(".dialog input").nth(0).fill(f"mac bot {name}")
            page.locator(".dialog input").nth(1 if len(vals) > 1 else 0).fill(str(d))
            page.keyboard.press("Meta+Enter")
            page.wait_for_function("() => !document.querySelector('.dialog')", timeout=8000)
            sid = page.evaluate("S.current")
            s = self.desk.get(sid)
            self.assertEqual((s.bot, os.path.realpath(s.cwd)), (True, os.path.realpath(d)), name)
            self.assertTrue((d / "MEMORY.md").is_file() and (d / "HANDOFF.md").is_file(), name)
            page.evaluate("S.left.shown = true; S.left.tab = 'sessions'; applyLeft(); renderLeft(); 0")
            page.wait_for_selector(f"#plist .prow.ss[data-k$=':{sid}'] .smark.bot .btile", state="attached", timeout=5000)
            page.evaluate(f"tabMenu({json.dumps(sid)}, {{ at: {{ x: 400, y: 120 }} }}); 0")
            page.click(".menu >> text=Stop being a bot")
            page.wait_for_function(f"() => !S.sessions.get({json.dumps(sid)}).bot", timeout=5000)
            self.assertFalse(self.desk.get(sid).bot, name)
            page.evaluate(f"tabMenu({json.dumps(sid)}, {{ at: {{ x: 400, y: 120 }} }}); 0")
            self.assertTrue(page.locator(".menu >> text=Make it a bot").count(), name)
            page.keyboard.press("Escape")

    def test_new_session_or_bot_on_the_phone(self):
        """The phone's New session sheet offers Session | Bot (Session chosen); Bot makes the folder's bot, marked in
        the list; its session menu says Stop being a bot."""
        for name, b in self.browsers.items():
            d = Path(self.work) / f"phone-bot-{name}"
            d.mkdir(exist_ok=True)
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate("newSession(); 0")
                page.wait_for_selector(".psheet [data-chips=kind]")
                self.assertEqual(page.evaluate("[...document.querySelectorAll('[data-chips=kind] .chip')].map(c => c.textContent + (c.classList.contains('on') ? '*' : ''))"),
                                 ["Session*", "Bot"], name)
                self.assertTrue(page.evaluate("document.querySelector('#nf-kindnote').hidden"), name)
                page.click("[data-chips=kind] .chip:has-text('Bot')")
                self.assertIn("AGENTS.md", page.inner_text("#nf-kindnote"), name)
                page.fill("#nf-name", f"phone bot {name}")
                page.fill("#nf-cwd", str(d))
                page.click(".psheet [data-ok]")
                page.wait_for_function("() => S.current", timeout=8000)
                sid = page.evaluate("S.current")
                self.assertTrue(self.desk.get(sid).bot, name)
                self.assertTrue((d / "MEMORY.md").is_file(), name)
                self.assertIn('class="hlogo btile"', page.evaluate(f"rowHtml(S.sessions.get({json.dumps(sid)}))"), name)
                page.evaluate("sessionMenu(); 0")
                page.wait_for_selector(".asheet .arow:has-text('Stop being a bot')")
            finally:
                ctx.close()

    def test_phone_forks_to_another_folder(self):
        """The phone's session menu has Fork to… (as the Mac's): the New session sheet started from the session (its
        name + (fork), its folder, agent and group); another folder makes a hand-over there, opened with its first
        request."""
        src = self.new_session("phone-fork-src")
        self.req("POST", f"/api/sessions/{src['id']}/send", {"text": "the first request"})
        self.wait_card(src["id"], 1, ("completed",))
        for name, b in self.browsers.items():
            other = Path(self.work) / f"phone-fork-{name}"
            other.mkdir(exist_ok=True)
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(src['id'])}); sessionMenu(); 0")
                page.click(".asheet .arow:has-text('Fork to…')")
                page.wait_for_selector(".psheet #nf-cwd")
                self.assertIn("Fork “phone-fork-src” to", page.inner_text(".psheet .ptitle"), name)
                self.assertEqual(page.input_value("#nf-name"), "phone-fork-src (fork)", name)
                self.assertTrue(page.input_value("#nf-cwd").rstrip("/").endswith("work"), name)
                self.assertEqual(page.locator("#nf-text").count(), 0, name)  # (no first request: the hand-over is it)
                self.assertEqual(page.locator("#nf-model").count(), 1, name)  # (the model and effort, as the Mac's dialog)
                page.fill("#nf-cwd", str(other))
                page.click("[data-chips=effort] .chip:has-text('high') >> nth=0")
                page.click(".psheet [data-ok]")
                page.wait_for_function(f"() => S.current && S.current !== {json.dumps(src['id'])}", timeout=8000)
                new = page.evaluate("S.current")
                self.assertEqual(os.path.realpath(self.desk.get(new).cwd), os.path.realpath(other), name)
                self.assertEqual(self.desk.get(new).effort, "high", name)
                page.wait_for_selector("#cards .card", timeout=3000)
                self.assertIn("handover", page.inner_text("#cards .card"), name)
                page.screenshot(path=f"/tmp/orbit-phone-forkto-{name}.png")
            finally:
                ctx.close()

    def test_phone_answers_what_the_agent_asks(self):
        """The phone shows what the agent asks on its card, as the Mac does, and answers it: a permission by its
        option's button, a question by a typed answer (Send). OpenCode's own asks, answered there, end its turn."""
        env = {"ORBIT_OPENCODE_BIN": f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).parent / 'fake_opencode.py'))}",
               "ORBIT_OPENCODE_DB": str(Path(self.tmp.name) / "opencode" / "opencode.db")}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in saved.items()])
        for name, b in self.browsers.items():
            sid = self.req("POST", "/api/sessions", {"cwd": self.work, "name": f"phone-asks-{name}", "harness": "opencode", "mode": "default"})[1]["id"]
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                self.req("POST", f"/api/sessions/{sid}/send", {"text": "ask"})
                page.wait_for_selector("#card-1 .needs [data-askopt]", timeout=15000)
                page.screenshot(path=f"/tmp/orbit-phone-ask-{name}.png")
                page.locator("#card-1 .needs .pill:not(.quiet)").first.click()
                c = self.wait_card(sid, 1, ("completed",), timeout=15)
                self.assertIn("allowed", c["answer"], name)
                page.wait_for_selector("#card-1 .asked", timeout=5000)
                self.assertEqual(page.locator("#card-1 .needs").count(), 0, name)
                self.req("POST", f"/api/sessions/{sid}/send", {"text": "question"})
                page.wait_for_selector("#card-2 .needs .ask-text", timeout=15000)
                page.fill("#card-2 .ask-text", "orbit-db")
                page.click("#card-2 [data-asksend]")
                c = self.wait_card(sid, 2, ("completed",), timeout=15)
                self.assertIn("orbit-db", c["answer"], name)
            finally:
                ctx.close()
                self.req("POST", f"/api/sessions/{sid}/close")

    def test_phone_settings_choose_the_voice_provider(self):
        """The phone's Settings → Voice calls: GPT Live or Gemini Live (the server's live_provider), the chosen one
        checked; a tap switches it."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded && S.settings", timeout=15000)
                page.evaluate("settingsSheet(); 0")
                page.wait_for_selector("#st-voice [data-prov='gemini']", timeout=5000)
                self.assertTrue(page.locator("#st-voice [data-prov='openai'] .state.ok").count(), name)
                page.tap("#st-voice [data-prov='gemini']")
                page.wait_for_function("() => S.settings.live_provider === 'gemini'", timeout=5000)
                self.assertEqual(self.req("GET", "/api/settings")[1]["live_provider"], "gemini")
                self.assertTrue(page.locator("#st-voice [data-prov='gemini'] .state.ok").count(), name)
                page.screenshot(path=f"/tmp/orbit-phone-voice-provider-{name}.png")
            finally:
                self.req("POST", "/api/settings", {"live_provider": "openai"})
                ctx.close()

    def test_the_gpt_live_version_is_chosen_in_settings(self):
        """Settings → Voice: the GPT Live version right under the provider (the Mac's dialog, the phone's sheet), the
        chosen one shown; choosing another sets live_model; how soon it answers a pause (live_eagerness) the same.
        Gemini chosen: neither."""
        try:
            for name, page in self.each():
                self.open(page)
                page.evaluate("settingsDialog('voice'); 0"); page.wait_for_selector(".settings-modal .keyrec", timeout=5000)
                rows = page.evaluate("[...document.querySelectorAll('.settings-modal .set-row .set-name, .settings-modal .set-row .set-label')].map(e => e.textContent.trim())")
                self.assertIn("Model", rows, name)
                self.assertEqual(rows.index("Model"), rows.index("Provider") + 1, name)
                self.assertIn("Answers when you pause", rows, name)
                page.evaluate("closeModal(); 0")
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.loaded && S.settings", timeout=15000)
                    page.evaluate("settingsSheet(); 0")
                    page.wait_for_selector("#st-lmodel [data-lmodel='gpt-live-1.1']", timeout=5000)
                    self.assertTrue(page.locator("#st-lmodel [data-lmodel='gpt-live-1.2'] .state.ok").count(), name)
                    page.tap("#st-lmodel [data-lmodel='gpt-live-1.1']")
                    page.wait_for_function("() => S.settings.live_model === 'gpt-live-1.1'", timeout=5000)
                    self.assertEqual(self.req("GET", "/api/settings")[1]["live_model"], "gpt-live-1.1")
                    self.assertTrue(page.locator("#st-lmodel [data-lmodel='gpt-live-1.1'] .state.ok").count(), name)
                    page.tap("#st-eager [data-eager='low']")
                    page.wait_for_function("() => S.settings.live_eagerness === 'low'", timeout=5000)
                    self.assertTrue(page.locator("#st-eager [data-eager='low'] .state.ok").count(), name)
                    page.tap("#st-voice [data-prov='gemini']")
                    page.wait_for_function("() => S.settings.live_provider === 'gemini'", timeout=5000)
                    self.assertFalse(page.locator("#st-lmodel").is_visible(), name)
                finally:
                    self.req("POST", "/api/settings", {"live_provider": "openai", "live_model": "gpt-live-1.2", "live_eagerness": "medium"})
                    ctx.close()
        finally:
            self.req("POST", "/api/settings", {"live_provider": "openai", "live_model": "gpt-live-1.2"})

    def test_gemini_call_in_the_ios_app_relays_natively(self):
        """With Gemini chosen, the iOS app (OrbitNative.relay) holds the call itself: the page's offer asks the app for a
        relay (no WebRTC), posts "relay" to /api/live/start, and hands the answer's call to the app; the page opens no
        microphone of its own. An app without relay (Android) leaves it to the page (RelayPC)."""
        sid = self.new_session("gem-app")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            ctx.add_init_script("""window.OrbitNative = { call: true, dictate: true, relay: true, version: 3, app: 'ios' }; window.__msgs = [];
              window.webkit = { messageHandlers: { orbit: { postMessage(m) { __msgs.push(m);
                const more = m.op === 'offer' ? { sdp: m.relay ? 'relay' : 'v=0' } : {};
                if (m.id) setTimeout(() => window.__orbitNative({ t: 'reply', id: m.id, ok: true, ...more }), 30); } } } };
              Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true, value: async () => { window.__gum = 1; throw new Error('no'); } });""")
            page = ctx.new_page()
            starts = []
            page.route("**/api/live/start", lambda route, req: (starts.append(json.loads(req.post_data or "{}")), route.fulfill(
                status=200, content_type="application/json", body=json.dumps({"call": "call-abc123", "relay": True, "sdp": "", "rate": 24000}))))
            page.route("**/api/live/stop", lambda route, req: route.fulfill(status=200, content_type="application/json", body="{}"))
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded && S.settings", timeout=15000)
                page.evaluate("S.settings.live_provider = 'gemini'; 0")
                page.evaluate(f"startCall({json.dumps(sid)}); 0")
                page.wait_for_function("() => __msgs.some(m => m.op === 'answer')", timeout=8000)
                offer = page.evaluate("__msgs.find(m => m.op === 'offer')")
                self.assertTrue(offer["relay"], name)
                self.assertEqual(starts[0]["sdp"], "relay", name)
                self.assertEqual(page.evaluate("__msgs.find(m => m.op === 'answer').call"), "call-abc123", name)
                self.assertFalse(page.evaluate("!!window.__gum"), name)  # (the app's microphone, not the page's)
                page.evaluate("hangUp(); 0")
            finally:
                ctx.close()

    def test_a_request_that_ended_without_a_reply_says_so(self):
        """A finished request with no answer, no follow-up (the turn ended on a tool call): "Ended without a reply"
        under its steps, on the Mac's page and the phone's; an answer, a follow-up, a running one, an auto turn: none."""
        c = "{ state: 'completed', steps: [{ kind: 'tool', name: 'Bash' }], followups: [] }"
        for name, page in self.each():
            self.open(page)
            self.assertIn("the steps above are all it did", page.evaluate(f"noReply({c}, '')"), name)
            self.assertEqual(page.evaluate(f"[noReply({c}, 'an answer'), noReply({{...{c}, followups: ['x']}}, ''), noReply({{...{c}, state: 'thinking'}}, ''), noReply({{...{c}, kind: 'auto'}}, '')].join('')"), "", name)
            self.assertIn("Ended without a reply.", page.evaluate("noReply({ state: 'completed', steps: [] }, '')"), name)

    def test_dictation_in_the_ios_app(self):
        """In the iOS app (OrbitNative.dictate) the app records, not the page (a page's sound stopped the page's own
        recording there): Talk asks the app to start (with its sounds), Talk again to stop; its recording (AAC) goes to
        /api/dictate as audio/mp4 and the text into the input. The page plays no sound and opens no microphone."""
        sid = self.new_session("ios-dictation")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            ctx.add_init_script("""window.OrbitNative = { call: true, dictate: true, version: 2, app: 'ios' }; window.__msgs = [];
              window.webkit = { messageHandlers: { orbit: { postMessage(m) { __msgs.push(m);
                const more = m.op === 'dictStop' && !m.cancel ? { audio: btoa('fake aac from the app') } : {};
                if (m.id) setTimeout(() => window.__orbitNative({ t: 'reply', id: m.id, ok: true, ...more }), 50); } } } };
              Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { configurable: true, value: async () => { window.__gum = 1; throw new Error('no'); } });
              window.__played = 0; HTMLMediaElement.prototype.play = function () { window.__played++; return Promise.resolve(); };""")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate("LS.set('dictMode', false); 0")
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_selector("#dictbtn:not([hidden])", timeout=8000)
                sent = []
                page.route("**/api/dictate*", lambda route, req: (sent.append({"type": req.headers.get("content-type", ""), "body": req.post_data_buffer or b""}), route.fulfill(
                    status=200, content_type="application/json", body=json.dumps({"raw": "明天 ten am 开会", "text": "明天 10 点开会。", "level": "light"}))))
                page.evaluate("window.__played = 0; 0")
                page.tap("#dictbtn")
                page.wait_for_selector("#dvtalk.rec", timeout=5000)
                page.wait_for_timeout(500)
                page.tap("#dvtalk")
                page.wait_for_function("() => ta.value === '明天 10 点开会。'", timeout=8000)
                ops = page.evaluate("__msgs.map(m => m.op)")
                self.assertEqual([o for o in ops if o.startswith("dict")], ["dictStart", "dictStop"], name)
                self.assertFalse(page.evaluate("__msgs.find(m => m.op === 'dictStart').sound"), name)  # (a phone: no sounds by default)
                page.evaluate("LS.set('dictSound', true); 0")  # (its own choice: Settings → Voice → Sounds there)
                page.tap("#dvtalk"); page.wait_for_selector("#dvtalk.rec", timeout=5000); page.wait_for_timeout(300)
                page.tap("#dvcancel"); page.wait_for_function("() => !document.querySelector('#dvtalk.rec, #dvtalk.busy')", timeout=3000)
                self.assertTrue(page.evaluate("__msgs.filter(m => m.op === 'dictStart').pop().sound"), name)
                self.assertEqual(len(sent), 1, name)
                self.assertTrue(sent[0]["type"].startswith("audio/mp4"), sent[0]["type"])
                self.assertEqual(page.evaluate("[window.__gum || 0, window.__played]"), [0, 0], name)  # (no page microphone, no page sound)
            finally:
                ctx.close()

    def restart_same_port(self):
        """The test server stopped and started again on its port (the page stays): its desk anew, from the state."""
        import threading
        from orbit.desk import Desk
        from orbit.server import make_server
        cls, port = type(self), self.port
        cls._unserve()
        cls.desk = Desk(cls.state)
        for _ in range(50):
            try:
                cls.srv = make_server(port, cls.desk); break
            except OSError:
                time.sleep(0.1)
        cls.srv.RequestHandlerClass.port = port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    def test_a_shell_gone_with_the_server_comes_back(self):
        """A shell lives in the server's process: after a restart its id is unknown (its stream 404, its input 404). The
        pane gets a new shell in the same folder by itself and says so; typing works again (it did not: 2026-12-02)."""
        sid = self.new_session("shell-back")["id"]
        screen = "(() => { const b = SH.term.buffer.active; let t = ''; for (let i = 0; i < b.length; i++) t += b.getLine(i).translateToString(true) + '\\n'; return t; })()"
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(200)
            page.evaluate("showShell(true); 0")
            page.wait_for_function("() => SH.id && SH.unwatch && SHMUX.mid", timeout=8000)
            page.evaluate("shellInput('printf %s-%s one 42; echo\\r'); 0")
            page.wait_for_function(f"() => {screen}.includes('one-42')", timeout=8000)
            # its input goes to a shell the server no longer has (gone without a word, as in a restart)
            old = page.evaluate("SH.id")
            self.desk.shells.by_id.pop(old)
            page.evaluate("shellInput('echo lost\\r'); 0")
            page.wait_for_function(f"() => SH.id && SH.id !== {json.dumps(old)} && {screen}.includes(\"server restarted\")", timeout=10000)
            page.evaluate("shellInput('printf %s-%s two 43; echo\\r'); 0")
            page.wait_for_function(f"() => {screen}.includes('two-43')", timeout=8000)
            # the server restarted (on its port, its shells gone with its process): the stream, back, finds none
            old = page.evaluate("SH.id")
            self.restart_same_port()
            page.wait_for_function(f"() => SH.id && SH.id !== {json.dumps(old)} && SH.unwatch && SHMUX.mid", timeout=20000)
            page.evaluate("shellInput('printf %s-%s three 44; echo\\r'); 0")
            page.wait_for_function(f"() => {screen}.includes('three-44')", timeout=8000)
            page.evaluate("hideShell(); 0")

    def test_tabs_shrink_first_then_wrap_under_the_lead(self):
        """The tab strip shrinks its tabs first (never under 150pt: some of each name still shows), then wraps; a wrapped
        row starts at the window's left edge, under the lead (☰ · logo · the group), not beside it; the first row's tabs
        never sit under the lead (also in the app, its window buttons at 80pt)."""
        gid = self.group("Tab rows")
        for i in range(4):
            self.session_in(gid, f"a fairly long session name {i}")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(400)
            rows = lambda: page.evaluate("[...new Set([...document.querySelectorAll('#tabs .tab')].map(t => Math.round((t.offsetTop + t.offsetHeight / 2) / 20)))].length")
            self.assertEqual(rows(), 1, name)  # (4 tabs: one row, shrunk to share it)
            for app in (False, True):
                page.evaluate(f"document.body.classList.toggle('app', {str(app).lower()}); leadRoom(); 0"); page.wait_for_timeout(200)
                first = page.evaluate("(() => { const t = document.querySelector('#tabs .tab').getBoundingClientRect(), l = document.querySelector('#titlebar > .lead').getBoundingClientRect(); return [t.left, l.right]; })()")
                self.assertGreaterEqual(first[0], first[1] - 0.5, (name, app, first))  # (never under the lead)
            page.evaluate("document.body.classList.remove('app'); leadRoom(); 0")
        for i in range(4, 14):
            self.session_in(gid, f"another long session name {i}")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchGroup({json.dumps(gid)}); 0"); page.wait_for_timeout(500)
            got = page.evaluate("""(() => { const ts = [...document.querySelectorAll('#tabs .tab')], row = t => Math.round((t.offsetTop + t.offsetHeight / 2) / 20);
              const tops = [...new Set(ts.map(row))].sort((a, b) => a - b);  // (a row by its middle: the active tab is a lifted pill)
              const second = ts.find(t => row(t) === tops[1]), lead = document.querySelector('#titlebar > .lead').getBoundingClientRect();
              return { rows: tops.length, minw: Math.min(...ts.map(t => t.getBoundingClientRect().width)), secondLeft: second && second.getBoundingClientRect().left, leadLeft: lead.left, leadRight: lead.right }; })()""")
            page.screenshot(path=f"/tmp/orbit-tabrows-{name}.png", clip={"x": 0, "y": 0, "width": 1280, "height": 160})
            self.assertGreaterEqual(got["rows"], 2, (name, got))
            self.assertGreaterEqual(got["minw"], 149, (name, got))  # (shrunk, not crushed)
            self.assertLess(got["secondLeft"], got["leadRight"], (name, got))  # (a wrapped row starts under the lead)
            # in the app every row keeps its right end free (84pt): a press there moves the window, however many tabs
            page.evaluate("document.body.classList.add('app'); leadRoom(); 0"); page.wait_for_timeout(200)
            free = page.evaluate("""(() => { const right = document.querySelector('#tabs').getBoundingClientRect().right, rows = new Map();
              for (const t of document.querySelectorAll('#tabs > .tab, #tabs > #addtab')) { const r = t.getBoundingClientRect(), k = Math.round((r.top + r.height / 2) / 20);
                rows.set(k, Math.max(rows.get(k) || 0, r.right)); }
              return [...rows.values()].map(x => Math.round(right - x)); })()""")
            self.assertGreaterEqual(len(free), 2, (name, free))
            self.assertGreaterEqual(min(free), 83, (name, free))
            page.evaluate("document.body.classList.remove('app'); leadRoom(); 0")

    def test_option_word_keys_never_type_a_symbol(self):
        """⌥F ⌥B ⌥D in the input are Emacs word keys (forward, back, kill), never ƒ ∫ ∂, also as an input method
        (Pinyin) sends them: keyCode 229."""
        gid = self.group("Alt keys"); sid = self.session_in(gid, "alt-a")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.click("#inputhost .cm-content"); page.wait_for_timeout(100)
            page.evaluate("input.value = 'hello world again'; input.setSelectionRange(0, 0); 0")
            page.keyboard.press("Alt+KeyF"); self.assertEqual(page.evaluate("input.selectionStart"), 5, name)
            prevented = page.evaluate("""() => { const ev = new KeyboardEvent('keydown', { key: 'ƒ', code: 'KeyF', altKey: true, bubbles: true, cancelable: true });
              Object.defineProperty(ev, 'keyCode', { get: () => 229 }); input.dispatchEvent(ev); return ev.defaultPrevented; }""")
            self.assertEqual((prevented, page.evaluate("[input.value, input.selectionStart]")), (True, ["hello world again", 11]), name)
            page.keyboard.press("Alt+KeyB"); self.assertEqual(page.evaluate("input.selectionStart"), 6, name)
            page.keyboard.press("Alt+KeyD"); self.assertEqual(page.evaluate("input.value"), "hello  again", name)
            page.evaluate("input.value = ''; 0")

    def test_cat_theme(self):
        """Settings → Appearance → Theme: Default or the cat's (named after it once it has a name). The cat's colours stay
        light whatever the system's scheme (and so does the code's highlighting), the logo is the cat; it is there from
        the first paint after a reload, and Default gives Orbit's own back. The cat on the input purrs when clicked; a
        drag picks it up (hanging), and it stays where it is let go, or lies on the input again let go just above it."""
        gid = self.group("Cat")
        self.session_in(gid, "with a cat")
        for name, page in self.each():
            self.open(page)
            page.emulate_media(color_scheme="dark")
            page.evaluate("setPref('theme', 'ginger'); setPref('petName', 'Tom'); 0")
            look = "() => [document.documentElement.dataset.theme || '', $('#logo').getAttribute('src'), $('#logo').title, getComputedStyle(document.body).backgroundColor, [...document.querySelectorAll('link[href*=\"/hljs-\"]')].map(l => l.media)]"
            cat = ["ginger", "/vendor/ginger-cat.svg", "Tom", "rgb(255, 252, 248)", ["all", "not all"]]
            self.assertEqual(page.evaluate(look), cat, name)
            page.reload(); page.wait_for_function(READY, timeout=15000)
            self.assertEqual(page.evaluate(look), cat, name)
            page.evaluate(f"switchGroup({json.dumps(gid)}); 0")
            page.wait_for_selector(".lazycat svg .lc-body", state="visible")  # (the cat lying on the input)
            page.click(".lazycat svg", position={"x": 40, "y": 50})
            self.assertTrue(page.evaluate("$('.lazycat').classList.contains('happy')"), name)  # (a pat: it purrs)
            bb = page.query_selector(".lazycat .lc-lie svg").bounding_box()  # a drag: picked up, it hangs; let go, it stays
            x, y = bb["x"] + 40, bb["y"] + 40
            page.mouse.move(x, y); page.mouse.down()
            for i in range(1, 9):
                page.mouse.move(x - i * 30, y - i * 30); page.wait_for_timeout(16)
            self.assertTrue(page.is_visible(".lazycat.held .lc-hang svg"), name)
            page.mouse.up(); page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("[$('.lazycat').parentElement.tagName, JSON.parse(localStorage.getItem('orbit.cat')).free, $('.lazycat').classList.contains('held')]"), ["BODY", True, False], name)
            bb, cb = page.query_selector(".lazycat .lc-lie svg").bounding_box(), page.query_selector("#composer").bounding_box()
            page.mouse.move(bb["x"] + 40, bb["y"] + 40); page.mouse.down()
            for i in range(1, 9):  # (let go just above the input: it lies on the input again)
                page.mouse.move(bb["x"] + 40 + (cb["x"] + cb["width"] - 300 - bb["x"] - 40) * i / 8, bb["y"] + 40 + (cb["y"] - 120 - bb["y"] - 40) * i / 8); page.wait_for_timeout(16)
            page.mouse.up(); page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("$('.lazycat').parentElement.id"), "composer", name)
            page.evaluate("setZoom(1.3, false)"); page.wait_for_timeout(200)  # (zoomed: the scruff still under the pointer)
            bb = page.query_selector(".lazycat .lc-lie svg").bounding_box()
            x, y = bb["x"] + 40, bb["y"] + 40
            page.mouse.move(x, y); page.mouse.down()
            for i in range(1, 9):
                page.mouse.move(x - i * 20, y - i * 15); page.wait_for_timeout(16)
            page.wait_for_timeout(250)
            r = page.query_selector(".lazycat.held").bounding_box()  # (the scruff: a point, whatever the swing)
            self.assertLess(abs(r["x"] - (x - 160)), 4, name)
            self.assertLess(abs(r["y"] - (y - 120)), 4, name)
            page.mouse.up(); page.evaluate("setZoom(1, false)")
            page.keyboard.press("Meta+Comma"); page.wait_for_selector(".settings-modal")
            page.click('[data-sec="appearance"]'); page.wait_for_timeout(200)
            self.assertEqual(page.eval_on_selector_all(".segc", "es => [...es[0].querySelectorAll('button')].map(b => b.textContent)"), ["Default", "Tom"], name)
            page.click('.segc button[data-v=""]'); page.wait_for_timeout(200)
            got = page.evaluate(look)
            self.assertEqual(got[:3], ["", "/vendor/logo.png", ""], name)
            self.assertNotEqual(got[3], cat[3], name)  # (Orbit's dark page again)
            self.assertFalse(page.is_visible(".lazycat"), name)

    def test_no_favorites_and_no_group_digits(self):
        """No ★ Favorites view: the Groups panel and the group menu list the groups only; no ⌘ digit on a group (⌘1 is
        the left panel, a window per group: ⌘⇧N), its mark starts the row."""
        for name, page in self.each():
            self.open(page)
            first = page.evaluate("topGroups()[0].id")
            page.evaluate("S.left.shown = true; applyLeft(); setPanelTab('sessions'); 0")
            page.wait_for_selector("#plist .prow.grp")
            self.assertNotIn("Favorites", page.inner_text("#plist"), name)
            self.assertIsNone(page.query_selector(f"#plist .prow.grp[data-k='g:{first}'] .ix"), name)
            page.click("#grouppill .gcaret")
            page.wait_for_selector(".menu .row")
            self.assertNotIn("Favorites", page.inner_text(".menu"), name)
            page.keyboard.press("Escape")

    def test_earlier_cards_come_in_only_when_the_scrolling_stops(self):
        """A long conversation draws its latest 40 requests; the earlier ones come in above once the user's scrolling
        stops, the view kept where it was. Never during the scroll: WebKit drops a scrollTop written during a
        trackpad's momentum, and the view ran up to the first request."""
        sid = self.new_session("long-scroll")["id"]
        for i in range(56):
            c = self.req("POST", f"/api/sessions/{sid}/send", {"text": f"request {i} " + " ".join(f"w{k}" for k in range(120))})[1]
            self.wait_card(sid, c["id"], ("completed",))
        first_in_view = """(() => { const t = conv.getBoundingClientRect().top;
            const el = [...document.querySelectorAll('#cards .card')].find(c => c.getBoundingClientRect().bottom > t + 1); return el && el.id })()"""
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0")
            page.wait_for_function("() => CONV.from === 16", timeout=5000)
            page.evaluate("""(() => {  // every scrollTop written while the user scrolls, counted
                const d = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop'); window.WRITES = 0;
                Object.defineProperty(conv, 'scrollTop', { get() { return d.get.call(this); },
                    set(v) { if (CONVL.userScrolling()) WRITES++; d.set.call(this, v); }, configurable: true }); })()""")
            page.mouse.move(700, 400)
            for _ in range(80):  # up past the top of what is drawn, without a pause
                page.mouse.wheel(0, -600)
                page.wait_for_timeout(20)
                if page.evaluate("conv.scrollTop") < 50:
                    break
            self.assertEqual(page.evaluate("CONV.from"), 16, name)  # (still scrolling: nothing put in above)
            self.assertLess(page.evaluate("conv.scrollTop"), 50, name)
            seen = page.evaluate(first_in_view)
            where = "document.getElementById(%r).getBoundingClientRect().top - conv.getBoundingClientRect().top" % seen
            y = page.evaluate(where)
            page.wait_for_function("() => CONV.from === 0", timeout=3000)  # stopped: the earlier ones in
            self.assertLess(abs(page.evaluate(where) - y), 2, name)  # (the same card in the same place)
            self.assertGreater(page.evaluate("conv.scrollTop"), 1000, name)
            self.assertEqual(page.evaluate("WRITES"), 0, name)

    def wait_disk(self, p, timeout=8):
        end = time.time() + timeout
        while time.time() < end and not Path(p).exists():
            time.sleep(0.1)
        self.assertTrue(Path(p).exists(), f"{p} never appeared")

    def wait_gone(self, p, timeout=8):
        end = time.time() + timeout
        while time.time() < end and Path(p).exists():
            time.sleep(0.1)
        self.assertFalse(Path(p).exists(), f"{p} is still there")

    def test_phone_screen_is_held_and_darkened_only_in_a_call(self):
        """The phone holds its screen on (and darkens it after a minute untouched) only during a voice call: otherwise
        it sleeps as it would; the call over, the dark screen goes."""
        self.new_session("awake")
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                page.evaluate("DIM.AFTER_MS = 300; 0")
                page.evaluate("document.dispatchEvent(new Event('pointerdown')); 0"); page.wait_for_timeout(700)  # (a touch, then untouched past the "minute", no call)
                self.assertFalse(page.evaluate("awakeWanted()"), name)
                self.assertTrue(page.evaluate("document.querySelector('#dimmer').hidden"), name)
                self.assertTrue(page.evaluate("(() => { VOICE.phase = 'listening'; VOICE.mic = {}; const r = awakeWanted(); VOICE.phase = 'idle'; VOICE.mic = null; return r; })()"), name)  # (in a call)
                page.evaluate("window.realAwake = awakeWanted; awakeWanted = () => true; dimSync(); 0")  # a call begins (no microphone here)
                page.wait_for_timeout(700)
                self.assertFalse(page.evaluate("document.querySelector('#dimmer').hidden"), name)
                page.evaluate("awakeWanted = realAwake; dimSync(); 0")  # over
                page.wait_for_timeout(400)
                self.assertTrue(page.evaluate("document.querySelector('#dimmer').hidden"), name)
            finally:
                ctx.close()

    def test_phone_lists_each_machine_as_a_section(self):
        """The phone's Groups list as the Mac's: with other machines, a section each (This Mac first, then each by the
        name it was given), its groups in it a step in, a session there without a machine tag; a section folds; an
        unreachable one says so; a new session offers the chosen machine's groups only."""
        gid = self.group("Phone local")
        self.session_in(gid, "phone-here")
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                page.wait_for_function("() => S.online", timeout=10000); page.wait_for_timeout(800)  # (the live stream's first news in: then the fake machines)
                page.evaluate("""() => {
                  const ms = [{ name: "betsy", label: "Betsy's Mac", ok: true, error: "" }, { name: "gpu", label: "GPU box", ok: false, error: "timed out" }];
                  Object.defineProperty(S, "machines", { get: () => ms, set() {}, configurable: true });  // (the server's news has none)
                  S.groups.push({ id: "betsy~g1", name: "VexAI2", remote: "betsy" }, { id: "betsy~g2", name: "Learning", remote: "betsy" });
                  S.sessions.set("betsy~s1", { id: "betsy~s1", name: "jetson-dev", remote: "betsy", group: "betsy~g1", cwd: "/@betsy/home/z", state: "ready", harness: "claude", created: 1 });
                  renderList(); }""")
                page.wait_for_timeout(200)
                page.screenshot(path=f"/tmp/orbit-phone-machines-{name}.png")
                heads = page.evaluate("[...document.querySelectorAll('#slist .mhead .mn')].map(e => e.textContent)")
                self.assertEqual(heads, ["This Mac", "Betsy's Mac", "GPU box"], name)
                inb = page.evaluate("[...document.querySelectorAll('#slist .msec[data-machine=betsy] .shead .gn')].map(e => e.textContent)")
                self.assertEqual(inb, ["VexAI2", "Learning"], name)
                self.assertIn("Phone local", page.evaluate("document.querySelector('#slist .msec[data-machine=\"\"]').textContent"), name)
                row = page.locator("#slist .msec[data-machine=betsy] .srow[data-open='betsy~s1']")
                self.assertEqual(row.locator(".mtag").count(), 0, name)  # (its section says where it is)
                self.assertIn("Unreachable: timed out", page.inner_text("#slist .msec[data-machine=gpu]"), name)
                x = lambda sel: page.evaluate(f"document.querySelector({json.dumps(sel)}).getBoundingClientRect().left")
                self.assertGreater(x("#slist .msec[data-machine=betsy] .shead .gn"), x("#slist .msec[data-machine=betsy] .mhead .mi"), name)  # (a step in: under its name)
                page.click("#slist .msec[data-machine=betsy] .mhead")
                self.assertEqual(page.locator("#slist .msec[data-machine=betsy] .shead").count(), 0, name)  # (folded)
                page.click("#slist .msec[data-machine=betsy] .mhead")
                # a new session: the chosen machine's groups
                page.evaluate("newSession(); 0"); page.wait_for_selector("#nf-g .chip", timeout=5000)
                here = page.evaluate("[...document.querySelectorAll('#nf-g .chip')].map(e => e.textContent.trim())")
                self.assertIn("Phone local", here, name); self.assertNotIn("VexAI2", here, name)
                page.click("[data-chips=machine] .chip[data-v=betsy]")
                self.assertEqual(page.evaluate("[...document.querySelectorAll('#nf-g .chip')].map(e => e.textContent.trim())"), ["VexAI2", "Learning"], name)
            finally:
                ctx.close()

    def test_a_tablet_adds_a_machine_in_settings(self):
        """Settings → Machines on a screen not on the server's machine (an iPad or an Android tablet, at its Tailscale
        address): this server's own sharing is left to its machine, Other machines and Add are there, and a touch
        screen with a camera has Scan its code."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1180, "height": 820}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/")
                page.wait_for_function(READY, timeout=15000)
                page.evaluate("servedHere = () => false; settingsDialog('machines'); 0")
                page.wait_for_selector(".set-pane .madd [data-k='url']", timeout=5000)
                text = page.inner_text(".set-pane")
                self.assertIn("other machines", text.lower(), name)
                self.assertIn("its HTTPS and sharing are set on that machine", text, name)
                if name == "chromium":  # (a touch screen, a secure page: the camera may be asked)
                    self.assertTrue(page.is_visible(".set-pane [data-scan]"), name)
                self.assertNotIn("HTTPS for other machines", text, name)
                page.fill(".set-pane .madd [data-k='url']", "http://127.0.0.1:9/?token=T0K&name=Den")
                page.dispatch_event(".set-pane .madd [data-k='url']", "input")
                self.assertEqual(page.input_value(".set-pane .madd [data-k='name']"), "Den", name)
                self.assertFalse(page.is_disabled(".set-pane [data-addremote]"), name)
            finally:
                ctx.close()

    def test_phone_zoom_is_not_the_keyboard(self):
        """The phone's page follows the visual viewport for the keyboard (fitViewport); a pinch zoom also shrinks and
        moves it: zoomed (scale ≠ 1), the layout stays whole and no keyboard mode, else the page resized, moved and
        scrolled back each frame (the iPhone app flashed). Unzoomed, a shorter viewport is still the keyboard."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                fit = """([h, top, scale]) => {
                  Object.defineProperty(window, "visualViewport", { configurable: true, value: { height: h, offsetTop: top, scale,
                    addEventListener() {} } });
                  fitViewport();
                  return [document.documentElement.style.getPropertyValue("--vvh"), document.body.classList.contains("kb")]; }"""
                self.assertEqual(page.evaluate(fit, [380, 210, 2.2]), ["", False], name)  # zoomed in: left alone
                self.assertEqual(page.evaluate(fit, [444, 0, 1]), ["444px", True], name)  # the keyboard (400 px of it)
                self.assertEqual(page.evaluate(fit, [380, 210, 2.2]), ["", False], name)  # (and back to whole when zoomed)
            finally:
                ctx.close()

    def test_phone_settings_lists_machines_and_adds_one_by_its_code(self):
        """Settings on the phone: the other machines this server reaches (a tap: turn off / on, remove), then Add a machine:
        its code (its URL, token and name, as its Mac shows it) read by the scanner fills the URL and the name; the server
        is asked to add it (one that does not answer: its error, in the sheet)."""
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate("settingsSheet(); 0")
                page.wait_for_selector("#st-machines [data-addmach]", timeout=5000)
                page.click("#st-machines [data-addmach]")
                page.wait_for_selector("#am-url", timeout=5000)
                page.screenshot(path=f"/tmp/orbit-phone-addmach-{name}.png")
                # its code: drawn as the Mac draws it (qrcode.js), read as the scanner reads a frame (jsQR)
                code = "http://127.0.0.1:9/?token=T0K&name=Betsy%E2%80%99s+Mac"
                got = page.evaluate("""async code => {
                  const load = src => new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = no; document.head.appendChild(s); });
                  await load("/vendor/qrcode.js"); await load("/vendor/jsQR.js");
                  const q = qrcode(0, "M"); q.addData(code); q.make();
                  const n = q.getModuleCount(), k = 6, cv = document.createElement("canvas"), cx = cv.getContext("2d");
                  cv.width = cv.height = (n + 8) * k; cx.fillStyle = "#fff"; cx.fillRect(0, 0, cv.width, cv.height); cx.fillStyle = "#000";
                  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (q.isDark(r, c)) cx.fillRect((c + 4) * k, (r + 4) * k, k, k);
                  const hit = jsQR(cx.getImageData(0, 0, cv.width, cv.height).data, cv.width, cv.height);
                  return hit && hit.data; }""", code)
                self.assertEqual(got, code, name)
                page.fill("#am-url", code); page.dispatch_event("#am-url", "input")
                self.assertEqual(page.input_value("#am-name"), "Betsy\u2019s Mac", name)  # (the name its code offers)
                page.wait_for_timeout(400); page.screenshot(path=f"/tmp/orbit-phone-addmach2-{name}.png")
                page.click(".psheet [data-ok]")
                page.wait_for_function("() => { const e = document.querySelector('#am-err'); return e && e.textContent && e.textContent !== 'Reaching it…'; }", timeout=15000)
                self.assertTrue(page.text_content("#am-err"), name)  # (nothing answers there: its error)
                self.assertEqual(self.req("GET", "/api/remotes")[1]["remotes"], [], name)
            finally:
                ctx.close()

    def test_a_call_follows_a_switch_and_a_transfer(self):
        """In a call (builddoc/gpt-live.md §13): the call's state naming another session moves its bar there (the page
        stays where it is); its end with `transfer` makes the page that held it start the next call with that session at
        once, with the carry, keeping its microphone (no new tap)."""
        a, b = self.new_session("sw-alpha")["id"], self.new_session("sw-beta")["id"]
        for name, br in self.browsers.items():
            for where in ("/", "/m/"):
                ctx = br.new_context(viewport={"width": 390, "height": 844} if where == "/m/" else {"width": 1280, "height": 800}, has_touch=where == "/m/")
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}{where}")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 1", timeout=15000)
                    page.wait_for_timeout(500)  # (the event stream's hello re-syncs the call with the server: no call there)
                    page.evaluate(f"""() => {{ window.voiceResync = async () => {{}}; VOICE.call = "c1"; VOICE.sid = {json.dumps(a)}; VOICE.phase = "listening";
                      VOICE.mic = new AudioContext().createMediaStreamDestination().stream;
                      window.GOT = null; window.startCall = (sid, opts) => {{ window.GOT = [sid, opts]; VOICE.call = "c2"; }}; }}""")
                    page.evaluate(f"voiceEvent({{t: 'live', kind: 'state', call: 'c1', state: {{sid: {json.dumps(b)}, phase: 'listening'}}}}); 0")
                    self.assertEqual(page.evaluate("VOICE.sid"), b, (name, where))
                    page.evaluate(f"voiceEvent({{t: 'live', kind: 'state', call: 'c1', state: {{sid: {json.dumps(b)}, phase: 'ended', reason: 'transfer', transfer: {{sid: {json.dumps(a)}, carry: 'tok1', name: 'sw-alpha'}}}}}}); 0")
                    try:
                        page.wait_for_function("() => window.GOT", timeout=3000)
                    except Exception:
                        raise AssertionError((name, where, page.evaluate("[VOICE.phase, VOICE.call, VOICE.sid, !!VOICE.mic, VOICE.transferring]")))
                    self.assertEqual(page.evaluate("window.GOT"), [a, {"reuse": True, "carry": "tok1"}], (name, where))
                    self.assertNotEqual(page.evaluate("VOICE.phase"), "ended", (name, where))  # (no "call ended" between)
                    self.assertEqual(page.evaluate("VOICE.mic.getAudioTracks()[0].readyState"), "live", (name, where))
                finally:
                    ctx.close()

    def test_a_call_keeps_the_screen_on_from_its_tap_to_its_hang_up(self):
        """Every client (the phone, the desktop page): the Screen Wake Lock is asked for in the tap that starts a call
        (before any await), let go when the call ends (here: it fails, the microphone refused), asked again on return to
        the front; the outcome goes to page.log ("wake lock")."""
        sid = self.new_session("awake-call")["id"]
        fake = """(() => { window.WL = { asked: 0, held: 0, released: 0, refuse: false };
          Object.defineProperty(navigator, "wakeLock", { configurable: true, value: { request(kind) { WL.asked++;
            if (WL.refuse) return Promise.reject(Object.assign(new Error("needs a gesture"), { name: "NotAllowedError" }));
            WL.held++; const l = new EventTarget(); l.release = () => { WL.released++; l.dispatchEvent(new Event("release")); return Promise.resolve(); };
            return Promise.resolve(l); } } });
          navigator.mediaDevices.getUserMedia = () => new Promise((_, no) => setTimeout(() => no(Object.assign(new Error("no"), { name: "NotAllowedError" })), 300)); })()"""
        log = self.state / "page.log"
        for name, b in self.browsers.items():
            for where in ("/m/", "/"):
                ctx = b.new_context(viewport={"width": 390, "height": 844} if where == "/m/" else {"width": 1280, "height": 800}, has_touch=where == "/m/")
                page = ctx.new_page()
                try:
                    page.add_init_script(fake)
                    page.goto(f"http://127.0.0.1:{self.port}{where}")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                    asked = page.evaluate(f"(() => {{ startCall({json.dumps(sid)}); return WL.asked; }})()")  # (synchronously, in the call's tap)
                    self.assertEqual(asked, 1, (name, where))
                    page.wait_for_function("() => WL.released === 1", timeout=5000)  # (the call failed: the screen may sleep again)
                    self.assertFalse(page.evaluate("callAwake()"), (name, where))
                    page.wait_for_timeout(300)
                    lines = [json.loads(x) for x in log.read_text().splitlines() if '"wake lock"' in x] if log.exists() else []
                    self.assertTrue(any(x.get("what") == "held" for x in lines), (name, where, lines[-3:]))
                    # refused (a gesture wanted): said so, and the next tap during a call asks again
                    page.evaluate("WL.refuse = true; VOICE.starting = true; holdScreen(true); 0"); page.wait_for_timeout(200)
                    lines = [json.loads(x) for x in log.read_text().splitlines() if '"wake lock"' in x]
                    self.assertTrue(any(x.get("what") == "refused" and "NotAllowedError" in x.get("error", "") for x in lines), (name, where))
                    page.evaluate("WL.refuse = false; document.dispatchEvent(new Event('pointerdown')); 0"); page.wait_for_timeout(200)
                    self.assertEqual(page.evaluate("[WL.held, !!AWAKE.lock]"), [2, True], (name, where))
                    page.evaluate("VOICE.starting = false; syncAwake(); 0"); page.wait_for_timeout(100)
                    self.assertEqual(page.evaluate("[WL.released, !!AWAKE.lock]"), [2, False], (name, where))
                finally:
                    ctx.close()

    def test_phone_asks_in_place(self):
        """The phone asks in place as the Mac does (asides.js, shared): text selected in an answer shows Ask beside Quote;
        a tap opens the card under the paragraph; return sends it to the session; the answer shows there and the
        conversation has one folded line; a follow-up goes on; the session sheet lists the asides."""
        self.experimental(True)  # (Experimental: on for this test)
        sid = self.new_session("phone-asides")["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "Alpha beta gamma delta epsilon"})
        self.wait_card(sid, 1, ("completed",))
        select = """() => { const md = document.querySelector('#card-1 .ans > .md'); const w = document.createTreeWalker(md, NodeFilter.SHOW_TEXT);
          for (let n; (n = w.nextNode());) { const i = n.data.indexOf('gamma delta'); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 11);
            const s = getSelection(); s.removeAllRanges(); s.addRange(r); return true; } } return false; }"""
        for name, b in self.browsers.items():
            n0 = len(self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"])
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_selector("#card-1 .ans > .md", timeout=8000)
                self.assertTrue(page.evaluate(select), name)
                page.wait_for_selector(".mquote.mask.show", timeout=8000)  # (Ask, beside Quote)
                page.click(".mquote.mask")
                page.wait_for_selector("#card-1 .abox .aed .cm-content", timeout=3000)
                self.assertEqual(page.inner_text("#card-1 mark.ahl"), "gamma delta", name)
                page.click("#card-1 .abox .aed .cm-content"); page.keyboard.type("what is gamma?"); page.click("#card-1 .abox [data-asend]")
                c = self.wait_card(sid, n0 + 1, ("completed",))
                self.assertEqual((c["origin"]["kind"], c["origin"]["quote"], c["origin"]["ask"]), ("aside", "gamma delta", "what is gamma?"), name)
                page.wait_for_function("() => /About this part/.test((document.querySelector('#card-1 .abox .aans') || {}).textContent || '')", timeout=8000)
                self.assertIn("Asked about", page.inner_text(f"#card-{n0 + 1} .aline"), name)
                page.wait_for_timeout(200); page.screenshot(path=f"/tmp/orbit-phone-aside-{name}.png")
                page.click("#card-1 .abox .aed .cm-content"); page.keyboard.type("and delta?"); page.click("#card-1 .abox [data-asend]")
                self.wait_card(sid, n0 + 2, ("completed",))
                page.wait_for_function("() => document.querySelectorAll('#card-1 .abox .aitem').length === 2", timeout=8000)
                page.click("#card-1 .abox .afoldbtn")  # (folded to its head, as a file's callout)
                page.wait_for_selector("#card-1 .abox.shut", timeout=3000)
                self.assertGreaterEqual(len(page.evaluate("asidesMenuItems()[0].sub()")), 1, name)  # (the session sheet's Asides)
                page.click(f"#card-{n0 + 1} .aline")
                page.wait_for_selector("#card-1 .abox:not(.shut)", timeout=3000)
            finally:
                ctx.close()

    def test_phone_usage_has_openai(self):
        self.new_session("usage")
        code, e = self.req("POST", "/api/settings", {"live_budget": 10})
        self.assertEqual(code, 200, e)
        try:
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                    page.evaluate("loadUsage()")
                    page.wait_for_timeout(800)
                    self.assertIn("OpenAI $10.00 left", page.evaluate("usageHint().replace(/<[^>]+>/g, '')"), name)  # (the Misc row)
                    text = page.evaluate("(() => { const p = usagePage(); return p.body.textContent; })()")  # (the Usage page)
                    self.assertIn("OpenAI", text)
                    self.assertIn("$10.00 left", text)
                    self.assertIn("0 calls", text)
                finally:
                    ctx.close()
        finally:
            self.req("POST", "/api/settings", {"live_budget": 0})

    def test_phone_turns_notifications_on_and_a_tap_opens_the_session(self):
        """Misc → Notifications with the browser's push parts stubbed (no real push service): the switch asks, subscribes
        with the server's key, the server keeps it; Send a test reaches the (local, fake) push service encrypted; a
        notification's tap (sw.js's message) opens its session, and a cold start at /m/#s/<id> does too."""
        import test_push
        from orbit.services import push, webpush as wp
        fake = test_push.FakePushService()
        push.ALLOW_EXTRA = (fake.base,)
        sid = self.new_session("pushed")["id"]
        try:
            for name, b in self.browsers.items():
                sub, d = test_push.device(fake.base, name=name)
                stub = """(() => {
                  const SUB = %s, st = { sub: null, opts: null };
                  window.__push = st;
                  Object.defineProperty(navigator, "standalone", { get: () => true, configurable: true });
                  let perm = "default";
                  if (!window.Notification) window.Notification = function () {};
                  Object.defineProperty(Notification, "permission", { get: () => perm, configurable: true });
                  Notification.requestPermission = async () => (perm = "granted");
                  if (!window.PushManager) window.PushManager = function () {};
                  const fsub = { endpoint: SUB.endpoint, options: {}, toJSON: () => SUB, unsubscribe: async () => { st.sub = null; return true; } };
                  const reg = { pushManager: { getSubscription: async () => st.sub,
                    subscribe: async o => { st.opts = o; fsub.options = o; st.sub = fsub; return fsub; } } };
                  Object.defineProperty(navigator.serviceWorker, "ready", { get: () => Promise.resolve(reg), configurable: true });
                  navigator.serviceWorker.getRegistration = async () => reg;
                })()""" % json.dumps(sub)
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                ctx.add_init_script(stub)
                page = ctx.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                    page.evaluate("switchTab('misc')")
                    page.wait_for_selector("[data-open=push]")
                    page.wait_for_timeout(400)
                    self.assertIn("off", page.inner_text("[data-open=push]"), name)
                    page.click("[data-open=push]")
                    page.wait_for_selector("[data-push-toggle]")
                    page.screenshot(path=f"/tmp/orbit-push-off-{name}.png")
                    page.click("[data-push-toggle]")
                    page.wait_for_selector("[data-push-test]", timeout=8000)
                    key = self.req("GET", "/api/push")[1]["publicKey"]
                    self.assertEqual(page.evaluate("bytesB64u(__push.opts.applicationServerKey)"), key)
                    self.assertEqual(page.evaluate("__push.opts.userVisibleOnly"), True)
                    subs = self.req("GET", "/api/push")[1]["subscriptions"]
                    self.assertEqual([s["label"] for s in subs], ["browser" if name == "chromium" else page.evaluate("deviceLabel()")])
                    n = len(fake.got)
                    page.click("[data-push-test]")
                    for _ in range(80):
                        if len(fake.got) > n:
                            break
                        page.wait_for_timeout(100)
                    self.assertEqual(len(fake.got), n + 1, (name, page.evaluate("[PUSH.err, document.querySelector('#toast') && document.querySelector('#toast').textContent]")))
                    page.wait_for_function("() => /accepted/.test((document.querySelector('.plog') || {}).textContent || '')", timeout=8000)
                    msg = json.loads(wp.decrypt(fake.got[-1]["body"], d, sub["keys"]["auth"]))
                    self.assertEqual(msg["title"], "Orbit")
                    self.assertIn("accepted", page.inner_text(".plog"))
                    page.fill("#pr-text", "Call the dentist")
                    page.fill("#pr-when", "30m")
                    page.click("[data-push-remind]")
                    page.wait_for_selector(".prem", timeout=8000)
                    it = next(x for x in self.desk.scheduler.items if x["text"] == "Call the dentist")
                    self.assertEqual((it["notify"], it["spec"]["kind"]), (True, "once"))
                    page.screenshot(path=f"/tmp/orbit-push-on-{name}.png")
                    # turn off: the server forgets this device
                    page.click("[data-push-toggle]")
                    page.wait_for_function("() => !document.querySelector('[data-push-test]')", timeout=8000)
                    self.assertEqual(self.req("GET", "/api/push")[1]["subscriptions"], [])
                    self.desk.scheduler.delete(it["id"])
                    # a tap while the app runs: sw.js posts {t: "open", sid}
                    page.evaluate(f"navigator.serviceWorker.dispatchEvent(new MessageEvent('message', {{ data: {{ t: 'open', sid: {json.dumps(sid)} }} }})); 0")
                    page.wait_for_timeout(300)
                    self.assertEqual(page.evaluate("[S.current, AREA.cur, location.hash]"), [sid, "sessions", "#s/" + sid])
                    # iOS: a tap with no window (the app only comes to the front) or a held-back message: the entry sw.js wrote
                    other = self.new_session(f"other-{name}")["id"]
                    page.evaluate("loadAll()")
                    page.wait_for_function(f"() => S.sessions.has({json.dumps(other)})", timeout=8000)
                    page.evaluate(f"openSession({json.dumps(other)}); 0")
                    put = f"caches.open('orbit-push').then(c => c.put('/m/__open', new Response(JSON.stringify({{ sid: {json.dumps(sid)}, at: Date.now() }}))))"
                    page.evaluate(f"{put}.then(() => document.dispatchEvent(new Event('visibilitychange')))")
                    page.wait_for_function(f"() => S.current === {json.dumps(sid)}", timeout=8000)
                    self.assertFalse(page.evaluate("caches.open('orbit-push').then(c => c.match('/m/__open')).then(r => !!r)"))  # (taken once)
                    page.evaluate(f"openSession({json.dumps(other)}); 0")
                    page.evaluate(put)
                    cold0 = ctx.new_page()  # (a cold start at the app's own address: the entry opens it once the sessions are in)
                    cold0.goto(f"http://127.0.0.1:{self.port}/m/")
                    cold0.wait_for_function(f"() => typeof S !== 'undefined' && S.current === {json.dumps(sid)}", timeout=15000)
                    # a declarative notification's tap (iOS): /m/?session=<sid>, whatever the address was; the query is dropped
                    cold1 = ctx.new_page()
                    cold1.goto(f"http://127.0.0.1:{self.port}/m/?session={sid}&at=1#s/{other}")
                    cold1.wait_for_function(f"() => typeof S !== 'undefined' && S.current === {json.dumps(sid)}", timeout=15000)
                    self.assertEqual(cold1.evaluate("location.search"), "")
                    # a tap with the app closed: it starts at /m/#s/<sid>
                    cold = ctx.new_page()
                    cold.goto(f"http://127.0.0.1:{self.port}/m/#s/{sid}")
                    cold.wait_for_function(f"() => typeof S !== 'undefined' && S.current === {json.dumps(sid)}", timeout=15000)
                finally:
                    ctx.close()
                self.assertEqual(errors, [], name)
        finally:
            push.ALLOW_EXTRA = ()
            fake.stop()

    def test_the_service_worker_shows_and_routes_notifications(self):
        """sw.js's push and notificationclick handlers, run in a sandbox (a fake `self`): the notification it shows, a
        tap with no window (opens /m/#s/<id>), with one (focus, then {t: "open"}), and a payload naming another site."""
        b = next(iter(self.browsers.values()))
        ctx = b.new_context()
        page = ctx.new_page()
        try:
            page.goto(f"http://127.0.0.1:{self.port}/api/version")
            r = page.evaluate("""async () => {
              const src = await (await fetch('/m/sw.js')).text();
              const L = {}, shown = [], opened = [], posted = [], box = {}; let wins = [], focused = 0;
              const caches_ = { open: async name => ({ put: async (k, r) => { box[name + " " + k] = JSON.parse(await r.text()); } }), keys: async () => [] };
              const self_ = { addEventListener: (t, f) => { L[t] = f; }, registration: { showNotification: async (t, o) => { shown.push([t, o]); } },
                clients: { matchAll: async () => wins, openWindow: async u => { opened.push(u); }, claim: async () => {} }, skipWaiting: async () => {} };
              new Function('self', 'caches', 'location', src)(self_, caches_, { origin: 'https://orbit.test' });
              const run = async (type, extra) => { const ps = []; L[type]({ waitUntil: p => ps.push(p), ...extra }); await Promise.all(ps); };
              const pushed = d => run('push', { data: { json: () => d, text: () => JSON.stringify(d) } });
              await pushed({ title: 'Report ready', body: 'Q3', sid: 'abc 1', tag: 'sched:x:1', url: '/m/#s/abc%201' });
              await pushed({ title: 'Evil', sid: '//evil.example', url: 'https://evil.example/' });
              await pushed(null);
              // declarative (push.py with an HTTPS address): a browser that takes it itself (its event carries the proposed
              // notification) is left to show it; elsewhere it is shown here, the session read from navigate
              const decl = { web_push: 8030, notification: { title: 'Decl', body: 'b', navigate: 'https://orbit.test/m/?session=s%202&at=1' } };
              await run('push', { data: { json: () => decl }, notification: { title: 'Decl' } });
              const declShown = shown.length;
              await pushed(decl);
              await pushed({ web_push: 8030, notification: { title: 'Elsewhere', navigate: 'https://evil.example/m/?session=x' } });
              const tap = n => run('notificationclick', { notification: { data: n.data, close() {} } });
              await tap(shown[0][1]);
              await tap(shown[1][1]);
              wins = [{ url: 'https://orbit.test/m/#s/old', focus: async () => { focused++; }, postMessage: m => posted.push(m) }];
              const first = JSON.parse(JSON.stringify(box));
              await tap(shown[0][1]);
              return { shown, opened, posted, focused, first, declShown };
            }""")
            self.assertEqual(r["shown"][0], ["Report ready", {"body": "Q3", "tag": "sched:x:1", "data": {"sid": "abc 1", "url": "/m/#s/abc%201"}, "icon": "/m/icon-192.png"}])
            self.assertEqual(r["shown"][2][0], "Orbit")  # (an empty payload: still a notification, as iOS requires)
            self.assertEqual(r["declShown"], 3)  # (the browser shows a declarative one itself: nothing here)
            self.assertEqual((r["shown"][3][0], r["shown"][3][1]["data"]["sid"]), ("Decl", "s 2"))
            self.assertEqual((r["shown"][4][0], r["shown"][4][1]["data"]["sid"]), ("Elsewhere", ""))  # (another site's navigate: no session)
            self.assertEqual(r["opened"], ["/m/#s/abc%201", "/m/#s/%2F%2Fevil.example"])  # (this app's pages only)
            self.assertEqual((r["posted"], r["focused"]), ([{"t": "open", "sid": "abc 1"}], 1))
            self.assertEqual(r["first"]["orbit-push /m/__open"]["sid"], "//evil.example")  # (the last tap's session, for the page)
            taps = [l for l in self.req("GET", "/api/push")[1]["log"] if l["outcome"] == "tap" and l["via"] in ("open", "focus")]
            notes = {l["via"] for l in self.req("GET", "/api/push")[1]["log"] if l["outcome"] == "tap"}
            self.assertTrue({"received", "tapped"} <= notes, notes)  # (the device's own record: a push came, a tap came)
            self.assertEqual([(t["sid"], t["via"], t["windows"]) for t in taps[-3:]], [("abc 1", "open", 0), ("//evil.example", "open", 0), ("abc 1", "focus", 1)])
        finally:
            ctx.close()

    def test_schedules_are_cards_active_first(self):
        """The Schedules tab: one card per job, the active ones first; "Paused and finished" and "Archived" folded
        until opened (remembered); a card's grid says When / Wakes / Next / Runs; Task and journal unfold (the journal
        read then); the keyboard moves card to card and opens a fold."""
        sid = self.new_session("sched-cards")["id"]
        mk = lambda **b: self.req("POST", "/api/schedules", {"sid": sid, **b})[1]
        a1 = mk(when="every 2h", text="Check **CI** and summarize", name="CI digest")
        a2 = mk(when="daily 08:20", text="Morning news", name="Morning news", done_notify={"title": "早间新闻总结已完成"})
        w = mk(when="every 5m", text="new PRs", name="PR watch", check="echo hi")
        p_ = mk(when="weekdays 9am", text="paused one", name="Paused job")
        self.req("POST", f"/api/schedules/{p_['id']}/update", {"enabled": False})
        gone = mk(when="every 1h", text="old job", name="Old job")
        j = Path(self.desk.scheduler.journal(gone))
        j.write_text(j.read_text() + "\n- 2026-11-25: did the **thing**\n")
        self.req("POST", f"/api/schedules/{gone['id']}/delete")
        try:
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 1280, "height": 900})
                page = ctx.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                try:
                    page.add_init_script("try { localStorage.removeItem('orbit.schedFold'); } catch (e) {}")
                    self.open(page)
                    page.evaluate("openFile('orbit:schedules', { pinned: true }); 0")
                    page.wait_for_selector("#xbody .scard", timeout=8000)
                    page.wait_for_timeout(200)
                    page.screenshot(path=f"/tmp/orbit-sched-top-{name}.png")
                    names = page.eval_on_selector_all("#xbody .scards > .scard .snm", "els => els.map(e => e.textContent)")
                    self.assertEqual(set(names), {"CI digest", "Morning news", "PR watch"}, name)  # (the active ones; the rest folded)
                    folds = page.eval_on_selector_all("#xbody .sfold", "els => els.map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
                    self.assertEqual(folds[0], "Paused and finished 1")
                    self.assertRegex(folds[1], r"^Archived \d+$")  # (other tests' removed jobs are archived too)
                    card = page.locator(f"#xbody .scard[data-xk='{a1['id']}']")
                    grid = card.locator(".sgrid").inner_text()
                    for k in ("WHEN", "WAKES", "NEXT", "RUNS", "ID"):
                        self.assertIn(k, grid.upper())
                    self.assertIn("every 2h", grid)
                    self.assertIn("sched-cards", grid)
                    self.assertIn("早间新闻总结已完成", page.locator(f"#xbody .scard[data-xk='{a2['id']}'] .sgrid").inner_text())
                    self.assertIn("no agent", page.locator(f"#xbody .scard[data-xk='{w['id']}'] .sgrid").inner_text())
                    self.assertEqual(card.locator(".spill").inner_text(), "active")
                    # Task and journal
                    card.locator("summary").click()
                    page.wait_for_function(f"() => document.querySelector(\"#xbody .scard[data-xk='{a1['id']}'] .stask strong\")")
                    # the folds: a click opens one (remembered); the keyboard too
                    page.click("#xbody .sfold[data-fold=off]")
                    page.wait_for_selector(f"#xbody .scard[data-xk='{p_['id']}']")
                    self.assertEqual(page.locator(f"#xbody .scard[data-xk='{p_['id']}'] .spill").inner_text(), "paused")
                    self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('orbit.schedFold')).off"), False)
                    page.evaluate("XV.cur = 'fold:arch'; renderX(); document.querySelector('#xbody').focus(); 0")
                    page.keyboard.press("Enter")
                    arch = page.locator(f"#xbody .scard[data-xk='a:{gone['id']}']")
                    arch.wait_for(timeout=5000)
                    self.assertEqual(arch.locator(".spill").inner_text(), "archived")
                    self.assertIn("REMOVED", arch.locator(".sgrid").inner_text().upper())
                    arch.locator("summary").click()
                    page.wait_for_function(f"() => /did the/.test((document.querySelector(\"#xbody .scard[data-xk='a:{gone['id']}'] .stask\") || {{}}).textContent || '')", timeout=5000)
                    page.wait_for_timeout(200)
                    page.screenshot(path=f"/tmp/orbit-sched-cards-{name}.png", full_page=False)
                    # ↓ from the first card goes to the next
                    page.evaluate(f"XV.cur = {json.dumps(a1['id'])}; renderX(); document.querySelector('#xbody').focus(); 0")
                    first = page.evaluate("XV.rows.map(r => r.k)")
                    page.keyboard.press("ArrowDown")
                    self.assertEqual(page.evaluate("XV.cur"), first[first.index(a1["id"]) + 1], (first, a1["id"], page.evaluate("document.activeElement.id || document.activeElement.className")))
                finally:
                    ctx.close()
                self.assertEqual(errors, [], name)
        finally:
            for it in list(self.desk.scheduler.items):
                self.desk.scheduler.delete(it["id"])

    def test_phone_schedules_are_cards_active_first(self):
        """The phone's Misc → Schedules, as the desktop's: active cards first, "Paused and finished" and "Archived"
        folded until opened; a card's grid; Task and journal unfold (the journal read then)."""
        sid = self.new_session("phone-sched")["id"]
        mk = lambda **b: self.req("POST", "/api/schedules", {"sid": sid, **b})[1]
        a1 = mk(when="daily 08:20", text="Morning **news**", name="Morning news", done_notify={"title": "早间新闻总结已完成"})
        a2 = mk(when="every 2h", text="CI", name="CI digest")
        p_ = mk(when="weekdays 9am", text="paused", name="Paused job")
        self.req("POST", f"/api/schedules/{p_['id']}/update", {"enabled": False})
        gone = mk(when="every 1h", text="old", name="Old job")
        j = Path(self.desk.scheduler.journal(gone))
        j.write_text(j.read_text() + "\n- did the **thing**\n")
        self.req("POST", f"/api/schedules/{gone['id']}/delete")
        try:
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                # (Playwright's WebKit freezes the page on a real pushManager.getSubscription: no Web Push here)
                ctx.add_init_script("try { localStorage.removeItem('orbit.schedFold'); } catch (e) {} try { delete window.PushManager; } catch (e) {}")
                page = ctx.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                    page.evaluate("switchTab('misc')")
                    page.wait_for_selector("[data-open=schedules]")
                    page.wait_for_timeout(500)
                    page.click("[data-open=schedules]")
                    page.wait_for_selector(".scard")
                    page.wait_for_timeout(300)
                    page.screenshot(path=f"/tmp/orbit-msched-top-{name}.png")
                    names = page.eval_on_selector_all(".view .scards:first-of-type > .scard .snm, .scards > .scard .snm", "els => [...new Set(els.map(e => e.textContent))]")
                    self.assertEqual(names[:2], ["Morning news", "CI digest"] if a1["next"] < a2["next"] else ["CI digest", "Morning news"], name)
                    self.assertNotIn("Paused job", names)
                    self.assertNotIn("Old job", names)
                    card = page.locator(f".scard[data-sch='{a1['id']}']")
                    grid = card.locator(".sgrid").inner_text().upper()
                    for k in ("WHEN", "WAKES", "NEXT", "RUNS", "PHONE"):
                        self.assertIn(k, grid)
                    card.locator("summary").click()
                    page.wait_for_function(f"() => document.querySelector(\".scard[data-sch='{a1['id']}'] .stask strong\")")
                    page.click("[data-fold=off]")
                    page.wait_for_selector(f".scard[data-sch='{p_['id']}']")
                    page.click("[data-fold=arch]")
                    arch = page.locator(f".scard[data-sch='a:{gone['id']}']")
                    arch.wait_for()
                    self.assertEqual(arch.locator(".spill").inner_text(), "archived")
                    arch.locator("summary").click()
                    page.wait_for_function(f"() => /did the/.test((document.querySelector(\".scard[data-sch='a:{gone['id']}'] .stask\") || {{}}).textContent || '')", timeout=5000)
                    arch.scroll_into_view_if_needed()
                    page.wait_for_timeout(200)
                    page.screenshot(path=f"/tmp/orbit-msched-folds-{name}.png")
                finally:
                    ctx.close()
                self.assertEqual(errors, [], name)
        finally:
            for it in list(self.desk.scheduler.items):
                self.desk.scheduler.delete(it["id"])

    def test_phone_side_shows_a_website_without_the_token(self):
        sid = self.new_session("phone side")["id"]
        site = f"http://localhost:{self.port}/api/version"  # (another origin than the page's 127.0.0.1)
        self.req("POST", f"/api/sessions/{sid}/side", {"op": "open", "spec": {"kind": "web", "url": site, "title": "Site"}})
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/?token=t0k3n")
                page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)})")
                page.wait_for_timeout(600)
                page.click("#cseg [data-v=side]")
                page.wait_for_timeout(1200)
                fr = page.locator("#sideview iframe.sframe")
                self.assertEqual(fr.get_attribute("src"), site, name)  # (no ?token= to another site)
                self.assertIn("allow-same-origin", fr.get_attribute("sandbox"))
                self.assertEqual(fr.get_attribute("referrerpolicy"), "no-referrer")
                self.assertIn(f"localhost:{self.port}", page.inner_text("#sideview .sweb"))
                self.assertEqual(page.evaluate("withToken('https://example.com/x')"), "https://example.com/x")
                self.assertIn("token=t0k3n", page.evaluate("withToken('/show/abc')"))  # (this server's own: as before)
            finally:
                ctx.close()

    def test_phone_subgroup_opens_in_place(self):
        """A subgroup in the phone's list opens in place, as a group's head folds: a tap on its row shows its sessions
        and its own subgroups a step in (again: shut); a tap on its name opens its page."""
        top = self.group("Research")
        code, sub = self.req("POST", "/api/groups", {"name": "Paper", "parent": top}); self.assertEqual(code, 200, sub)
        code, deep = self.req("POST", "/api/groups", {"name": "Drafts", "parent": sub["id"]}); self.assertEqual(code, 200, deep)
        self.session_in(top, "survey"); inner = self.session_in(sub["id"], "the paper"); self.session_in(deep["id"], "draft one")
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function(f"() => document.querySelector('#slist [data-sub={json.dumps(sub['id'])}]')", timeout=15000)
                row = page.locator(f"#slist [data-sub='{sub['id']}']")
                self.assertEqual(row.get_attribute("aria-expanded"), "false", name)
                self.assertEqual(page.locator(f"#slist [data-open='{inner}']").count(), 0, name)
                row.locator(".chv").click()
                page.wait_for_selector(f"#slist .subrows [data-open='{inner}']", timeout=3000)
                self.assertEqual(page.locator(f"#slist [data-sub='{sub['id']}']").get_attribute("aria-expanded"), "true", name)
                self.assertEqual(page.locator(f"#slist .subrows [data-sub='{deep['id']}']").count(), 1, name)  # (its own subgroup, shut)
                page.locator(f"#slist [data-sub='{sub['id']}'] .chv").click()
                page.wait_for_function(f"() => !document.querySelector('#slist [data-open={json.dumps(inner)}]')", timeout=3000)
                page.locator(f"#slist [data-sub='{sub['id']}'] [data-gmenu]").click()  # (a subgroup's ⋯: its menu)
                page.locator(".asheet .arow", has_text="New session here").click(); page.wait_for_selector("#nf-cwd")
                self.assertEqual(page.evaluate("chipsValue(document.querySelector('.psheet').parentNode, 'group')"), sub["id"], name)
                page.evaluate("closeSheets(); 0"); page.wait_for_timeout(300)
                page.locator(f"#slist [data-sub='{sub['id']}'] .nm").click()
                page.wait_for_function("() => GROUP_PAGES.size > 0", timeout=3000)
            finally:
                ctx.close()

    def test_phone_call_view_floats_over_the_conversation(self):
        """In a call the phone's call view floats over the conversation: it scrolls on under the orb (a touch there is
        the conversation's), its end stops at the orb's foot, the state and the buttons stay on the page's colour and
        answer. Without the call: the input in its place, the conversation above it."""
        sid = self.new_session("floating call")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0"); page.wait_for_timeout(400)
                page.evaluate("""document.querySelector('#cards').insertAdjacentHTML('beforeend',
                  Array.from({length: 40}, (_, i) => `<p class="filler">Line ${i}: the agent's answer goes on, long enough to fill the screen.</p>`).join('')); 0""")
                box = lambda sel: page.evaluate(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.top, r.bottom]; }})()")
                conv0 = box("#conv")
                page.evaluate("VOICE.phase = 'listening'; VOICE.sid = S.current; renderVoice(); 0"); page.wait_for_timeout(400)
                conv, foot, orb, end = box("#conv"), box("#foot"), box("#callview .vorb"), box("#vcend")
                self.assertGreater(conv[1], orb[1] + 100, name)  # (it goes on under the call view)
                self.assertAlmostEqual(conv[1], foot[1], delta=2, msg=name)
                mid = page.evaluate(f"(() => {{ const el = document.elementFromPoint(30, {(orb[0] + orb[1]) / 2}); return !!el.closest('#conv'); }})()")
                self.assertTrue(mid, name)  # (beside the orb: the conversation's)
                page.evaluate("conv.scrollTop = conv.scrollHeight; 0"); page.wait_for_timeout(200)
                last = box("#cards .filler:last-child")
                self.assertLessEqual(last[1], orb[1] + 4, name)
                self.assertGreater(last[1], orb[0], name)  # (the end beside the orb, not above all of it)
                hit = page.evaluate(f"(() => {{ const r = document.querySelector('#vcend').getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('#vcend') !== null; }})()")
                self.assertTrue(hit, name)
                # The running-agents bar: in the call's solid part (under the orb, above the state), on the page's
                # colour and answering a tap; it floated over the conversation's text before.
                page.evaluate("""(() => { const ab = document.querySelector('#agentbar');
                  ab.innerHTML = '<button class="agrow"><span class="agtype">general-purpose</span><span class="agtask">Bash sleep 560</span></button>';
                  ab.hidden = false; })(); 0"""); page.wait_for_timeout(300)
                ab, st = box("#agentbar"), box("#callview .vcst")
                self.assertGreaterEqual(ab[0], box("#callview .vorb")[1] - 1, name)
                self.assertLessEqual(ab[1], st[0] + 1, name)
                hit = page.evaluate("(() => { const r = document.querySelector('#agentbar .agrow').getBoundingClientRect(); return !!document.elementFromPoint(r.left + 20, r.top + r.height / 2).closest('#agentbar'); })()")
                self.assertTrue(hit, name)
                if name == "webkit":
                    page.screenshot(path="/tmp/orbit-call-float.png")
                page.evaluate("VOICE.phase = 'idle'; renderVoice(); 0"); page.wait_for_timeout(300)
                self.assertTrue(page.evaluate("document.querySelector('#agentbar').nextElementSibling.id === 'callbar'"), name)  # (back in its place)
                page.evaluate("document.querySelector('#agentbar').hidden = true; 0"); page.wait_for_timeout(200)
                self.assertAlmostEqual(box("#conv")[1], conv0[1], delta=2, msg=name)
            finally:
                ctx.close()

    def test_linked_folder_tabs_are_scoped_to_each_directory(self):
        """A linked directory behaves like a subgroup, including remote paths, reload and empty folders."""
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        for d in ("mentor", "subjects/math", "empty"):
            os.makedirs(f"{root}/{d}")
        gid = self.group("Folder tab scope")
        self.assertEqual(self.req("POST", f"/api/groups/{gid}/link", {"root": root})[0], 200)
        made = {}
        for title, path in (("root", root), ("mentor", root + "/mentor"), ("math", root + "/subjects/math")):
            code, item = self.req("POST", "/api/sessions", {"group": gid, "cwd": path, "name": title})
            self.assertEqual(code, 200, item)
            made[title] = item["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate("S.left.shown = true; S.left.byFolder = false; applyLeft(); setPanelTab('sessions'); 0")
            page.wait_for_function(f"() => PROWS.some(r => r.k === 'g:lf:{gid}:empty')")
            for title in ("mentor", "math", "root"):
                page.evaluate(f"switchTo({json.dumps(made[title])}); 0")
                self.assertEqual(page.locator("#tabs .tab[data-sid]").count(), 1, name)
                self.assertEqual(page.locator("#tabs .tab[data-sid]").get_attribute("data-sid"), made[title], name)
            page.locator(f".prow[data-k='g:{gid}']").click()
            self.assertEqual(page.evaluate("tabIds()"), [made["root"]], name)
            page.locator(f".prow[data-k='g:lf:{gid}:mentor'] .nm").click()
            self.assertEqual(page.evaluate("tabIds()"), [made["mentor"]], name)
            self.assertIn("mentor", page.inner_text("#grouppill"), name)
            page.reload(); page.wait_for_function(READY)
            self.assertEqual(page.evaluate("tabIds()"), [made["mentor"]], name)
            page.evaluate("openHome(); 0")  # Start this window's history after reload.
            page.evaluate(f"switchTo({json.dumps(made['math'])}); 0")
            page.evaluate("histGo(-1); 0")
            self.assertEqual(page.evaluate("tabIds()"), [made["mentor"]], name)
            page.locator(f".prow[data-k='g:{gid}']").click()
            self.assertEqual(page.locator("#xbody [data-hfolder]").count(), 3, name)
            page.locator(f"#xbody [data-hfolder='{root}/empty']").click()
            self.assertEqual(page.evaluate("tabIds()"), [], name)
            self.assertEqual(page.evaluate("S.current"), None, name)
            # Refreshing server data retains the selected empty directory.
            page.evaluate("setSessions([...S.sessions.values()], S.groups); 0")
            self.assertEqual(page.evaluate("tabIds()"), [], name)
            # The same helper accepts the server's remote path representation.
            self.assertTrue(page.evaluate("""() => {
              const id = 'remote-folder-test', root = '/@remote/Users/example/project';
              S.groups.push({id, link: {root}});
              S.sessions.set('remote-test', {id: 'remote-test', group: id, cwd: root + '/child'});
              selectGroupFolder(id, root + '/child');
              return tabIds(id).join() === 'remote-test';
            }"""), name)

    def test_empty_folder_never_inherits_parent_statistics(self):
        import tempfile
        root = Path(tempfile.mkdtemp()).resolve()
        (root / "busy").mkdir()
        (root / "empty").mkdir()
        gid = self.group("Scoped statistics")
        self.req("POST", f"/api/groups/{gid}/link", {"root": str(root)})
        code, item = self.req("POST", "/api/sessions", {"group": gid, "cwd": str(root / "busy"), "name": "Busy child"})
        sid = item["id"]
        self.req("POST", f"/api/sessions/{sid}/send", {"text": "one request in the busy folder"})
        self.assertTrue(self.wait_card(sid, 1, ("completed",)))
        for name, page in self.each():
            self.open(page)
            for old_server in (False, True):
                if old_server:
                    _, parent = self.req("GET", f"/api/groups/{gid}/stats")
                    parent.pop("folder", None)
                    page.route(f"**/api/groups/{gid}/stats?*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(parent)))
                page.evaluate(f"HS.data.clear(); openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root / 'busy'))}}}); 0")
                page.wait_for_function("() => document.querySelector('.kpis .kv')?.textContent === '1'")
                page.evaluate(f"openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root / 'empty'))}}}); 0")
                page.wait_for_function("() => document.querySelector('.kpis .kv')?.textContent === '0'")
                self.assertEqual(page.evaluate("HS.data.get(homeScopeKey()).d.records.length"), 0, name)
                self.assertEqual(page.evaluate("HS.data.get(homeScopeKey()).d.edges.length"), 0, name)
                self.assertEqual(page.locator("svg.heat rect.hc:not(.s0)").count(), 0, name)

    def test_folder_homepage_content_and_layout_are_independent(self):
        import tempfile
        root = Path(tempfile.mkdtemp()).resolve()
        (root / "mentor/sub").mkdir(parents=True)
        (root / "other").mkdir()
        gid = self.group("Independent homes")
        self.req("POST", f"/api/groups/{gid}/link", {"root": str(root)})
        made = {}
        for title, folder in (("Parent session", ""), ("Mentor session", "mentor"), ("Other session", "other")):
            code, item = self.req("POST", "/api/sessions", {"group": gid, "cwd": str(root / folder), "name": title})
            self.assertEqual(code, 200, item)
            made[title] = item["id"]
        for name, page in self.each():
            self.req("POST", f"/api/groups/{gid}/home", {"folder": "mentor", "widgets": None})
            self.open(page)
            page.evaluate(f"openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root / 'mentor'))}}}); 0")
            self.assertEqual(page.inner_text("#xbody .htitle h1"), "mentor", name)
            self.assertEqual(page.locator("#xbody [data-hopen]").first.get_attribute("data-hopen"), made["Mentor session"], name)
            self.assertIn("Independent homes", page.inner_text("#xbody .hcrumbs"), name)
            page.wait_for_function("() => document.querySelectorAll('#xbody [data-hfolder]').length === 2", timeout=8000)
            page.evaluate("async () => { await saveHome(S.group, [{id: 'sessions', kind: 'sessions', span: 6, title: 'Mentor workspace'}]); }")
            page.wait_for_function("() => document.querySelector('#xbody .hw .t')?.textContent === 'Mentor workspace'")
            page.evaluate(f"openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root))}}}); 0")
            self.assertNotIn("Mentor workspace", page.inner_text("#xbody"), name)
            page.evaluate(f"openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root / 'other'))}}}); 0")
            self.assertEqual(page.inner_text("#xbody .htitle h1"), "other", name)
            self.assertNotIn("Mentor workspace", page.inner_text("#xbody"), name)
            page.evaluate(f"openHome({json.dumps(gid)}, {{folder: {json.dumps(str(root / 'mentor'))}}}); 0")
            page.reload(); page.wait_for_function(READY)
            self.assertEqual(page.inner_text("#xbody .htitle h1"), "mentor", name)
            page.wait_for_function("() => document.querySelector('#xbody .hw .t')?.textContent === 'Mentor workspace'")
            (root / "mentor/.orbit").mkdir(exist_ok=True)
            (root / "mentor/.orbit/home.html").write_text("<title>Mentor dashboard</title><h1>Mentor custom page</h1>")
            page.evaluate("async () => { await gpageCheck(S.group); }")
            page.wait_for_selector("#xbody iframe.gpage")
            self.assertIn("folder=mentor", page.locator("#xbody iframe.gpage").get_attribute("src"), name)
            page.frame_locator("#xbody iframe.gpage").get_by_text("Mentor custom page").wait_for()
            (root / "mentor/.orbit/home.html").unlink()

    def test_a_group_linked_to_a_folder_shows_its_folders(self):
        """A group linked to a folder: its sessions in their folders, a tree of the folder's folders (those they work
        in, the folder's top ones), each folding; its menu says what it follows and makes a folder, not a subgroup.
        The phone draws the same tree."""
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        for d in ("api/v2", "web", "docs", ".agents"):
            os.makedirs(f"{root}/{d}")
        gid = self.group("Linked project")
        code, r = self.req("POST", f"/api/groups/{gid}/link", {"root": root}); self.assertEqual(code, 200, r)
        made = {}
        for name, cwd in (("at the top", root), ("in api", f"{root}/api"), ("in v2", f"{root}/api/v2")):
            code, x = self.req("POST", "/api/sessions", {"cwd": cwd, "group": gid, "name": name}); self.assertEqual(code, 200, x)
            made[name] = x["id"]
        try:
            for name, page in self.each():
                self.open(page)
                page.evaluate("S.left.shown = true; S.left.byFolder = false; applyLeft(); setPanelTab('sessions'); 0")
                page.wait_for_function(f"() => PROWS.some(r => r.k === 'g:lf:{gid}:docs')", timeout=8000)  # (a top folder, no session in it)
                rows = page.evaluate(f"""PROWS.filter(r => r.gid === {json.dumps(gid)} && (r.kind === 'session' || r.kind === 'lfolder'))
                  .map(r => r.kind === 'lfolder' ? 'dir ' + r.rel + ' ' + r.depth : 'ses ' + S.sessions.get(r.sid).name + ' ' + r.depth)""")
                self.assertEqual(rows, ["ses at the top 0", "dir api 1", "ses in api 1", "dir api/v2 2", "ses in v2 2", "dir docs 1", "dir web 1"], name)
                self.assertTrue(page.locator(f".prow[data-k='g:{gid}'] .lnk").count(), name)
                page.locator(f".prow[data-k='g:lf:{gid}:api'] .fold").click()  # (the chevron folds it)
                page.wait_for_function(f"() => !PROWS.some(r => r.k === 'g:lf:{gid}:api/v2')", timeout=3000)
                page.locator(f".prow[data-k='g:lf:{gid}:api'] .fold").click()
                page.locator(f".prow[data-k='g:{gid}']").click(button="right")
                page.wait_for_selector(".menu .row"); labels = page.locator(".menu .row").all_inner_texts()
                self.assertTrue(any("Settings" in x for x in labels) and any("New folder" in x for x in labels), (name, labels))
                self.assertFalse(any("New subgroup" in x for x in labels), name)
                self.assertFalse(page.evaluate(f"PROWS.some(r => r.k === 'g:lf:{gid}:.agents')"), name)  # (a dot folder: hidden)
                page.keyboard.press("Escape")
                # Settings…: linked, its folder; unticked and saved: an ordinary group; ticked again: linked
                page.evaluate(f"groupSettings({json.dumps(gid)}); 0"); page.wait_for_selector(".dialog .field.check")
                self.assertTrue(page.locator(".dialog .field.check input").is_checked(), name)
                self.assertTrue(page.locator(".dialog .field").nth(2).locator("input").input_value().endswith(os.path.basename(root)), name)
                page.locator(".dialog .field.check input").uncheck(); page.locator(".dialog [data-ok]").click()
                page.wait_for_function(f"() => !groupOf({json.dumps(gid)}).link", timeout=5000)
                page.evaluate(f"groupSettings({json.dumps(gid)}); 0"); page.wait_for_selector(".dialog .field.check")
                page.locator(".dialog .field.check input").check(); page.locator(".dialog .field").nth(2).locator("input").fill(root)
                page.evaluate("document.querySelector('.dialog [data-ok]').click(); 0")  # (the folder's completions open over it)
                page.wait_for_function(f"() => (groupOf({json.dumps(gid)}).link || {{}}).root === {json.dumps(root)}", timeout=5000)
            # Files: the linked folder a root in "This group" (its sessions' folders in it, not roots of their own)
            for name, page in self.each():
                self.open(page)
                page.evaluate(f"switchGroup({json.dumps(gid)}, {{ quiet: true }}); S.left.shown = true; applyLeft(); setPanelTab('files'); 0")
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps('r:' + root)})", timeout=8000)
                roots = page.evaluate("PROWS.filter(r => r.kind === 'root' && !r.place).map(r => r.root)")
                self.assertIn(root, roots, name)
                self.assertFalse([r for r in roots if r.startswith(root + "/")], name)
                self.assertTrue(page.locator(f".prow[data-k='r:{root}'] .lnk").count(), name)
            # New group → Link to a folder: the folder field shows once ticked; the group is made linked
            for name, page in self.each():
                self.open(page)
                page.evaluate("newGroup(); 0"); page.wait_for_selector(".dialog .field.check")
                self.assertFalse(page.locator(".dialog .field").nth(2).is_visible(), name)
                page.locator(".dialog .field input").first.fill(f"Made linked {name}")
                page.locator(".dialog .field.check input").check()
                folder = page.locator(".dialog .field").nth(2).locator("input")
                self.assertTrue(folder.is_visible(), name)
                folder.fill(f"{root}/made-{name}"); page.locator(".dialog [data-ok]").click()
                page.wait_for_function(f"() => S.groups.some(g => g.name === {json.dumps(f'Made linked {name}')} && g.link && g.link.root === {json.dumps(f'{root}/made-{name}')})", timeout=5000)
                self.assertTrue(os.path.isdir(f"{root}/made-{name}"), name)
                made_id = page.evaluate(f"S.groups.find(g => g.name === {json.dumps(f'Made linked {name}')}).id")
                self.req("POST", f"/api/groups/{made_id}/delete")
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function(f"() => document.querySelector('#slist [data-lf={json.dumps(gid + ':api/v2')}]')", timeout=15000)
                    self.assertEqual(page.locator(f"#slist [data-lf='{gid}:api'] + .subrows [data-open='{made['in v2']}']").count(), 1, name)
                    page.locator(f"#slist [data-lf='{gid}:api']").click()
                    page.wait_for_function(f"() => !document.querySelector('#slist [data-open={json.dumps(made['in v2'])}]')", timeout=3000)
                    self.assertEqual(page.locator(f"#slist [data-open='{made['at the top']}']").count(), 1, name)
                    # its ⋯: New session here, in its folder and in it; a folder's ⋯: in that folder
                    page.locator(f"#slist [data-gmenu='{gid}']").click()
                    page.locator(".asheet .arow", has_text="New session here").click()
                    page.wait_for_selector("#nf-cwd")
                    self.assertEqual(page.locator("#nf-cwd").input_value(), root.replace(os.path.expanduser("~"), "~"), name)
                    self.assertEqual(page.evaluate("chipsValue(document.querySelector('.psheet').parentNode, 'group')"), gid, name)
                    page.evaluate("closeSheets(); 0"); page.wait_for_timeout(300)
                    page.locator(f"#slist [data-lfmenu='{gid}:api']").click()
                    page.locator(".asheet .arow", has_text="New session here").click()
                    page.wait_for_selector("#nf-cwd")
                    self.assertEqual(page.locator("#nf-cwd").input_value(), (root + "/api").replace(os.path.expanduser("~"), "~"), name)
                    page.evaluate("closeSheets(); 0")
                finally:
                    page.evaluate("localStorage.clear()"); ctx.close()
        finally:
            for sid in made.values():
                self.req("POST", f"/api/sessions/{sid}/close")

    def test_a_folder_field_browses_folders_on_any_machine(self):
        """A folder field's button on another machine's folder (or a page elsewhere): Orbit's own browser under the field,
        a folder at a time from that machine's server: Up, a click goes in, dot folders hidden unless asked, Choose
        writes it in the field."""
        import tempfile
        base = os.path.realpath(tempfile.mkdtemp())
        for d in ("proj/src", "proj/docs", "proj/.cache", "other"):
            os.makedirs(f"{base}/{d}")
        for name, page in self.each():
            self.open(page)
            page.evaluate("dialog({ title: 'Pick', fields: [{ key: 'cwd', label: 'Folder', value: '', pick: true }] }); 0")
            page.wait_for_selector(".dialog .field.pick")
            page.evaluate(f"(() => {{ const w = document.querySelector('.dialog .field.pick'); const i = w.querySelector('input'); i.value = {json.dumps(base + '/proj')}; folderBrowser(w, i, ''); }})(); 0")
            page.wait_for_selector(".dialog .fbrowse .fbrow")
            self.assertEqual(page.locator(".fbrowse .fbrow").all_inner_texts(), ["docs", "src"], name)  # (.cache hidden)
            page.locator(".fbrowse .fbdots input").check(); page.wait_for_function("() => document.querySelectorAll('.fbrowse .fbrow').length === 3", timeout=3000)
            page.locator(".fbrowse .fbup").click(); page.wait_for_function("() => [...document.querySelectorAll('.fbrowse .fbrow')].some(r => r.textContent === 'other')", timeout=3000)
            page.locator(".fbrowse .fbrow", has_text="proj").click(); page.wait_for_function("() => [...document.querySelectorAll('.fbrowse .fbrow')].some(r => r.textContent === 'src')", timeout=3000)
            page.locator(".fbrowse .fbrow", has_text="src").click(); page.wait_for_selector(".fbrowse .fbmsg")  # (no folders in it)
            page.locator(".fbrowse .fbok").click()
            self.assertEqual(page.locator(".dialog .field.pick input").input_value(), f"{base}/proj/src".replace(os.path.expanduser("~"), "~"), name)
            self.assertEqual(page.locator(".fbrowse").count(), 0, name)
            page.keyboard.press("Escape")

    def test_the_trees_light_the_file_in_front(self):
        """The Files and Notes trees light the file in front: the one a click opened beside, the main pane's."""
        d = Path(self.work) / "lit"; d.mkdir(exist_ok=True)
        for f in ("a.txt", "b.txt"):
            (d / f).write_text(f)
        code, s1 = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "lit"}); self.assertEqual(code, 200, s1)
        lit = lambda page: page.evaluate("[...plist.querySelectorAll('.prow.cur .nm')].map(e => e.textContent)")
        try:
            for name, page in self.each():
                self.open(page)
                page.evaluate(f"switchTo({json.dumps(s1['id'])}); closeAllSides(); S.left.shown = true; applyLeft(); setPanelTab('files'); 0")
                row = lambda f: page.locator(f".prow[data-k='f:{d}|{f}']")
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps(f'f:{d}|a.txt')})", timeout=8000)
                row("a.txt").click()  # (beside)
                page.wait_for_function(f"() => S.side && S.side.path === {json.dumps(str(d / 'a.txt'))}", timeout=5000)
                page.wait_for_function("() => [...plist.querySelectorAll('.prow.cur .nm')].some(e => e.textContent === 'a.txt')", timeout=3000)
                page.evaluate(f"openFile({json.dumps(str(d / 'b.txt'))}, {{ pinned: true }}); 0")
                page.wait_for_function("() => [...plist.querySelectorAll('.prow.cur .nm')].some(e => e.textContent === 'b.txt')", timeout=3000)
                self.assertEqual(lit(page), ["b.txt"], name)  # (each main tab its own side: a.txt's is not in front now)
                # Notes: the same
                page.evaluate("closeAllSides(); setPanelTab('notes'); 0")
                page.wait_for_function("() => !!S.vault", timeout=8000)
                note = Path(page.evaluate("S.vault")) / f"lit-{name}.md"; note.write_text("# lit\n")
                self.addCleanup(lambda n=note: n.unlink(missing_ok=True))
                page.evaluate("refreshTree(S.vault, true); 0")
                k = f"f:lit-{name}.md"
                page.wait_for_function(f"() => PROWS.some(r => r.k === {json.dumps(k)})", timeout=8000)
                page.locator(f".prow[data-k='{k}']").click()
                page.wait_for_function(f"() => document.querySelector('.prow[data-k={json.dumps(k)}]').classList.contains('cur')", timeout=5000)
                page.evaluate("closeAllSides(); 0")
        finally:
            self.req("POST", f"/api/sessions/{s1['id']}/close")

    def test_new_session_like_this(self):
        """New session like this (a session's menu, the phone's and the Mac's): the New session sheet starts from its
        machine, folder, agent, model, effort, mode and group, a new conversation."""
        gid = self.group("Like group")
        d = Path(self.work) / "like-here"; d.mkdir(exist_ok=True)
        hs = self.req("GET", "/api/harnesses")[1]["harnesses"]
        model = next(h for h in hs if h["id"] == "claude")["models"][-1]["value"]
        code, s1 = self.req("POST", "/api/sessions", {"cwd": str(d), "name": "the original", "group": gid, "mode": "plan", "model": model}); self.assertEqual(code, 200, s1)
        try:
            for name, b in self.browsers.items():
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function(f"() => S.sessions && S.sessions.has({json.dumps(s1['id'])})", timeout=15000)
                    page.evaluate(f"sessionMenu({json.dumps(s1['id'])}); 0")
                    page.locator(".asheet .arow", has_text="New session like this").click(); page.wait_for_selector("#nf-cwd")
                    w = "document.querySelector('.psheet').parentNode"
                    self.assertEqual(page.locator("#nf-cwd").input_value(), str(d).replace(os.path.expanduser("~"), "~"), name)
                    self.assertEqual(page.evaluate(f"[chipsValue({w}, 'group'), chipsValue({w}, 'mode'), document.querySelector('#nf-model').value]"), [gid, "plan", model], name)
                    self.assertIn("like", page.locator(".psheet .ptitle").inner_text(), name)
                finally:
                    ctx.close()
            for name, page in self.each():
                self.open(page)
                page.evaluate(f"newSession(undefined, {{ like: {json.dumps(s1['id'])} }}); 0"); page.wait_for_selector(".dialog .field")
                self.assertEqual(page.locator(".dialog .field.pick input").input_value(), str(d).replace(os.path.expanduser("~"), "~"), name)
                self.assertIn("like", page.locator(".dialog .title").inner_text(), name)
                page.keyboard.press("Escape")
        finally:
            self.req("POST", f"/api/sessions/{s1['id']}/close")

    def test_a_file_named_in_an_answer_opens(self):
        """A file an answer names in code opens beside the conversation: found in the session's repo, or named in full
        elsewhere in the conversation (`~/…/x.json` earlier, `x.json` later); a name found nowhere says so and is a link
        no more. (Every such link said "No file undefined" once attach.js had a fileRef of its own.)"""
        s = self.new_session("file refs")
        sid, cwd = s["id"], s["cwd"]
        Path(cwd, "a.py").write_text("print(1)\n")
        far = Path(self.state, "elsewhere", "agents-x.json"); far.parent.mkdir(exist_ok=True); far.write_text("{}\n")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"""() => {{ const cs = S.cards.get({json.dumps(sid)}) || []; S.cards.set({json.dumps(sid)}, cs);
              cs.push({{ id: 998, text: 'where?', answer: 'It lives in `{far}`.', steps: [], state: 'completed' }});
              const d = document.createElement('div'); d.className = 'card'; d.id = 'card-999';
              d.innerHTML = '<div class="ans md">' + renderMd('See `a.py`, `agents-x.json` and `zz-nowhere.json`.') + '</div>';
              document.querySelector('#cards').appendChild(d); }}""")
            page.locator("#card-999 code", has_text="a.py").click()
            page.wait_for_function("() => (sideEntry() || {list: []}).list.some(x => x.path && x.path.endsWith('/a.py'))", timeout=5000)
            page.locator("#card-999 code", has_text="agents-x.json").click()
            page.wait_for_function(f"() => (sideEntry() || {{list: []}}).list.some(x => x.path === {json.dumps(str(far.resolve()))} || x.path === {json.dumps(str(far))})", timeout=5000)
            nowhere = page.locator("#card-999 code", has_text="zz-nowhere.json")
            self.assertIn("fref", nowhere.get_attribute("class"), name)
            nowhere.click()
            page.wait_for_function("() => !document.querySelector('#card-999 code.fref[data-fref=\"zz-nowhere.json\"]')", timeout=5000)
            self.assertIn("No file zz-nowhere.json", page.inner_text("#toast"), name)
            self.assertNotIn("undefined", page.inner_text("#toast"), name)
            page.evaluate("document.querySelector('#card-999').remove(); while (sideEntry() && sideEntry().list.length) closeSide(sideEntry().i); 0")

    def test_a_turn_a_steer_ended_continues_under_its_request(self):
        """A request whose turn a mid-turn message ended with no reply, the agent going on in a turn of its own (N, then
        N.501): that turn shows as its continuation ("↳ Continues #N", close under it) and the request says "Continued
        below", not "Ended without a reply"; a turn of its own after a request that did answer stays "On its own".
        The phone the same."""
        sid = self.new_session("continued")["id"]
        cards = [{"id": 5, "sid": sid, "text": "check the disks", "state": "completed", "answer": "", "steps": [], "steers": [{"text": "and who reads", "time": 1}], "time": 100, "rev": 1},
                 {"id": 5.501, "sid": sid, "kind": "auto", "text": "On its own", "state": "completed", "answer": "The SSD does the reading.", "steps": [], "time": 101, "rev": 1},
                 {"id": 6, "sid": sid, "text": "thanks", "state": "completed", "answer": "ok", "steps": [], "time": 200, "rev": 1},
                 {"id": 6.501, "sid": sid, "kind": "auto", "text": "On its own", "state": "completed", "answer": "A job ended.", "steps": [], "time": 201, "rev": 1}]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(300)
            page.evaluate(f"for (const c of {json.dumps(cards)}) upsertCard(c); 0")
            page.wait_for_timeout(200)
            self.assertIn("Continued below (#5.501)", page.inner_text("#card-5"), name)
            self.assertNotIn("Ended without a reply", page.inner_text("#card-5"), name)
            self.assertIn("Continues #5", page.inner_text("[id='card-5.501']"), name)
            self.assertIn("On its own", page.inner_text("[id='card-6.501']"), name)
            gap = page.evaluate("document.querySelector(\"[id='card-5.501']\").getBoundingClientRect().top - document.querySelector('#card-5').getBoundingClientRect().bottom")
            self.assertLess(gap, 20, name)
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function(f"() => S.sessions && S.sessions.has({json.dumps(sid)})", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0"); page.wait_for_timeout(500)
                page.evaluate(f"for (const c of {json.dumps(cards)}) upsertCard(c); 0"); page.wait_for_timeout(200)
                self.assertIn("Continued below", page.inner_text("#cards"), name)
                self.assertIn("Continues #5", page.inner_text("#cards"), name)
            finally:
                ctx.close()

    def test_a_groups_page_is_a_tab_beside_home(self):
        """A group with a page (home.html, its sessions write it): its home shows it first, in a tab beside Home, framed
        sandboxed; a change to it loads the new version; Home brings the widgets back while it stays open (opened again: the page). Without one:
        no tabs, the widgets."""
        import tempfile, os
        root = os.path.realpath(tempfile.mkdtemp())
        gid = self.group("Course")
        self.assertEqual(self.req("POST", f"/api/groups/{gid}/link", {"root": root})[0], 200)
        bare = self.group("Bare")
        os.makedirs(f"{root}/.orbit")
        for name, page in self.each():
            Path(root, ".orbit", "home.html").write_text("<html><head><title>Progress</title></head><body><h1 id=t>v1</h1></body></html>")
            self.open(page)
            page.evaluate(f"openHome({json.dumps(bare)}); 0"); page.wait_for_timeout(600)
            self.assertEqual(page.locator("#xbody .htabs").count(), 0, name)
            page.evaluate(f"openHome({json.dumps(gid)}); 0")
            page.wait_for_selector("#xbody iframe.gpage", timeout=5000)
            self.assertEqual(page.locator("#xbody .htabs button.on").inner_text().strip(), "Progress", name)
            self.assertIn("allow-scripts", page.get_attribute("#xbody iframe.gpage", "sandbox"))
            v1 = page.get_attribute("#xbody iframe.gpage", "data-v")
            self.assertIn("v1", page.frame_locator("#xbody iframe.gpage").locator("#t").inner_text(), name)
            time.sleep(0.05)
            Path(root, ".orbit", "home.html").write_text("<html><head><title>Progress</title></head><body><h1 id=t>v2</h1></body></html>")
            page.wait_for_function(f"() => {{ const f = document.querySelector('#xbody iframe.gpage'); return f && f.dataset.v !== {json.dumps(v1)}; }}", timeout=9000)
            page.wait_for_timeout(300)
            self.assertIn("v2", page.frame_locator("#xbody iframe.gpage").locator("#t").inner_text(), name)
            page.locator("#xbody .htabs [data-htab=home]").click()
            page.wait_for_selector("#xbody .hgrid", timeout=3000)
            self.assertEqual(page.locator("#xbody iframe.gpage").count(), 0, name)
            btn = page.locator("#xbody .htabs [data-htab=home]")
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#xbody .htabs [data-htab=home]')).backgroundColor"), "rgba(0, 0, 0, 0)", name)  # (no browser button look)
            page.evaluate(f"openHome({json.dumps(bare)}); openHome({json.dumps(gid)}); 0")
            page.wait_for_selector("#xbody iframe.gpage", timeout=3000)  # (opened again: its page first)
        for name, b in self.browsers.items():  # the phone: the same two tabs on the group's page
            Path(root, ".orbit", "home.html").write_text("<html><head><title>Progress</title></head><body><h1 id=t>p1</h1></body></html>")
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
            pg = ctx.new_page()
            try:
                pg.goto(f"http://127.0.0.1:{self.port}/m/")
                pg.wait_for_function("() => typeof S !== 'undefined' && S.loaded", timeout=15000)
                pg.evaluate(f"openGroupPage({json.dumps(gid)}); 0")
                pg.wait_for_selector("iframe.gpage", timeout=6000)
                self.assertEqual(pg.locator(".htabs button.on").inner_text().strip(), "Progress", name)
                self.assertIn("p1", pg.frame_locator("iframe.gpage").locator("#t").inner_text(), name)
                pg.locator(".htabs [data-htab=home]").click()
                pg.wait_for_timeout(300)
                self.assertEqual(pg.locator("iframe.gpage").count(), 0, name)
            finally:
                ctx.close()

    def test_a_handle_opens_the_shell(self):
        """The shell hidden and a session in front: a handle at the main pane's foot shows it; shown, the handle stays
        on the shell's edge and hides it. The side panel's, at the main pane's right edge, the same."""
        sid = self.new_session("peek shell")["id"]
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); hideShell(); 0"); page.wait_for_timeout(200)
            peek = page.locator("#shellpeek")
            self.assertTrue(peek.is_visible(), name)
            peek.click()
            page.wait_for_function("() => !document.querySelector('#shell').hidden", timeout=5000)
            self.assertTrue(peek.is_visible() and "open" in peek.get_attribute("class"), name)
            hb, sb = peek.bounding_box(), page.locator("#hsplit").bounding_box()
            self.assertLess(abs(hb["y"] + hb["height"] - sb["y"]), 3, name)  # (on the shell's edge)
            page.screenshot(path=f"/tmp/orbit-shellpeek-{name}.png")
            peek.click()
            page.wait_for_function("() => document.querySelector('#shell').hidden", timeout=5000)
            self.assertTrue(peek.is_visible(), name)
            self.assertNotIn("open", peek.get_attribute("class") or "", name)
            side = page.locator("#sidepeek")
            self.assertFalse(side.is_visible(), name)  # (no side tabs: nothing to show)
            page.evaluate("openSide({ kind: 'web', url: 'https://example.invalid/x', title: 'ex' }, { focus: false })"); page.wait_for_timeout(300)
            self.assertTrue(side.is_visible() and "open" in side.get_attribute("class"), name)
            side.click(); page.wait_for_timeout(200)
            self.assertTrue(page.locator("#side").is_hidden(), name)
            self.assertTrue(side.is_visible(), name)
            self.assertNotIn("open", side.get_attribute("class") or "", name)
            side.click(); page.wait_for_timeout(200)
            self.assertTrue(page.locator("#side").is_visible(), name)
            page.evaluate("closeSide(sideEntry().i); 0")

    def test_phone_shell_view(self):
        """The phone's third toggle: the session's shell in its folder (the Mac's ⌘J one), typed into and answering; the
        keys under it (Esc, Tab, Ctrl held for the next key, the arrows); back to the conversation."""
        sid = self.new_session("phone shell")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function(f"() => S.sessions && S.sessions.has({json.dumps(sid)})", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0"); page.wait_for_timeout(500)
                page.locator("#cseg button[data-v='shell']").click()
                page.wait_for_function("() => MSH.term && MSH.id && document.querySelector('#vconv').classList.contains('shellmode')", timeout=10000)
                self.assertFalse(page.locator("#conv").is_visible(), name)
                self.assertIn("monospace", page.evaluate("MSH.term.options.fontFamily"), name)  # (the Mac's terminal font when it has one, else the system's)
                buf = "(() => { const b = MSH.term.buffer.active; let s = ''; for (let i = 0; i < b.length; i++) s += b.getLine(i).translateToString(true) + '\\n'; return s; })()"
                page.evaluate("mShellSend('printf \"orbit-%s\\\\n\" 42\\r'); 0")  # (fish or bash: the output alone says 42)
                page.wait_for_function(f"() => {buf}.includes('orbit-42')", timeout=8000)
                self.assertEqual(page.locator("#mkeys .mk").count(), 12, name)
                # a key pressed: the terminal keeps the focus (iOS keeps its keyboard up)
                page.evaluate("MSH.term.focus(); 0"); page.locator("#mkeys [data-k='up']").tap()
                self.assertTrue(page.evaluate("document.activeElement === document.querySelector('#mterm .xterm-helper-textarea')"), name)
                if name == "webkit":
                    page.screenshot(path="/tmp/orbit-phone-shell.png")
                page.locator("#mkeys [data-k='ctrl']").click()
                self.assertTrue(page.evaluate("MSH.ctrl"), name)
                sent = page.evaluate("(() => { const o = []; const f = mShellSend; mShellSend = d => o.push(d); mShellKey('c'); mShellSend = f; return o; })()")
                self.assertEqual(sent, ["\x03"], name)  # (Ctrl C)
                self.assertFalse(page.evaluate("MSH.ctrl"), name)
                page.locator("#cseg button[data-v='chat']").click()
                self.assertTrue(page.locator("#conv").is_visible(), name)
            finally:
                ctx.close()

    def test_phone_loads_a_long_session_a_part_at_a_time(self):
        """A long session on the phone: its latest 60 cards as it opens, earlier ones from the server as Show earlier
        reaches them, until none are left."""
        sid = self.new_session("long one")["id"]
        last = None
        for k in range(65):
            code, c = self.req("POST", f"/api/sessions/{sid}/send", {"text": f"request number {k}"}); self.assertEqual(code, 200, c)
            last = c["id"]
        end = time.time() + 60
        while time.time() < end and any(c["state"] not in ("completed", "error") for c in self.req("GET", f"/api/sessions/{sid}/cards")[1]["cards"]):
            time.sleep(0.2)
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function(f"() => S.sessions && S.sessions.has({json.dumps(sid)})", timeout=15000)
                page.evaluate(f"openSession({json.dumps(sid)}); 0")
                page.wait_for_function(f"() => (S.cards.get({json.dumps(sid)}) || []).length > 0", timeout=10000)
                self.assertEqual(page.evaluate(f"[S.cards.get({json.dumps(sid)}).length, CARDS_MORE.get({json.dumps(sid)})]"), [60, True], name)
                page.evaluate("(async () => { for (let k = 0; k < 10 && (CONV.from > 0 || CARDS_MORE.get(S.current)); k++) await showEarlier(); })()")
                page.wait_for_timeout(200)
                self.assertEqual(page.locator("#cards .earlier").count(), 0, name)
                self.assertEqual(page.evaluate(f"[S.cards.get({json.dumps(sid)}).length, CARDS_MORE.get({json.dumps(sid)})]"), [65, False], name)
                self.assertIn("request number 0", page.locator("#cards").inner_text(), name)
            finally:
                ctx.close()

    def test_phone_shows_its_last_list_at_once(self):
        """The app started again: the sessions it listed last show at once, before the server answers (it answered
        harnesses, then sessions, one after the other, while a spinner turned); the start's timings go to page.log."""
        sid = self.new_session("listed before")["id"]
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")  # (route sees its requests)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{self.port}/m/")
                page.wait_for_function(f"() => S.sessions && S.sessions.has({json.dumps(sid)})", timeout=15000)
                held = []
                page.route("**/api/sessions", lambda r: held.append(r))
                page.reload()
                page.wait_for_function("() => typeof BOOT !== 'undefined' && BOOT.cached", timeout=10000)
                self.assertIn("listed before", page.locator("#slist").inner_text(), name)
                self.assertTrue(held, name)
                self.assertNotIn("sessions", page.evaluate("BOOT.t"), name)  # (still waiting for the server)
                for r in held:
                    r.continue_()
                page.unroute("**/api/sessions")
                page.wait_for_function("() => 'listed' in BOOT.t", timeout=10000)
                t = page.evaluate("BOOT.t")
                self.assertLessEqual(t["shown"], t["sessions"], name)
            finally:
                ctx.close()
        log = self.state / "page.log"
        end = time.time() + 5
        while time.time() < end and '"cached": true' not in (log.read_text() if log.exists() else ""):
            time.sleep(0.1)
        self.assertIn('"cached": true', log.read_text())

    def test_phone_conversation_wears_its_group_tint(self):
        hued = self.group("Hued", color="#1baf7a")
        plain = self.group("Plain")
        sh, sp = self.session_in(hued, "coloured"), self.session_in(plain, "plain")
        for name, b in self.browsers.items():
            with self.subTest(browser=name):
                ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                try:
                    page.goto(f"http://127.0.0.1:{self.port}/m/")
                    page.wait_for_function("() => typeof S !== 'undefined' && S.sessions && S.sessions.size > 0", timeout=15000)
                    page.evaluate(f"openSession({json.dumps(sh)})")
                    page.wait_for_timeout(500)
                    self.assertEqual(page.evaluate("[document.querySelector('#vconv').classList.contains('gtint'), getComputedStyle(document.querySelector('#vconv')).getPropertyValue('--gc').trim()]"),
                                     [True, "#1baf7a"])
                    self.assertNotEqual(page.evaluate("getComputedStyle(document.querySelector('#vconv'), '::after').backgroundImage"), "none")
                    page.evaluate(f"openSession({json.dumps(sp)})")
                    page.wait_for_timeout(300)
                    self.assertFalse(page.evaluate("document.querySelector('#vconv').classList.contains('gtint')"))
                finally:
                    ctx.close()

    def test_a_script_that_fails_to_load_says_so(self):
        """(#31) A page script that cannot be fetched, or dies at its top level (a duplicate top-level const), shows
        a notice on the page: once per script."""
        self.new_session("guarded")
        for name, b in self.browsers.items():  # (its own pages: the errors here are on purpose)
            ctx = b.new_context(viewport={"width": 1280, "height": 860})
            page = ctx.new_page()
            try:
                page.route("**/src/dupe-test.js", lambda r: r.fulfill(status=200, content_type="text/javascript", body="const S = 1;"))
                # while the page loads: a picture that fails and an error with no file (a ResizeObserver loop): no notice
                ctx.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
                    const im = document.createElement('img'); im.src = '/api/raw?path=/no/such.png'; document.body.appendChild(im);
                    window.dispatchEvent(new ErrorEvent('error', {message: 'ResizeObserver loop completed with undelivered notifications.'})); });""")
                self.open(page)
                page.wait_for_timeout(500)
                self.assertEqual(page.evaluate("document.querySelectorAll('#scripterr .scripterr-line').length"), 0, name)
                page.evaluate("""() => { for (const src of ['/src/missing-test.js', '/src/dupe-test.js', '/src/dupe-test.js']) {
                    const sc = document.createElement('script'); sc.src = src; document.head.appendChild(sc); } }""")
                page.wait_for_selector("#scripterr .scripterr-line:nth-child(2)", timeout=5000)
                page.wait_for_timeout(300)
                lines = page.evaluate("[...document.querySelectorAll('#scripterr .scripterr-line')].map(x => x.textContent)")
                self.assertEqual(len(lines), 2, (name, lines))  # (the same script twice: one notice)
                self.assertTrue(any(x.startswith("missing-test.js did not load (it could not be fetched)") for x in lines), lines)
                self.assertTrue(any(x.startswith("dupe-test.js did not load") for x in lines), lines)
                page.click("#scripterr .scripterr-line button")
                self.assertEqual(page.evaluate("document.querySelectorAll('#scripterr .scripterr-line').length"), 1)
                page.wait_for_timeout(1600)  # (the page has run a while: its errors are no load failures)
                page.evaluate("setTimeout(() => { throw new Error('later') }, 0)")
                page.wait_for_timeout(200)
                self.assertEqual(page.evaluate("document.querySelectorAll('#scripterr .scripterr-line').length"), 1)
            finally:
                ctx.close()

    def test_a_script_not_fetched_while_the_page_loads_loads_it_again(self):
        """A script the page could not fetch as it loaded (the server restarting under it: markdown-it, and no
        conversation could show) loads the page again by itself, and it comes up whole, no notice; twice at most."""
        self.new_session("retry")
        for name, b in self.browsers.items():
            ctx = b.new_context(viewport={"width": 1280, "height": 860})
            page = ctx.new_page()
            try:
                n = {"md": 0}
                def md(r):
                    n["md"] += 1
                    return r.abort() if n["md"] == 1 else r.continue_()
                page.route("**/vendor/markdown-it.min.js", md)
                self.open(page)
                page.wait_for_function("() => typeof window.markdownit === 'function' && typeof renderMd === 'function'", timeout=10000)
                self.assertGreaterEqual(n["md"], 2, name)
                self.assertIn("<strong>", page.evaluate("renderMd('**ok**')"))
                self.assertEqual(page.evaluate("document.querySelectorAll('#scripterr .scripterr-line').length"), 0, name)
                page.unroute("**/vendor/markdown-it.min.js")
                page.route("**/vendor/markdown-it.min.js", lambda r: r.abort())  # never fetched: two loads more, then the notice
                page.evaluate("location.reload()")
                page.wait_for_function("() => (document.querySelector('#scripterr') || {}).textContent?.includes('markdown-it.min.js did not load')", timeout=15000)
                self.assertEqual(page.evaluate("JSON.parse(sessionStorage.getItem('orbit.scriptRetry')).length"), 2, name)
            finally:
                ctx.close()

    def test_file_links_in_a_note_open(self):
        """(#31) A note's links to files: beside it (relative), ~/… and file:// open; text in Orbit, anything else in its
        default app; a link's context menu."""
        import os
        root = os.path.join(self.work, "notes")
        os.makedirs(os.path.join(root, "sub"), exist_ok=True)
        os.makedirs(os.path.join(root, "Attachments"), exist_ok=True)
        other, pdf = os.path.join(root, "sub", "other note.md"), os.path.join(root, "Attachments", "paper.pdf")
        Path(other).write_text("# Other\n")
        Path(pdf).write_bytes(b"%PDF-1.4\n%\xe2\xe3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n")
        note = os.path.join(root, "index.md")
        Path(note).write_text(f"# Index\n\n[the other](sub/other%20note.md) and [the paper](Attachments/paper.pdf#page=2)\n\n"
                              f"[absolute](file://{other}) and [web](https://example.com/x)\n")
        for name, page in self.each():
            self.open(page)
            page.evaluate("window.__ext = []; openExternal = (p, how) => { window.__ext.push([p, how]); }; 0")  # (a function's value: Playwright would call it)
            page.evaluate(f"openFile({json.dumps(note)}, {{ pinned: true }})")
            page.wait_for_selector(ED, timeout=10000)
            page.wait_for_timeout(500)
            page.click(ED + " >> text=the other")  # (a plain click on a link in a note opens it)
            page.wait_for_function(f"() => S.file === {json.dumps(other)}", timeout=5000)
            page.evaluate(f"openFile({json.dumps(note)}, {{ pinned: true }})")
            page.wait_for_timeout(300)
            page.evaluate(f"openDocLink('Attachments/paper.pdf#page=2', {json.dumps(note)})")
            page.wait_for_function("() => window.__ext.length > 0", timeout=5000)
            self.assertEqual(page.evaluate("window.__ext[0]"), [pdf, "default"])  # (not text: its default app)
            page.evaluate(f"openDocLink({json.dumps('file://' + other)}, {json.dumps(note)})")
            page.wait_for_function(f"() => S.file === {json.dumps(other)}", timeout=5000)
            self.assertEqual(page.evaluate(f"linkPath('../x.md', {json.dumps(note)})"), os.path.join(self.work, "x.md"))
            self.assertEqual(page.evaluate(f"linkPath('~/a b.md', {json.dumps(note)})"), "~/a b.md")
            page.evaluate(f"openFile({json.dumps(note)}, {{ pinned: true }})")
            page.wait_for_timeout(400)
            page.click(ED + " >> text=the paper", button="right")  # (its own menu)
            page.wait_for_timeout(200)
            text = page.evaluate("document.body.innerText")
            for item in ("Open in Orbit", "Reveal in Finder", "Copy path"):
                self.assertIn(item, text)
            page.keyboard.press("Escape")


def load_tests(loader, tests, pattern):  # (its own tests only: not the skeleton's again, which it builds on)
    return unittest.TestSuite(UiSmokeTest(n) for n in loader.getTestCaseNames(UiSmokeTest) if n in vars(UiSmokeTest))


if __name__ == "__main__":
    unittest.main()
