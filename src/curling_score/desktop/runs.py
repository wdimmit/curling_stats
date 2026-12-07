"""The desktop app's runs: one YouTube video each, analysed one at a time.

A run is keyed by its video id and kept in its own folder under ``runs/``:

- ``run.json`` -- what the home page lists: the link, the state, the progress.
- ``timeline.raw.json`` -- the document `analyze.analyze` made, untouched.
- ``timeline.json`` -- what the chart shows: the raw document trimmed to the
  game's start time (`timeline.trim_to_start`) with the charter's corrections
  folded in (`analyze.write`). Rebuilt from the raw one whenever the start time
  changes, so that never needs the video again.
- ``overrides.json`` -- the charter's corrections, saved by the viewer.
- the viewer's own files, copied in so the folder serves as the chart.

Runs go through a single worker thread, as the hosted worker takes one job at
a time: the pipeline already keeps a machine's CPU busy. Progress comes from
``analyze``'s ``on_phase`` callback, exactly as the hosted worker reads it
(`service/worker.process_job`), and raising from that callback is how a run is
cancelled. The detection cache keeps every end already read, so running a
cancelled video again picks up about where it stopped.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from curling_score import oscompat

log = logging.getLogger(__name__)

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"
ACTIVE = (QUEUED, RUNNING)

# What one game takes on disk before it is analysed: the 1080p video (a
# four-hour stream is about 2-3 GB) and its strip proxy (about 0.5 GB), with
# room to spare. Checked before a download, not after it fails half-way.
NEED_FREE_BYTES = 5 * 1024**3

RAW = "timeline.raw.json"
TIMELINE = "timeline.json"
RUN_FILE = "run.json"


class Cancelled(Exception):
    """Raised from ``on_phase`` when the person asked the run to stop."""


class NoSpace(OSError):
    """Too little free disk for a game, found before downloading it."""

    def __init__(self, free: int):
        super().__init__(28, f"only {free / 1024**3:.1f} GB free; a game needs about "
                             f"{NEED_FREE_BYTES / 1024**3:.0f} GB")

    def __str__(self):
        return self.strerror


class NoClubFits(RuntimeError):
    """No club profile's cameras and paint fit the video (`clubpick.pick`)."""

    def __init__(self, fits=()):
        self.fits = list(fits)
        super().__init__("no club profile fits this video: "
                         + "; ".join(f.describe() for f in self.fits))


# The profiles as people know them, in the order the page lists them.
CLUB_LABELS = {
    "granite": "Granite Curling Club, Seattle",
    "cincinnati-2026": "Cincinnati Curling Club (from November 2026)",
    "cincinnati": "Cincinnati Curling Club (before November 2026)",
    "swift-current": "Swift Current (SSN broadcast)",
    "martensville": "Martensville (SSN for CurlingZone)",
    "ardsley": "Ardsley Curling Club",
    "coyotes": "Coyotes Curling Club, Tempe",
    "dallas": "DFW Curling Club, Dallas (three-panel view only)",
}


def club_choices() -> list[dict]:
    """Every club profile, for the page's Club list: ``{"name", "label"}``."""
    from curling_score import clubs

    names = [n for n in CLUB_LABELS if n in clubs.CLUBS]
    names += sorted(n for n in clubs.CLUBS if n not in CLUB_LABELS)
    return [{"name": n, "label": CLUB_LABELS.get(n, n)} for n in names]


class StillLive(RuntimeError):
    """The video is a stream still in progress: the app reads finished games."""

    def __init__(self):
        super().__init__("this stream is still live")


@dataclass
class Run:
    id: str
    url: str
    start_s: float | None = None
    format: str | None = None          # None: read from the title
    club: str | None = None            # a `clubs.CLUBS` name; None: work it out
    title: str = ""
    state: str = QUEUED
    phase: str = ""
    fraction: float = 0.0
    message: str = ""
    error: str | None = None
    detail: str | None = None          # the exception, for "Copy diagnostics"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    games: list = field(default_factory=list)
    device: str | None = None
    club_used: str | None = None       # the profile the run was analysed as
    club_how: str | None = None        # "chosen", "channel" or "video"

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "Run":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def explain(exc: BaseException) -> str:
    """A failure as someone who has never seen a traceback can act on it."""
    from curling_score.geometry.calibrate import CalibrationError
    from curling_score.geometry.layout import LayoutError
    from curling_score.ingest import cache

    if isinstance(exc, NoSpace):
        return (f"Not enough free disk space: {exc}. Free some space (Settings → Free "
                f"space deletes downloaded videos) and run it again.")
    if isinstance(exc, StillLive):
        return ("This stream is still live. The app reads finished games: run it again "
                "once the stream has ended.")
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if isinstance(exc, cache.BlockedError) or cache.is_blocked_message(text):
        return ("YouTube is refusing downloads from this computer right now "
                "(\"confirm you're not a bot\"). Try again in an hour or two, or add a "
                "cookies file in Settings.")
    if any(s in low for s in ("private video", "video unavailable", "members-only",
                              "join this channel", "this video has been removed",
                              "is not available")):
        return "YouTube says this video is private, removed or not available to everyone."
    if "no youtube video id" in low:
        return "That doesn't look like a YouTube video link."
    if isinstance(exc, NoClubFits):
        return ("This video doesn't look like any club's stream the app knows: "
                + ", ".join(CLUB_LABELS.get(f.club.name, f.club.name)
                            for f in sorted(exc.fits, key=lambda f: f.club.name)
                            if f.club.name in CLUB_LABELS)
                + ". If it is one of them, pick it under Club and run it again. "
                "Other camera layouts aren't supported yet.")
    if isinstance(exc, (LayoutError, CalibrationError)):
        return ("This video doesn't fit the club it was analysed as: the house cameras "
                "aren't where that club's stream has them, or its paint wasn't found. "
                "Check the Club, or leave it to be worked out from the video. Other "
                "camera layouts aren't supported yet.")
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
        return "The disk filled up. Free some space (Settings → Free space) and run it again."
    if isinstance(exc, FileNotFoundError) and "ffmpeg" in low:
        return "ffmpeg is missing from the installation. Reinstalling the app should fix it."
    return f"Something went wrong: {exc}"


def write_json(path: Path, data) -> None:
    """Write JSON beside ``path`` and rename it into place in one step."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        oscompat.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _default_analyze(url, **kw):
    from curling_score import analyze

    return analyze.analyze(url, **kw)


def _default_fetch_info(url):
    from curling_score.ingest import source

    return source.fetch_info(url)


def _default_pick_club(url, *, cache_root, on_phase):
    from curling_score import clubpick

    return clubpick.pick_for_url(url, root=cache_root, on_phase=on_phase, attempts=1)


class RunManager:
    """Every run under ``root``, and the thread that works through them."""

    def __init__(self, root, *, analyze_fn=None, fetch_info=None, cache_root=None,
                 disk_usage=shutil.disk_usage, device=None, pick_club=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.analyze_fn = analyze_fn or _default_analyze
        self.fetch_info = fetch_info or _default_fetch_info
        self.pick_club = pick_club or _default_pick_club
        self.cache_root = Path(cache_root) if cache_root else None
        self.disk_usage = disk_usage
        self.device = device
        self._lock = threading.RLock()
        self._wake = threading.Condition(self._lock)
        self._queue: deque[str] = deque()
        self._cancel: set[str] = set()
        self._stopping = False
        self._thread: threading.Thread | None = None
        self.runs: dict[str, Run] = {}
        self._load()

    # -- storage ---------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        return self.root / run_id

    def _save(self, run: Run) -> None:
        directory = self.run_dir(run.id)
        directory.mkdir(parents=True, exist_ok=True)
        write_json(directory / RUN_FILE, run.to_json())

    def _load(self) -> None:
        for path in sorted(self.root.glob(f"*/{RUN_FILE}")):
            try:
                run = Run.from_json(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError):
                log.warning("unreadable run file %s", path)
                continue
            if run.state in ACTIVE:
                # The app was closed while it ran (or waited): it is not running now.
                # A "quitting" line before this says it was closed; none, that it died.
                log.warning("run %s was %s (%s) when the app last stopped",
                            run.id, run.state, run.phase)
                run.state, run.error = CANCELLED, "The app was closed before this finished."
                self._save(run)
            self.runs[run.id] = run

    # -- what the page asks for -----------------------------------------------

    def list(self) -> list[dict]:
        with self._lock:
            return [r.to_json() for r in sorted(self.runs.values(),
                                                key=lambda r: r.created_at, reverse=True)]

    def get(self, run_id: str) -> Run | None:
        with self._lock:
            return self.runs.get(run_id)

    def submit(self, url: str, start_s: float | None = None,
               game_format: str | None = None, club: str | None = None) -> Run:
        """Queue ``url``. The link's ``t=`` is the start time when none is given.
        ``club`` names a profile; None (or "auto") works it out from the
        channel, else the video. A video already queued or running is
        returned as it is."""
        from curling_score import clubs
        from curling_score.ingest import source

        link = source.parse_link(url)   # ValueError for a link with no video in it
        club = None if club in (None, "", "auto") else club
        if club is not None and club not in clubs.CLUBS:
            raise ValueError(f"no club profile called {club!r}")
        with self._lock:
            existing = self.runs.get(link.video_id)
            if existing is not None and existing.state in ACTIVE:
                return existing
            run = Run(id=link.video_id, url=source.canonical_url(url),
                      start_s=start_s if start_s is not None else link.start_s,
                      format=game_format or None, club=club,
                      title=existing.title if existing else "")
            self.runs[run.id] = run
            self._save(run)
            self._queue.append(run.id)
            self._wake.notify_all()
            return run

    def rerun(self, run_id: str) -> Run:
        run = self._need(run_id)
        return self.submit(run.url, run.start_s, run.format, run.club)

    def cancel(self, run_id: str) -> Run:
        with self._lock:
            run = self._need(run_id)
            if run.state == QUEUED:
                self._queue = deque(i for i in self._queue if i != run_id)
                run.state, run.finished_at = CANCELLED, time.time()
                self._save(run)
            elif run.state == RUNNING:
                self._cancel.add(run_id)
                run.message = "stopping…"
            return run

    def delete(self, run_id: str) -> None:
        with self._lock:
            run = self._need(run_id)
            if run.state in ACTIVE:
                raise RuntimeError("cancel the run before deleting it")
            del self.runs[run_id]
        shutil.rmtree(self.run_dir(run_id), ignore_errors=True)

    def set_start(self, run_id: str, start_s: float | None) -> Run:
        """A new game start time, applied to the chart without re-running."""
        with self._lock:
            run = self._need(run_id)
            run.start_s = start_s
            self._save(run)
            if run.state == DONE:
                self.publish(run)
            return run

    def _need(self, run_id: str) -> Run:
        run = self.runs.get(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    # -- the chart ------------------------------------------------------------

    def publish(self, run: Run) -> Path:
        """(Re)write the run's ``timeline.json`` from the raw document."""
        from curling_score import analyze, timeline, viewer

        directory = self.run_dir(run.id)
        raw = json.loads((directory / RAW).read_text(encoding="utf-8"))
        path = analyze.write(timeline.trim_to_start(raw, run.start_s), directory)
        viewer.install_assets(directory)
        return path

    # -- the worker -----------------------------------------------------------

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="runs", daemon=True)
            self._thread.start()

    def stop(self, timeout: float | None = 5.0) -> None:
        with self._lock:
            self._stopping = True
            self._cancel.update(r.id for r in self.runs.values() if r.state == RUNNING)
            self._wake.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)

    def _next(self) -> Run | None:
        with self._lock:
            while not self._queue and not self._stopping:
                self._wake.wait()
            if self._stopping:
                return None
            return self.runs.get(self._queue.popleft())

    def _work(self) -> None:
        while True:
            run = self._next()
            if run is None:
                if self._stopping:
                    return
                continue
            self.execute(run)

    def _check_disk(self, run: Run) -> None:
        from curling_score.ingest import cache

        if cache.is_cached(run.id, self.cache_root):
            return
        where = self.cache_root or cache.default_root()
        where.mkdir(parents=True, exist_ok=True)
        free = self.disk_usage(where).free
        if free < NEED_FREE_BYTES:
            raise NoSpace(free)

    def _club_for(self, run: Run, info, on_phase):
        """The profile to analyse ``run`` as, and how it was settled: the one
        chosen on the page, else the channel's (`clubs.for_channel`), else the
        one whose cameras fit the video (`clubpick`)."""
        from curling_score import clubs

        if run.club:
            return clubs.CLUBS[run.club], "chosen"
        by_channel = clubs.for_channel(info.channel_id)
        if by_channel is not clubs.GRANITE:
            return by_channel, "channel"
        club, fits = self.pick_club(run.url, cache_root=self.cache_root, on_phase=on_phase)
        if club is None:
            raise NoClubFits(fits)
        log.info("run %s: club %s from the video (%s)", run.id, club.name,
                 "; ".join(f.describe() for f in fits))
        return club, "video"

    def execute(self, run: Run) -> None:
        """Analyse one run, start to finish. Never raises: a failure is the run's."""
        with self._lock:
            if run.state != QUEUED:
                return
            run.state, run.started_at, run.error, run.detail = RUNNING, time.time(), None, None
            run.phase, run.fraction, run.message = "download", 0.0, "checking the video"
            run.device = self.device
            self._save(run)

        def on_phase(name, fraction, message=None):
            if run.id in self._cancel:
                raise Cancelled()
            with self._lock:
                run.phase, run.fraction = name, float(fraction)
                if message:
                    run.message = message

        try:
            self._check_disk(run)
            info = self.fetch_info(run.url)
            if info.is_live:
                raise StillLive()
            with self._lock:
                run.title = info.title
                self._save(run)
            club, how = self._club_for(run, info, on_phase)
            with self._lock:
                run.club_used, run.club_how = club.name, how
                self._save(run)
            doc = self.analyze_fn(run.url, info=info, game_format=run.format,
                                  on_phase=on_phase, download_attempts=1, club=club)
            directory = self.run_dir(run.id)
            write_json(directory / RAW, doc)
            from curling_score import timeline

            with self._lock:
                run.games = [timeline.game_summary(g) for g in doc.get("games", [])]
                self.publish(run)
                run.state, run.phase, run.fraction = DONE, "done", 1.0
                run.message = (f"{len(run.games)} game(s) found" if run.games
                               else "no games found in this video")
        except Cancelled:
            log.info("run %s cancelled in %s", run.id, run.phase)
            with self._lock:
                run.state, run.message = CANCELLED, "cancelled"
        except Exception as exc:  # noqa: BLE001 - a run's failure is reported, not raised
            log.exception("run %s failed", run.id)
            with self._lock:
                run.state, run.error = FAILED, explain(exc)
                run.detail = f"{type(exc).__name__}: {exc}"
        finally:
            with self._lock:
                self._cancel.discard(run.id)
                run.finished_at = time.time()
                self._save(run)
