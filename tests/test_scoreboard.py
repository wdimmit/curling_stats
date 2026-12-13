import cv2
import numpy as np
import pytest

from curling_score.game import scoreboard as SB


class TestCumulative:
    def test_the_rightmost_card_gives_the_running_total(self):
        board = SB.CardBoard(
            yellow=(SB.Card(1, 1, 0.5), SB.Card(3, 3, 0.5)),
            red=(SB.Card(2, 2, 0.5),),
        )
        assert SB.cumulative(board) == {"yellow": 3, "red": 2}

    def test_an_empty_board_is_nil_all(self):
        assert SB.cumulative(SB.CardBoard((), ())) == {"yellow": 0, "red": 0}


class TestFindBoard:
    def test_locates_the_board_from_the_team_colour_markers(self, known_frame):
        geom = SB.find_board(known_frame("board_sheet2_t3600.png"))
        assert geom is not None
        # Measured on the reference VOD.
        assert geom.anchor_x == pytest.approx(1376, abs=6)
        assert geom.yellow_y == pytest.approx(175, abs=6)
        assert geom.dy == pytest.approx(57, abs=6)

    def test_lays_out_fourteen_evenly_spaced_slots(self, known_frame):
        geom = SB.find_board(known_frame("board_sheet2_t3600.png"))
        assert len(geom.slot_x) == SB.SLOTS
        gaps = np.diff(geom.slot_x)
        assert np.allclose(gaps, gaps[0], atol=0.5)
        # Slot 1 sits under the printed "1"; slot 14 under the printed "14".
        assert geom.slot_x[0] == pytest.approx(1418, abs=6)
        assert geom.slot_x[13] == pytest.approx(1685, abs=10)

    def test_returns_none_when_there_is_no_board(self):
        blank = np.full((1080, 1920, 3), 200, np.uint8)
        assert SB.find_board(blank) is None


def _wall_with_boards(home_x=1381, neighbour=True, neighbour_r=12):
    """A wall with sheet 3's board as tonight's re-aimed camera frames it:
    yellow over red markers 52 px apart, three printed rules, and -- at the
    right edge of the frame -- the next sheet's markers, a shade larger, with
    the rest of that board out of shot (VTld/4l60 sheet 3, 2026-09-29)."""
    img = np.full((1080, 1920, 3), 200, np.uint8)
    ay, dy = 117, 52
    ry = ay + dy
    x0, x1 = int(home_x - 0.6 * dy), int(home_x + 5.6 * dy)
    cv2.rectangle(img, (x0, int(ay - 0.7 * dy)), (x1, int(ry + 0.7 * dy)), (150, 150, 150), -1)
    for y in (ay - 8, ay + 33, ry + 12):            # under the banner, under 1-14, the bottom
        cv2.rectangle(img, (x0, y - 1), (x1, y + 1), (20, 20, 20), -1)
    cv2.circle(img, (home_x, ay), 11, (40, 200, 230), -1)    # yellow
    cv2.circle(img, (home_x, ry), 11, (40, 40, 200), -1)     # red
    if neighbour:
        nx = 1920 - 25
        cv2.circle(img, (nx, ay + 3), neighbour_r, (40, 200, 230), -1)
        cv2.circle(img, (nx, ry + 3), neighbour_r, (40, 40, 200), -1)
    return img


class TestANeighbouringBoardAtTheEdgeOfTheFrame:
    """Since the 2026 re-aim, sheets 3 and 4's camera also shows the next
    sheet's board markers at the right edge. When those read a few pixels
    larger than the home board's, they were picked, the card slots landed off
    the frame, and the board read as nothing -- on every blank board of the
    changeover that decides a board split."""

    def test_the_board_that_fits_in_the_frame_is_the_one_found(self):
        geom = SB.find_board(_wall_with_boards())
        assert geom is not None
        assert geom.anchor_x == pytest.approx(1381, abs=2)
        assert geom.slot_x[-1] < 1920

    def test_markers_alone_at_the_edge_are_still_no_board(self):
        img = _wall_with_boards(home_x=1381)
        img[:, :1700] = 200                             # only the neighbour's markers left
        assert SB.find_board(img) is None


def _wall_with_half_discs(card_on=None, card_w=10, x=1415, card=(245, 245, 245)):
    """A board with the club's markers as they are: half discs, yellow's flat
    side up and red's down (11/17 sheet 4: 31 px wide, 48 px apart), and the
    three printed rules -- and a card hung over the middle of one of them, as
    the end-1 card hung on the red marker through the 7 pm game (or, in
    another colour than a card's, something else in front of it)."""
    img = np.full((1080, 1920, 3), 200, np.uint8)
    r = 15
    y_flat, r_flat = 120, 190            # yellow's flat top, red's flat bottom
    x0, x1 = x - 40, x + 290
    cv2.rectangle(img, (x0, 60), (x1, 215), (150, 150, 150), -1)
    for y in (112, 160, 205):            # under the banner, under 1-14, the bottom
        cv2.rectangle(img, (x0, y - 1), (x1, y + 1), (20, 20, 20), -1)
    cv2.ellipse(img, (x, y_flat), (r, r), 0, 0, 180, (40, 200, 230), -1)     # yellow
    cv2.ellipse(img, (x, r_flat), (r, r), 0, 180, 360, (40, 40, 200), -1)    # red
    if card_on is not None:
        flat = {"yellow": y_flat, "red": r_flat}[card_on]
        top, bottom = (flat - 1, flat + r + 3) if card_on == "yellow" else (flat - r - 3, flat + 1)
        cv2.rectangle(img, (x - card_w // 2, top), (x + card_w // 2, bottom), card, -1)
    return img


class TestACardOverAMarker:
    """A card hung over a team marker cut it into two pieces, each too small to
    be a marker, and no board was found for the whole 7 pm game on 11/17 sheet
    4: neither its scores nor the clear that ends it, so the 9 pm game was run
    onto it. The marker is put back together from its pieces -- its width and
    flat side are untouched -- where the board would otherwise be lost."""

    @pytest.mark.parametrize("card_on", ["red", "yellow"])
    def test_the_board_is_found_where_it_is_without_the_card(self, card_on):
        whole = SB.find_board(_wall_with_half_discs())
        cut = SB.find_board(_wall_with_half_discs(card_on=card_on))
        assert whole is not None and cut is not None
        assert cut.anchor_x == pytest.approx(whole.anchor_x, abs=1.0)
        assert cut.dy == pytest.approx(whole.dy, abs=1.0)
        assert np.allclose(cut.slot_x, whole.slot_x, atol=4.0)
        assert (cut.top_line_y, cut.mid_line_y, cut.bottom_line_y) == \
            (whole.top_line_y, whole.mid_line_y, whole.bottom_line_y)

    def test_two_red_pieces_with_no_board_around_them_are_no_board(self):
        img = np.full((1080, 1920, 3), 200, np.uint8)
        cv2.ellipse(img, (900, 120), (15, 15), 0, 0, 180, (40, 200, 230), -1)
        cv2.ellipse(img, (900, 190), (15, 15), 0, 180, 360, (40, 40, 200), -1)
        cv2.rectangle(img, (895, 170), (905, 191), (245, 245, 245), -1)
        assert SB.find_board(img) is None

    def test_pieces_far_apart_are_two_things_not_one_marker(self):
        mask = np.zeros((300, 400), np.uint8)
        cv2.rectangle(mask, (100, 100), (109, 109), 255, -1)
        cv2.rectangle(mask, (200, 100), (209, 109), 255, -1)
        hsv = np.full((300, 400, 3), (0, 0, 245), np.uint8)
        assert SB._cut_markers(mask, hsv, "bottom") == []

    def test_a_marker_cut_by_something_dark_is_not_put_back(self):
        """11/16 sheet 3: a person in front of the board showed half the red
        marker beside another patch of red, and a board was laid out on the
        two at the wrong scale. Only a card's white puts a marker back."""
        img = _wall_with_half_discs(card_on="red", card=(30, 30, 40))
        assert SB.find_board(img) is None

    @staticmethod
    def _wide_strips():
        """No red marker; two thin red strips either side of a card's white,
        on one flat edge, spanning 51 px under a 31 px yellow marker."""
        img = _wall_with_half_discs()
        cv2.rectangle(img, (1395, 170), (1435, 191), (150, 150, 150), -1)
        cv2.rectangle(img, (1390, 186), (1409, 190), (40, 40, 200), -1)
        cv2.rectangle(img, (1421, 186), (1440, 190), (40, 40, 200), -1)
        cv2.rectangle(img, (1410, 175), (1420, 191), (245, 245, 245), -1)
        return img

    def test_a_marker_put_back_far_larger_than_its_partner_is_no_pair(self):
        assert SB.find_board(self._wide_strips()) is None

    def test_without_the_size_test_they_would_have_made_a_board(self, monkeypatch):
        monkeypatch.setattr(SB, "_MAX_PAIR_AREA_RATIO", 100.0)
        assert SB.find_board(self._wide_strips()) is not None


class TestTemplates:
    """The printed 1-14 row is the exemplar set for the card digits: same
    font, same scale, same lighting, same frame. Nothing is shipped or
    trained, so these have to come out of the image itself."""

    def test_it_yields_one_normalised_glyph_per_slot(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        geom = SB.find_board(img)
        t = SB.templates(img, geom)
        assert sorted(t) == list(range(1, 15))
        for g in t.values():
            assert g.shape == SB.GLYPH_SHAPE
            assert abs(float(g.mean())) < 1e-5
            assert abs(float(g.std()) - 1.0) < 1e-5

    def test_the_printed_row_sits_below_the_cards(self, known_frame):
        """Cards hang above the printed numbers in the same band. Reading the
        card band as the template source would match cards against cards."""
        img = known_frame("board_sheet2_t11000.png")
        geom = SB.find_board(img)
        assert geom.printed_row[0] >= geom.yellow_row[1]
        assert geom.printed_row[1] <= geom.mid_line_y


class TestReadDigit:
    """Read a card glyph with the trained classifier (`digits.ConvModel`,
    shipped in Task 6F). The second return value is now the winning class
    probability, not a correlation margin -- on the one known occluded card
    it still lands right at the reject edge, which is what makes it usable
    as a reject gate at `MIN_CONFIDENCE`."""

    def _cards(self, img):
        geom = SB.find_board(img)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return geom, gray, SB.read_slots(img, geom)

    def test_it_reads_the_end_number_off_each_yellow_card(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        geom, gray, reading = self._cards(img)
        got = {}
        for slot in sorted(reading.yellow):
            glyph = SB._card_glyph(gray, geom, "yellow", slot)
            got[slot] = SB.read_digit(glyph)[0]
        # Yellow reached 1 after end 1 and 3 after end 3.
        assert got == {1: 1, 3: 3}

    def test_a_card_under_a_hand_is_never_read_as_the_wrong_end(self, known_frame):
        """Slot 4 of this frame is behind a spectator's hand. A crude fixed-crop
        matcher with no median stacking or ink centring called it a 9. This
        implementation segments the tile and centres on the ink, and may
        legitimately read the card correctly as 4 -- or it may refuse it as
        None if the occlusion still confuses the model. Either is safe;
        calling it anything else (e.g. the old 9) is the one outcome that
        cannot be allowed."""
        img = known_frame("board_sheet2_t11700_person.png")
        geom, gray, _reading = self._cards(img)
        glyph = SB._card_glyph(gray, geom, "yellow", 4)
        digit, conf = SB.read_digit(glyph)
        assert digit in (None, 4), f"occluded card misread as {digit} (confidence {conf:.5f})"

    def test_an_out_of_frame_slot_has_no_glyph(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        geom = SB.find_board(img)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        far = SB.BoardGeometry(
            anchor_x=geom.anchor_x, yellow_y=geom.yellow_y, red_y=geom.red_y,
            dy=geom.dy, top_line_y=geom.top_line_y, mid_line_y=geom.mid_line_y,
            bottom_line_y=geom.bottom_line_y,
            slot_x=[x + 10_000 for x in geom.slot_x],
        )
        assert SB._card_glyph(gray, far, "yellow", 1) is None


class TestReadSlots:
    """Ground truth read by eye from the reference VOD."""

    CASES = {
        "board_sheet2_t0900.png": ({1}, set()),
        "board_sheet2_t3600.png": ({1, 2}, {1}),
        "board_sheet2_t7200.png": (set(), set()),
        "board_sheet2_t11000.png": ({1, 3}, {2}),
    }

    @pytest.mark.parametrize("name", sorted(CASES))
    def test_reads_the_hung_cards(self, name, known_frame):
        img = known_frame(name)
        geom = SB.find_board(img)
        assert geom is not None, f"{name}: board not found"
        got = SB.read_slots(img, geom)
        want_y, want_r = self.CASES[name]
        assert (got.yellow, got.red) == (want_y, want_r)

    def test_reads_the_running_score_at_each_point_in_the_game(self, known_frame):
        order = ["board_sheet2_t0900.png", "board_sheet2_t3600.png",
                 "board_sheet2_t11000.png"]
        got = []
        for name in order:
            img = known_frame(name)
            got.append(SB.cumulative(SB.read_slots(img, SB.find_board(img))))
        assert got == [
            {"yellow": 1, "red": 0},
            {"yellow": 2, "red": 1},
            {"yellow": 3, "red": 2},
        ]


class TestObstruction:
    """People walk in front of the board constantly."""

    def test_an_intact_board_reads_as_unobstructed(self, known_frame):
        img = known_frame("board_sheet2_t3600.png")
        assert SB.is_readable(img, SB.find_board(img)) is True

    def test_a_board_with_someone_in_front_of_it_is_rejected(self, known_frame):
        img = known_frame("board_sheet2_t3600.png").copy()
        geom = SB.find_board(img)
        # Paint a dark figure across the middle of the printed 1-14 row.
        x = int(geom.slot_x[5])
        img[int(geom.top_line_y) : int(geom.bottom_line_y), x : x + 70] = 30
        assert SB.is_readable(img, geom) is False

    # Committed sample frames, so this runs from a fresh clone. The harvest's
    # full-resolution PNGs are deliberately not in the repo -- an earlier
    # version of this test read one of those and passed only on the machine
    # that had harvested it.
    CROWD = "datasets/board-cards-train/samples/s_iPqkT02q8_board_t06300.jpg"
    CLEAR = "datasets/board-cards-train/samples/s_iPqkT02q8_board_t01200.jpg"

    def test_a_crowd_in_front_of_the_lower_board_is_not_nine_red_cards(self):
        """The printed 1-14 row sits ABOVE the red card band, so someone
        standing in front of only the board's lower half leaves that row
        completely clear -- the printed-row check alone has nothing to
        object to.

        On this frame the brightness thresholds `read_slots` used until
        2026-09-30 reported red cards at slots [2, 4, 5, 6, 7, 9, 10, 11, 12]
        -- a cumulative score of 12 -- where three or four people's clothing
        crosses the red row. The slot model reads the board as it is: red "3"
        and "5" at slots 4 and 5, yellow "1", "2" and "4" at 3, 5 and 8, and
        nothing where the crowd is. `is_readable` still refuses the frame, a
        second guard against a row with people across it.
        """
        img = cv2.imread(self.CROWD)
        assert img is not None, "fixture frame missing"
        geom = SB.find_board(img)
        assert geom is not None

        got = SB.read_slots(img, geom)
        assert sorted(got.red) == [4, 5]
        assert sorted(got.yellow) == [3, 5, 8]

        assert SB.is_readable(img, geom) is False

    def test_the_same_board_unobstructed_is_still_readable(self):
        """The guard has to reject a crowd, not a sheet. This is the same
        board and camera earlier in the same video, with one genuine card
        on it -- if this were refused too, the check would be rejecting
        sheet 4 rather than the people standing in front of it.
        """
        img = cv2.imread(self.CLEAR)
        assert img is not None, "fixture frame missing"
        geom = SB.find_board(img)
        assert geom is not None
        assert SB.is_readable(img, geom) is True
        assert sorted(SB.read_slots(img, geom).yellow) == [3]


class TestReadCards:
    def test_it_reads_every_card_with_its_end_and_confidence(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        board = SB.read_cards(img, SB.find_board(img))
        assert [(c.slot, c.end) for c in board.yellow] == [(1, 1), (3, 3)]
        assert [(c.slot, c.end) for c in board.red] == [(2, 2)]
        assert all(c.confidence > 0 for c in board.yellow)

    def test_cumulative_is_the_highest_slot_per_team(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        board = SB.read_cards(img, SB.find_board(img))
        assert SB.cumulative(board) == {"yellow": 3, "red": 2}

    def test_an_empty_board_is_blank(self, known_frame):
        img = known_frame("board_sheet2_t7200.png")   # between games
        board = SB.read_cards(img, SB.find_board(img))
        assert board.is_blank()
        assert SB.cumulative(board) == {"yellow": 0, "red": 0}

    def test_a_card_read_under_the_bar_keeps_its_best_guess(self, known_frame, monkeypatch):
        """The guess is what lets a later read's doubtful card be confirmed by
        an earlier confident one (`read_game_board`)."""
        from curling_score.game import digits as D

        class Unsure:
            def predict(self, glyph):
                return 3, 0.99

        monkeypatch.setattr(D, "load_default_model", lambda: Unsure())
        img = known_frame("board_sheet2_t11000.png")
        board = SB.read_cards(img, SB.find_board(img))
        assert board.yellow
        assert all(c.end is None and c.guess == 3 for c in board.yellow)

    def test_a_confident_card_guesses_what_it_reads(self, known_frame):
        img = known_frame("board_sheet2_t11000.png")
        board = SB.read_cards(img, SB.find_board(img))
        assert all(c.guess == c.end for _, c in board.all_cards())

    def test_highest_end_ignores_cards_whose_digit_was_refused(self, known_frame):
        """An unread digit cannot extend how far the board is known to go."""
        board = SB.CardBoard(
            yellow=(SB.Card(1, 1, 0.3), SB.Card(4, None, 0.01)), red=(),
        )
        assert board.highest_end() == 1


class TestPerEndFromCards:
    """A card's slot is the cumulative total and its digit is the end that
    produced it, so one board state is a whole game -- except for ends after
    the last card, which may be blank or may simply not be posted yet."""

    def board(self, yellow=(), red=()):
        return SB.CardBoard(
            yellow=tuple(SB.Card(s, e, 0.5) for s, e in yellow),
            red=tuple(SB.Card(s, e, 0.5) for s, e in red),
        )

    def test_one_board_state_gives_every_end(self):
        # The reference frame: Y+1 in end 1, R+2 in end 2, Y+2 in end 3.
        got = SB.per_end_from_cards(
            self.board(yellow=[(1, 1), (3, 3)], red=[(2, 2)]), n_ends=3)
        assert got.per_end == {
            1: {"red": 0, "yellow": 1},
            2: {"red": 2, "yellow": 0},
            3: {"red": 0, "yellow": 2},
        }
        assert got.unread_ends == ()
        assert got.final == {"red": 2, "yellow": 3}

    def test_an_interior_end_with_no_card_was_blank(self):
        """A later end is posted, so end 2 was genuinely passed over. This is
        read, not inferred, and it is the common case."""
        got = SB.per_end_from_cards(
            self.board(yellow=[(1, 1), (2, 3)]), n_ends=3)
        assert got.per_end[2] == {"red": 0, "yellow": 0}
        assert got.unread_ends == ()

    def test_ends_after_the_last_card_are_unread_not_blank(self):
        """Nothing distinguishes 'blank' from 'not posted yet' up here, so it
        is reported as unknown rather than guessed at zero."""
        got = SB.per_end_from_cards(self.board(yellow=[(1, 1)]), n_ends=4)
        assert got.unread_ends == (2, 3, 4)
        assert 2 not in got.per_end

    def test_the_final_is_unknown_while_any_end_is_unread(self):
        got = SB.per_end_from_cards(self.board(yellow=[(1, 1)]), n_ends=4)
        assert got.final is None

    def test_a_board_beyond_the_detected_end_count_is_still_honoured(self):
        """n_ends is a stopping hint. The board is the score, so a card past
        the detected end count is read, not discarded."""
        got = SB.per_end_from_cards(
            self.board(yellow=[(1, 1)], red=[(2, 5)]), n_ends=2)
        assert got.per_end[5] == {"red": 2, "yellow": 0}
        assert got.unread_ends == ()

    def test_rejects_an_unread_digit(self):
        with pytest.raises(SB.ScoreboardError, match="could not be read"):
            SB.per_end_from_cards(self.board(yellow=[(1, None)]), n_ends=1)

    def test_rejects_both_teams_scoring_in_one_end(self):
        with pytest.raises(SB.ScoreboardError, match="both teams"):
            SB.per_end_from_cards(
                self.board(yellow=[(1, 2)], red=[(1, 2)]), n_ends=2)

    def test_rejects_a_team_whose_total_goes_backwards(self):
        with pytest.raises(SB.ScoreboardError, match="backwards"):
            SB.per_end_from_cards(
                self.board(yellow=[(3, 1), (2, 2)]), n_ends=2)

    def test_rejects_a_step_no_team_could_have_scored(self):
        """Eight rocks a side, so nine in one end is physically impossible.

        The cheapest defence there is against a phantom card at a high slot,
        which the slot-must-increase check lets straight through.
        """
        with pytest.raises(SB.ScoreboardError, match="cannot score"):
            SB.per_end_from_cards(self.board(yellow=[(9, 1)]), n_ends=1)

    def test_rejects_a_step_no_team_could_have_scored_mid_board(self):
        with pytest.raises(SB.ScoreboardError, match="cannot score"):
            SB.per_end_from_cards(
                self.board(yellow=[(2, 1), (11, 2)]), n_ends=2)

    def test_an_eight_ender_is_still_read(self):
        got = SB.per_end_from_cards(self.board(yellow=[(8, 1)]), n_ends=1)
        assert got.per_end[1] == {"red": 0, "yellow": 8}

    def test_a_blank_board_reads_every_end_as_unread(self):
        got = SB.per_end_from_cards(self.board(), n_ends=2)
        assert got.unread_ends == (1, 2)
        assert got.per_end == {}
        assert got.final is None

    def test_a_board_with_no_h_has_no_handicap(self):
        got = SB.per_end_from_cards(self.board(yellow=[(1, 1)]), n_ends=1)
        assert got.handicap == {"red": 0, "yellow": 0}


class TestHandicapCard:
    """Friday's handicapped games hang an "H" on a team's row at its starting
    score (12/11 sheet 3: red H at 3, red's end-1 card at 4). The H is the
    total before end 1, so it is read as end 0: the team's first step counts
    from it, and the board's final -- its rightmost card -- includes it."""

    H = SB.HANDICAP

    def board(self, yellow=(), red=()):
        return SB.CardBoard(
            yellow=tuple(SB.Card(s, e, 0.5) for s, e in yellow),
            red=tuple(SB.Card(s, e, 0.5) for s, e in red),
        )

    def test_the_h_is_end_zero(self):
        assert SB.HANDICAP == 0

    def test_the_first_step_counts_from_the_h(self):
        # 12/11 sheet 3, early game, as hung at 5600 s.
        got = SB.per_end_from_cards(
            self.board(yellow=[(2, 2), (3, 3)],
                       red=[(3, self.H), (4, 1), (5, 4), (6, 5)]),
            n_ends=6)
        assert got.handicap == {"red": 3, "yellow": 0}
        assert got.per_end == {
            1: {"red": 1, "yellow": 0},
            2: {"red": 0, "yellow": 2},
            3: {"red": 0, "yellow": 1},
            4: {"red": 1, "yellow": 0},
            5: {"red": 1, "yellow": 0},
        }
        assert got.unread_ends == (6,)

    def test_the_final_includes_the_handicap(self):
        got = SB.per_end_from_cards(
            self.board(yellow=[(1, self.H), (2, 1)], red=[(1, 2)]), n_ends=2)
        assert got.final == {"red": 1, "yellow": 2}
        assert got.per_end[1] == {"red": 0, "yellow": 1}

    def test_the_h_is_not_an_end_both_teams_scored(self):
        """The H and a real end-1 card on the other row are not two teams
        scoring end 1 -- nor is an H on each row."""
        got = SB.per_end_from_cards(
            self.board(yellow=[(1, self.H)], red=[(1, self.H), (2, 1)]),
            n_ends=1)
        assert got.handicap == {"red": 1, "yellow": 1}
        assert got.per_end[1] == {"red": 1, "yellow": 0}

    def test_an_h_alone_is_a_handicap_and_every_end_unread(self):
        """Hung before the first stone: the start of a handicapped game."""
        got = SB.per_end_from_cards(self.board(red=[(2, self.H)]), n_ends=3)
        assert got.handicap == {"red": 2, "yellow": 0}
        assert got.per_end == {}
        assert got.unread_ends == (1, 2, 3)
        assert got.final is None

    def test_a_step_after_the_h_is_still_checked(self):
        with pytest.raises(SB.ScoreboardError, match="cannot score"):
            SB.per_end_from_cards(
                self.board(red=[(1, self.H), (10, 1)]), n_ends=1)

    def test_an_h_past_a_scoring_card_is_refused(self):
        """The handicap is the total before end 1, so nothing on its row can
        sit left of it; an H further right is a misread, not a handicap."""
        with pytest.raises(SB.ScoreboardError, match="H"):
            SB.per_end_from_cards(
                self.board(yellow=[(1, 1), (3, self.H)]), n_ends=1)

    def test_two_hs_on_one_row_are_refused(self):
        with pytest.raises(SB.ScoreboardError, match="H"):
            SB.per_end_from_cards(
                self.board(yellow=[(1, self.H), (2, self.H)]), n_ends=1)


class TestReadGameBoard:
    """Cards accumulate, so the latest usable board state is also the most
    complete one. The sampler walks back from the end of the game and stops at
    the first state it can use -- one read, in the ordinary case."""

    def board(self, yellow=(), red=()):
        return SB.CardBoard(
            yellow=tuple(SB.Card(s, e, 0.5) for s, e in yellow),
            red=tuple(SB.Card(s, e, 0.5) for s, e in red),
        )

    def test_a_complete_board_costs_one_read(self):
        seen = []

        def read_at(t):
            seen.append(t)
            return self.board(yellow=[(1, 1), (3, 3)], red=[(2, 2)])

        got = SB.read_game_board("v", 0.0, 3000.0, n_ends=3, read_at=read_at)
        assert got.reads == 1
        assert len(seen) == 1
        assert got.scores.final == {"red": 2, "yellow": 3}

    def test_it_steps_back_past_a_cleared_board(self):
        """Read too late and the board has been wiped for the next game."""
        def read_at(t):
            return self.board() if t > 2000.0 else self.board(yellow=[(1, 1)])

        got = SB.read_game_board("v", 0.0, 3000.0, n_ends=1, read_at=read_at)
        assert got.reads > 1
        assert got.read_at_s <= 2000.0

    def test_it_steps_back_past_an_inconsistent_read(self):
        """A misread digit usually shows up as two teams scoring one end."""
        def read_at(t):
            if t > 2000.0:
                return self.board(yellow=[(1, 2)], red=[(1, 2)])
            return self.board(yellow=[(1, 1)])

        got = SB.read_game_board("v", 0.0, 3000.0, n_ends=1, read_at=read_at)
        assert got.scores.per_end[1] == {"red": 0, "yellow": 1}

    def test_it_never_looks_past_the_end_of_the_game(self):
        """Past end_s the board belongs to the next game: a repopulated board
        would be silently attributed to this one."""
        seen = []

        def read_at(t):
            seen.append(t)
            return self.board(yellow=[(1, 1)])

        SB.read_game_board("v", 0.0, 3000.0, n_ends=1, read_at=read_at)
        assert max(seen) <= 3000.0

    def test_it_gives_up_after_the_read_budget(self):
        got = SB.read_game_board("v", 0.0, 9000.0, n_ends=3,
                                 read_at=lambda t: None)
        assert got is None

    def test_a_recording_walks_on_back_when_the_late_reads_all_fail(self):
        """10/01 Thursday Morning sheet 2: the live run read ends 1-3 off the
        board mid-game, but a reprocess found nothing in the game's last
        25 minutes -- the stream stopped at two hours -- and lost all three."""
        def read_at(t):
            return None if t > 2000.0 else self.board(yellow=[(1, 1)], red=[(2, 2)])

        assert SB.read_game_board("v", 0.0, 4000.0, n_ends=4, read_at=read_at) is None
        got = SB.read_game_board("v", 0.0, 4000.0, n_ends=4, read_at=read_at,
                                 back_to_s=600.0)
        assert got.read_at_s <= 2000.0
        assert got.reads > SB.MAX_BOARD_READS
        assert got.scores.per_end[2] == {"red": 2, "yellow": 0}
        assert got.scores.unread_ends == (3, 4)

    def test_it_walks_back_no_further_than_it_is_told(self):
        """Before the first end is over, the board is blank -- or still the
        last game's, which would be read as this one's."""
        seen = []

        def read_at(t):
            seen.append(t)
            return None

        assert SB.read_game_board("v", 0.0, 7000.0, n_ends=6, read_at=read_at,
                                  back_to_s=1500.0) is None
        assert min(seen) >= 1500.0
        assert len(seen) > SB.MAX_BOARD_READS

    def test_a_late_read_that_works_still_costs_one(self):
        seen = []

        def read_at(t):
            seen.append(t)
            return self.board(yellow=[(1, 1)])

        SB.read_game_board("v", 0.0, 4000.0, n_ends=1, read_at=read_at, back_to_s=600.0)
        assert len(seen) == 1

    def test_an_incomplete_board_is_still_returned(self):
        """Trailing ends unposted is a partial answer, not a failure."""
        got = SB.read_game_board("v", 0.0, 3000.0, n_ends=4,
                                 read_at=lambda t: self.board(yellow=[(1, 1)]))
        assert got.scores.unread_ends == (2, 3, 4)
        assert got.scores.final is None


class TestCombinedReads:
    """A hung card stays put until the board is cleared for the next game, so
    a read's gaps -- a card read under the bar, or one it missed outright --
    can be filled from earlier reads of the same game. Two reads have to agree
    before a gap is filled, the gap's own best guess counting as one, and an
    earlier read never overrules what a later one read confidently."""

    H = SB.HANDICAP

    def board(self, yellow=(), red=()):
        """Cards as (slot, end), or (slot, None, guess) for one read under the
        bar whose best guess was ``guess``."""
        def card(spec):
            slot, end, *guess = spec
            if end is None:
                return SB.Card(slot, None, 0.99, guess=guess[0] if guess else None)
            return SB.Card(slot, end, 1.0, guess=end)
        return SB.CardBoard(yellow=tuple(card(c) for c in yellow),
                            red=tuple(card(c) for c in red))

    def walk(self, *boards, end_s=3000.0, n_ends=3, **kw):
        """Read ``boards`` latest first, then nothing."""
        seen, queue = [], list(boards)

        def read_at(t):
            seen.append(t)
            return queue.pop(0) if queue else None

        return SB.read_game_board("v", 0.0, end_s, n_ends, read_at=read_at, **kw), seen

    BLANK = {"red": 0, "yellow": 0}

    def test_an_h_read_under_the_bar_is_taken_from_an_earlier_read(self):
        """11/13 sheet 2: late in the game the H still read as an H, but at
        0.992-0.9999, under the bar, and the walk fell back to a read two
        ends older."""
        late = self.board(yellow=[(1, None, self.H), (2, 1)], red=[(2, 2), (4, 3)])
        early = self.board(yellow=[(1, self.H), (2, 1)], red=[(2, 2)])
        got, seen = self.walk(late, early)
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[3] == {"red": 2, "yellow": 0}
        assert got.scores.handicap == {"red": 0, "yellow": 1}
        assert got.board.yellow[0].end == self.H
        assert len(seen) == 2

    def test_a_guess_with_no_confident_read_behind_it_fills_nothing(self):
        late = self.board(yellow=[(1, None, self.H), (2, 1)], red=[(2, 2), (4, 3)])
        got, _ = self.walk(late, late, late, late, late, late)
        assert got is None

    def test_two_earlier_reads_overrule_a_misread_guess(self):
        """11/20 sheet 4: late in the game red's end-2 card read as a 1 under
        the bar; the reads before it all had it as a 2."""
        late = self.board(yellow=[(1, 1), (5, 3)], red=[(3, None, 1)])
        early = self.board(yellow=[(1, 1)], red=[(3, 2)])
        got, seen = self.walk(late, early, early)
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[2] == {"red": 3, "yellow": 0}
        assert got.scores.per_end[3] == {"red": 0, "yellow": 4}

    def test_one_earlier_read_cannot_overrule_a_guess(self):
        late = self.board(yellow=[(1, 1), (5, 3)], red=[(3, None, 1)])
        early = self.board(yellow=[(1, 1)], red=[(3, 2)])
        got, seen = self.walk(late, early)
        assert got.read_at_s == seen[1]
        assert got.scores.unread_ends == (3,)

    def test_a_card_the_latest_read_missed_is_taken_from_two_earlier_reads(self):
        """11/20 sheet 3: the latest read missed red's end-1 card, which made
        end 1 blank and gave red six in end 2."""
        late = self.board(yellow=[(1, 3)], red=[(6, 2)])
        early = self.board(red=[(4, 1), (6, 2)])
        got, seen = self.walk(late, early, early)
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[1] == {"red": 4, "yellow": 0}
        assert got.scores.per_end[2] == {"red": 2, "yellow": 0}
        assert got.scores.per_end[3] == {"red": 0, "yellow": 1}

    def test_a_missed_card_is_found_past_an_unreadable_read(self):
        """11/20 sheet 3 as it read: the latest read missed red's end-1 card
        and had yellow's last card under the bar, the read before was not
        readable, and the H was under the bar in every read in between."""
        late = self.board(yellow=[(2, self.H), (5, 3), (6, 4), (7, None, 6)],
                          red=[(6, 2), (9, 5)])
        mid = self.board(yellow=[(2, None, self.H), (5, 3), (6, 4), (7, 6)],
                         red=[(4, 1), (6, 2), (9, 5)])
        got, seen = self.walk(late, None, mid, mid, n_ends=7)
        assert got.read_at_s == seen[0]
        assert [got.scores.per_end[e] for e in range(1, 7)] == [
            {"red": 4, "yellow": 0}, {"red": 2, "yellow": 0}, {"red": 0, "yellow": 3},
            {"red": 0, "yellow": 1}, {"red": 3, "yellow": 0}, {"red": 0, "yellow": 1}]

    def test_one_read_against_one_leaves_the_board_unread(self):
        """The latest read says end 1 was blank, the one before shows its
        card, and nothing breaks the tie. Either board would score end 1, and
        one of them is wrong."""
        late = self.board(yellow=[(1, 3)], red=[(6, 2)])
        early = self.board(red=[(4, 1), (6, 2)])
        got, _ = self.walk(late, early)
        assert got is None

    def test_an_earlier_board_a_later_read_disputes_is_not_taken(self):
        """End 2 was blank; one read in between saw a phantom red card for
        it. Falling back to that read would score the phantom."""
        late = self.board(yellow=[(1, 1), (3, 3)])
        phantom = self.board(yellow=[(1, 1)], red=[(2, 2)])
        got, _ = self.walk(late, phantom)
        assert got is None or got.scores.per_end.get(2) in (None, self.BLANK)

    LAST_GAME = dict(yellow=[(2, 2), (6, 5)],
                     red=[(2, SB.HANDICAP), (3, 1), (5, 3), (7, 4)])

    def test_the_last_games_board_fills_nothing_live(self):
        """Live there is no first-end floor: early in a game the walk can
        reach the last game's board, not yet cleared."""
        late = self.board(yellow=[(1, 2)])
        last = self.board(**self.LAST_GAME)
        got, seen = self.walk(late, last, last, n_ends=2)
        assert got.read_at_s == seen[0]
        assert got.scores.handicap == {"red": 0, "yellow": 0}
        assert got.scores.per_end[1] == self.BLANK
        assert got.scores.per_end[2] == {"red": 0, "yellow": 1}

    def test_the_last_games_board_is_never_taken_for_this_one(self):
        """A recording whose late reads all failed, and a board left up past
        the first end: the last game's whole board must not be this one's."""
        late = self.board(yellow=[(1, 2)])
        last = self.board(**self.LAST_GAME)
        got, seen = self.walk(None, None, None, None, None, late, last,
                              n_ends=8, back_to_s=900.0)
        assert got.read_at_s == seen[5]
        assert got.scores.per_end[2] == {"red": 0, "yellow": 1}
        assert got.scores.handicap == {"red": 0, "yellow": 0}

    def test_an_h_that_moved_rows_is_not_put_back(self):
        """An H first hung on red, then moved to yellow: filling red's slot
        back in would give both teams a handicap."""
        late = self.board(yellow=[(1, self.H), (4, 3)], red=[(3, 1)])
        before = self.board(red=[(1, self.H), (3, 1)])
        got, _ = self.walk(late, before, before)
        assert got.scores.handicap == {"red": 0, "yellow": 1}
        assert got.scores.per_end[1] == {"red": 3, "yellow": 0}

    def test_a_card_one_read_saw_and_two_did_not_is_dropped(self):
        """A phantom: one read in the middle saw a card that the reads either
        side of it, which both show a later end, do not."""
        late = self.board(yellow=[(1, 1), (3, 3)])
        phantom = self.board(yellow=[(1, 1), (3, 3)], red=[(2, 2)])
        got, seen = self.walk(late, phantom, late)
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[2] == self.BLANK

    def test_a_blank_end_is_checked_against_two_earlier_reads(self):
        """A missed card looks just like a blank end, so a blank costs two
        more reads; a board with none still costs one."""
        b = self.board(yellow=[(1, 1), (2, 3)])
        got, seen = self.walk(b, b, b, b)
        assert len(seen) == 3
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[2] == self.BLANK

    def test_an_earlier_read_never_overrules_a_later_confident_one(self):
        late = self.board(yellow=[(1, 1), (2, 4)], red=[(3, 2)])
        early = self.board(yellow=[(1, 1)], red=[(3, 3)])
        got, _ = self.walk(late, early, early, n_ends=4)
        assert got.scores.per_end[2] == {"red": 3, "yellow": 0}
        assert got.scores.per_end[3] == self.BLANK

    def test_a_card_that_moved_is_not_counted_twice(self):
        """A card hung in the wrong slot and moved: the end is already on the
        later board, so the earlier slot is not added back."""
        late = self.board(yellow=[(1, 1), (5, 4)], red=[(2, 2)])
        early = self.board(yellow=[(1, 1), (4, 4)], red=[(2, 2)])
        got, _ = self.walk(late, early, early, n_ends=4)
        assert [c.slot for c in got.board.yellow] == [1, 5]
        assert got.scores.per_end[4] == {"red": 0, "yellow": 4}

    def test_a_read_that_contradicts_itself_is_no_witness(self):
        """Two cards for one end: a grid anchored half a slot off reads one
        card in two windows. Neither is evidence of anything."""
        late = self.board(yellow=[(1, 1), (4, 3)])
        early = self.board(yellow=[(1, 1)], red=[(2, 2), (3, 2)])
        got, _ = self.walk(late, early, early)
        assert got.board.red == ()
        assert got.scores.per_end[2] == self.BLANK

    def test_two_gaps_claiming_one_end_are_in_dispute(self):
        """Earlier reads that keep putting one card in two slots, and a latest
        read that missed it: neither slot can be chosen, so the latest board
        is not scored."""
        late = self.board(yellow=[(1, 1), (4, 3)])
        here = self.board(yellow=[(1, 1)], red=[(3, 2)])
        there = self.board(yellow=[(1, 1)], red=[(2, 2)])
        got, seen = self.walk(late, here, there, here, there)
        assert got.read_at_s != seen[0]
        assert 3 not in got.scores.per_end

    def test_no_end_past_the_later_reads_last_is_added(self):
        """An earlier read cannot have a later end than a later read, unless
        it is another board -- the last game's, not yet cleared -- so a gap is
        only ever filled below the later read's highest end, where a missed
        card shows as a blank."""
        late = self.board(yellow=[(1, 1)], red=[(2, None, 2)])
        other = self.board(yellow=[(1, 1), (5, 4)], red=[(2, 2)])
        got, _ = self.walk(late, other, other, n_ends=2)
        assert got is None or 4 not in got.scores.per_end

    def test_a_read_with_its_h_under_the_bar_is_still_a_witness(self):
        """Without its H, yellow's first card sits 12 above nothing -- more
        than one end can score, but not a contradiction in the read."""
        late = self.board(yellow=[(4, self.H), (12, None, 1)], red=[(1, 2)])
        early = self.board(yellow=[(4, None, self.H), (12, 1)])
        got, seen = self.walk(late, early, n_ends=2)
        assert got.read_at_s == seen[0]
        assert got.scores.per_end[1] == {"red": 0, "yellow": 8}

    def test_no_read_before_the_first_end_is_a_witness(self):
        """Before the first end is over the board can still be the last
        game's, and its cards are not this game's."""
        late = self.board(yellow=[(1, 1), (3, 3)])
        last_game = self.board(yellow=[(1, 1)], red=[(2, 2)])
        got, seen = self.walk(late, late, last_game, last_game,
                              end_s=1000.0, back_to_s=500.0)
        assert min(seen) >= 500.0
        assert got.scores.per_end[2] == self.BLANK


class TestPersonInFrontOfTheBoard:
    """A card is a white tile with a black digit; a person is just dark.

    At t=11700 on the reference VOD a spectator stood in front of the red row.
    The real card read 22 *brighter* than the board; the person read 59-105
    darker, but with just as much internal contrast. Contrast alone cannot tell
    them apart -- brightness can.
    """

    def test_a_spectator_is_not_read_as_a_row_of_cards(self, known_frame):
        img = known_frame("board_sheet2_t11700_person.png")
        got = SB.read_slots(img, SB.find_board(img))
        assert got.red == {2}, f"person leaked in as {sorted(got.red)}"

    def test_the_unobstructed_row_still_reads_correctly(self, known_frame):
        img = known_frame("board_sheet2_t11700_person.png")
        got = SB.read_slots(img, SB.find_board(img))
        assert got.yellow == {1, 3, 4}

    def test_the_running_score_is_right_despite_the_spectator(self, known_frame):
        img = known_frame("board_sheet2_t11700_person.png")
        r = SB.read_slots(img, SB.find_board(img))
        assert SB.cumulative(r) == {"yellow": 4, "red": 2}


class TestMedianFrameInBands:
    """The board's median, taken a band of rows at a time, is the whole
    frame's median exactly."""

    @pytest.mark.parametrize("n, shape", [(40, (1080, 1920, 3)), (37, (1081, 1920, 3)),
                                          (6, (7, 5, 3)), (5, (3, 4))])
    def test_the_same_as_one_median(self, n, shape):
        rng = np.random.default_rng(n)
        frames = [rng.integers(0, 256, shape, dtype=np.uint8) for _ in range(n)]
        want = np.median(np.stack(frames), axis=0).astype(np.uint8)
        assert np.array_equal(SB.median_frame(frames), want)


# --- the frames a read takes, whatever the keyframe interval -------------------
#
# YouTube keys every 5 s, so 40 keyframes span read_cards_at's whole +-90 s.
# The cameras key every 2 s: the first 40 covered only t-90..t-12, and on
# 11/05 sheet 4 two players stood over the red row through most of that
# (Gate A re-read: end 4's card missed; YouTube's read of the same moment saw it).


def _frames_read(monkeypatch, every_s, t=1000.0):
    from curling_score.game import scoreboard as sb
    from curling_score.ingest import frames as F

    def sweep(video, start_s=None, end_s=None):
        k = start_s - every_s
        while k <= end_s:
            yield k, k
            k += every_s

    used = []
    monkeypatch.setattr(F, "board_sweep", sweep)
    monkeypatch.setattr(sb, "median_frame", lambda imgs: used.extend(imgs) or None)
    monkeypatch.setattr(sb, "find_board", lambda image: None)
    sb.read_cards_at("/v/x.mp4", t)
    return used


def test_a_read_spans_its_whole_window_with_2s_keyframes(monkeypatch):
    used = _frames_read(monkeypatch, 2.0)
    assert len(used) <= 40
    assert min(used) >= 910.0 and max(used) >= 1080.0


def test_a_read_of_5s_keyframes_takes_every_one(monkeypatch):
    used = _frames_read(monkeypatch, 5.0)
    assert used == [910.0 + 5.0 * i for i in range(len(used))] and len(used) >= 36
