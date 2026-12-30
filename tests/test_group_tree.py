"""Groups as a tree (orbit/desk/groups.py): subgroups up to three levels, names unique among siblings, moves among
siblings, nesting in and out (never into itself, never too deep), deleting a parent moves what it held up a level.

Run: uv run python -m unittest discover -s tests -v
"""

import json

import test_skeleton
from orbit.desk.groups import tidy


class GroupTreeTest(test_skeleton.SkeletonTest):
    def setUp(self):
        for g in [g for g in self.groups() if g["id"] not in ("main", "projects", "personal")]:
            self.req("POST", f"/api/groups/{g['id']}/delete")

    def groups(self):
        return self.req("GET", "/api/sessions")[1]["groups"]

    def tree(self):
        """Each group as 'A/B/C', in the tree's order (a group, then its subgroups; siblings in list order)."""
        gs = self.groups()
        out = []
        def walk(parent, prefix):
            for g in gs:
                if g.get("parent") == parent:
                    out.append(prefix + g["name"])
                    walk(g["id"], prefix + g["name"] + "/")
        walk(None, "")
        return out

    def make(self, name, parent=""):
        code, g = self.req("POST", "/api/groups", {"name": name, **({"parent": parent} if parent else {})})
        self.assertEqual(code, 200, g)
        return g["id"]

    def test_a_groups_own_page(self):
        """A group's page (its tab beside Home): <folder>/.orbit/home.html when linked, else in the vault; served
        sandboxed; `orbit-agent home` prints where it is and replaces it."""
        import os, subprocess, sys, tempfile, time, urllib.request
        root = os.path.realpath(tempfile.mkdtemp())
        g, h = self.make("Physics"), self.make("Loose")
        self.assertEqual(self.req("POST", f"/api/groups/{g}/link", {"root": root})[0], 200)
        code, info = self.req("GET", f"/api/groups/{g}/page")
        self.assertEqual((code, info["path"], info["exists"]), (200, f"{root}/.orbit/home.html", False))
        self.assertTrue(self.req("GET", f"/api/groups/{h}/page")[1]["path"].endswith("/Groups/Loose/home.html"))
        self.assertEqual(self.req("GET", f"/api/groups/nope/page")[0], 404)
        code, s = self.req("POST", "/api/sessions", {"cwd": root, "group": g}); self.assertEqual(code, 200, s)
        env = {**os.environ, "ORBIT_PORT": str(self.port), "ORBIT_SESSION": s["id"]}
        cli = lambda *a, inp=None: subprocess.run([sys.executable, "-m", "orbit.cli.agent", "home", *a], input=inp,
                                                  capture_output=True, text=True, env=env, timeout=60)
        r = cli()
        self.assertEqual(r.stdout.strip(), f"{root}/.orbit/home.html", r.stderr)
        r = cli("-", inp="<html><head><title>Betsy's physics</title></head><body><div id=p></div></body></html>")
        self.assertEqual(r.returncode, 0, r.stderr)
        info = self.req("GET", f"/api/groups/{g}/page")[1]
        self.assertEqual((info["exists"], info["title"]), (True, "Betsy's physics"))
        time.sleep(0.05)
        r = cli("-", inp="<html><head><title>Betsy's physics</title></head><body><div id=p>3 of 12</div></body></html>")
        self.assertGreater(self.req("GET", f"/api/groups/{g}/page")[1]["mtime"], info["mtime"])  # (rewritten: a new version)
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}/grouppage/{g}")) as resp:
            body = resp.read().decode()
            self.assertIn("sandbox allow-scripts", resp.headers["Content-Security-Policy"])
        self.assertIn("<div id=p>3 of 12</div>", body)

    def test_folder_subgroups_have_independent_homepages(self):
        import tempfile
        from pathlib import Path
        root = Path(tempfile.mkdtemp()).resolve()
        for folder in ("mentor", "subjects/math"):
            (root / folder / ".orbit").mkdir(parents=True)
            (root / folder / ".orbit/home.html").write_text(f"<title>{folder} page</title><p>{folder}</p>")
        gid = self.make("Folder homes")
        self.assertEqual(self.req("POST", f"/api/groups/{gid}/link", {"root": str(root)})[0], 200)
        for folder, title in (("", "Parent"), ("mentor", "Mentor only"), ("subjects/math", "Math only")):
            widgets = [{"id": "sessions", "kind": "sessions", "span": 6, "title": title}]
            self.assertEqual(self.req("POST", f"/api/groups/{gid}/home", {"folder": folder, "widgets": widgets})[0], 200)
            self.assertEqual(self.req("POST", f"/api/groups/{gid}/style", {"folder": folder, "color": "#123456"})[0], 200)
        group = next(g for g in self.groups() if g["id"] == gid)
        self.assertTrue(group["folder_homes"])
        self.assertEqual(group["home"]["widgets"][0]["title"], "Parent")
        self.assertEqual(group["folders"]["mentor"]["home"]["widgets"][0]["title"], "Mentor only")
        self.assertIn("folders", tidy([group])[0])
        for folder in ("mentor", "subjects/math"):
            code, info = self.req("GET", f"/api/groups/{gid}/page?folder={folder}")
            self.assertEqual(code, 200, info)
            self.assertEqual(info["path"], str(root / folder / ".orbit/home.html"))
            self.assertEqual(info["title"], folder + " page")
            import urllib.request
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/grouppage/{gid}?folder={folder}") as response:
                self.assertEqual(response.status, 200)
                self.assertIn(folder, response.read().decode())
        code, pin = self.req("POST", f"/api/groups/{gid}/pin", {"folder": "mentor", "text": "Mentor decision"})
        self.assertEqual(code, 200, pin)
        group = next(g for g in self.groups() if g["id"] == gid)
        self.assertNotIn("pins", group)
        self.assertEqual(group["folders"]["mentor"]["pins"], pin["path"])
        self.assertEqual(self.req("POST", f"/api/groups/{gid}/unpin", {"folder": "mentor", "id": pin["id"]})[0], 200)
        ids = {}
        for folder in ("mentor", "mentor/sub", "subjects/math"):
            (root / folder).mkdir(exist_ok=True)
            code, item = self.req("POST", "/api/sessions", {"cwd": str(root / folder), "group": gid})
            self.assertEqual(code, 200, item)
            ids[folder] = item["id"]
        code, stats = self.req("GET", f"/api/groups/{gid}/stats?folder=mentor")
        self.assertEqual(code, 200, stats)
        self.assertEqual({s["id"] for s in stats["sessions"]}, {ids["mentor"], ids["mentor/sub"]})
        for folder in ("../", "/tmp", "missing"):
            self.assertEqual(self.req("POST", f"/api/groups/{gid}/home", {"folder": folder, "widgets": []})[0], 400)
            self.assertEqual(self.req("GET", f"/api/groups/{gid}/page?folder={folder}")[0], 400)

    def test_a_group_linked_to_a_folder(self):
        """Linked to a folder, a group's sessions are made in it or under it and never move in or out; it has no
        subgroups of its own (its folders are); linking needs all its sessions in the folder; unlinked, as before."""
        import os, tempfile
        root = os.path.realpath(tempfile.mkdtemp()); os.makedirs(f"{root}/a/b"); other = os.path.realpath(tempfile.mkdtemp())
        g, h = self.make("Linked"), self.make("Plain")
        code, s1 = self.req("POST", "/api/sessions", {"cwd": f"{root}/a", "group": g}); self.assertEqual(code, 200, s1)
        code, s2 = self.req("POST", "/api/sessions", {"cwd": other, "group": h}); self.assertEqual(code, 200, s2)
        sub = self.make("Sub", h)
        code, r = self.req("POST", f"/api/groups/{h}/link", {"root": other}); self.assertEqual(code, 400, r)  # (a subgroup of its own)
        self.assertIn("subgroups", r["error"])
        code, r = self.req("POST", f"/api/groups/{g}/link", {"root": f"{root}/a/b"}); self.assertEqual(code, 400, r)  # (a session outside)
        self.assertIn("not all its sessions", r["error"])
        code, s5 = self.req("POST", "/api/sessions", {"cwd": f"{root}/a/b", "group": h}); self.assertEqual(code, 200, s5)  # (another group's, in the folder)
        code, r = self.req("POST", f"/api/groups/{g}/link", {"root": root + "/"}); self.assertEqual(code, 200, r)
        self.assertEqual(r["link"], {"root": root})
        self.assertEqual(r["claimed"], [s5["name"] or s5["id"][:8]])  # (it came in)
        groups_of = lambda: {x["id"]: x["group"] for x in self.req("GET", "/api/sessions")[1]["sessions"]}
        self.assertEqual(groups_of()[s5["id"]], g)
        code, s6 = self.req("POST", "/api/sessions", {"cwd": f"{root}/a", "group": h}); self.assertEqual((code, s6.get("group")), (200, g), s6)  # (made there: in it)
        self.assertEqual(next(x for x in self.groups() if x["id"] == g)["link"], {"root": root})
        # made in it: the folder or under it (none given: the folder itself); elsewhere: no
        code, s3 = self.req("POST", "/api/sessions", {"cwd": f"{root}/a/b", "group": g}); self.assertEqual(code, 200, s3)
        code, s4 = self.req("POST", "/api/sessions", {"group": g}); self.assertEqual((code, s4.get("cwd")), (200, root), s4)
        code, r = self.req("POST", "/api/sessions", {"cwd": other, "group": g}); self.assertEqual(code, 400, r)
        # never moved in or out
        self.assertEqual(self.req("POST", f"/api/sessions/{s1['id']}/update", {"group": h})[0], 400)
        self.assertEqual(self.req("POST", f"/api/sessions/{s2['id']}/update", {"group": g})[0], 400)
        # its subgroups are its folders
        self.assertEqual(self.req("POST", "/api/groups", {"name": "X", "parent": g})[0], 400)
        self.assertEqual(self.req("POST", f"/api/groups/{sub}/nest", {"parent": g})[0], 400)
        # unlinked: as before
        code, r = self.req("POST", f"/api/groups/{g}/link", {"root": ""}); self.assertEqual(code, 200, r)
        self.assertNotIn("link", r)
        self.assertEqual(self.req("POST", f"/api/sessions/{s1['id']}/update", {"group": h})[0], 200)
        # made linked (New group → Link to a folder): its folder made when not there; refused, no group is made
        code, n = self.req("POST", "/api/groups", {"name": "New work", "root": f"{root}/fresh"}); self.assertEqual(code, 200, n)
        self.assertEqual((n["link"], os.path.isdir(f"{root}/fresh")), ({"root": f"{root}/fresh"}, True))
        open(f"{root}/afile", "w").close()
        code, r = self.req("POST", "/api/groups", {"name": "Not made", "root": f"{root}/afile"}); self.assertEqual(code, 400, r)
        self.assertFalse(any(x["name"] == "Not made" for x in self.groups()))
        self.req("POST", f"/api/groups/{n['id']}/delete")
        # deleted, a group's sessions do not go into a linked one
        self.assertEqual(self.req("POST", f"/api/groups/{h}/link", {"root": ""})[0], 200)
        self.assertEqual(self.req("POST", f"/api/groups/{sub}/delete")[0], 200)
        for sid in (s1["id"], s2["id"], s3["id"], s4["id"], s5["id"], s6["id"]):
            self.req("POST", f"/api/sessions/{sid}/close")

    def test_subgroups_three_levels_and_sibling_names(self):
        work = self.make("Work")
        orbit = self.make("Orbit", work)
        rel = self.make("Release", orbit)
        code, e = self.req("POST", "/api/groups", {"name": "Deeper", "parent": rel})
        self.assertEqual(code, 400)
        self.assertIn("3 levels", e["error"])
        self.make("Release", work)  # (another parent: the same name is fine)
        code, e = self.req("POST", "/api/groups", {"name": "re lease", "parent": orbit})
        self.assertEqual((code, "already" in e["error"]), (400, True))  # (a sibling has it, spaces and case ignored)
        self.assertEqual(self.req("POST", "/api/groups", {"name": "Favorites", "parent": work})[0], 200)  # (only the top's)
        self.assertEqual(self.req("POST", "/api/groups", {"name": "a/b"})[0], 400)
        self.assertEqual(self.tree(), ["Main", "Projects", "Personal", "Work", "Work/Orbit", "Work/Orbit/Release",
                                       "Work/Release", "Work/Favorites"])
        self.assertEqual(self.req("POST", "/api/groups", {"name": "X", "parent": "nope"})[0], 404)

    def test_move_among_siblings_and_nest(self):
        work = self.make("Work")
        a, b = self.make("A", work), self.make("B", work)
        self.req("POST", f"/api/groups/{b}/move", {"delta": -1})
        self.assertEqual([p for p in self.tree() if p.startswith("Work/")], ["Work/B", "Work/A"])
        c = self.make("C", work)
        self.req("POST", f"/api/groups/{c}/move", {"delta": -2})  # (two places at once: a move, not a swap)
        self.assertEqual([p for p in self.tree() if p.startswith("Work/")], ["Work/C", "Work/B", "Work/A"])
        self.req("POST", f"/api/groups/{c}/delete")
        self.req("POST", f"/api/groups/{work}/move", {"delta": -1})  # (a top group passes a top group, not a child)
        self.assertEqual(self.tree()[:3], ["Main", "Projects", "Work"])
        code, g = self.req("POST", f"/api/groups/{a}/nest", {"parent": b})  # (Tab: into the sibling before it)
        self.assertEqual((code, g["parent"]), (200, b))
        self.assertIn("Work/B/A", self.tree())
        self.assertEqual(self.req("POST", f"/api/groups/{b}/nest", {"parent": a})[0], 400)  # (into its own subgroup)
        self.assertEqual(self.req("POST", f"/api/groups/{work}/nest", {"parent": "personal"})[0], 400)  # (4 levels)
        code, g = self.req("POST", f"/api/groups/{a}/nest", {"parent": work, "after": b})  # (⇧Tab: out, after its parent)
        self.assertEqual([p for p in self.tree() if p.startswith("Work/")], ["Work/B", "Work/A"])
        self.req("POST", f"/api/groups/{a}/nest", {"parent": ""})
        self.assertEqual(self.tree()[-1], "A")
        self.assertNotIn("parent", next(g for g in self.groups() if g["id"] == a))

    def test_delete_moves_what_it_held_up(self):
        work = self.make("Work")
        orbit = self.make("Orbit", work)
        rel = self.make("Release", orbit)
        self.make("Release", work)
        s = self.new_session("in orbit")
        self.req("POST", f"/api/sessions/{s['id']}/update", {"group": orbit})
        self.req("POST", f"/api/groups/{orbit}/delete")
        self.assertEqual(self.desk.get(s["id"]).group, work)  # (its session: up to Work)
        tree = self.tree()
        self.assertIn("Work/Release (Orbit)", tree)  # (its subgroup up a level; a sibling had the name)
        self.assertEqual(next(g for g in self.groups() if g["id"] == rel)["parent"], work)
        self.req("POST", f"/api/groups/{work}/delete")
        self.assertIn("Release (Orbit)", self.tree())  # (a top group's subgroups go to the top)
        self.assertEqual(self.desk.get(s["id"]).group, "main")  # (a top group's sessions: the first group)

    def test_a_broken_tree_is_mended_on_load(self):
        gs = tidy([{"id": "a", "name": "A", "parent": "b"}, {"id": "b", "name": "B", "parent": "a"},
                   {"id": "c", "name": "C", "parent": "gone"}, {"id": "d", "name": "D", "parent": "d"},
                   {"id": "e", "name": "E"}, {"id": "f", "name": "F", "parent": "e"}, {"id": "g", "name": "G", "parent": "f"},
                   {"id": "h", "name": "H", "parent": "g"}, {"id": "x", "name": "X", "extra": 1}])
        by = {g["id"]: g.get("parent") for g in gs}
        self.assertTrue(by["a"] is None or by["b"] is None)  # (the cycle is cut)
        self.assertEqual((by["c"], by["d"], by["f"], by["g"], by["h"]), (None, None, "e", "f", None))  # (4 deep: cut)
        self.assertNotIn("extra", json.dumps(gs))

    # ------------------------------------------------------------------ a group's look, its home, its pins
    def test_style_and_home_layout(self):
        work = self.make("Work")
        code, g = self.req("POST", f"/api/groups/{work}/style", {"icon": "🚀", "color": "#2A78D6", "cover": "/tmp/c.png"})
        self.assertEqual((code, g["icon"], g["color"], g["cover"]), (200, "🚀", "#2a78d6", "/tmp/c.png"))
        for bad in ({"color": "blue"}, {"icon": "<script>"}, {"cover": "relative.png"}, {"icon": "img:x.png"}):
            self.assertEqual(self.req("POST", f"/api/groups/{work}/style", bad)[0], 400, bad)
        self.req("POST", f"/api/groups/{work}/style", {"cover": ""})
        self.assertNotIn("cover", next(x for x in self.groups() if x["id"] == work))
        ws = [{"id": "sessions", "kind": "sessions", "span": 6}, {"id": "n1", "kind": "md", "path": "/tmp/a.md", "span": 3, "title": " About  "},
              {"id": "pins", "kind": "pins", "span": 5, "hidden": True}]
        code, g = self.req("POST", f"/api/groups/{work}/home", {"widgets": ws})
        self.assertEqual(code, 200, g)
        self.assertEqual(g["home"]["widgets"][1], {"id": "n1", "kind": "md", "span": 3, "path": "/tmp/a.md", "title": "About"})
        self.assertEqual(g["home"]["widgets"][2], {"id": "pins", "kind": "pins", "span": 6, "hidden": True})  # (an odd width: the row)
        for bad in ([{"id": "x", "kind": "nope"}], [{"id": "a", "kind": "md"}], [{"id": "a", "kind": "tabs"}, {"id": "a", "kind": "pins"}]):
            self.assertEqual(self.req("POST", f"/api/groups/{work}/home", {"widgets": bad})[0], 400, bad)
        looked = [{"id": "sessions", "kind": "sessions", "span": 3, "icon": "🚀", "color": "#2A78D6", "bg": "/tmp/b.png", "title": " Now "},
                  {"id": "pins", "kind": "pins", "icon": "img:/tmp/i.png", "color": "", "bg": ""}]
        code, g = self.req("POST", f"/api/groups/{work}/home", {"widgets": looked})  # (a card's own icon, tint, picture, title)
        self.assertEqual(code, 200, g)
        self.assertEqual(g["home"]["widgets"], [{"id": "sessions", "kind": "sessions", "span": 3, "icon": "🚀", "color": "#2a78d6", "bg": "/tmp/b.png", "title": "Now"},
                                                {"id": "pins", "kind": "pins", "span": 6, "icon": "img:/tmp/i.png"}])
        code, g = self.req("POST", f"/api/groups/{work}/home", {"widgets": [{"id": "a", "kind": "tabs", "h": 240.4}, {"id": "b", "kind": "pins", "h": 0}]})
        self.assertEqual((code, g["home"]["widgets"][0].get("h"), "h" in g["home"]["widgets"][1]), (200, 240, False))  # (resized; 0: natural)
        for bad in ({"icon": "<b>"}, {"color": "red"}, {"bg": "rel.png"}, {"h": 20}, {"h": "big"}, {"h": True}):
            code, e = self.req("POST", f"/api/groups/{work}/home", {"widgets": [{"id": "a", "kind": "tabs", **bad}]})
            self.assertEqual(code, 400, bad)
            self.assertIn("widget a", e["error"])
        self.req("POST", f"/api/groups/{work}/home", {"widgets": None})
        self.assertNotIn("home", next(x for x in self.groups() if x["id"] == work))
        reloaded = tidy(self.groups())  # (kept as it is on load)
        self.assertEqual(next(x for x in reloaded if x["id"] == work)["icon"], "🚀")

    def test_stats_widgets_come_once_to_an_arranged_home(self):
        """A home arranged before the statistics gets them once, on top (HOME_V); removed later, they stay removed."""
        old = [{"id": "g", "name": "G", "home": {"widgets": [{"id": "pins", "kind": "pins", "span": 6}]}}]
        g = tidy(old)[0]
        self.assertEqual([w["kind"] for w in g["home"]["widgets"]], ["stats", "heatmap", "agenttime", "pins"])
        self.assertEqual(g["home"]["v"], 2)
        g["home"]["widgets"] = g["home"]["widgets"][3:]  # (the user took them away: saved with v 2)
        self.assertEqual([w["kind"] for w in tidy([g])[0]["home"]["widgets"]], ["pins"])
        work = self.make("Stats")
        code, saved = self.req("POST", f"/api/groups/{work}/home", {"widgets": [{"id": "s", "kind": "stats"}, {"id": "h", "kind": "heatmap", "span": 3}]})
        self.assertEqual((code, saved["home"]["v"]), (200, 2))

    def test_group_stats(self):
        """GET /api/groups/<id>/stats: every request of the group's sessions (its subgroups' and closed ones too) as
        [session, asked, started, finished, state, source]; who asked, from the card."""
        from orbit.desk.stats import source
        work, sub = self.make("Counted"), None
        sub = self.make("Inner", work)
        a = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "a", "group": work})[1]
        b = self.req("POST", "/api/sessions", {"cwd": self.work, "name": "b", "group": sub})[1]
        self.req("POST", f"/api/sessions/{a['id']}/send", {"text": "count the files"})
        self.req("POST", f"/api/sessions/{b['id']}/send", {"text": '(from session "a") look too'})
        for s in (a, b):
            self.assertTrue(self.wait_card(s["id"], 1, ("completed",)))
        self.req("POST", f"/api/sessions/{b['id']}/close")
        code, d = self.req("GET", f"/api/groups/{work}/stats?days=7")
        self.assertEqual(code, 200, d)
        names = [x["name"] for x in d["sessions"]]
        self.assertEqual(sorted(names), ["a", "b"])
        recs = {names[r[0]]: r for r in d["records"]}
        self.assertEqual((recs["a"][4], recs["a"][5], recs["b"][5]), ("completed", "you", "agents"))
        self.assertGreaterEqual(recs["a"][3], recs["a"][2])  # (finished after it started)
        self.assertTrue(all(len(r) == 6 for r in d["records"]))  # (the sender stays on the server: it went into the edges)
        self.assertEqual(d["edges"], [{"from": {"sid": a["id"], "name": "a"}, "to": {"sid": b["id"], "name": "b"}, "n": 1}])
        # a request with its sender kept (orbit-agent send's origin): the card keeps it as is, no label
        c = self.req("POST", f"/api/sessions/{a['id']}/send", {"text": '(from session "b") thanks',
                                                              "origin": {"kind": "agent", "from": {"sid": b["id"], "name": "b", "machine": "m"}}})[1]
        self.assertEqual(c["origin"], {"kind": "agent", "from": {"sid": b["id"], "name": "b", "machine": "m"}})
        self.assertTrue(self.wait_card(a["id"], c["id"], ("completed",)))
        es = self.req("GET", f"/api/groups/{work}/stats?days=7")[1]["edges"]
        self.assertIn({"from": {"sid": b["id"], "name": "b"}, "to": {"sid": a["id"], "name": "a"}, "n": 1}, es)
        out = self.new_session("outside")  # (to a session outside the group: from one of its own, it counts too)
        self.req("POST", f"/api/sessions/{out['id']}/send", {"text": "hi", "origin": {"kind": "agent", "from": {"sid": a["id"], "name": "a"}}})
        self.assertTrue(self.wait_card(out["id"], 1, ("completed",)))
        es = self.req("GET", f"/api/groups/{work}/stats?days=7")[1]["edges"]
        self.assertIn({"from": {"sid": a["id"], "name": "a"}, "to": {"sid": out["id"], "name": "outside"}, "n": 1}, es)
        twin = self.new_session("a")  # (a bare name two sessions share: not taken for the group's one)
        self.req("POST", f"/api/sessions/{out['id']}/send", {"text": '(from session "a") from the other a'})
        self.assertTrue(self.wait_card(out["id"], 2, ("completed",)))
        es = self.req("GET", f"/api/groups/{work}/stats?days=7")[1]["edges"]
        self.assertIn({"from": {"sid": a["id"], "name": "a"}, "to": {"sid": out["id"], "name": "outside"}, "n": 1}, es)
        self.assertFalse(any(e["from"]["sid"] == "" and e["to"]["sid"] == out["id"] for e in es), es)
        self.req("POST", f"/api/sessions/{twin['id']}/close")
        self.assertEqual(self.req("GET", f"/api/groups/{sub}/stats")[1]["sessions"][0]["name"], "b")
        self.assertEqual(self.req("GET", f"/api/sessions/{a['id']}/stats?since=0")[0], 200)
        for card, want in [({"kind": "auto"}, "auto"), ({"origin": {"kind": "agent", "from": {"sid": "x"}}}, "agents"), ({"origin": {"label": "Voice"}}, "voice"), ({"origin": {"kind": "user-relay"}}, "you"),
                           ({"origin": {"label": "Slack"}}, "external"), ({"text": '(schedule "daily") go'}, "schedule"),
                           ({"text": "(from a terminal session in ~/x; …) hi"}, "agents"), ({"text": "Note from @@x (session 1) …"}, "agents"),
                           ({"text": "The user mentioned you from @@x …"}, "you"), ({"text": "plain"}, "you")]:
            self.assertEqual(source(card), want, card)

    def test_pins_newest_first_and_unpin(self):
        work = self.make("Work")
        orbit = self.make("Orbit", work)
        s = self.new_session("pinner")
        a = self.req("POST", f"/api/groups/{orbit}/pin", {"text": "Ship on **Friday**", "by": "pinner", "sid": s["id"], "cid": "3"})[1]
        b = self.req("POST", f"/api/groups/{orbit}/pin", {"text": "Use the v2 API"})[1]
        self.assertEqual(a["path"], b["path"])
        self.assertTrue(a["path"].endswith("Groups/Work/Orbit/Pins.md"), a["path"])
        text = open(a["path"]).read()
        self.assertTrue(text.startswith("# Pins\n\n<!-- pin:" + b["id"]), text)  # (the newest on top)
        self.assertIn(f"· pinner · [source](orbit://session/{s['id']}#3)\n\nShip on **Friday**", text)
        self.req("POST", f"/api/groups/{work}/rename", {"name": "Job"})  # (renamed: its pins stay where they are)
        c = self.req("POST", f"/api/groups/{orbit}/pin", {"text": "third"})[1]
        self.assertEqual(c["path"], a["path"])
        self.assertEqual(self.req("POST", f"/api/groups/{orbit}/unpin", {"id": a["id"]})[0], 200)
        text = open(a["path"]).read()
        self.assertNotIn("Friday", text)
        self.assertIn("Use the v2 API", text)
        self.assertIn("third", text)
        self.assertEqual(self.req("POST", f"/api/groups/{orbit}/unpin", {"id": a["id"]})[0], 400)
        self.assertEqual(self.req("POST", f"/api/groups/{orbit}/pin", {"text": "  "})[0], 400)

    def test_orbit_agent_pin(self):
        import os, subprocess, sys
        work = self.make("Work")
        s = self.new_session("pinner")
        self.req("POST", f"/api/sessions/{s['id']}/update", {"group": work})
        env = {**os.environ, "ORBIT_PORT": str(self.port), "ORBIT_SESSION": s["id"]}
        run = lambda *a, **k: subprocess.run([sys.executable, "-m", "orbit.cli.agent", *a], env=env, capture_output=True, text=True, timeout=30, **k)
        r = run("pin", "We use **Postgres 16**")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pinned to the home of Work", r.stdout)
        path = next(g for g in self.groups() if g["id"] == work)["pins"]
        self.assertIn(f"pinner · [source](orbit://session/{s['id']})\n\nWe use **Postgres 16**", open(path).read())
        r = run("pin", "-", "--group", "Main", input="from stdin\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("from stdin", open(next(g for g in self.groups() if g["id"] == "main")["pins"]).read())
        self.assertNotEqual(run("pin", "x", "--group", "Nowhere").returncode, 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
