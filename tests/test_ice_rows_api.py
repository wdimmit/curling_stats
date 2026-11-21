"""Each game's ice rows through the API: kept on its Source as the run
finishes, in step with the play start, backfilled for games from before, and
dropped when the run is read again. The rows themselves are tests/test_ice_rows.py's."""

from curling_score.service import ice_rows
from tests.test_ice_js import draw
from tests.test_service_api import (  # noqa: F401
    ADMIN, VID, practice_doc, sample_doc, submit, work_through, world,
)
from tests.test_thinking_api import with_thinking
from tests.test_service_auth import SARAH, w  # noqa: F401  (w: accounts on)


def ice_doc(games=1):
    """`sample_doc` with one untouched house draw in each game's first end, in
    the line schema that reads rocks."""
    doc = with_thinking(sample_doc(games))
    doc["schema_version"] = 9
    for game in doc["games"]:
        game["ends"][0]["shots"][0].update(draw())
    return doc


def the_source(w):
    (src,) = w["repo"].list_sources()
    return src


def test_a_finished_game_gets_its_ice_rows(world):
    submit(world)
    work_through(world, doc=ice_doc(), games=1)
    src = the_source(world)
    assert len(src.ice["rows"]["curl_m"]) == 1
    assert src.ice["input"] == "youtube" and src.ice["v"] == ice_rows.ICE_ROWS_VERSION
    assert ice_rows.current(src) is src.ice


def test_a_new_play_start_refreshes_them(world):
    submit(world)
    work_through(world, doc=with_thinking(practice_doc()), games=1)
    src = the_source(world)
    assert src.ice["play_start_s"] is None
    r = world["client"].post(f"/api/admin/games/{src.id}/play-start", json={"start_s": 1440},
                             headers=ADMIN)
    assert r.status_code == 200, r.text
    src = the_source(world)
    assert src.play_start_s is not None and src.ice["play_start_s"] == src.play_start_s


def test_backfill_fills_stale_games_and_counts_down(world):
    submit(world)
    work_through(world, doc=ice_doc(), games=1)
    world["repo"].update_source(the_source(world).id, ice=None)
    c = world["client"]
    r = c.post("/api/admin/backfill-ice?limit=1", headers=ADMIN)
    assert r.json() == {"ok": True, "refreshed": 1, "skipped": 0, "remaining": 0}
    assert len(the_source(world).ice["rows"]["curl_m"]) == 1
    assert c.post("/api/admin/backfill-ice", headers=ADMIN).json()["refreshed"] == 0


def test_backfill_is_bounded(world):
    submit(world)
    work_through(world, doc=ice_doc(2), games=2)
    for s in world["repo"].list_sources():
        world["repo"].update_source(s.id, ice=None)
    c = world["client"]
    assert c.post("/api/admin/backfill-ice?limit=1", headers=ADMIN).json()["remaining"] == 1
    assert c.post("/api/admin/backfill-ice?limit=1", headers=ADMIN).json()["remaining"] == 0


def test_backfill_is_for_admins(w):
    """The admin token, as every /api/admin/backfill-* takes: a signed-in
    person without it is turned away as anyone else is (401, not 403)."""
    c = w["client"]
    assert c.post("/api/admin/backfill-ice").status_code == 401
    assert c.post("/api/admin/backfill-ice", headers=SARAH).status_code == 401
    assert c.post("/api/admin/backfill-ice", headers=ADMIN).status_code == 200


def test_a_retried_run_drops_them(world):
    submit(world)
    work_through(world, doc=ice_doc(), games=1)
    src = the_source(world)
    assert src.ice is not None and src.thinking is not None
    r = world["client"].post(f"/api/admin/runs/{src.current_run_id}/retry", headers=ADMIN)
    assert r.status_code == 200
    src = the_source(world)
    assert src.ice is None and src.thinking is None


def test_a_version_bump_makes_them_stale(world, monkeypatch):
    submit(world)
    work_through(world, doc=ice_doc(), games=1)
    src = the_source(world)
    assert ice_rows.current(src) is not None
    monkeypatch.setattr(ice_rows, "ICE_ROWS_VERSION", ice_rows.ICE_ROWS_VERSION + 1)
    assert ice_rows.current(src) is None


def test_a_timeline_the_rows_cannot_read_still_refreshes_thinking(world, monkeypatch):
    """The rows are bookkeeping for the weekly report: a document they choke
    on gets the empty summary, and the game's thinking time still lands."""
    def broken(doc):
        raise KeyError("number")
    monkeypatch.setattr(ice_rows, "rows", broken)
    submit(world)
    work_through(world, doc=ice_doc(), games=1)
    src = the_source(world)
    assert src.thinking is not None and src.thinking["run_id"] == src.current_run_id
    assert src.ice["rows"] == {"end": [], "curl_m": [], "tail_m": [], "turns": []}
    assert ice_rows.current(src) is not None
