"""The GPU lane's live side: step the sessions, publish what they build.

On a league night five sheets each settle an end every ~15 minutes, and one
end takes ~100 s of GPU. The lane builds the end that has waited longest
first, whichever stream it belongs to, and fills the gaps with the cheap
work -- calibrating, following the profiles, finishing a stream that has
ended. Everything here runs on the main thread, the only one that decodes.
"""

import json
import logging
import os
import time
from pathlib import Path

from curling_score import timeline
from curling_score.ingest import source
from curling_score.live import manager as manager_mod
from curling_score.live.manager import (analysis_start_s, is_camera_game, is_practice,
                                        is_standby)
from curling_score.live.session import BOARD_BEHIND_S
from curling_score.live.session import LiveError

log = logging.getLogger(__name__)

# A stream's unexpected errors in a row before its job is failed, and how long
# a stream in trouble -- or whose publish did not go through -- is left before
# it is tried again. One stream's trouble never stops the others.
MAX_FAILURES = 3
RETRY_S = 60.0
# A camera game still going when its stream ends is followed this long at
# most (the user, 2026-11-14), and recorded this far past where its span of
# the sheet ended, for the board's last read.
OVERRUN_MAX_S = 45 * 60.0
FINISH_MARGIN_S = BOARD_BEHIND_S + 30.0


def _games(doc):
    return [timeline.game_summary(g) for g in doc["games"]]


def _sheet(job):
    return job.get("sheet") or source.sheet_from_title(job.get("title"))


def _practice_summary(doc) -> dict:
    return {"status": doc["status"], "recorded_s": doc["recorded_s"],
            "throws": len(doc["throws"])}


class LiveLane:
    def __init__(self, manager, api, worker_id, *, make_session, clock=time.monotonic,
                 fp_cap_gb: float = 20.0):
        self.manager, self.api, self.worker_id = manager, api, worker_id
        self.make_session, self.clock = make_session, clock
        self.fp_cap_gb = fp_cap_gb      # disk the saved false-positive frames may use
        self._turn = 0
        self._last_practice = None      # the job of the practice watch that last did work

    def busy(self) -> bool:
        return self.manager.has_streams()

    def _camera_tick(self, stream):
        """A camera game's clock passed on as it is found or changes (the
        session publishes the game again on it); its place on the sheet passed
        on (`LiveSession.set_ownership`); and its recording finished once its
        stream is over and its game is too -- followed past its stream's end
        while it goes on (OVERRUN_MAX_S at most), and a little past the end of
        its span (FINISH_MARGIN_S, for the board's last read)."""
        clock = stream.aligner.clock() if stream.aligner is not None else None
        if clock is not None:
            stream.session.set_clock(clock)
        session, rec = stream.session, stream.recorder
        own = getattr(session, "set_ownership", None)
        wall = getattr(rec, "wall_started", None)

        def cam(text):
            got = manager_mod._wall(text)
            return None if got is None or wall is None else got - wall

        if own is not None:
            h = stream.handoff or {}
            pending = bool(h.get("floor_pending"))
            own(floor_s=None if pending else cam(h.get("floor_at")), floor_pending=pending,
                handoff_s=cam(h.get("handoff_at")))
        # Its span's end is said as soon as it is found: the next game on the
        # sheet waits for it (the manager's heartbeat, and the completion).
        until = getattr(session, "own_until_s", None)
        if until is not None and wall is not None and stream.own_until_wall is None:
            stream.own_until_wall = wall + until
        if stream.stream_finished:
            return
        if until is not None and rec.head_s() >= until + FINISH_MARGIN_S:
            # Its game is over (the next opened, then a changeover): the
            # cameras are the next game's now, whatever its stream still shows.
            stream.stream_finished = True
            log.info("live job %s: its game's span of the sheet is over; recording finished",
                     stream.job["id"])
            rec.finish_stream()
            return
        if not stream.stop_requested:
            return
        if stream.stop_seen_at is None:
            stream.stop_seen_at = self.clock()
            if own is not None:
                ended = cam((stream.handoff or {}).get("stream_ended_at"))
                own(stream_end_s=ended if ended is not None else rec.head_s())
        deciding = getattr(session, "deciding", lambda: False)()
        overrun = self.clock() - stream.stop_seen_at >= OVERRUN_MAX_S
        if not overrun and (deciding or (until is not None
                                         and rec.head_s() < until + FINISH_MARGIN_S)):
            return
        stream.stream_finished = True
        log.info("live job %s: its stream and its game are over; recording finished%s",
                 stream.job["id"], " (gave up following)" if overrun else "")
        rec.finish_stream()

    def step(self) -> bool:
        """Do one unit of live work; False when there was nothing to do.

        Nothing a stream does can raise out of here: a LiveError fails that
        stream's job, a lost job is let go, and anything else backs that one
        stream off for RETRY_S and fails it only after MAX_FAILURES in a row.
        """
        now = self.clock()
        streams = self.manager.streams()
        for stream in streams:
            if stream.lost:
                log.warning("live job %s was taken away; letting it go", stream.job["id"])
                self.manager.finish(stream)
                return True
        # A standby only records until its stream is found: nothing to read.
        ready = [s for s in streams if s.retry_at <= now and not is_standby(s.job)]
        for stream in ready:
            if stream.session is None:
                if is_practice(stream.job):
                    stream.send_clip = lambda tid, path, s=stream: self._send_clip(s, tid, path)
                try:
                    stream.session = self.make_session(
                        stream, lambda doc, s=stream: self._publish(s, doc))
                except Exception as exc:  # noqa: BLE001
                    return self._trouble(stream, exc)
                if is_camera_game(stream.job):
                    # Published on the video's clock, so nothing before it is known.
                    stream.session.wait_for_clock = True
        # A document that did not go out goes before anything new is built.
        for stream in ready:
            if stream.pending is not None:
                return self._resend(stream)
        # Practice first: a card is due seconds after a stone stops, an end
        # minutes after it closes. A watch with nothing to read says so, and
        # one step reads at most STEP_MAX_S, so league ends are never starved.
        # The watches take turns: each call starts with the one after the
        # watch that last did work, so one that always has some (catching up,
        # say) cannot starve the others.
        practice = [s for s in streams if is_practice(s.job)]
        ids = [s.job["id"] for s in practice]
        if self._last_practice in ids:
            k = ids.index(self._last_practice) + 1
            practice = practice[k:] + practice[:k]
        for stream in [s for s in practice if s.retry_at <= now]:
            try:
                if stream.stop_requested:
                    stream.session.request_stop()
                did = stream.session.step()
            except Exception as exc:  # noqa: BLE001
                return self._trouble(stream, exc)
            stream.failures = 0
            if stream.session.done:
                return self._complete(stream)
            if did:
                self._last_practice = stream.job["id"]
                return True
        ready = [s for s in ready if not is_practice(s.job)]
        for stream in ready:
            if is_camera_game(stream.job):
                try:
                    self._camera_tick(stream)
                except Exception as exc:  # noqa: BLE001
                    return self._trouble(stream, exc)
        first, due, idle = [], [], []
        for i, stream in enumerate(ready):
            try:
                if stream.session.needs_calibration():
                    first.append(stream)
                    continue
                when = stream.session.next_end_due()
            except Exception as exc:  # noqa: BLE001
                return self._trouble(stream, exc)
            (due if when is not None else idle).append((when, i, stream))
        # A stream waiting for its first calibration goes first: it has no end
        # due until it has one, so behind the others' ends it would wait for
        # ever (the rehearsal found exactly that). Then the end that has waited
        # longest; the rest take turns, so a stream whose work keeps failing
        # cannot always go first.
        if idle:
            k = self._turn % len(idle)
            idle = idle[k:] + idle[:k]
            self._turn += 1
        for stream in first + [s for *_, s in sorted(due)] + [s for *_, s in idle]:
            if stream.session.done:
                return self._complete(stream)
            try:
                did = stream.session.step()
            except Exception as exc:  # noqa: BLE001
                return self._trouble(stream, exc)
            stream.failures = 0
            if stream.session.done:
                return self._complete(stream)
            if did:
                return True
        return False

    # --- when things go wrong ---------------------------------------------------

    def _trouble(self, stream, exc) -> bool:
        from curling_score.service.worker import Lost

        job = stream.job["id"]
        if isinstance(exc, LiveError):
            log.warning("live job %s cannot go on: %s", job, exc)
            self._fail(stream, str(exc))
        elif isinstance(exc, Lost):
            log.warning("live job %s is no longer ours", job)
            self.manager.finish(stream)
        else:
            stream.failures += 1
            log.error("live job %s: %s: %s (%d in a row)", job, type(exc).__name__, exc,
                      stream.failures, exc_info=exc)
            if stream.failures >= MAX_FAILURES:
                self._fail(stream, f"{type(exc).__name__}: {exc}")
            else:
                stream.retry_at = self.clock() + RETRY_S
        return True

    def _fail(self, stream, error):
        try:
            self.api.fail(stream.job["id"], self.worker_id, error[:500], "permanent")
        except Exception as exc:  # noqa: BLE001 - the lease returns it
            log.warning("could not report live job %s failing: %s", stream.job["id"], exc)
        self.manager.finish(stream)

    # --- publishing -------------------------------------------------------------

    def _publish(self, stream, doc):
        """The session's publish callback. A document that cannot be sent now
        is kept and sent again; only a lost job is raised to the session."""
        stream.pending = doc
        self._send(stream)

    def _send(self, stream) -> bool:
        from curling_score.service.worker import Lost

        job, doc = stream.job, stream.pending
        if is_practice(job):
            name = "practice.json"
            summary = {"practice": _practice_summary(doc), "sheet": _sheet(job)}
        else:
            name = "timeline.json"
            summary = {"games": _games(doc), "title": job.get("title"),
                       "sheet": _sheet(job), "duration_s": doc["live"]["recorded_s"]}
        try:
            data = json.dumps(doc).encode()
            plan = self.api.artifacts(job["id"], self.worker_id,
                                      [{"name": name, "bytes": len(data)}], [])
            for up in plan["uploads"]:
                self.api.upload(up["url"], up["headers"], data)
            self.api.publish(job["id"], self.worker_id, summary)
        except Lost:
            raise
        except Exception as exc:  # noqa: BLE001 - the API may be down; send it again
            log.warning("live job %s: publish did not go through (%s); trying again",
                        job["id"], exc)
            stream.retry_at = self.clock() + RETRY_S
            return False
        stream.pending, stream.last_doc = None, doc
        if is_practice(job):
            log.info("practice job %s: published %d throw(s)", job["id"], len(doc["throws"]))
        else:
            log.info("live job %s: published %s end(s)", job["id"],
                     [len(g["ends"]) for g in doc["games"]])
        return True

    def _send_clip(self, stream, throw_id, path) -> bool:
        """One throw's clip, uploaded as the job's ``clips/<id>.mp4``. False
        when it did not go: that throw stays without a clip. A lost job is
        raised, as for a document."""
        from curling_score.service.worker import Lost

        job = stream.job
        try:
            data = Path(path).read_bytes()
            plan = self.api.artifacts(job["id"], self.worker_id,
                                      [{"name": f"clips/{throw_id}.mp4", "bytes": len(data)}],
                                      [])
            for up in plan["uploads"]:
                self.api.upload(up["url"], up["headers"], data)
        except Lost:
            raise
        except Exception as exc:  # noqa: BLE001 - the throw goes without a clip
            log.warning("practice job %s: clip %s did not upload (%s)", job["id"], throw_id, exc)
            return False
        return True

    def _resend(self, stream) -> bool:
        from curling_score.service.worker import Lost

        try:
            self._send(stream)
        except Lost:
            log.warning("live job %s is no longer ours", stream.job["id"])
            self.manager.finish(stream)
        return True

    def _complete(self, stream) -> bool:
        """The finished stream's job, completed -- tried again until the API
        takes it, since letting the stream go first would lose the game."""
        from curling_score.service.worker import Lost

        if stream.pending is not None:
            return self._resend(stream)       # the final document goes first
        if is_practice(stream.job):
            return self._complete_practice(stream)
        job, doc = stream.job, stream.last_doc or {"games": [], "live": {"recorded_s": 0}}
        try:
            payload = {"games": _games(doc), "title": job.get("title"),
                       "format": job.get("format") or "fours", "sheet": _sheet(job),
                       "duration_s": doc["live"]["recorded_s"]}
            if stream.own_until_wall is not None:
                # Where its game's span of the sheet ended, again: a heartbeat
                # may not have said it before the game was done.
                from datetime import datetime, timezone

                payload["own_until"] = datetime.fromtimestamp(
                    stream.own_until_wall, timezone.utc).isoformat()
            self.api.complete(job["id"], self.worker_id, payload)
        except Lost:
            log.warning("live job %s was taken away before it completed", job["id"])
        except Exception as exc:  # noqa: BLE001 - try again shortly
            log.warning("live job %s: completing did not go through (%s)", job["id"], exc)
            stream.retry_at = self.clock() + RETRY_S
            return True
        else:
            log.info("live job %s complete", job["id"])
        # A sheet nobody played has nothing to reprocess: its recording goes.
        # The frames the ends' checks flagged are cut from the kept recording
        # on the manager's thread, before the recording is deleted.
        rec = getattr(stream.session, "fp_recorder", None)
        on_kept = None if rec is None else self._save_frames(rec)
        self.manager.finish(stream, keep=bool(doc["games"]), on_kept=on_kept)
        return True

    def _save_frames(self, rec):
        from curling_score.fpframes import store

        return lambda video: store.save_frames(
            rec, root=self.manager.root, video=video, cap_gb=self.fp_cap_gb)

    def _complete_practice(self, stream) -> bool:
        """A practice watch that has ended: its job completed with a summary.
        Its recording is a window on a stream that runs all day, not a game,
        so it is not kept."""
        from curling_score.service.worker import Lost

        job, doc = stream.job, stream.last_doc
        summary = (_practice_summary(doc) if doc is not None
                   else {"status": "ended", "recorded_s": 0.0, "throws": 0})
        try:
            self.api.complete(job["id"], self.worker_id,
                              {"practice": summary, "sheet": _sheet(job)})
        except Lost:
            log.warning("practice job %s was taken away before it completed", job["id"])
        except Exception as exc:  # noqa: BLE001 - try again shortly
            log.warning("practice job %s: completing did not go through (%s)", job["id"], exc)
            stream.retry_at = self.clock() + RETRY_S
            return True
        self.manager.finish(stream, keep=False)
        return True


def video_sessions(weights, *, imgsz: int = 448, device=None,
                   skip_longview: bool = False, progress=log.info,
                   fp_harvest=None, cal_root: Path | None = None, club=None):
    """A ``make_session`` for the lane that processes real video.

    The models are loaded once, on the first stream, and shared by every
    session after: five copies of the detectors would not fit on the GPU.

    With ``fp_harvest`` enabled each league session records where the
    pipeline's checks found the detectors wrong (``fpframes``); the lane saves
    those frames when the stream ends. A practice watch never does.

    A practice watch on the club's cameras checks, and keeps, its sheet's
    calibration under ``cal_root`` (``cameras/calstore.py``): the root that
    ``curling-score cameras-calibrate`` saves under, the worker's cache. Without
    one it calibrates from its own recording every time.

    ``club`` calibrates a league stream by that club's profile (`clubs`), as a
    VOD of it is; None is Granite's.
    """
    from curling_score import analyze, fpframes, version
    from curling_score import weights as weights_mod
    from curling_score.fpframes import record
    from curling_score.game import format as format_mod
    from curling_score.ingest import source
    from curling_score.live import session as live

    loaded = []
    ids = []        # the detectors' ids, hashed once for every stream
    # The league ends' receiving panel reads with its own model when there is
    # one (`analyze.load_house_detector`); practice reads both with `weights`.
    house_weights = weights_mod.receiving_for(weights)

    def recorder_for(job):
        """The job's false-positive recorder, or None: nothing here may stop a
        stream, and the ids can fail (a side-weights file that is gone)."""
        if fp_harvest is None or not fp_harvest.enabled:
            return None
        try:
            if not ids:
                ids.append(fpframes.model_ids(weights, house_weights))
            return record.Recorder(job["video_id"], models=ids[0],
                                   pipeline=version.PIPELINE_VERSION, job=job["id"],
                                   title=job.get("title"))
        except Exception:  # noqa: BLE001 - a harvest problem must not cost the stream
            log.exception("live job %s: false-positive recorder not started", job["id"])
            return None

    def make(stream, publish):
        if not loaded:
            detector, broom_model, line_model = analyze.load_models(
                weights, imgsz, device, skip_longview=skip_longview, skip_line=False,
                progress=progress)
            loaded.append(live.Models(
                detector=detector, broom_model=broom_model, line_model=line_model,
                release_model=analyze.load_release_model(line_model, progress),
                house_detector=analyze.load_house_detector(
                    detector, weights, house_weights, imgsz, device, progress)))
        models, job = loaded[0], stream.job
        if is_practice(job):
            import time as _time

            from curling_score.practice.pipeline import PracticePipeline
            from curling_score.practice.watch import PracticeWatch

            # The cameras record from Start: the recording's 0.0 is Start, by
            # the recorder's own wall clock -- the lane may build this session
            # minutes later.
            began = getattr(stream.recorder, "wall_started", None) or _time.time()
            t0_s, prior, saved, save = 0.0, (), None, None
            resume = job.get("resume")
            if resume:
                # The worker that had this session restarted: carry on its
                # clock, which began at resume["wall_t0"], from its throws.
                # wall_t0 stays when this recording began, as the API dates a
                # throw: wall_t0 + (t - t0_s).
                t0_s = began - float(resume["wall_t0"])
                prior = resume.get("throws") or ()
            if cal_root is not None:
                from functools import partial

                from curling_score.cameras.calstore import CalStore

                store, sheet = CalStore(cal_root), _sheet(job)
                saved, save = store.load(sheet), partial(store.save, sheet)
            clipper = None
            if getattr(stream, "send_clip", None) is not None:
                import tempfile

                from curling_score.practice.clips import Clipper
                clipper = Clipper(stream.recorder, stream.send_clip,
                                  tempfile.mkdtemp(prefix="practice-clips-"),
                                  progress=progress)
            return PracticeWatch(
                recording=stream.recorder,
                pipeline=PracticePipeline(weights=weights, skip_longview=skip_longview,
                                          line=models.line_model is not None,
                                          progress=progress),
                models=models, t0_s=t0_s, wall_t0=began,
                publish=publish, progress=progress, clipper=clipper,
                saved_calibration=saved, save_calibration=save, prior_throws=prior)
        # The cameras recorded from the schedule's start (a standby): the
        # game is read from where its stream began.
        start_s = analysis_start_s(job, stream.recorder) if is_camera_game(job) else 0.0
        return live.LiveSession(
            start_s=start_s,
            video_id=job["video_id"], url=source.canonical_url(job["video_id"]),
            recording=stream.recorder, fmt=format_mod.by_name(job.get("format") or "fours"),
            pipeline=live.VideoPipeline(weights=weights, skip_longview=skip_longview,
                                        line=models.line_model is not None,
                                        progress=progress, house_weights=house_weights,
                                        club=club),
            sheet=_sheet(job), models=models, publish=publish, progress=progress,
            fp_recorder=recorder_for(job),
            early_ends=os.environ.get("LIVE_EARLY_ENDS") == "1")

    return make
