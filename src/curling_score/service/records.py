"""The records the service keeps, and what each one is for.

A *run* is one pass of the pipeline over one video (or a window of it). A
*source* is one game, the thing a person means by "this game". A *chart* is
one link, pinned to the run that produced its game, carrying everything the
people holding that link have entered. Jobs queue runs for the worker; the
rest is bookkeeping.

Plain dataclasses with plain values -- strings, numbers, datetimes, lists,
dicts -- so any document store can hold them without a mapping layer.
"""

import hashlib
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime

# "live": a stream still being played, with the ends settled so far published.
RUN_STATUSES = ("pending_approval", "queued", "processing", "live", "ready",
                "failed")
# A job is a recording to analyse whole, or a stream to follow while it plays.
# Live jobs are claimed first; a record from before kinds is a recording.
# "practice" reads a sheet's cameras while someone practises on it.
# "camera_live" is a league game read from its sheet's cameras instead of the
# stream, and "camera_vod" one read again from those cameras' kept files.
# "camera_standby" records a sheet's cameras from its league's schedule start,
# until the sheet's stream is found and the job becomes its "camera_live"
# (playlists.standbys).
JOB_KINDS = ("vod", "live", "practice", "camera_live", "camera_vod", "camera_standby")
# The jobs only a worker that can see the club's cameras may take.
CAMERA_KINDS = ("practice", "camera_live", "camera_vod", "camera_standby")
# Where a playlist's live games are read from.
PLAYLIST_INPUTS = ("youtube", "cameras")
JOB_STATES = ("queued", "running", "done", "failed")
FAIL_KINDS = ("transient", "blocked", "permanent")


def _from_dict(cls, data: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


@dataclass
class Run:
    id: str
    video_id: str
    processing_version: str
    status: str
    created_at: datetime
    window_start_s: float | None = None
    window_end_s: float | None = None
    title: str | None = None
    channel_id: str | None = None
    duration_s: float | None = None
    sheet: int | None = None
    published_at: datetime | None = None
    games: list = field(default_factory=list)   # [{index, start_s, end_s, ends}]
    playlist_id: str | None = None
    league: str | None = None
    # "fours" or "doubles"; None is a record from before formats, read as fours
    format: str | None = None
    # "vod" or "live", as on the run's job. A live run is published end by
    # end while its stream plays; "standby" is a sheet's cameras recorded
    # ahead of its stream, which becomes "live" when the stream is found
    # (its `video_id` a name we made up until then); `revised_at` changes with every publish,
    # the way `ready_at` does at completion, so each is served fresh.
    kind: str = "vod"
    # "cameras" for a practice watch read from the club's own cameras, whose
    # `video_id` is a name we made up (practice.camera_video_id), not a
    # YouTube id, and for a league game read from its sheet's cameras (its
    # `video_id` is the stream's); None for everything read from YouTube.
    source: str | None = None
    # A camera league game's stream was seen over (the poller): the worker is
    # told to stop recording its cameras.
    stream_ended_at: datetime | None = None
    # A camera game's every delivery is clipped (service/gameclips.queue_auto):
    # the auto clip jobs asked for at its completion, and when the last of
    # them finished -- the workers keep its camera files until then.
    auto_clips: list = field(default_factory=list)
    clipped_at: datetime | None = None
    # A camera game recorded from a little before its stream's scheduled start
    # (playlists.standbys): the stream it waits for, and when its cameras
    # opened. A sheet's games in a row know each other: the earlier learns
    # when the next opened (handoff_at), and says where its own game ended
    # (own_until), from which the next is read. wall_t0 is the wall time of
    # its video's t = 0 (the shots' links to a neighbouring stream).
    expected_video_id: str | None = None
    opened_at: datetime | None = None
    prev_run_id: str | None = None
    next_run_id: str | None = None
    handoff_at: datetime | None = None
    own_until: datetime | None = None
    wall_t0: float | None = None
    wall_t0_end: float | None = None
    revised_at: datetime | None = None
    timeline_key: str | None = None
    meta_key: str | None = None
    error: str | None = None
    ready_at: datetime | None = None

    def covers(self, start_s: float | None) -> bool:
        """Whether the part of the video this run analysed includes ``start_s``."""
        if self.window_start_s is None:
            return True
        if start_s is None:
            return False
        return self.window_start_s <= start_s <= (self.window_end_s or float("inf"))

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class Job:
    id: str
    run_id: str
    state: str
    created_at: datetime
    run_after: datetime
    attempts: int = 0
    max_attempts: int = 4
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    phase: str | None = None
    fraction: float | None = None
    message: str | None = None
    progress_at: datetime | None = None
    phase_started_at: datetime | None = None
    # Seconds each finished phase took, so the page can show where the time
    # went rather than only where the job is.
    phase_timings: dict = field(default_factory=dict)
    error: str | None = None
    error_kind: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    kind: str = "vod"
    # How many times YouTube has refused this job: its step on
    # api.BLOCKED_LADDER_S. Blocks do not count against max_attempts.
    blocked_retries: int = 0

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class Source:
    id: str
    video_id: str
    game_start_s: float
    game_end_s: float
    current_run_id: str
    game_index: int
    created_at: datetime
    title: str | None = None
    sheet: int | None = None
    league: str | None = None
    # "fours" or "doubles"; None is a record from before formats, read as fours
    format: str | None = None
    played_at: datetime | None = None
    # Who played, by the colour they threw. Per game rather than per video:
    # the league is the same all night, the teams are not. Set by hand -- the
    # detector reads stones, not scoreboards -- and served into the timeline,
    # where the report has been headed "red" and "yellow" for want of them.
    team_red: str | None = None
    team_yellow: str | None = None
    # The colours that played with three, if anybody has said. On the game
    # for the same reason as the names, and served into every chart of it:
    # api.game_doc credits that team's rocks 3/3/2 (format.short_throw_table).
    # None is nobody.
    short_handed: list[str] | None = None
    # The ends a doubles pair threw the other way round -- the one who
    # throws 1st & 5th threw 2nd-4th -- per colour, if anybody has said:
    # {"red": {"ends": [4, 5], "by": uid, "at": iso}}, the ends by the
    # number they were detected with (timeline.end_identity). On the game
    # for the same reason as the names, and served into every chart of it:
    # api.game_doc re-credits both partners' rocks in those ends. A colour
    # nobody switched has no key.
    switched_ends: dict | None = None
    # Where the game actually starts, once somebody has told us -- and how
    # many ends are left once the warm-up in front of it is dropped.
    #
    # Club streams open with practice. The sheet never sits empty for
    # GAME_GAP_S while players are sliding rocks, so segment_games cannot call
    # it a separate game, and each block of it clears MIN_END_S, so it arrives
    # as leading ends of the real one. Nothing in the video says where the
    # practice stops; the person submitting does, in "Game starts at".
    #
    # It lives here rather than on the Chart that carried the time because the
    # practice belongs to the *game*. Keeping it per chart left the review
    # link, the catalogue and every later chart of the same game still showing
    # the warm-up, with only the one chart whose owner happened to type a time
    # coming out clean.
    play_start_s: float | None = None
    play_ends: int | None = None
    # The YouTube playlist the club published the stream in, which is the
    # club's own name for the league ("2025-2026 Tuesday Super League"). Found
    # by playlist_index, never typed: `league` above is the label people edit,
    # and it drifts ("Super", "Spring Thursday") where this does not.
    playlist_id: str | None = None
    playlist_title: str | None = None
    # Both teams' thinking time for the game as the review link serves it --
    # after the warm-up is trimmed -- so the thinking report can rank a league
    # without loading a 1 MB timeline per game. Keyed by the run and the play
    # start it was read from; when either moves it is stale until refreshed.
    thinking: dict | None = None
    # The rocks the ice report reads from this game -- one row per draw that
    # came to rest in the house untouched -- as columns, from the same trimmed
    # document as `thinking` and keyed the same way (service/ice_rows.py). So
    # the weekly report adds up a week of games without loading a timeline per
    # game.
    ice: dict | None = None
    # This page's game is now part of another page's: a newer run read two
    # games as one (a pause the empty sheet took for a changeover, joined by
    # the board). Hidden from the catalogue, and /g/ follows the pointer; a
    # later run that splits the game again takes the page back.
    merged_into: str | None = None
    # The current run read this game as practice (timeline.is_practice: no
    # board card and few rocks kept). Left out of the catalogue and the nightly
    # review; the page still opens. Each run's reading replaces the last.
    practice: bool = False
    # Said by hand (POST /api/admin/sources/{id}/practice) and kept through any
    # later run: True hides a game the rule missed, False lists one it caught.
    practice_override: bool | None = None
    # Scores people typed in for the ends the wall board never gave one, by
    # the game's end number as a string: {"4": {"red", "yellow", "by", "at"}}.
    # On the game, like the team names, so every chart of it shows them.
    # Gaps only: timeline.apply_entered_scores never lets one beat the board.
    entered_scores: dict = field(default_factory=dict)

    to_dict = asdict
    from_dict = classmethod(_from_dict)

    @property
    def is_practice(self) -> bool:
        """Practice, by hand if anyone said, else by the current run."""
        return self.practice if self.practice_override is None else self.practice_override


@dataclass
class Chart:
    id: str
    share_slug: str
    video_id: str
    run_id: str
    created_at: datetime
    updated_at: datetime
    requested_start_s: float | None = None
    requested_sheet: int | None = None
    source_id: str | None = None
    game_index: int | None = None
    snap_distance_s: float | None = None
    # The team this chart belongs to, if any. NOT an access-control field:
    # /c/ stays writable by anyone holding it, signed in or not, and that is
    # deliberate. What it decides is which chart teammates land on and whose
    # list it shows up in. Beware `where("team_id", "==", None)` -- Firestore
    # treats an absent field and a null one as different, so that query misses
    # every chart written before this field existed.
    team_id: str | None = None
    owner_user_id: str | None = None
    # This chart's link now shows another chart: the team already had one for
    # this game. The link keeps working -- lookup follows the pointer -- so
    # nobody's bookmark ever breaks.
    superseded_by: str | None = None
    # The same collision, but this chart already had grading in it. Two
    # people's charting is never merged automatically; a banner is recoverable
    # and a bad merge is not.
    duplicate_of: str | None = None
    overrides: dict = field(default_factory=dict)
    # Who last touched each override key, and when: {key: {"by", "at"}}. Kept
    # beside the overrides rather than inside them because apply_overrides
    # splats a patch straight onto the shot, so anything stored in there would
    # flow into export.json and on into training labels. `at` is an ISO string
    # -- restore.py's field revival is one level deep and will not descend.
    overrides_meta: dict = field(default_factory=dict)
    overrides_version: int = 0
    submitter_ip_hash: str | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class User:
    """Somebody who signed in.

    ``id`` is the Firebase UID, not the Google ``sub``: it stays put if a
    second sign-in provider is ever linked, and it is what every Firebase API
    speaks. Using it as the document id means no lookup table.
    """

    id: str
    created_at: datetime
    email: str | None = None
    email_verified: bool = False
    name: str | None = None
    picture_url: str | None = None
    last_seen_at: datetime | None = None
    share_shots: bool = False
    """Whether their teammates may read their "My shots" report. Off until
    they say so: plays were private when they were saved."""
    hand: str | None = None
    """"right" or "left": the hand they throw with, saved by their practice
    Start. Part 2 (team sessions) reads it."""
    role: str | None = None
    """None, "validated" or "admin" (one of ROLES). Validated accounts may
    rename a game's teams -- public names, usually a skip's surname -- which
    is all a role grants beyond being signed in. An admin is validated too,
    and may list the accounts and validate them. One field rather than two
    flags, so there is no admin who is not validated."""

    to_dict = asdict
    from_dict = classmethod(_from_dict)


ROLES = ("validated", "admin")


@dataclass
class Team:
    """A few people who chart together, and the games they share.

    Members are a list on the team rather than documents of their own. The
    question asked most often is "is this person on this chart's team", and the
    team id comes from the chart -- so this answers it with one read of a
    document we usually already have, and ArrayUnion/ArrayRemove make joining
    and leaving atomic without a transaction. Reach for membership documents
    when roles or joined-at dates are wanted; the repo's team_members() and
    teams_for_user() exist so that swap stays a two-method change.
    """

    id: str
    name: str
    owner_user_id: str
    created_at: datetime
    member_ids: list = field(default_factory=list)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class Invite:
    """A link that adds whoever opens it to a team."""

    id: str
    team_id: str
    created_by_user_id: str
    created_at: datetime
    expires_at: datetime | None = None
    max_uses: int | None = None
    uses: int = 0
    revoked_at: datetime | None = None

    def usable(self, now: datetime) -> bool:
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and self.expires_at <= now:
            return False
        return self.max_uses is None or self.uses < self.max_uses

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class SigninRelay:
    """An emailed sign-in link held behind a short code.

    The link opened in a browser other than the one that asked (a phone mail
    app's own browser), so that page leaves the link here and the asking
    browser trades the code for it. Ten minutes, once, and `misses` counts
    the wrong codes so a six-digit code can't be guessed at.
    """

    id: str
    code: str
    link: str
    created_at: datetime
    expires_at: datetime
    misses: int = 0

    def live(self, now: datetime) -> bool:
        return self.expires_at > now

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class Worker:
    id: str
    last_seen_at: datetime
    version: str | None = None
    model_id: str | None = None
    gpu: str | None = None
    current_job_id: str | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class WatchedPlaylist:
    id: str
    playlist_id: str
    label: str
    created_at: datetime
    enabled: bool = True
    last_polled_at: datetime | None = None
    last_seen_video_ids: list = field(default_factory=list)
    failures: int = 0
    last_error: str | None = None
    # When to look. Weekly windows in the club's time, e.g. league night:
    # [{"days": ["thu"], "start": "18:00", "end": "23:30"}]. Inside one the
    # playlist is polled every `live_poll_s`, to catch a stream as it goes
    # live; outside, every `idle_poll_s`, or never when that is None.
    schedule: list = field(default_factory=list)
    live_poll_s: float = 180.0
    idle_poll_s: float | None = 3600.0
    # Where its live games are read from: "cameras" (each sheet's own cameras,
    # up to the API's CAMERA_MAX_SHEETS at once; the stream for the rest) or
    # "youtube" (the stream). The cameras unless a playlist says otherwise,
    # those saved before there was a choice among them.
    input: str = "cameras"
    # The schedule window (its start, ISO) the sheets' standbys were opened
    # for, and the sheets opened: each sheet once a window.
    standby_window: str | None = None
    standby_sheets: list = field(default_factory=list)
    # Each sheet's stream still to come, as the last poll saw it: [{"video_id",
    # "sheet", "scheduled_at" (ISO)}]. Its cameras are recorded from a little
    # before (playlists.standbys).
    upcoming: list = field(default_factory=list)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class PlaylistIndexEntry:
    """One of a channel's YouTube playlists, and the videos in it.

    YouTube lists a playlist's videos but has no call for a video's playlists,
    so the only way to learn which league a stream was published under is to
    index the channel. A cache of YouTube, rebuilt by playlist_index.refresh,
    so the backup leaves it out.
    """

    id: str                     # YouTube's playlist id
    channel_id: str
    title: str
    item_count: int
    scanned_at: datetime
    video_ids: list = field(default_factory=list)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class Flag:
    """Somebody pointed at a rock and said what is wrong with it.

    `where` is worked out by the server from the link the flag was sent from
    -- chart, source, run, video, pipeline version -- and is never taken from
    the browser; `place` is what the browser showed. Kept out of the chart
    entirely: overrides flow into export.json and on into training labels,
    and a complaint about a chart is not a label.
    """

    id: str
    created_at: datetime
    note: str
    where: dict = field(default_factory=dict)
    place: dict = field(default_factory=dict)
    status: str = "open"                  # "open" | "resolved"
    resolved_at: datetime | None = None
    overrides_version: int | None = None
    user: dict | None = None              # {"uid", "email"} when signed in
    ip_hash: str | None = None
    # "viewer": somebody pressed ⚑ Flag. "auto": the nightly review found
    # something (curling_score.autoreview), and `findings` says what, rock by
    # rock -- each {check, strength, end, rock, detail, t_video_s}.
    origin: str = "viewer"
    findings: list = field(default_factory=list)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


def review_id(source_id: str, run_id: str) -> str:
    """One review per game per run; a run retried in place replaces it."""
    return f"{source_id}_{run_id}"


@dataclass
class Review:
    """What the nightly review read in one game: each end's coverage, which
    later nights' baseline is made of; what it found; and the flag it raised.

    `run_ready_at` is the run's `ready_at` when it was read. A run retried in
    place finishes again later, and that is how the review knows to read it
    again. `error` is why the game could not be read; such a game is not
    tried again by later calls.
    """

    id: str
    source_id: str
    run_id: str
    reviewed_at: datetime
    video_id: str | None = None
    game_index: int | None = None
    format: str | None = None             # "fours" | "doubles"
    run_ready_at: datetime | None = None
    processing_version: str | None = None
    ends: list = field(default_factory=list)       # autoreview.EndMetrics dicts
    findings: list = field(default_factory=list)   # autoreview.Finding dicts
    notes: list = field(default_factory=list)
    flag_id: str | None = None
    error: str | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class TeamNameEdit:
    """Somebody named a game's teams, or renamed them.

    The names are public -- on the game, in the game list, in the league's
    thinking report -- and anyone signed in may change them on any game. This
    is how a name typed in spite is traced to whoever typed it and put back.
    Nothing serves it but the admin route. `before` and `after` hold only the
    colours this edit changed, ``{"red": "Rice"}``; None is no name.
    """

    id: str
    source_id: str
    user_id: str
    at: datetime
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


def play_id(user_id: str, source_id: str) -> str:
    """The id of a person's tag on a game: derived from the pair, so there is
    only ever one, and saving again replaces it rather than adding another."""
    import hashlib

    return hashlib.sha256(f"{user_id}|{source_id}".encode()).hexdigest()[:32]


@dataclass
class Play:
    """Which rocks of a game a person threw: their team's colour and their
    slot in the throwing order, so the "My shots" report can pick them out.

    `slot` counts from 1 in the game's format -- fours 1-4 for lead to skip,
    doubles 1 and 2 for players A and B. It names the throwing order, not who
    held the broom: a skip who throws third is slot 3.

    `chart_id` is the chart the tag was saved from, whose grading the report
    then reads (refined shot types, reordered rocks, doubles role swaps). It
    is that chart's edit link, so it is a capability and never leaves the
    server. None when the tag was saved from a game's public review page,
    which has no grading. `link` says which kind of page it was: "c", "s"
    or "g".
    """

    id: str
    user_id: str
    source_id: str
    color: str                         # "red" | "yellow"
    slot: int
    created_at: datetime
    updated_at: datetime
    format: str = "fours"
    chart_id: str | None = None
    link: str = "g"
    starred: list[str] = field(default_factory=list)
    """The rocks they starred, by name (gameclips.rock_name), oldest first.
    Kept when the colour or slot changes: a name only matches their own
    rocks, so switching back finds them again."""

    to_dict = asdict
    from_dict = classmethod(_from_dict)


CLIP_JOB_STATES = ("queued", "running", "done", "failed")


@dataclass
class ClipJob:
    """Clips of some of one play's rocks, to be cut from one run's video by
    the clips worker (service/clipworker.py) -- the only thing that claims
    these. A queue of its own, apart from `Job`: a `Job` stands for its run,
    and the job routes write the run's status from it, where a clip job only
    reads the run it was cut for.

    ``spec`` is all the worker cuts from: ``{"calibration": {"left",
    "right"}, "rocks": [rock specs]}`` (service/gameclips.player_rocks), so
    it never loads a timeline. ``rocks`` is what came of each once done:
    name -> ``{"clip": True, "overlay"?}`` or ``{"clip": None, "reason"}``.
    The jobs are the record of a play's clips; nothing is written to the
    play, so saving it again never loses them.
    """

    id: str
    play_id: str
    user_id: str
    source_id: str
    run_id: str
    video_id: str
    state: str
    created_at: datetime
    run_after: datetime
    spec: dict = field(default_factory=dict)
    attempts: int = 0
    max_attempts: int = 3
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    rocks: dict = field(default_factory=dict)

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class PracticeWatch:
    """One sheet's cameras being watched: the work a worker does for
    it (a practice run and job), and what it last published -- its throws live
    in the run's practice.json. Every practice session on the sheet while it
    runs is a window on it."""

    id: str
    sheet: int
    video_id: str
    run_id: str
    job_id: str
    created_at: datetime
    status: str = "starting"          # starting | calibrating | watching | ended | failed
    revised_at: datetime | None = None
    recorded_s: float | None = None
    throws: int = 0
    busy_s: float | None = None
    error: str | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class PracticeSession:
    """A person's practice: the throws on a sheet between their Start and
    their Stop (or the time it ran out). `hand` turns curl into in- or
    out-turn; `hidden` are throws they said were not theirs. `color` is the
    one colour they throw, when they share the sheet with a partner throwing
    the other: the other colour's rocks read as hidden, but for those in
    `kept`, which they said were theirs after all (a misread colour)."""

    id: str
    user_id: str
    sheet: int
    watch_id: str
    started_at: datetime
    hand: str = "right"
    ended_at: datetime | None = None
    end_reason: str | None = None     # stop | idle | max | league | stream_ended | failed
    hidden: list = field(default_factory=list)
    color: str | None = None          # red | yellow | None (every rock)
    kept: list = field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.ended_at is None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class ApiKey:
    """A key a person made on the site for an app of theirs to push with:
    today, a sensor app's timings into their practice sessions, and nothing
    else -- it is never a sign-in. Only the secret's hash is kept; the secret
    itself is shown once, when it is made."""

    id: str
    user_id: str
    name: str
    sha256: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class SensorTiming:
    """One throw as a person's own sensors timed it: ``short_s`` from the back
    line to the throwing hog line, ``long_s`` hog line to hog line, and
    ``hog_at``, when it crossed the throwing hog line by the app's clock. It
    belongs to the session whose window held ``hog_at`` and is paired with a
    camera throw when the session is read (service/practice.match_timings).
    ``at``/``at_is`` are what the app said: one crossing's time, and which.
    ``clock_offset_s`` is our clock less the phone's, from the push's
    ``sent_at``; ``hog_at`` has it added. None when the app sent no sent_at,
    and ``hog_at`` is then on the phone's clock."""

    id: str
    user_id: str
    session_id: str
    client_id: str
    hog_at: datetime
    at: datetime
    at_is: str                        # back | hog | far
    received_at: datetime
    short_s: float | None = None
    long_s: float | None = None
    key_id: str | None = None
    clock_offset_s: float | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


def sensor_timing_id(user_id: str, client_id: str) -> str:
    """The app names each timing, so a push sent twice lands once; the
    person's id is in it so two people's apps can never collide."""
    return "st_" + hashlib.sha256(f"{user_id}\n{client_id}".encode()).hexdigest()[:24]


# Members' labelling: small questions put to many members, each answered by
# the same few people the way an item's `max_labels` says (service/repo.py).
# "box" is a rock the detector found, to be boxed or called not-a-rock;
# "release" is a delivery, to be marked where the hand lets go; "player" is an
# overhead frame, to box the people in it.
LABEL_KINDS = ("box", "release", "player")
# "pending" is made but not yet handed out; "open" is being labelled; "done"
# has its labels; "retired" was skipped by too many to be worth asking.
LABEL_STATES = ("pending", "open", "done", "retired")


def label_answer_id(item_id: str, uid: str) -> str:
    """One answer per member per item, so a second submit has one place to land."""
    return f"{item_id}__{uid}"


@dataclass
class LabelItem:
    """One thing for members to label, and where it stands.

    ``payload`` is what the page shows and ``reference`` is the answer already
    known, for a check item -- it stays on the server and never reaches a
    member. The hold is a lease: whoever was handed the item has until
    ``hold_until`` to answer before another member may be given it.
    ``labelled_by`` and ``skipped_by`` keep a member from being offered the
    same item twice.
    """

    id: str
    kind: str
    created_at: datetime
    batch: str
    payload: dict
    state: str = "pending"
    n_labels: int = 0
    labelled_by: list = field(default_factory=list)
    skipped_by: list = field(default_factory=list)
    skips: int = 0
    hold_uid: str | None = None
    hold_until: datetime | None = None
    reference: dict | None = None
    done_at: datetime | None = None

    to_dict = asdict
    from_dict = classmethod(_from_dict)


@dataclass
class LabelAnswer:
    """One member's answer to one item, kept after the item is done.
    ``discarded`` is an answer an admin dropped (a member we don't trust): it
    stays on file but no longer counts toward its item."""

    id: str
    item_id: str
    kind: str
    uid: str
    at: datetime
    seconds: float
    answer: dict
    discarded: bool = False

    to_dict = asdict
    from_dict = classmethod(_from_dict)
