"""How much of each harness's plan is used (the status bar's "Used", like the harness CLIs report it).

Claude Code: `claude -p /usage` prints the plan's windows ("Current week (all models): 94% used · resets Nov 22 at
2am (…)"); it is a local command (no model call, no cost). Codex: its app-server's `account/rateLimits/read` (the
account's windows now: Codex used anywhere, another machine, the app, the web; no model call); when that cannot answer
(no app-server, an API key), the newest token_count event's `rate_limits` in this machine's rollout files, which is
stale once Codex has been used elsewhere (the status bar said 20% with the account at 55%, 2026-12-04). agy (Antigravity): `agy -p /usage` prints its quota windows, one per line, tab-separated
("Gemini Models · Weekly Limit Remaining · 99% · 2026-12-01T04:52:00Z"); a local command too (no model call, no
conversation made). Grok: its plan's window from its agent's `_x.ai/billing` (ACP, no model call), and what its
sessions on this machine cost in the last week (its ledgers) (grok_usage). OpenCode reports nothing (no plan of its own: each provider bills).

Results are cached; a background thread refreshes them every REFRESH seconds once the page has asked.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


REFRESH = 300
# "Current session: 4% used · 17m of 5h · resets Dec 11 at 5:30pm (…)" (since 2026-12: how far into the window, between;
# before, "% used · resets …" alone): the window, the share used, and where it resets
_LINE = re.compile(r"^\s*Current ([^:]+?):\s*(\d+(?:\.\d+)?)% used(.*)$", re.I)
_RESETS = re.compile(r"·\s*resets\s*(.+?)\s*(?:·|$)", re.I)


def _label(window: str) -> str:
    """'week (all models)' → 'wk'; 'week (Fable)' → 'Fable'; 'session' → '5h'."""
    w = window.strip().lower()
    m = re.match(r"(\w+)\s*\((.+)\)", w)
    if m and m.group(2) not in ("all models", "all"):
        return window[window.index("(") + 1:window.rindex(")")].strip()
    base = m.group(1) if m else w
    return {"week": "wk", "session": "5h", "day": "day", "month": "mo"}.get(base, base)


def _resets_at(text: str, now: datetime | None = None) -> float | None:
    """'Jan 4, 2027 at 7pm (America/Los_Angeles)' (since 2026-12: with the year) / 'Nov 22 at 2am (…)' / '4:30pm' → an
    epoch: in the zone named in brackets (else local time); without a date, the next such moment."""
    m = re.search(r"\(([^()]+)\)\s*$", text or "")
    tz = None
    if m:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(m.group(1).strip())
        except Exception:  # noqa: BLE001 - not a zone name: local time
            tz = None
    now = now or datetime.now(tz)
    if tz is not None and now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    t = re.sub(r"\s*\(.*\)\s*$", "", text or "").strip().replace(" at ", " ")
    for fmt in ("%b %d, %Y %I%p", "%b %d, %Y %I:%M%p", "%B %d, %Y %I%p", "%B %d, %Y %I:%M%p", "%b %d, %Y",
                "%b %d %I%p", "%b %d %I:%M%p", "%B %d %I%p", "%B %d %I:%M%p", "%I%p", "%I:%M%p", "%b %d"):
        try:
            d = datetime.strptime(t.upper() if "%p" in fmt else t, fmt)
        except ValueError:
            continue
        if now.tzinfo is not None:
            d = d.replace(tzinfo=now.tzinfo)
        if "%Y" in fmt:
            pass
        elif "%b" in fmt or "%B" in fmt:
            d = d.replace(year=now.year)
            if d < now - timedelta(days=1):
                d = d.replace(year=now.year + 1)
        else:
            d = d.replace(year=now.year, month=now.month, day=now.day)
            if d < now:
                d += timedelta(days=1)
        return d.timestamp()
    return None


def parse_claude(text: str) -> dict[str, Any]:
    limits = []
    for line in (text or "").splitlines():
        m = _LINE.match(line)
        if m:
            r = _RESETS.search(m.group(3) or "")
            rt = r.group(1).strip() if r else ""
            limits.append({"label": _label(m.group(1)), "window": m.group(1).strip(), "used": float(m.group(2)),
                           "resets_text": rt, "resets_at": _resets_at(rt)})
    first = next((l.strip() for l in (text or "").splitlines() if l.strip()), "")
    plan = "subscription" if "subscription" in first.lower() else ("API" if "api" in first.lower() else "")
    return {"plan": plan, "limits": limits}


def claude_usage() -> dict[str, Any]:
    exe = shlex.split(os.environ.get("ORBIT_CLAUDE_USAGE_BIN") or os.environ.get("ORBIT_CLAUDE_BIN") or "claude")
    if not shutil.which(exe[0]) and not os.path.exists(exe[0]):
        return {"id": "claude", "label": "Claude", "missing": True}
    try:
        r = subprocess.run(exe + ["-p", "/usage", "--output-format", "json", "--no-session-persistence"],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=str(Path.home()))
        d = json.loads(r.stdout or "{}")
        out = parse_claude(str(d.get("result") or ""))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"id": "claude", "label": "Claude", "error": str(e)[:200], "asof": time.time(), "limits": []}
    return {"id": "claude", "label": "Claude", "asof": time.time(), **out}


def _codex_window(w: dict | None) -> dict | None:
    if not isinstance(w, dict) or w.get("used_percent") is None:
        return None
    mins = int(w.get("window_minutes") or 0)
    label = "wk" if mins == 10080 else "5h" if mins == 300 else (f"{mins // 60}h" if mins and mins % 60 == 0 else f"{mins}m")
    at = w.get("resets_at")
    if at is None and w.get("resets_in_seconds") is not None:
        at = time.time() + float(w["resets_in_seconds"])
    return {"label": label, "window": f"{mins} min", "used": float(w["used_percent"]), "resets_at": at, "resets_text": ""}


def _codex_app_window(w: dict | None) -> dict | None:  # (the app-server's names: usedPercent, windowDurationMins, resetsAt)
    if not isinstance(w, dict) or w.get("usedPercent") is None:
        return None
    return _codex_window({"used_percent": w["usedPercent"], "window_minutes": w.get("windowDurationMins"), "resets_at": w.get("resetsAt")})


def codex_account(timeout: float = 20) -> dict[str, Any] | None:
    """The account's limits from `codex app-server` (account/rateLimits/read), or None when it cannot say."""
    import select
    exe = shlex.split(os.environ.get("ORBIT_CODEX_USAGE_BIN") or os.environ.get("ORBIT_CODEX_BIN") or "codex")
    if not shutil.which(exe[0]) and not os.path.exists(exe[0]):
        return None
    try:
        p = subprocess.Popen(exe + ["app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, bufsize=1, cwd=str(Path.home()))
    except OSError:
        return None
    end = time.time() + timeout

    def ask(i: int, method: str, params: dict | None = None) -> dict | None:
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, **({"params": params} if params is not None else {})}) + "\n")
        p.stdin.flush()
        while time.time() < end:
            if not select.select([p.stdout], [], [], max(0.0, min(0.5, end - time.time())))[0]:
                continue
            line = p.stdout.readline()
            if not line:
                return None
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("id") == i:
                return d
        return None
    try:
        if not ask(1, "initialize", {"clientInfo": {"name": "orbit", "version": "0"}}):
            return None
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "initialized"}) + "\n"); p.stdin.flush()
        r = ask(2, "account/rateLimits/read")
    except (OSError, ValueError):
        return None
    finally:
        try:
            p.kill(); p.wait(timeout=3)
        except Exception:  # noqa: BLE001
            pass
        for f in (p.stdin, p.stdout):  # (its pipes too)
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass
    res = (r or {}).get("result")
    if not isinstance(res, dict):
        return None
    by = res.get("rateLimitsByLimitId") or ({"codex": res["rateLimits"]} if isinstance(res.get("rateLimits"), dict) else {})
    limits, plan, now = [], "", time.time()
    for lid, rl in sorted(by.items(), key=lambda kv: kv[0] != "codex"):  # (Codex's own first; a model's of its own after)
        if not isinstance(rl, dict):
            continue
        plan = plan or str(rl.get("planType") or "")
        for w in (_codex_app_window(rl.get("primary")), _codex_app_window(rl.get("secondary"))):
            if not w:
                continue
            if lid != "codex":
                w["label"] = f"{rl.get('limitName') or lid} {w['label']}"
            if w["resets_at"] and w["resets_at"] < now:
                w["used"], w["resets_at"] = 0.0, None
            limits.append(w)
    if not limits:
        return None
    return {"id": "codex", "label": "Codex", "plan": plan[:1].upper() + plan[1:], "limits": limits, "asof": now, "source": "account"}


def codex_usage() -> dict[str, Any]:
    acct = codex_account()
    if acct:
        return acct
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    files = sorted(glob.glob(str(home / "sessions" / "**" / "rollout-*.jsonl"), recursive=True), key=os.path.getmtime, reverse=True)
    if not files and not shutil.which("codex"):
        return {"id": "codex", "label": "Codex", "missing": True}
    for f in files[:8]:  # the newest turn that reported its limits
        last = None
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"rate_limits"' in line:
                        last = line
        except OSError:
            continue
        if not last:
            continue
        try:
            d = json.loads(last)
        except ValueError:
            continue
        rl = ((d.get("payload") or {}).get("rate_limits")) or {}
        limits = [x for x in (_codex_window(rl.get("primary")), _codex_window(rl.get("secondary"))) if x]
        now = time.time()
        for x in limits:  # a window that has reset since that turn starts again from zero
            if x["resets_at"] and x["resets_at"] < now:
                x["used"], x["resets_at"] = 0.0, None
        plan = str(rl.get("plan_type") or "")
        return {"id": "codex", "label": "Codex", "plan": plan[:1].upper() + plan[1:], "limits": limits,
                "asof": os.path.getmtime(f), "source": "local"}
    return {"id": "codex", "label": "Codex", "limits": [], "asof": time.time()}


def parse_agy(text: str) -> list[dict[str, Any]]:
    """agy's /usage lines → limits (used = 100 − remaining), the tightest first (the status bar shows the first)."""
    limits = []
    for line in (text or "").splitlines():
        f = [x.strip() for x in line.split("\t")]
        if len(f) < 3 or not f[2].endswith("%"):
            continue
        try:
            left = float(f[2].rstrip("%"))
        except ValueError:
            continue
        group = re.sub(r"\s*models?$", "", f[0], flags=re.I).replace(" and ", "/")
        win = f[1].lower()
        span = "wk" if "week" in win else "5h" if "five hour" in win or "5 hour" in win else re.sub(r"\s*limit.*$", "", f[1], flags=re.I)
        at = None
        if len(f) > 3 and f[3]:
            try:
                at = datetime.fromisoformat(f[3].replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
            if at is not None and at < 86400 * 365:  # ("1970-01-01T00:00:00Z": a window not in use, no reset)
                at = None
        used = 100.0 - left if "remaining" in win else left
        limits.append({"label": f"{group} {span}", "window": f"{f[0]}: {f[1]}", "used": round(used, 1), "resets_at": at,
                       "resets_text": ""})
    limits.sort(key=lambda x: -x["used"])
    return limits


def agy_usage() -> dict[str, Any]:
    exe = shlex.split(os.environ.get("ORBIT_AGY_USAGE_BIN") or os.environ.get("ORBIT_AGY_BIN") or "agy")
    if not shutil.which(exe[0]) and not os.path.exists(exe[0]):
        return {"id": "agy", "label": "Antigravity", "missing": True}
    try:
        r = subprocess.run(exe + ["-p", "/usage"], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL, cwd=str(Path.home()))
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"id": "agy", "label": "Antigravity", "error": str(e)[:200], "asof": time.time(), "limits": []}
    limits = parse_agy(r.stdout)
    if r.returncode != 0 and not limits:  # (2: an API key, which has no account quota)
        return {"id": "agy", "label": "Antigravity", "missing": True} if r.returncode == 2 else \
            {"id": "agy", "label": "Antigravity", "error": (r.stderr or r.stdout).strip()[:200], "asof": time.time(), "limits": []}
    return {"id": "agy", "label": "Antigravity", "asof": time.time(), "limits": limits}


GROK_DAYS = 7  # the spend Grok's own ledgers show: its sessions' turns of the last week


def _iso(t: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp() if t else None
    except ValueError:
        return None


def grok_billing(exe: list[str], timeout: float = 20) -> dict[str, Any] | None:
    """The plan's window from Grok's agent: `grok agent stdio` (ACP), initialize, then its `_x.ai/billing` extension
    ({config: {creditUsagePercent, currentPeriod: {type, start, end}}, subscription_tier}); no session, no model call.
    `grok usage --json` says the same only on Grok's daemon route (it refuses on the shell route, 2026-12). None when
    it cannot say."""
    import select
    try:
        p = subprocess.Popen([*exe, "agent", "stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, bufsize=1)
    except OSError:
        return None
    end = time.time() + timeout

    def ask(i: int, method: str, params: dict) -> dict | None:
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        while time.time() < end:
            if not select.select([p.stdout], [], [], max(0.0, end - time.time()))[0]:
                return None
            line = p.stdout.readline()
            if not line:
                return None
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("id") == i:
                return d
        return None
    try:
        if not ask(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}}):
            return None
        r = ask(2, "_x.ai/billing", {}) or {}
        return r.get("result") if isinstance(r.get("result"), dict) else None
    except (OSError, ValueError):
        return None
    finally:
        try:
            p.kill(); p.wait(timeout=5)
        except Exception:  # noqa: BLE001 - gone already
            pass


def grok_usage(now: float | None = None) -> dict[str, Any]:
    """Grok: its plan's window (grok_billing: SuperGrok's weekly credit share and when the week ends; else `grok usage
    --json` where it answers), and what this machine's Grok sessions cost in the last week. Grok keeps each session's
    ledger (`grok usage SESSION` prints it) in ~/.grok/sessions/<folder>/<id>/usage.json: turns with endedAt and
    costUsdTicks (10¹⁰ per USD). Read straight from the files: one `grok usage` per session is too slow for a few
    hundred sessions every 5 minutes."""
    now = now or time.time()
    exe = shlex.split(os.environ.get("ORBIT_GROK_USAGE_BIN") or "grok")
    home = Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")
    if not shutil.which(exe[0]) and not (home / "sessions").is_dir():
        return {"missing": True}
    limits, plan = [], ""
    b = grok_billing(exe) if shutil.which(exe[0]) else None
    cfg = (b or {}).get("config") or {}
    if cfg.get("creditUsagePercent") is not None:
        per = cfg.get("currentPeriod") or {}
        kind = str(per.get("type") or "").replace("USAGE_PERIOD_TYPE_", "").lower()
        plan = str((b or {}).get("subscription_tier") or "")
        limits.append({"label": {"weekly": "wk", "monthly": "mo", "daily": "day"}.get(kind, kind or "plan"), "window": kind or "plan",
                       "used": float(cfg["creditUsagePercent"]), "resets_at": _iso(per.get("end") or cfg.get("billingPeriodEnd")),
                       "resets_text": ""})
    else:
        try:
            r = subprocess.run([*exe, "usage", "--json"], capture_output=True, text=True, timeout=20)
            j = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
        except (OSError, subprocess.SubprocessError, ValueError):
            j = {}
        if j.get("status") == "ok" and j.get("usedPercent") is not None:
            plan = str(j.get("plan") or "")
            period = str(j.get("period") or "")
            limits.append({"label": {"weekly": "wk", "monthly": "mo"}.get(period, period or "plan"), "window": period or "plan",
                           "used": float(j["usedPercent"]), "resets_at": _iso(j.get("resetsAt")), "resets_text": ""})
    since, cost, tokens, turns = now - GROK_DAYS * 86400, 0, 0, 0
    for f in glob.glob(str(home / "sessions" / "*" / "*" / "usage.json")):
        try:
            if os.path.getmtime(f) < since:
                continue
            ts = json.loads(Path(f).read_text()).get("turns") or []
        except (OSError, ValueError):
            continue
        for t in ts:
            at = _iso(t.get("endedAt"))
            if at is not None and at >= since:
                cost += int(t.get("costUsdTicks") or 0); tokens += int(t.get("totalTokens") or 0); turns += 1
    out: dict[str, Any] = {"plan": plan, "limits": limits, "asof": now}
    if turns:
        out["quota"] = f"${cost / 1e10:,.2f} in {GROK_DAYS} days ({tokens / 1e6:,.1f}M tokens, {turns} turns)"
    elif not limits:
        out["quota"] = f"nothing in {GROK_DAYS} days"
    return out


class Usage:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {"harnesses": [], "at": 0}
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.wake = threading.Event()

    def refresh(self) -> dict[str, Any]:
        from orbit.desk.session import DRIVERS
        found = []
        for name, cls in list(DRIVERS.items()):
            try:
                x = cls.usage()
            except Exception:  # noqa: BLE001 - one harness's figures must not hide the others
                x = None
            if x and not x.get("missing"):
                found.append({"id": name, "label": cls.label, **x})
        with self.lock:
            self.data = {"harnesses": found, "at": time.time()}
            return self.data

    def get(self) -> dict[str, Any]:
        """The cached figures; the first call starts the refresher (so tests and idle backends spawn nothing)."""
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
        with self.lock:
            return self.data

    def kick(self) -> None:
        self.get()
        self.wake.set()

    def _loop(self) -> None:
        while True:
            try:
                self.refresh()
            except Exception:  # noqa: BLE001 — a broken CLI must not end the loop
                pass
            self.wake.wait(REFRESH)
            self.wake.clear()
