"""An end posted before it has settled (`LiveSession(early_ends=True)`): once
its house is cleared and every rock of it was seen arriving. It is confirmed
when it settles, or dropped and built again if the footage since has moved it.
"""

from types import SimpleNamespace

import pytest

from curling_score import analyze
from curling_score.detect import release
from curling_score.game import format as format_mod, segment
from curling_score.game.segment import EndSegment, GameSegment, Sample
from curling_score.live import session as live
from tests.test_live_session import NOW, Pipeline, Recording, panel, run_until


# Practice in the bottom house to 600 s, then an end every 900 s, top first:
# stones for 780 s, then a cleared sheet for 120 s until the next one begins.
PLAY_S, END_S, N_ENDS = 780, 900, 4


def play(t):
    if t < 600:
        return 0, 3
    k, into = divmod(t - 600, END_S)
    if k >= N_ENDS or into >= PLAY_S:
        return 0, 0
    return (5, 0) if k % 2 == 0 else (0, 5)


def samples_of(activity, until_s, from_s=None):
    t = (int(from_s // 5) + 1) * 5.0 if from_s is not None else 0.0
    out = []
    while t <= until_s:
        top, bottom = activity(t)
        out.append(Sample(t=t, top_stones=top, bottom_stones=bottom))
        t += 5.0
    return out


class Early(Pipeline):
    """``whole``: which ends (by number) have all their rocks counted when
    they are tried early."""

    def __init__(self, activity=play, whole=lambda number, end: True):
        super().__init__()
        self.activity, self.whole = activity, whole
        self.tried = []

    def samples(self, path, setups, from_s, until_s, detector=None):
        return samples_of(self.activity, until_s, from_s)

    def build_end(self, ctx, game, end, prev_end_s):
        if ctx.whole_only:
            self.tried.append((end.number, end.end_s))
            if not self.whole(end.number, end):
                return None, None
        built, closed = super().build_end(ctx, game, end, prev_end_s)
        self.built[-1].update(early=ctx.whole_only, end_s=end.end_s, house=end.house)
        return built, closed


def session(pipe, rec, published, early_ends=True, said=None):
    return live.LiveSession(
        video_id="liveVid0001", url="https://www.youtube.com/watch?v=liveVid0001",
        recording=rec, fmt=format_mod.FOURS, pipeline=pipe, sheet=3,
        publish=lambda d: published.append((rec.head, d)),
        progress=(said.append if said is not None else lambda m: None),
        now=lambda: NOW, early_ends=early_ends)


def play_out(pipe, until_s=5400.0, **kw):
    rec, pub, said = Recording(), [], []
    s = session(pipe, rec, pub, said=said, **kw)
    run_until(s, rec, until_s)
    return s, rec, pub, said


def finish(s, rec):
    rec.finished = True
    while s.step():
        pass
    assert s.done


def timeless(doc):
    """``doc`` without the time it was written at, on the real clock."""
    assert "analysed_at" in doc["source"]
    return {**doc, "source": {k: v for k, v in doc["source"].items() if k != "analysed_at"}}


def first_posted(pub, number):
    return next(head for head, d in pub
                if any(e["number"] == number for g in d["games"] for e in g["ends"]))


class TestTheCandidate:
    def test_a_cleared_house_after_a_whole_end_is_one(self):
        # Top end 600-1380 s, sheet empty from there.
        got = segment.settled_ends(samples_of(play, 1410.0), early_clear_s=segment.EARLY_CLEAR_S)
        assert [e.number for e in got[-1].ends] == [1, 2]
        assert got[-1].closed is False

    def test_only_when_asked_for(self):
        assert [e.number for e in segment.settled_ends(samples_of(play, 1410.0))[-1].ends] == [1]

    def test_not_until_the_house_has_been_empty_long_enough(self):
        for until in (1300.0, 1380.0, 1390.0):
            got = segment.settled_ends(samples_of(play, until),
                                       early_clear_s=segment.EARLY_CLEAR_S)
            assert [e.number for e in got[-1].ends] == [1], until

    def test_not_an_end_too_short_to_be_whole(self):
        def short(t):
            return play(t) if t < 600 + 500 else (0, 0)
        got = segment.settled_ends(samples_of(short, 1160.0), early_clear_s=segment.EARLY_CLEAR_S)
        assert [e.number for e in got[-1].ends] == [1]

    def test_a_panel_that_cannot_be_read_is_not_an_empty_house(self):
        samples = [s if s.t < 1380 else
                   Sample(t=s.t, top_stones=0, bottom_stones=0, top_playable=False)
                   for s in samples_of(play, 1410.0)]
        got = segment.settled_ends(samples, early_clear_s=segment.EARLY_CLEAR_S)
        assert [e.number for e in got[-1].ends] == [1]

    def test_it_only_ever_adds_one_end_to_the_settled_ones(self):
        samples = samples_of(play, 4600.0)
        for n in range(1, len(samples) + 1, 4):
            settled = segment.settled_ends(samples[:n])
            early = segment.settled_ends(samples[:n], early_clear_s=segment.EARLY_CLEAR_S)
            a = [(g.index, e) for g in settled for e in g.ends]
            b = [(g.index, e) for g in early for e in g.ends]
            assert b[:len(a)] == a and len(b) - len(a) in (0, 1)

    def test_held_after_wants_more_than_a_stone_passing_through(self):
        def at(*counts):
            return [Sample(t=5.0 * i, top_stones=c, bottom_stones=0)
                    for i, c in enumerate(counts)]
        passing = [1] * segment.PASSING_KEYFRAMES
        assert not segment.held_after(at(0, *passing, 0, *passing, 0), "top", 0.0, 100.0)
        assert segment.held_after(at(0, *passing, 1, 0), "top", 0.0, 100.0)
        assert not segment.held_after(at(0, *passing, 1, 0), "bottom", 0.0, 100.0)


class TestPosting:
    def test_an_end_goes_out_soon_after_its_house_is_cleared(self):
        _, _, on, _ = play_out(Early())
        _, _, off, _ = play_out(Early(), early_ends=False)
        for number, stones_until in ((2, 1380.0), (3, 2280.0), (4, 3180.0)):
            assert first_posted(on, number) <= stones_until + 90.0
            assert first_posted(off, number) >= stones_until + 300.0

    def test_off_by_default(self):
        s = live.LiveSession(video_id="v", url="u", recording=Recording(),
                             fmt=format_mod.FOURS, pipeline=Early())
        assert s.early_ends is False
        pipe = Early()
        play_out(pipe, early_ends=False)
        assert pipe.tried == []

    def test_each_end_is_built_once_and_then_confirmed(self):
        pipe = Early()
        s, _, _, said = play_out(pipe)
        assert [b["end"] for b in pipe.built] == [1, 2, 3, 4, 5]
        assert [b["early"] for b in pipe.built] == [False, True, True, True, True]
        assert sum("confirmed" in m for m in said) == 4
        assert s.early == {}

    def test_the_next_ends_run_up_starts_where_the_early_one_closed(self):
        pipe = Early()
        play_out(pipe)
        for a, b in zip(pipe.built, pipe.built[1:]):
            assert b["prev_end_s"] == a["end_s"] - 20.0

    def test_an_end_once_posted_is_in_every_document_after(self):
        _, _, pub, _ = play_out(Early())
        counts = [len(d["games"][0]["ends"]) for _, d in pub]
        assert counts == sorted(counts)

    def test_the_board_is_read_again_when_it_is_confirmed(self):
        pipe, rec, pub = Early(), Recording(), []
        s = session(pipe, rec, pub)
        while rec.head < 5400.0:
            rec.head += 30.0
            while True:
                before = len(pipe.boards_read), len(pub)
                did = s.step()
                if did == "confirmed":
                    assert len(pipe.boards_read) == before[0] + 1
                    assert len(pub) == before[1] + 1
                if not did:
                    break

    def test_the_final_document_is_the_one_there_would_have_been(self):
        def final(early_ends):
            s, rec, pub, _ = play_out(Early(), until_s=4000.0, early_ends=early_ends)
            finish(s, rec)
            return timeless(pub[-1][1])
        assert final(True) == final(False)

    def test_the_stream_ending_settles_an_end_posted_early(self):
        s, rec, pub, said = play_out(Early(), until_s=1440.0)
        assert list(s.early) == [(0, 2)]
        finish(s, rec)
        assert s.early == {}
        assert sum("confirmed" in m for m in said) == 1
        assert [e["number"] for e in pub[-1][1]["games"][0]["ends"]] == [1, 2]
        assert pub[-1][1]["live"]["in_progress"] is False

    def test_next_end_due_says_what_step_will_do(self):
        """The lane gives the turn to a stream by ``next_end_due``: work it
        does not name would never be done, or done out of turn."""
        for whole in (lambda n, e: True, lambda n, e: False, lambda n, e: n % 2 == 0):
            rec = Recording()
            s = session(Early(whole=whole), rec, [])
            while rec.head < 5400.0:
                rec.head += 30.0
                while True:
                    due = s.next_end_due()
                    did = s.step()
                    if did != "calibrated":
                        assert (due is not None) == (
                            did in ("end", "early", "confirmed", "withdrawn")), (rec.head, did)
                    if not did:
                        break


class TestAnEndThatIsNotWhole:
    def test_waits_to_settle_as_it_would_have(self):
        pipe = Early(whole=lambda n, e: False)
        _, _, on, _ = play_out(pipe)
        _, _, off, _ = play_out(Early(), early_ends=False)
        assert [b["end"] for b in pipe.built] == [1, 2, 3, 4, 5]
        assert not any(b["early"] for b in pipe.built)
        assert [(h, timeless(d)) for h, d in on] == [(h, timeless(d)) for h, d in off]

    def test_is_tried_only_once(self):
        pipe = Early(whole=lambda n, e: False)
        play_out(pipe)
        assert [n for n, _ in pipe.tried] == [2, 3, 4, 5]

    def test_is_tried_again_once_more_rocks_have_come(self):
        """A takeout empties the house for 40 s, ten minutes in."""
        def takeout(t):
            return (0, 0) if 1200 <= t < 1240 else play(t)
        pipe = Early(activity=takeout, whole=lambda n, e: n != 2 or e.end_s > 1300)
        s, _, pub, _ = play_out(pipe)
        tries = [end_s for n, end_s in pipe.tried if n == 2]
        assert len(tries) == 2
        assert tries[0] < 1210 and tries[1] > 1370
        assert first_posted(pub, 2) <= 1380 + 90
        assert s.early == {}


class TestAnEndThatMoved:
    def moved(self, t):
        """All rocks counted, the house empty for 60 s -- and then more play
        in the same house: the end was not over."""
        if 1200 <= t < 1260:
            return 0, 0
        return play(t)

    def test_is_built_again_when_it_settles(self):
        pipe = Early(activity=self.moved)
        s, _, pub, said = play_out(pipe)
        assert sum("built again" in m for m in said) == 1
        assert [(b["end"], b["early"]) for b in pipe.built][:3] == [(1, False), (2, True),
                                                                   (2, False)]
        early, again = pipe.built[1], pipe.built[2]
        assert early["prev_end_s"] == again["prev_end_s"]
        assert early["end_s"] < 1210 and again["end_s"] > 1370
        assert s.early == {}

    def test_the_end_after_it_runs_up_from_where_it_closed_in_the_end(self):
        pipe = Early(activity=self.moved)
        play_out(pipe)
        again = next(b for b in pipe.built if b["end"] == 2 and not b["early"])
        after = next(b for b in pipe.built if b["end"] == 3)
        assert after["prev_end_s"] == again["end_s"] - 20.0

    def test_the_final_document_is_the_one_there_would_have_been(self):
        def final(early_ends):
            s, rec, pub, _ = play_out(Early(activity=self.moved), until_s=4500.0,
                                      early_ends=early_ends)
            finish(s, rec)
            return timeless(pub[-1][1])
        assert final(True) == final(False)


# --- the build itself ---------------------------------------------------------

GAME = GameSegment(index=0, start_s=1000.0, end_s=1900.0,
                   ends=[EndSegment(number=1, house="top", start_s=1000.0, end_s=1900.0)])


class WentOn(Exception):
    pass


@pytest.fixture
def rocks_seen(monkeypatch):
    """`build_one_end` with the rocks named: ``arrived`` seen arriving,
    ``released`` seen only leaving the thrower's hand."""
    def go(arrived, released=0, whole_only=True, reason=release.REASON):
        ins = [SimpleNamespace(t_enter=1000.0 + 50 * i, t_rest=1020.0 + 50 * i,
                               color=("red", "yellow")[i % 2]) for i in range(arrived)]
        outs = [SimpleNamespace(t_enter=1900.0 + i, reason=reason) for i in range(released)]
        monkeypatch.setattr(analyze.sequence, "detect_spans",
                            lambda path, specs, end_s, det=None: [[] for _ in specs])
        monkeypatch.setattr(analyze.delivery, "find_deliveries", lambda *a, **k: ins)
        monkeypatch.setattr(analyze.secondpass, "search", lambda *a, **k: [])
        monkeypatch.setattr(analyze.release, "find_and_pair",
                            lambda far, y, arrivals, seq, **k: ([], {}, outs))
        monkeypatch.setattr(analyze.farfollow, "place",
                            lambda un, by, arr, seq, **k: (arr, by, un, 0))
        monkeypatch.setattr(analyze.farfollow, "taken_back", lambda *a: [])
        monkeypatch.setattr(analyze.fit, "drop_clearing", lambda cands, *a, **k: cands)
        monkeypatch.setattr(analyze.fit, "released_ids", lambda *a: set())
        monkeypatch.setattr(analyze.fit, "paired_ids", lambda *a: set())
        monkeypatch.setattr(analyze.fit, "fit_end", lambda cands, **k: cands[:16])

        def went_on(*a, **k):
            raise WentOn
        monkeypatch.setattr(analyze.endcheck, "check", went_on)
        ctx = analyze.EndContext(
            path="rec.ts", read_path="rec.ts",
            read_setups={"top": panel(False), "bottom": panel(True)}, sideviews=None,
            detector=None, broom_model=None, line_model=None, fmt=format_mod.FOURS,
            use_cache=False, one_pass=True, whole_only=whole_only)
        return analyze.build_one_end(ctx, GAME, GAME.ends[0], None, None)
    return go


class TestWholeOnly:
    def test_sixteen_arrivals_are_built(self, rocks_seen):
        with pytest.raises(WentOn):
            rocks_seen(16)

    def test_fifteen_are_not(self, rocks_seen):
        assert rocks_seen(15) == (None, None)

    def test_a_release_with_no_arrival_is_not_a_rock_yet(self, rocks_seen):
        assert rocks_seen(15, released=1) == (None, None)

    @pytest.mark.parametrize("reason", [release.REASON_REST, release.REASON_THROUGH])
    def test_one_followed_to_where_it_finished_is(self, rocks_seen, reason):
        """Year-End Classic 2026 draw 2 sheet 2, ends 4 and 6: the overhead
        lost one rock's arrival, and it was followed to its finish."""
        with pytest.raises(WentOn):
            rocks_seen(15, released=1, reason=reason)

    def test_a_settled_end_is_built_whatever_it_has(self, rocks_seen):
        with pytest.raises(WentOn):
            rocks_seen(12, released=1, whole_only=False)
