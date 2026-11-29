"""⌘O → All Files (orbit/workspace/findfiles.py, GET /api/findfiles): file names in every open session's folder and
the Places (desk/places.py), every term in the path below its root, names first, then shorter paths; the home only
when it is one of those itself. The home here is a temp folder (ORBIT_FIND_HOME): never the real one, and no Spotlight.

Run: uv run python -m unittest discover -s tests -v
"""

import os
from pathlib import Path

import test_skeleton
from orbit.workspace import findfiles


def touch(p: Path, text: str = "x") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class FindFilesTest(test_skeleton.SkeletonTest):
    def setUp(self):
        self.home = Path(self.tmp.name) / "home"
        for rel in ("proj/plan.md", "planner.txt", "docs/deep/very/long/way/plan.md", ".hidden/plan.md", "Library/plan.md",
                    "app/node_modules/x/plan.md", "repo/src/plan.py", "notes/other.md"):
            touch(self.home / rel)
        touch(Path(self.work) / "src" / "plan_view.py")
        os.environ[findfiles.HOME_ENV] = str(self.home)
        findfiles._TREES.clear()

    def tearDown(self):
        os.environ.pop(findfiles.HOME_ENV, None)

    def test_names_first_then_short_paths_and_the_skips(self):
        r = findfiles.find("plan", [self.work], places=[str(self.home)])  # (the home, a place: searched as a home)
        rels = [(x["where"], x["rel"]) for x in r["files"]]
        self.assertEqual(rels[0], ("home", "planner.txt"))  # (in its name, the shortest path)
        self.assertIn(("session", "src/plan_view.py"), rels)
        self.assertIn(("home", "docs/deep/very/long/way/plan.md"), rels)
        for gone in (".hidden/plan.md", "Library/plan.md", "app/node_modules/x/plan.md"):
            self.assertNotIn(("home", gone), rels)  # (hidden folders, ~/Library, dependencies)
        self.assertNotIn("notes/other.md", [x["rel"] for x in r["files"]])
        names = [sum(t in os.path.basename(x["rel"]).lower() for t in ["plan"]) for x in r["files"]]
        self.assertEqual(names, sorted(names, reverse=True))
        self.assertFalse(r["truncated"])

    def test_every_term_in_the_path(self):
        r = findfiles.find("deep PLAN", [], places=[str(self.home)])
        self.assertEqual([x["rel"] for x in r["files"]], ["docs/deep/very/long/way/plan.md"])
        self.assertEqual(findfiles.find("  ", [])["files"], [])

    def test_the_home_only_when_it_is_a_root_and_places_are_searched(self):
        self.assertEqual(findfiles.find("planner", [self.work])["files"], [])  # (the home: not unless asked)
        r = findfiles.find("other", [self.work], places=[str(self.home / "notes")])
        self.assertEqual([(x["where"], x["rel"]) for x in r["files"]], [("place", "other.md")])
        r = findfiles.find("planner", [str(self.home)])  # (a session in the home itself: the home is searched)
        self.assertEqual([(x["where"], x["rel"]) for x in r["files"]], [("home", "planner.txt")])

    def test_a_kept_listing_answers_while_a_new_one_is_made(self):
        import time
        root = os.path.realpath(self.work)
        findfiles.find("plan_view", [root])
        findfiles._TREES[root] = (time.time() - 60, {"root": root, "files": ["old_plan.py"]})  # (older than fresh)
        r = findfiles.find("plan", [root])
        self.assertEqual([x["rel"] for x in r["files"]], ["old_plan.py"])  # (at once, from the one kept)
        for _ in range(50):
            if root not in findfiles._LISTING and "src/plan_view.py" in findfiles._TREES[root][1]["files"]:
                break
            time.sleep(0.05)
        self.assertIn("src/plan_view.py", [x["rel"] for x in findfiles.find("plan", [root])["files"]])  # (the new one)

    def test_a_session_folder_in_the_home_is_searched_once(self):
        repo = str(self.home / "repo")
        r = findfiles.find("plan.py", [repo, repo + "/src"])  # (a folder inside another: one listing)
        self.assertEqual([(x["where"], x["path"]) for x in r["files"]], [("session", os.path.realpath(repo) + "/src/plan.py")])
        self.assertEqual(findfiles.outermost([repo + "/src", repo, "/nope/a", "/nope/a/b"]), ["/nope/a", os.path.realpath(repo)])
        r = findfiles.find("repo plan.py", [repo])  # (a session folder's own name is part of its files' paths)
        self.assertEqual([x["path"] for x in r["files"]], [os.path.realpath(repo) + "/src/plan.py"])

    def test_the_walk_stops_at_its_budget(self):
        old = findfiles.WALK_FILES
        findfiles.WALK_FILES = 1
        try:
            r = findfiles.find("plan", [], places=[str(self.home)])
        finally:
            findfiles.WALK_FILES = old
        self.assertTrue(r["truncated"])
        r = findfiles.find("plan", [], limit=2, places=[str(self.home)])
        self.assertEqual((len(r["files"]), r["truncated"]), (2, True))

    def test_the_route(self):
        self.new_session("finder")  # (its folder: self.work)
        code, d = self.req("GET", "/api/findfiles?q=plan_view")
        self.assertEqual(code, 200, d)
        self.assertEqual([(x["where"], x["rel"]) for x in d["files"]], [("session", "src/plan_view.py")])
        self.assertEqual(d["unreachable"], [])
        code, d = self.req("GET", "/api/findfiles?q=planner&local=1")
        self.assertEqual(d["files"], [])  # (the home: not searched)
        self.assertEqual(self.req("GET", "/api/findfiles?q=")[1]["files"], [])
        from urllib.parse import quote
        import json
        code, d = self.req("GET", "/api/findfiles?q=other&local=1&places=" + quote(json.dumps([str(self.home / "notes")])))
        self.assertEqual([(x["where"], x["rel"]) for x in d["files"]], [("place", "other.md")])  # (another server's ask)
        self.assertEqual(self.req("GET", "/api/findfiles?warm=1")[0], 200)

    def test_places_are_the_servers(self):
        self.assertEqual(self.req("GET", "/api/places")[1], {"places": []})
        code, d = self.req("POST", "/api/places", {"places": [str(self.home / "notes") + "/", "~/x", "/@box/~/y", "~/x"]})
        self.assertEqual((code, d["places"]), (200, [str(self.home / "notes"), "~/x", "/@box/~/y"]))
        self.assertEqual(self.req("GET", "/api/places")[1]["places"], d["places"])
        self.assertEqual(self.desk.remote_places(), {"box": ["~/y"]})
        self.assertEqual(self.req("POST", "/api/places", {"places": ["relative/x"]})[0], 400)
        self.assertEqual(self.req("POST", "/api/places", {"places": "/x"})[0], 400)
        code, d = self.req("GET", "/api/findfiles?q=other")  # (a place of this machine's: searched)
        self.assertEqual([(x["where"], x["rel"]) for x in d["files"]], [("place", "other.md")])
        self.req("POST", "/api/places", {"places": []})


def load_tests(loader, tests, pattern):  # (its own tests only: not the skeleton's again, which it builds on)
    import unittest
    return unittest.TestSuite(FindFilesTest(n) for n in loader.getTestCaseNames(FindFilesTest) if n in vars(FindFilesTest))


if __name__ == "__main__":
    import unittest
    unittest.main()
