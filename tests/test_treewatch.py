"""The folders a page shows, watched (orbit/workspace/treewatch.py): a file made, removed or renamed there is told within a
second; a git-ignored folder's churn and .git are not; the server re-reads the folder and tells the pages ("tree").

Run: uv run python -m unittest discover -s tests -p test_treewatch.py -v
"""

import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_skeleton
from orbit.workspace import treewatch


def backends():
    out = ["poll"]
    if sys.platform == "darwin":
        out.append("fsevents")
    if sys.platform.startswith("linux"):
        out.append("inotify")
    return out


class TreeWatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = os.path.realpath(self.tmp.name)
        for d in ("sub", "ignored", ".git"):
            os.mkdir(os.path.join(self.base, d))
        self.addCleanup(self.tmp.cleanup)

    def watch(self, backend):
        told = []
        w = treewatch.TreeWatch(lambda root: told.append(root), backend=backend)
        self.addCleanup(w.close)
        kind = w.want("R", self.base, {"sub"})  # (its tree's directories: "ignored" and .git are not)
        self.assertEqual(kind, backend)
        if backend == "poll":  # (polled every second here: a small folder)
            self.assertEqual(w.roots["R"].handle["every"], 1.0)
        time.sleep(0.3)  # (a stream starts)
        return w, told

    def wait(self, told, n, timeout=4.0):
        end = time.time() + timeout
        while time.time() < end and len(told) < n:
            time.sleep(0.05)
        return len(told)

    def test_made_removed_renamed_told_ignored_not(self):
        for b in backends():
            with self.subTest(backend=b):
                w, told = self.watch(b)
                Path(self.base, "ignored", f"cache-{b}.bin").write_text("x")  # (a git-ignored folder's churn)
                Path(self.base, ".git", f"index-{b}.lock").write_text("x")
                time.sleep(1.6 if b != "poll" else 2.4)
                self.assertEqual(told, [], b)
                Path(self.base, f"new-{b}.txt").write_text("x")  # made in the folder
                self.assertEqual(self.wait(told, 1), 1, b)
                time.sleep(0.5)
                Path(self.base, "sub", f"deep-{b}.py").write_text("x")  # made in one of its directories
                self.assertGreaterEqual(self.wait(told, 2), 2, b)
                time.sleep(0.5)
                n = len(told)
                os.rename(os.path.join(self.base, f"new-{b}.txt"), os.path.join(self.base, "sub", f"moved-{b}.txt"))
                self.assertGreater(self.wait(told, n + 1), n, b)
                time.sleep(0.5)
                n = len(told)
                os.unlink(os.path.join(self.base, "sub", f"deep-{b}.py"))
                self.assertGreater(self.wait(told, n + 1), n, b)
                self.assertEqual(set(told), {"R"})
                w.close()

    def test_a_burst_is_told_once_and_a_folder_let_go(self):
        b = backends()[-1]
        w, told = self.watch(b)
        for i in range(30):
            Path(self.base, f"f{i}.txt").write_text("x")
        time.sleep(1.5)
        self.assertIn(len(told), (1, 2))  # (settled: a read or two for the burst, not 30; two when its events come in two lots)
        with mock.patch.object(treewatch, "IDLE", 0.0):
            time.sleep(0.4)
        self.assertEqual(w.kind("R"), "")  # (nobody asked for it: no longer watched)


class ServerTellsPagesTest(test_skeleton.SkeletonTest):
    def test_a_file_made_outside_orbit_is_told_and_listed(self):
        """A page asked for a folder; a file made there outside Orbit: the server re-reads it and sends "tree" (the
        page then asks with its etag); the tree it keeps has the file at once, no poll, no fresh."""
        root = os.path.realpath(tempfile.mkdtemp(dir=self.work))
        Path(root, "a.txt").write_text("a")
        code, t = self.req("GET", f"/api/tree?root={root}")
        self.assertEqual(code, 200)
        time.sleep(0.4)
        q = self.desk.subscribe()
        try:
            Path(root, "b.txt").write_text("b")
            end, got = time.time() + 5, None
            while time.time() < end and got is None:
                try:
                    ev = json.loads(q.get(timeout=0.2))
                except queue.Empty:
                    continue
                if ev.get("t") == "tree" and ev.get("root") == root:
                    got = ev
            self.assertIsNotNone(got, "no tree event")
            t2 = self.req("GET", f"/api/tree?root={root}&etag={t['etag']}")[1]
            self.assertIn("b.txt", t2["files"])  # (changed: the new tree, not "same")
        finally:
            self.desk.unsubscribe(q)



def load_tests(loader, tests, pattern):  # (its own tests only: not the skeleton's again)
    suite = unittest.TestSuite()
    for cls in (TreeWatchTest, ServerTellsPagesTest):
        suite.addTests(cls(n) for n in loader.getTestCaseNames(cls) if n in vars(cls))
    return suite

if __name__ == "__main__":
    unittest.main()
