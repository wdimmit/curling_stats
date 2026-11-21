"""The weekly ice report's payload: every game of the season, keyed by its
Sunday week and its draw slot, with its stored ice rows -- built from the
sources alone, and served to people signed in."""

from datetime import date, datetime, timedelta, timezone

import pytest

from curling_score.service import ice_rows, ice_weekly
from curling_score.service.records import Source
from tests.test_service_api import world  # noqa: F401
from tests.test_service_auth import SARAH, w  # noqa: F401  (w: accounts on)

UTC = timezone.utc
# Sunday 2026-11-15, noon Pacific.
NOW = datetime(2026, 11, 15, 20, 0, tzinfo=UTC)
# 7 pm Pacific on Tuesdays Nov 3, 10 and 17 (PST).
TUE = datetime(2026, 11, 4, 3, 0, tzinfo=UTC)
WEEK = timedelta(days=7)
SUPER = "Tuesday Super League 2026-2027"


def ice_of(run="r_1", rows=None, **kw):
    ice = {"run_id": run, "play_start_s": None, "v": ice_rows.ICE_ROWS_VERSION,
           "version": "2026.11.10.1", "input": "youtube",
           "rows": rows or {"end": [1, 2], "curl_m": [0.1, -0.2],
                            "tail_m": [0.05, None], "turns": [3.0, None]}}
    return dict(ice, **kw)


def game(sid, at=TUE, *, sheet=1, league=SUPER, fmt=None, ice="fresh", **kw):
    return Source(id=sid, video_id=f"v_{sid}", game_start_s=0.0, game_end_s=7000.0,
                  current_run_id="r_1", game_index=0, created_at=at, played_at=at,
                  title=f"x - Sheet {sheet}", sheet=sheet, playlist_title=league,
                  format=fmt, ice=ice_of() if ice == "fresh" else ice, **kw)


def week_after(n):
    return TUE + n * WEEK


def sids(payload):
    return payload["games"]["sid"]


class TestWeeks:
    def test_a_late_saturday_draw_stays_in_its_week(self):
        # Sat 2026-11-07 21:00 PST
        at = datetime(2026, 11, 8, 5, 0, tzinfo=UTC)
        assert ice_weekly.week_of(at) == date(2026, 11, 1)

    def test_sunday_starts_a_week(self):
        assert ice_weekly.week_of(datetime(2026, 11, 8, 8, 0, tzinfo=UTC)) == date(2026, 11, 8)

    def test_the_daylight_saving_sunday_is_its_own_weeks_first_day(self):
        pdt = datetime(2026, 11, 1, 8, 30, tzinfo=UTC)    # 01:30 PDT
        pst = datetime(2026, 11, 1, 9, 30, tzinfo=UTC)    # 01:30 PST, an hour later
        assert ice_weekly.week_of(pdt) == date(2026, 11, 1)
        assert ice_weekly.week_of(pst) == date(2026, 11, 1)

    def test_the_season_starts_the_week_of_sep_1(self):
        assert ice_weekly.season_start(date(2026, 11, 15)) == date(2026, 8, 30)
        assert ice_weekly.season_start(date(2027, 3, 1)) == date(2026, 8, 30)
        assert ice_weekly.season_start(date(2027, 9, 5)) == date(2027, 8, 29)

    def test_a_later_floor_moves_it(self, monkeypatch):
        monkeypatch.setattr(ice_weekly, "SEASON_FLOOR", date(2026, 10, 18))
        assert ice_weekly.season_start(date(2026, 11, 15)) == date(2026, 10, 18)

    def test_an_earlier_floor_changes_nothing(self, monkeypatch):
        monkeypatch.setattr(ice_weekly, "SEASON_FLOOR", date(2026, 6, 1))
        assert ice_weekly.season_start(date(2026, 11, 15)) == date(2026, 8, 30)

    def test_the_floor_is_off_for_now(self):
        assert ice_weekly.SEASON_FLOOR is None


class TestSlots:
    def two_weeks(self, *extra):
        return [game("a", TUE), game("b", week_after(1)), *extra]

    def test_an_evenings_two_draws_are_two_slots(self):
        late = TUE + timedelta(hours=2, minutes=5)         # 9:05 pm
        p = ice_weekly.build(self.two_weeks(
            game("c", late), game("d", late + WEEK)), NOW)
        assert [s["name"] for s in p["slots"]] == ["Tuesday Super 7:00 pm", "Tuesday Super 9:00 pm"]
        assert [s["day"] for s in p["slots"]] == ["Tue", "Tue"]
        by_sid = dict(zip(sids(p), p["games"]["slot"]))
        assert (by_sid["a"], by_sid["b"], by_sid["c"], by_sid["d"]) == (0, 0, 1, 1)
        assert p["slots"][0] == {"league": SUPER, "format": "fours", "day": "Tue",
                                 "name": "Tuesday Super 7:00 pm"}

    def test_a_game_a_few_minutes_late_is_in_its_draw(self):
        p = ice_weekly.build(self.two_weeks(
            game("c", TUE + timedelta(minutes=25), sheet=3),
            game("d", week_after(1) + timedelta(minutes=25), sheet=3)), NOW)
        assert len(p["slots"]) == 1
        assert set(p["games"]["slot"]) == {0}

    def test_the_name_rounds_to_the_half_hour_and_a_quarter_to_goes_up(self):
        a = ice_weekly.build([game("a", TUE + timedelta(minutes=20)),
                              game("b", week_after(1))], NOW)
        assert a["slots"][0]["name"] == "Tuesday Super 7:30 pm"
        b = ice_weekly.build([game("a", TUE + timedelta(minutes=50)),
                              game("b", week_after(1))], NOW)
        assert b["slots"][0]["name"] == "Tuesday Super 8:00 pm"

    def test_doubles_and_another_weekday_are_their_own_slots(self):
        mon = TUE - timedelta(days=1)
        p = ice_weekly.build([
            game("f1", TUE), game("f2", week_after(1)),
            game("d1", TUE, fmt="doubles", sheet=2), game("d2", week_after(1), fmt="doubles", sheet=2),
            game("m1", mon, league="Monday Open League 2026-2027"),
            game("m2", mon + WEEK, league="Monday Open League 2026-2027"),
        ], NOW)
        assert [(s["league"], s["format"], s["day"], s["name"]) for s in p["slots"]] == [
            ("Monday Open League 2026-2027", "fours", "Mon", "Monday Open 7:00 pm"),
            (SUPER, "doubles", "Tue", "Tuesday Super · doubles 7:00 pm"),
            (SUPER, "fours", "Tue", "Tuesday Super 7:00 pm"),
        ]

    def test_a_league_sorts_its_days_sunday_first(self):
        sun = TUE - timedelta(days=2)                       # Sunday 7 pm
        sat = TUE + timedelta(days=4)                       # Saturday 7 pm
        p = ice_weekly.build([game("a", sat), game("b", sat + WEEK),
                              game("c", TUE), game("d", TUE + WEEK),
                              game("e", sun), game("f", sun + WEEK)], NOW)
        assert [s["day"] for s in p["slots"]] == ["Sun", "Tue", "Sat"]

    def test_a_slot_seen_in_one_week_is_left_out_and_counted(self):
        once = TUE + timedelta(days=1)                      # a Wednesday, one week only
        p = ice_weekly.build(self.two_weeks(
            game("x", once, sheet=1), game("y", once, sheet=2)), NOW)
        assert sorted(sids(p)) == ["a", "b"]
        assert p["left_out"] == 2
        assert [s["day"] for s in p["slots"]] == ["Tue"]

    def test_two_games_in_one_week_are_still_one_week(self):
        p = ice_weekly.build([game("a", sheet=1), game("b", sheet=2)], NOW)
        assert sids(p) == [] and p["left_out"] == 2 and p["slots"] == []


class TestPayload:
    def test_rows_come_from_the_stored_ice_columnar(self):
        a = game("a", ice=ice_of(rows={"end": [1, 2, 3], "curl_m": [0.1, 0.2, 0.3],
                                       "tail_m": [0.01, None, 0.03], "turns": [2.0, 3.0, None]}))
        b = game("b", week_after(1), ice=ice_of(version=None, input="cameras", rows={
            "end": [1], "curl_m": [-0.4], "tail_m": [None], "turns": [None]}))
        p = ice_weekly.build([a, b], NOW)
        assert p["today_week"] == "2026-11-15" and p["season_start"] == "2026-08-30"
        assert p["games"] == {
            "sid": ["a", "b"], "sheet": [1, 1], "week": ["2026-11-01", "2026-11-08"],
            "slot": [0, 0], "version": ["2026.11.10.1", None],
            "input": ["youtube", "cameras"], "pending": [False, False]}
        assert p["rocks"] == {"game": [0, 0, 0, 1], "curl_m": [0.1, 0.2, 0.3, -0.4],
                              "tail_m": [0.01, None, 0.03, None],
                              "turns": [2.0, 3.0, None, None]}
        assert p["left_out"] == 0

    def test_rocks_point_at_their_own_game_whatever_the_input_order(self):
        a = game("a", ice=ice_of(rows={"end": [1], "curl_m": [0.1], "tail_m": [None], "turns": [None]}))
        b = game("b", week_after(1), ice=ice_of(rows={"end": [1], "curl_m": [0.2], "tail_m": [None], "turns": [None]}))
        p = ice_weekly.build([b, a], NOW)
        owner = [sids(p)[g] for g in p["rocks"]["game"]]
        assert dict(zip(owner, p["rocks"]["curl_m"])) == {"a": 0.1, "b": 0.2}

    def test_a_missing_or_stale_ice_is_pending(self):
        p = ice_weekly.build([
            game("fresh"), game("none", week_after(1), ice=None),
            game("stale", week_after(1), sheet=2, ice=ice_of(run="r_0")),
            game("stale2", TUE, sheet=2, ice=ice_of(run="r_0")),
        ], NOW)
        got = {sid: (pend, ver, inp) for sid, pend, ver, inp in zip(
            sids(p), p["games"]["pending"], p["games"]["version"], p["games"]["input"])}
        assert got["fresh"] == (False, "2026.11.10.1", "youtube")
        assert got["none"] == (True, None, None)
        assert got["stale"] == (True, None, None)
        assert got["stale2"] == (True, None, None)
        lengths = {len(v) for v in p["rocks"].values()}
        assert lengths == {2}                               # only the fresh game's two rocks
        assert p["rocks"]["game"] == [sids(p).index("fresh")] * 2

    def test_a_game_with_no_sheet_is_listed_with_none(self):
        p = ice_weekly.build([game("a", sheet=None), game("b", week_after(1))], NOW)
        assert p["games"]["sheet"] == [None, 1]
        assert len(p["rocks"]["game"]) == 4                 # its rocks count toward all sheets

    def test_games_before_the_season_or_undated_are_left_out(self):
        undated = game("u", week_after(1))
        undated.played_at = None
        early = datetime(2026, 8, 18, 3, 0, tzinfo=UTC)     # two Tuesdays before Sun Aug 30
        p = ice_weekly.build([
            game("e1", early), game("e2", early + WEEK),
            undated, game("a"), game("b", week_after(1))], NOW)
        assert sorted(sids(p)) == ["a", "b"]
        assert p["left_out"] == 0

    def test_the_warm_up_trimmed_off_moves_a_game_into_the_next_week(self):
        """Start is the stream's start plus the play start (ice_report.start_of)."""
        sat = datetime(2026, 11, 8, 6, 0, tzinfo=UTC)       # Sat 22:00 PST
        a = game("a", sat, play_start_s=7200.0, ice=ice_of(play_start_s=7200.0))
        b = game("b", sat + WEEK, play_start_s=7200.0, ice=ice_of(play_start_s=7200.0))
        p = ice_weekly.build([a, b], NOW)
        assert p["games"]["week"] == ["2026-11-08", "2026-11-15"]

    def test_the_season_floor_leaves_out_earlier_weeks(self, monkeypatch):
        monkeypatch.setattr(ice_weekly, "SEASON_FLOOR", date(2026, 11, 8))
        p = ice_weekly.build([game("a"), game("b", week_after(1)), game("c", week_after(2))], NOW)
        assert p["season_start"] == "2026-11-08"
        assert sids(p) == ["b", "c"]

    def test_an_empty_list_has_the_shape(self):
        p = ice_weekly.build([], NOW)
        assert p == {"today_week": "2026-11-15", "season_start": "2026-08-30", "slots": [],
                     "games": {"sid": [], "sheet": [], "week": [], "slot": [], "version": [],
                               "input": [], "pending": []},
                     "rocks": {"game": [], "curl_m": [], "tail_m": [], "turns": []},
                     "left_out": 0}


class TestRoute:
    def test_signed_out_is_told_to_sign_in(self, w):
        r = w["client"].get("/api/reports/ice/weekly")
        assert r.status_code == 401 and r.json()["detail"] == "sign in to see the ice report"

    def test_anyone_signed_in_sees_it(self, w):
        r = w["client"].get("/api/reports/ice/weekly", headers=SARAH)
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"today_week", "season_start", "slots", "games", "rocks", "left_out"}
        assert set(body["games"]) == {"sid", "sheet", "week", "slot", "version", "input", "pending"}
        assert set(body["rocks"]) == {"game", "curl_m", "tail_m", "turns"}
        assert r.headers["cache-control"] == "private, no-cache" and r.headers["etag"]

    def test_the_page_is_served(self, world):
        r = world["client"].get("/ice/weekly")
        assert r.status_code == 200 and 'data-page="iceweekly"' in r.text
