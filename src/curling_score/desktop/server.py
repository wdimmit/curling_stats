"""The desktop app's web server: the home page, its small API, and each chart.

Loopback only, on a port picked at start-up. Three kinds of path:

- ``/`` and ``/app/static/…``: the home page (`pages/`), where a link is pasted
  and runs are listed.
- ``/app/api/…``: what the home page calls. Each request must carry the
  token the page was served with in an ``X-App-Token`` header. A web page on
  another site can make a browser send a plain POST to loopback, but not one
  with a custom header (that needs a CORS preflight, which this server never
  grants), so the token keeps other sites from starting or deleting runs.
- ``/runs/<video id>/…``: a finished run's chart, served by the viewer's own
  handler from the run's folder -- the same files and the same
  ``overrides.json`` save as ``curling-score serve``.

The viewer also calls the hosted site's ``/api/…`` (teams, flags, sign-in);
here those answer 404 and the page carries on without them, as it does under
``curling-score serve``.
"""
from __future__ import annotations

import functools
import http.server
import json
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from curling_score.viewer import ASSETS, OVERRIDES, ViewerHandler

log = logging.getLogger(__name__)

PAGES = Path(__file__).parent / "pages"
STATIC = {"home.js": "text/javascript", "home.css": "text/css",
          "icon.svg": "image/svg+xml"}
TOKEN_ANCHOR = "<!--TOKEN-->"
RUN_RE = re.compile(r"^/runs/([A-Za-z0-9_-]{11})(/.*)?$")
API_RE = re.compile(r"^/app/api/runs/([A-Za-z0-9_-]{11})/(cancel|rerun|delete|start)$")
MAX_API_BODY = 64 * 1024
CHART_FILES = frozenset(ASSETS) | {"timeline.json", OVERRIDES}


class DesktopHandler(ViewerHandler):
    """The viewer's handler, pointed at a run's folder per request."""

    def __init__(self, *args, app, **kwargs):
        self.app = app
        super().__init__(*args, directory=str(app.runs.root), **kwargs)

    # -- guards ---------------------------------------------------------------

    def _origin_ok(self) -> bool:
        """The request is addressed to this server, from a page of this server.

        The Host check stops DNS rebinding (another site's name pointed at
        127.0.0.1); the Origin check stops another site's page posting here.
        """
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{a}" for a in allowed}

    def _token_ok(self) -> bool:
        return self.headers.get("X-App-Token") == self.app.token

    # -- GET ------------------------------------------------------------------

    def do_GET(self):  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "forbidden"})
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            return self._home()
        if path.startswith("/app/static/"):
            return self._static(path.rsplit("/", 1)[-1])
        if path == "/app/api/ping":
            return self._json(200, {"ok": True, "app": "curling-score"})
        if path.startswith("/app/api/"):
            if not self._token_ok():
                return self._json(403, {"ok": False, "error": "bad token"})
            if path == "/app/api/state":
                return self._json(200, self.app.state())
            if path == "/app/api/diagnostics":
                return self._text(200, self.app.diagnostics())
            return self._json(404, {"ok": False, "error": "unknown path"})
        m = RUN_RE.match(path)
        if m:
            return self._run_file(m.group(1), m.group(2) or "/", super().do_GET)
        return self._json(404, {"ok": False, "error": "not found"})

    def do_HEAD(self):  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "forbidden"})
        m = RUN_RE.match(urlsplit(self.path).path)
        if m:
            return self._run_file(m.group(1), m.group(2) or "/", super().do_HEAD)
        self.send_response(404)
        self.end_headers()

    def _home(self):
        page = (PAGES / "index.html").read_text(encoding="utf-8")
        page = page.replace(TOKEN_ANCHOR,
                            f"<script>window.APP_TOKEN={json.dumps(self.app.token)};</script>", 1)
        self._text(200, page, "text/html; charset=utf-8")

    def _static(self, name: str):
        kind = STATIC.get(name)
        if kind is None:
            return self._json(404, {"ok": False, "error": "not found"})
        body = (PAGES / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _run_file(self, run_id: str, rest: str, then):
        directory = self.app.runs.run_dir(run_id)
        if not (directory / "timeline.json").is_file():
            return self._json(404, {"ok": False, "error": "this run has no chart yet"})
        if rest == "/":
            self.send_response(302)
            self.send_header("Location", f"/runs/{run_id}/index.html")
            self.end_headers()
            return None
        # Only the files a chart is made of: no listings, nothing else in the folder.
        if rest.lstrip("/") not in CHART_FILES:
            return self._json(404, {"ok": False, "error": "not found"})
        self.directory = str(directory)
        query = urlsplit(self.path).query
        self.path = rest + (f"?{query}" if query else "")
        return then()

    # -- POST -----------------------------------------------------------------

    def do_POST(self):  # noqa: N802
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error": "forbidden"})
        path = urlsplit(self.path).path
        m = RUN_RE.match(path)
        if m and m.group(2) == "/overrides.json":
            # The viewer's save, handled as `curling-score serve` handles it.
            return self._run_file(m.group(1), "/overrides.json", super().do_POST)
        if not path.startswith("/app/api/"):
            return self._json(404, {"ok": False, "error": "unknown path"})
        if not self._token_ok():
            return self._json(403, {"ok": False, "error": "bad token"})
        try:
            body = self._body()
        except ValueError as exc:
            return self._json(400, {"ok": False, "error": str(exc)})
        try:
            return self._json(200, {"ok": True, **(self._api(path, body) or {})})
        except KeyError:
            return self._json(404, {"ok": False, "error": "no such run"})
        except (ValueError, RuntimeError) as exc:
            return self._json(400, {"ok": False, "error": str(exc)})

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValueError("bad length") from exc
        if length > MAX_API_BODY:
            raise ValueError("too large")
        if not length:
            return {}
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("expected an object")
        return data

    def _api(self, path: str, body: dict) -> dict | None:
        app, runs = self.app, self.app.runs
        if path == "/app/api/runs":
            run = runs.submit(str(body.get("url") or ""), parse_start(body.get("start")),
                              body.get("format") or None, body.get("club") or None)
            return {"run": run.to_json()}
        m = API_RE.match(path)
        if m:
            run_id, action = m.groups()
            if action == "cancel":
                return {"run": runs.cancel(run_id).to_json()}
            if action == "rerun":
                return {"run": runs.rerun(run_id).to_json()}
            if action == "delete":
                runs.delete(run_id)
                return None
            return {"run": runs.set_start(run_id, parse_start(body.get("start"))).to_json()}
        if path == "/app/api/settings":
            return {"settings": app.update_settings(body)}
        if path == "/app/api/free-space":
            return {"freed_bytes": app.free_space()}
        if path == "/app/api/quit":
            app.quit_soon()
            return None
        raise KeyError(path)

    # -- replies --------------------------------------------------------------

    def _text(self, status: int, text: str, kind: str = "text/plain; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)


def parse_start(value) -> float | None:
    """A game start time as typed: ``1:02:03``, ``62:03``, ``3723``, ``1h2m3s``.
    Blank is None (no trim)."""
    from curling_score.ingest import source

    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < 0:
            raise ValueError("a start time can't be negative")
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if ":" in text:
        parts = text.split(":")
        if len(parts) > 3 or not all(p.strip().isdigit() for p in parts):
            raise ValueError(f"not a time: {text!r} (try 1:05:30)")
        seconds = 0
        for part in parts:
            seconds = seconds * 60 + int(part)
        return float(seconds)
    parsed = source.parse_time(text)
    if parsed is None:
        raise ValueError(f"not a time: {text!r} (try 1:05:30)")
    return parsed


def make_server(app, port: int = 0) -> http.server.ThreadingHTTPServer:
    handler = functools.partial(DesktopHandler, app=app)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server
