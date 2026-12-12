"""`/` in the input: skills and commands an agent in a folder can run; Orbit's own skills reach any harness."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from orbit.desk import session as desk
from orbit.workspace import skills


class SkillsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.folder = Path(self.tmp.name) / "repo"
        (self.folder / ".claude" / "skills" / "review").mkdir(parents=True)
        (self.folder / ".claude" / "skills" / "review" / "SKILL.md").write_text(
            "---\nname: review\ndescription: >-\n  Review the diff\n  for bugs\n---\n# Review\n")
        (self.folder / ".claude" / "commands" / "git").mkdir(parents=True)
        (self.folder / ".claude" / "commands" / "git" / "ship.md").write_text("Ship the branch: test, push, open a PR\n")
        (self.home / ".claude" / "skills" / "review").mkdir(parents=True)
        (self.home / ".claude" / "skills" / "review" / "SKILL.md").write_text("---\nname: review\ndescription: user one\n---\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_folder_user_and_orbit_skills(self):
        with mock.patch.object(Path, "home", return_value=self.home):
            got = {s["name"]: s for s in skills.list_skills(str(self.folder), "claude")}
        self.assertEqual(got["review"]["source"], "folder")  # the folder's own wins over the user's
        self.assertEqual(got["review"]["description"], "Review the diff for bugs")  # a folded value
        self.assertEqual(got["git:ship"]["kind"], "command")
        self.assertIn("orbit-agents", got)  # Orbit's own, for every harness
        with mock.patch.object(Path, "home", return_value=self.home):
            self.assertEqual([s["name"] for s in skills.list_skills(str(self.folder), "agy")], ["orbit-agents"])

    def test_orbit_skill_hint(self):
        hint = desk.orbit_skill_hint("/orbit-agents ask @@Backend for the schema")
        self.assertIn(str(desk.ORBIT_SKILLS / "orbit-agents" / "SKILL.md"), hint)
        self.assertEqual(desk.orbit_skill_hint("/review this"), "")  # the harness's own skill: left to it
        self.assertEqual(desk.orbit_skill_hint("no slash"), "")

    def test_codex_project_and_personal_skills_keep_native_invocations(self):
        (self.folder / ".git").mkdir()
        project = self.folder / ".agents" / "skills" / "finance"
        project.mkdir(parents=True)
        (project / "SKILL.md").write_text("---\nname: finance\ndescription: Project finance workflow\n---\n")
        nested = self.folder / "packages" / "ap"
        nested.mkdir(parents=True)
        personal = self.home / ".agents" / "skills" / "personal"
        personal.mkdir(parents=True)
        (personal / "SKILL.md").write_text("---\nname: personal\ndescription: Personal skill\n---\n")
        codex_home = self.home / "custom-codex"
        legacy = codex_home / "skills" / "legacy"
        legacy.mkdir(parents=True)
        (legacy / "SKILL.md").write_text("---\nname: legacy\ndescription: Legacy skill\n---\n")
        (codex_home / "prompts").mkdir()
        (codex_home / "prompts" / "summary.md").write_text("Summarize the change\n")
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            got = {s["name"]: s for s in skills.list_skills(str(nested), "codex")}
        self.assertEqual(got["finance"]["path"], str(project / "SKILL.md"))
        for name in ("finance", "personal", "legacy"):
            self.assertEqual(got[name]["invocation"], "$" + name)
        self.assertEqual(got["summary"]["kind"], "command")
        self.assertNotIn("invocation", got["summary"])
        self.assertNotIn("invocation", got["orbit-agents"])

    def test_codex_nested_repo_needs_its_own_skill_link(self):
        (self.folder / ".git").mkdir()
        shared = self.folder / ".agents" / "skills"
        (shared / "finance").mkdir(parents=True)
        (shared / "finance" / "SKILL.md").write_text("---\nname: finance\ndescription: Shared workflow\n---\n")
        nested = self.folder / "child"
        nested.mkdir()
        (nested / ".git").write_text("gitdir: elsewhere\n")  # a worktree's marker is a file
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex")}):
            self.assertNotIn("finance", {s["name"] for s in skills.list_skills(str(nested), "codex")})
            (nested / ".agents").mkdir()
            (nested / ".agents" / "skills").symlink_to(shared, target_is_directory=True)
            got = {s["name"]: s for s in skills.list_skills(str(nested), "codex")}
        self.assertEqual(got["finance"]["source"], "folder")
        self.assertTrue(Path(got["finance"]["path"]).samefile(shared / "finance" / "SKILL.md"))

    def test_codex_without_repo_does_not_scan_unrelated_parent_skills(self):
        shared = self.folder / ".agents" / "skills" / "parent-only"
        shared.mkdir(parents=True)
        (shared / "SKILL.md").write_text("---\nname: parent-only\ndescription: Outside this project\n---\n")
        nested = self.folder / "plain-folder"
        nested.mkdir()
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex")}):
            got = skills.list_skills(str(nested), "codex")
        self.assertNotIn("parent-only", {s["name"] for s in got})

    def test_codex_enabled_marketplace_skill_is_invokable_and_disabled_plugin_is_hidden(self):
        codex_home = self.home / ".codex"
        marketplace = self.home / "marketplace"
        chrome = marketplace / "plugins" / "chrome" / "skills" / "control-chrome"
        chrome.mkdir(parents=True)
        (chrome / "SKILL.md").write_text("---\nname: control-chrome\ndescription: Control existing Chrome tabs\n---\n")
        disabled = marketplace / "plugins" / "browser" / "skills" / "control-browser"
        disabled.mkdir(parents=True)
        (disabled / "SKILL.md").write_text("---\nname: control-browser\ndescription: Hidden\n---\n")
        codex_home.mkdir(parents=True)
        system = codex_home / "skills" / ".system" / "system-review"
        system.mkdir(parents=True)
        (system / "SKILL.md").write_text("---\nname: system-review\ndescription: System skill\n---\n")
        (codex_home / "skills" / "orbit-agents").symlink_to(desk.ORBIT_SKILLS / "orbit-agents", target_is_directory=True)
        (codex_home / "config.toml").write_text(
            f'[marketplaces.bundled]\nsource_type = "local"\nsource = "{marketplace}"\n'
            '[plugins."chrome@bundled"]\nenabled = true\n'
            '[plugins."browser@bundled"]\nenabled = false\n')
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            got = {s["name"]: s for s in skills.list_skills(str(self.folder), "codex")}
            session = SimpleNamespace(name="plugin test", id="test", cwd=str(self.folder), harness="codex")
            hint = desk.orbit_skill_hint("$chrome:control-chrome review this", session)
            intro = desk.orbit_line(session)
            self.assertEqual(desk.orbit_skill_hint("$chrome:control-chrome", SimpleNamespace(cwd=str(self.folder), harness="claude")), "")
        self.assertEqual(got["chrome:control-chrome"]["invocation"], "$chrome:control-chrome")
        self.assertEqual(got["chrome:control-chrome"]["source"], "plugin:chrome@bundled")
        self.assertEqual(got["system-review"]["invocation"], "$system-review")
        self.assertEqual(got["orbit-agents"]["source"], "orbit")
        self.assertNotIn("invocation", got["orbit-agents"])
        self.assertNotIn("browser:control-browser", got)
        self.assertIn(str(chrome / "SKILL.md"), hint)
        self.assertNotIn(str(chrome / "SKILL.md"), intro)  # (named in a request only: Codex lists its skills itself)

    def test_codex_plugin_cache_takes_the_newest_version(self):
        codex_home = self.home / ".codex"
        for v in ("26.1201.9", "26.1201.10"):
            d = codex_home / "plugins" / "cache" / "mk" / "tool" / v / "skills" / "go"
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: go\ndescription: {v}\n---\n")
        (codex_home / "config.toml").write_text('[plugins."tool@mk"]\nenabled = true\n')
        got = skills.codex_plugin_skill_dirs(codex_home)
        self.assertEqual([p.parent.name for p, _, _ in got], ["26.1201.10"])


if __name__ == "__main__":
    unittest.main()
