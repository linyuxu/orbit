"""Codex MCP runtime changes and control failure detection; no desktop services or user config are touched."""

import json
import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orbit.drivers.codex_runtime import control_failure, runtime_stamp


class CodexRuntimeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home, self.project = self.root / "codex", self.root / "project"
        self.home.mkdir()
        self.project.mkdir()
        (self.project / ".git").mkdir()
        self.config = self.home / "config.toml"
        env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def stamp(self, folder=None):
        return runtime_stamp(str(folder or self.project), [])

    def test_only_runtime_settings_change_the_digest(self):
        self.config.write_text('model = "one"\n[mcp_servers.control]\ncommand = "old"\n')
        before = self.stamp()
        self.config.write_text('model = "two"\n[mcp_servers.control]\ncommand = "old"\n')
        self.assertEqual(before, self.stamp())
        self.config.write_text('[mcp_servers.control]\ncommand = "new"\n[plugins."p@mk"]\nenabled = true\n')
        self.assertNotEqual(before, self.stamp())
        self.assertRegex(self.stamp(), r"^[a-f0-9]{64}$")
        self.config.write_text('[mcp_servers.control\n')  # an editor/update has not finished writing
        self.assertIsNone(self.stamp())

    def test_replacing_or_removing_a_referenced_service_is_detected(self):
        service = self.root / "browser-service.mjs"
        service.write_text("old")
        services = json.dumps({"browser": str(service)})
        self.config.write_text('[mcp_servers.node_repl.env]\nNODE_REPL_TRUSTED_SERVICES = '
                               + json.dumps(services) + '\n')
        before = self.stamp()
        service.write_text("a newer component at the same path")
        updated = self.stamp()
        self.assertNotEqual(before, updated)
        service.unlink()
        self.assertNotEqual(updated, self.stamp())

    def test_project_configuration_stops_at_git_boundary(self):
        project_config = self.project / ".codex" / "config.toml"
        project_config.parent.mkdir()
        project_config.write_text('[mcp_servers.control]\ncommand = "one"\n')
        nested = self.project / "child"
        nested.mkdir()
        before = self.stamp(nested)
        project_config.write_text('[mcp_servers.control]\ncommand = "two"\n')
        self.assertNotEqual(before, self.stamp(nested))
        (nested / ".git").write_text("gitdir: elsewhere")
        boundary = self.stamp(nested)
        project_config.write_text('[mcp_servers.control]\ncommand = "three"\n')
        self.assertEqual(boundary, self.stamp(nested))

    def test_codex_desktop_bundle_binary_update_is_detected(self):
        bundle = self.root / "Codex Computer Use.app"
        binary = bundle / "Contents" / "MacOS" / "SkyComputerUseService"
        binary.parent.mkdir(parents=True)
        binary.write_text("old")
        (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": binary.name}))
        self.config.write_text('[mcp_servers.node_repl.env]\nSKY_CUA_SERVICE_PATH = ' + json.dumps(str(bundle)) + '\n')
        before, root_mtime = self.stamp(), bundle.stat().st_mtime_ns
        binary.write_text("updated native Computer Use service")
        self.assertEqual(root_mtime, bundle.stat().st_mtime_ns)
        self.assertNotEqual(before, self.stamp())
        (bundle / "Contents" / "Info.plist").write_bytes(b'<?xml version="1.0"?><plist>')
        self.assertIsNotNone(self.stamp())  # partial bundle metadata must not prevent ordinary requests

    def test_control_guidance_on_the_failed_step_not_every_session(self):
        from orbit.drivers.codex import APP_HINT, EXEC_HINT, CodexDriver
        driver = CodexDriver(session_id="test", cwd=str(self.project), model="", mode="default",
                             emit=lambda ev: None, resume=False)
        event = driver._tool_end({"id": "native", "type": "mcpToolCall", "server": "cua_repl",
                                  "error": {"message": "Native pipe startup failed"}})
        self.assertTrue(event["error"])
        self.assertIn("native app connection separately", event["result"])
        for hint in (APP_HINT, EXEC_HINT):  # (every Codex session's [orbit] line: no Computer Use paragraph)
            self.assertNotIn("Computer Use", hint)
        # the browser host (Codex Desktop's own): no failure, no refresh; the call's native part may well work
        ok = driver._tool_end({"id": "state", "type": "mcpToolCall", "server": "cua_repl", "status": "completed",
                               "result": {"content": [{"type": "text", "text": '{"apps": [], "errors": ["Browsers: Error: The browser access host is unavailable"]}'}]}})
        self.assertFalse(ok["error"])
        self.assertNotIn("result", ok)

    def test_failure_diagnostics_are_transport_specific_and_do_not_copy_output(self):
        item = {"type": "mcpToolCall", "server": "cua_repl", "tool": "js",
                "result": {"content": [{"type": "text", "text": "App discovery timed out. private-token=secret"}]}}
        failure = control_failure(item)
        self.assertIn("native computer", failure)
        self.assertNotIn("secret", failure)
        item["server"] = "accounting"
        self.assertEqual(control_failure(item), "")
        item["server"] = "node_repl"
        item["result"] = {"content": [{"text": "Browser access host is unavailable"}]}
        self.assertEqual(control_failure(item), "")  # (Codex Desktop's own host: not a failure a refresh fixes)
        item["result"] = {"content": [{"text": "Login required; permission denied"}]}
        self.assertEqual(control_failure(item), "")
        item["result"] = {"content": [{"text": "Browser tab: 1\n0 AXWebArea Example\n1 text Browser access host is unavailable"}]}
        self.assertEqual(control_failure(item), "")
        item["type"] = "agentMessage"
        item["result"] = {"content": [{"text": "App discovery timed out"}]}
        self.assertEqual(control_failure(item), "")


if __name__ == "__main__":
    unittest.main()
