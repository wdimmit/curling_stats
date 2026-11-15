"""Practice shots through the API: a person's report, a teammate's, and their clips."""
import pytest

from curling_score.service.records import Team
from curling_score.service.store import clip_key
from tests.test_practice_api import (ALEX, SARAH, _world, claim, doc, publish, start, throw,
                                     validate)
from tests.test_service_api import T0


@pytest.fixture
def w():
    world = _world()
    validate(world, "uid-sarah")
    world["client"].get("/api/me", headers=ALEX)
    return world


def sarahs_session(w, hand="right"):
    sid = start(w, hand=hand).json()["id"]
    job = claim(w)
    publish(w, job, doc([{**throw(30.0), "clip": True}, {**throw(120.0), "clip": False},
                         {**throw(180.0), "clip": True}], T0.timestamp()))
    w["clock"].advance(240)
    return sid, job


def report(w, who=SARAH, player=None):
    path = f"/api/players/{player}/practice/throws" if player else "/api/me/practice/throws"
    return w["client"].get(path, headers=who)


def team(w):
    w["repo"].put_team(Team(id="t_1", name="Super", owner_user_id="uid-sarah", created_at=T0,
                            member_ids=["uid-sarah", "uid-alex"]))


def test_my_report_lists_my_throws(w):
    sid, _ = sarahs_session(w)
    body = report(w).json()
    assert [s["id"] for s in body["sessions"]] == [sid]
    assert [t["id"] for t in body["throws"]] == ["t_30.0", "t_120.0", "t_180.0"]


def test_a_start_saves_the_hand_on_the_account(w):
    sarahs_session(w, hand="left")
    assert w["repo"].get_user("uid-sarah").hand == "left"


def test_a_teammates_report_needs_sharing_and_a_shared_team(w):
    sarahs_session(w)
    assert report(w, ALEX, "uid-sarah").status_code == 404
    team(w)
    assert report(w, ALEX, "uid-sarah").status_code == 404          # not sharing yet
    w["repo"].update_user("uid-sarah", share_shots=True)
    assert report(w, ALEX, "uid-sarah").json() == report(w).json()
    w["repo"].remove_member("t_1", "uid-alex")
    assert report(w, ALEX, "uid-sarah").status_code == 404


def test_report_clips(w):
    sid, job = sarahs_session(w)
    run = w["repo"].get_run(job["run_id"])
    me = lambda tid, who=SARAH: w["client"].get(
        f"/api/me/practice/throws/{sid}/{tid}/clip", headers=who)
    theirs = lambda tid: w["client"].get(
        f"/api/players/uid-sarah/practice/throws/{sid}/{tid}/clip", headers=ALEX)
    assert me("t_180.0").json() == {"url": "memory://" + clip_key(run.video_id, run.id, "t_180.0")}
    assert me("t_120.0").status_code == 404                         # no clip yet
    assert me("..%2Fpractice.json").status_code == 404
    assert me("t_180.0.mp4").status_code == 404                     # reaches the handler, not a throw id
    assert me("t_180.0", who=ALEX).status_code == 404               # not Alex's session
    assert theirs("t_180.0").status_code == 404
    team(w)
    w["repo"].update_user("uid-sarah", share_shots=True)
    assert theirs("t_180.0").status_code == 200
    w["repo"].update_user("uid-sarah", share_shots=False)
    assert theirs("t_180.0").status_code == 404                     # the owner switched sharing off
    w["repo"].update_user("uid-sarah", share_shots=True)
    assert theirs("t_180.0").status_code == 200
    w["repo"].remove_member("t_1", "uid-alex")
    assert theirs("t_180.0").status_code == 404                     # the teammate left the team
    w["client"].patch(f"/api/practice/sessions/{sid}/throws/t_180.0", headers=SARAH,
                      json={"hidden": True})
    assert me("t_180.0").status_code == 404                         # "Not my throw"


def test_signed_out_and_switched_off(w):
    assert report(w, who={}).status_code == 401
    off = _world(practice=False)
    assert off["client"].get("/api/me/practice/throws", headers=SARAH).status_code == 404
