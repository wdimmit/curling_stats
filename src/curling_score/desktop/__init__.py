"""The Windows desktop app: paste a YouTube link, get the chart.

For other clubs and curlers who will not set up Python or Docker. It runs the
same pipeline as the hosted worker (`analyze.analyze`) on the person's own PC,
one finished video at a time, and shows the result in the same viewer, opened
in their default browser from a loopback server. The models run as ONNX on
any GPU DirectML can drive, or the CPU (`detect/ortbackend.py`).

- `app` -- start-up: paths, bundled tools, logging, the tray icon, updates.
- `runs` -- the queue of runs and the worker thread that analyses them.
- `server` -- the home page, its API, and each run's chart.
- `pages/` -- the home page itself (static, no build step).

Packaging lives in ``packaging/windows/``.
"""
