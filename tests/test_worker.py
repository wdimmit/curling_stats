"""The worker loop, against a fake API and a fake pipeline."""

import json
from pathlib import Path

import pytest
from types import SimpleNamespace

from curling_score import weights as weights_mod
from curling_score.ingest import cache
from curling_score.ingest.source import VideoInfo
from curling_score.service import worker


class FakeApi:
    def __init__(self, jobs):
        self.jobs = list(jobs)
        self.progress_calls = []
        self.uploads = {}
        self.completed = []
        self.failed = []
        self.yielded = []
        self.claims = []

    def claim(self, worker_id, model_id, gpu, kinds=None):
        self.claims.append(kinds)
        return self.jobs.pop(0) if self.jobs else None

    def yield_job(self, job_id, worker_id):
        self.yielded.append(job_id)
        return {"ok": True}

    def progress(self, job_id, worker_id, phase, fraction, message):
        self.progress_calls.append((phase, fraction))
        return {"ok": True}

    def artifacts(self, job_id, worker_id, files, detcache):
        return {"uploads": [{"name": f["name"], "url": f"memory://{f['name']}", "headers": {}}
                            for f in files],
                "detcache_uploads": [{"digest": d["digest"], "url": f"memory://{d['digest']}",
                                      "headers": {}} for d in detcache]}

    def upload(self, url, headers, data):
        self.uploads[url] = data

    def complete(self, job_id, worker_id, payload):
        self.completed.append(payload)
        return {"ok": True}

    def fail(self, job_id, worker_id, error, kind, retry_after_s=None):
        self.failed.append((kind, error))
        return {"ok": True}


def fake_doc():
    return {"schema_version": 2, "processing_version": "p+m",
            "source": {"video_id": "VXU9xwmugRg", "sheet": 2},
            "games": [{"index": 0, "start_s": 10.0, "end_s": 6000.0, "ends": [{}, {}]}]}


def fake_info(url):
    return VideoInfo("VXU9xwmugRg", "Sheet 2", 14000.0, True, False, None, 2, "UCclub")


JOB = {"id": "j_1", "run_id": "r_1", "video_id": "VXU9xwmugRg",
       "window_start_s": None, "window_end_s": None, "sheet": None}


class TestProcessJob:
    def test_it_reads_the_wall_board(self, tmp_path):
        """The board is the only source of score, so a hosted run that skips
        it produces a game with no score at all."""
        api = FakeApi([])
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            kw["on_phase"]("detect", 0.5, "end 3")
            (tmp_path / "detections").mkdir(exist_ok=True)
            (tmp_path / "detections" / "deadbeef.npz").write_bytes(b"npz")
            return fake_doc()

        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                           fetch_info=fake_info)
        assert seen["skip_scoreboard"] is False and seen["download_attempts"] == 1
        assert seen["skip_longview"] is False, \
            "the side views must run unless a caller asks otherwise"
        assert seen["info"].video_id == "VXU9xwmugRg"
        assert json.loads(api.uploads["memory://timeline.json"])["games"][0]["index"] == 0
        assert api.uploads["memory://deadbeef"] == b"npz"
        meta = json.loads(api.uploads["memory://meta.json"])
        assert meta["games"] == [{"index": 0, "start_s": 10.0, "end_s": 6000.0, "ends": 2}]
        assert api.completed[0]["detcache_digests"] == ["deadbeef"]
        assert api.completed[0]["games"][0]["ends"] == 2
        assert (tmp_path / "out" / "r_1" / "timeline.json").is_file()
        phases = [p for p, _f in api.progress_calls]
        assert phases[0] == "download" and "upload" in phases

    def test_the_channel_picks_the_club(self, tmp_path):
        """A worker is handed only a video, so the club comes from its channel."""
        from curling_score import clubs
        seen = []

        def analyze_fn(url, **kw):
            seen.append(kw["club"])
            return fake_doc()

        def ardsley_info(url):
            return VideoInfo("uToUaZayB9o", "Friday Night League [A]", 11328.0, True, False,
                             None, None, clubs.ARDSLEY.channel_ids[0])

        for info in (fake_info, ardsley_info):
            worker.process_job(JOB, FakeApi([]), "home", root=tmp_path, weights=None,
                               out_dir=tmp_path / "out", analyze_fn=analyze_fn, fetch_info=info)
        assert seen == [clubs.GRANITE, clubs.ARDSLEY]

    def test_club_overrides_the_channel(self, tmp_path, monkeypatch):
        """A worker set up for one club whose channel carries many venues."""
        from curling_score import clubs
        seen = []

        def analyze_fn(url, **kw):
            seen.append(kw["club"])
            return fake_doc()

        monkeypatch.setenv("CLUB", "martensville")
        worker.process_job(JOB, FakeApi([]), "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=analyze_fn, fetch_info=fake_info)
        assert seen == [clubs.MARTENSVILLE]

    def test_the_window_and_sheet_reach_the_pipeline(self, tmp_path):
        api = FakeApi([])
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return fake_doc()

        job = {**JOB, "window_start_s": 19400.0, "window_end_s": 34400.0, "sheet": 4}
        worker.process_job(job, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                           fetch_info=fake_info)
        assert (seen["start_s"], seen["end_s"], seen["sheet"]) == (19400.0, 34400.0, 4)

    def test_skip_longview_reaches_the_pipeline_when_set(self, tmp_path):
        """A deployment that sets SKIP_LONGVIEW must actually turn the side
        views off -- FIX I4: the parameter used to have no caller at all."""
        api = FakeApi([])
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return fake_doc()

        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", skip_longview=True,
                           analyze_fn=analyze_fn, fetch_info=fake_info)
        assert seen["skip_longview"] is True

    def test_a_detcache_hit_is_not_reuploaded(self, tmp_path):
        det = tmp_path / "detections"
        det.mkdir()
        (det / "old.npz").write_bytes(b"old")
        api = FakeApi([])
        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=lambda url, **kw: fake_doc(),
                           fetch_info=fake_info)
        assert "memory://old" not in api.uploads

    def test_the_format_reaches_the_pipeline_and_comes_back(self, tmp_path):
        api = FakeApi([])
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return {**fake_doc(), "format": {"name": "doubles"}}

        worker.process_job({**JOB, "format": "doubles"}, api, "home", root=tmp_path,
                           weights=None, out_dir=tmp_path / "out",
                           analyze_fn=analyze_fn, fetch_info=fake_info)
        assert seen["game_format"] == "doubles"
        assert json.loads(api.uploads["memory://meta.json"])["format"] == "doubles"
        assert api.completed[0]["format"] == "doubles"

    def test_the_format_check_reaches_meta(self, tmp_path):
        check = {"ends": 6, "median_offered": 11, "placement_found": 6,
                 "placement_complete": 6, "looks_like": "doubles"}
        api = FakeApi([])
        worker.process_job({**JOB, "format": "doubles"}, api, "home", root=tmp_path,
                           weights=None, out_dir=tmp_path / "out",
                           analyze_fn=lambda url, **kw: {
                               **fake_doc(), "format": {"name": "doubles", "check": check}},
                           fetch_info=fake_info)
        meta = json.loads(api.uploads["memory://meta.json"])
        assert meta["format_check"] == check and meta["format_warning"] is None

    def test_a_format_warning_reaches_meta(self, tmp_path):
        warning = "analysed as fours, but the ends look like doubles: ..."
        api = FakeApi([])
        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out",
                           analyze_fn=lambda url, **kw: {**fake_doc(), "format_warning": warning},
                           fetch_info=fake_info)
        meta = json.loads(api.uploads["memory://meta.json"])
        assert meta["format_warning"] == warning and meta["format_check"] is None

    def test_a_claim_without_a_format_is_analysed_as_fours(self, tmp_path):
        """The API holds such a run as fours; letting the title decide could
        put a doubles document on it, which the API would then refuse."""
        api = FakeApi([])
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return fake_doc()

        assert "format" not in JOB
        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                           fetch_info=fake_info)
        assert seen["game_format"] == "fours"

    def test_a_fours_document_reports_fours(self, tmp_path):
        api = FakeApi([])
        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out",
                           analyze_fn=lambda url, **kw: fake_doc(), fetch_info=fake_info)
        assert api.completed[0]["format"] == "fours"


def _no_youtube(url):
    raise AssertionError("asked YouTube about a video already on disk")


def _cache(root, vid="VXU9xwmugRg"):
    (root / "videos").mkdir(parents=True, exist_ok=True)
    (root / "videos" / f"{vid}.mp4").write_bytes(b"mp4")


CACHED_JOB = {**JOB, "title": "10/14 - Sheet 2 - Wednesday Womens League",
              "duration_s": 16100.0, "channel_id": "UCclub"}


class TestACachedVideoIsNotAskedOfYouTube:
    """10/16 00:03: YouTube bot-checked the worker's address for two hours, and
    every job failed at its metadata call -- even reprocesses of videos the
    worker had on disk, which need nothing from YouTube at all."""

    def probe(self, path):
        from curling_score.ingest.frames import VideoProbe
        return VideoProbe(width=1920, height=1080, duration_s=16200.0, avg_fps=30.0)

    def test_its_details_come_from_the_job_and_the_file(self, tmp_path):
        _cache(tmp_path)
        api, seen = FakeApi([]), {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return fake_doc()

        worker.process_job(CACHED_JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                           fetch_info=_no_youtube, probe=self.probe)
        info = seen["info"]
        assert (info.video_id, info.title, info.duration_s, info.sheet) == (
            "VXU9xwmugRg", CACHED_JOB["title"], 16200.0, 2)
        assert api.completed[0]["channel_id"] == "UCclub"

    def test_without_a_title_it_asks(self, tmp_path):
        _cache(tmp_path)
        assert worker.cached_info(JOB, tmp_path, probe=self.probe) is None

    def test_not_on_disk_it_asks(self, tmp_path):
        assert worker.cached_info(CACHED_JOB, tmp_path, probe=self.probe) is None

    def test_a_file_that_will_not_probe_is_asked_about(self, tmp_path):
        _cache(tmp_path)

        def broken(path):
            raise OSError("moov atom not found")

        assert worker.cached_info(CACHED_JOB, tmp_path, probe=broken) is None

    def test_a_channel_it_does_not_know_is_left_out_of_complete(self, tmp_path):
        """complete keeps the run's channel when the key is absent; sent as
        None it would wipe it."""
        _cache(tmp_path)
        api = FakeApi([])
        job = {k: v for k, v in CACHED_JOB.items() if k != "channel_id"}
        worker.process_job(job, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out", analyze_fn=lambda url, **kw: fake_doc(),
                           fetch_info=_no_youtube, probe=self.probe)
        assert "channel_id" not in api.completed[0]


class TestTheClaimBody:
    """What a claim tells the API about this worker."""

    class Http:
        def __init__(self):
            self.bodies = []

        def post(self, url, headers=None, json=None, timeout=None):
            self.bodies.append(json)

            class Response:
                status_code = 204
            return Response()

    def body(self, **kw):
        http = self.Http()
        assert worker.ApiClient("http://api", "t", http=http).claim("w", "m", None,
                                                                    kinds=["live"], **kw) is None
        return http.bodies[0]

    def test_a_worker_that_can_see_the_cameras_says_so(self):
        assert self.body(cameras=True)["cameras"] is True

    def test_one_that_cannot_says_nothing(self):
        assert "cameras" not in self.body()


class TestARestartHandsBackWhatItHeld:
    """A worker that starts again hands back what the API still holds for its
    id, before anything of it claims: the old process and its work are gone."""

    class Http:
        def __init__(self):
            self.posts = []

        def post(self, url, headers=None, json=None, timeout=None):
            self.posts.append((url, json))

            class Response:
                status_code = 200
                content = b"{}"

                def raise_for_status(self):
                    pass

                def json(self):
                    return {"ok": True, "jobs": 1, "clip_jobs": 0}
            return Response()

    def test_the_client_asks_the_api(self):
        http = self.Http()
        got = worker.ApiClient("http://api", "t", http=http).release("ryzen-3080")
        assert http.posts == [("http://api/api/worker/release", {"worker_id": "ryzen-3080"})]
        assert got["jobs"] == 1

    def main(self, monkeypatch, tmp_path, release):
        events = []

        class Api:
            def __init__(self, url, token, http=None):
                pass

            def release(self, worker_id):
                events.append(("release", worker_id))
                return release()

        monkeypatch.setattr(worker, "ApiClient", Api)
        monkeypatch.setattr(worker, "build_live",
                            lambda *a, **kw: events.append(("live lane",)))
        monkeypatch.setattr(worker, "run_forever", lambda *a, **kw: events.append(("claims",)))
        model = tmp_path / "model.pt"   # resolved, never loaded: run_forever is faked
        model.write_bytes(b"x")
        for name, value in (("API_URL", "http://api"), ("WORKER_TOKEN", "t"),
                            ("WORKER_ID", "ryzen-3080"), ("WEIGHTS", str(model)),
                            ("CURLING_SCORE_CACHE", str(tmp_path))):
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("WORKER_ROLE", raising=False)
        assert worker.main([]) == 0
        return events

    def test_main_hands_back_before_the_lane_or_the_loop_claims(self, monkeypatch, tmp_path):
        # The live lane's thread starts claiming as soon as it is built.
        events = self.main(monkeypatch, tmp_path, lambda: {"ok": True, "jobs": 2})
        assert events == [("release", "ryzen-3080"), ("live lane",), ("claims",)]

    def test_a_failure_is_logged_and_the_worker_carries_on(self, monkeypatch, tmp_path,
                                                         caplog):
        def down():
            raise ConnectionError("API unreachable")

        events = self.main(monkeypatch, tmp_path, down)
        assert events == [("release", "ryzen-3080"), ("live lane",), ("claims",)]
        assert "API unreachable" in caplog.text


class TestClassifyingFailures:
    def test_blocked(self):
        assert worker.classify_error(cache.BlockedError("not a bot")) == "blocked"

    def test_a_bot_check_from_the_metadata_call_is_blocked(self):
        """yt-dlp's own DownloadError, not a BlockedError: classified transient,
        each job was retried a minute later into the same block, four times."""
        exc = RuntimeError("ERROR: [youtube] BiG6EqYrWdQ: Sign in to confirm you’re not a bot. "
                           "Use --cookies-from-browser or --cookies for the authentication.")
        assert worker.classify_error(exc) == "blocked"

    def test_too_many_requests_is_blocked(self):
        assert worker.classify_error(RuntimeError("HTTP Error 429: Too Many Requests")) == "blocked"

    def test_a_job_id_with_429_in_it_is_not(self):
        assert worker.classify_error(OSError("lease lost for j_0429abc")) == "transient"

    def test_permanent(self):
        assert worker.classify_error(RuntimeError("ERROR: Private video")) == "permanent"
        assert worker.classify_error(ValueError("could not find two panels")) == "permanent"

    def test_transient_by_default(self):
        assert worker.classify_error(OSError("connection reset")) == "transient"


class TestLoop:
    def test_one_job_then_stop(self, tmp_path, monkeypatch):
        monkeypatch.setattr(worker, "process_job",
                            lambda job, api, wid, **kw: api.complete(job["id"], wid, {}))
        api = FakeApi([JOB])
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True)
        assert len(api.completed) == 1

    def test_a_failure_is_reported_with_its_kind(self, tmp_path, monkeypatch):
        def boom(job, api, wid, **kw):
            raise cache.BlockedError("Sign in to confirm you're not a bot")
        monkeypatch.setattr(worker, "process_job", boom)
        api = FakeApi([JOB])
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True)
        assert api.failed == [("blocked", "BlockedError: Sign in to confirm you're not a bot")]

    def test_nothing_to_do_returns_when_asked_to_run_once(self, tmp_path):
        api = FakeApi([])
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True)
        assert api.completed == [] and api.failed == []


    def test_the_prune_after_a_job_ages_out_recordings(self, tmp_path, monkeypatch):
        monkeypatch.setattr(worker, "process_job",
                            lambda job, api, wid, **kw: api.complete(job["id"], wid, {}))
        calls = []
        monkeypatch.setattr(worker.prune, "prune",
                            lambda root, gb, **kw: calls.append(kw) or [])
        worker.run_forever(FakeApi([JOB]), "home", root=tmp_path, weights=None,
                           out_dir=tmp_path, cache_gb=1.0, min_free_gb=40.0,
                           recording_days=7.0, sleep=lambda s: None, once=True)
        assert calls == [{"min_free_gb": 40.0, "recording_days": 7.0}]


class TestResolveWeights:
    def test_an_explicit_setting_wins(self, tmp_path, monkeypatch):
        # A deployment must be able to pin its own model.
        pinned = tmp_path / "pinned.pt"
        pinned.write_bytes(b"x")
        monkeypatch.setenv("WEIGHTS", str(pinned))
        assert worker.resolve_weights() == str(pinned)

    @pytest.mark.parametrize("asked", ["none", "classical"])
    def test_the_colour_detector_cannot_be_asked_for(self, monkeypatch, asked):
        # User rule 2026-11-09: no model, no worker.
        monkeypatch.setenv("WEIGHTS", asked)
        with pytest.raises(weights_mod.NoModelError):
            worker.resolve_weights()

    def test_a_pinned_file_that_is_not_there_stops_the_worker(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WEIGHTS", str(tmp_path / "absent.pt"))
        with pytest.raises(FileNotFoundError, match="absent.pt"):
            worker.resolve_weights()

    def test_unset_means_the_project_default(self, monkeypatch):
        # Standardised on overhead-3 (ds17b before 2026-10-30, ds16a before 2026-10-09, ds15a before 2026-09-28, ds11a before 2026-09-23): unset used to mean the colour detector.
        monkeypatch.delenv("WEIGHTS", raising=False)
        monkeypatch.delenv("CURLING_SCORE_WEIGHTS", raising=False)
        got = worker.resolve_weights()
        assert got is not None and got.endswith("overhead-3.pt")

    def test_a_missing_default_stops_the_worker(self, tmp_path, monkeypatch):
        # It once fell back to the colour detector; now there is no fallback.
        monkeypatch.delenv("WEIGHTS", raising=False)
        monkeypatch.setenv("CURLING_SCORE_WEIGHTS", str(tmp_path / "absent.pt"))
        with pytest.raises(FileNotFoundError, match="absent.pt"):
            worker.resolve_weights()


class TestResolveSkipLongview:
    def test_unset_means_the_side_views_run(self, monkeypatch):
        monkeypatch.delenv("SKIP_LONGVIEW", raising=False)
        assert worker.resolve_skip_longview() is False

    def test_set_to_1_skips_them(self, monkeypatch):
        monkeypatch.setenv("SKIP_LONGVIEW", "1")
        assert worker.resolve_skip_longview() is True

    def test_anything_else_still_means_the_side_views_run(self, monkeypatch):
        monkeypatch.setenv("SKIP_LONGVIEW", "true")
        assert worker.resolve_skip_longview() is False


class TestProgressIsBestEffort:
    """A 30-minute job must not die because telemetry did."""

    class FlakyApi(FakeApi):
        def __init__(self, jobs, fail_times=1, exc=None):
            super().__init__(jobs)
            self.fail_times = fail_times
            self.exc = exc or TimeoutError("read timed out")

        def progress(self, *a, **kw):
            if self.fail_times > 0:
                self.fail_times -= 1
                raise self.exc
            return super().progress(*a, **kw)

    def test_a_failed_progress_post_does_not_abort_the_job(self, tmp_path):
        api = self.FlakyApi([], fail_times=2)
        worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                           out_dir=tmp_path / "out",
                           analyze_fn=lambda url, **kw: (
                               kw["on_phase"]("detect", 0.5, "end 3") or fake_doc()),
                           fetch_info=fake_info)
        assert len(api.completed) == 1, "the job should still have completed"

    def test_losing_the_job_does_stop_it(self, tmp_path):
        api = self.FlakyApi([], fail_times=1, exc=worker.Lost("not yours"))
        with pytest.raises(worker.Lost):
            worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                               out_dir=tmp_path / "out",
                               analyze_fn=lambda url, **kw: (
                                   kw["on_phase"]("detect", 0.5, "x") or fake_doc()),
                               fetch_info=fake_info)
        assert api.completed == []

    def test_a_failure_that_is_not_progress_still_fails_the_job(self, tmp_path):
        api = FakeApi([])
        def boom(url, **kw):
            raise RuntimeError("ffmpeg exploded")
        with pytest.raises(RuntimeError):
            worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                               out_dir=tmp_path / "out", analyze_fn=boom,
                               fetch_info=fake_info)


class TestStackDumpsCanBeRequested:
    def test_sigusr1_is_registered_for_a_stack_dump(self):
        """A stalled worker has to be inspectable, or a hang is unfalsifiable."""
        import faulthandler
        import signal

        worker._enable_stack_dumps()
        assert faulthandler.is_enabled()
        # Registering again is harmless and proves the handler is ours.
        faulthandler.unregister(signal.SIGUSR1)


class Live:
    """A live lane with ``steps`` units of live work, arriving after ``after``
    busy() checks -- as a stream going live partway through a recording."""

    def __init__(self, steps=0, after=0):
        self.steps, self.after, self.checks, self.stepped = steps, after, 0, 0

    def busy(self):
        self.checks += 1
        return self.checks > self.after and self.stepped < self.steps

    def step(self):
        self.stepped += 1
        return True


class TestLiveComesFirst:
    def test_live_work_is_done_before_any_recording_is_claimed(self, tmp_path):
        api, live = FakeApi([JOB]), Live(steps=3)
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True, live=live)
        assert live.stepped == 3
        assert api.claims == []           # nothing claimed while live work was waiting

    def test_with_a_live_lane_it_claims_only_recordings(self, tmp_path, monkeypatch):
        monkeypatch.setattr(worker, "process_job",
                            lambda job, api, wid, **kw: api.complete(job["id"], wid, {}))
        api = FakeApi([JOB])
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True, live=Live())
        assert api.claims == [["vod"]]

    def test_a_recording_steps_aside_when_a_stream_goes_live(self, tmp_path):
        def analyze(url, **kw):
            for i in range(10):
                kw["on_phase"]("detect", i / 10, f"end {i}")
            return fake_doc()

        api, live = FakeApi([JOB]), Live(steps=1, after=3)
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True, live=live,
                           analyze_fn=analyze, fetch_info=fake_info)
        assert api.yielded == ["j_1"]
        assert api.completed == [] and api.failed == []


class TestALostGpu:
    """A host daemon-reload takes the GPU from a running container (11/18-19:
    one worker failed 91 jobs in seconds each). It stops claiming, and exits
    for its container to be restarted with the GPU once it holds nothing."""

    @staticmethod
    def nodes(tmp_path):
        for name in ("nvidiactl", "nvidia0", "nvidia-uvm"):
            (tmp_path / name).write_bytes(b"")
        return tmp_path

    @staticmethod
    def refuse(monkeypatch, err, only=None):
        import errno as errno_mod
        real = worker.os.open

        def fake(path, flags, *a):
            if only is None or Path(path).name == only:
                raise OSError(err, errno_mod.errorcode[err], str(path))
            return real(path, flags, *a)

        monkeypatch.setattr(worker.os, "open", fake)

    def test_nodes_that_open_are_a_gpu(self, tmp_path):
        assert worker.gpu_reachable(self.nodes(tmp_path)) is True

    def test_a_node_the_cgroup_refuses_is_a_lost_gpu(self, tmp_path, monkeypatch):
        import errno as errno_mod
        self.refuse(monkeypatch, errno_mod.EPERM, only="nvidia0")
        assert worker.gpu_reachable(self.nodes(tmp_path)) is False

    def test_no_nodes_is_no_gpu_to_lose(self, tmp_path):
        assert worker.gpu_reachable(tmp_path) is None

    def test_another_error_is_not_this_and_a_restart_would_not_cure_it(self, tmp_path,
                                                                       monkeypatch):
        import errno as errno_mod
        self.refuse(monkeypatch, errno_mod.EACCES)
        assert worker.gpu_reachable(self.nodes(tmp_path)) is True

    def test_it_claims_nothing_and_stops(self, tmp_path):
        api = FakeApi([JOB])
        with pytest.raises(worker.GpuLost):
            worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                               cache_gb=1.0, sleep=lambda s: None, gpu_ok=lambda: False)
        assert api.claims == []

    def test_its_live_streams_are_seen_out_first(self, tmp_path):
        api, live = FakeApi([JOB]), Live(steps=3)
        with pytest.raises(worker.GpuLost):
            worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                               cache_gb=1.0, sleep=lambda s: None, live=live,
                               gpu_ok=lambda: False)
        assert live.stepped == 3 and api.claims == []

    def test_with_the_gpu_it_claims_as_before(self, tmp_path, monkeypatch):
        monkeypatch.setattr(worker, "process_job",
                            lambda job, api, wid, **kw: api.complete(job["id"], wid, {}))
        api = FakeApi([JOB])
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True,
                           gpu_ok=lambda: True)
        assert len(api.completed) == 1

    def test_main_exits_for_a_restart_once_the_recordings_are_kept(self, monkeypatch,
                                                                  tmp_path):
        from curling_score.live import manager as manager_mod

        events = []

        class Api:
            def __init__(self, url, token, http=None):
                pass

            def release(self, worker_id):
                return {}

        lane = SimpleNamespace(manager=SimpleNamespace(stop=lambda: events.append("stop")))

        def build_live(*a, can_claim=None, **kw):
            events.append(("lane asks", can_claim))
            return lane

        def run_forever(*a, live=None, gpu_ok=None, **kw):
            events.append(("loop asks", gpu_ok, live))
            raise worker.GpuLost("this container can no longer open the GPU")

        monkeypatch.setattr(worker, "ApiClient", Api)
        monkeypatch.setattr(worker, "build_live", build_live)
        monkeypatch.setattr(worker, "run_forever", run_forever)
        monkeypatch.setattr(manager_mod, "wait_for_keeping",
                            lambda s: events.append(("kept", s)) or True)
        model = tmp_path / "model.pt"
        model.write_bytes(b"x")
        for name, value in (("API_URL", "http://api"), ("WORKER_TOKEN", "t"),
                            ("WORKER_ID", "home-3070"), ("WEIGHTS", str(model)),
                            ("CURLING_SCORE_CACHE", str(tmp_path))):
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("WORKER_ROLE", raising=False)
        assert worker.main([]) == worker.GPU_LOST_EXIT
        assert events == [("lane asks", worker.gpu_ok), ("loop asks", worker.gpu_ok, lane),
                          "stop", ("kept", worker.KEEPING_WAIT_S)]


class TestBuildingTheLiveLane:
    def test_it_is_off_unless_asked_for(self, monkeypatch, tmp_path):
        monkeypatch.delenv("WORKER_LIVE", raising=False)
        assert worker.build_live("http://api", "t", "home", root=tmp_path,
                                 weights=None, start=False) is None

    def test_asked_for_it_follows_up_to_the_streams_configured(self, monkeypatch, tmp_path):
        from curling_score.live import lane

        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.setenv("LIVE_MAX_STREAMS", "4")
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert isinstance(got, lane.LiveLane)
        assert got.manager.max_streams == 4 and got.manager.root == tmp_path


    def test_practice_is_claimed_only_when_asked_for(self, monkeypatch, tmp_path):
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.delenv("WORKER_PRACTICE", raising=False)
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert got.manager.kinds == ("live",)
        monkeypatch.setenv("WORKER_PRACTICE", "1")
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert got.manager.kinds == ("live", "practice")

    def test_the_cameras_are_claimed_for_only_when_this_worker_can_see_them(self, monkeypatch,
                                                                            tmp_path):
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.delenv("WORKER_CAMERAS", raising=False)
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert got.manager.cameras is False
        monkeypatch.setenv("WORKER_CAMERAS", "1")
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert got.manager.cameras is True

    def test_saved_calibrations_are_kept_under_the_cache_root(self, monkeypatch, tmp_path):
        # Where `curling-score cameras-calibrate` saves them by default
        # (cache.default_root(), which main() points at the same root).
        from curling_score.live import lane

        got = {}
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.setattr(lane, "video_sessions",
                            lambda weights, **kw: got.update(kw) or (lambda s, p: None))
        worker.build_live("http://api", "t", "home", root=tmp_path, weights=None, start=False)
        assert got["cal_root"] == tmp_path

    def test_its_interrupted_trims_are_recovered_at_start(self, monkeypatch, tmp_path):
        from curling_score.cameras import trim

        got = []
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.setenv("WORKER_CAMS", str(tmp_path / "cams"))
        monkeypatch.setattr(trim, "recover_interrupted",
                            lambda kept, wid, **kw: got.append((kept, wid)) or {})
        worker.build_live("http://api", "t", "home", root=tmp_path, weights=None, start=False)
        assert got == [(tmp_path / "cams" / "kept", "home")]

    def test_a_camera_game_being_cut_is_tried_again_later(self, tmp_path):
        import json

        from curling_score.cameras import trim

        d = tmp_path / "kept" / "VID"
        d.mkdir(parents=True)
        (d / "clock.json").write_text(json.dumps(
            {"sheet": 3, "wall_started": 1.0, "clock": None, trim.PENDING: True}))
        with pytest.raises(worker.CameraFilesBusy) as got:
            worker.kept_camera_game({"video_id": "VID", "sheet": 3}, tmp_path,
                                    probe=lambda p: None)
        assert worker.classify_error(got.value) == "transient"

    def test_the_live_prune_asks_the_api_what_is_clipped(self, monkeypatch, tmp_path):
        calls = []
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.setenv("WORKER_CAMS", str(tmp_path / "cams"))
        monkeypatch.setenv("WORKER_CAMERA_DAYS", "1")
        monkeypatch.setenv("WORKER_CAMERA_MAX_DAYS", "3")
        monkeypatch.setattr(worker.prune, "prune",
                            lambda root, gb, **kw: calls.append(kw) or [])
        monkeypatch.setattr(worker.ApiClient, "clips_done",
                            lambda api, vids: {"done": {"a": True, "b": False}})
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False, cache_gb=10.0)
        got.manager.prune()
        (kw,) = calls
        assert (kw["camera_days"], kw["camera_max_days"]) == (1.0, 3.0)
        assert kw["clipped"](["a", "b"]) == {"a"}

    def test_an_unreachable_api_means_nothing_is_clipped(self, monkeypatch, tmp_path):
        calls = []
        monkeypatch.setenv("WORKER_LIVE", "1")
        monkeypatch.setenv("WORKER_CAMS", str(tmp_path / "cams"))
        monkeypatch.setattr(worker.prune, "prune",
                            lambda root, gb, **kw: calls.append(kw) or [])

        def down(api, vids):
            raise OSError("connection refused")

        monkeypatch.setattr(worker.ApiClient, "clips_done", down)
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False, cache_gb=10.0)
        got.manager.prune()
        assert calls[0]["clipped"](["a"]) == set()

    def test_the_harvest_settings_reach_the_lane(self, monkeypatch, tmp_path):
        from curling_score import fpframes

        monkeypatch.setenv("WORKER_LIVE", "1")
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False)
        assert got.fp_cap_gb == 20.0
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False, fp_harvest=fpframes.Settings(True, 5.0))
        assert got.fp_cap_gb == 5.0

    def test_the_live_lane_prunes_with_the_recording_window(self, monkeypatch, tmp_path):
        monkeypatch.setenv("WORKER_LIVE", "1")
        calls = []
        monkeypatch.setattr(worker.prune, "prune",
                            lambda root, gb, **kw: calls.append((gb, kw)) or [])
        got = worker.build_live("http://api", "t", "home", root=tmp_path, weights=None,
                                start=False, cache_gb=300.0, min_free_gb=40.0,
                                recording_days=7.0)
        got.manager.prune()
        (gb, kw), = calls
        assert callable(kw.pop("clipped"))
        assert (gb, kw) == (300.0, {"min_free_gb": 40.0, "recording_days": 7.0,
                                    "cams_root": None, "camera_days": 3.0,
                                    "camera_max_days": 3.0})


class TestTheWorkerOutlivesItsLiveLane:
    def test_a_live_step_that_raises_is_logged_and_the_loop_goes_on(self, tmp_path):
        class Raising(Live):
            def step(self):
                self.stepped += 1
                if self.stepped == 1:
                    raise RuntimeError("unexpected")
                return True

        api, live = FakeApi([]), Raising(steps=3)
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True, live=live)
        assert live.stepped == 3


class TestAFinishedRecordingIsNotThrownAway:
    def test_once_its_results_are_uploading_it_no_longer_steps_aside(self, tmp_path):
        # Live work turns up just as the recording finishes: the results are
        # already made, so they go up rather than being done again later.
        def analyze(url, **kw):
            kw["on_phase"]("detect", 0.99, "last end")
            return fake_doc()

        # busy() is asked at the loop's top, then at "download" and "detect";
        # the fourth ask -- the first upload report -- is when it turns up.
        api, live = FakeApi([JOB]), Live(steps=1, after=3)
        worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                           cache_gb=1.0, sleep=lambda s: None, once=True, live=live,
                           analyze_fn=analyze, fetch_info=fake_info)
        assert api.yielded == [] and len(api.completed) == 1


class TestFalsePositiveFrames:
    """With WORKER_FP_HARVEST on, a VOD job's analysis runs under a recorder
    and the frames it flagged are saved once the API has the results."""

    def _run(self, tmp_path, monkeypatch, fp_harvest, save=None):
        from curling_score import fpframes
        from curling_score.fpframes import record, store

        monkeypatch.setattr(fpframes, "model_ids", lambda weights, house=None: {"overhead": "o", "side": None})
        api = FakeApi([])
        events = []
        seen = {}

        def analyze_fn(url, **kw):
            seen["recorder"] = record.active()
            events.append("analyze")
            return fake_doc()

        def save_frames(recorder, **kw):
            events.append("save")
            seen["save"] = (recorder, kw)
            return 0

        orig_complete = api.complete

        def complete(*a, **kw):
            events.append("complete")
            return orig_complete(*a, **kw)

        api.complete = complete
        monkeypatch.setattr(store, "save_frames", save or save_frames)
        result = worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                                    out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                                    fetch_info=fake_info, fp_harvest=fp_harvest)
        return result, events, seen, api

    def test_with_the_switch_on_the_analysis_runs_under_a_recorder_and_frames_are_saved_after_complete(
            self, tmp_path, monkeypatch):
        from curling_score import fpframes

        result, events, seen, api = self._run(tmp_path, monkeypatch,
                                              fpframes.Settings(enabled=True))
        assert seen["recorder"] is not None
        assert seen["recorder"].video_id == JOB["video_id"]
        assert seen["recorder"].job == JOB["id"]
        assert events == ["analyze", "complete", "save"]
        recorder, kw = seen["save"]
        assert recorder is seen["recorder"]
        assert kw == {"root": tmp_path, "cap_gb": 20.0}
        assert result == {"ok": True}

    def test_with_the_switch_off_nothing_records(self, tmp_path, monkeypatch):
        from curling_score import fpframes

        for setting in (None, fpframes.Settings(False)):
            result, events, seen, api = self._run(tmp_path, monkeypatch, setting)
            assert seen["recorder"] is None
            assert "save" not in events
            assert result == {"ok": True}

    def test_a_failure_saving_frames_does_not_fail_the_job(self, tmp_path, monkeypatch):
        from curling_score import fpframes

        def boom(recorder, **kw):
            raise OSError("disk full")

        result, events, seen, api = self._run(tmp_path, monkeypatch,
                                              fpframes.Settings(enabled=True), save=boom)
        assert result == {"ok": True}
        assert len(api.completed) == 1

    def test_a_failure_building_the_recorder_runs_the_job_as_if_off(self, tmp_path, monkeypatch):
        from curling_score import fpframes
        from curling_score.fpframes import record, store

        def broken(weights, house=None):
            raise FileNotFoundError("no such weights")

        monkeypatch.setattr(fpframes, "model_ids", broken)
        saved = []
        monkeypatch.setattr(store, "save_frames", lambda *a, **kw: saved.append(1))
        seen = {}

        def analyze_fn(url, **kw):
            seen["recorder"] = record.active()
            return fake_doc()

        api = FakeApi([])
        result = worker.process_job(JOB, api, "home", root=tmp_path, weights=None,
                                    out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                                    fetch_info=fake_info,
                                    fp_harvest=fpframes.Settings(enabled=True))
        assert result == {"ok": True}
        assert seen["recorder"] is None and saved == []


# --- a camera game read again from its kept files ------------------------------------

CAMERA_JOB = {"id": "j_cv", "run_id": "r_cv", "video_id": "dbV9wuA45Z0", "kind": "camera_vod",
              "source": "cameras", "sheet": 3, "title": "11/5 - Sheet 3 - Thursday Morning",
              "format": "fours", "window_start_s": None, "window_end_s": None}
CLOCK = {"kind": "cameras", "aligned": "segment", "offset_s": -908.16, "steps": [[0.0, -908.16]]}


def kept(cams):
    d = cams / "kept" / "dbV9wuA45Z0"
    d.mkdir(parents=True)
    for role in ("house_a", "house_h", "long_a", "long_h"):
        (d / f"{role}.ts").write_bytes(b"ts")
    (d / "clock.json").write_text(json.dumps({"sheet": 3, "wall_started": 1793900701.0,
                                              "clock": CLOCK}))
    return d


class TestACameraGameReadAgain:
    def test_it_reads_the_kept_files_on_their_clock(self, tmp_path):
        d = kept(tmp_path / "cams")
        seen = {}

        def analyze_fn(url, **kw):
            seen.update(kw)
            return fake_doc()

        def no_youtube(url):
            raise AssertionError("asked YouTube")

        worker.process_job(CAMERA_JOB, FakeApi([]), "ryzen", root=tmp_path / "cache",
                           weights=None, out_dir=tmp_path / "out", analyze_fn=analyze_fn,
                           fetch_info=no_youtube, cams_root=tmp_path / "cams",
                           probe=lambda p: SimpleNamespace(duration_s=11699.0))
        feed = seen["feed"]
        assert feed.kind == "cameras" and feed.path_for("left") == d / "long_a.ts"
        assert seen["clock"] == CLOCK
        assert (seen["info"].video_id, seen["info"].duration_s) == ("dbV9wuA45Z0", 11699.0)

    def test_files_gone_fail_it_for_good_without_a_download(self, tmp_path):
        def no_youtube(url):
            raise AssertionError("asked YouTube")

        with pytest.raises(worker.CameraFilesGone) as exc:
            worker.process_job(CAMERA_JOB, FakeApi([]), "ryzen", root=tmp_path / "cache",
                               weights=None, out_dir=tmp_path / "out",
                               analyze_fn=lambda url, **kw: fake_doc(),
                               fetch_info=no_youtube, cams_root=tmp_path / "cams")
        assert "no longer kept" in str(exc.value)
        assert worker.classify_error(exc.value) == "permanent"

    def test_a_worker_that_sees_the_cameras_claims_them_too(self, monkeypatch):
        monkeypatch.setenv("WORKER_CAMERAS", "1")
        assert worker.vod_claim() == {"kinds": ["vod", "camera_vod"], "cameras": True}
        monkeypatch.setenv("WORKER_CAMERAS", "0")
        assert worker.vod_claim() == {"kinds": ["vod"]}


def test_an_idle_worker_prunes_the_cameras_hourly(tmp_path, monkeypatch):
    pruned = []

    class Lane:
        def busy(self):
            return False

        class manager:  # noqa: N801 - stands in for LiveManager
            prune = staticmethod(lambda: pruned.append(1))

    api = FakeApi([])
    monkeypatch.setattr(worker, "vod_claim", lambda: {"kinds": ["vod"]})
    worker.run_forever(api, "home", root=tmp_path, weights=None, out_dir=tmp_path,
                       cache_gb=1.0, sleep=lambda s: None, once=True, live=Lane())
    assert pruned == [1]


def test_progress_carries_extra_fields():
    sent = {}

    class Http:
        def post(self, url, headers=None, json=None, timeout=None):
            sent.update(json)
            return type("R", (), {"status_code": 200, "content": b"{}",
                                  "raise_for_status": lambda s: None,
                                  "json": lambda s: {"ok": True}})()

    api = worker.ApiClient("http://api", "t")
    api._http = Http()
    api.progress("j1", "w", "live", None, "msg", extra={"own_until": "2026-11-17T03:07:00+00:00"})
    assert sent["own_until"] == "2026-11-17T03:07:00+00:00" and sent["phase"] == "live"
