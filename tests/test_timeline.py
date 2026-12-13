import json

import pytest

from curling_score import timeline
from curling_score.detect.rocks import Detection
from curling_score.game import scoreboard as SB, shots as S
from curling_score.game import split


def det(color, x, y):
    return Detection(color=color, x_m=x, y_m=y, x_px=0.0, y_px=0.0,
                     area_px=150.0, confidence=0.9)


def shot(n, color, stones, t=100.0, missing=False):
    return S.Shot(number=n, color=color, stones=list(stones), t_rest_s=t,
                  missing=missing)


class TestBuildEnd:
    def test_reads_a_detected_score_off_the_final_house(self):
        # The detected score. The end's "score" is the board's -- see
        # TestTheBoardIsTheScore -- and this is the figure it is checked with.
        final = [det("yellow", 0.1, 0.0), det("red", 1.0, 0.0)]
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[shot(1, "red", []), shot(2, "yellow", final)],
        )
        assert end["detected_score"] == {"red": 0, "yellow": 1}

    def test_reads_the_hammer_from_who_threw_first(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[shot(1, "red", []), shot(2, "yellow", [])],
        )
        assert end["hammer"] == "yellow"

    def test_labels_every_shot_the_way_a_curler_says_it(self):
        end = timeline.build_end(
            number=3, house="top", start_s=0.0, end_s=900.0,
            shots=[shot(i, "red" if i % 2 else "yellow", []) for i in range(1, 10)],
        )
        assert end["shots"][0]["label"] == "3rd end, lead's first rock"
        assert end["shots"][4]["label"] == "3rd end, second's first rock"
        assert end["shots"][8]["label"] == "3rd end, third's first rock"

    def test_scores_from_the_last_house_actually_seen(self):
        # A trailing delivery that was never observed carries no stones. Scoring
        # from it turned real ends into blanks on the reference VOD.
        final = [det("yellow", 0.1, 0.0), det("red", 1.0, 0.0)]
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[shot(1, "red", []), shot(2, "yellow", final),
                   shot(3, "red", [], missing=True)],
        )
        assert end["detected_score"] == {"red": 0, "yellow": 1}

    def test_reports_which_shot_the_score_was_read_from(self):
        final = [det("yellow", 0.1, 0.0)]
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[shot(1, "red", final), shot(2, "yellow", [], missing=True)],
        )
        assert end["scored_from_shot"] == 1

    def test_an_end_with_no_shots_detects_no_score(self):
        end = timeline.build_end(number=1, house="top", start_s=0.0, end_s=1.0, shots=[])
        assert end["detected_score"] == {"red": 0, "yellow": 0}
        assert end["hammer"] is None


class TestBuildGame:
    def test_accumulates_the_running_score(self):
        ends = [
            {"number": 1, "score": {"red": 0, "yellow": 2}},
            {"number": 2, "score": {"red": 1, "yellow": 0}},
        ]
        board = SB.BoardScores(
            per_end={1: ends[0]["score"], 2: ends[1]["score"]},
            unread_ends=(), final={"red": 1, "yellow": 2},
        )
        game = timeline.build_game(0, 0.0, 1800.0, ends, board=board)
        assert game["final"] == {"red": 1, "yellow": 2}
        assert game["ends"][0]["running"] == {"red": 0, "yellow": 2}
        assert game["ends"][1]["running"] == {"red": 1, "yellow": 2}


class TestSerialisation:
    def test_the_timeline_round_trips_through_json(self):
        final = [det("yellow", 0.1, 0.0)]
        end = timeline.build_end(1, "top", 0.0, 900.0, [shot(1, "red", final)])
        doc = timeline.build_document(
            video_id="VXU9xwmugRg", url="u", sheet=2, duration_s=14392.0,
            calibration={}, games=[timeline.build_game(0, 0.0, 900.0, [end])],
        )
        assert json.loads(json.dumps(doc)) == doc

    def test_every_shot_carries_a_deep_link_to_the_video(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, [shot(1, "red", [], t=61.4)])
        doc = timeline.build_document(
            video_id="VXU9xwmugRg", url="u", sheet=2, duration_s=1.0,
            calibration={}, games=[timeline.build_game(0, 0.0, 900.0, [end])],
        )
        link = doc["games"][0]["ends"][0]["shots"][0]["youtube_url"]
        assert link == "https://youtu.be/VXU9xwmugRg?t=61"


class TestHammerCrossCheck:
    """The hammer read from deliveries is checked against the rules."""

    def test_a_consistent_game_is_marked_agreeing(self):
        ends = [
            {"number": 1, "score": {"red": 0, "yellow": 1}, "hammer": "red"},
            {"number": 2, "score": {"red": 1, "yellow": 0}, "hammer": "red"},
            {"number": 3, "score": {"red": 0, "yellow": 0}, "hammer": "yellow"},
        ]
        game = timeline.build_game(0, 0.0, 900.0, ends)
        assert game["hammer_consistent"] is True
        assert [e["hammer_expected"] for e in game["ends"]] == \
               ["red", "red", "yellow"]

    def test_an_impossible_chain_is_flagged(self):
        # Red cannot hold the hammer in every end while also scoring.
        ends = [
            {"number": 1, "score": {"red": 1, "yellow": 0}, "hammer": "red"},
            {"number": 2, "score": {"red": 1, "yellow": 0}, "hammer": "red"},
        ]
        game = timeline.build_game(0, 0.0, 900.0, ends)
        assert game["hammer_consistent"] is False

    def test_ends_with_no_detected_hammer_do_not_break_it(self):
        ends = [
            {"number": 1, "score": {"red": 0, "yellow": 1}, "hammer": None},
            {"number": 2, "score": {"red": 1, "yellow": 0}, "hammer": None},
        ]
        game = timeline.build_game(0, 0.0, 900.0, ends)
        assert game["hammer_consistent"] is None


class TestMovingAShot:
    """`before` on a patch says the shot was really thrown before another.

    The filler's blanks land at the end of a short end when nothing says
    otherwise; the charter watching the video often knows better. Moving the
    blank has to renumber the end -- the thrower is read off the number -- and
    keep every correction filed where it was.
    """

    def _doc(self):
        def s(n, color, inferred=False):
            return {"number": n, "color": color, "color_inferred": inferred,
                    "missing": inferred, "state_known": not inferred,
                    "label": f"4th end, shot {n}", "position": "lead"}
        return {"games": [{"index": 0, "ends": [{"number": 4, "shots": [
            s(1, "red"), s(2, "yellow"), s(3, "red"), s(4, "yellow"),
            s(5, "red", True), s(6, "yellow", True)]}]}]}

    def _shots(self, overrides):
        return timeline.apply_overrides(self._doc(), overrides)["games"][0]["ends"][0]["shots"]

    def test_two_blanks_moved_to_the_front_lead_the_end(self):
        got = self._shots({"0.4.5": {"before": 1}, "0.4.6": {"before": 1}})
        assert [s["id"] for s in got] == [5, 6, 1, 2, 3, 4]
        assert [s["number"] for s in got] == [1, 2, 3, 4, 5, 6]

    def test_the_throwers_follow_the_new_numbers(self):
        got = self._shots({"0.4.5": {"before": 1}, "0.4.6": {"before": 1}})
        assert got[2]["label"] == "4th end, lead's second rock"
        assert got[2]["rock_of_player"] == 2 and got[2]["position"] == "lead"
        assert got[4]["label"] == "4th end, second's first rock"
        assert [s["has_hammer"] for s in got] == [False, True] * 3

    def test_blanks_take_the_colour_the_alternation_needs(self):
        # The blanks were red/yellow at the tail; in front of a red rock they
        # have to be red then yellow, so the seen rock keeps its own colour.
        got = self._shots({"0.4.5": {"before": 1}, "0.4.6": {"before": 1}})
        assert [s["color"] for s in got] == ["red", "yellow"] * 3
        assert got[2]["color_inferred"] is False

    def test_a_seen_rock_never_changes_colour(self):
        got = self._shots({"0.4.5": {"before": 2}, "0.4.6": {"before": 2}})
        assert [s["id"] for s in got] == [1, 5, 6, 2, 3, 4]
        assert [s["color"] for s in got] == ["red", "yellow", "red", "yellow", "red", "yellow"]

    def test_a_colour_set_by_hand_on_a_blank_is_kept(self):
        got = self._shots({"0.4.6": {"before": 1, "color": "red"}})
        assert got[0]["id"] == 6 and got[0]["color"] == "red"

    def test_corrections_stay_filed_under_the_original_number(self):
        got = self._shots({"0.4.5": {"before": 1}, "0.4.1": {"user_score": 3}})
        moved_first = got[1]
        assert moved_first["id"] == 1 and moved_first["number"] == 2
        assert moved_first["user_score"] == 3 and moved_first["corrected"] is True

    def test_applying_twice_is_the_same_as_once(self):
        ov = {"0.4.5": {"before": 1}, "0.4.6": {"before": 1}, "0.4.3": {"user_score": 2}}
        once = timeline.apply_overrides(self._doc(), ov)
        twice = timeline.apply_overrides(json.loads(json.dumps(once)), ov)
        assert once == twice

    def test_an_end_nobody_moved_is_untouched(self):
        got = self._shots({"0.4.3": {"user_score": 2}})
        assert "id" not in got[0]
        assert [s["number"] for s in got] == [1, 2, 3, 4, 5, 6]
        assert got[0]["label"] == "4th end, shot 1"

    def test_a_target_that_does_not_exist_moves_nothing(self):
        got = self._shots({"0.4.5": {"before": 99}})
        assert [s["number"] for s in got] == [1, 2, 3, 4, 5, 6]
        assert "id" not in got[0]


class TestTimingFields:
    """The split and the clock reach the document, and say when they cannot."""

    def _shot(self, n, color, t_rest, t_rel=None, y_enter=4.5, side_view_saw_it=True,
              far_seen=True):
        from curling_score.detect.delivery import Delivery
        from curling_score.detect.release import Release
        tr, t, y = [], t_rest - 6.0, y_enter
        while y >= 0.2:
            tr.append((round(t, 3), 0.0, round(y, 4)))
            y -= 0.08
            t += 0.1
        dv = Delivery(color=color, t_enter=tr[0][0], t_rest=t_rest,
                      entry_y_m=y_enter, rest_x_m=0.0, rest_y_m=tr[-1][2],
                      travel_m=y_enter - tr[-1][2], track=tuple(tr))
        rel = None
        if t_rel is not None:
            rt, tt, yy = [], t_rel, -2.0
            while yy <= 4.8:
                rt.append((round(tt, 3), 0.05, round(yy, 4)))
                yy += 0.4
                tt += 0.2
            rel = Release(color=color, t=rt[0][0], y_exit_m=rt[-1][2],
                          speed_m_s=2.0, track=tuple(rt))
        # Standing in for the two passes analyze runs after the rules: the side
        # view's throwing-end crossing (``hogtime``), ~3.2 s after the release
        # at this track's pace, and the destination crossing (``fartime``) just
        # after the arrival is first seen. ``side_view_saw_it`` and
        # ``far_seen`` turn each off.
        t_hog = t_rel + 3.2 if rel is not None and side_view_saw_it else None
        far = split.FarCrossing(t=tr[0][0] + 0.1) if far_seen else None
        return S.Shot(number=n, color=color, stones=[det(color, 0.1, 0.2)],
                      t_rest_s=t_rest, delivery=dv, release=rel, t_hog_s=t_hog,
                      far_crossing=far)

    def test_a_measured_shot_carries_its_split_and_clock(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0),
                   self._shot(2, "yellow", 160.0, t_rel=130.0)],
        )
        second = end["shots"][1]
        assert second["t_release_s"] == pytest.approx(130.0)
        assert second["t_tee_s"] == pytest.approx(131.0, abs=0.05)
        assert second["long_split_s"] is not None
        assert second["thinking_time_s"] == pytest.approx(26.0, abs=0.1)
        assert end["splits_measured"] == 2

    def test_the_video_starts_the_lead_in_before_the_release(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0),
                   self._shot(2, "yellow", 160.0)],
        )
        released, unseen = end["shots"]
        assert released["t_video_s"] == pytest.approx(70.0 - timeline.VIDEO_LEAD_IN_S)
        # Nobody saw the second one leave the hand: it is put a typical flight
        # before its arrival.
        assert unseen["t_video_s"] == pytest.approx(
            unseen["t_enter_s"] - timeline.RELEASE_TO_ARRIVAL_S - timeline.VIDEO_LEAD_IN_S)

    def test_a_panel_crossing_with_no_side_view_hog_has_no_split(self):
        """One method per game: even though the release track crosses the
        panel's own hog line (the throwing panel's own tripwire would see it),
        the side view refusing to report ``t_hog_s`` must leave this
        shot unmeasured. The panel must never step in as a per-shot
        fallback -- catches a revert of the ``timeline.py`` call site back to
        the panel's own crossing."""
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0,
                              side_view_saw_it=False)],
        )
        shot = end["shots"][0]
        assert shot["long_split_s"] is None
        assert end["splits_measured"] == 0

    def test_a_shot_with_no_far_crossing_has_no_split(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0, far_seen=False)])
        assert end["shots"][0]["long_split_s"] is None
        assert end["splits_measured"] == 0

    def test_a_release_says_which_camera_it_came_from(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0), self._shot(2, "yellow", 160.0)],
        )
        one, two = end["shots"]
        assert one["release_source"] == "overhead"
        assert two["release_source"] is None

    def test_a_release_the_long_camera_filled_in_is_marked_so(self):
        from dataclasses import replace
        shot = self._shot(1, "red", 100.0, t_rel=70.0)
        shot.release = replace(shot.release, source="side")
        end = timeline.build_end(number=1, house="top", start_s=0.0, end_s=900.0,
                                 shots=[shot])
        assert end["shots"][0]["release_source"] == "side"

    def test_a_shot_with_no_release_reports_none_rather_than_zero(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0), self._shot(2, "yellow", 160.0)],
        )
        for s in end["shots"]:
            assert s["t_release_s"] is None
            assert s["long_split_s"] is None
            assert s["thinking_time_s"] is None
        assert end["splits_measured"] == 0
        assert end["thinking_time"]["measured_shots"] == 0
        assert end["thinking_time"]["unmeasured_shots"] == 2

    def test_the_end_totals_the_clock_by_colour(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0),
                   self._shot(2, "yellow", 160.0, t_rel=130.0)],
        )
        assert end["thinking_time"]["yellow"] == pytest.approx(26.0, abs=0.1)
        assert end["thinking_time"]["red"] == 0.0
        assert end["thinking_time"]["anomalies"] == 0

    def test_a_game_adds_its_ends_up(self):
        one = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0),
                   self._shot(2, "yellow", 160.0, t_rel=130.0)],
        )
        two = dict(one, number=2)
        game = timeline.build_game(0, 0.0, 1800.0, [one, two])
        assert game["thinking_time"]["yellow"] == pytest.approx(
            2 * one["thinking_time"]["yellow"], abs=0.01)
        assert game["splits_measured"] == 2 * one["splits_measured"]

    def test_the_schema_version_says_the_shape_changed(self):
        """4 marks more than a nullability change: `end.score` and
        `game.final` used to hold the detector's inferred score and now hold
        the board's -- the same fields changed *meaning*, not just shape.
        Nothing yet reads schema_version, but the day something does, it must
        not treat a 3 and a 4 alike: a 3 means "score" is inferred, a 4 means
        it is the board's, and presenting one as the other is the exact
        dishonesty this whole scoreboard-OCR effort exists to remove.

        5 adds `target_broom` to every shot: where the skip held the broom, or
        null. A 4 has no such key at all, which readers must treat as null.
        6 adds `line` to every shot: where the rock's thrown line passed the broom,
        or null. A 5 has no such key, which readers must treat as not measured.
        7 adds the document-level `format` block, present only when the game is
        not four-player; a document without one is fours.
        8 adds `delivery` to every measured line: the rock from its rest to
        1.5 m past the throwing hog line, [t, y, x] every 0.1 s. A 7's line
        has no such key, which readers must treat as not measured -- not as a
        rock the camera never followed, which is an empty list.
        9 adds `spin` to every shot: rpm at release from the camera facing the
        thrower, or null when not read. An 8 has no such key, which readers
        must treat as not measured -- the viewer shows no Rotation figure.
        10 adds each line's `slide`, `release_line` and `set`, fits the final
        line over 9 ft past the hog line (`final_refused` when it cannot), and
        drops `confirmed`."""
        assert timeline.SCHEMA_VERSION == 10

    def test_a_placeholder_shot_has_no_timings(self):
        end = timeline.build_end(
            number=1, house="top", start_s=0.0, end_s=900.0,
            shots=[self._shot(1, "red", 100.0, t_rel=70.0),
                   shot(2, "yellow", [], missing=True)],
        )
        assert end["shots"][1]["long_split_s"] is None
        assert end["shots"][1]["thinking_time_s"] is None


class TestTheBoardIsTheScore:
    """Detected scores stay computed -- they are the only thing that can tell
    a misread board from a correct one -- but they are not the game's score."""

    def test_an_end_takes_its_score_from_the_board(self):
        end = timeline.build_end(1, "top", 0.0, 100.0, [],
                                 board_score={"red": 0, "yellow": 2})
        assert end["score"] == {"red": 0, "yellow": 2}
        assert end["score_source"] == "board"

    def test_an_unread_end_has_no_score(self):
        end = timeline.build_end(1, "top", 0.0, 100.0, [], board_score=None)
        assert end["score"] is None
        assert end["score_source"] is None

    def test_the_detected_score_is_kept_but_set_apart(self):
        end = timeline.build_end(1, "top", 0.0, 100.0, [], board_score=None)
        assert "detected_score" in end
        assert end["detected_score"] == {"red": 0, "yellow": 0}

    def test_the_running_score_stops_at_the_first_unread_end(self):
        ends = [
            timeline.build_end(1, "top", 0.0, 10.0, [], board_score={"red": 0, "yellow": 1}),
            timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score=None),
            timeline.build_end(3, "top", 20.0, 30.0, [], board_score={"red": 2, "yellow": 0}),
        ]
        game = timeline.build_game(0, 0.0, 30.0, ends)
        assert game["ends"][0]["running"] == {"red": 0, "yellow": 1}
        assert game["ends"][1]["running"] is None
        assert game["ends"][2]["running"] is None

    def test_a_blank_end_is_a_real_score_and_not_an_unread_one(self):
        # The distinction the whole feature exists for: an end nobody scored
        # was read off the board as 0-0 and must keep the running total going.
        ends = [
            timeline.build_end(1, "top", 0.0, 10.0, [], board_score={"red": 0, "yellow": 1}),
            timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score={"red": 0, "yellow": 0}),
            timeline.build_end(3, "top", 20.0, 30.0, [], board_score={"red": 2, "yellow": 0}),
        ]
        game = timeline.build_game(0, 0.0, 30.0, ends)
        assert game["ends"][1]["score"] == {"red": 0, "yellow": 0}
        assert game["ends"][1]["running"] == {"red": 0, "yellow": 1}
        assert game["ends"][2]["running"] == {"red": 2, "yellow": 1}

    def test_the_final_is_unknown_when_the_board_left_an_end_unread(self):
        board = SB.BoardScores(per_end={1: {"red": 0, "yellow": 1}},
                               unread_ends=(2,), final=None)
        ends = [timeline.build_end(1, "top", 0.0, 10.0, [],
                                   board_score={"red": 0, "yellow": 1}),
                timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score=None)]
        game = timeline.build_game(0, 0.0, 20.0, ends, board=board)
        assert game["final"] is None

    def test_the_detected_final_is_kept_for_the_agreement_check(self):
        board = SB.BoardScores(per_end={1: {"red": 0, "yellow": 1}},
                               unread_ends=(), final={"red": 0, "yellow": 1})
        ends = [timeline.build_end(1, "top", 0.0, 10.0, [],
                                   board_score={"red": 0, "yellow": 1})]
        game = timeline.build_game(0, 0.0, 10.0, ends, board=board)
        assert game["final"] == {"red": 0, "yellow": 1}
        assert game["detected"]["final"] == {"red": 0, "yellow": 0}
        assert game["detected"]["score_by_end"] == [{"red": 0, "yellow": 0}]

    def test_a_game_with_no_board_has_no_score_at_all(self):
        ends = [timeline.build_end(1, "top", 0.0, 10.0, [], board_score=None)]
        game = timeline.build_game(0, 0.0, 10.0, ends, board=None)
        assert game["final"] is None
        assert game["ends"][0]["score"] is None
        assert game["ends"][0]["running"] is None

    def test_the_hammer_chain_runs_off_board_scores(self):
        """The rules fix the hammer sequence from the scores. Those scores are
        now the board's, so a detection mistake cannot bend the chain."""
        ends = [
            timeline.build_end(1, "top", 0.0, 10.0, [], board_score={"red": 0, "yellow": 1}),
            timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score={"red": 1, "yellow": 0}),
        ]
        ends[0]["hammer"] = "red"
        game = timeline.build_game(0, 0.0, 20.0, ends)
        assert game["ends"][1]["hammer_expected"] == "red"

    def test_the_hammer_chain_stops_at_the_first_unread_end(self):
        ends = [
            timeline.build_end(1, "top", 0.0, 10.0, [], board_score={"red": 0, "yellow": 1}),
            timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score=None),
            timeline.build_end(3, "top", 20.0, 30.0, [], board_score={"red": 1, "yellow": 0}),
        ]
        ends[0]["hammer"] = "red"
        game = timeline.build_game(0, 0.0, 30.0, ends)
        assert game["ends"][2]["hammer_expected"] is None


class TestTrimmingThePracticeOff:
    """A start time given at submission is a floor on the game, not a hint.

    Club streams open with practice: players slide rocks for twenty minutes
    before the first end. The sheet never sits empty long enough for
    :func:`segment.segment_games` to call that a separate game, and each block
    of it clears ``MIN_END_S``, so the practice arrives as leading ends with a
    handful of shots each -- numbered, scored, and ahead of the real first end.
    The submitter said where the game starts; this is where that gets used.
    """

    def _house(self, score):
        """A final house the detector would read back as ``score``."""
        if not score:
            return []
        for color in ("red", "yellow"):
            if score.get(color):
                other = "yellow" if color == "red" else "red"
                return ([det(color, 0.1 * (i + 1), 0.0) for i in range(score[color])]
                        + [det(other, 1.0, 0.0)])
        return []

    def _end(self, number, start_s, n_shots, score=None):
        # Board and detector agree here, so the practice is the only thing
        # that can pull them apart -- which is what these tests are about.
        house = self._house(score)
        shots = [shot(i, "red" if i % 2 else "yellow",
                      house if i == n_shots else [])
                 for i in range(1, n_shots + 1)]
        return timeline.build_end(number=number, house="top", start_s=start_s,
                                  end_s=start_s + 300.0, shots=shots,
                                  board_score=score or {"red": 0, "yellow": 0})

    def _doc(self, ends):
        return {"games": [timeline.build_game(0, ends[0]["start_s"],
                                              ends[-1]["end_s"], ends)]}

    def _practice_doc(self):
        """The shape the Year End Classic chart arrived in: three, then seven."""
        return self._doc([
            self._end(1, 0.0, 6, {"red": 0, "yellow": 1}),
            self._end(2, 530.0, 5),
            self._end(3, 1135.0, 11),
            self._end(4, 1515.0, 16, {"red": 0, "yellow": 1}),
            self._end(5, 2385.0, 16, {"red": 1, "yellow": 0}),
            self._end(6, 3280.0, 16),
            self._end(7, 4210.0, 16),
        ])

    def _ends(self, doc):
        return doc["games"][0]["ends"]

    def test_leading_practice_ends_are_dropped(self):
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert [e["start_s"] for e in self._ends(got)] == [1515.0, 2385.0, 3280.0, 4210.0]

    def test_the_survivors_are_numbered_from_one(self):
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert [e["number"] for e in self._ends(got)] == [1, 2, 3, 4]

    def test_the_shots_are_relabelled_to_the_new_end(self):
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert self._ends(got)[0]["shots"][0]["label"] == "1st end, lead's first rock"

    def test_corrections_stay_filed_under_the_number_they_were_saved_with(self):
        # What the charter graded as "0.4.3" was the fourth end when they
        # graded it. Renumbering it to the first must not lose that work.
        doc = timeline.trim_to_start(self._practice_doc(), 1440.0)
        got = timeline.apply_overrides(doc, {"0.4.3": {"user_score": 3}})
        first = self._ends(got)[0]
        assert first["id"] == 4 and first["number"] == 1
        assert first["shots"][2]["user_score"] == 3

    def test_the_running_score_forgets_the_practice(self):
        # The practice's yellow point is gone from the running total: the
        # kept ends are 0-1 then 1-0, so it stands at 1-1 and not 1-2.
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert [e["running"] for e in self._ends(got)][-1] == {"red": 1, "yellow": 1}
        assert got["games"][0]["detected"]["final"] == {"red": 1, "yellow": 1}

    def test_the_game_starts_where_its_first_real_end_does(self):
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert got["games"][0]["start_s"] == 1515.0

    def test_a_full_end_before_the_start_time_stops_the_trim(self):
        # The guard. Sixteen rocks were thrown, so this was a real end
        # whatever time was typed into the box -- a fat chart is recoverable,
        # a silently amputated one is not.
        doc = self._doc([self._end(1, 0.0, 16), self._end(2, 900.0, 16),
                         self._end(3, 1800.0, 16)])
        got = timeline.trim_to_start(doc, 1500.0)
        assert [e["number"] for e in self._ends(got)] == [1, 2, 3]
        assert "id" not in self._ends(got)[0]

    def test_a_short_end_after_the_start_time_is_kept(self):
        # Conceded, or the detector lost rocks. Either way it is the game.
        doc = self._doc([self._end(1, 0.0, 5), self._end(2, 1600.0, 7),
                         self._end(3, 2500.0, 16)])
        got = timeline.trim_to_start(doc, 1440.0)
        assert [e["start_s"] for e in self._ends(got)] == [1600.0, 2500.0]

    def test_no_start_time_changes_nothing(self):
        doc = self._practice_doc()
        assert timeline.trim_to_start(doc, None) == doc

    def test_a_start_time_before_the_first_end_changes_nothing(self):
        doc = self._practice_doc()
        assert timeline.trim_to_start(doc, 0.0) == doc

    def test_it_never_empties_a_game(self):
        # Every end short and the start time past all of them: the time points
        # at nothing. One end left standing beats a chart with no game in it.
        doc = self._doc([self._end(1, 0.0, 5), self._end(2, 600.0, 6),
                         self._end(3, 1200.0, 4)])
        got = timeline.trim_to_start(doc, 99999.0)
        assert [e["number"] for e in self._ends(got)] == [1]
        assert self._ends(got)[0]["id"] == 3

    def test_trimming_twice_is_the_same_as_once(self):
        once = timeline.trim_to_start(self._practice_doc(), 1440.0)
        twice = timeline.trim_to_start(json.loads(json.dumps(once)), 1440.0)
        assert once == twice

    def test_it_leaves_the_pristine_document_alone(self):
        doc = self._practice_doc()
        before = json.dumps(doc)
        timeline.trim_to_start(doc, 1440.0)
        assert json.dumps(doc) == before

    def test_the_scoreboard_verdict_is_recomputed_against_the_real_game(self):
        # The board on the wall shows the game, never the practice, so a
        # disagreement caused by practice scores has to clear when they go.
        doc = self._practice_doc()
        doc["games"][0]["scoreboard"] = {
            "final": {"red": 1, "yellow": 1}, "per_end": None,
            "agrees_with_detection": False,
        }
        got = timeline.trim_to_start(doc, 1440.0)
        assert got["games"][0]["scoreboard"]["agrees_with_detection"] is True
        assert all(e["scoreboard_agrees"] is True for e in self._ends(got))

    def test_the_boards_final_rides_through_the_trim(self):
        # What the wall says the game finished is a fact about the wall, not a
        # total over the ends that survived, so dropping the practice cannot
        # rewrite it -- and must not blank it either.
        doc = self._practice_doc()
        doc["games"][0]["scoreboard"] = {"final": {"red": 1, "yellow": 1},
                                         "per_end": None}
        doc["games"][0]["final"] = {"red": 1, "yellow": 1}
        got = timeline.trim_to_start(doc, 1440.0)
        assert got["games"][0]["final"] == {"red": 1, "yellow": 1}

    def test_a_game_with_no_board_still_has_no_final_after_trimming(self):
        got = timeline.trim_to_start(self._practice_doc(), 1440.0)
        assert got["games"][0]["final"] is None


class TestTheBoardScoreFollowsTheEndItActuallyIs:
    """C1: how detection cut the stream must never change a score.

    A card's slot is the cumulative score and its digit names the *real* end
    that produced it, so ``scoreboard.per_end`` is keyed by real end number.
    :mod:`analyze` attaches it by *detected* end number, which is the same
    thing only when no practice was detected ahead of the game. One practice
    block and every end carries the next end's score; the trim then renumbers
    the survivors and the shift becomes invisible.

    The board block rides through the trim untouched and is still keyed by
    real end number, and after the trim the first kept end *is* real end one.
    So the trim re-derives each kept end's score from the board rather than
    letting the analyse-time attachment ride through.
    """

    def _end(self, number, start_s, n_shots, board_score):
        shots = [shot(i, "red" if i % 2 else "yellow", [])
                 for i in range(1, n_shots + 1)]
        return timeline.build_end(number=number, house="top", start_s=start_s,
                                  end_s=start_s + 300.0, shots=shots,
                                  board_score=board_score)

    def _doc(self, per_end=None, unread=None):
        """One practice block ahead of two real ends, scores shifted by one.

        The board read real end 1 as yellow +1 and real end 2 as red +2.
        ``analyze`` attached those to detected ends 1 and 2 -- the practice
        block and the first real end -- and left detected end 3 unscored.
        """
        per_end = per_end if per_end is not None else {
            "1": {"red": 0, "yellow": 1}, "2": {"red": 2, "yellow": 0},
        }
        attached = [per_end.get(str(n)) for n in (1, 2, 3)]
        ends = [self._end(1, 0.0, 6, attached[0]),
                self._end(2, 1515.0, 16, attached[1]),
                self._end(3, 2385.0, 16, attached[2])]
        doc = {"games": [timeline.build_game(0, 0.0, 2685.0, ends)]}
        doc["games"][0]["scoreboard"] = {
            "read_at_s": 2600.0, "reads": 1, "final": None,
            "unread_ends": list(unread if unread is not None else [3]),
            "per_end": per_end,
        }
        return doc

    def _ends(self, doc):
        return doc["games"][0]["ends"]

    def test_each_displayed_end_carries_the_board_score_for_the_end_it_is(self):
        got = timeline.trim_to_start(self._doc(), 1440.0)
        assert [e["score"] for e in self._ends(got)] == [
            {"red": 0, "yellow": 1}, {"red": 2, "yellow": 0},
        ]

    def test_a_re_derived_score_still_says_it_came_from_the_board(self):
        got = timeline.trim_to_start(self._doc(), 1440.0)
        assert [e["score_source"] for e in self._ends(got)] == ["board", "board"]

    def test_the_running_total_follows_the_re_derived_scores(self):
        got = timeline.trim_to_start(self._doc(), 1440.0)
        assert [e["running"] for e in self._ends(got)] == [
            {"red": 0, "yellow": 1}, {"red": 2, "yellow": 1},
        ]

    def test_the_key_cannot_name_an_end_the_chart_does_not_have(self):
        # I3, the same root cause: unread_ends is keyed by real end number
        # too, so it has to be renumbered with the table or the viewer's key
        # says "ends 3 were never posted" on a chart that has only two.
        got = timeline.trim_to_start(self._doc(), 1440.0)
        assert got["games"][0]["scoreboard"]["unread_ends"] == []

    def test_an_end_the_board_never_posted_is_still_unread_after_the_trim(self):
        doc = self._doc(per_end={"1": {"red": 0, "yellow": 1}}, unread=[2, 3])
        got = timeline.trim_to_start(doc, 1440.0)
        ends = self._ends(got)
        assert ends[0]["score"] == {"red": 0, "yellow": 1}
        assert ends[1]["score"] is None and ends[1]["running"] is None
        assert got["games"][0]["scoreboard"]["unread_ends"] == [2]

    def test_the_trim_records_whether_the_board_covered_every_kept_end(self):
        both = timeline.trim_to_start(self._doc(), 1440.0)
        assert both["games"][0]["scoreboard"]["accounts_for_every_end"] is True
        short = timeline.trim_to_start(
            self._doc(per_end={"1": {"red": 0, "yellow": 1}}, unread=[2, 3]),
            1440.0)
        assert short["games"][0]["scoreboard"]["accounts_for_every_end"] is False

    def test_a_board_whose_scores_were_withheld_is_placed_by_the_trim(self):
        # Part B withholds the scores when nothing says where the game starts.
        # A start time says exactly that, so the trim puts them back on.
        doc = self._doc()
        doc["games"][0]["scoreboard"]["scores_withheld"] = "no start time"
        for end in doc["games"][0]["ends"]:
            end["score"] = end["score_source"] = None
        got = timeline.trim_to_start(doc, 1440.0)
        assert [e["score"] for e in self._ends(got)] == [
            {"red": 0, "yellow": 1}, {"red": 2, "yellow": 0},
        ]
        assert got["games"][0]["scoreboard"]["scores_withheld"] is None

    def test_a_start_time_that_trims_nothing_still_rescues_withheld_scores(self):
        # Minor 3: a start time at or before the first detected end drops no
        # ends, but it confirms the same fact a genuine trim would -- that
        # this detected end really is the game's first -- so a board
        # withheld for want of exactly that confirmation gets rekeyed here
        # too, rather than being left withheld with nothing left to fix it.
        doc = self._doc()
        doc["games"][0]["scoreboard"]["scores_withheld"] = "no start time"
        for end in doc["games"][0]["ends"]:
            end["score"] = end["score_source"] = None
        got = timeline.trim_to_start(doc, 0.0)
        assert [e["start_s"] for e in self._ends(got)] == [0.0, 1515.0, 2385.0]
        assert [e["score"] for e in self._ends(got)] == [
            {"red": 0, "yellow": 1}, {"red": 2, "yellow": 0}, None,
        ]
        assert got["games"][0]["scoreboard"]["scores_withheld"] is None
        assert got["games"][0]["scoreboard"]["unread_ends"] == [3]

    def test_a_start_time_that_trims_nothing_leaves_a_settled_board_alone(self):
        # No rescue needed, so no rebuild either: a board that was never
        # withheld is untouched by a start time that drops no ends.
        doc = self._doc()
        got = timeline.trim_to_start(doc, 0.0)
        assert got == doc

    def test_a_board_block_with_no_per_end_leaves_the_scores_alone(self):
        doc = self._doc()
        doc["games"][0]["scoreboard"]["per_end"] = None
        got = timeline.trim_to_start(doc, 1440.0)
        assert [e["score"] for e in self._ends(got)] == [
            {"red": 2, "yellow": 0}, None,
        ]

    def test_a_correctly_re_keyed_game_still_shows_a_total(self):
        # N1, the flagship case: the practice is trimmed off and the board
        # covers every kept end, but the board's own "final" was computed
        # pre-trim against the *detected* end count -- practice included --
        # so it came back None even though nothing is actually unread once
        # the practice is gone. The trim must not carry that stale None
        # through: with every kept end scored, the last one's running total
        # already *is* the final.
        got = timeline.trim_to_start(self._doc(), 1440.0)
        assert got["games"][0]["scoreboard"]["unread_ends"] == []
        assert got["games"][0]["final"] == {"red": 2, "yellow": 1}

    def test_a_final_still_withheld_when_an_end_stays_unread(self):
        # The other half: when re-keying still leaves an end unread, the
        # game's final must stay None rather than pick up a partial total.
        doc = self._doc(per_end={"1": {"red": 0, "yellow": 1}}, unread=[2, 3])
        got = timeline.trim_to_start(doc, 1440.0)
        assert got["games"][0]["scoreboard"]["unread_ends"] == [2]
        assert got["games"][0]["final"] is None


class TestWhenTheBoardCannotBePlaced:
    """Part B: with no start time the alignment is genuinely unknowable.

    Nothing says how many leading blocks are practice, so attaching by
    detected end number is only right if there is no practice at all. The
    practice signature is the one the trim already trusts -- a leading end
    short of a full sixteen rocks -- and a board that cannot account for
    every detected end is the other half of the same shift. Together they
    mean the scores cannot be placed, and this design fails closed.
    """

    def _ends(self, first_shots, n_ends=3):
        out = []
        for number in range(1, n_ends + 1):
            n_shots = first_shots if number == 1 else 16
            shots = [shot(i, "red" if i % 2 else "yellow", [])
                     for i in range(1, n_shots + 1)]
            out.append(timeline.build_end(
                number=number, house="top", start_s=300.0 * number,
                end_s=300.0 * number + 200.0, shots=shots,
                board_score={"red": 0, "yellow": 1}))
        return out

    def test_a_short_leading_end_and_a_board_short_of_the_game_withholds(self):
        ends, block = self._ends(6), {}
        assert timeline.settle_board_scores(ends, block, highest_end=2) is False
        assert [e["score"] for e in ends] == [None, None, None]
        assert [e["score_source"] for e in ends] == [None, None, None]

    def test_it_records_why_the_scores_were_withheld(self):
        block = {}
        timeline.settle_board_scores(self._ends(6), block, highest_end=2)
        assert block["scores_withheld"]

    def test_a_full_first_end_means_there_is_no_practice_to_shift_by(self):
        ends, block = self._ends(16), {}
        assert timeline.settle_board_scores(ends, block, highest_end=2) is True
        assert ends[0]["score"] == {"red": 0, "yellow": 1}
        assert block["scores_withheld"] is None

    def test_eight_missed_at_the_start_no_longer_hold_the_board_back(self):
        """The user's rule (12/12): a league game often starts before its
        stream opens, and missing its first rocks must not keep the board
        from being read. Nothing here says the numbering is off, so it
        stands."""
        ends, block = self._ends(16), {}
        for s in ends[0]["shots"][:8]:
            s["missing"] = True
        ends[0]["joined_late"] = 8
        assert timeline.settle_board_scores(ends, block, highest_end=2) is True
        assert block["scores_withheld"] is None

    def test_a_few_missed_at_the_start_read_full_as_the_filler_always_made_them(self):
        ends, block = self._ends(16), {}
        ends[0]["joined_late"] = 4
        assert timeline.settle_board_scores(ends, block, highest_end=2) is True

    @staticmethod
    def _score(cell):
        """'R2' / 'Y1' / '-' as a score; None for an end the board never posted."""
        if cell is None:
            return None
        n = 0 if cell == "-" else int(cell[1:])
        return {"red": n if cell[0] == "R" else 0, "yellow": n if cell[0] == "Y" else 0}

    def _joined_late(self, board, stones, missed=5, hammers=None):
        """A game whose stream opened ``missed`` rocks into end 1 (the 7 pm
        league openings), with the board's and the stones' scores per end and
        who threw last in each ("R"/"Y")."""
        ends = self._ends(16, n_ends=len(stones))
        for s in ends[0]["shots"][:missed]:
            s["missing"] = True
        ends[0]["joined_late"] = missed
        for i, h in enumerate(hammers or ()):
            ends[i]["hammer"] = {"R": "red", "Y": "yellow"}[h]
        for end, b, st in zip(ends, board, stones):
            end["score"] = self._score(b)
            end["score_source"] = None if b is None else "board"
            end["detected_score"] = self._score(st)
        return ends

    def test_a_late_join_keeps_a_board_that_fits_the_ends_as_numbered(self):
        # 12/10 Thursday Mens S3 (s_0Gvrw6pxaIN6rFr2l): five rocks missed, end
        # 8 conceded with no card. The board fits 6 of 7 ends as numbered and
        # none shifted either way -- and its end 4 is the steal the hammer says.
        ends = self._joined_late(["Y1", "R2", "Y2", "Y1", "R1", "Y1", "Y2", None],
                                 ["Y1", "R2", "Y2", "R2", "R1", "Y1", "Y2", "Y1"],
                                 hammers="YRYRRYRR")
        block = {}
        assert timeline.settle_board_scores(ends, block, highest_end=7) is True
        assert ends[3]["score"] == {"red": 0, "yellow": 1}
        assert ends[3]["score_source"] == "board"
        assert block["scores_withheld"] is None

    def test_a_board_that_fits_one_end_later_still_means_practice_in_front(self):
        # Each card matches the stones of the end after its own: the first
        # block was practice, and keying by detected number would put every
        # score one end early.
        ends = self._joined_late(["R1", "Y1", "R2", None], ["Y2", "R1", "Y1", "R2"],
                                 hammers="RYYR")
        block = {}
        assert timeline.settle_board_scores(ends, block, highest_end=3) is False
        assert [e["score"] for e in ends] == [None] * 4
        assert block["scores_withheld"]

    def test_a_board_that_fits_one_end_earlier_is_still_withheld(self):
        # 10/15 Thursday Morning S3 (s_0ZSnNWg0FGjJXVdOD): the stream came up
        # inside end 2, so each card is one end ahead of detection's numbering.
        ends = self._joined_late(["R1", "Y1", "R1", "Y3", None],
                                 ["Y1", "R1", "Y3", "Y2", "R2"], missed=8, hammers="YRYRR")
        block = {}
        assert timeline.settle_board_scores(ends, block, highest_end=4) is False
        assert [e["score"] for e in ends] == [None] * 5

    def test_the_hammer_settles_a_tie_in_the_scores(self):
        # 09/29 Super League S5 (s_15fQx9C6ZeDMd7HKK): one end's score fits as
        # numbered and one fits shifted; who threw last next fits as numbered.
        ends = self._joined_late(["R1", "Y1", None, None], ["R1", "R3", "Y1", "R1"],
                                 hammers="YYRR")
        assert timeline.settle_board_scores(ends, {}, highest_end=2) is True
        assert ends[0]["score"] == {"red": 1, "yellow": 0}

    def test_a_misread_blank_cannot_shift_a_board_the_hammer_agrees_with(self):
        # 10/27 Super League S5 (s_0nTN3an45bKaIwOc...): the stones read the
        # blank end 2 as R1, which lines their R1, Y1 up with the cards one
        # end ahead (2 to 1). The hammer passes exactly as the board says in
        # every end as numbered, and in none shifted.
        ends = self._joined_late(["Y2", "-", "R1", "Y1", None, None, None],
                                 ["Y2", "R1", "Y1", "Y4", "Y4", "Y1", "Y5"],
                                 hammers="YRRYRRR")
        assert timeline.settle_board_scores(ends, {}, highest_end=4) is True
        assert ends[1]["score"] == {"red": 0, "yellow": 0}

    def test_in_doubles_a_blank_passes_the_hammer(self):
        # Who threw last follows doubles' rule as numbered: Y1 hands it to
        # red, the blank passes it back, R1 (a steal) leaves it with yellow.
        # Read with fours' rule the blank looks wrong, and the stones' two
        # matches one end later would win; with doubles' rule they do not.
        import copy
        from curling_score.game import format as F
        ends = self._joined_late(["Y1", "-", "R1", None], ["R9", "Y1", "-", "R9"],
                                 missed=8, hammers="YRYY")
        doubles = copy.deepcopy(ends)
        for e in doubles:
            e["shots_expected"] = 10
        assert timeline.settle_board_scores(ends, {}, highest_end=3) is False
        assert timeline.settle_board_scores(doubles, {}, highest_end=3,
                                            fmt=F.DOUBLES) is True

    def test_a_short_first_end_the_stream_did_not_join_late_still_withholds(self):
        # Practice that starts after the stream opens is not a late join.
        ends = self._joined_late(["R1", "Y1", None], ["R1", "Y1", "R1"])
        ends[0]["joined_late"] = 0
        ends[0]["shots"] = ends[0]["shots"][5:]
        assert timeline.settle_board_scores(ends, {}, highest_end=2) is False

    def test_a_board_that_covers_every_end_cannot_be_shifted(self):
        ends, block = self._ends(6), {}
        assert timeline.settle_board_scores(ends, block, highest_end=3) is True
        assert ends[0]["score"] == {"red": 0, "yellow": 1}

    # What a fours document has always said, word for word: four-player
    # timelines stay byte-identical to what they were before formats.
    FOURS_WORDS = (
        "the game opens with an end short of a full sixteen rocks, so it may be "
        "practice, and the board does not account for every detected end -- which "
        "end each card belongs to cannot be settled without a start time"
    )

    def test_a_fours_game_says_what_it_always_said(self):
        block = {}
        timeline.settle_board_scores(self._ends(6), block, highest_end=2)
        assert block["scores_withheld"] == self.FOURS_WORDS

    def test_a_doubles_game_is_not_told_sixteen_rocks(self):
        from curling_score.game import format as F
        ends = []
        for number in (1, 2, 3):
            n_shots = 4 if number == 1 else 10
            ends.append(timeline.build_end(
                number=number, house="top", start_s=300.0 * number,
                end_s=300.0 * number + 200.0,
                shots=[shot(i, "red" if i % 2 else "yellow", [])
                       for i in range(1, n_shots + 1)],
                board_score={"red": 0, "yellow": 1}, fmt=F.DOUBLES))
        block = {}
        assert timeline.settle_board_scores(ends, block, highest_end=2,
                                            fmt=F.DOUBLES) is False
        assert "sixteen" not in block["scores_withheld"]
        assert "short of a full end" in block["scores_withheld"]
        assert "short of a full end" in timeline.BOARD_ALIGNMENT_UNKNOWN

    def test_whether_the_board_covered_every_end_is_recorded_either_way(self):
        # Part C. R22 suppresses "final" whenever an end is unread, which
        # reads as ordinary conservatism -- and was hiding exactly this.
        block = {}
        timeline.settle_board_scores(self._ends(16), block, highest_end=2)
        assert block["accounts_for_every_end"] is False
        block = {}
        timeline.settle_board_scores(self._ends(16), block, highest_end=3)
        assert block["accounts_for_every_end"] is True


class TestTargetBroom:
    def _end(self, broom):
        from curling_score.game.broomtime import TargetBroom
        s = S.Shot(number=1, color="red", stones=[], t_rest_s=10.0)
        s.target_broom = None if broom is None else TargetBroom(*broom)
        return timeline.build_end(number=1, house="top", start_s=0.0,
                                  end_s=900.0, shots=[s])

    def test_a_held_broom_is_published_in_house_metres(self):
        shot = self._end((0.61234, -0.20456, 0.9, 0.8123))["shots"][0]
        assert shot["target_broom"] == {"x": 0.6123, "y": -0.2046,
                                        "seen": 0.9, "confidence": 0.812}

    def test_no_broom_is_null_not_absent(self):
        shot = self._end(None)["shots"][0]
        assert "target_broom" in shot and shot["target_broom"] is None


class TestLine:
    def _end(self, line):
        s = S.Shot(number=1, color="red", stones=[], t_rest_s=10.0)
        s.line = line
        return timeline.build_end(number=1, house="top", start_s=0.0, end_s=900.0, shots=[s])

    def test_a_measured_line_is_published_in_house_metres(self):
        from curling_score.game.linetime import Line
        line = Line(start=(-0.23151, 38.0712), at_hog_x=-0.75712, at_hog_offset=-0.16333,
                    at_broom_x=-2.35912, miss=-0.71234, curl="right", side="wide",
                    hog_path=((28.3461, -0.75712),), path=((20.0124, -1.18049),),
                    fit_n=53, fit_rms=0.00412)
        got = self._end(line)["shots"][0]["line"]
        assert got == {"start": {"x": -0.2315, "y": 38.071},
                       "at_hog": {"x": -0.7571, "offset_m": -0.1633},
                       "at_broom": {"x": -2.3591, "miss_m": -0.7123},
                       "side": "wide", "curl": "right",
                       "hog_path": [[28.35, -0.757]], "path": [[20.01, -1.18]],
                       "delivery": [],
                       "fit": {"n": 53, "rms_m": 0.0041},
                       "slide": None, "release_line": None, "set": None}

    def test_no_line_is_null_not_absent(self):
        shot = self._end(None)["shots"][0]
        assert "line" in shot and shot["line"] is None

    def test_a_broomless_line_publishes_no_broom_and_its_tee_point(self):
        from curling_score.game.linetime import Line
        line = Line(start=(-0.23151, 38.0712), at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=None, miss=None, curl="right", side=None,
                    hog_path=((28.3461, -0.75712),), path=(),
                    fit_n=41, fit_rms=0.00312, at_tee_x=-1.50049)
        got = self._end(line)["shots"][0]["line"]
        assert got == {"start": {"x": -0.2315, "y": 38.071},
                       "at_hog": {"x": -0.7571, "offset_m": None},
                       "at_broom": None,
                       "side": None, "curl": "right",
                       "hog_path": [[28.35, -0.757]], "path": [],
                       "delivery": [],
                       "fit": {"n": 41, "rms_m": 0.0031},
                       "slide": None, "release_line": None, "set": None,
                       "at_tee": {"x": -1.5005}}

    def test_the_delivery_is_published_in_house_metres_every_tenth_of_a_second(self):
        from curling_score.game.linetime import Line
        line = Line(start=None, at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=-2.35912, miss=-0.71234, curl=None, side=None,
                    hog_path=(), path=(), fit_n=20, fit_rms=0.01,
                    delivery=((-3.0, 37.94712, -0.151234), (0.10000001, 36.5049, -0.14449)))
        got = self._end(line)["shots"][0]["line"]["delivery"]
        assert got == [[-3.0, 37.95, -0.151], [0.1, 36.5, -0.144]]

    def test_the_release_is_published_like_a_delivery_sample(self):
        from curling_score.game.linetime import Line
        line = Line(start=None, at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=-2.35912, miss=-0.71234, curl=None, side=None,
                    hog_path=(), path=(), fit_n=20, fit_rms=0.01,
                    release=(1.2345, 30.1234, -0.14199))
        assert self._end(line)["shots"][0]["line"]["release"] == [1.23, 30.12, -0.142]

    def test_a_line_with_no_release_has_no_release_key(self):
        from curling_score.game.linetime import Line
        line = Line(start=None, at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=-2.35912, miss=-0.71234, curl=None, side=None,
                    hog_path=(), path=(), fit_n=20, fit_rms=0.01)
        assert "release" not in self._end(line)["shots"][0]["line"]

    def test_line_carries_slide_release_and_set(self):
        from curling_score.game import aimlines as A
        from curling_score.game.linetime import Line
        slide = A.AimLine(a=0.1, b=0.0, n=40, n_eff=12.3, rms=0.004, se_m=0.03,
                          at_broom_x=0.1, miss=0.0762, side="narrow", at_tee_x=None, shown=True)
        rel = A.AimLine(a=-0.1, b=0.0, n=60, n_eff=20.0, rms=0.003, se_m=0.02,
                        at_broom_x=-0.1, miss=-0.1016, side="wide", at_tee_x=None, shown=True)
        aset = A.AimSet(m=0.1778, se_m=0.036, shown=True)
        line = Line(start=None, at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=-2.35912, miss=-0.71234, curl="right", side="wide",
                    hog_path=(), path=(), fit_n=20, fit_rms=0.01,
                    slide=slide, release_line=rel, set=aset)
        doc = self._end(line)
        got = doc["shots"][0]["line"]
        assert timeline.SCHEMA_VERSION == 10
        assert got["slide"] == A.aim_json(slide) and got["release_line"] == A.aim_json(rel)
        assert got["set"] == A.set_json(aset)
        assert "confirmed" not in got and "final_refused" not in got

    def test_refused_final_serialises_its_marker(self):
        from curling_score.game.linetime import Line
        held = Line(start=None, at_hog_x=None, at_hog_offset=None, at_broom_x=None, miss=None,
                    curl="right", side=None, hog_path=(), path=(), fit_n=None, fit_rms=None,
                    final_refused=True, held_broom=True)
        got = self._end(held)["shots"][0]["line"]
        assert got["final_refused"] is True and got["fit"] is None
        assert got["at_broom"] == {"x": None, "miss_m": None}
        assert got["at_hog"] == {"x": None, "offset_m": None}
        assert got["curl"] == "right"
        broomless = Line(start=None, at_hog_x=None, at_hog_offset=None, at_broom_x=None,
                         miss=None, curl=None, side=None, hog_path=(), path=(), fit_n=None,
                         fit_rms=None, final_refused=True, held_broom=False)
        assert self._end(broomless)["shots"][0]["line"]["at_broom"] is None

    def test_a_broom_line_has_no_tee_key(self):
        from curling_score.game.linetime import Line
        line = Line(start=None, at_hog_x=-0.75712, at_hog_offset=None,
                    at_broom_x=-2.35912, miss=-0.71234, curl=None, side=None,
                    hog_path=(), path=(), fit_n=20, fit_rms=0.01)
        assert "at_tee" not in self._end(line)["shots"][0]["line"]


from curling_score.game import format as F


class TestTheFormatIsRecorded:
    def test_a_fours_document_has_no_format_block(self):
        doc = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[])
        assert "format" not in doc
        assert doc["schema_version"] == timeline.SCHEMA_VERSION

    def test_a_doubles_document_says_so(self):
        doc = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[],
                                      fmt=F.DOUBLES)
        assert doc["format"] == F.DOUBLES.to_json()

    def test_a_doubles_end_expects_ten_and_labels_by_player(self):
        end = timeline.build_end(1, "top", 0.0, 900.0,
                                 [shot(n, "yellow" if n % 2 else "red", [], t=10.0 * n)
                                  for n in range(1, 9)],
                                 fmt=F.DOUBLES)
        assert (end["shots_expected"], end["unplaced_shots"]) == (10, 2)
        third = end["shots"][2]
        assert (third["position"], third["thrower_slot"], third["rock_of_player"]) == ("B", 2, 1)
        assert third["label"] == "1st end, B's first rock"

    def test_a_doubles_game_passes_the_hammer_on_a_blank(self):
        ends = [
            {"number": 1, "score": {"red": 0, "yellow": 0}, "hammer": "red"},
            {"number": 2, "score": {"red": 0, "yellow": 1}, "hammer": "yellow"},
        ]
        game = timeline.build_game(0, 0.0, 900.0, ends, fmt=F.DOUBLES)
        assert game["hammer_consistent"] is True
        assert [e["hammer_expected"] for e in game["ends"]] == ["red", "yellow"]


class TestReorderingByFormat:
    def _doc(self, fmt_block=None):
        doc = TestMovingAShot()._doc()
        if fmt_block is not None:
            doc["format"] = fmt_block
        return doc

    def test_a_document_without_a_format_block_reorders_as_fours(self):
        got = timeline.apply_overrides(self._doc(), {"0.4.5": {"before": 1}})
        assert got["games"][0]["ends"][0]["shots"][2]["position"] == "lead"

    def test_a_doubles_reorder_uses_the_doubles_table(self):
        got = timeline.apply_overrides(self._doc(F.DOUBLES.to_json()),
                                       {"0.4.5": {"before": 1}, "0.4.6": {"before": 1}})
        shots_ = got["games"][0]["ends"][0]["shots"]
        assert [s["position"] for s in shots_] == ["A", "A", "B", "B", "B", "B"]
        assert shots_[2]["label"] == "4th end, B's first rock"

    def test_trimming_a_doubles_document_relabels_with_doubles_names(self):
        doc = {"format": F.DOUBLES.to_json(), "games": [{"index": 0, "ends": [
            {"number": 1, "start_s": 0.0, "end_s": 50.0, "shots_expected": 10,
             "shots": [{"number": 1, "label": "x"}]},
            {"number": 2, "start_s": 100.0, "end_s": 900.0, "shots_expected": 10,
             "shots": [{"number": n, "label": "x"} for n in range(1, 11)]},
        ]}]}
        got = timeline.trim_to_start(doc, 90.0)
        kept = got["games"][0]["ends"]
        assert len(kept) == 1 and kept[0]["number"] == 1
        assert kept[0]["shots"][8]["label"] == "1st end, A's second rock"


from curling_score.game import placement as PL


PLACED = PL.Placement(t_s=100.0, house=("yellow", 0.01, -0.5), guard=("red", 0.0, 3.4),
                      power_play=None)


class TestPlacementInTheTimeline:
    def _shots(self, n=4, first="red"):
        other = "yellow" if first == "red" else "red"
        return [shot(i, first if i % 2 else other, [], t=100.0 + 10 * i) for i in range(1, n + 1)]

    def test_a_doubles_end_records_its_placement_and_hammer(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, self._shots(), fmt=F.DOUBLES,
                                 placement=PLACED)
        p = end["placement"]
        assert (p["hammer"], p["guard"]["color"], p["power_play"], p["complete"]) == \
               ("yellow", "red", None, True)
        assert (end["hammer"], end["hammer_source"]) == ("yellow", "placement")
        assert p["agrees_with_shots"] is True

    def test_a_first_shot_of_the_wrong_colour_disagrees(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, self._shots(first="yellow"),
                                 fmt=F.DOUBLES, placement=PLACED)
        assert end["placement"]["agrees_with_shots"] is False
        assert end["hammer"] == "yellow"          # the placement, not the first shot

    def test_a_doubles_end_with_no_placement_says_so(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, self._shots(), fmt=F.DOUBLES)
        assert end["placement"] is None
        assert (end["hammer"], end["hammer_source"]) == ("yellow", "first_shot")

    def test_a_fours_end_gains_no_keys(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, self._shots())
        assert "placement" not in end and "hammer_source" not in end

    def test_power_plays_are_counted_per_team(self):
        pp = PL.Placement(t_s=1.0, house=("red", -1.28, 0.16), guard=("yellow", -0.93, 3.56),
                          power_play="left")
        ends = [timeline.build_end(n, "top", 0.0, 1.0, self._shots(), fmt=F.DOUBLES,
                                   placement=pp if n == 4 else PLACED) for n in range(1, 5)]
        game = timeline.build_game(0, 0.0, 1.0, ends, fmt=F.DOUBLES)
        assert game["power_plays"] == {"red": [4], "yellow": []}
        assert game["power_play_problems"] == []

    def test_two_power_plays_by_one_team_are_a_problem(self):
        pp = PL.Placement(t_s=1.0, house=("red", -1.28, 0.16), guard=("yellow", -0.93, 3.56),
                          power_play="left")
        ends = [timeline.build_end(n, "top", 0.0, 1.0, self._shots(), fmt=F.DOUBLES,
                                   placement=pp if n in (2, 9) else PLACED) for n in range(1, 10)]
        game = timeline.build_game(0, 0.0, 1.0, ends, fmt=F.DOUBLES)
        assert game["power_plays"]["red"] == [2, 9]
        assert len(game["power_play_problems"]) == 2   # a second one, and one in an extra end

    def test_a_fours_game_has_no_power_plays(self):
        game = timeline.build_game(0, 0.0, 1.0, [timeline.build_end(1, "top", 0.0, 1.0, [])])
        assert "power_plays" not in game and "power_play_problems" not in game


def _game(ends):
    return {"index": 0, "ends": ends}


class TestFormatCheck:
    def test_doubles_with_placements_looks_like_doubles(self):
        ends = [{"placement": {"hammer": "red", "complete": True}, "deliveries_seen": 10, "thrown": {"red": 5, "yellow": 5}, "shots": []}] * 3
        c = timeline.format_check([_game(ends)], F.DOUBLES)
        assert (c["looks_like"], c["placement_found"], c["ends"]) == ("doubles", 3, 3)

    def test_what_the_placement_dropped_still_counts_as_offered(self):
        # A fours game declared as doubles: sixteen offered, six of them taken
        # for the placement. The check must see the sixteen.
        ends = [{"placement": {"hammer": "red", "complete": True, "candidates_dropped": 6},
                 "deliveries_seen": 10, "thrown": {"red": 5, "yellow": 5}, "shots": []}] * 3
        c = timeline.format_check([_game(ends)], F.DOUBLES)
        assert (c["median_offered"], c["looks_like"]) == (16, "fours")

    def test_incomplete_placements_do_not_count_toward_doubles(self):
        ends = [{"placement": {"hammer": "red", "complete": False, "candidates_dropped": 0},
                 "deliveries_seen": 10, "thrown": {"red": 5, "yellow": 5}, "shots": []}] * 3
        c = timeline.format_check([_game(ends)], F.DOUBLES)
        assert c["looks_like"] == "fours"

    def test_no_ends_looks_like_nothing(self):
        for fmt in (F.FOURS, F.DOUBLES):
            assert timeline.format_check([], fmt)["looks_like"] == "unknown"
            assert timeline.format_check([_game([])], fmt)["looks_like"] == "unknown"

    def test_a_fours_document_with_no_ends_is_not_warned(self):
        doc = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[],
                                      check={"ends": 0, "median_offered": 0, "looks_like": "unknown"})
        assert "format_warning" not in doc and "format" not in doc

    def test_doubles_with_no_placements_looks_like_fours(self):
        ends = [{"placement": None, "deliveries_seen": 16, "thrown": {"red": 8, "yellow": 8}, "shots": []}] * 3
        assert timeline.format_check([_game(ends)], F.DOUBLES)["looks_like"] == "fours"

    def test_fours_with_short_ends_looks_like_doubles(self):
        ends = [{"deliveries_seen": 10, "thrown": {"red": 5, "yellow": 5}, "shots": []}] * 4
        assert timeline.format_check([_game(ends)], F.FOURS)["looks_like"] == "doubles"

    def test_fours_with_full_ends_looks_like_fours(self):
        ends = [{"deliveries_seen": 16, "thrown": {"red": 8, "yellow": 8}, "shots": []}] * 4
        assert timeline.format_check([_game(ends)], F.FOURS)["looks_like"] == "fours"

    def test_a_doubles_document_carries_its_check(self):
        check = {"ends": 3, "median_offered": 10, "looks_like": "doubles", "placement_found": 3}
        doc = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[],
                                      fmt=F.DOUBLES, check=check)
        assert doc["format"]["check"] == check and "format_warning" not in doc

    def test_a_fours_document_is_warned_only_when_it_looks_like_doubles(self):
        quiet = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[],
                                        check={"ends": 4, "median_offered": 16, "looks_like": "fours"})
        assert "format_warning" not in quiet and "format" not in quiet
        loud = timeline.build_document("v", "u", 1, 10.0, calibration={}, games=[],
                                       check={"ends": 4, "median_offered": 10, "looks_like": "doubles"})
        assert "doubles" in loud["format_warning"] and "format" not in loud


def _doubles_end(n=10, end_number=3, fmt=F.DOUBLES, with_block=True):
    """A doubles end as the pipeline writes it: red throws first."""
    def s(num):
        t = fmt.throw_info(num)
        return {"number": num, "color": "red" if num % 2 else "yellow",
                "color_inferred": False, "missing": False,
                "thrower_slot": t.position_slot,
                "position": fmt.positions[t.position_slot - 1],
                "rock_of_player": t.rock_of_player, "has_hammer": t.has_hammer,
                "label": fmt.shot_label(end_number, num)}
    doc = {"games": [{"index": 0, "ends": [
        {"number": end_number, "shots": [s(i) for i in range(1, n + 1)]}]}]}
    if with_block:
        doc["format"] = fmt.to_json()
    return doc


def _end(doc, ov):
    return timeline.apply_overrides(doc, ov)["games"][0]["ends"][0]


class TestRoleSwap:
    def test_a_swap_hands_red_first_and_last_to_b(self):
        end = _end(_doubles_end(), {"0.3": {"roles_swapped": {"red": True}}})
        red = [(s["number"], s["position"], s["thrower_slot"], s["rock_of_player"])
               for s in end["shots"] if s["color"] == "red"]
        assert red == [(1, "B", 2, 1), (3, "A", 1, 1), (5, "A", 1, 2),
                       (7, "A", 1, 3), (9, "B", 2, 2)]
        assert end["shots"][0]["label"] == "3rd end, B's first rock"
        assert [s["position"] for s in end["shots"] if s["color"] == "yellow"] == \
               ["A", "B", "B", "B", "A"]

    def test_the_end_records_who_swapped(self):
        end = _end(_doubles_end(), {"0.3": {"roles_swapped": {"red": True, "yellow": False}}})
        assert end["roles_swapped"] == {"red": True}

    def test_unswapping_restores_the_detected_roles(self):
        before = _doubles_end()["games"][0]["ends"][0]["shots"]
        end = _end(_doubles_end(), {"0.3": {"roles_swapped": {"red": False}}})
        fields = ("position", "thrower_slot", "rock_of_player", "label")
        assert [[s[f] for f in fields] for s in end["shots"]] == \
               [[s[f] for f in fields] for s in before]
        assert "roles_swapped" not in end

    def test_a_swap_and_a_move_together(self):
        doc = _doubles_end(n=6, end_number=4)
        for s in doc["games"][0]["ends"][0]["shots"][4:]:
            s["color_inferred"] = s["missing"] = True
        end = _end(doc, {"0.4.5": {"before": 1}, "0.4.6": {"before": 1},
                         "0.4": {"roles_swapped": {"red": True}}})
        assert [s["id"] for s in end["shots"]] == [5, 6, 1, 2, 3, 4]
        assert [s["color"] for s in end["shots"]] == ["red", "yellow"] * 3
        assert [s["position"] for s in end["shots"]] == ["B", "A", "A", "B", "A", "B"]
        assert end["shots"][0]["label"] == "4th end, B's first rock"

    def test_a_fours_document_ignores_an_end_key(self):
        doc = _doubles_end(n=16, fmt=F.FOURS, with_block=False)
        end = _end(doc, {"0.3": {"roles_swapped": {"red": True}}})
        assert end["shots"][0]["position"] == "lead"
        assert "roles_swapped" not in end

    def test_a_malformed_end_patch_is_ignored(self):
        end = _end(_doubles_end(), {"0.3": {"roles_swapped": "red"}})
        assert end["shots"][0]["position"] == "A" and "roles_swapped" not in end


def _doubles_game(numbers=(1, 2, 3)):
    """One doubles game of several ends, each as the pipeline writes it."""
    doc = _doubles_end()
    doc["games"][0]["ends"] = [_doubles_end(end_number=n)["games"][0]["ends"][0]
                               for n in numbers]
    return doc


RED_PLAIN = ["A", "B", "B", "B", "A"]       # red's rocks 1, 3, 5, 7, 9 as detected
RED_SWITCHED = ["B", "A", "A", "A", "B"]


def _red(end):
    return [s["position"] for s in end["shots"] if s["color"] == "red"]


class TestSwitchedEnds:
    """A switch held on the document (Source.switched_ends, served by
    api.game_doc) credits the end as a chart's role swap does."""

    def test_a_marked_end_hands_first_and_last_to_b(self):
        doc = timeline.apply_switched_ends(_doubles_game(),
                                           {"red": {"ends": [2], "by": "u", "at": "t"}})
        e1, e2, e3 = doc["games"][0]["ends"]
        assert _red(e2) == RED_SWITCHED and e2["roles_swapped"] == {"red": True}
        assert e2["shots"][0]["label"] == "2nd end, B's first rock"
        assert _red(e1) == _red(e3) == RED_PLAIN
        assert "roles_swapped" not in e1 and "roles_swapped" not in e3

    def test_marks_follow_the_end_identity_not_the_number(self):
        doc = _doubles_game()
        doc["games"][0]["ends"][1]["id"] = 7            # shown as 2, detected as 7
        timeline.apply_switched_ends(doc, {"red": {"ends": [7]}})
        assert _red(doc["games"][0]["ends"][1]) == RED_SWITCHED

    def test_a_fours_document_is_left_alone(self):
        import copy
        doc = _doubles_end(n=16, fmt=F.FOURS, with_block=False)
        before = copy.deepcopy(doc)
        assert timeline.apply_switched_ends(doc, {"red": {"ends": [3]}}) == before

    @pytest.mark.parametrize("marks", [None, {}, {"red": [2]}, {"red": {"ends": "2"}},
                                       {"red": {"ends": ["2", True]}}, {"blue": {"ends": [2]}},
                                       {"red": {"ends": [99]}}])
    def test_malformed_marks_switch_nothing(self, marks):
        before = _doubles_game()
        assert timeline.apply_switched_ends(_doubles_game(), marks) == before

    def test_a_switch_on_the_document_survives_a_move(self):
        doc = _doubles_end(n=6, end_number=4)
        for s in doc["games"][0]["ends"][0]["shots"][4:]:
            s["color_inferred"] = s["missing"] = True
        timeline.apply_switched_ends(doc, {"red": {"ends": [4]}})
        end = _end(doc, {"0.4.5": {"before": 1}, "0.4.6": {"before": 1}})
        assert [s["position"] for s in end["shots"]] == ["B", "A", "A", "B", "A", "B"]

    def test_an_override_adds_but_never_removes(self):
        doc = timeline.apply_switched_ends(_doubles_end(), {"red": {"ends": [3]}})
        end = _end(doc, {"0.3": {"roles_swapped": {"red": False, "yellow": True}}})
        assert end["roles_swapped"] == {"red": True, "yellow": True}


class TestEnteredScores:
    """Scores people typed in, for the ends the wall board never gave one.
    They fill gaps and nothing else: the board's figure always wins."""

    @staticmethod
    def game(scores, *, schema=8, board=True, withheld=None):
        ends = []
        for n, sc in enumerate(scores, start=1):
            ends.append({"number": n, "start_s": 600.0 * n, "end_s": 600.0 * n + 500,
                         "hammer": "yellow" if n != 3 else "red",
                         "score": sc, "score_source": "board" if sc else None,
                         "detected_score": {"red": 0, "yellow": 0},
                         "thinking_time": {"red": 10.0, "yellow": 20.0,
                                           "measured_shots": 2, "unmeasured_shots": 1},
                         "shots": []})
        g = timeline.build_game(0, 600.0, 600.0 * len(scores) + 500, ends)
        g["teams"] = {"red": {"name": "Dimmit"}, "yellow": {"name": "Grant"}}
        if board:
            g["scoreboard"] = {
                "per_end": {str(n): sc for n, sc in enumerate(scores, start=1) if sc},
                "unread_ends": [n for n, sc in enumerate(scores, start=1) if not sc],
                "final": None, "scores_withheld": withheld}
        else:
            g["scoreboard"] = None
        return {"schema_version": schema, "games": [g]}

    def test_an_unread_end_takes_the_entry(self):
        doc = self.game([{"red": 1, "yellow": 0}, {"red": 0, "yellow": 2},
                         {"red": 3, "yellow": 0}, None])
        out = timeline.apply_entered_scores(doc, {"4": {"red": 0, "yellow": 3, "by": "u"}})
        end = out["games"][0]["ends"][3]
        assert end["score"] == {"red": 0, "yellow": 3}
        assert end["score_source"] == "entered"

    def test_the_running_score_and_final_follow(self):
        doc = self.game([{"red": 1, "yellow": 0}, {"red": 0, "yellow": 2},
                         {"red": 3, "yellow": 0}, None])
        out = timeline.apply_entered_scores(doc, {"4": {"red": 0, "yellow": 3}})
        g = out["games"][0]
        assert g["ends"][3]["running"] == {"red": 4, "yellow": 5}
        assert g["final"] == {"red": 4, "yellow": 5}
        assert g["scoreboard"]["unread_ends"] == []

    def test_the_board_wins_over_an_entry(self):
        """An end the board read -- even one read after somebody entered it,
        on a reprocess or a live update -- keeps the board's figure."""
        doc = self.game([{"red": 1, "yellow": 0}, None])
        out = timeline.apply_entered_scores(doc, {"1": {"red": 0, "yellow": 4}})
        end = out["games"][0]["ends"][0]
        assert end["score"] == {"red": 1, "yellow": 0} and end["score_source"] == "board"

    def test_an_end_still_unread_leaves_the_final_unknown(self):
        doc = self.game([None, None])
        out = timeline.apply_entered_scores(doc, {"1": {"red": 2, "yellow": 0}})
        g = out["games"][0]
        assert g["ends"][1]["score"] is None and g["ends"][1]["running"] is None
        assert g["final"] is None
        assert g["scoreboard"]["unread_ends"] == [2]

    def test_a_withheld_board_is_filled_and_still_says_so(self):
        doc = self.game([None, None], withheld="could not place")
        out = timeline.apply_entered_scores(doc, {"1": {"red": 1, "yellow": 0},
                                                  "2": {"red": 0, "yellow": 0}})
        g = out["games"][0]
        assert [e["score_source"] for e in g["ends"]] == ["entered", "entered"]
        assert g["final"] == {"red": 1, "yellow": 0}
        assert g["scoreboard"]["scores_withheld"] == "could not place"

    def test_a_board_never_read_is_filled(self):
        doc = self.game([None], board=False)
        out = timeline.apply_entered_scores(doc, {"1": {"red": 0, "yellow": 1}})
        assert out["games"][0]["ends"][0]["score"] == {"red": 0, "yellow": 1}
        assert out["games"][0]["scoreboard"] is None

    def test_a_chart_from_before_board_reading_is_untouched(self):
        doc = self.game([None], schema=3)
        assert timeline.apply_entered_scores(doc, {"1": {"red": 1, "yellow": 0}}) == doc

    def test_an_end_the_game_does_not_have_is_ignored(self):
        doc = self.game([None])
        assert timeline.apply_entered_scores(doc, {"9": {"red": 1, "yellow": 0}}) == doc

    def test_the_team_names_survive(self):
        doc = self.game([None])
        out = timeline.apply_entered_scores(doc, {"1": {"red": 1, "yellow": 0}})
        assert out["games"][0]["teams"]["red"]["name"] == "Dimmit"

    def test_the_input_is_not_changed(self):
        import copy
        doc = self.game([None])
        before = copy.deepcopy(doc)
        timeline.apply_entered_scores(doc, {"1": {"red": 1, "yellow": 0}})
        assert doc == before

    def test_on_a_trimmed_game_the_key_is_the_end_shown(self):
        """The key is the number on the board's card -- the end the report
        shows as that number, after the practice is trimmed off."""
        from tests.test_service_api import practice_doc
        doc = practice_doc()
        del doc["games"][0]["scoreboard"]["per_end"]["5"]
        trimmed = timeline.trim_to_start(doc, 1440)
        out = timeline.apply_entered_scores(trimmed, {"2": {"red": 1, "yellow": 0}})
        end = out["games"][0]["ends"][1]
        assert end["id"] == 5 and end["score_source"] == "entered"


def _fours_doc():
    """One fours end as the pipeline writes it, every rock with the heavy
    fields the report reads off the player's own rocks."""
    def s(num):
        t = F.FOURS.throw_info(num)
        return {"number": num, "color": "red" if num % 2 else "yellow",
                "color_inferred": False, "missing": False, "state_known": True,
                "thrower_slot": t.position_slot,
                "position": F.FOURS.positions[t.position_slot - 1],
                "rock_of_player": t.rock_of_player, "has_hammer": t.has_hammer,
                "label": F.FOURS.shot_label(2, num), "shot_type": "draw",
                "stones": [{"color": "red", "x": 0.1 * num, "y": 0.0}],
                "track": [[1.0, 0.0, 1.0]], "house_delta": {"moved": []},
                "line": {"start": {"x": 0.1, "y": 38.0}, "delivery": [[0.0, 38.0, 0.1]]},
                "long_split_s": 13.9}
    return {"schema_version": 8, "calibration": {"big": True},
            "games": [{"index": 0, "ends": [
                {"number": 2, "final_stones": [{"x": 0}],
                 "shots": [s(i) for i in range(1, 17)]}]}]}


class TestForPlayer:
    """One player's rocks whole, everyone else's cut to who threw them."""

    def _shots(self, doc, color="red", slot=4):
        return timeline.for_player(doc, color, slot)["games"][0]["ends"][0]["shots"]

    def test_the_players_own_rocks_keep_everything(self):
        shots = self._shots(_fours_doc())
        mine = [s for s in shots if s["color"] == "red" and s["thrower_slot"] == 4]
        assert [s["number"] for s in mine] == [13, 15]
        assert all("track" in s and "line" in s and "long_split_s" in s for s in mine)

    def test_everyone_elses_rocks_keep_only_who_threw_them(self):
        shots = self._shots(_fours_doc())
        others = [s for s in shots if not (s["color"] == "red" and s["thrower_slot"] == 4)]
        assert len(others) == 14
        for s in others:
            assert "track" not in s and "line" not in s and "house_delta" not in s
            assert {"number", "color", "thrower_slot", "position", "missing"} <= set(s)

    def test_the_house_each_of_the_players_rocks_was_thrown_into_survives(self):
        """buildGameView gives a rock the stones of the last rock read before
        it, which is how the curl figure finds what it hit."""
        shots = self._shots(_fours_doc())
        kept = [s["number"] for s in shots if "stones" in s]
        assert kept == [12, 13, 14, 15]

    def test_a_rock_never_seen_passes_the_house_on_from_the_one_before(self):
        doc = _fours_doc()
        rocks = doc["games"][0]["ends"][0]["shots"]
        rocks[11]["missing"] = True          # rock 12
        rocks[13]["state_known"] = False     # rock 14
        shots = self._shots(doc)
        # 13 reads the house from 11, past the unseen 12; 15 from 13, past 14
        # whose house was never read.
        assert [s["number"] for s in shots if "stones" in s] == [11, 13, 15]

    def test_the_document_loses_what_no_report_reads(self):
        doc = timeline.for_player(_fours_doc(), "red", 4)
        assert "calibration" not in doc
        assert "final_stones" not in doc["games"][0]["ends"][0]

    def test_before_is_gone_from_every_rock_once_the_overrides_are_baked(self):
        """apply_overrides leaves `before` on a moved rock. The browser would
        read it as a move still to make and renumber the end a second time,
        without the colours and swaps the overrides set."""
        doc = timeline.apply_overrides(_fours_doc(), {"0.2.15": {"before": 14}})
        shots = self._shots(doc)
        assert not any("before" in s for s in shots)
        assert [s["id"] for s in shots][-3:] == [15, 14, 16]
        assert "track" in shots[13]       # rock 15, still the red skip's

    def test_a_document_without_slots_is_read_by_position(self):
        doc = _fours_doc()
        for s in doc["games"][0]["ends"][0]["shots"]:
            del s["thrower_slot"]
        shots = self._shots(doc, "yellow", 1)
        assert [s["number"] for s in shots if "track" in s] == [2, 4]

    def test_doubles_follows_the_person_across_a_swap(self):
        doc = timeline.apply_overrides(_doubles_end(), {"0.3": {"roles_swapped": {"red": True}}})
        for s in doc["games"][0]["ends"][0]["shots"]:
            s["track"] = [[1.0, 0.0, 1.0]]
        shots = timeline.for_player(doc, "red", 1)["games"][0]["ends"][0]["shots"]
        # Swapped, red's A throws its 2nd to 4th rocks: end rocks 3, 5 and 7.
        assert [s["number"] for s in shots if "track" in s] == [3, 5, 7]

    def test_an_end_with_no_shots_is_left_alone(self):
        doc = {"games": [{"index": 0, "ends": [{"number": 1}]}]}
        assert timeline.for_player(doc, "red", 1)["games"][0]["ends"][0] == {"number": 1}


class TestTheHogTimesAClipCutsAt:
    """game/clips.py switches cameras at the far hog line and times the rock
    leaving the facing camera from the throwing one: both go on the rock."""

    def test_a_rock_carries_them(self):
        s = shot(1, "red", [])
        s.t_hog_s = 103.456
        s.v_hog_m_s = 3.2104
        s.far_crossing = split.FarCrossing(t=117.891)
        got = timeline.build_end(number=1, house="top", start_s=0.0, end_s=900.0,
                                 shots=[s])["shots"][0]
        assert (got["t_hog_s"], got["v_hog_m_s"], got["t_far_s"]) == (103.46, 3.21, 117.89)

    def test_unmeasured_they_are_null(self):
        got = timeline.build_end(number=1, house="top", start_s=0.0, end_s=900.0,
                                 shots=[shot(1, "red", [])])["shots"][0]
        assert (got["t_hog_s"], got["v_hog_m_s"], got["t_far_s"]) == (None, None, None)

    def test_a_far_crossing_with_no_time_is_null(self):
        s = shot(1, "red", [])
        s.far_crossing = split.FarCrossing(t=None)
        got = timeline.build_end(number=1, house="top", start_s=0.0, end_s=900.0,
                                 shots=[s])["shots"][0]
        assert got["t_far_s"] is None


class TestSpin:
    def test_a_rock_with_spin_carries_it_rounded(self):
        from curling_score.game.spinfit import Spin
        s = shot(1, "red", [])
        s.spin = Spin(rpm=10.347, rpm_avg=9.91, turns_in_view=1.8333, samples=74)
        end = timeline.build_end(1, "top", 0.0, 900.0, [s])
        assert end["shots"][0]["spin"] == {"rpm": 10.3, "rpm_avg": 9.9, "turns_in_view": 1.83,
                                           "samples": 74, "rpm_range": None}

    def test_a_rock_under_half_a_turn_in_view_carries_its_range(self):
        from curling_score.game.spinfit import Spin
        s = shot(1, "yellow", [])
        s.spin = Spin(rpm=3.83, rpm_avg=3.83, turns_in_view=0.43, samples=76, rpm_range=(3.14, 4.46),
                      swing=None)
        spin = timeline.build_end(1, "top", 0.0, 900.0, [s])["shots"][0]["spin"]
        assert (spin["rpm"], spin["rpm_range"]) == (3.8, [3.1, 4.5])

    def test_a_rock_without_is_null_not_absent(self):
        end = timeline.build_end(1, "top", 0.0, 900.0, [shot(1, "red", [])])
        assert "spin" in end["shots"][0] and end["shots"][0]["spin"] is None

    def test_the_schema_says_spin_was_read(self):
        assert timeline.SCHEMA_VERSION >= 9


def _short(doc, colours=("red",)):
    """`doc` with the format block api.game_doc writes for a team of three."""
    doc["format"] = {**F.FOURS.to_json(), "short_handed": list(colours)}
    return doc


def _who(doc, color):
    return [(s["number"], s["position"], s["rock_of_player"])
            for s in doc["games"][0]["ends"][0]["shots"] if s["color"] == color]


THREE = [(1, "lead", 1), (3, "lead", 2), (5, "lead", 3), (7, "second", 1),
         (9, "second", 2), (11, "second", 3), (13, "skip", 1), (15, "skip", 2)]


class TestShortHanded:
    """A team of three, credited 3/3/2 wherever the document says so."""

    def test_the_short_team_is_credited_three_three_two(self):
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        assert _who(doc, "red") == THREE
        shots = doc["games"][0]["ends"][0]["shots"]
        assert shots[4]["label"] == "2nd end, lead's third rock"
        assert (shots[4]["thrower_slot"], shots[12]["thrower_slot"]) == (1, 4)

    def test_the_full_team_is_left_as_it_was(self):
        before = [s for s in _fours_doc()["games"][0]["ends"][0]["shots"] if s["color"] == "yellow"]
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        assert [s for s in doc["games"][0]["ends"][0]["shots"] if s["color"] == "yellow"] == before

    def test_both_teams_can_be_three(self):
        doc = timeline.assign_short_handed(_short(_fours_doc(), ("red", "yellow")))
        assert _who(doc, "red") == THREE
        assert [p for _, p, _ in _who(doc, "yellow")] == ["lead"] * 3 + ["second"] * 3 + ["skip"] * 2

    def test_a_document_that_does_not_say_is_untouched(self):
        assert timeline.assign_short_handed(_fours_doc()) == _fours_doc()

    def test_a_rock_never_seen_is_credited_by_its_number(self):
        doc = _short(_fours_doc())
        doc["games"][0]["ends"][0]["shots"][4]["missing"] = True     # red's 3rd rock
        doc = timeline.assign_short_handed(doc)
        assert doc["games"][0]["ends"][0]["shots"][4]["position"] == "lead"

    def test_a_moved_rock_follows_its_new_number_by_the_short_table(self):
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        shots = timeline.apply_overrides(doc, {"0.2.6": {"before": 5}})["games"][0]["ends"][0]["shots"]
        moved, red5 = shots[4], shots[5]
        assert (moved["id"], moved["color"], moved["position"], moved["rock_of_player"]) \
            == (6, "yellow", "second", 1)
        assert (red5["id"], red5["number"], red5["position"], red5["rock_of_player"]) \
            == (5, 6, "lead", 3)
        assert red5["label"] == "2nd end, lead's third rock"

    def test_a_rock_recoloured_onto_the_short_team_is_credited_by_its_table(self):
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        shots = timeline.apply_overrides(doc, {"0.2.6": {"color": "red"}})["games"][0]["ends"][0]["shots"]
        assert (shots[5]["color"], shots[5]["position"], shots[5]["rock_of_player"]) == ("red", "lead", 3)

    def test_the_leads_report_and_clips_get_all_three_rocks(self):
        from curling_score.service import gameclips
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        assert [r["name"] for r in gameclips.player_rocks(doc, "red", 1)] == ["0.2.1", "0.2.3", "0.2.5"]
        cut = timeline.for_player(doc, "red", 1)["games"][0]["ends"][0]["shots"]
        assert [s["number"] for s in cut if "track" in s] == [1, 3, 5]

    def test_nobody_is_third_on_a_team_of_three(self):
        doc = timeline.assign_short_handed(_short(_fours_doc()))
        cut = timeline.for_player(doc, "red", 3)["games"][0]["ends"][0]["shots"]
        assert [s["number"] for s in cut if "track" in s] == []


# --- the published clock (camera games) --------------------------------------

from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def walk_items(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from walk_items(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk_items(v)


def games_with_shot_at(t_video_s):
    return [{"start_s": 50.0, "end_s": 300.0,
             "ends": [{"start_s": 50.0, "end_s": 200.0,
                       "shots": [{"t_video_s": t_video_s, "t_rest_s": t_video_s + 30}]}]}]


class TestPublishedClock:
    def test_every_seconds_field_is_classified(self):
        """A new *_s field must be put in VIDEO_TIME_KEYS or DURATION_KEYS, or a
        camera game publishes it on the wrong clock."""
        doc = json.loads((FIXTURES / "timelines/live-dbV9wuA45Z0.json").read_text())
        seen = {k for k, v in walk_items(doc)
                if k.endswith("_s") and isinstance(v, (int, float)) and not isinstance(v, bool)}
        assert seen <= timeline.VIDEO_TIME_KEYS | timeline.DURATION_KEYS, \
            seen - timeline.VIDEO_TIME_KEYS - timeline.DURATION_KEYS
        assert not timeline.VIDEO_TIME_KEYS & timeline.DURATION_KEYS

    def test_shift_moves_times_not_durations(self):
        games = [{"start_s": 100.0, "end_s": 200.0, "ends": [{"start_s": 100.0, "end_s": 150.0,
                  "shots": [{"t_release_s": 110.0, "t_rest_s": 130.0, "t_hog_s": None,
                             "long_split_s": 14.37, "thinking_time_s": 13.25,
                             "track": [[120.0, 0.1, 4.7], [120.1, 0.12, 4.6]]}]}],
                  "scoreboard": {"read_at_s": 190.0}}]
        out = timeline.shift_times(games, 2410.66)
        shot = out[0]["ends"][0]["shots"][0]
        assert (shot["t_release_s"], shot["t_rest_s"], shot["t_hog_s"]) == (2520.66, 2540.66, None)
        assert (shot["long_split_s"], shot["thinking_time_s"]) == (14.37, 13.25)
        assert shot["track"] == [[2530.66, 0.1, 4.7], [2530.76, 0.12, 4.6]]
        assert out[0]["scoreboard"]["read_at_s"] == 2600.66
        assert games[0]["start_s"] == 100.0          # the input is untouched
        assert games[0]["ends"][0]["shots"][0]["track"][0][0] == 120.0

    def test_document_with_a_clock_links_on_the_video_clock(self):
        clock = {"kind": "cameras", "offset_s": 600.0, "aligned": "segment"}
        doc = timeline.build_document("vid", "u", 3, 1000.0, {}, games_with_shot_at(86.7),
                                      clock=clock)
        shot = doc["games"][0]["ends"][0]["shots"][0]
        assert shot["t_video_s"] == 686.7 and shot["youtube_url"].endswith("t=686")
        assert doc["source"]["clock"] == clock and doc["source"]["duration_s"] == 1600.0

    def test_document_without_a_clock_is_unchanged(self):
        a = timeline.build_document("vid", "u", 3, 1000.0, {}, games_with_shot_at(86.7))
        assert "clock" not in a["source"]
        assert a["games"][0]["ends"][0]["shots"][0]["t_video_s"] == 86.7


class TestSteppedClock:
    STEPS = {"kind": "cameras", "aligned": "segment", "offset_s": -908.94,
             "steps": [[0.0, -908.94], [3850.0, -914.72]]}

    def test_offset_at_picks_the_step(self):
        assert timeline.offset_at(self.STEPS, 100.0) == -908.94
        assert timeline.offset_at(self.STEPS, 3849.99) == -908.94
        assert timeline.offset_at(self.STEPS, 3850.0) == -914.72
        assert timeline.offset_at({"kind": "cameras", "offset_s": 600.0}, 5.0) == 600.0
        assert timeline.offset_at(600.0, 5.0) == 600.0

    def test_camera_time_one_offset(self):
        assert timeline.camera_time({"offset_s": -908.157}, 100.0) == pytest.approx(1008.157)

    def test_camera_time_after_a_step(self):
        # before the step: camera 3000 -> video 2091.06; after it: camera 4000 -> 3085.28
        assert timeline.camera_time(self.STEPS, 2091.06) == pytest.approx(3000.0)
        assert timeline.camera_time(self.STEPS, 3085.28) == pytest.approx(4000.0)
        for t in (10.0, 3840.0, 3850.0, 5000.0):
            v = t + timeline.offset_at(self.STEPS, t)
            assert timeline.camera_time(self.STEPS, v) == pytest.approx(t)

    def test_camera_time_in_a_steps_overlap_takes_the_later_step(self):
        # the offset fell 5.78 s: video 2935.28-2940.06 is camera 3844.22-3850 under the
        # first step and 3850-3854.78 under the second. The later one is taken.
        assert timeline.camera_time(self.STEPS, 2938.0) == pytest.approx(3852.72)

    def test_camera_time_bare_number(self):
        assert timeline.camera_time(-5.0, 10.0) == 15.0

    def test_clock_offset_for_matches_camera_time(self):
        assert timeline.clock_offset_for(self.STEPS, 3085.28) == pytest.approx(-914.72)
        assert timeline.clock_offset_for(self.STEPS, 2091.06) == pytest.approx(-908.94)

    def test_shift_with_steps_moves_each_moment_by_its_own_step(self):
        games = [{"start_s": 1000.0, "end_s": 5000.0, "ends": [{"start_s": 2900.0, "end_s": 4100.0,
                  "shots": [{"t_rest_s": 3000.0, "track": [[3849.9, 0.1, 4.0]]},
                            {"t_rest_s": 4000.0, "track": [[3850.0, 0.1, 4.0]]}]}]}]
        out = timeline.shift_times(games, self.STEPS)
        a, b = out[0]["ends"][0]["shots"]
        assert a["t_rest_s"] == round(3000.0 - 908.94, 2)
        assert b["t_rest_s"] == round(4000.0 - 914.72, 2)
        assert a["track"][0][0] == round(3849.9 - 908.94, 2)
        assert b["track"][0][0] == round(3850.0 - 914.72, 2)
        assert out[0]["end_s"] == round(5000.0 - 914.72, 2)

    def test_document_duration_moves_by_its_step(self):
        doc = timeline.build_document("vid", "u", 4, 7000.0, {}, games_with_shot_at(86.7),
                                      clock=self.STEPS)
        assert doc["source"]["duration_s"] == round(7000.0 - 914.72, 2)



class TestWallClock:
    CLOCK = {"kind": "cameras", "aligned": "segment", "offset_s": -900.0,
             "steps": [[0.0, -900.0], [3000.0, -905.0]]}

    def test_the_document_carries_wall_t0(self):
        doc = timeline.build_document("vid", "u", 3, 4000.0, {}, games_with_shot_at(950.0),
                                      clock=self.CLOCK, wall_started=1_000_000.0)
        assert doc["source"]["wall_t0"] == {"start": 1_000_900.0, "end": 1_000_905.0}

    def test_a_shot_before_the_stream_has_no_negative_link(self):
        doc = timeline.build_document("vid", "u", 3, 4000.0, {}, games_with_shot_at(600.0),
                                      clock=self.CLOCK, wall_started=1_000_000.0)
        shot = doc["games"][0]["ends"][0]["shots"][0]
        assert shot["t_video_s"] < 0 and shot["youtube_url"] is None


class TestHandicap:
    """Friday's handicapped games start a team on its H card's slot. The board
    reports it (`BoardScores.handicap`); the running score starts from it, and
    the game records it so the chart can show it before end 1."""

    HC = {"red": 3, "yellow": 0}

    def _ends(self):
        return [
            timeline.build_end(1, "top", 0.0, 10.0, [], board_score={"red": 1, "yellow": 0}),
            timeline.build_end(2, "bottom", 10.0, 20.0, [], board_score={"red": 0, "yellow": 2}),
        ]

    def test_the_running_score_starts_from_the_handicap(self):
        board = SB.BoardScores(
            per_end={1: {"red": 1, "yellow": 0}, 2: {"red": 0, "yellow": 2}},
            unread_ends=(), final={"red": 4, "yellow": 2}, handicap=self.HC)
        game = timeline.build_game(0, 0.0, 20.0, self._ends(), board=board)
        assert game["handicap"] == {"red": 3, "yellow": 0}
        assert game["ends"][0]["running"] == {"red": 4, "yellow": 0}
        assert game["ends"][1]["running"] == {"red": 4, "yellow": 2}
        assert game["final"] == {"red": 4, "yellow": 2}

    def test_a_handicap_can_be_handed_in_without_a_board(self):
        """`trim_to_start` and `apply_entered_scores` rebuild from the
        document, where only the scoreboard block remembers the handicap."""
        game = timeline.build_game(0, 0.0, 20.0, self._ends(), handicap=self.HC)
        assert game["handicap"] == self.HC
        assert game["ends"][1]["running"] == {"red": 4, "yellow": 2}

    def test_no_handicap_is_none_and_changes_nothing(self):
        board = SB.BoardScores(
            per_end={1: {"red": 1, "yellow": 0}, 2: {"red": 0, "yellow": 2}},
            unread_ends=(), final={"red": 1, "yellow": 2})
        game = timeline.build_game(0, 0.0, 20.0, self._ends(), board=board)
        assert game["handicap"] is None
        assert game["ends"][1]["running"] == {"red": 1, "yellow": 2}
        assert timeline.build_game(0, 0.0, 20.0, self._ends())["handicap"] is None

    def test_the_board_block_carries_it(self):
        assert timeline.board_handicap({"handicap": self.HC}) == self.HC
        assert timeline.board_handicap({"handicap": {"red": 0, "yellow": 0}}) is None
        assert timeline.board_handicap({}) is None
        assert timeline.board_handicap(None) is None

    def test_agreement_with_detection_leaves_the_handicap_out(self):
        """The stones never saw the handicap; the board's final includes it."""
        assert timeline.board_agrees({"red": 4, "yellow": 2},
                                     {"red": 1, "yellow": 2}, self.HC) is True
        assert timeline.board_agrees({"red": 4, "yellow": 2},
                                     {"red": 4, "yellow": 2}, self.HC) is False
        assert timeline.board_agrees({"red": 1, "yellow": 2},
                                     {"red": 1, "yellow": 2}, None) is True
        assert timeline.board_agrees(None, {"red": 1, "yellow": 2}, None) is None

    def test_the_trim_keeps_the_handicap(self):
        t = TestTheBoardScoreFollowsTheEndItActuallyIs()
        doc = t._doc()
        doc["games"][0]["scoreboard"]["handicap"] = {"red": 0, "yellow": 2}
        doc["games"][0]["scoreboard"]["final"] = {"red": 2, "yellow": 3}
        got = timeline.trim_to_start(doc, 1440.0)
        g = got["games"][0]
        assert g["handicap"] == {"red": 0, "yellow": 2}
        assert [e["running"] for e in g["ends"]] == [
            {"red": 0, "yellow": 3}, {"red": 2, "yellow": 3},
        ]
        assert g["final"] == {"red": 2, "yellow": 3}

    def test_entered_scores_keep_the_handicap(self):
        doc = TestEnteredScores.game([{"red": 1, "yellow": 0}, None])
        doc["games"][0]["scoreboard"]["handicap"] = {"red": 0, "yellow": 1}
        out = timeline.apply_entered_scores(doc, {"2": {"red": 0, "yellow": 2}})
        g = out["games"][0]
        assert g["handicap"] == {"red": 0, "yellow": 1}
        assert g["ends"][0]["running"] == {"red": 1, "yellow": 1}
        assert g["ends"][1]["running"] == {"red": 1, "yellow": 3}
        assert g["final"] == {"red": 1, "yellow": 3}
