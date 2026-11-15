"""Which practice throws are a person's, for the Practice shots report.

A solo session's throws are the ones its own page counts as the owner's
(service/practice.py, core/practice.mjs): released inside the session's
window, not placed by hand, not "Not my throw", not the partner's colour.
``numbered`` gives them the numbers the session page gives them, so a row in
the report can be found again on the session's page.
"""

from datetime import datetime
from typing import Callable

from curling_score.service import practice
from curling_score.service.records import PracticeSession, PracticeWatch

DocFor = Callable[[PracticeWatch | None], dict | None]


def numbered(doc: dict | None, session: PracticeSession,
             now: datetime) -> list[tuple[int, dict, datetime]]:
    """The rows the session's page lists (core/practice.mjs shown, then
    listed), numbered from 1 in document order: the throws in its window,
    less those placed by hand and those of the partner's colour (which read
    as hidden)."""
    rows = [(th, at) for th, at in practice.in_window(doc, session, now)
            if not practice.placed(th)
            and not (practice.other_color(session, th) and practice.hidden(session, th))]
    return [(n, th, at) for n, (th, at) in enumerate(rows, 1)]


def is_players(session: PracticeSession, th: dict) -> bool:
    """Whether a throw listed under the session is its owner's. For a solo
    session, the ones they did not mark "Not my throw"."""
    return not practice.hidden(session, th)


def report_throw(th: dict, *, session_id: str, n: int, at: datetime, hand: str) -> dict:
    """The throw record cut down to what the report reads: no track, no
    overlay, no delivery path or start on its line; plus where it came from."""
    out = {k: v for k, v in th.items() if k not in ("track", "overlay")}
    if isinstance(out.get("line"), dict):
        out["line"] = {k: v for k, v in out["line"].items() if k not in ("delivery", "start")}
    out.update(session_id=session_id, n=n, released_at=at.isoformat(), hand=hand)
    return out


def _mine(repo, session: PracticeSession, now: datetime, doc_for: DocFor):
    """(rows the session's page lists, the person's of them) for a session."""
    practice.settle(repo, session, now)
    rows = numbered(doc_for(repo.get_watch(session.watch_id)), session, now)
    return rows, [(n, th, at) for n, th, at in rows if is_players(session, th)]


def player_report(repo, user_id: str, now: datetime, doc_for: DocFor) -> dict:
    """Every throw of the person's solo sessions, newest session first, each
    session's by its number. A throw two sessions both saw stays under the
    first, so the report counts it once. A session with no throw of theirs is
    left out. ``doc_for`` gives a watch's practice document, or None."""
    docs: dict[str, dict | None] = {}

    def cached(watch):
        if watch is None:
            return doc_for(None)
        if watch.id not in docs:
            docs[watch.id] = doc_for(watch)
        return docs[watch.id]

    seen: set[tuple[str, str]] = set()
    sessions, throws = [], []
    for session in repo.sessions_for_user(user_id):
        rows, mine = _mine(repo, session, now, cached)
        mine = [(n, th, at) for n, th, at in mine if (session.watch_id, th["id"]) not in seen]
        if not mine:
            continue
        seen.update((session.watch_id, th["id"]) for _, th, _ in mine)
        sessions.append({
            "id": session.id, "sheet": session.sheet,
            "started_at": session.started_at.isoformat(),
            "ended_at": None if session.ended_at is None else session.ended_at.isoformat(),
            "team": None, "mine": len(mine), "total": len(rows)})
        throws.extend(report_throw(th, session_id=session.id, n=n, at=at, hand=session.hand)
                      for n, th, at in mine)
    return {"sessions": sessions, "throws": throws}


def report_throw_for_clip(repo, user_id: str, session_id: str, throw_id: str,
                          now: datetime, doc_for: DocFor) -> dict | None:
    """The report's record of one throw, when it is the person's own in their
    session; None otherwise (no such session, someone else's, not listed, or
    marked not theirs)."""
    session = repo.get_session(session_id)
    if session is None or session.user_id != user_id:
        return None
    _, mine = _mine(repo, session, now, doc_for)
    for n, th, at in mine:
        if th["id"] == throw_id:
            return report_throw(th, session_id=session.id, n=n, at=at, hand=session.hand)
    return None
