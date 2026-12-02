"""The whole suite, in parallel: each test module in a process of its own (the long UI module in shards), the longest
first, N at a time. Every test already has its own temporary state, data and port, so processes do not meet.

    uv run --with playwright python tests/run_parallel.py            # -j: half the CPUs (at least 2)
    uv run --with playwright python tests/run_parallel.py -j 6 -k ui # only the units whose name has "ui"

Each unit's output goes to <logs>/<unit>.log (default /tmp/orbit-tests); the failures, with their tracebacks, are
gathered in <logs>/all.log; a table of units by time ends the run. Exit 1 if any test failed. Times are kept in
~/.cache/orbit-tests/durations.json so the next run starts the longest units first.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARDS = {"test_ui_smoke": 6, "test_harness_server": 3, "test_live": 2}  # module → shards (its tests split evenly, in file order)
CACHE = Path.home() / ".cache" / "orbit-tests" / "durations.json"


def units(filter_: str | None) -> list[tuple[str, list[str]]]:
    """(unit name, the test ids or module it runs)."""
    out = []
    for f in sorted(HERE.glob("test_*.py")):
        mod = f.stem
        n = SHARDS.get(mod)
        if n:
            sys.path.insert(0, str(HERE))
            ids = [t.id() for t in iter_tests(unittest.defaultTestLoader.loadTestsFromName(mod))]
            size = -(-len(ids) // n)
            out += [(f"{mod}#{i + 1}", ids[i * size:(i + 1) * size]) for i in range(n) if ids[i * size:(i + 1) * size]]
        else:
            out.append((mod, [mod]))
    return [u for u in out if not filter_ or filter_ in u[0]]


def iter_tests(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from iter_tests(t)
        else:
            yield t


def run(name: str, ids: list[str], logs: Path) -> dict:
    t0 = time.monotonic()
    log = logs / f"{name.replace('#', '-')}.log"
    with log.open("w") as fh:
        rc = subprocess.run([sys.executable, "-m", "unittest", *ids], cwd=HERE, stdout=fh, stderr=subprocess.STDOUT).returncode
    text = log.read_text(errors="replace")
    ran = re.search(r"^Ran (\d+) tests? in", text, re.M)
    bad = re.findall(r"^(?:ERROR|FAIL): .*$", text, re.M)
    return {"name": name, "rc": rc, "secs": time.monotonic() - t0, "ran": int(ran.group(1)) if ran else 0, "bad": bad, "log": log}


def failures(text: str) -> str:
    """The failure sections of a unittest log (from the first ===== to the summary)."""
    i = text.find("=" * 70)
    j = text.rfind("-" * 70)
    return text[i:j].strip() if i >= 0 and j > i else ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-j", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    ap.add_argument("-k", help="only units whose name contains this")
    ap.add_argument("--logs", default="/tmp/orbit-tests")
    a = ap.parse_args()
    logs = Path(a.logs)
    logs.mkdir(parents=True, exist_ok=True)
    for old in logs.glob("*.log"):
        old.unlink()
    known = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    todo = sorted(units(a.k), key=lambda u: -known.get(u[0], 30.0))
    t0 = time.monotonic()
    print(f"{len(todo)} units, {a.j} at a time; logs in {logs}", flush=True)
    results = []
    with ThreadPoolExecutor(a.j) as pool:
        futs = [pool.submit(run, n, ids, logs) for n, ids in todo]
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            mark = "ok  " if r["rc"] == 0 else "FAIL"
            print(f"{mark} {r['name']:<34} {r['ran']:>4} tests {r['secs']:>6.1f} s", flush=True)
    wall = time.monotonic() - t0
    known.update({r["name"]: round(r["secs"], 1) for r in results})
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(known, indent=1, sort_keys=True))
    bad = [r for r in results if r["rc"] != 0]
    with (logs / "all.log").open("w") as fh:
        for r in bad:
            fh.write(f"##### {r['name']} ({r['log']})\n{failures(r['log'].read_text(errors='replace')) or r['log'].read_text(errors='replace')[-4000:]}\n\n")
    total = sum(r["ran"] for r in results)
    print(f"\nRan {total} tests in {wall:.0f} s wall ({sum(r['secs'] for r in results):.0f} s of work, {a.j} at a time)")
    for r in sorted(results, key=lambda r: -r["secs"])[:8]:
        print(f"  {r['secs']:>6.1f} s  {r['name']}")
    if bad:
        print("FAILED: " + ", ".join(r["name"] for r in bad))
        for r in bad:
            for b in r["bad"]:
                print(f"  {b}")
        print(f"tracebacks: {logs / 'all.log'}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
