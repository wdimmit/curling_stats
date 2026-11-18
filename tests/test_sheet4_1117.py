"""11/17 Tuesday Super League sheet 4 (DEhqbhJv-LA): the 7 pm and 9 pm games,
charted live as one fourteen-end game. Either of two things alone would have
parted them, and both failed.

The board: the end-1 card hung over the red team marker for the whole 7 pm
game, cutting it into two pieces each too small to be a marker. No board was
found from the start of the game until it was cleared, at about 7165 s --
neither the game's scores nor the clear that ends it.

The sheet: the 7 pm game's last rock rested at 7128 s and its house was empty
from 7170; the 9 pm game's first delivery left the hack at 7580. In between,
the ice crew's dust mop read as a yellow stone at the top hog line at 7350, and
in the bottom house at 7365 and 7400. The first joined end 8 -- end_s 7360,
the published value, which put the board's clear "before" the end -- and the
empty sheet came out 155 s and 150 s, under the 240 s that ends a game.

The fixture is the kept recording's keyframe counts over 5100-8500 s by
overhead-3 (the stones in play, on the GPU as live read them), and the board's
states over 6800-8300 s by main's board finder and by this one.
"""

import json
from pathlib import Path

import cv2
import pytest

from curling_score.game import boardsplit, segment
from curling_score.game import scoreboard as SB

FIXTURES = Path(__file__).parent / "fixtures"
DOC = json.loads((FIXTURES / "profiles" / "DEhqbhJv-LA.json").read_text())
BOARD = FIXTURES / "boards" / "sheet4_1117_t7000_card_on_red_marker.jpg"


def _samples():
    return [segment.Sample(t=t, top_stones=top, bottom_stones=bot,
                           top_playable=bool(tp), bottom_playable=bool(bp))
            for t, top, bot, tp, bp in DOC["samples"]]


def _games():
    return [[(e.house, e.start_s, e.end_s) for e in g.ends]
            for g in segment.segment_games(_samples())]


def _states(finder):
    """The board through the changeover, to the 9 pm game's first end. Past
    it, one 30 s sample at 7670 reads cards on this grid (on the live
    window's, 30 s out of phase, it read blank); that is not this case."""
    return [(t, s) for t, s in DOC["board_states"][finder] if t < 7590.0]


def test_the_board_with_a_card_over_its_red_marker_is_read():
    img = cv2.imread(str(BOARD))
    geom = SB.find_board(img)
    assert geom is not None
    board = SB.read_cards(img, geom)
    assert [(c.slot, c.end) for c in board.yellow] == [(2, 3), (3, 4), (4, 6)]
    assert [(c.slot, c.end) for c in board.red] == [(2, 2), (5, 5), (7, 7)]


def test_main_s_finder_saw_no_board_until_it_was_cleared():
    states = _states("main")
    assert all(s is None for t, s in states if t <= 7150.0)
    assert not boardsplit.board_cleared(states, 7175.0)


def test_the_board_now_shows_cards_then_the_clear():
    states = _states("new")
    assert all(s == "cards" for t, s in states if 6900.0 <= t <= 7150.0)
    assert boardsplit.board_cleared(states, 7175.0)
    # But not against end 8 as published, run on to the mop at 7350: the
    # clear is more than CLEAR_LEAD_S before it.
    assert not boardsplit.board_cleared(states, 7360.0)


def test_the_night_is_two_games():
    games = _games()
    assert len(games) == 2
    last_7pm, first_9pm = games[0][-1], games[1][0]
    assert last_7pm[0] == "top" and last_7pm[2] < 7200.0
    assert first_9pm[0] == "bottom" and 7585.0 <= first_9pm[1] <= 7605.0


def test_without_the_cluster_the_mop_holds_the_game_open(monkeypatch):
    monkeypatch.setattr(segment, "STRAY_CLUSTER_KEYFRAMES", 1)
    (game,) = _games()
    end8 = next(e for e in game if e[1] < 7170.0 <= e[2])
    assert end8[2] >= 7350.0
