"""The processing worker: the one machine that touches video bytes.

Runs at home, on a residential connection, behind no open ports. It asks the
API for work, does it with the ordinary pipeline, uploads the results straight
to the bucket, and tells the API it is done. Everything it needs to be
restarted safely is already true of the pipeline: caches make a repeated run
cheap, and the API's lease makes an abandoned one reappear.
"""

import errno
import json
import logging
import os
import socket
import sys
import time
from pathlib import Path

from curling_score import analyze as analyze_mod, clubs, fpframes, timeline, version
from curling_score.fpframes import record, store
from curling_score.ingest import cache, prune, source

log = logging.getLogger("curling_score.worker")

POLL_BUSY_S = 10.0    # after a job, look again soon: a league night queues five
# An idle worker prunes the kept camera games this often (run_forever).
CAMERA_PRUNE_S = 3600.0
POLL_IDLE_S = 30.0    # otherwise stay well inside Firestore's free read quota
HEARTBEAT_S = 60.0    # how often an idle worker says it is alive
PROGRESS_MIN_GAP_S = 5.0
# With live streams in hand but nothing of theirs ready, look again this soon:
# the next end settles on the recording's clock, not the queue's.
LIVE_IDLE_S = 5.0
UPLOAD_TIMEOUT_S = 600.0
# Short, because a progress post that is not answered promptly has already
# failed at its job of being timely, and the next one is seconds away.
PROGRESS_TIMEOUT_S = 15.0
# A worker that can no longer open the GPU exits with this, once it holds
# nothing, for its container to be restarted (gpu_reachable).
GPU_LOST_EXIT = 3
# How long that exit waits for recordings still being kept.
KEEPING_WAIT_S = 900.0


class Lost(Exception):
    """The API says this job is no longer ours; stop working on it."""


class GpuLost(Exception):
    """This container can no longer open the GPU (gpu_reachable)."""


class Yield(Exception):
    """A live stream needs the GPU: hand this recording back and come back to it."""


def _yielded(exc: BaseException) -> bool:
    """Whether ``exc`` is, or was caused by, a Yield -- yt-dlp may wrap one
    raised from inside its progress hook."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, Yield):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


class ApiClient:
    def __init__(self, base_url: str, token: str, http=None):
        import httpx

        self.base = base_url.rstrip("/")
        self._http = http or httpx.Client(timeout=60.0)
        self._headers = {"Authorization": f"Bearer {token}"}

    def _post(self, path, payload, timeout=None):
        r = self._http.post(f"{self.base}{path}", json=payload,
                            headers=self._headers, timeout=timeout)
        if r.status_code == 409:
            raise Lost(r.text)
        r.raise_for_status()
        return r.json() if r.content else None

    def claim(self, worker_id, model_id, gpu, kinds=None, cameras=False):
        """``cameras``: this worker can see the club's cameras, so it may be
        handed a camera practice job (WORKER_CAMERAS=1); it is said only when
        true, so an older API reads the same body it always did."""
        body = {"worker_id": worker_id, "version": version.PIPELINE_VERSION,
                "model_id": model_id, "gpu": gpu}
        if kinds is not None:
            body["kinds"] = list(kinds)
        if cameras:
            body["cameras"] = True
        r = self._http.post(f"{self.base}/api/worker/claim", headers=self._headers,
                            json=body)
        if r.status_code == 204:
            return None
        if r.status_code == 409:
            raise RuntimeError(f"model mismatch: {r.text}")
        r.raise_for_status()
        return r.json()["job"]

    def progress(self, job_id, worker_id, phase, fraction, message, extra=None):
        """Report where the job has got to. Best-effort by contract.

        A progress post is telemetry: it moves a bar on a page and pushes the
        lease out. Losing one is not a reason to abandon half an hour of work,
        so the caller is expected to swallow network failures -- and the lease
        is the backstop, since a worker that has genuinely stopped talking
        stops renewing it and the job is requeued.

        Only 409 propagates: that is the server saying the job is no longer
        ours, which is a real instruction to stop.
        """
        return self._post(f"/api/worker/jobs/{job_id}/progress",
                          {"worker_id": worker_id, "phase": phase,
                           "fraction": fraction, "message": message, **(extra or {})},
                          timeout=PROGRESS_TIMEOUT_S)

    def artifacts(self, job_id, worker_id, files, detcache):
        return self._post(f"/api/worker/jobs/{job_id}/artifacts",
                          {"worker_id": worker_id, "files": files, "detcache": detcache})

    def upload(self, url, headers, data: bytes):
        if url.startswith("memory://"):
            return  # a test store; the test writes the bytes itself
        # A signed bucket URL carries its own authorisation; an upload routed
        # back through our API needs the worker token.
        if url.startswith(self.base):
            headers = {**headers, **self._headers}
        r = self._http.put(url, content=data, headers=headers, timeout=UPLOAD_TIMEOUT_S)
        r.raise_for_status()

    def complete(self, job_id, worker_id, payload):
        return self._post(f"/api/worker/jobs/{job_id}/complete",
                          {"worker_id": worker_id, **payload})

    def yield_job(self, job_id, worker_id):
        return self._post(f"/api/worker/jobs/{job_id}/yield", {"worker_id": worker_id})

    def publish(self, job_id, worker_id, payload):
        return self._post(f"/api/worker/jobs/{job_id}/publish",
                          {"worker_id": worker_id, **payload})

    def fail(self, job_id, worker_id, error, kind, retry_after_s=None):
        return self._post(f"/api/worker/jobs/{job_id}/fail",
                          {"worker_id": worker_id, "error": error, "kind": kind,
                           "retry_after_s": retry_after_s})

    def release(self, worker_id):
        """Hand back whatever the API still holds for ``worker_id``; at
        startup, before the first claim (release_held)."""
        return self._post("/api/worker/release", {"worker_id": worker_id},
                          timeout=PROGRESS_TIMEOUT_S)

    # The clips worker's queue (service/clipworker.py).
    def claim_clips(self, worker_id, mode="ask"):
        r = self._http.post(f"{self.base}/api/worker/clips/claim", headers=self._headers,
                            json={"worker_id": worker_id, "version": version.PIPELINE_VERSION,
                                  "mode": mode})
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return r.json()["job"]

    def clip_progress(self, job_id, worker_id):
        return self._post(f"/api/worker/clips/{job_id}/progress", {"worker_id": worker_id},
                          timeout=PROGRESS_TIMEOUT_S)

    def clip_artifacts(self, job_id, worker_id, files):
        return self._post(f"/api/worker/clips/{job_id}/artifacts",
                          {"worker_id": worker_id, "files": files})

    def clip_complete(self, job_id, worker_id, rocks):
        return self._post(f"/api/worker/clips/{job_id}/complete",
                          {"worker_id": worker_id, "rocks": rocks})

    def clip_fail(self, job_id, worker_id, error):
        return self._post(f"/api/worker/clips/{job_id}/fail",
                          {"worker_id": worker_id, "error": error})

    def clips_done(self, video_ids) -> dict:
        """Which kept camera games have had every delivery clipped."""
        r = self._http.get(f"{self.base}/api/worker/clips/done", headers=self._headers,
                           params={"videos": ",".join(video_ids)}, timeout=PROGRESS_TIMEOUT_S)
        r.raise_for_status()
        return r.json()

    def clip_later(self, job_id, worker_id, reason):
        return self._post(f"/api/worker/clips/{job_id}/later",
                          {"worker_id": worker_id, "reason": reason})

    def clip_hold(self, job_id, worker_id, reason):
        return self._post(f"/api/worker/clips/{job_id}/hold",
                          {"worker_id": worker_id, "reason": reason})


def release_held(api, worker_id: str) -> None:
    """At startup, before anything claims: hand back the jobs the API still
    holds for this worker's id. The process that held them is gone, and its
    work with it; left alone, each stays leased to it for up to LEASE_S (ten
    minutes), and a camera watch loses every throw in that gap. Worker ids
    are stable across restarts (WORKER_ID), so these are this worker's own.
    A failure is logged and the worker carries on: the leases still run out."""
    try:
        got = api.release(worker_id) or {}
    except Exception as exc:  # noqa: BLE001 - the API may be down; the leases are the backstop
        log.warning("could not hand back what %s held before starting: %s", worker_id, exc)
        return
    if got.get("jobs") or got.get("clip_jobs"):
        log.info("handed back %s job(s) and %s clip job(s) %s held before starting",
                 got.get("jobs", 0), got.get("clip_jobs", 0), worker_id)


def classify_error(exc: BaseException) -> str:
    """Which kind of failure this is, which decides whether and when to retry.

    A bot check is "blocked" wherever it came from. The metadata call raises
    yt-dlp's own error, not a BlockedError, and read as transient each job went
    back into the same block a minute later (10/16, four tries apiece)."""
    if isinstance(exc, cache.BlockedError):
        return "blocked"
    text = f"{type(exc).__name__}: {exc}".lower()
    if cache.is_blocked_message(text):
        return "blocked"
    permanent = ("private video", "video unavailable", "removed", "no panels",
                 "could not find two panels", "members-only", "no youtube video id",
                 "not a youtube", "no longer kept")
    if any(p in text for p in permanent):
        return "permanent"
    return "transient"


def _snapshot(det_dir: Path) -> dict:
    if not det_dir.is_dir():
        return {}
    return {p.name: p.stat().st_mtime_ns for p in det_dir.glob("*.npz")}


def gpu_name() -> str | None:
    try:
        import torch

        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001
        pass
    return None


def gpu_reachable(dev: Path = Path("/dev")) -> bool | None:
    """Whether this container can still open the GPU's device nodes.

    False when opening one is refused with EPERM: the container's device
    cgroup no longer lets it in. A host ``systemctl daemon-reload`` does that
    to a running container under Docker's systemd cgroup driver -- snapd and
    apt-daily-upgrade both reload -- because the devices ``--gpus`` adds come
    from the nvidia hook, not the container's spec, and systemd re-applies the
    spec without them (so does ``docker update``). A process that already had
    a CUDA context carries on; anything that opens the GPU afterwards fails
    ("CUDA-capable device(s) is/are busy or unavailable", "Failed to
    initialize NVML"). A worker that had not opened it yet then fails every
    job it claims within seconds, so it claims more than a healthy one: 91
    jobs, nine sheets, on 2026-11-18/19. Restarting the container brings the
    devices back.

    None where there are no nvidia device nodes: no GPU here, nothing to
    check. Any other error opening one is not this, and a restart would not
    cure it, so it does not count."""
    nodes = [p for p in (dev / "nvidiactl", *sorted(dev.glob("nvidia[0-9]*"))) if p.exists()]
    if not nodes:
        return None
    for node in nodes:
        try:
            os.close(os.open(node, os.O_RDWR))
        except OSError as exc:
            if exc.errno == errno.EPERM:
                return False
    return True


def gpu_ok() -> bool:
    """Whether to claim work: unless this container has lost its GPU."""
    return gpu_reachable() is not False


class CameraFilesGone(Exception):
    """A camera game asked to be read again after its files were pruned."""


class CameraFilesBusy(Exception):
    """A camera game asked to be read again while its kept files are still
    being cut where its stream began (cameras/trim.PENDING): tried again."""


def vod_claim() -> dict:
    """What the recordings loop claims: recordings, and camera games read
    again where this worker can see the cameras' kept files (WORKER_CAMERAS=1)."""
    if os.environ.get("WORKER_CAMERAS") == "1":
        return {"kinds": ["vod", "camera_vod"], "cameras": True}
    return {"kinds": ["vod"]}


def kept_camera_game(job: dict, cams_root, probe=None):
    """``(feed, info, clock)`` of a camera game's kept files, for reading it
    again; CameraFilesGone once they are pruned -- never a download: the
    run's YouTube reprocess is the way back then."""
    import json

    from curling_score.feeds.cameras import camera_feed

    if probe is None:
        from curling_score.ingest.frames import probe
    vid = job["video_id"]
    d = Path(cams_root) / "kept" / vid if cams_root else None
    if d is None or not (d / "clock.json").is_file():
        raise CameraFilesGone(f"the camera files of {vid} are no longer kept")
    kept = json.loads((d / "clock.json").read_text())
    from curling_score.cameras import trim

    if kept.get(trim.PENDING):
        raise CameraFilesBusy(f"the camera files of {vid} are still being cut; try again soon")
    sheet = int(job.get("sheet") or kept["sheet"])
    feed = camera_feed(d, sheet)
    duration = float(probe(feed.path_for("left")).duration_s)
    info = source.VideoInfo(
        video_id=vid, title=job.get("title") or vid, duration_s=duration, was_live=True,
        is_live=False, upload_date=None, sheet=sheet, channel_id=job.get("channel_id"))
    return feed, info, kept.get("clock")


def cached_info(job: dict, root: Path, probe=None) -> source.VideoInfo | None:
    """The video's details without asking YouTube, or None to ask.

    A video already on disk needs nothing from YouTube: its title is the run's
    (the claim sends it) and its length is the file's. 10/16 00:03, YouTube
    bot-checked the worker's address for two hours, and reprocesses of cached
    videos failed at their metadata call all the same. The file is read for
    the length rather than the run trusted, because the file is what gets
    analysed; one that will not read is asked about the usual way.
    """
    if probe is None:
        from curling_score.ingest.frames import probe
    title = job.get("title")
    vid = source.video_id(job["video_id"])
    if not title or not cache.is_cached(vid, root):
        return None
    try:
        duration = probe(cache.video_path(vid, root)).duration_s
    except Exception as exc:  # noqa: BLE001 - any unreadable file: ask YouTube
        log.warning("cached %s will not probe (%s); asking YouTube", vid, exc)
        return None
    if not duration:
        return None
    return source.VideoInfo(
        video_id=vid, title=title, duration_s=float(duration), was_live=False,
        is_live=False, upload_date=None, sheet=source.sheet_from_title(title),
        channel_id=job.get("channel_id"))


def process_job(job: dict, api: ApiClient, worker_id: str, *, root: Path,
                weights: str | None, out_dir: Path, skip_longview: bool = False,
                analyze_fn=None, fetch_info=source.fetch_info,
                clock=time.monotonic, should_yield=None, probe=None,
                fp_harvest: fpframes.Settings | None = None, cams_root=None) -> dict:
    """Run one job end to end. Raises on failure; the caller reports it.

    ``should_yield`` is asked at every progress report, and a yes raises
    Yield: a live stream has started and needs the GPU. The detection cache
    keeps every end already done, so coming back costs little.

    With ``fp_harvest`` enabled the analysis runs under a recorder of the
    pipeline's own false-positive checks, and the frames it flagged are saved
    after the API has the results. Nothing from that may fail the job.
    """
    analyze_fn = analyze_fn or analyze_mod.analyze
    url = source.canonical_url(job["video_id"])
    last = {"t": -1e9}
    timings = {}
    t_start = clock()

    def on_phase(name, fraction, message=None):
        # Not once the results are going up: they are made, and handing the
        # job back now would only mean making them again.
        if name != "upload" and should_yield is not None and should_yield():
            raise Yield(f"live work waiting, at {name}")
        t = clock()
        timings.setdefault(name, {"first_s": round(t - t_start, 1)})
        timings[name]["last_s"] = round(t - t_start, 1)
        if fraction < 1.0 and t - last["t"] < PROGRESS_MIN_GAP_S:
            return
        last["t"] = t
        try:
            api.progress(job["id"], worker_id, name, float(fraction), message)
        except Lost:
            raise                      # the server has given the job away
        except Exception as exc:       # noqa: BLE001 - any network trouble
            # Telemetry, not correctness. A timeout here once cost a job that
            # had just finished a three-minute download and was otherwise fine.
            log.warning("progress (%s %.2f) not delivered: %s", name, fraction, exc)

    on_phase("download", 0.0, "checking the video")
    camera_kw = {}
    if job.get("kind") == "camera_vod":
        cams_root = cams_root or os.environ.get("WORKER_CAMS")
        feed, info, clock_ = kept_camera_game(job, cams_root, probe)
        camera_kw = {"feed": feed, "clock": clock_}
        log.info("job %s: %s read again from its cameras' kept files", job["id"], info.video_id)
    else:
        info = cached_info(job, root, probe)
        if info is None:
            info = fetch_info(url)
        else:
            log.info("job %s: %s is cached; not asking YouTube", job["id"], info.video_id)
    det_dir = root / "detections"
    before = _snapshot(det_dir)

    recorder = None
    if fp_harvest is not None and fp_harvest.enabled:
        try:
            from curling_score import weights as weights_mod

            recorder = record.Recorder(
                info.video_id,
                models=fpframes.model_ids(weights, weights_mod.receiving_for(weights)),
                pipeline=version.PIPELINE_VERSION, job=job["id"], title=info.title)
        except Exception:  # noqa: BLE001 - a harvest problem must not cost the job
            log.exception("job %s: false-positive recorder not started", job["id"])

    # The API decides the format and checks it on complete. A claim without
    # one is an API from before formats, which holds every run as fours; the
    # title must not overrule that.
    with record.recording(recorder):
        doc = analyze_fn(
            url, root=root, weights=weights, info=info,
            start_s=job.get("window_start_s"), end_s=job.get("window_end_s"),
            sheet=job.get("sheet"), game_format=job.get("format") or "fours",
            skip_scoreboard=False,
            skip_longview=skip_longview, on_phase=on_phase,
            download_attempts=1, club=_club(info.channel_id), **camera_kw,
        )
    run_dir = out_dir / job["run_id"]
    analyze_mod.write(doc, run_dir)
    timeline_bytes = (run_dir / "timeline.json").read_bytes()

    after = _snapshot(det_dir)
    touched = [name for name, m in after.items() if before.get(name) != m]
    detcache = [{"digest": Path(n).stem, "bytes": (det_dir / n).stat().st_size} for n in touched]

    games = [timeline.game_summary(g) for g in doc["games"]]
    fmt_name = (doc.get("format") or {}).get("name", "fours")
    meta = {
        "video_id": info.video_id, "title": info.title, "channel_id": info.channel_id,
        "duration_s": info.duration_s, "sheet": doc["source"].get("sheet"),
        "games": games, "processing_version": doc.get("processing_version"),
        "worker_id": worker_id, "timings_s": timings,
        "total_s": round(clock() - t_start, 1),
        "format": fmt_name,
        # Whether the ends looked like the format they were analysed as: a
        # doubles document carries the check, a fours one only its warning.
        "format_check": (doc.get("format") or {}).get("check"),
        "format_warning": doc.get("format_warning"),
    }
    meta_bytes = json.dumps(meta, indent=1).encode()

    on_phase("upload", 0.0, "uploading results")
    plan = api.artifacts(job["id"], worker_id,
                         [{"name": "timeline.json", "bytes": len(timeline_bytes)},
                          {"name": "meta.json", "bytes": len(meta_bytes)}], detcache)
    payload = {"timeline.json": timeline_bytes, "meta.json": meta_bytes}
    for up in plan["uploads"]:
        api.upload(up["url"], up["headers"], payload[up["name"]])
    for up in plan.get("detcache_uploads", []):
        api.upload(up["url"], up["headers"], (det_dir / f"{up['digest']}.npz").read_bytes())
    on_phase("upload", 1.0, "uploaded")

    result = api.complete(job["id"], worker_id, {
        "title": info.title,
        # Left out when unknown: complete keeps the run's for an absent key,
        # and a None sent would wipe it.
        **({"channel_id": info.channel_id} if info.channel_id else {}),
        "duration_s": info.duration_s, "sheet": doc["source"].get("sheet"),
        "games": games, "detcache_digests": [d["digest"] for d in detcache],
        "timings": timings, "format": fmt_name,
    })
    if recorder is not None:
        # After complete, so the job is already done whatever this costs.
        try:
            store.save_frames(recorder, root=root, cap_gb=fp_harvest.cap_gb)
        except Exception:  # noqa: BLE001
            log.exception("job %s: false-positive frames not saved", job["id"])
    return result


def resolve_weights():
    """Which model this worker runs: ``WEIGHTS`` if set, else the project
    default (``weights.default_path``).

    No model means no worker. It raises -- ``none``/``classical``, a pinned
    file that is not there, or no default -- and the worker does not start,
    rather than reading stones by colour (dropped 2026-11-09): a run on the
    colour thresholds is not comparable with anything else the site shows.
    Unset ``WEIGHTS`` means the ``CLUB``'s own model when it names one.
    """
    from curling_score import weights as weights_mod

    chosen = os.environ.get("WEIGHTS")
    if chosen:
        return str(weights_mod.require(chosen))
    # A worker set up for one club (``CLUB``) runs that club's own model, if
    # it has one; a missing file then raises, since Granite's model would
    # read that club's paint as stones.
    club = clubs.CLUBS[os.environ["CLUB"]] if os.environ.get("CLUB") else None
    if club is not None and club.overhead_model:
        return str(weights_mod.default_path(club))
    return str(weights_mod.default_path())


def resolve_skip_longview() -> bool:
    """Whether this worker should skip the side-view hog-crossing pass.

    Off by default, matching ``analyze()``'s own default -- setting
    ``SKIP_LONGVIEW=1`` is an escape hatch for a deployment that cannot pay
    for the per-shot ffmpeg decode the side views need, not a new default.
    """
    return os.environ.get("SKIP_LONGVIEW") == "1"


def _club(channel_id):
    """The club whose stream this is: ``CLUB`` if set, else the video's channel.

    ``CLUB`` names a profile in ``clubs.CLUBS``, for a worker set up for one
    club whose channel carries many venues' streams (CurlingZone's, for
    Martensville), so no channel id can pick it.
    """
    name = os.environ.get("CLUB")
    if name:
        return clubs.CLUBS[name]
    return clubs.for_channel(channel_id)


def run_forever(api: ApiClient, worker_id: str, *, root: Path, weights: str | None,
                out_dir: Path, cache_gb: float, min_free_gb: float = 0.0,
                recording_days: float | None = None, skip_longview: bool = False, sleep=time.sleep, once: bool = False,
                live=None, gpu_ok=None, **process_kw):
    """Claim and process jobs until stopped.

    With a ``live`` lane, live streams come first: while the lane has any,
    the loop steps them and claims nothing else, and a recording already in
    hand is handed back (``/yield``) as soon as one appears -- the lane's
    manager thread claims live jobs by itself. Without one, as before.

    ``gpu_ok`` is asked before each claim. Once it says no, nothing more is
    claimed -- the live lane is asked the same -- and with no streams left in
    hand the loop raises GpuLost, for the worker to exit and its container to
    be restarted: claimed, each job would fail in seconds (gpu_reachable).
    """
    model = version.model_id(weights)
    gpu = gpu_name()
    log.info("worker %s: model %s, gpu %s, cache %s", worker_id, model, gpu, root)
    idle_since = None
    served_live = False
    last_cam_prune = None
    while True:
        if live is not None and live.busy():
            served_live = True
            try:
                did = live.step()
            except Exception:  # noqa: BLE001 - the lane contains its streams' errors;
                # this is the backstop, so a bug there costs a pause, not the worker.
                log.exception("live lane step failed")
                did = False
            if not did:
                sleep(LIVE_IDLE_S)
            continue
        if once and served_live:
            return
        if gpu_ok is not None and not gpu_ok():
            raise GpuLost("this container can no longer open the GPU")
        try:
            claim = vod_claim()
            job = (api.claim(worker_id, model, gpu) if live is None and len(claim) == 1
                   else api.claim(worker_id, model, gpu, **claim))
        except Exception as exc:  # noqa: BLE001 - the API may be down; keep trying
            log.warning("claim failed: %s", exc)
            job = None
            if once:
                return
            sleep(POLL_IDLE_S)
            continue
        if job is None:
            idle_since = idle_since or time.monotonic()
            # The kept camera games are pruned as games are kept, and, as one
            # is clipped long after, on a quiet day too.
            prune_cams = getattr(getattr(live, "manager", None), "prune", None)
            if prune_cams is not None and (last_cam_prune is None
                                           or time.monotonic() - last_cam_prune > CAMERA_PRUNE_S):
                last_cam_prune = time.monotonic()
                try:
                    prune_cams()
                except Exception as exc:  # noqa: BLE001
                    log.warning("prune of the kept camera games failed: %s", exc)
            if once:
                return
            sleep(POLL_IDLE_S if time.monotonic() - idle_since > HEARTBEAT_S else POLL_BUSY_S)
            continue
        idle_since = None
        log.info("job %s: video %s window %s-%s", job["id"], job["video_id"],
                 job.get("window_start_s"), job.get("window_end_s"))
        try:
            result = process_job(job, api, worker_id, root=root, weights=weights,
                                 out_dir=out_dir, skip_longview=skip_longview,
                                 should_yield=None if live is None else live.busy,
                                 **process_kw)
            log.info("job %s done: %s", job["id"], result)
        except Lost as exc:
            log.warning("job %s lost: %s", job["id"], exc)
        except Exception as exc:  # noqa: BLE001
            if _yielded(exc):
                log.info("job %s handed back for live work", job["id"])
                try:
                    api.yield_job(job["id"], worker_id)
                except Exception as exc2:  # noqa: BLE001 - the lease will return it
                    log.warning("could not hand job %s back: %s", job["id"], exc2)
                if once:
                    return
                continue
            kind = classify_error(exc)
            log.exception("job %s failed (%s)", job["id"], kind)
            try:
                api.fail(job["id"], worker_id, f"{type(exc).__name__}: {exc}"[:500], kind)
            except Exception as exc2:  # noqa: BLE001
                log.warning("could not report failure: %s", exc2)
        try:
            removed = prune.prune(root, cache_gb, min_free_gb=min_free_gb,
                                  recording_days=recording_days)
            if removed:
                log.info("pruned %d cached media files", len(removed))
        except Exception as exc:  # noqa: BLE001
            log.warning("prune failed: %s", exc)
        if once:
            return
        sleep(POLL_BUSY_S)


def _enable_stack_dumps():
    """See :func:`curling_score.diagnostics.enable_stack_dumps`."""
    from curling_score.diagnostics import enable_stack_dumps

    enable_stack_dumps()


def live_kinds() -> tuple:
    """The live jobs this worker claims: league games from the stream; from
    the cameras too where it can see them (WORKER_CAMERAS=1), and their
    standbys, the cameras recorded ahead of the stream; practice where
    WORKER_PRACTICE=1."""
    kinds = ["live"]
    if os.environ.get("WORKER_CAMERAS") == "1":
        kinds += ["camera_live", "camera_standby"]
    if os.environ.get("WORKER_PRACTICE") == "1":
        kinds.append("practice")
    return tuple(kinds)


def build_live(api_url, token, worker_id, *, root: Path, weights,
               skip_longview: bool = False, start: bool = True,
               cache_gb: float | None = None, min_free_gb: float = 0.0,
               recording_days: float | None = None,
               fp_harvest: fpframes.Settings | None = None, can_claim=None):
    """The live lane, when ``WORKER_LIVE=1`` asks for one; None otherwise.
    Its manager claims only while ``can_claim()`` says yes, when given.

    Its manager gets an API client of its own, since it talks to the API from
    its own thread, and follows up to ``LIVE_MAX_STREAMS`` streams at once.
    A worker starts with nothing in hand, so any recordings left under
    ``live/`` by a worker that died are cleared: a live job it held comes back
    as the worker starts (release_held), and is recorded again from the first
    segment.
    A recording is kept once its stream ends -- whole as the cached video,
    partial under ``kept/`` -- and the cache is then pruned as after any job,
    recordings older than ``recording_days`` first. Practice jobs are claimed
    too when ``WORKER_PRACTICE=1``, and ``WORKER_CAMERAS=1`` -- set on the one
    box that can see the club's cameras -- says so, which is what the API holds
    practice jobs for. Practice only runs when no league is on,
    so it never shares the lane with league ends; but a practice watch in
    hand pauses this worker's VOD jobs as a live game does, for as long as
    its sessions last. With ``fp_harvest`` enabled each league session records
    the frames its checks flag, and the lane saves them as the recording is kept.
    """
    if os.environ.get("WORKER_LIVE") != "1":
        return None
    import shutil

    from curling_score.live import lane, manager

    shutil.rmtree(root / "live", ignore_errors=True)
    # Camera games record into the workers' shared place, each worker under
    # its own name: its leftovers go, never the other worker's game.
    cams_root = Path(os.environ["WORKER_CAMS"]) if os.environ.get("WORKER_CAMS") else None
    if cams_root is not None:
        shutil.rmtree(cams_root / "live" / worker_id, ignore_errors=True)
        # A kept game this worker was cutting when it stopped: finished or
        # undone, so its clips can be cut (cameras/trim.recover).
        from curling_score.cameras import trim

        try:
            trim.recover_interrupted(cams_root / "kept", worker_id)
        except OSError as exc:
            log.warning("could not look for interrupted cuts: %s", exc)
    # A kept camera game is its game's only video until every delivery is
    # clipped (the API says which): then WORKER_CAMERA_DAYS, and at most
    # WORKER_CAMERA_MAX_DAYS either way.
    camera_days = float(os.environ.get("WORKER_CAMERA_DAYS", "3"))
    camera_max_days = float(os.environ.get("WORKER_CAMERA_MAX_DAYS", camera_days))
    asker = ApiClient(api_url, token)

    def clipped(names):
        try:
            return {v for v, ok in asker.clips_done(names)["done"].items() if ok}
        except Exception as exc:  # noqa: BLE001 - keep them all rather than guess
            log.warning("could not learn which camera games are clipped: %s", exc)
            return set()

    def prune_cache():
        removed = prune.prune(root, cache_gb, min_free_gb=min_free_gb,
                              recording_days=recording_days,
                              cams_root=cams_root, camera_days=camera_days,
                              camera_max_days=camera_max_days, clipped=clipped)
        if removed:
            log.info("pruned %d cached media files", len(removed))

    mgr = manager.LiveManager(
        ApiClient(api_url, token), worker_id, model_id=version.model_id(weights),
        gpu=gpu_name() if start else None, root=root,
        max_streams=int(os.environ.get("LIVE_MAX_STREAMS", manager.MAX_STREAMS)),
        prune=prune_cache if cache_gb is not None else None,
        kinds=live_kinds(), cameras=os.environ.get("WORKER_CAMERAS") == "1",
        keep_youtube=os.environ.get("CAMERA_KEEP_YOUTUBE") == "1", cams_root=cams_root,
        can_claim=can_claim)
    if start:
        mgr.start()
    return lane.LiveLane(
        mgr, ApiClient(api_url, token), worker_id,
        make_session=lane.video_sessions(weights, skip_longview=skip_longview,
                                         fp_harvest=fp_harvest, cal_root=root,
                                         club=clubs.CLUBS[os.environ["CLUB"]]
                                         if os.environ.get("CLUB") else None),
        fp_cap_gb=fp_harvest.cap_gb if fp_harvest else 20.0)


def main(argv=None) -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s")
    _enable_stack_dumps()
    api_url = os.environ["API_URL"]
    token = os.environ["WORKER_TOKEN"]
    root = Path(os.environ.get("CURLING_SCORE_CACHE") or cache.default_root())
    os.environ["CURLING_SCORE_CACHE"] = str(root)
    worker_id = os.environ.get("WORKER_ID") or socket.gethostname()
    if os.environ.get("WORKER_ROLE") == "clips":
        # The clips worker: no model, no live lane, only the clip queue.
        from curling_score.service import clipworker

        return clipworker.main(argv)
    weights = resolve_weights()
    cache_gb = float(os.environ.get("WORKER_CACHE_GB", "300"))
    min_free_gb = float(os.environ.get("WORKER_MIN_FREE_GB", "40"))
    recording_days = float(os.environ.get("WORKER_RECORDING_DAYS", "7"))
    fp = fpframes.settings()
    api = ApiClient(api_url, token)
    # Before build_live: the live lane's thread claims as soon as it starts.
    release_held(api, worker_id)
    live = build_live(api_url, token, worker_id, root=root, weights=weights,
                      skip_longview=resolve_skip_longview(),
                      cache_gb=cache_gb, min_free_gb=min_free_gb,
                      recording_days=recording_days, fp_harvest=fp, can_claim=gpu_ok)
    try:
        run_forever(
            api, worker_id,
            root=root, weights=weights, out_dir=Path(os.environ.get("WORKER_OUT", root / "out")),
            cache_gb=cache_gb, min_free_gb=min_free_gb, recording_days=recording_days,
            skip_longview=resolve_skip_longview(),
            fp_harvest=fp,
            once="--once" in (argv or sys.argv[1:]),
            live=live, gpu_ok=gpu_ok,
        )
    except GpuLost as exc:
        log.error("worker %s: %s; exiting for the container to be restarted with it",
                  worker_id, exc)
        if live is not None:
            from curling_score.live import manager

            live.manager.stop()
            # A finished stream's recording may still be being filed: the
            # restart clears live/, and the recording with it.
            if not manager.wait_for_keeping(KEEPING_WAIT_S):
                log.warning("gave up waiting for recordings still being kept")
        return GPU_LOST_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
