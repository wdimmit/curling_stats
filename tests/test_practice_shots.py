"""Which practice throws are a person's, for the Practice shots report
(service/practice_shots.py)."""
from datetime import timedelta

from curling_score.service import practice_shots as ps
from curling_score.service.records import PracticeSession, PracticeWatch
from curling_score.service.repo import MemoryRepo
from tests.test_practice_api import doc, throw
from tests.test_service_api import T0

LINE = {"miss_m": 0.1, "side": "wide", "delivery": [[0.0, 38.0, 0.1]],
        "start": {"x": 0.1, "y": 38.2}, "slide": None, "release_line": None, "set": None}


def world(throws, sessions):
    repo = MemoryRepo()
    repo.put_watch(PracticeWatch(id="pw_1", sheet=3, video_id="cams3-x", run_id="r_1",
                                 job_id="j_1", created_at=T0, revised_at=T0))
    for s in sessions:
        repo.put_session(s)
    d = doc(throws, T0.timestamp())
    return repo, (lambda watch: d if watch is not None else None)


def session(sid="ps_a", start=60, end=400, **kw):
    return PracticeSession(id=sid, user_id="uid-sarah", sheet=3, watch_id="pw_1",
                           started_at=T0 + timedelta(seconds=start),
                           ended_at=T0 + timedelta(seconds=end), end_reason="stop", **kw)


THROWS = [throw(30.0), throw(120.0), {**throw(180.0), "release_source": None},
          throw(240.0), {**throw(300.0), "color": "yellow"},
          {**throw(360.0), "overlay": [{"t0": 0}], "line": LINE}]


def test_a_solo_sessions_throws_are_the_ones_its_page_counts():
    # 30 is before Start; 180 was placed by hand; 240 is "Not my throw";
    # 300 is the partner's colour. The page numbers 120, 240, 360 as 1, 2, 3.
    repo, doc_for = world(THROWS, [session(hand="left", color="red", hidden=["t_240.0"])])
    got = ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500), doc_for)
    assert [(t["id"], t["n"]) for t in got["throws"]] == [("t_120.0", 1), ("t_360.0", 3)]
    assert got["sessions"] == [{"id": "ps_a", "sheet": 3, "started_at": (T0 + timedelta(seconds=60)).isoformat(),
                                "ended_at": (T0 + timedelta(seconds=400)).isoformat(),
                                "team": None, "mine": 2, "total": 3}]


def test_the_record_is_cut_down_to_what_the_report_reads():
    repo, doc_for = world(THROWS, [session(hand="left")])
    t = ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500), doc_for)["throws"][-1]
    assert "track" not in t and "overlay" not in t
    assert "delivery" not in t["line"] and "start" not in t["line"]
    assert t["line"]["miss_m"] == 0.1
    assert (t["session_id"], t["hand"]) == ("ps_a", "left")
    assert t["released_at"] == (T0 + timedelta(seconds=360)).isoformat()


def test_a_session_without_a_document_yet_is_left_out():
    repo, _ = world(THROWS, [session()])
    assert ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500),
                            lambda watch: None) == {"sessions": [], "throws": []}


def test_a_throw_two_of_my_sessions_saw_counts_once():
    repo, doc_for = world(THROWS, [session("ps_a", 60, 400), session("ps_b", 100, 500)])
    ids = [t["id"] for t in ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=600),
                                             doc_for)["throws"]]
    assert sorted(ids) == sorted(set(ids))


def test_the_clip_lookup_finds_only_the_persons_own_throws():
    repo, doc_for = world(THROWS, [session(hidden=["t_240.0"])])
    now = T0 + timedelta(seconds=500)
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_120.0", now, doc_for)["id"] == "t_120.0"
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_240.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_30.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-alex", "ps_a", "t_120.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_nope", "t_120.0", now, doc_for) is None


class _Doc(dict):
    """A practice document that can be watched for being let go."""


def test_a_document_is_not_held_across_a_change_of_watch():
    """Parsed documents are several times their JSON: only the current watch's
    is held, and it is read again only when the watch changes."""
    import gc
    import weakref

    repo = MemoryRepo()
    for wid in ("pw_1", "pw_2"):
        repo.put_watch(PracticeWatch(id=wid, sheet=3, video_id=f"cams3-{wid}", run_id="r_1",
                                     job_id="j_1", created_at=T0, revised_at=T0))
    # newest first: two sessions on pw_1, one on pw_2, then pw_1 again
    for sid, wid, start in (("ps_a", "pw_1", 900), ("ps_b", "pw_1", 800),
                            ("ps_c", "pw_2", 700), ("ps_d", "pw_1", 600)):
        repo.put_session(PracticeSession(
            id=sid, user_id="uid-sarah", sheet=3, watch_id=wid,
            started_at=T0 + timedelta(seconds=start), ended_at=T0 + timedelta(seconds=start + 50),
            end_reason="stop"))
    gets, reads, alive = [], [], []
    real_get = repo.get_watch
    repo.get_watch = lambda wid: (gets.append(wid), real_get(wid))[1]

    def doc_for(watch):
        # Every document read before this one has been let go of by now.
        gc.collect()
        alive.append([ref() is not None for ref in refs])
        reads.append(watch.id)
        d = _Doc(doc([throw(float(start)) for start in (900, 800, 700, 600)], T0.timestamp()))
        refs.append(weakref.ref(d))
        return d

    refs: list = []
    got = ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=2000), doc_for)
    assert [s["id"] for s in got["sessions"]] == ["ps_a", "ps_b", "ps_c", "ps_d"]
    assert reads == ["pw_1", "pw_2", "pw_1"]            # one read per change of watch
    assert gets == ["pw_1", "pw_2", "pw_1"]             # and the watch record with it
    assert not any(any(a) for a in alive)               # none held when the next was read
