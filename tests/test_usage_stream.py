"""Plan usage parsing (the status bar's "Used") and Claude Code's streamed deltas."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from orbit.services import usage
from orbit.drivers.claude import ClaudeDriver

CLAUDE_USAGE = """You are currently using your subscription to power your Claude Code usage

Current week (all models): 94% used · resets Nov 22 at 2am (America/Los_Angeles)
Current week (Fable): 86% used · resets Nov 22 at 1:59am (America/Los_Angeles)

What's contributing to your usage?
"""


class UsageTest(unittest.TestCase):
    def test_claude_usage_lines(self):
        u = usage.parse_claude(CLAUDE_USAGE)
        self.assertEqual(u["plan"], "subscription")
        self.assertEqual([(x["label"], x["used"]) for x in u["limits"]], [("wk", 94.0), ("Fable", 86.0)])
        at = datetime.fromtimestamp(u["limits"][0]["resets_at"])
        self.assertEqual((at.month, at.day, at.hour, at.minute), (11, 22, 2, 0))

    def test_claude_usage_lines_with_how_far_in(self):
        """Since 2026-12 /usage says how far into each window it is, between the share and the reset ("17m of 5h",
        "day 4 of 7"): every window is still read, its reset too."""
        u = usage.parse_claude("""You are currently using your subscription to power your Claude Code usage

Current session: 4% used · 17m of 5h · resets Dec 11 at 5:30pm (America/Los_Angeles)
Current week (all models): 50% used · day 4 of 7 · resets Dec 14 at 7pm (America/Los_Angeles)
Current week (Fable): 0% used · resets Dec 14 at 7pm (America/Los_Angeles)
""")
        self.assertEqual([(x["label"], x["used"]) for x in u["limits"]], [("5h", 4.0), ("wk", 50.0), ("Fable", 0.0)])
        self.assertEqual(u["limits"][0]["resets_text"], "Dec 11 at 5:30pm (America/Los_Angeles)")
        at = datetime.fromtimestamp(u["limits"][1]["resets_at"])
        self.assertEqual((at.month, at.day, at.hour), (12, 14, 19))

    def test_resets_parsing(self):
        now = datetime(2026, 11, 21, 13, 0)
        self.assertEqual(datetime.fromtimestamp(usage._resets_at("4:30pm", now)), datetime(2026, 11, 21, 16, 30))
        from datetime import timezone
        from zoneinfo import ZoneInfo
        self.assertEqual(usage._resets_at("9am (UTC)", now), datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc).timestamp())  # (its zone)
        self.assertIsNone(usage._resets_at("whenever", now))
        # Since 2026-12 the date has its year ("resets Jan 4, 2027 at 7pm (…)"): it was not read, so no "Resets in" showed
        self.assertEqual(usage._resets_at("Jan 4, 2027 at 7pm (America/Los_Angeles)", now),
                         datetime(2027, 1, 4, 19, 0, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())
        u = usage.parse_claude("Current week (all models): 17% used · day 3 of 7 · resets Jan 4, 2027 at 7pm (America/Los_Angeles)\n")
        self.assertEqual(u["limits"][0]["resets_at"], datetime(2027, 1, 4, 19, 0, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())

    def test_agy_usage_lines(self):
        """agy -p /usage (Antigravity): tab-separated windows, "Remaining" turned into used, the tightest first; a fake
        agy stands in (exit 2: an API key, no account quota: not shown)."""
        text = ("Gemini Models\tWeekly Limit Remaining\t99%\t2026-12-01T04:52:00Z\n"
                "Gemini Models\tFive Hour Limit Remaining\t100%\t2026-11-24T21:29:19Z\n"
                "Claude and GPT models\tWeekly Limit Remaining\t40%\t2026-12-01T16:29:19Z\n"
                "Claude and GPT models\tFive Hour Limit Remaining\t0%\t2026-11-24T21:29:19Z\n\n")
        lim = usage.parse_agy(text)
        self.assertEqual([(x["label"], x["used"]) for x in lim],
                         [("Claude/GPT 5h", 100.0), ("Claude/GPT wk", 60.0), ("Gemini wk", 1.0), ("Gemini 5h", 0.0)])
        self.assertEqual(lim[2]["resets_at"], datetime.fromisoformat("2026-12-01T04:52:00+00:00").timestamp())
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "agy"
            (Path(d) / "out.txt").write_text(text)
            for body, want in ((f"cat '{d}/out.txt'", "limits"),
                               ("echo 'needs an account' >&2; exit 2", "missing"), ("echo boom >&2; exit 1", "error")):
                exe.write_text(f"#!/bin/sh\n[ \"$1 $2\" = \"-p /usage\" ] || exit 9\n{body}\n")
                exe.chmod(0o755)
                with mock.patch.dict(os.environ, {"ORBIT_AGY_USAGE_BIN": str(exe)}):
                    u = usage.agy_usage()
                self.assertEqual(u["label"], "Antigravity")
                if want == "limits":
                    self.assertEqual(len(u["limits"]), 4)
                else:
                    self.assertTrue(u.get(want), u)

    def test_codex_rate_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "sessions" / "2026" / "11" / "21"
            d.mkdir(parents=True)
            later = time.time() + 3600
            ev = {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
                "primary": {"used_percent": 39.0, "window_minutes": 10080, "resets_at": later},
                "secondary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": time.time() - 10},
                "plan_type": "prolite"}}}
            (d / "rollout-x.jsonl").write_text(json.dumps({"type": "session_meta"}) + "\n" + json.dumps(ev) + "\n")
            with mock.patch.dict(os.environ, {"CODEX_HOME": tmp, "ORBIT_CODEX_USAGE_BIN": "/nonexistent/codex"}):  # (no app-server: the rollouts)
                u = usage.codex_usage()
        self.assertEqual(u["plan"], "Prolite")
        self.assertEqual(u["source"], "local")
        self.assertEqual([(x["label"], x["used"]) for x in u["limits"]], [("wk", 39.0), ("5h", 0.0)])  # 5h has reset

    def test_codex_account_rate_limits(self):
        """The account's windows from `codex app-server` (account/rateLimits/read): Codex used anywhere, not only this
        machine's last turn (the status bar said 20% with the account at 55%); a model's limit of its own after."""
        later = time.time() + 3600
        reply = {"rateLimits": {}, "rateLimitsByLimitId": {
            "gpt-x": {"limitId": "gpt-x", "limitName": "GPT-X", "primary": {"usedPercent": 10, "windowDurationMins": 300, "resetsAt": later}},
            "codex": {"limitId": "codex", "primary": {"usedPercent": 55, "windowDurationMins": 10080, "resetsAt": later},
                      "secondary": {"usedPercent": 30, "windowDurationMins": 300, "resetsAt": time.time() - 5}, "planType": "prolite"}}}
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "codex"
            fake.write_text("#!/usr/bin/env python3\nimport json, sys\n[ sys.exit(9) ] if sys.argv[1:] != ['app-server'] else None\n"
                            "for line in sys.stdin:\n    m = json.loads(line)\n"
                            "    if m.get('method') == 'initialize': print(json.dumps({'id': m['id'], 'result': {}}), flush=True)\n"
                            f"    if m.get('method') == 'account/rateLimits/read': print(json.dumps({{'id': m['id'], 'result': {json.dumps(reply)!s}}}), flush=True)\n")
            fake.chmod(0o755)
            with mock.patch.dict(os.environ, {"ORBIT_CODEX_USAGE_BIN": str(fake), "CODEX_HOME": d}):
                u = usage.codex_usage()
        self.assertEqual((u["source"], u["plan"]), ("account", "Prolite"))
        self.assertEqual([(x["label"], x["used"]) for x in u["limits"]], [("wk", 55.0), ("5h", 0.0), ("GPT-X 5h", 10.0)])

    def test_agy_window_not_in_use_has_no_reset(self):
        lim = usage.parse_agy("Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n")
        self.assertIsNone(lim[0]["resets_at"])

    def test_grok_spend_from_its_ledgers_and_its_plan_when_it_says(self):
        """Grok: the last week's turns of its sessions' ledgers (costUsdTicks, 10¹⁰ per USD), older turns left out; its
        plan's window from its agent's `_x.ai/billing` (ACP: initialize, then the extension; SuperGrok's weekly share),
        else from `grok usage --json` when that answers ok (on the shell route it refuses: no window)."""
        fake_src = r'''#!/usr/bin/env python3
import json, os, sys
mode = os.environ["FAKE_GROK"]
if sys.argv[1:] == ["agent", "stdio"]:
    for line in sys.stdin:
        q = json.loads(line)
        if q["method"] == "initialize":
            r = {"result": {"protocolVersion": 1}}
        elif q["method"] == "_x.ai/billing" and mode == "billing":
            r = {"result": {"config": {"creditUsagePercent": 90.0, "currentPeriod": {"type": "USAGE_PERIOD_TYPE_WEEKLY",
                 "start": "2026-12-26T15:56:36+00:00", "end": "2027-01-02T15:56:36+00:00"}}, "subscription_tier": "SuperGrok"}}
        else:
            r = {"error": {"code": -32601, "message": "Method not found"}}
        print(json.dumps({"jsonrpc": "2.0", "id": q["id"], **r}), flush=True)
elif sys.argv[1:] == ["usage", "--json"] and mode == "usage":
    print(json.dumps({"status": "ok", "plan": "Pro", "period": "weekly", "usedPercent": 42.5, "resetsAt": "2027-01-04T00:00:00Z"}))
else:
    print("Error: `grok usage` can't show your plan's usage here yet.", file=sys.stderr); sys.exit(1)
'''
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            iso = lambda t: datetime.fromtimestamp(t).astimezone().isoformat()
            d = Path(tmp, "sessions", "%2Fw", "s1"); d.mkdir(parents=True)
            (d / "usage.json").write_text(json.dumps({"turns": [
                {"endedAt": iso(now - 3600), "costUsdTicks": 25_000_000_000, "totalTokens": 1_500_000},
                {"endedAt": iso(now - 9 * 86400), "costUsdTicks": 90_000_000_000, "totalTokens": 9}]}))
            fake = Path(tmp, "grok"); fake.write_text(fake_src); fake.chmod(0o755)
            env = {"GROK_HOME": tmp, "ORBIT_GROK_USAGE_BIN": str(fake)}
            with mock.patch.dict(os.environ, {**env, "FAKE_GROK": "none"}):
                u = usage.grok_usage(now)
            self.assertEqual(u["limits"], [])
            self.assertEqual(u["quota"], "$2.50 in 7 days (1.5M tokens, 1 turns)")
            with mock.patch.dict(os.environ, {**env, "FAKE_GROK": "billing"}):
                u = usage.grok_usage(now)
            self.assertEqual((u["plan"], u["limits"][0]["label"], u["limits"][0]["used"]), ("SuperGrok", "wk", 90.0))
            self.assertEqual(u["limits"][0]["resets_at"], datetime.fromisoformat("2027-01-02T15:56:36+00:00").timestamp())
            with mock.patch.dict(os.environ, {**env, "FAKE_GROK": "usage"}):
                u = usage.grok_usage(now)
            self.assertEqual((u["plan"], u["limits"][0]["label"], u["limits"][0]["used"]), ("Pro", "wk", 42.5))


class StreamTest(unittest.TestCase):
    def test_partial_messages_become_deltas(self):
        got = []
        d = ClaudeDriver(session_id="x", cwd="/tmp", model="", mode="default", emit=got.append, resume=False)
        self.assertIn("--include-partial-messages", d.command())
        d.busy = True  # (in a request: while idle, the first of them would begin a turn of its own, announced by `auto`)
        d.handle({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "thinking"}}})
        d.handle({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hmm"}}})
        d.handle({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}}})
        d.handle({"type": "stream_event", "parent_tool_use_id": "t1",
                   "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "sub"}}})
        self.assertEqual([(e.kind, e.data.get("text")) for e in got], [("thinking", ""), ("thinking", "hmm"), ("delta", "Hel")])


if __name__ == "__main__":
    unittest.main()
