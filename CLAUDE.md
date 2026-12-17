# Orbit

## Tests

- Several modules, or all of `test_ui_smoke.py`: `uv run --with playwright python tests/run_parallel.py` (`-k ui_smoke` for the UI alone: about 3.5 min, 4 at a time, against 10 serially). Failures with tracebacks: `/tmp/orbit-tests/all.log`.
- One test or a few: `uv run --with playwright python -m unittest discover -s tests -p FILE -k NAME`.
