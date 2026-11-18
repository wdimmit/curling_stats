import pytest

from curling_score.game import segment

S = segment.Sample


def profile(spec, step=5.0, t0=0.0):
    """Build samples from (n_repeats, top_count, bottom_count) triples."""
    out, t = [], t0
    for n, top, bot in spec:
        for _ in range(n):
            out.append(S(t=t, top_stones=top, bottom_stones=bot,
                         top_playable=True, bottom_playable=True))
            t += step
    return out


class TestEndsAlternate:
    def test_splits_ends_where_the_active_house_switches(self):
        # Three ends: bottom, top, bottom. 180 samples * 5 s = 15 min each.
        samples = profile([(180, 0, 6), (180, 5, 0), (180, 0, 7)])
        games = segment.segment_games(samples)
        assert len(games) == 1
        assert [e.house for e in games[0].ends] == ["bottom", "top", "bottom"]

    def test_numbers_ends_from_one(self):
        samples = profile([(180, 0, 6), (180, 5, 0)])
        ends = segment.segment_games(samples)[0].ends
        assert [e.number for e in ends] == [1, 2]

    def test_end_times_cover_the_play(self):
        samples = profile([(180, 0, 6), (180, 5, 0)])
        ends = segment.segment_games(samples)[0].ends
        assert ends[0].start_s == pytest.approx(0.0, abs=10)
        assert ends[1].start_s == pytest.approx(900.0, abs=20)

    def test_brief_dropouts_do_not_split_an_end(self):
        # A player standing over the stones can hide them for a few samples.
        samples = profile([(80, 0, 6), (3, 0, 0), (97, 0, 6), (180, 5, 0)])
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "top"]


class TestAHouseClearedMidEnd:
    """10/01 Thursday Morning sheet 2, end 4: a takeout left the top house
    empty for 50 s, and one stray stone in the bottom panel in that time --
    which the smoothing turned into 25 s of "bottom" -- cut the end in two,
    9 and 7 rocks to the top house, and numbered every later end one high.
    Mens sheet 5 the same night did it three times in one game."""

    def _cleared(self, stray):
        return profile([(180, 0, 6), (93, 5, 0), (4, 0, 0), (1, 0, stray), (5, 0, 0),
                        (94, 3, 0), (180, 0, 7)])

    def test_one_stray_stone_in_the_other_panel_does_not_cut_it_in_two(self):
        ends = segment.segment_games(self._cleared(stray=1))[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "bottom"]
        assert [e.number for e in ends] == [1, 2, 3]

    def test_the_end_runs_across_the_cleared_house(self):
        top = segment.segment_games(self._cleared(stray=1))[0].ends[1]
        assert top.start_s == pytest.approx(900.0, abs=10)
        assert top.end_s == pytest.approx(900.0 + 5 * (93 + 10 + 94), abs=15)

    def test_with_no_stray_stone_it_was_already_one_end(self):
        ends = segment.segment_games(self._cleared(stray=0))[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "bottom"]

    def test_a_whole_end_is_never_joined_to_what_follows_it(self):
        """09/29 Supper sheets 3 and 4: the recording ends with the next draw's
        first rocks, to the house the last end went to, 100-225 s after it.
        That end ran 15 minutes -- a whole end, not the start of one -- so
        whatever follows it is not more of it."""
        whole = int(segment.WHOLE_END_S // 5) + 20
        samples = profile([(180, 0, 6), (whole, 5, 0), (20, 0, 4), (60, 4, 0)])
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "top"]

    def test_no_whole_end_is_that_short(self):
        """The shortest of 364 complete hosted ends ran 575 s; the four cut in
        two on 10/01 had run 250-465 s when their house was cleared."""
        assert segment.WHOLE_END_S == 540.0

    def test_a_tail_too_short_to_be_an_end_is_still_joined(self):
        """entTaSBFK3A end 2 under overhead-1: rock 12's takeout emptied the
        top house 485 s in, a player's red jacket over the bottom button read
        as a stone for one keyframe, and the end's last 4 rocks ran 150 s --
        under the floor, so they were dropped before they could be joined
        back on, and belonged to no end."""
        samples = profile([(180, 0, 6), (97, 2, 0), (7, 0, 0), (1, 0, 1), (7, 0, 0),
                           (30, 1, 0), (8, 0, 0), (180, 0, 7)])
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "bottom"]
        assert ends[1].end_s == pytest.approx(900.0 + 5 * (97 + 15 + 30), abs=15)

    def test_a_short_tail_after_a_whole_end_is_still_not_joined(self):
        whole = int(segment.WHOLE_END_S // 5) + 20
        samples = profile([(180, 0, 6), (whole, 5, 0), (20, 0, 4), (30, 4, 0), (8, 0, 0),
                           (180, 0, 7)])
        top = segment.segment_games(samples)[0].ends[1]
        assert top.end_s == pytest.approx(900.0 + 5 * (whole - 1), abs=15)

    def test_a_short_run_after_a_whole_end_is_not_joined_for_holding_stones(self):
        """AEqLTgM25Tc end 5 (1,010 s): as end 6 began in the other house, a
        rock waiting at the hack kept one stone in this one, ties named it,
        and 95 s of end 6 would have been joined to end 5 as if held."""
        whole = int(segment.WHOLE_END_S // 5) + 20
        samples = profile([(180, 0, 6), (whole, 5, 0), (4, 1, 2), (20, 3, 0), (8, 0, 0),
                           (180, 0, 7)])
        top = segment.segment_games(samples)[0].ends[1]
        assert top.end_s == pytest.approx(900.0 + 5 * (whole - 1), abs=15)

    def test_short_runs_joined_on_never_make_an_end_whole(self):
        """_OGoqF5W9-I under the overhead-1 candidate: practice stones before
        the game left 240 s of the bottom house and a flicker of short runs
        either side. Joined on, the flicker made that 540 s, a whole end, and
        the game's real first end -- the same house -- was refused and
        numbered 2. It joins the practice stretch, as it always did."""
        samples = profile([(50, 0, 2), (18, 2, 0), (20, 0, 2), (6, 2, 0), (20, 0, 1), (30, 2, 0),
                           (27, 0, 0), (180, 0, 6), (180, 5, 0)])
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "top"]
        assert ends[1].start_s == pytest.approx(5 * (50 + 18 + 20 + 6 + 20 + 30 + 27 + 180), abs=15)

    def test_a_doubles_end_scales_it_with_the_floor(self):
        """Ten rocks, not sixteen: 2.25 x 150 s, under the shortest of 111
        complete doubles ends (470 s)."""
        def ends_after(first_samples):
            samples = profile([(120, 0, 6), (first_samples, 5, 0), (6, 0, 0), (1, 0, 1),
                               (6, 0, 0), (40, 5, 0), (120, 0, 6)])
            return [e.house for e in segment.segment_games(samples, min_end_s=150.0)[0].ends]
        assert ends_after(60) == ["bottom", "top", "bottom"]          # 300 s: part of an end
        assert ends_after(80) == ["bottom", "top", "top", "bottom"]   # 400 s: a whole one


class TestAHouseThatKeptItsStones:
    """10/02 Friday Evening sheet 5, end 6 (flag f_1OuNeYzFXzs1xCacl): after
    rock 12 the skips changed ends, and one stood at the edge of the empty
    bottom house in red shoes, which the profile counted as three red stones
    -- as many as the top house held. A tie names the bottom house, so twice
    for 15-25 s the bottom was in play, and the end's first 12 rocks (605 s,
    past WHOLE_END_S) were cut from its last 4."""

    def _skip_at_the_far_end(self, top_meanwhile):
        return profile([(180, 0, 6), (121, 3, 0), (10, top_meanwhile, 3), (60, 3, 0),
                        (180, 0, 7)])

    def test_a_house_that_held_its_stones_throughout_is_one_end(self):
        ends = segment.segment_games(self._skip_at_the_far_end(3))[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "bottom"]

    def test_the_end_runs_to_its_last_rock(self):
        top = segment.segment_games(self._skip_at_the_far_end(3))[0].ends[1]
        assert top.start_s == pytest.approx(900.0, abs=10)
        assert top.end_s == pytest.approx(900.0 + 5 * (121 + 10 + 60), abs=15)

    def test_a_house_emptied_meanwhile_still_parts_a_whole_end_from_what_follows(self):
        """The 09/29 Supper case: the house was cleared after the game."""
        ends = segment.segment_games(self._skip_at_the_far_end(0))[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "top", "bottom"]


class TestAStonePassingThroughTheOtherHouse:
    """10/25 Sunday Skips sheet 1, end 1, under overhead-3: by 380 s every
    stone had been hit out of the bottom house, and at 402.5 s the next rock,
    sliding out of the hack, was counted in the top house -- one keyframe,
    which the smoothing spread over 12 s of "top". That cut the end's first
    200 s off, too short to be an end, and with no end before it to join they
    were dropped: the end began at 415 s with 10 of its 16 rocks, and the
    board's scores could not be placed. ds17b missed the passing stone and
    began it at 177.5 s. Keyframes 2.5 s apart, as on that recording."""

    def _emptied(self, passing=1, first=80, top_then=1):
        return profile([(12, 0, 0), (first, 0, 1), (14, 0, 0), (passing, top_then, 0), (6, 0, 0),
                        (200, 0, 2), (360, 3, 0), (360, 0, 3)], step=2.5)

    def test_the_end_keeps_its_first_rocks(self):
        ends = segment.segment_games(self._emptied())[0].ends
        assert [e.house for e in ends] == ["bottom", "top", "bottom"]
        assert ends[0].start_s == pytest.approx(30.0, abs=5)

    def test_two_keyframes_of_it_are_still_passing(self):
        ends = segment.segment_games(self._emptied(passing=2))[0].ends
        assert ends[0].start_s == pytest.approx(30.0, abs=5)

    def test_a_stone_that_stays_is_not_passing(self):
        """A stone seen for longer is the other house holding one, which the
        rules before this already judged; it is left to them."""
        ends = segment.segment_games(self._emptied(passing=3))[0].ends
        assert ends[0].start_s > 250.0

    def test_later_in_the_game_too(self):
        """An end after the first has an end before it, in the other house,
        and the cut-off rocks could not join that one either."""
        samples = profile([(360, 3, 0), (80, 0, 1), (14, 0, 0), (1, 1, 0), (6, 0, 0),
                           (200, 0, 2), (360, 3, 0)], step=2.5)
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["top", "bottom", "top"]
        assert ends[1].start_s == pytest.approx(900.0, abs=5)

    def test_the_next_end_s_first_rock_still_finishes_the_end_before(self):
        """Between ends the first rock of the next one slides through the
        house just cleared -- the same house, not the other one. Untouched:
        it finishes the end before it, as it always did."""
        samples = profile([(360, 0, 3), (14, 0, 0), (1, 0, 1), (14, 0, 0), (360, 3, 0)], step=2.5)
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "top"]
        assert ends[0].end_s >= 2.5 * (360 + 14)

    def test_specks_on_an_empty_sheet_are_not_play(self):
        """hOKZoeJNTpM, 9,510-9,750 s, long after its last game: four
        single-keyframe specks in the bottom house and one in the top. Taking
        the top one out joined the bottom ones into 240 s of "bottom" -- an end,
        and a third game. Only a house holding stones either side is in play."""
        samples = profile([(360, 0, 3), (360, 3, 0), (100, 0, 0), (1, 0, 1), (15, 0, 0), (1, 0, 1),
                           (8, 0, 0), (1, 0, 1), (7, 0, 0), (1, 1, 0), (10, 0, 0), (1, 0, 1),
                           (100, 0, 0)])
        assert len(segment.segment_games(samples)) == 1

    def test_a_whole_end_is_not_joined_across_a_passing_stone(self):
        """The 09/29 Supper case: what follows a whole end is the next draw."""
        whole = int(segment.WHOLE_END_S // 2.5) + 20
        samples = profile([(whole, 0, 3), (14, 0, 0), (1, 1, 0), (6, 0, 0), (200, 0, 2)], step=2.5)
        ends = segment.segment_games(samples)[0].ends
        assert [e.house for e in ends] == ["bottom", "bottom"]


def _fixture(video_id):
    import json
    from pathlib import Path
    doc = json.loads((Path(__file__).parent / "fixtures" / "profiles"
                      / f"{video_id}.json").read_text())
    return [S(t=t, top_stones=top, bottom_stones=bot, top_playable=bool(tp),
              bottom_playable=bool(bp)) for t, top, bot, tp, bp in doc["samples"]]


class TestFridayEveningSheet5:
    """The archived VOD's own profile (tests/fixtures/profiles)."""

    def test_its_six_ends_alternate(self):
        ends = segment.segment_games(_fixture("uKWnmVG9mA8"))[0].ends
        houses = [e.house for e in ends]
        assert len(ends) == 6
        assert all(a != b for a, b in zip(houses, houses[1:])), houses

    def test_end_6_runs_across_the_skip_at_the_far_end(self):
        end6 = segment.segment_games(_fixture("uKWnmVG9mA8"))[0].ends[5]
        # The start moves a keyframe with the hash seed (`_smooth`'s tie-break).
        assert (end6.house, end6.end_s) == ("top", 7015.0)
        assert end6.start_s == pytest.approx(5935.0, abs=5)


class TestSundaySkipsSheet1:
    """The recording's own profile under overhead-3 (tests/fixtures/profiles):
    the stone passing through the top house at 402.5 s, mid end 1."""

    def test_end_1_begins_with_the_game(self):
        ends = segment.segment_games(_fixture("1MK77SP66GE"))[0].ends
        # 177.5 or 180.0 with the hash seed (`_smooth`'s tie-break), as ds17b's.
        assert (ends[0].house, ends[0].end_s) == ("bottom", 737.5)
        assert ends[0].start_s == pytest.approx(178.75, abs=1.25)

    def test_its_seven_ends_alternate(self):
        ends = segment.segment_games(_fixture("1MK77SP66GE"))[0].ends
        houses = [e.house for e in ends]
        assert len(ends) == 7
        assert all(a != b for a, b in zip(houses, houses[1:])), houses


class TestThursdayMorningSheet2:
    """The live recording's own profile (tests/fixtures/profiles)."""

    def _samples(self):
        return _fixture("q_hBbdc3A_M")

    def test_its_eight_ends_alternate(self):
        ends = segment.segment_games(self._samples())[0].ends
        houses = [e.house for e in ends]
        assert all(a != b for a, b in zip(houses, houses[1:])), houses

    def test_end_4_runs_across_the_house_its_takeout_cleared(self):
        end4 = segment.segment_games(self._samples())[0].ends[3]
        assert (end4.house, end4.start_s, end4.end_s) == ("top", 3035.0, 4020.0)


class TestGames:
    def test_a_long_idle_gap_separates_two_games(self):
        samples = profile(
            [(180, 0, 6), (180, 5, 0),      # game 1
             (200, 0, 0),                    # ~17 min changeover
             (180, 0, 4), (180, 3, 0)]       # game 2
        )
        games = segment.segment_games(samples)
        assert len(games) == 2
        assert [len(g.ends) for g in games] == [2, 2]

    def test_games_are_numbered_and_ordered(self):
        samples = profile([(180, 0, 6), (200, 0, 0), (180, 0, 4)])
        games = segment.segment_games(samples)
        assert [g.index for g in games] == [0, 1]
        assert games[0].start_s < games[1].start_s

    def test_a_short_gap_between_ends_is_not_a_new_game(self):
        samples = profile([(180, 0, 6), (12, 0, 0), (180, 5, 0)])
        assert len(segment.segment_games(samples)) == 1

    def test_ignores_stretches_where_the_lights_are_out(self):
        samples = profile([(180, 0, 6)])
        samples += [
            S(t=900 + 5 * i, top_stones=0, bottom_stones=0,
              top_playable=False, bottom_playable=False)
            for i in range(200)
        ]
        samples += profile([(180, 4, 0)], t0=1900.0)
        games = segment.segment_games(samples)
        assert len(games) == 2

    def test_no_activity_yields_no_games(self):
        assert segment.segment_games(profile([(100, 0, 0)])) == []


class TestOnTheReferenceVod:
    @pytest.mark.slow
    def test_recovers_two_games_of_alternating_ends(self, primary_video):
        import itertools

        from curling_score.game import profile
        from curling_score.geometry import layout
        from curling_score.ingest import frames as F

        sweep = list(F.keyframe_sweep(primary_video))
        assert len(sweep) > 2000

        calib_frames = [img for _, img in itertools.islice(sweep, 0, None, 90)][:24]
        panels = layout.detect_panels(calib_frames)
        setups = profile.calibrate_panels(calib_frames, panels)

        # Counted by the default model, as a run counts them; the colour
        # thresholds this was first measured with are no longer used.
        from curling_score import analyze, weights

        detector = analyze._overhead_detector(weights.default_path(), 448, None)
        samples = profile.build_profile(primary_video, setups, sweep=sweep,
                                        detector=detector)
        games = segment.segment_games(samples)

        # Measured during planning: an ~17 min changeover at 1.80-2.09 h splits
        # the stream into two games.
        assert len(games) == 2
        for g in games:
            assert 5 <= len(g.ends) <= 10
            houses = [e.house for e in g.ends]
            assert all(a != b for a, b in zip(houses, houses[1:])), houses
        assert games[0].end_s < games[1].start_s


class TestTooShortToBeAnEnd:
    """Sixteen deliveries cannot fit into a couple of minutes.

    Game 1's last segment was 120 s of the players pushing the rocks back after
    the game had finished. It was analysed as an end and given a score, putting
    a point on the board that was never played for.
    """

    def test_the_floor_follows_from_the_rules(self):
        from curling_score.geometry import constants as C

        assert segment.MIN_END_S == (
            C.STONES_PER_END * segment.MIN_DELIVERY_GAP_S
        )

    def test_a_two_minute_run_is_not_an_end(self):
        # Two full-length ends, then a short burst of clearing activity.
        samples = profile([(180, 3, 0), (2, 0, 0), (180, 0, 3), (2, 0, 0),
                           (24, 3, 0)])
        games = segment.segment_games(samples)
        spans = [e.end_s - e.start_s for g in games for e in g.ends]
        assert spans, "the two real ends must survive"
        assert all(sp >= segment.MIN_END_S for sp in spans), spans

    def test_full_length_ends_still_segment(self):
        samples = profile([(180, 3, 0), (2, 0, 0), (180, 0, 3)])
        games = segment.segment_games(samples)
        assert sum(len(g.ends) for g in games) == 2


class TestTheFloorIsAParameter:
    def test_a_shorter_floor_keeps_a_shorter_end(self):
        # 200 s of play: too short for a sixteen-rock end, long enough for ten.
        samples = profile([(40, 3, 0), (2, 0, 0), (180, 0, 3)])
        four = segment.segment_games(samples)
        two = segment.segment_games(samples, min_end_s=10 * segment.MIN_DELIVERY_GAP_S)
        assert [e.house for g in four for e in g.ends] == ["bottom"]
        assert [e.house for g in two for e in g.ends] == ["top", "bottom"]


class TestAStrayStoneInAChangeover:
    """11/03 Tuesday Super League sheet 4: four minutes into the 7 pm to 9 pm
    changeover, a broom head held into the corner of the empty top house read
    as a stone in two keyframes, 130 s and 115 s of empty sheet either side.
    It joined the 7 pm game's last end, and the two games came out as one."""

    def _night(self, stray=2, before=31, after=28, house=(1, 0)):
        # 155 s and 140 s of empty keyframes: 130 s and 115 s once the
        # smoothing has spread the stones either side, as on 11/03.
        return profile([(180, 0, 6), (180, 5, 0),          # the 7 pm game's last two ends
                        (before, 0, 0), (stray, *house), (after, 0, 0),
                        (180, 0, 4), (180, 3, 0)])         # the 9 pm game's first two

    def test_it_does_not_hold_the_game_open(self):
        games = segment.segment_games(self._night())
        assert [len(g.ends) for g in games] == [2, 2]
        # The last end finishes with its stones, not at the stray: within the
        # smoothing's couple of keyframes of 1800 s.
        assert games[0].ends[-1].end_s <= 1800.0 + 10.0

    def test_in_either_house(self):
        assert len(segment.segment_games(self._night(house=(0, 1)))) == 2

    def test_three_keyframes_are_a_stone_held_there(self):
        assert len(segment.segment_games(self._night(stray=3))) == 1

    @staticmethod
    def _mop(blips):
        """11/17 on the same sheet, as the kept recording counted it: the 7 pm
        game's last rock gone at 7165 s, the ice crew's dust mop read as a
        stone at the top hog line at 7350 and in the bottom house at 7365 and
        7400, the 9 pm game's first delivery at 7580."""
        return profile([(180, 0, 6), (180, 5, 0), (35, 0, 0), *blips, (35, 0, 0),
                        (180, 0, 4), (180, 3, 0)])

    MOP = [(1, 1, 0), (2, 0, 0), (1, 0, 1), (6, 0, 0), (1, 0, 1)]

    def test_strays_close_together_in_either_house_are_one_stray(self):
        games = segment.segment_games(self._mop(self.MOP))
        assert [len(g.ends) for g in games] == [2, 2]
        assert games[0].ends[-1].end_s <= 1800.0 + 10.0

    def test_without_the_cluster_they_held_the_game_open(self, monkeypatch):
        monkeypatch.setattr(segment, "STRAY_CLUSTER_KEYFRAMES", 1)
        assert len(segment.segment_games(self._mop(self.MOP))) == 1

    def test_more_keyframes_than_a_stray_in_all_are_something_there(self):
        blips = self.MOP + [(6, 0, 0), (1, 1, 0)]
        assert len(segment.segment_games(self._mop(blips))) == 1

    def test_a_stone_held_among_them_keeps_them_all(self):
        blips = [(1, 1, 0), (2, 0, 0), (3, 0, 1)]
        assert len(segment.segment_games(self._mop(blips))) == 1

    def test_a_cluster_streamed_live_posts_the_same_ends(self):
        samples = self._mop(self.MOP)
        whole = [[(e.house, e.start_s, e.end_s) for e in g.ends]
                 for g in segment.segment_games(samples)]
        for n in range(1, len(samples) + 1, 3):
            for g in segment.settled_ends(samples[:n]):
                for e in g.ends:
                    assert (e.house, e.start_s, e.end_s) in whole[g.index]

    def test_not_with_under_a_minute_of_empty_sheet_on_one_side(self):
        # 200 s before it and 50 s after: as long as a changeover in all, but
        # the stone is not alone.
        assert len(segment.segment_games(self._night(before=40, after=10))) == 1

    def test_inside_a_game_it_still_finishes_the_end_it_follows(self):
        """Under GAME_GAP_S in all, nothing moves: a delivery thrown through an
        emptied house is still in its end's window."""
        samples = profile([(180, 0, 6), (180, 5, 0), (13, 0, 0), (1, 1, 0), (13, 0, 0),
                           (180, 0, 4)])
        (game,) = segment.segment_games(samples)
        assert [e.house for e in game.ends] == ["bottom", "top", "bottom"]
        assert game.ends[1].end_s == samples[180 + 180 + 13 + 2].t

    def test_a_stream_being_recorded_posts_the_same_ends(self):
        """Every end settled at every point of the recording is the end the
        whole night gives (`settled_ends`)."""
        samples = self._night()
        whole = [[(e.house, e.start_s, e.end_s) for e in g.ends]
                 for g in segment.segment_games(samples)]
        for n in range(1, len(samples) + 1, 3):
            for g in segment.settled_ends(samples[:n]):
                for e in g.ends:
                    assert (e.house, e.start_s, e.end_s) in whole[g.index]
