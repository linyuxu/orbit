"""A build's page code through window.orbit (Req #73: web/src/ext.js), in real browsers: its left panel tab, its view
tabs, a ⌘P tab and URL lead, its live events, its quote source and the Calendar's hooks; a hook that throws is the
build's error, not the page's.

Run: uv run --with playwright python -m unittest discover -s tests -p test_ui_build.py -v
"""

import json
import os
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

import test_skeleton
import test_ui_smoke

BUILD_JS = r"""
window.__log = [];
orbit.registerPanelTab({ id: "inbox", label: "Inbox", order: 25,
  rows: f => [{ k: "a", name: "Alice", hint: "2 new" }, { k: "b", name: "Bob" }].filter(r => !f || r.name.toLowerCase().includes(f)),
  open: r => openFile("acme:chat/" + r.k, { pinned: true }),
  menu: (r, at) => menu([{ label: "Mark read " + (r ? r.k : "all"), run: () => __log.push("read " + (r ? r.k : "all")) }], at),
  add: () => __log.push("add") });
orbit.registerPanelTab({ id: "bad", label: "Bad", order: 60, rows: () => { throw new Error("a broken build tab"); }, open() {} });
orbit.registerView("acme:chat/", { title: p => "Chat " + p.slice(10), icon: "message",
  mount: (p, el) => { el.innerHTML = `<div id="acmechat">chat with ${p.slice(10)}: <span id="acmesel">selected words</span></div>`; __log.push("mount " + p);
                      return () => __log.push("unmount " + p); },
  menu: p => [{ label: "Archive chat", run: () => __log.push("archive " + p) }] });
orbit.registerFinderTab({ name: "Inbox", search: async q => [{ label: "Chat about " + q, detail: "acme", run: () => __log.push("found " + q) }] });
orbit.registerUrlLead(q => /^acme:\/\//.test(q) ? [{ label: "Open in Acme", detail: q, run: () => __log.push("lead " + q) }] : []);
orbit.onLiveEvent("acme-new", m => __log.push("live " + m.n));
orbit.registerQuoteSource(() => {
  if (!document.querySelector("#extview:not([hidden]) #acmechat")) return undefined;
  const s = getSelection();
  return s.isCollapsed ? null : { text: String(s), ref: "Acme chat", at: () => s.getRangeAt(0).getBoundingClientRect() };
});
const PIX = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
orbit.calendar.people = async names => Object.fromEntries(names.map(n => [n, { avatar: PIX }]));
orbit.calendar.related = ev => [{ label: "Acme thread", run: () => __log.push("related " + ev.title) }];
orbit.calendar.prepContext = async ev => "Acme says: " + ev.title;
"""


@unittest.skipIf(test_ui_smoke.sync_playwright is None, "Playwright is not installed (uv run --with playwright …)")
class BuildUiTest(unittest.TestCase):
    req = test_skeleton.SkeletonTest.req
    new_session = test_skeleton.SkeletonTest.new_session
    _serve = classmethod(test_skeleton.SkeletonTest._serve.__func__)
    _unserve = classmethod(test_skeleton.SkeletonTest._unserve.__func__)
    each = test_ui_smoke.UiSmokeTest.each
    open = test_ui_smoke.UiSmokeTest.open

    @classmethod
    def setUpClass(cls):
        cls.btmp = tempfile.TemporaryDirectory()
        b = Path(cls.btmp.name)
        (b / "web").mkdir()
        (b / "web" / "acme.js").write_text(BUILD_JS)
        (b / "web" / "acme.css").write_text("#acmechat { color: rgb(1, 2, 3); }\n")
        os.environ["ORBIT_BUILD"] = str(b)
        try:
            test_skeleton.SkeletonTest.setUpClass.__func__(cls)
        finally:
            del os.environ["ORBIT_BUILD"]
        try:
            cls.pw = test_ui_smoke.sync_playwright().start()
            cls.browsers = {}
            for name in os.environ.get("ORBIT_UI_BROWSERS", "chromium,webkit").split(","):
                try:
                    cls.browsers[name.strip()] = getattr(cls.pw, name.strip()).launch()
                except Exception:
                    pass
        except Exception:
            test_skeleton.SkeletonTest.tearDownClass.__func__(cls)
            raise
        if not cls.browsers:
            cls.pw.stop()
            test_skeleton.SkeletonTest.tearDownClass.__func__(cls)
            raise unittest.SkipTest("no Playwright browser installed")

    @classmethod
    def tearDownClass(cls):
        for b in cls.browsers.values():
            b.close()
        cls.pw.stop()
        test_skeleton.SkeletonTest.tearDownClass.__func__(cls)
        cls.btmp.cleanup()

    def test_a_builds_hooks_in_the_page(self):
        sid = self.new_session("build")["id"]
        log = lambda page: page.evaluate("__log")
        for name, page in self.each():
            self.open(page)
            page.evaluate(f"switchTo({json.dumps(sid)}); S.left.shown = true; applyLeft(); 0")
            # the panel tab, in its order (Groups 10 · Files 20 · Inbox 25 · Notes 30 · Misc 40 · Bad 60)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#ptabs .ptab')].map(b => b.textContent)"),
                             ["Groups", "Files", "Inbox", "Notes", "Misc", "Bad"], name)
            page.click("#ptabs [data-ptab=inbox]"); page.wait_for_timeout(100)
            rows = lambda: page.evaluate("[...document.querySelectorAll('#plist .prow')].map(r => r.textContent)")
            self.assertEqual(rows(), ["Alice2 new", "Bob"], name)
            page.keyboard.type("bo"); page.wait_for_timeout(100)
            self.assertEqual(rows(), ["Bob"], name)
            page.keyboard.press("Escape"); page.wait_for_timeout(100)
            page.click("#paddbtn")
            page.click("#plist .prow:has-text('Bob')", button="right"); page.click(".menu .row:has-text('Mark read b')")
            # a row opens the build's view tab: mounted, named, its menu with every tab's items
            page.click("#ptabs [data-ptab=inbox]"); page.click("#plist .prow:has-text('Alice')"); page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("S.file"), "acme:chat/a", name)
            self.assertTrue(page.is_visible("#extview #acmechat"), name)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#acmechat')).color"), "rgb(1, 2, 3)", name)  # (its CSS)
            self.assertTrue(page.is_visible("#tabs .tab:has-text('Chat a')"), name)
            labels = page.evaluate("fileMenuItems('acme:chat/a').filter(x => x.label).map(x => x.label)")
            self.assertEqual([labels[0], labels[1], labels[-1]], ["Open in side tab", "Archive chat", "Close"], name)
            # its quote source: the selection in its view
            page.evaluate("getSelection().selectAllChildren(document.querySelector('#acmesel')); 0")
            self.assertEqual(page.evaluate("(q => [q.text, q.ref])(quoteSource())"), ["selected words", "Acme chat"], name)
            page.evaluate("getSelection().removeAllRanges(); 0")
            self.assertIsNone(page.evaluate("quoteSource()"), name)
            page.evaluate(f"switchTo({json.dumps(sid)}); 0"); page.wait_for_timeout(100)
            self.assertTrue(page.is_hidden("#extview"), name)
            # beside: the side tab's page has the build too
            page.evaluate("openSide({ kind: 'file', path: 'acme:chat/b' }); 0")
            fr, end = None, time.time() + 8
            while not fr and time.time() < end:
                fr = next((f for f in page.frames if "embedtab" in f.url and "acme" in urllib.parse.unquote(f.url)), None)
                page.wait_for_timeout(100)
            self.assertIsNotNone(fr, name)
            fr.wait_for_selector("#extview #acmechat", timeout=8000)
            self.assertIn("chat with b", fr.inner_text("#acmechat"), name)
            page.evaluate("closeAllSides(); 0")
            # ⌘P: its tab, and its URL lead first
            page.evaluate("openFinder('Inbox')"); page.fill(".finder .fq", "invoices"); page.wait_for_timeout(400)
            self.assertIn("Chat about invoices", page.evaluate("[...document.querySelectorAll('.finder .frow .fl')].map(x => x.textContent)"), name)
            page.keyboard.press("Escape")
            self.assertEqual(page.evaluate("urlLead('acme://t/1')[0].label"), "Open in Acme", name)
            self.assertEqual(page.evaluate("urlLead('https://example.com')[0].label"), "Open as a tab", name)  # (not its: Orbit's)
            # its server's live events
            self.desk.broadcast({"t": "acme-new", "n": 7})
            page.wait_for_function("() => __log.includes('live 7')", timeout=5000)
            # the Calendar: pictures (asked once, drawn when they come), related items, more for the prep
            self.assertNotIn("<img", page.evaluate("calAvatar('Ann')"), name)
            page.wait_for_function("() => calAvatar('Ann').includes('<img')", timeout=3000)
            html = page.evaluate("calOpenHtml({ title: 'Plan', start: new Date().toISOString(), guests: [{ name: 'Ann' }] }, 'k1')")
            self.assertIn("Acme thread", html, name)
            self.assertEqual(page.evaluate("extPrepContext({ title: 'Plan' })"), "Acme says: Plan", name)
            # a hook that throws: the build's error, Orbit goes on
            page.click("#ptabs [data-ptab=bad]"); page.wait_for_timeout(100)
            self.assertTrue(page.is_visible("#plist .pempty"), name)
            self.assertEqual(log(page)[:4], ["add", "read b", "mount acme:chat/a", "unmount acme:chat/a"], name)


if __name__ == "__main__":
    unittest.main()
