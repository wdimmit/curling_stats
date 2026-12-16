"""A live stream recorded from its first segment into a growing MPEG-TS file.

yt-dlp is asked for the stream's HLS playlist from its first segment
(``-live_start_index 0``) and writes MPEG-TS, which can be read while it is
still being written -- measured on a live stream: readable to within seconds
of the write head, caught up at ~15x from a start 50 minutes back, and frame
for frame on the archived video's clock afterwards. yt-dlp's own
``--live-from-start`` (DASH) is no use here: it assembles the file only when
it stops.

That needs the stream to keep its whole DVR window, as the club's do. A
stream whose playlist does not begin at segment 0 is refused rather than
recorded on a clock that does not match the video's. yt-dlp is told the very
format whose playlist was checked: left to choose, it took YouTube's muxed
1080p, whose playlist keeps only the last 30 s, and every recording from
12/13/2026 to 12/15 began minutes after segment 0 (``hls.pick_format``).

The recorder runs as a subprocess, never in-process: the pipeline's decoding
threads and a second thread doing PyAV work have deadlocked before (see
``ingest/frames.py``).
"""

import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from curling_score.ingest import source
from curling_score.live import hls
from curling_score.live.hls import first_media_sequence  # noqa: F401 - where callers look
from curling_score.live.session import LiveError

log = logging.getLogger(__name__)

# Nothing the club streams runs longer; anything that does is cut off here.
MAX_RECORD_S = 5 * 3600.0
# ...and by the wall clock this much later, in case the stream's own clock
# stops moving while the process lives on.
WALL_MARGIN_S = 1800.0
# A recorder whose head has not moved for this long has stalled: if the stream
# is over it has ended, otherwise it is restarted.
STALL_S = 600.0
# yt-dlp exits when the stream ends, but YouTube can go on saying "live" for a
# minute or two after. A still-live answer is waited out this long before an
# exit is treated as a dropout -- restarting a stream that has in fact ended
# would find its rewind window moved on and fail a game already published.
EXIT_GRACE_S = 240.0
# While waiting that out, YouTube is asked at most this often.
LIVE_ASK_S = 30.0
# What yt-dlp records when no playlist was checked (a recording on a clock of
# its own): video-only, never the muxed formats with their 30 s playlists.
LIVE_FORMAT = "bv[height<=1080][vcodec^=avc1]/bv[height<=1080]"
_TIME_RE = re.compile(r"time=(\d+):(\d\d):(\d\d(?:\.\d+)?)")


def progress_time(line: str) -> float | None:
    """The ``time=`` in one of ffmpeg's progress lines, in seconds."""
    m = _TIME_RE.search(line)
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


class _Part:
    def __init__(self, path, proc, progress=progress_time):
        """``progress`` reads how far the file reaches off one of ffmpeg's
        progress lines."""
        self.path, self.proc, self.head = path, proc, 0.0
        self._progress = progress
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        # ffmpeg ends its progress lines with a carriage return, not a newline.
        pending = ""
        for chunk in iter(lambda: self.proc.stdout.read(4096), b""):
            pending += chunk.decode("utf-8", "replace")
            *lines, pending = re.split(r"[\r\n]", pending)
            for line in lines:
                t = self._progress(line)
                if t is not None:
                    self.head = max(self.head, t)
        t = self._progress(pending)
        if t is not None:
            self.head = max(self.head, t)


class YtDlpRecorder:
    """One live stream, recorded into ``directory``.

    ``head_s`` is how far the file reaches on the stream's clock; ``path`` is
    the file to read. A recorder that drops out while the stream is still
    live starts again from the first segment into a new file, which takes
    over once it has caught up -- the stream's DVR window makes that exact.
    """

    def __init__(self, video_id, directory, *, pot_provider=None, cookies=None,
                 resolve=None, fetch=None, popen=subprocess.Popen, is_live=None,
                 max_s: float = MAX_RECORD_S, require_first_segment: bool = True,
                 clock=time.monotonic, exit_grace_s: float = EXIT_GRACE_S):
        """``require_first_segment=False`` records a stream whose window has
        already moved on, on a clock that starts where the window did -- only
        for exercising the recorder on a stream that is not a game."""
        self.video_id, self.dir = video_id, Path(directory)
        self.require_first_segment = require_first_segment
        self.pot_provider, self.cookies = pot_provider, cookies
        self._resolve = resolve or self._resolve_hls
        self._format_id = None                 # the format whose playlist was checked
        self._fetch = fetch or self._fetch_text
        self._popen, self._is_live = popen, is_live or self._still_live
        self.max_s, self.clock, self.exit_grace_s = max_s, clock, exit_grace_s
        self._parts = []
        self._lock = threading.Lock()
        self._checking = threading.Lock()
        self._ended = self._stopped = self._whole = False
        self._started_at = self._progress_at = self._exited_at = None
        self._progress_head = 0.0
        self._live_answer = (None, None)       # (asked at, answer) during the grace

    # --- lifecycle ------------------------------------------------------------

    def start(self):
        self._require_first_segment()
        self._spawn()
        self._started_at = self._progress_at = self.clock()
        return self

    def _require_first_segment(self):
        """Refuse unless the live playlist still begins at the stream's start.

        YouTube's live playlist keeps a rewind window -- the whole stream on a
        new one, about the last hour on a long one (720 five-second segments,
        measured on four 24/7 news streams). A recording that does not begin
        at segment 0 would be on a clock that does not match the video's.
        """
        if not self.require_first_segment:
            return
        url = self._resolve()
        seq = first_media_sequence(self._fetch(url)) if url else None
        if seq not in (None, 0):
            raise LiveError(f"the stream's playlist begins at segment {seq}, not 0: "
                            "its rewind window no longer reaches the start, so it "
                            "cannot be recorded on the video's own clock")

    def _spawn(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            path = self.dir / f"rec.{len(self._parts)}.ts"
        cmd = [sys.executable, "-m", "yt_dlp", "--no-part", "--newline", "--no-warnings",
               *self._extractor_args(), "-f", self._format_id or LIVE_FORMAT, "--hls-use-mpegts",
               "--downloader-args", "ffmpeg_i:-live_start_index 0",
               "-o", str(path), source.canonical_url(self.video_id)]
        proc = self._popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        with self._lock:
            self._parts.append(_Part(path, proc))
        log.info("recording %s into %s", self.video_id, path)

    def check(self):
        """Keep the recording going. Called every few seconds by the manager's
        thread and nothing else; a second call while one is under way (it can
        wait seconds on YouTube) returns at once."""
        if not self._checking.acquire(blocking=False):
            return
        try:
            self._check()
        finally:
            self._checking.release()

    def _check(self):
        if self._ended or self._stopped or not self._parts:
            return
        now, head = self.clock(), self.head_s()
        if head >= self.max_s or now - self._started_at >= self.max_s + WALL_MARGIN_S:
            log.info("recording %s reached the %.0f h cap", self.video_id, self.max_s / 3600)
            self.stop()
            self._ended = True
            return
        if head > self._progress_head:
            self._progress_head, self._progress_at = head, now
        last = self._parts[-1]
        code = last.proc.poll()
        if code is None:
            if now - self._progress_at >= STALL_S:
                if not self._is_live():
                    if not self._stopped:
                        log.info("recording %s stalled and the stream is over", self.video_id)
                        self.stop()
                        self._ended = True
                else:
                    log.warning("recording %s stalled at %.0f s while live; restarting",
                                self.video_id, head)
                    last.proc.terminate()
                    self._progress_at = now
            return
        last.reader.join(timeout=5)
        if self._exited_at is None:
            self._exited_at = now
        if not self._still_live_now(now):
            log.info("recording %s ended with the stream (exit %s)", self.video_id, code)
            self._ended = True
            self._whole = code == 0 and self.require_first_segment
            return
        if self._stopped or now - self._exited_at < self.exit_grace_s:
            return
        log.warning("recording %s stopped (exit %s) while still live; restarting",
                    self.video_id, code)
        # Only while the rewind window still reaches the first segment; past
        # it this raises, and the recording's VOD path takes the game.
        self._require_first_segment()
        self._spawn()
        self._exited_at, self._progress_at = None, now
        self._live_answer = (None, None)

    def _still_live_now(self, now):
        asked, answer = self._live_answer
        if asked is None or now - asked >= LIVE_ASK_S:
            answer = self._is_live()
            self._live_answer = (now, answer)
        return answer

    def ended(self) -> bool:
        """A plain read: the manager's thread decides, in check()."""
        return self._ended

    def whole(self) -> bool:
        """Whether the recording holds the whole stream: from the first
        segment until yt-dlp finished it cleanly because the stream ended. A
        cap, a stall, a stop or a failed exit may have cut its tail off, so
        none of them counts."""
        return self._whole

    def stop(self):
        self._stopped = True
        for part in self._parts:
            if part.proc.poll() is None:
                part.proc.terminate()
                try:
                    part.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    part.proc.kill()

    # --- what readers see -----------------------------------------------------

    def _current(self):
        with self._lock:
            best = self._parts[0]
            for part in self._parts[1:]:
                if part.head >= best.head:
                    best = part
            return best

    @property
    def path(self) -> Path:
        return self._current().path

    def head_s(self) -> float:
        return self._current().head if self._parts else 0.0

    # --- YouTube --------------------------------------------------------------

    def _extractor_args(self):
        args = []
        if self.pot_provider:
            args += ["--extractor-args", f"youtubepot-bgutilhttp:base_url={self.pot_provider}"]
        if self.cookies:
            args += ["--cookies", str(self.cookies)]
        return args

    def _info(self):
        return hls.info(self.video_id, pot_provider=self.pot_provider, cookies=self.cookies)

    def _resolve_hls(self):
        """The media playlist yt-dlp will record, to check where it begins;
        its format is the one yt-dlp is then told to record."""
        f = hls.pick_format(self._info())
        self._format_id = f.get("format_id") if f else None
        return f["url"] if f else None

    @staticmethod
    def _fetch_text(url):
        return hls.fetch_text(url)

    def _still_live(self) -> bool:
        try:
            return self._info().get("live_status") == "is_live"
        except Exception as exc:  # noqa: BLE001 - unknown is not over
            log.warning("could not ask whether %s is still live: %s", self.video_id, exc)
            return True
