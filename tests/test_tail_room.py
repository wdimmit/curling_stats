"""Blanks the filler put in a pause between two rocks, moved after the end's
last rock seen when that pause could not hold them and the quiet after the
end could (`timeline.tail_room`).

11/17 Tuesday Super League sheet 1 (s_0DbMB0ba62OPPgA5O), end 6: rocks 1-13
seen, then red's skip flashed after a 79 s pause and nothing more was seen.
The filler read that pause -- 1.79x the end's median, over its 1.7 -- as
holding two unseen rocks, so the flash was charted as rock 16 with 14 and 15
blank. The user: it was rock 14. The pause had room for no rock at all (a pair
needs about three of the end's intervals), while end 7's rock 1 came 172 s
after the flash stopped, where the game's other ends began 26-41 s after
their last rock: two rocks' worth of quiet after the end, which is where the
two the end is short were thrown.
"""

import copy

from curling_score import analyze, timeline
from curling_score.game import format as format_mod
from curling_score.game.segment import EndSegment, GameSegment

# End 6 as charted: (number, colour, release, tee, enter, rest, thinking).
END_6 = [
    (1, "yellow", 4006.3, 4007.35, 4021.9, 4034.7, None),
    (2, "red", 4050.5, 4051.41, 4067.1, 4077.5, 11.71),
    (3, "yellow", 4086.4, 4087.43, 4102.6, 4113.5, 4.93),
    (4, "red", 4130.1, 4130.88, 4142.6, 4149.4, 12.38),
    (5, "yellow", 4166.4, 4167.34, 4179.0, 4184.1, 12.94),
    (6, "red", 4209.5, 4210.41, 4222.8, 4227.0, 21.31),
    (7, "yellow", 4254.8, 4255.7, 4267.1, 4278.8, 23.7),
    (8, "red", 4298.2, 4299.1, 4311.1, 4319.8, 15.3),
    (9, "yellow", 4343.6, 4344.46, 4354.3, 4361.7, 19.66),
    (10, "red", 4393.6, 4394.48, 4405.82, 4415.92, 27.78),
    (11, "yellow", 4433.62, 4434.42, 4444.02, 4448.72, 13.5),
    (12, "red", 4500.92, 4501.73, 4513.92, 4524.82, 48.01),
    (13, "yellow", 4548.92, 4549.75, 4561.22, 4568.02, 19.94),
    (14, "red", None, None, None, None, None),
    (15, "yellow", None, None, None, None, None),
    (16, "red", 4628.62, 4629.59, 4639.92, 4646.62, None),
]
# The game's changeovers, from each end's last rock stopping to the next
# end's rock 1 release: after end 6 it is 172.4 s.
CHANGEOVERS = [27.2, 38.3, 40.7, 25.6, 29.1, 172.4, 38.8]

FOURS = format_mod.FOURS


def shot(n, colour, release=None, tee=None, enter=None, rest=None, think=None,
         *, end=1, unseen=None):
    missing = release is None
    return {"number": n, "color": colour, "missing": missing, "color_inferred": missing,
            "unseen": ("gap" if missing else None) if unseen is None else unseen,
            "t_release_s": release, "t_tee_s": tee, "t_tee_estimated": False,
            "t_enter_s": enter, "t_rest_s": rest, "thinking_time_s": think,
            "label": FOURS.shot_label(end, n), "shot_type": "unknown" if missing else "draw"}


def full_end(number, first_release, first="red", interval=45.0):
    """Sixteen rocks seen, one every ``interval`` seconds."""
    other = "yellow" if first == "red" else "red"
    shots = []
    for i in range(16):
        r = first_release + i * interval
        shots.append(shot(i + 1, first if i % 2 == 0 else other, r, r + 0.9, r + 15.0,
                          r + 28.0, None if i == 0 else interval - 28.0 + 0.9 - 5.0,
                          end=number))
    return end_dict(number, shots)


def end_dict(number, shots):
    seen = [s for s in shots if not s["missing"]]
    think = [s["thinking_time_s"] for s in shots]
    return {"number": number, "shots": shots,
            "scored_from_shot": seen[-1]["number"],
            "thinking_time": {
                "red": round(sum(t for s, t in zip(shots, think)
                                 if t is not None and s["color"] == "red"), 2),
                "yellow": round(sum(t for s, t in zip(shots, think)
                                    if t is not None and s["color"] == "yellow"), 2),
                "measured_shots": sum(t is not None for t in think),
                "unmeasured_shots": sum(t is None for t in think),
                "estimated_shots": 0, "anomalies": 0}}


def sheet_1(changeovers=CHANGEOVERS, end_6=END_6):
    """The game: end 6 as charted, the others whole, the changeovers as played."""
    ends, rest = [], None
    six = [shot(*row, end=6) for row in end_6]
    six_first = six[0]["t_release_s"]
    # Ends 1-5 run backwards from end 6's rock 1, ends 7-8 forwards from its
    # last rock, each separated by its changeover.
    starts = {6: six_first}
    for k in range(5, 0, -1):
        starts[k] = starts[k + 1] - CHANGEOVERS[k - 1] - (15 * 45.0 + 28.0)
    for k in range(1, 9):
        if k == 6:
            ends.append(end_dict(6, six))
            rest = max(s["t_rest_s"] for s in six if not s["missing"])
            continue
        first = rest + changeovers[k - 2] if k > 6 else starts[k]
        ends.append(full_end(k, first, first="yellow" if k <= 6 else "red"))
        rest = first + 15 * 45.0 + 28.0
    return ends


def why(end):
    return [(s["number"], s["unseen"]) for s in end["shots"] if s["missing"]]


class TestTheFlashWasRock14:
    def test_the_blanks_go_after_it(self):
        ends = sheet_1()
        assert timeline.tail_room(ends, FOURS) == [6]
        six = ends[5]
        assert why(six) == [(15, "tail"), (16, "tail")]
        rock = six["shots"][13]
        assert (rock["number"], rock["color"], rock["missing"]) == (14, "red", False)
        assert rock["t_release_s"] == 4628.62

    def test_everything_its_number_implies_follows_it(self):
        ends = sheet_1()
        timeline.tail_room(ends, FOURS)
        rock = ends[5]["shots"][13]
        assert rock["label"] == "6th end, skip's first rock"
        assert (rock["thrower_slot"], rock["rock_of_player"]) == (4, 1)
        assert rock["has_hammer"] is True    # red's rock: red holds the hammer
        # Charted as rock 16: corrections filed under that number still find it.
        assert rock["id"] == 16
        colours = [s["color"] for s in ends[5]["shots"]]
        assert all(a != b for a, b in zip(colours, colours[1:]))
        assert colours[-1] == "red"   # red still holds the hammer

    def test_the_house_it_settled_is_rock_14_s(self):
        ends = sheet_1()
        timeline.tail_room(ends, FOURS)
        assert ends[5]["scored_from_shot"] == 14

    def test_its_thinking_time_is_charged_from_rock_13(self):
        """Its clock starts when rock 13 stopped, which it could not while a
        blank stood between them."""
        ends = sheet_1()
        timeline.tail_room(ends, FOURS)
        six = ends[5]
        assert six["shots"][13]["thinking_time_s"] == 56.57   # 4629.59 - (4568.02 + 5)
        assert six["thinking_time"]["red"] == round(136.49 + 56.57, 2)
        assert six["thinking_time"]["yellow"] == 94.67
        assert (six["thinking_time"]["measured_shots"],
                six["thinking_time"]["unmeasured_shots"]) == (13, 3)

    def test_doing_it_twice_changes_nothing_more(self):
        ends = sheet_1()
        timeline.tail_room(ends, FOURS)
        once = copy.deepcopy(ends)
        assert timeline.tail_room(ends, FOURS) == []
        assert ends == once

    def test_the_other_ends_are_left_as_they_were(self):
        ends = sheet_1()
        before = copy.deepcopy(ends)
        timeline.tail_room(ends, FOURS)
        assert [e for i, e in enumerate(ends) if i != 5] == \
               [e for i, e in enumerate(before) if i != 5]


class TestWhenThePauseKeepsThem:
    def test_an_ordinary_changeover_has_no_room(self):
        """End 7 begun 38 s after the flash: nothing was thrown after it, so
        the pause is still the only place the two could have gone."""
        ends = sheet_1(changeovers=CHANGEOVERS[:5] + [38.3] + CHANGEOVERS[6:])
        assert timeline.tail_room(ends, FOURS) == []
        assert why(ends[5]) == [(14, "gap"), (15, "gap")]

    def test_a_pause_that_holds_the_pair_keeps_it(self):
        """A pause three intervals long holds two rocks: the filler's reading
        is as good as the tail's, and stays."""
        six = [list(r) for r in END_6]
        shift = 132.0 - (4639.92 - 4561.22)     # 13 -> 16 at 3x the 44 s median
        six[15] = [16, "red"] + [v + shift for v in six[15][2:6]] + [None]
        ends = sheet_1(end_6=[tuple(r) for r in six])
        assert timeline.tail_room(ends, FOURS) == []
        assert why(ends[5]) == [(14, "gap"), (15, "gap")]

    def test_rocks_already_at_the_tail_take_its_room_first(self):
        """One blank already after the last rock seen leaves the quiet room
        for one more, not for the pair."""
        # 1-12 seen, a gap pair, the flash as yellow 15, a tail blank: the
        # 12 -> 15 pause is 2.86x the 44 s median, short of holding the pair.
        rows = END_6[:12] + [(13, "yellow", None, None, None, None, None),
                             (14, "red", None, None, None, None, None),
                             (15, "yellow") + END_6[15][2:6] + (None,),
                             (16, "red", None, None, None, None, None)]
        # Quiet enough for two and a half rocks after the flash: room for the
        # pair, were the tail blank not already there.
        ends = sheet_1(changeovers=CHANGEOVERS[:5] + [38.3 + 2.5 * 44.0] + CHANGEOVERS[6:],
                       end_6=rows)
        ends[5]["shots"][-1]["unseen"] = "tail"
        assert timeline.tail_room(ends, FOURS) == []
        assert why(ends[5]) == [(13, "gap"), (14, "gap"), (16, "tail")]

    def test_the_game_s_last_end_has_nothing_to_measure_against(self):
        ends = sheet_1()[:6]
        assert timeline.tail_room(ends, FOURS) == []
        assert why(ends[5]) == [(14, "gap"), (15, "gap")]

    def test_a_next_end_whose_rock_1_was_missed_says_nothing(self):
        ends = sheet_1()
        ends[6]["shots"][0].update(missing=True, t_release_s=None)
        assert timeline.tail_room(ends, FOURS) == []

    def test_too_few_changeovers_to_say_what_is_ordinary(self):
        ends = sheet_1()[4:7]      # ends 5-7: two changeovers, one of them 172 s
        assert timeline.tail_room(ends, FOURS) == []


class TestFinishGame:
    def test_the_game_is_finished_with_the_blanks_moved(self):
        ends = sheet_1()
        segs = [EndSegment(number=e["number"], house=("top", "bottom")[e["number"] % 2],
                           start_s=e["shots"][0]["t_release_s"],
                           end_s=e["shots"][0]["t_release_s"] + 700.0) for e in ends]
        game = GameSegment(index=0, start_s=segs[0].start_s, end_s=segs[-1].end_s,
                           ends=segs, closed=True)
        for e in ends:
            e.update(house="top", start_s=0.0, end_s=0.0, hammer="red", score=None,
                     score_source=None, detected_score={"red": 0, "yellow": 0},
                     final_stones=[], shots_observed=16, shots_expected=16)
        got = analyze.finish_game(game, ends, None, FOURS)
        six = got["ends"][5]
        assert why(six) == [(15, "tail"), (16, "tail")]
        assert six["shots"][13]["t_release_s"] == 4628.62
