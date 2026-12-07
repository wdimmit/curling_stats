"""The desktop app (`curling_score.desktop`): its runs, and its server over HTTP."""

import http.client
import json
import threading
from types import SimpleNamespace

import pytest

from curling_score import timeline
from curling_score.desktop import app as app_mod
from curling_score.desktop import runs as runs_mod
from curling_score.desktop import server as server_mod
from curling_score.desktop.runs import CANCELLED, DONE, FAILED, QUEUED, RunManager

VID = "VXU9xwmugRg"
URL = f"https://www.youtube.com/watch?v={VID}&list=PLx&t=1290"


def _doc():
    shot = {"number": 1, "color": "red", "stones": [], "state_known": False,
            "missing": False, "shot_type": "unknown"}
    return {
        "schema_version": timeline.SCHEMA_VERSION,
        "source": {"video_id": VID, "url": "u", "sheet": 2, "duration_s": 1.0},
        "games": [{"index": 0, "start_s": 10.0, "end_s": 900.0,
                   "ends": [{"number": 1, "start_s": 10.0, "shots": [shot]}]}],
    }


def _info(**kw):
    return SimpleNamespace(**{"video_id": VID, "title": "Sheet 2 - Monday League",
                              "is_live": False, **kw})


class Big:
    free = 100 * 1024**3


def _manager(tmp_path, analyze=None, info=None, disk=Big):
    calls = []

    def fake_analyze(url, **kw):
        calls.append((url, kw))
        if kw.get("on_phase"):
            kw["on_phase"]("detect", 0.5, "end 3")
        return _doc()

    return RunManager(tmp_path / "runs", analyze_fn=analyze or fake_analyze,
                      fetch_info=lambda url: info or _info(),
                      cache_root=tmp_path / "cache", disk_usage=lambda p: disk,
                      device="CPU"), calls


class TestRuns:
    def test_a_link_becomes_a_queued_run_with_its_start_time(self, tmp_path):
        m, _ = _manager(tmp_path)
        run = m.submit(URL)
        assert (run.id, run.state, run.start_s) == (VID, QUEUED, 1290.0)
        assert run.url == f"https://www.youtube.com/watch?v={VID}"

    def test_a_typed_start_time_beats_the_link(self, tmp_path):
        m, _ = _manager(tmp_path)
        assert m.submit(URL, start_s=60.0).start_s == 60.0

    def test_a_link_without_a_video_is_refused(self, tmp_path):
        m, _ = _manager(tmp_path)
        with pytest.raises(ValueError):
            m.submit("https://example.com/")

    def test_a_finished_run_leaves_a_chart(self, tmp_path):
        m, calls = _manager(tmp_path)
        run = m.submit(URL, game_format="doubles")
        m.execute(run)
        assert run.state == DONE, run.error
        assert run.title == "Sheet 2 - Monday League"
        assert run.games == [{"index": 0, "start_s": 10.0, "end_s": 900.0, "ends": 1}]
        folder = m.run_dir(VID)
        for name in ("timeline.raw.json", "timeline.json", "index.html", "app.js", "run.json"):
            assert (folder / name).is_file(), name
        url, kw = calls[0]
        assert kw["game_format"] == "doubles"
        assert kw["download_attempts"] == 1
        assert kw["info"].title == run.title

    def test_progress_comes_from_on_phase(self, tmp_path):
        seen = []

        def analyze(url, on_phase, **kw):
            on_phase("download", 0.25, "12 MB")
            seen.append((m.get(VID).phase, m.get(VID).fraction, m.get(VID).message))
            return _doc()

        m, _ = _manager(tmp_path, analyze=analyze)
        m.execute(m.submit(URL))
        assert seen == [("download", 0.25, "12 MB")]

    def test_the_chart_is_trimmed_to_the_start_time(self, tmp_path, monkeypatch):
        trims = []
        real = timeline.trim_to_start
        monkeypatch.setattr(timeline, "trim_to_start",
                            lambda doc, s: trims.append(s) or real(doc, s))
        m, calls = _manager(tmp_path)
        m.execute(m.submit(URL))
        m.set_start(VID, 30.0)
        assert trims == [1290.0, 30.0]
        assert len(calls) == 1                     # not analysed again

    def test_cancel_stops_a_running_run_at_its_next_progress(self, tmp_path):
        def analyze(url, on_phase, **kw):
            m.cancel(VID)
            on_phase("detect", 0.1)
            raise AssertionError("on_phase should have raised")

        m, _ = _manager(tmp_path, analyze=analyze)
        run = m.submit(URL)
        m.execute(run)
        assert run.state == CANCELLED

    def test_cancel_takes_a_queued_run_out_of_the_queue(self, tmp_path):
        m, _ = _manager(tmp_path)
        run = m.submit(URL)
        m.cancel(VID)
        assert run.state == CANCELLED
        assert not m._queue

    def test_a_video_already_queued_is_not_queued_twice(self, tmp_path):
        m, _ = _manager(tmp_path)
        assert m.submit(URL) is m.submit(URL)
        assert list(m._queue) == [VID]

    def test_an_active_run_cannot_be_deleted(self, tmp_path):
        m, _ = _manager(tmp_path)
        m.submit(URL)
        with pytest.raises(RuntimeError):
            m.delete(VID)

    def test_delete_removes_the_folder(self, tmp_path):
        m, _ = _manager(tmp_path)
        m.execute(m.submit(URL))
        m.delete(VID)
        assert not m.run_dir(VID).exists()
        assert m.get(VID) is None

    def test_runs_survive_a_restart_and_an_unfinished_one_is_stopped(self, tmp_path):
        m, _ = _manager(tmp_path)
        m.execute(m.submit(URL))
        m.submit("https://youtu.be/hOKZoeJNTpM")
        again, _ = _manager(tmp_path)
        assert again.get(VID).state == DONE
        assert again.get("hOKZoeJNTpM").state == CANCELLED

    def test_the_worker_thread_runs_the_queue(self, tmp_path):
        done = threading.Event()

        def analyze(url, **kw):
            done.set()
            return _doc()

        m, _ = _manager(tmp_path, analyze=analyze)
        m.start()
        try:
            m.submit(URL)
            assert done.wait(10)
        finally:
            m.stop()


class TestFailures:
    def _failed(self, tmp_path, exc=None, **kw):
        def analyze(url, **_):
            raise exc

        m, _ = _manager(tmp_path, analyze=analyze, **kw)
        run = m.submit(URL)
        m.execute(run)
        assert run.state == FAILED
        return run

    def test_youtube_refusing(self, tmp_path):
        from curling_score.ingest.cache import BlockedError

        run = self._failed(tmp_path, BlockedError("Sign in to confirm you're not a bot"))
        assert "refusing downloads" in run.error
        assert "BlockedError" in run.detail

    def test_a_stream_that_is_not_a_club_composite(self, tmp_path):
        from curling_score.geometry.layout import LayoutError

        run = self._failed(tmp_path, LayoutError("expected 2 vertical bars, found 0"))
        assert "doesn't look like a curling sheet" in run.error

    def test_a_private_video(self, tmp_path):
        run = self._failed(tmp_path, RuntimeError("ERROR: [youtube] x: Private video"))
        assert "private" in run.error

    def test_a_live_stream(self, tmp_path):
        run = self._failed(tmp_path, info=_info(is_live=True))
        assert "still live" in run.error

    def test_too_little_disk(self, tmp_path):
        run = self._failed(tmp_path, disk=SimpleNamespace(free=1024**3))
        assert "Not enough free disk space" in run.error

    def test_a_cached_video_needs_no_disk(self, tmp_path):
        (tmp_path / "cache" / "videos").mkdir(parents=True)
        (tmp_path / "cache" / "videos" / f"{VID}.mp4").write_bytes(b"x")
        m, _ = _manager(tmp_path, disk=SimpleNamespace(free=0))
        run = m.submit(URL)
        m.execute(run)
        assert run.state == DONE, run.error


class TestParseStart:
    @pytest.mark.parametrize("text,want", [
        ("", None), (None, None), ("1:02:03", 3723.0), ("21:30", 1290.0),
        ("90", 90.0), ("1h2m3s", 3723.0), (75, 75.0)])
    def test_forms(self, text, want):
        assert server_mod.parse_start(text) == want

    @pytest.mark.parametrize("text", ["soon", "1:x", "1:2:3:4", -5])
    def test_nonsense_is_refused(self, text):
        with pytest.raises(ValueError):
            server_mod.parse_start(text)


def test_newer_versions():
    assert app_mod.newer("2026.12.10", "2026.12.9")
    assert not app_mod.newer("2026.12.9", "2026.12.10")
    assert not app_mod.newer("2026.12.9", "dev")
    assert not app_mod.newer("", "2026.12.9")


class TestFreeSpace:
    def test_keeps_the_running_video_and_the_detections(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CURLING_SCORE_CACHE", str(tmp_path / "cache"))
        m, _ = _manager(tmp_path)
        app = app_mod.App(tmp_path, runs=m)
        cache = tmp_path / "cache"
        for rel in (f"videos/{VID}.mp4", "videos/hOKZoeJNTpM.mp4",
                    f"proxies/{VID}.810x10x298x1060.mp4", "detections/abc.npz"):
            (cache / rel).parent.mkdir(parents=True, exist_ok=True)
            (cache / rel).write_bytes(b"x" * 10)
        m.submit(URL)
        assert app.free_space() == 10
        assert (cache / f"videos/{VID}.mp4").exists()
        assert (cache / f"proxies/{VID}.810x10x298x1060.mp4").exists()
        assert (cache / "detections/abc.npz").exists()
        assert not (cache / "videos/hOKZoeJNTpM.mp4").exists()


# -- the server, over real HTTP ----------------------------------------------

@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("CURLING_SCORE_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("YTDLP_COOKIES", raising=False)
    m, _ = _manager(tmp_path)
    app = app_mod.App(tmp_path, runs=m, device="CPU")
    httpd = server_mod.make_server(app)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield app, httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)
        monkeypatch.delenv("YTDLP_COOKIES", raising=False)


def _call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = None if body is None else json.dumps(body).encode()
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    conn.request(method, path, body=data, headers=hdrs)
    r = conn.getresponse()
    out = r.status, r.read(), dict(r.getheaders())
    conn.close()
    return out


def _api(served, method, path, body=None):
    app, port = served
    status, raw, _ = _call(port, method, path, body, {"X-App-Token": app.token})
    return status, json.loads(raw)


class TestServer:
    def test_the_home_page_carries_the_token(self, served):
        app, port = served
        status, body, _ = _call(port, "GET", "/")
        assert status == 200
        assert json.dumps(app.token).encode() in body
        assert server_mod.TOKEN_ANCHOR.encode() not in body

    def test_the_page_files_are_served(self, served):
        _, port = served
        for name in ("home.js", "home.css", "icon.svg"):
            assert _call(port, "GET", f"/app/static/{name}")[0] == 200
        assert _call(port, "GET", "/app/static/../app.py")[0] == 404

    def test_the_api_wants_the_token(self, served):
        _, port = served
        assert _call(port, "GET", "/app/api/state")[0] == 403
        assert _call(port, "POST", "/app/api/runs", {"url": URL})[0] == 403
        assert _call(port, "POST", "/app/api/runs", {"url": URL},
                     {"X-App-Token": "guess"})[0] == 403

    def test_another_host_or_origin_is_refused(self, served):
        app, port = served
        tok = {"X-App-Token": app.token}
        assert _call(port, "GET", "/app/api/state", headers={**tok, "Host": "evil.example"})[0] == 403
        assert _call(port, "POST", "/app/api/runs", {"url": URL},
                     {**tok, "Origin": "https://evil.example"})[0] == 403
        assert _call(port, "POST", "/app/api/runs", {"url": URL},
                     {**tok, "Origin": f"http://127.0.0.1:{port}"})[0] == 200

    def test_submit_and_list(self, served):
        status, body = _api(served, "POST", "/app/api/runs",
                            {"url": URL, "start": "0:05:00", "format": "fours"})
        assert status == 200
        assert (body["run"]["id"], body["run"]["start_s"], body["run"]["format"]) == \
            (VID, 300.0, "fours")
        status, state = _api(served, "GET", "/app/api/state")
        assert [r["id"] for r in state["runs"]] == [VID]
        assert state["device"] == "CPU"

    def test_a_bad_link_is_a_400(self, served):
        status, body = _api(served, "POST", "/app/api/runs", {"url": "not a link"})
        assert status == 400
        assert "YouTube" in body["error"]

    def test_an_unknown_run_is_a_404(self, served):
        assert _api(served, "POST", f"/app/api/runs/{'x' * 11}/cancel", {})[0] == 404

    def test_a_finished_chart_is_served_and_its_corrections_saved(self, served):
        app, port = served
        app.runs.execute(app.runs.submit(URL))
        status, _, headers = _call(port, "GET", f"/runs/{VID}/")
        assert status == 302 and headers["Location"] == f"/runs/{VID}/index.html"
        assert _call(port, "GET", f"/runs/{VID}/index.html")[0] == 200
        status, raw, _ = _call(port, "GET", f"/runs/{VID}/timeline.json")
        assert status == 200 and json.loads(raw)["source"]["video_id"] == VID
        patch = {"g0-e1-s1": {"color": "yellow"}}
        status, raw, _ = _call(port, "POST", f"/runs/{VID}/overrides.json", patch)
        assert status == 200, raw
        assert json.loads((app.runs.run_dir(VID) / "overrides.json").read_text()) == patch

    def test_only_chart_files_are_served(self, served):
        app, port = served
        app.runs.execute(app.runs.submit(URL))
        for name in ("run.json", "timeline.raw.json", "../settings.json"):
            assert _call(port, "GET", f"/runs/{VID}/{name}")[0] == 404, name

    def test_a_run_without_a_chart_is_a_404(self, served):
        _, port = served
        assert _call(port, "GET", f"/runs/{VID}/index.html")[0] == 404

    def test_the_hosted_api_the_viewer_calls_is_a_404(self, served):
        _, port = served
        assert _call(port, "GET", "/api/auth/config")[0] == 404

    def test_set_start_through_the_api(self, served):
        app, _ = served
        app.runs.execute(app.runs.submit(URL))
        status, body = _api(served, "POST", f"/app/api/runs/{VID}/start", {"start": "1:00"})
        assert status == 200 and body["run"]["start_s"] == 60.0

    def test_cookies_setting(self, served, tmp_path):
        import os

        status, body = _api(served, "POST", "/app/api/settings", {"cookies": str(tmp_path / "no")})
        assert status == 400
        cookies = tmp_path / "cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n")
        status, body = _api(served, "POST", "/app/api/settings", {"cookies": str(cookies)})
        assert status == 200 and os.environ["YTDLP_COOKIES"] == str(cookies)
        _api(served, "POST", "/app/api/settings", {"cookies": ""})
        assert "YTDLP_COOKIES" not in os.environ

    def test_diagnostics(self, served):
        app, port = served
        status, raw, _ = _call(port, "GET", "/app/api/diagnostics",
                               headers={"X-App-Token": app.token})
        assert status == 200 and b"Models run on: CPU" in raw
