import pytest

from curling_score.detect.rocks import Detection
from curling_score.game import shots


def det(color, x, y):
    return Detection(color=color, x_m=x, y_m=y, x_px=0.0, y_px=0.0,
                     area_px=150.0, confidence=0.9)


class TestHammer:
    def test_no_shots_means_no_hammer_can_be_read(self):
        assert shots.hammer_from_shots([]) is None


class TestShotsFromDeliveries:
    """Build the shot list from observed deliveries rather than house changes."""

    def _dv(self, color, t):
        from curling_score.detect.delivery import Delivery

        return Delivery(color=color, t_enter=t, t_rest=t + 8.0, entry_y_m=4.0,
                        rest_x_m=0.0, rest_y_m=0.0, travel_m=3.0)

    def _frames(self, at):
        """(t, detections) frames; `at` maps a time to a stone list."""
        out = []
        for t in [i * 0.5 for i in range(400)]:
            cur = []
            for start, stones in sorted(at.items()):
                if t >= start:
                    cur = stones
            out.append((t, cur))
        return out

    def test_one_shot_per_delivery(self):
        dvs = [self._dv("yellow", 10), self._dv("red", 60), self._dv("yellow", 110)]
        frames = self._frames({0: []})
        got = shots.from_deliveries(dvs, frames)
        assert [s.number for s in got] == [1, 2, 3]
        assert [s.color for s in got] == ["yellow", "red", "yellow"]

    def test_each_shot_carries_the_house_left_behind(self):
        a = [det("yellow", 0.2, 0.3)]
        b = [det("yellow", 0.2, 0.3), det("red", -0.4, 0.5)]
        dvs = [self._dv("yellow", 10), self._dv("red", 60)]
        got = shots.from_deliveries(dvs, self._frames({0: [], 19: a, 69: b}))
        assert len(got[0].stones) == 1
        assert len(got[1].stones) == 2

    def test_the_house_is_read_after_the_stone_settles(self):
        # Nothing from before the stone stopped may leak into the shot.
        a = [det("yellow", 0.2, 0.3)]
        dvs = [self._dv("yellow", 10)]  # rests at t=18
        got = shots.from_deliveries(dvs, self._frames({0: [], 19: a}))
        assert len(got[0].stones) == 1

    def test_the_house_is_read_from_the_house_frames_when_given(self):
        # 10/22 S2 e3 s13: the tracking's frames hold one of two touching
        # yellows; the detector's own frames hold both, and the house is
        # read from those.
        guard, shooter = det("yellow", 0.381, 2.231), det("yellow", 0.279, 1.978)
        dvs = [self._dv("yellow", 10)]
        tracked = self._frames({0: [guard], 19: [shooter]})
        house = self._frames({0: [guard], 19: [guard, shooter]})
        assert len(shots.from_deliveries(dvs, tracked)[0].stones) == 1
        got = shots.from_deliveries(dvs, tracked, house_frames=house)
        assert len(got[0].stones) == 2

    def test_the_last_rock_is_read_before_the_players_clear_the_house(self):
        # Nothing follows the last rock, so its whole twelve-second window is
        # read -- and six seconds in, the red is pushed off the back. That house
        # is the red where it lay, not somewhere along the push.
        y, r = det("yellow", 0.2, 0.3), det("red", -0.4, 0.5)
        dvs = [self._dv("yellow", 10)]  # rests at t=18
        frames = []
        for k in range(400):
            t = round(k * 0.1, 1)
            if t < 19:
                cur = []
            elif t < 24:
                cur = [y, r]
            elif t < 27:
                u = (t - 24) / 3
                cur = [y, det("red", -0.4 + 1.9 * u, 0.5 - 2.4 * u)]
            else:
                cur = [y]
            frames.append((t, cur))
        got = shots.from_deliveries(dvs, frames)[0]
        red = [s for s in got.stones if s.color == "red"]
        assert len(red) == 1
        assert (red[0].x_m, red[0].y_m) == pytest.approx((-0.4, 0.5), abs=0.02)

    def test_a_house_mid_end_is_read_over_its_whole_window(self):
        # A stone moved by hand between rocks -- one out of play at the side,
        # lifted off -- is outvoted over the window, as before; cutting there
        # would hand its removal to the next rock.
        y, r = det("yellow", 0.2, 0.3), det("red", 1.9, 0.5)
        dvs = [self._dv("yellow", 10), self._dv("red", 60)]  # rests at 18, 68
        frames = []
        for k in range(1000):
            t = round(k * 0.1, 1)
            if t < 19:
                cur = []
            elif t < 22:
                cur = [y, r]
            elif t < 23:
                cur = [y, det("red", 1.9 + (t - 22) * 0.9, 0.5)]
            else:
                cur = [y]
            frames.append((t, cur))
        got = shots.from_deliveries(dvs, frames)[0]
        assert [s.color for s in got.stones] == ["yellow"]

    def test_the_colour_of_an_observed_shot_is_never_inferred(self):
        # Two yellows running: a red went unseen between them. The red is
        # marked as a blank for someone to chart, but neither yellow has its
        # own colour second-guessed by the alternation rule.
        dvs = [self._dv("yellow", 10), self._dv("yellow", 60)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        observed = [s for s in got if not s.missing]
        assert [s.color for s in observed] == ["yellow", "yellow"]
        assert all(s.color_inferred is False for s in observed)

    def test_no_deliveries_gives_no_shots(self):
        assert shots.from_deliveries([], self._frames({0: []})) == []


class TestBlanksForUnseenDeliveries:
    """A shot we could not read must be shown as unknown, never as empty."""

    def _dv(self, color, t):
        return TestShotsFromDeliveries()._dv(color, t)

    def _frames(self, at):
        return TestShotsFromDeliveries()._frames(at)

    def test_a_repeated_colour_inserts_a_blank_between(self):
        dvs = [self._dv("yellow", 10), self._dv("yellow", 60)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        assert [s.color for s in got] == ["yellow", "red", "yellow"]
        assert [s.missing for s in got] == [False, True, False]
        assert [s.number for s in got] == [1, 2, 3]

    def test_a_blank_is_unknown_rather_than_an_empty_house(self):
        dvs = [self._dv("yellow", 10), self._dv("yellow", 60)]
        blank = shots.from_deliveries(dvs, self._frames({0: []}))[1]
        assert blank.state_known is False
        assert blank.stones == []
        assert blank.confidence == 0.0
        assert blank.delivery is None

    def test_an_observed_shot_with_no_stones_is_also_unknown(self):
        # An empty reading is a failure to see the house, not a bare sheet:
        # the stone that was just delivered has to be somewhere.
        dvs = [self._dv("yellow", 10)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        assert got[0].state_known is False

    def test_a_stone_thrown_out_of_play_may_leave_an_empty_house(self):
        # It never came to rest, so nothing was added: an empty house is the
        # correct reading here, not a failure to see one.
        from curling_score.detect.delivery import Delivery

        dv = Delivery(color="yellow", t_enter=10, t_rest=18, entry_y_m=4.0,
                      rest_x_m=0.0, rest_y_m=-2.4, travel_m=6.4,
                      came_to_rest=False, reason="left-view")
        got = shots.from_deliveries([dv], self._frames({0: []}))
        assert got[0].state_known is True

    def test_a_house_we_could_read_is_known(self):
        a = [det("yellow", 0.2, 0.3)]
        dvs = [self._dv("yellow", 10)]
        got = shots.from_deliveries(dvs, self._frames({0: [], 19: a}))
        assert got[0].state_known is True

    def test_alternating_deliveries_need_no_blanks(self):
        dvs = [self._dv("yellow", 10), self._dv("red", 60),
               self._dv("yellow", 110)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        assert not any(s.missing for s in got)

    def test_an_end_never_exceeds_sixteen_shots(self):
        dvs = [self._dv("yellow", 10 + 20 * i) for i in range(16)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        assert len(got) == 16


class TestHouseDelta:
    """What a delivery did to the stones that were already there."""

    def test_a_draw_adds_its_own_stone(self):
        before = [det("yellow", 0.2, 0.3)]
        after = [det("yellow", 0.2, 0.3), det("red", -0.4, 0.5)]
        got = shots.house_delta(before, after)
        assert [s["color"] for s in got["added"]] == ["red"]
        assert got["removed"] == [] and got["moved"] == []

    def test_a_takeout_removes_one(self):
        before = [det("yellow", 0.2, 0.3), det("red", -0.4, 0.5)]
        after = [det("red", -0.4, 0.5)]
        got = shots.house_delta(before, after)
        assert [s["color"] for s in got["removed"]] == ["yellow"]
        assert got["added"] == []

    def test_a_stone_nudged_across_the_house_counts_as_moved(self):
        before = [det("yellow", 0.2, 0.3)]
        after = [det("yellow", 0.2, 1.0)]
        got = shots.house_delta(before, after)
        assert len(got["moved"]) == 1
        assert got["moved"][0]["distance_m"] == pytest.approx(0.7)
        assert got["added"] == [] and got["removed"] == []

    def test_detector_jitter_is_not_a_move(self):
        before = [det("yellow", 0.20, 0.30)]
        after = [det("yellow", 0.23, 0.33)]
        got = shots.house_delta(before, after)
        assert got == {"added": [], "removed": [], "moved": []}

    def test_the_closest_pairing_wins_in_a_crowded_house(self):
        # Matching in list order would pair the first "before" with the first
        # "after" and invent two long moves where nothing moved at all.
        before = [det("red", 1.0, 0.0), det("red", -1.0, 0.0)]
        after = [det("red", -1.02, 0.0), det("red", 1.02, 0.0)]
        got = shots.house_delta(before, after)
        assert got == {"added": [], "removed": [], "moved": []}

    def test_a_removal_and_a_distant_arrival_are_not_one_move(self):
        # Same colour, but far too far apart to be the same stone: calling it
        # a move would invent a collision and hide a real removal.
        before = [det("red", 2.0, 3.0)]
        after = [det("red", -2.0, -1.5)]
        got = shots.house_delta(before, after)
        assert len(got["removed"]) == 1 and len(got["added"]) == 1
        assert got["moved"] == []

    def test_the_best_pairing_overall_beats_the_closest_pair_first(self):
        # s_0kdoX2XVKN5e2lBUF end 4 rock 16: the red rubbed the yellow at the
        # top of the house, which went 0.69 m and nudged the next yellow
        # 0.31 m. Closest pair first matched the nudged stone's new place to
        # the other yellow (0.28 m, "did not move") and sent the one that was
        # hit 1.18 m across to where the nudged one ended up.
        before = [det("yellow", -0.313, 2.840), det("yellow", 0.199, 2.090)]
        after = [det("yellow", -0.058, 2.199), det("yellow", 0.361, 1.825)]
        got = shots.house_delta(before, after)
        moves = sorted((m["from_x"], m["from_y"], m["x"], m["y"]) for m in got["moved"])
        assert moves == [(-0.313, 2.840, -0.058, 2.199), (0.199, 2.090, 0.361, 1.825)]

    def test_the_colour_that_did_not_throw_cannot_gain_a_stone(self):
        # OcyhldUbu8A end 5 rock 16: yellow's last rock sent a red 3.2 m to the
        # back of the house. Nothing but the thrown rock arrives, so the red
        # that "appeared" is the one that left, however far it went.
        before = [det("red", -0.53, 1.96)]
        after = [det("red", -1.60, -1.08), det("yellow", -0.08, 0.95)]
        got = shots.house_delta(before, after, thrower="yellow", delivered=1)
        assert [(m["from_x"], m["x"]) for m in got["moved"]] == [(-0.53, -1.60)]
        assert [a["color"] for a in got["added"]] == ["yellow"]
        assert got["removed"] == []

    def test_the_thrown_stone_is_the_arrival_of_its_own_colour(self):
        # Once the thrown stone is known, the thrower's other stones cannot
        # arrive either: this red was knocked 2 m, it did not appear.
        before = [det("red", 1.0, 3.0)]
        after = [det("red", 0.4, 1.1), det("red", 0.1, 0.0)]
        got = shots.house_delta(before, after, thrower="red", delivered=1)
        assert [(a["x"], a["y"]) for a in got["added"]] == [(0.1, 0.0)]
        assert [(m["from_x"], m["x"]) for m in got["moved"]] == [(1.0, 0.4)]

    def test_without_the_thrown_stone_its_colour_keeps_the_distance_rule(self):
        before = [det("red", 2.0, 3.0)]
        after = [det("red", -2.0, -1.5)]
        got = shots.house_delta(before, after, thrower="red", delivered=None)
        assert len(got["removed"]) == 1 and len(got["added"]) == 1

    def test_colours_are_never_matched_across(self):
        before = [det("red", 0.2, 0.3)]
        after = [det("yellow", 0.2, 0.3)]
        got = shots.house_delta(before, after)
        assert len(got["added"]) == 1 and len(got["removed"]) == 1

    def test_an_empty_house_before_is_all_additions(self):
        after = [det("red", 0.2, 0.3), det("yellow", 1.0, 1.0)]
        got = shots.house_delta([], after)
        assert len(got["added"]) == 2


class TestDeliveredStone:
    """Which rock in the house is the one that was just thrown."""

    def _dv(self, color, t, x=0.0, y=0.0):
        from curling_score.detect.delivery import Delivery

        return Delivery(color=color, t_enter=t, t_rest=t + 8.0, entry_y_m=4.0,
                        rest_x_m=x, rest_y_m=y, travel_m=3.0)

    def test_it_points_at_the_stone_where_the_delivery_stopped(self):
        a = [det("yellow", 1.5, 1.5), det("red", 0.1, 0.05)]
        dvs = [self._dv("red", 10, x=0.1, y=0.0)]
        got = shots.from_deliveries(dvs, TestShotsFromDeliveries()._frames(
            {0: [], 19: a}))
        assert got[0].delivered_stone_index == 1

    def test_it_never_points_at_the_other_team(self):
        a = [det("yellow", 0.1, 0.0)]
        dvs = [self._dv("red", 10, x=0.1, y=0.0)]
        got = shots.from_deliveries(dvs, TestShotsFromDeliveries()._frames(
            {0: [], 19: a}))
        assert got[0].delivered_stone_index is None

    def test_it_never_points_at_a_stone_that_was_already_there(self):
        # The delivery's rest was read on top of a stone that sat there before
        # the shot. A rock that struck it would have stopped a stone's width
        # short, so that is the old stone, unmoved -- a bystander.
        old = det("red", 0.1, 0.05)
        dvs = [self._dv("red", 10, x=0.1, y=0.0), self._dv("red", 60, x=0.1, y=0.0)]
        got = shots.from_deliveries(dvs, TestShotsFromDeliveries()._frames(
            {0: [], 19: [old], 69: [old, det("red", -1.2, 0.4)]}))
        assert got[-1].delivered_stone_index is None
        assert [a["x"] for a in got[-1].house_delta["added"]] == [-1.2]
        assert got[-1].house_delta["moved"] == []

    def test_a_shooter_that_is_not_in_the_house_leaves_it_unset(self):
        a = [det("red", -2.0, 3.0)]
        dvs = [self._dv("red", 10, x=0.1, y=0.0)]
        got = shots.from_deliveries(dvs, TestShotsFromDeliveries()._frames(
            {0: [], 19: a}))
        assert got[0].delivered_stone_index is None


class TestAnEndTheStreamJoinedLate:
    """The Tuesday Super League of 2026-09-29 started just before its streams
    came up: each sheet's first end showed only its last 8, 11 or 12 rocks. The
    rocks we saw are the end's last ones, so every missing rock goes before
    the first one seen -- however many, since there is no gap to place -- and
    the thrower, the rock-of-player and the hammer then come out right."""

    def _dvs(self, n, first):
        other = "red" if first == "yellow" else "yellow"
        dv = TestShotsFromDeliveries()._dv
        return [dv(first if i % 2 == 0 else other, 10 + 50 * i) for i in range(n)]

    def _frames(self):
        return TestShotsFromDeliveries()._frames({0: []})

    def test_eight_seen_are_rocks_nine_to_sixteen(self):
        got = shots.from_deliveries(self._dvs(8, "yellow"), self._frames(), joined_late=True)
        assert len(got) == 16
        assert [s.missing for s in got] == [True] * 8 + [False] * 8
        assert got[8].color == "yellow"
        colors = [s.color for s in got]
        assert all(a != b for a, b in zip(colors, colors[1:]))

    def test_the_hammer_is_whoever_threw_the_last_rock_seen(self):
        """Eleven seen from a red: rock 16 is the last red, so red had the
        hammer -- numbered from 1, the end said yellow."""
        got = shots.from_deliveries(self._dvs(11, "red"), self._frames(), joined_late=True)
        assert [s.missing for s in got] == [True] * 5 + [False] * 11
        assert got[15].color == "red"
        assert shots.hammer_from_shots(got) == "red"

    def test_a_few_missing_all_go_first_not_to_the_gaps(self):
        """Twelve seen: the short-end filler would place some blanks at the end;
        a stream that joined late missed only the start."""
        got = shots.from_deliveries(self._dvs(12, "red"), self._frames(), joined_late=True)
        assert [s.missing for s in got] == [True] * 4 + [False] * 12

    def test_a_full_end_is_left_alone(self):
        got = shots.from_deliveries(self._dvs(16, "yellow"), self._frames(), joined_late=True)
        assert not any(s.missing for s in got)

    def test_every_leading_blank_is_unknown_and_inferred(self):
        got = shots.from_deliveries(self._dvs(8, "yellow"), self._frames(), joined_late=True)
        for s in got[:8]:
            assert s.state_known is False and s.color_inferred is True and s.delivery is None


class TestShortEndsAreFilledWithBlanks:
    """fit_end enforces alternation, so a missed rock shows up as a short end.

    It never shows up as a repeated colour -- the fit has already dropped
    whatever broke the pattern -- so the count is the only signal left.
    """

    def _dv(self, color, t):
        return TestShotsFromDeliveries()._dv(color, t)

    def _frames(self, at):
        return TestShotsFromDeliveries()._frames(at)

    def _alternating(self, n, first="yellow", step=50, start=10):
        colors = [first, "red"] * n
        return [self._dv(colors[i], start + i * step) for i in range(n)]

    def test_an_end_missing_more_than_a_handful_is_not_filled(self):
        # With half the end gone, every blank's position would be invented.
        # The end-level "complete: false" is the honest signal there.
        got = shots.from_deliveries(self._alternating(3), self._frames({0: []}))
        assert len(got) == 3
        assert not any(s.missing for s in got)

    def test_a_full_end_is_left_alone(self):
        got = shots.from_deliveries(self._alternating(16), self._frames({0: []}))
        assert len(got) == 16
        assert not any(s.missing for s in got)

    def test_an_end_one_rock_short_gains_one_blank_at_the_end(self):
        # A single blank cannot go in the middle without breaking alternation,
        # so its only possible home is the end.
        got = shots.from_deliveries(self._alternating(15), self._frames({0: []}))
        assert len(got) == 16
        assert [s.missing for s in got] == [False] * 15 + [True]

    def test_the_appended_blank_keeps_the_colours_alternating(self):
        got = shots.from_deliveries(self._alternating(15), self._frames({0: []}))
        colors = [s.color for s in got]
        assert all(a != b for a, b in zip(colors, colors[1:]))
        assert colors.count("red") == 8 and colors.count("yellow") == 8

    def test_a_pair_is_inserted_where_the_long_gap_is(self):
        # Thirteen rocks with one gap three times the usual: two went unseen
        # there, and the third is the one after the last we saw.
        dvs = self._alternating(13)
        dvs = [d if i < 7 else
               type(d)(**{**d.__dict__, "t_enter": d.t_enter + 110,
                          "t_rest": d.t_rest + 110})
               for i, d in enumerate(dvs)]
        got = shots.from_deliveries(dvs, self._frames({0: []}))
        assert len(got) == 16
        blanks = [i for i, s in enumerate(got) if s.missing]
        assert len(blanks) == 3
        assert blanks[0] == 7 and blanks[1] == 8   # the pair, at the gap
        assert blanks[2] == 15                     # the odd one, at the end

    def test_filling_never_breaks_alternation(self):
        for n in (12, 13, 14, 15):
            got = shots.from_deliveries(self._alternating(n),
                                        self._frames({0: []}))
            colors = [s.color for s in got]
            assert len(got) == 16, n
            assert all(a != b for a, b in zip(colors, colors[1:])), (n, colors)
            assert colors.count("red") == 8, (n, colors)

    def test_every_inserted_blank_is_unknown_not_empty(self):
        got = shots.from_deliveries(self._alternating(13), self._frames({0: []}))
        for s in got:
            if s.missing:
                assert s.state_known is False
                assert s.stones == [] and s.delivery is None

    def test_an_end_with_no_deliveries_stays_empty(self):
        # Nothing observed is not the same as sixteen unknown rocks; an end we
        # never saw at all should not be presented as one to chart.
        assert shots.from_deliveries([], self._frames({0: []})) == []


class TestStonesOnTheSheetPlaceTheBlanks:
    """The sheet cannot hold more stones than rocks have been thrown."""

    def _alt(self, n, first="red"):
        other = "yellow" if first == "red" else "red"
        dv = TestShortEndsAreFilledWithBlanks()._dv
        return [dv(first if i % 2 == 0 else other, 10 + i * 50) for i in range(n)]

    def _plan(self, n, sizes, first="red"):
        return shots._fill_short_end(
            shots._with_placeholders(self._alt(n, first)), 16, house_sizes=sizes)

    def test_three_stones_after_the_first_seen_rock_means_two_went_before(self):
        # Game 3 end 4 of the 5U championship: the two lead guards were never
        # seen, so the first house read held three stones. Timing could not
        # place them -- the end's clock had not started -- but the count can.
        plan = self._plan(14, [3] + [4] * 13)
        blanks = [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)]
        assert blanks == [0, 1]
        # The rock we saw first was the third thrown and keeps its colour.
        assert [c for c, _ in plan[:3]] == ["red", "yellow", "red"]

    def test_the_end_stays_legal(self):
        plan = self._plan(14, [3] + [4] * 13)
        colors = [c for c, _ in plan]
        assert len(plan) == 16
        assert all(a != b for a, b in zip(colors, colors[1:]))
        assert colors.count("red") == 8

    def test_one_rock_missed_before_the_first_seen_leads_the_end_alone(self):
        # Game 3 end 6: a red draw ran to the back of the house under the
        # sweepers and was never a candidate; the first house read held two
        # stones after one seen delivery. A lone blank cannot go between two
        # alternating rocks, but before the first there is nothing to break.
        plan = self._plan(15, [2] + [3] * 14, first="yellow")
        blanks = [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)]
        assert blanks == [0]
        assert [c for c, _ in plan[:3]] == ["red", "yellow", "red"]
        colors = [c for c, _ in plan]
        assert all(a != b for a, b in zip(colors, colors[1:]))
        assert colors.count("red") == 8

    def test_three_missed_at_the_front_take_three_blanks(self):
        plan = self._plan(13, [4] + [5] * 12, first="red")
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == [0, 1, 2]
        assert [c for c, _ in plan[:4]] == ["yellow", "red", "yellow", "red"]

    def test_a_house_that_never_outgrows_the_count_changes_nothing(self):
        # Fourteen rocks, houses of at most one stone each: blanks go where
        # they always did, at the end.
        plan = self._plan(14, [1] * 14)
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == [14, 15]

    def test_one_stone_too_many_at_the_front_costs_one_blank(self):
        # Evidence for one rock before the first seen buys exactly one blank
        # there; the rest of the deficit goes to the tail as before.
        plan = self._plan(13, [2] + [3] * 12)
        blanks = [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)]
        assert blanks == [0, 14, 15]

    def test_one_stone_too_many_mid_end_still_costs_a_pair(self):
        # Between two alternating neighbours a lone blank cannot exist.
        sizes = list(range(1, 8)) + [9, 10, 11, 12, 13, 14]
        plan = self._plan(13, sizes)
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == [7, 8, 15]

    def test_it_never_invents_more_rocks_than_the_end_is_short(self):
        plan = self._plan(15, [4] + [5] * 14)   # one short; the count says three
        assert len(plan) == 16
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == [0]

    def test_evidence_mid_end_puts_the_pair_there(self):
        # Ten rocks alternate cleanly, then the eleventh house holds two more
        # stones than have been thrown: the pair goes before it, not at the end.
        sizes = list(range(1, 11)) + [13, 14, 15, 16]
        plan = self._plan(14, sizes)
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == [10, 11]

    def test_from_deliveries_feeds_the_house_sizes_through(self):
        # Fourteen alternating deliveries; the first settles with three stones
        # already on the sheet. The blanks lead the end.
        from curling_score.detect.rocks import Detection

        def det(color, x, y):
            return Detection(color=color, x_m=x, y_m=y, x_px=0.0, y_px=0.0,
                             area_px=150.0, confidence=0.9)

        dvs = self._alt(14)
        frames = []
        for i, dv in enumerate(dvs):
            stones = [det("red", 0.3, 4.2), det("yellow", 0.3, 3.5),
                      det(dv.color, 0.0, -1.7)] + [
                det("red" if k % 2 else "yellow", 0.4 * k - 1.0, 0.5) for k in range(i)]
            for k in range(20):
                frames.append((dv.t_rest + 0.5 * k, stones))
        got = shots.from_deliveries(dvs, frames)
        assert [s.missing for s in got[:3]] == [True, True, False]
        assert [s.color for s in got[:3]] == ["red", "yellow", "red"]
        assert got[2].number == 3 and got[2].delivery is dvs[0]
        assert not any(s.missing for s in got[3:])


class TestFillingAgainstRealEnds:
    """The four short ends of the reference VOD, by their real delivery times.

    Synthetic fixtures cannot show that the parity rule beats timing alone --
    these can. g2e1 has three gaps at twice its own median and is only one rock
    short, so a gap-only filler would have invented three blanks there; parity
    says a lone blank can only go at the end, and it does.
    """

    # (label, first colour, inter-delivery gaps in seconds, expected blank
    #  positions) -- gaps read from out_chart/timeline.json, t_enter deltas.
    ENDS = [
        ("g1e1", "yellow",
         [48, 47, 60, 53, 35, 50, 159, 82, 68, 50, 58, 52], [7, 8, 15]),
        ("g2e1", "yellow",
         [56, 39, 41, 49, 56, 46, 40, 55, 69, 46, 120, 118, 119, 56], [15]),
        ("g2e3", "yellow",
         [48, 31, 37, 59, 50, 163, 47, 66, 69, 68, 62, 84], [6, 7, 15]),
        ("g2e4", "red",
         [39, 54, 58, 33, 40, 47, 58, 54, 78, 49, 74, 114, 118, 78], [15]),
    ]

    def _deliveries(self, first, gaps):
        from curling_score.detect.delivery import Delivery

        t, color, out = 100.0, first, []
        for i in range(len(gaps) + 1):
            out.append(Delivery(color=color, t_enter=t, t_rest=t + 8.0,
                                entry_y_m=4.0, rest_x_m=0.0, rest_y_m=0.0,
                                travel_m=3.0))
            if i < len(gaps):
                t += gaps[i]
            color = "red" if color == "yellow" else "yellow"
        return out

    @pytest.mark.parametrize("label,first,gaps,expected", ENDS,
                             ids=[e[0] for e in ENDS])
    def test_blanks_land_where_the_evidence_puts_them(self, label, first,
                                                      gaps, expected):
        plan = shots._fill_short_end(
            shots._with_placeholders(self._deliveries(first, gaps)), 16)
        assert [i for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)] == expected

    @pytest.mark.parametrize("label,first,gaps,expected", ENDS,
                             ids=[e[0] for e in ENDS])
    def test_every_filled_end_is_a_legal_end(self, label, first, gaps,
                                             expected):
        plan = shots._fill_short_end(
            shots._with_placeholders(self._deliveries(first, gaps)), 16)
        colors = [c for c, _dv in plan]
        assert len(plan) == 16
        assert all(a != b for a, b in zip(colors, colors[1:])), colors
        assert colors.count("red") == 8 and colors.count("yellow") == 8

    def test_timing_alone_would_have_got_g2e1_wrong(self):
        # Three gaps at ~2.1x the median, but the end is one rock short. A
        # filler that trusted the gaps would have placed three blanks.
        _label, first, gaps, _expected = self.ENDS[1]
        median = sorted(gaps)[len(gaps) // 2]
        long_gaps = [g for g in gaps if g >= shots.GAP_FACTOR * median]
        assert len(long_gaps) == 3, long_gaps
        plan = shots._fill_short_end(
            shots._with_placeholders(self._deliveries(first, gaps)), 16)
        assert sum(1 for _c, dv in plan if shots.unseen(dv)) == 1


class TestWhyARockIsBlank:
    """Each blank says what put it there (`shots.Unseen`): a conceded end
    gives back the blanks that were only ever a guess (`timeline.concede`)."""

    def _why(self, plan):
        return [(i, dv.why) for i, (_c, dv) in enumerate(plan) if shots.unseen(dv)]

    def test_a_long_gap_and_the_tail(self):
        """g1e1 of the reference VOD: a pair in its 159 s gap, one at the end."""
        label, first, gaps, _ = TestFillingAgainstRealEnds.ENDS[0]
        dvs = TestFillingAgainstRealEnds()._deliveries(first, gaps)
        plan = shots._fill_short_end(shots._with_placeholders(dvs), 16)
        assert self._why(plan) == [(7, "gap"), (8, "gap"), (15, "tail")]

    def test_stones_the_sheet_held_before_any_rock_was_seen(self):
        dvs = TestStonesOnTheSheetPlaceTheBlanks()._alt(14)
        plan = shots._fill_short_end(shots._with_placeholders(dvs), 16,
                                     house_sizes=[3] + [4] * 13)
        assert self._why(plan) == [(0, "house"), (1, "house")]

    def test_two_rocks_of_one_colour_in_a_row(self):
        dv = TestShortEndsAreFilledWithBlanks()._dv
        plan = shots._with_placeholders([dv("red", 10), dv("red", 60), dv("yellow", 110)])
        assert self._why(plan) == [(1, "alternation")]

    def test_a_recording_that_began_inside_the_end(self):
        dvs = TestShortEndsAreFilledWithBlanks()._alternating(14)
        plan = shots._lead_blanks(shots._with_placeholders(dvs), 16)
        assert self._why(plan) == [(0, "lead"), (1, "lead")]


class TestAHoggedRockInTheSequence:
    def test_it_is_a_known_shot_that_changed_nothing(self):
        from curling_score.detect import release

        dvs = TestShortEndsAreFilledWithBlanks()._alternating(4)   # y r y r at 10, 60, 110, 160
        hog = release.as_delivery(release.Release("yellow", 210.0, 4.0, 2.0))
        got = shots.from_deliveries(dvs + [hog], TestShotsFromDeliveries()._frames({0: []}))
        last = got[4]
        assert last.color == "yellow" and last.missing is False
        assert last.state_known is True
        assert last.delivered_stone_index is None


class TestTheReleaseThatThrewIt:
    """A shot has to carry its own release, or the split has nothing to time."""

    def _one_delivery(self):
        from curling_score.detect.delivery import Delivery
        return Delivery(color="red", t_enter=100.0, t_rest=108.0, entry_y_m=4.2,
                        rest_x_m=0.1, rest_y_m=0.4, travel_m=3.8)

    def _frames(self, dv):
        stone = det(dv.color, dv.rest_x_m, dv.rest_y_m)
        return [(dv.t_rest + i * 0.5, [stone]) for i in range(20)]

    def test_a_shot_keeps_the_release_it_was_paired_with(self):
        from curling_score.detect.release import Release
        dv = self._one_delivery()
        r = Release(color="red", t=88.0, y_exit_m=3.1, speed_m_s=1.9)
        built = shots.from_deliveries([dv], self._frames(dv),
                                      thrown_by={id(dv): r})
        assert built[0].release is r

    def test_a_rock_timed_by_its_release_alone_carries_that_release(self):
        """Hogged, or arrived unseen: never paired, because nothing arrived.
        Without its release the clock, the hog crossing and the broom all
        take its t_enter -- the throw -- for an arrival, 16 s too late."""
        from curling_score.detect import release
        r = release.Release(color="red", t=88.0, y_exit_m=3.1, speed_m_s=1.9)
        hog = release.as_delivery(r)
        built = shots.from_deliveries([hog], self._frames(hog))
        assert built[0].release is r

    def test_a_shot_with_no_release_still_builds(self):
        dv = self._one_delivery()
        built = shots.from_deliveries([dv], self._frames(dv))
        assert built[0].release is None
        assert built[0].delivery is dv

    def test_a_placeholder_shot_has_no_release(self):
        from curling_score.detect.release import Release
        dv = self._one_delivery()
        r = Release(color="red", t=88.0, y_exit_m=3.1, speed_m_s=1.9)
        built = shots.from_deliveries([dv], self._frames(dv),
                                      thrown_by={id(dv): r})
        assert all(s.release is None for s in built if s.missing)


class TestDoublesEnds:
    def _dv(self, color, t):
        return TestShotsFromDeliveries()._dv(color, t)

    def _frames(self, at):
        return TestShotsFromDeliveries()._frames(at)

    def _alternating(self, n):
        return [self._dv("yellow" if i % 2 == 0 else "red", 10 + 30 * i) for i in range(n)]

    def test_eight_rocks_in_is_two_short_of_a_doubles_end(self):
        from curling_score.game import format as F

        got = shots.from_deliveries(self._alternating(8), self._frames({0: []}),
                                    fmt=F.DOUBLES)
        assert len(got) == 10
        assert [s.missing for s in got[8:]] == [True, True]

    def test_the_same_eight_are_too_few_to_fill_in_fours(self):
        got = shots.from_deliveries(self._alternating(8), self._frames({0: []}))
        assert len(got) == 8

    def test_a_doubles_end_stops_at_ten(self):
        from curling_score.game import format as F

        got = shots.from_deliveries(self._alternating(12), self._frames({0: []}),
                                    fmt=F.DOUBLES)
        assert len(got) == 10


class TestAShotDoesNotKnowItsThrowerAlone:
    def test_there_is_no_format_blind_throw_on_a_shot(self):
        """Who threw a shot depends on the game format; a Shot has none, so
        it must not answer with the four-player table. ``timeline.build_end``
        asks the format instead."""
        assert not hasattr(shots.Shot, "throw")


class TestPlacedStones:
    """Doubles: two stones sit in the house before rock 1 is thrown."""

    PLACED = [det("yellow", 0.0, -0.5), det("red", 0.0, 3.4)]

    def _dv(self, color, t, x, y):
        from curling_score.detect.delivery import Delivery

        return Delivery(color=color, t_enter=t, t_rest=t + 8.0, entry_y_m=4.0,
                        rest_x_m=x, rest_y_m=y, travel_m=3.0)

    def _frames(self, at):
        return TestShotsFromDeliveries()._frames(at)

    def _end(self, n, first=0):
        """n rocks, red first, from rock index ``first``; each house read holds
        the placed stones plus every rock thrown so far, seen or not."""
        rocks = [det("red" if i % 2 == 0 else "yellow", -1.0 + 0.2 * i, 1.0) for i in range(first + n)]
        dvs = [self._dv(r.color, 10 + 18 * i, r.x_m, r.y_m) for i, r in enumerate(rocks) if i >= first]
        at = {0: list(self.PLACED)}
        for i in range(first + n):
            at[10 + 18 * i + 8] = list(self.PLACED) + rocks[:i + 1]
        return dvs, self._frames(at)

    def test_rock_1_adds_only_itself(self):
        from curling_score.game import format as F

        dvs, fr = self._end(3)
        got = shots.from_deliveries(dvs, fr, fmt=F.DOUBLES, before=self.PLACED, base=2)
        added = got[0].house_delta["added"]
        assert len(added) == 1 and added[0]["color"] == "red"
        assert got[0].stones[got[0].delivered_stone_index].x_m == pytest.approx(-1.0)

    def test_the_placed_stones_add_no_leading_blanks(self):
        from curling_score.game import format as F

        dvs, fr = self._end(8)
        got = shots.from_deliveries(dvs, fr, fmt=F.DOUBLES, before=self.PLACED, base=2)
        assert len(got) == 10
        assert [s.missing for s in got[:2]] == [False, False]
        assert [s.missing for s in got[8:]] == [True, True]

    def test_without_the_base_they_would_invent_blanks(self):
        from curling_score.game import format as F

        dvs, fr = self._end(8)
        got = shots.from_deliveries(dvs, fr, fmt=F.DOUBLES)
        assert [s.missing for s in got[:2]] == [True, True]

    def test_a_missed_rock_1_still_gets_its_blank(self):
        from curling_score.game import format as F

        dvs, fr = self._end(7, first=1)      # rock 1 thrown, never seen
        got = shots.from_deliveries(dvs, fr, fmt=F.DOUBLES, before=self.PLACED, base=2)
        assert got[0].missing is True and got[1].missing is False
        assert got[0].color == "red" and got[1].color == "yellow"


class TestChangesTheShooterCouldNotMake:
    """A removal or a move needs the shooter to reach the stone, fast enough
    to send it that far (`shots._unreachable`)."""

    def _dv(self, color, t, x, y_rest, v0, *, a=0.1, y0=5.0):
        """A rock tracked straight down the sheet from y0 at v0 m/s, slowing
        at ``a``, to rest at y_rest -- or still running there, if v0 is more
        than that distance takes."""
        from curling_score.detect.delivery import Delivery

        track, s, v, dt = [], 0.0, v0, 0.1
        while y0 - s > y_rest and v > 0:
            track.append((t + len(track) * dt, x, y0 - s))
            s += v * dt
            v -= a * dt
        track.append((t + len(track) * dt, x, y_rest))
        return Delivery(color=color, t_enter=t, t_rest=track[-1][0], entry_y_m=y0,
                        rest_x_m=x, rest_y_m=y_rest, travel_m=y0 - y_rest,
                        track=tuple(track))

    def _frames(self, at):
        out = []
        for t in [i * 0.5 for i in range(400)]:
            cur = []
            for start, stones in sorted(at.items()):
                if t >= start:
                    cur = stones
            out.append((t, cur))
        return out

    def test_a_draw_that_stops_short_does_not_remove_a_guard_it_passed(self):
        # f_0zkA: rock 16 stops in front of the house, 0.6 m off two guards
        # the players then stood over; the read lost both.
        guards = [det("yellow", 0.45, 2.9), det("yellow", 0.40, 3.3)]
        dv = self._dv("red", 10, -0.15, 2.1, 0.76)
        rest = det("red", -0.15, 2.1)
        frames = self._frames({0: guards, 5: guards, dv.t_rest + 0.5: [rest]})
        shot = shots.from_deliveries([dv], frames, before=guards, base=2)[0]
        assert shot.house_delta["removed"] == []
        assert sorted(_xy(s) for s in shot.stones) == sorted(
            [(0.45, 2.9), (0.4, 3.3), (-0.15, 2.1)])

    def test_a_takeout_through_a_stone_removes_it(self):
        target = det("yellow", 0.0, 0.5)
        dv = self._dv("red", 10, 0.0, -1.0, 2.0)
        frames = self._frames({0: [target], dv.t_rest + 0.5: [det("red", 0.0, -1.0)]})
        shot = shots.from_deliveries([dv], frames, before=[target], base=1)[0]
        assert [c["color"] for c in shot.house_delta["removed"]] == ["yellow"]

    def test_a_stone_read_moved_far_from_the_path_is_where_it_was(self):
        # f_0ZH3: two reds pushed half a metre by hand, 1.4-1.9 m off the
        # shooter's path.
        red = det("red", 1.5, 0.5)
        dv = self._dv("yellow", 10, -0.5, -0.5, 1.5)
        after = [det("red", 1.5, 0.0), det("yellow", -0.5, -0.5)]
        frames = self._frames({0: [red], dv.t_rest + 0.5: after})
        shot = shots.from_deliveries([dv], frames, before=[red], base=1)[0]
        assert shot.house_delta["moved"] == []
        assert (1.5, 0.5) in [_xy(s) for s in shot.stones]

    def test_a_stone_struck_by_a_struck_stone_is_removed_too(self):
        hit, behind = det("yellow", 0.0, 0.5), det("yellow", 0.6, 0.2)
        dv = self._dv("red", 10, 0.0, 0.0, 2.5)
        frames = self._frames({0: [hit, behind], dv.t_rest + 0.5: [det("red", 0.0, 0.0)]})
        shot = shots.from_deliveries([dv], frames, before=[hit, behind], base=2)[0]
        assert len(shot.house_delta["removed"]) == 2

    def test_without_a_track_nothing_is_ruled_out(self):
        from curling_score.detect.delivery import Delivery

        guard = det("yellow", 0.3, 2.9)
        dv = Delivery(color="red", t_enter=10, t_rest=20, entry_y_m=5.0, rest_x_m=-0.15,
                      rest_y_m=2.1, travel_m=3.0)
        frames = self._frames({0: [guard], 20.5: [det("red", -0.15, 2.1)]})
        shot = shots.from_deliveries([dv], frames, before=[guard], base=1)[0]
        assert len(shot.house_delta["removed"]) == 1


def _xy(stone):
    return (round(stone.x_m, 3), round(stone.y_m, 3))


class TestAHitPassedOnByAStoneThatHardlyMoved:
    def test_a_guard_nudged_into_the_stone_behind_it_moves_that_stone(self):
        # -f3R g1 e3 r16: the shooter stops on a guard it tapped 0.2 m, not a
        # move, and the guard drove the red behind it 0.4 m deeper.
        t = TestChangesTheShooterCouldNotMake()
        guard, red = det("yellow", 0.0, 2.6), det("red", 0.0, 2.0)
        dv = t._dv("red", 10, 0.0, 2.85, 1.2, a=0.2)
        after = [det("yellow", 0.0, 2.45), det("red", 0.0, 1.6), det("red", 0.0, 2.85)]
        frames = t._frames({0: [guard, red], dv.t_rest + 0.5: after})
        shot = shots.from_deliveries([dv], frames, before=[guard, red], base=2)[0]
        assert [c["color"] for c in shot.house_delta["moved"]] == ["red"]

    def test_only_an_ends_last_rock_is_judged(self):
        # Between rocks the next read says whether a stone is gone.
        t = TestChangesTheShooterCouldNotMake()
        guard = det("yellow", 0.45, 2.9)
        first = t._dv("red", 10, -0.15, 2.1, 0.76)
        second = t._dv("yellow", 60, 1.5, 0.0, 1.7)
        frames = t._frames({0: [guard], first.t_rest + 0.5: [det("red", -0.15, 2.1)],
                            second.t_rest + 0.5: [det("red", -0.15, 2.1), det("yellow", 1.5, 0.0)]})
        got = shots.from_deliveries([first, second], frames, before=[guard], base=1)
        assert len(got[0].house_delta["removed"]) == 1


def seen(stones=(), players=()):
    from curling_score.detect.rocks import Seen

    return Seen(stones, players)


def player_over(x, y, half=0.3):
    """A player box 2 * half m square about (x, y)."""
    from curling_score.detect.rocks import PlayerBox

    return PlayerBox(0.0, 0.0, 1.0, 1.0, x - half, y - half, x + half, y + half, 0.9)


class TestAStoneUnderAPlayer:
    """A stone the read lost while a player stood over it is still there
    (`detect.cover.covered`, from the frames' own player boxes)."""

    BACK = (-1.65, -1.52)

    def _dv(self, color, t):
        from curling_score.detect.delivery import Delivery

        return Delivery(color=color, t_enter=t, t_rest=t + 8.0, entry_y_m=4.0,
                        rest_x_m=0.0, rest_y_m=0.0, travel_m=3.0)

    def _frames(self, at, players=None, plain=False, until=1000.0):
        """10 fps frames; `at` maps a time to a stone list. A player stands
        over the back stone's spot from `players` (a start time) to `until`."""
        out = []
        for i in range(800):
            t = i * 0.1
            cur = []
            for start, stones in sorted(at.items()):
                if t >= start:
                    cur = stones
            if plain:
                out.append((t, list(cur)))
            else:
                over = players is not None and players <= t < until
                out.append((t, seen(cur, [player_over(*self.BACK)] if over else [])))
        return out

    def _end(self, **kw):
        # 6vOTUuUSMKc g1 e7 rock 15: a skip crouched over the red behind
        # the house for all of the next rock's window, then stepped off it.
        back, shooter = det("red", *self.BACK), det("yellow", 0.3, 0.5)
        dvs = [self._dv("yellow", 10), self._dv("red", 60)]
        frames = self._frames({0: [back], 17: [shooter],
                               69: [back, shooter, det("red", 0.0, 0.0)]}, **kw)
        held = []
        got = shots.from_deliveries(dvs, frames, house_frames=frames, before=[back], base=1,
                                    held=held)
        return got, held

    def test_a_covered_stone_is_put_back(self):
        (first, second), held = self._end(players=17.0, until=68.0)
        assert first.house_delta["removed"] == []
        assert sorted(_xy(s) for s in first.stones) == [self.BACK, (0.3, 0.5)]
        assert second.house_delta["added"] == [{"color": "red", "x": 0.0, "y": 0.0}]
        assert held == [{"shot": 1, "color": "red", "x": -1.65, "y": -1.52}]

    def test_a_stone_seen_gone_stays_removed(self):
        (first, _), held = self._end()
        assert [c["color"] for c in first.house_delta["removed"]] == ["red"]
        assert held == []

    def test_plain_lists_change_nothing(self):
        # No players attribute at all: exactly the read made without the check.
        (first, second), held = self._end(plain=True)
        (bare_first, bare_second), _ = self._end()
        assert [c["color"] for c in first.house_delta["removed"]] == ["red"]
        assert first.house_delta == bare_first.house_delta
        assert second.house_delta == bare_second.house_delta
        assert sorted(_xy(s) for s in first.stones) == sorted(_xy(s) for s in bare_first.stones)
        assert held == []

    def test_a_read_that_lost_everything_still_puts_the_stone_back(self):
        # The read is empty, a player over the only previous stone: the check
        # runs without a stone in the read to hang it on.
        back = det("red", *self.BACK)
        frames = self._frames({0: [back], 17: []}, players=17.0, until=68.0)
        held = []
        (shot,) = shots.from_deliveries([self._dv("yellow", 10)], frames, house_frames=frames,
                                        before=[back], base=1, held=held)
        assert [_xy(s) for s in shot.stones] == [self.BACK]
        assert held == [{"shot": 1, "color": "red", "x": -1.65, "y": -1.52}]

    def test_the_last_rock_is_checked_too(self):
        # The last rock's window is cut where a settled stone is pushed off
        # (here at 24 s); the player is gone by then and the red still missing.
        # Over the whole 12 s window that is half the frames, so the check
        # reads the window the vote did, not the one it was cut from.
        back, old = det("red", *self.BACK), det("yellow", 0.3, 0.5)
        red = det("red", 0.0, 0.0)
        # A broom pushes it off a few centimetres a frame.
        push = {24 + 0.1 * k: [det("yellow", 0.3, 0.5 + 0.05 * (k + 1)), red] for k in range(10)}
        frames = self._frames({0: [back, old], 17: [old, red], **push,
                               25: [det("yellow", 0.3, 1.0), red]},
                              players=17.0, until=24.0)
        held = []
        (shot,) = shots.from_deliveries([self._dv("red", 10)], frames, house_frames=frames,
                                        before=[back, old], base=2, held=held)
        assert shot.house_delta["removed"] == []
        assert self.BACK in [_xy(s) for s in shot.stones]
        assert held == [{"shot": 1, "color": "red", "x": -1.65, "y": -1.52}]


class TestCover:
    """`covered` counts a stone hidden only when a player was over its spot in
    the frames it went unseen."""

    X, Y = 1.0, 1.0
    OVER = player_over(1.0, 1.0)

    def _window(self, *boxes, seen_stone=()):
        frames = [(i * 0.1, seen([], [b] if b else [])) for i, b in enumerate(boxes)]
        frames += [(10.0 + i * 0.1, seen([det("red", 1.02, 0.98)], [])) for i in range(len(seen_stone))]
        return frames

    def _covered(self, window, color="red"):
        from curling_score.detect.cover import covered

        return covered(self.X, self.Y, color, window)

    def test_under_a_player_whenever_unseen(self):
        assert self._covered(self._window(*[self.OVER] * 6))

    def test_an_open_empty_spot_means_it_left(self):
        assert not self._covered(self._window(*[self.OVER] * 4, None, None))

    def test_frames_it_was_seen_in_say_nothing(self):
        # Seen with no player over it, three times: not counted either way.
        assert self._covered(self._window(*[self.OVER] * 5, seen_stone=[0, 0, 0]))

    def test_another_colour_does_not_count_as_seen(self):
        # The same frames, asked of a yellow stone: the red there is not it,
        # so those three frames are unseen and bare.
        assert not self._covered(self._window(*[self.OVER] * 5, seen_stone=[0, 0, 0]),
                                 color="yellow")

    def test_four_unseen_frames_is_not_enough(self):
        assert not self._covered(self._window(*[self.OVER] * 4))

    def test_a_box_beside_the_spot_is_not_over_it(self):
        from curling_score.geometry import constants as C

        # Its right edge 0.2 m clear of the stone's left edge.
        beside = player_over(self.X - C.STONE_RADIUS_M - 0.2 - 0.3, self.Y)
        assert not self._covered(self._window(*[beside] * 6))

    def test_a_box_whose_edge_a_stone_width_short_still_covers_it(self):
        # The stone's centre is 0.1 m past the box, inside its radius.
        near = player_over(self.X - 0.1 - 0.3, self.Y)
        assert self._covered(self._window(*[near] * 6))

    def test_frames_with_no_players_attribute_have_none(self):
        assert not self._covered([(i * 0.1, []) for i in range(8)])

    def test_a_spot_bare_when_it_went_and_walked_over_after_is_not_cover(self):
        # 4RrN g0 e2 rock 16: the red knocked out, its spot bare for a second,
        # then the players walked across it for the rest of the window --
        # covered in 90% of the frames, but not when it went.
        assert not self._covered(self._window(*[None] * 10, *[self.OVER] * 90))

    def test_covered_from_its_first_unseen_frame(self):
        assert self._covered(self._window(*[self.OVER] * 90, *[None] * 10))

    def test_one_bare_frame_at_the_onset_is_enough_to_refuse(self):
        assert not self._covered(self._window(None, *[self.OVER] * 20))

    def test_the_onset_is_the_last_time_it_went_unseen(self):
        # Seen, then a player steps over it: the unseen stretch starts covered.
        # A bare miss earlier, before it was seen again, does not count against it.
        window = [(0.0, seen([], []))]
        window += [(0.1 + i * 0.1, seen([det("red", 1.02, 0.98)], [])) for i in range(5)]
        window += [(1.0 + i * 0.1, seen([], [self.OVER])) for i in range(20)]
        assert self._covered(window)

    def test_another_colours_stone_on_the_spot_proves_it_open(self):
        # A hit-and-stick: a yellow sits where the red was, a player box over
        # it too. The spot is in view, so the red is not under anybody.
        window = [(i * 0.1, seen([det("yellow", 1.02, 0.98)], [self.OVER])) for i in range(8)]
        assert not self._covered(window)


class TestALastRockPushedWhileStillSliding:
    """Rock 16 all but stopped in the house, and the players clearing it pushed
    it off before it did (s_1EJGWBv46q5BUtMzT end 1: a yellow draw at 0.4 m/s,
    0.8 m from the tee, shoved to the back corner at 1.2 m/s). Its track ran on
    through the push and the house was read after the clearing, so the end was
    scored from rock 15: red 2 where the board said yellow 1."""

    REDS = [det("red", 0.56, 1.68), det("red", 0.40, 3.50), det("red", -1.84, 0.40)]

    def _dv(self, color="yellow", t=100.0, x=-0.12, y_push=0.83, v_push=0.38, *,
            a=0.06, y0=4.6, shove=(0.8, -0.8), shove_s=2.0, came_to_rest=False,
            hole_s=0.0):
        """A rock tracked straight down from y0, slowing at ``a`` to v_push m/s
        at y_push, then shoved at ``shove`` m/s (per axis) for shove_s seconds.
        ``hole_s`` drops that much of the track just before the shove."""
        from curling_score.detect.delivery import Delivery

        v = (v_push ** 2 + 2 * a * (y0 - y_push)) ** 0.5
        track, y, dt = [], y0, 0.1
        while y > y_push:
            track.append((round(t + len(track) * dt, 1), x, y))
            y -= v * dt
            v -= a * dt
        t_push = round(t + len(track) * dt, 1)
        track.append((t_push, x, y_push))
        if hole_s:
            track = [p for p in track if not t_push - hole_s - 0.05 < p[0] < t_push]
        for k in range(1, int(round(shove_s / dt)) + 1):
            track.append((round(t_push + k * dt, 1), x + shove[0] * k * dt,
                          y_push + shove[1] * k * dt))
        end = track[-1]
        self.t_push = t_push
        return Delivery(color=color, t_enter=t, t_rest=end[0], entry_y_m=y0,
                        rest_x_m=end[1], rest_y_m=end[2], travel_m=y0 - end[2],
                        came_to_rest=came_to_rest, reason="house-remove",
                        track=tuple(track))

    def _frames(self, dv, house):
        """The house as it was until a second after the shove, then cleared;
        the rock wherever its track has it."""
        at = {p[0]: p for p in dv.track}
        out = []
        for k in range(int(dv.t_enter * 10) - 20, int(dv.t_enter * 10) + 600):
            t = round(k * 0.1, 1)
            cur = list(house) if t < self.t_push + 1.0 else []
            if t in at:
                cur.append(det(dv.color, at[t][1], at[t][2]))
            out.append((t, cur))
        return out

    def _shot(self, dv, house=None, **kw):
        house = self.REDS if house is None else house
        return shots.from_deliveries([dv], self._frames(dv, house), before=house,
                                     base=len(house), **kw)[0]

    def test_it_counts_where_it_was_pushed_and_the_house_stays(self):
        dv = self._dv()
        shot = self._shot(dv)
        yellow = [_xy(s) for s in shot.stones if s.color == "yellow"]
        assert yellow == [pytest.approx((-0.12, 0.83), abs=0.05)]
        assert sorted(_xy(s) for s in shot.stones if s.color == "red") == sorted(
            _xy(r) for r in self.REDS)
        assert shot.house_delta["removed"] == [] and shot.house_delta["moved"] == []
        assert [c["color"] for c in shot.house_delta["added"]] == ["yellow"]
        assert shot.stones[shot.delivered_stone_index].color == "yellow"

    def test_its_rest_is_the_push(self):
        dv = self._dv()
        shot = self._shot(dv)
        # Within a sample: the speed read across the shove's first frames.
        assert shot.t_rest_s == pytest.approx(self.t_push, abs=0.15)
        assert shot.delivery.came_to_rest is True
        assert (shot.delivery.rest_x_m, shot.delivery.rest_y_m) == pytest.approx(
            (-0.12, 0.83), abs=0.05)
        assert shot.delivery.track[-1][0] == shot.t_rest_s

    def test_the_release_that_threw_it_stays_with_it(self):
        dv = self._dv()
        release = object()
        shot = self._shot(dv, thrown_by={id(dv): release})
        assert shot.release is release

    def test_one_that_touched_a_stone_first_is_left_alone(self):
        # The speed-up may then be the tracker on a struck stone.
        guard = det("red", -0.12, 2.3)
        dv = self._dv()
        shot = self._shot(dv, house=[guard])
        assert shot.delivery is dv and shot.t_rest_s == dv.t_rest

    def test_mid_end_nothing_changes(self):
        dv = self._dv()
        nxt = self._dv(color="red", t=dv.t_rest + 40.0)
        frames = self._frames(dv, self.REDS)
        got = shots.from_deliveries([dv, nxt], frames, before=self.REDS, base=3)
        assert got[0].delivery is dv

    def test_one_seen_coming_to_rest_is_left_alone(self):
        dv = self._dv(came_to_rest=True)
        assert self._shot(dv).delivery is dv

    def test_a_speed_up_across_a_hole_in_the_track_is_not_a_push(self):
        dv = self._dv(hole_s=1.5)
        assert self._shot(dv).delivery is dv

    def test_a_speed_up_short_of_the_house_is_not_a_push(self):
        dv = self._dv(y_push=3.3)
        assert self._shot(dv).delivery is dv

    def test_a_rock_still_running_is_not_all_but_stopped(self):
        dv = self._dv(v_push=0.8, shove=(1.5, -1.5))
        assert self._shot(dv).delivery is dv
