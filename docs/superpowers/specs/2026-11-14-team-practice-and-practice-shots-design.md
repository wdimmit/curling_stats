# Team practice and Practice shots

Date: 2026-11-14. Status: design, approved approach; nothing built.
Mockups: Design canvas https://claude.ai/artifact/VazfLbJ19uFQ92AgpzHDbh
(boards "C · Lines on the ice", "Practice shots page", "Team session: Start or
join", "Team session: assigning throws").

## Why

Two things the user asked for, which fit together:

1. **Team practice.** A team practising together starts one session as the
   team, and any throw in it can be assigned to any player on the team. Today
   each person starts their own session on the sheet and filters with "Your
   rocks" colour or "Not my throw" (service/practice.py, records.PracticeSession).
2. **Practice shots.** A per-player report of practice throws, "similar to My
   shots", whose point is **the slide/release distribution**: where a player's
   slide points and where the release sends the rock, against the broom, and how
   far the release moves the line from the slide (the set).

The report is the payoff of assigning: each player's assigned throws land in
their own report.

## What the user decided

- Practice and game rocks each have **their own report**. /shots (My shots)
  stays games only.
- The spread is drawn as **lines on the ice** (mockup C): a Slide panel and a
  Release panel, each fanning from the hack to the broom.
- A team session can be run on **one or many phones**, and **any of them can
  assign any rock** to a person.
- **Team members only**: a rock can only be assigned to a member of the team.
  Anyone else's rock is "Not ours"; a regular spare joins through the team's
  existing invite link.
- The report proposal (below) "looks good": its own page, session checklist,
  groups by turn, summary + chart + throw table, Me / teammates picker on the
  existing My shots sharing switch.
- **Approach 1** (below): one shared session.
- Order: the report first (useful on solo sessions today), team sessions second.

## Goals

- A player sees the spread of their slide and release lines across chosen
  practice sessions, split by in-turn / out-turn.
- A team can run one session together and say who threw each rock, from any
  member's phone, with those throws then counting as that player's.
- Turn (in/out) is right per thrower in a team session.

## Non-goals

- Guests or named non-members in a team session.
- Guessing the thrower: no default player, no rotation guess, no faces (the
  privacy page says nothing identifies people from their faces).
- Shot type (hit / draw / guard) for practice throws. Practice has none
  (game/classify.py needs the house change, which practice does not keep).
- Any change to My shots, the worker, or the pipeline. Everything the report
  needs is already in each throw of practice.json (practice/throws.py).
- Tracking who has a team session open. The mockup's "Open on Sam's, Jo's and
  your phone" is dropped: it would cost a write on every 3 s poll.

## Anti-goals (would be a failure even if it works)

- A throw landing silently in the wrong person's report. Unassigned throws in
  a team session count for nobody.
- A teammate seeing someone's **solo** practice without that person's opt-in.
- A team session that one phone can lock others out of, or that two phones
  fight over (assignments are simple last-write-wins fields, not locks).

## Constraints

- Practice runs only on the club's cameras, never during a league
  (practice.league_on). Who may start a session is unchanged: a validated or
  admin account, or a request from the club's IP (api.practice_start).
- Firestore: one equality (or array-contains) filter per query, sorted in
  memory, as firestore_repo does today; no composite index wanted.
- The privacy page binds later features: what is stored and who sees it must
  be updated in `static/privacy.html` in the same change.
- Measurements page lockstep rule: this design refines no measurement, so
  `/measurements` does not change. If the builder ends up changing how a figure
  is measured, the rule applies.
- Practice sessions made before 2026-10-31 (pipeline 2026.10.31.1) have no
  slide / release lines; their throws have only the final line.

## Approaches

1. **One shared session (picked).** A team session is one PracticeSession with
   `team_id` and a per-throw assignment map. Any current team member can open
   it, assign, see clips and end it. Each person's hand moves onto their
   account. The report is built in the browser like My shots: one request
   returns the person's practice throws already cut down to theirs. Cost: every
   "is this your session?" check (session page, clips, My practice, sensor
   timings) learns "or your team's session".
2. **A session per player.** Starting as a team makes a linked session for
   every member; assigning to Sam keeps the throw in Sam's and hides it in
   everyone else's. Every per-person path works unchanged, but each tap writes
   up to four records, the copies can drift, and members who never came get a
   session in their list.
3. **Precomputed per-player throw records** (dropped). A second copy of every
   throw kept in step with reprocessing and worker republishes, for speed a
   team's practice volume does not need.

## Design

### Part 1: Practice shots report

**Page.** `/practice/shots` (served by the practice page bundle, like
/practice/session/ID), header link "Practice shots" next to "My practice" and
"My shots". Heading "Practice shots"; one line saying game rocks are on My
shots. Layout as the "Practice shots page" board, with chart C in the dashed
box.

**Whose.** A "Me · Sam · Jo" picker when teammates share, exactly as My shots
does it (`shots_sharing`, `shares_shots_with`, `User.share_shots`):
`/practice/shots?player=<uid>`. The same switch now covers practice; its
wording on My shots changes to say so ("your shots in games and practice").

**API.**
- `GET /api/me/practice/throws` and `GET /api/players/{uid}/practice/throws`
  (the second checked with `shares_shots_with`, 404 otherwise, like the plays
  twins). Same body:
  ```
  { "sessions": [ {id, sheet, started_at, ended_at, team: {id, name} | null,
                   mine: <count of this person's throws>, total: <throws shown>} ],
    "throws":   [ {session_id, id, n, released_at, hand, curl, split_s, spin,
                   arrived, rest, clip,
                   line: {miss_m, side, final_refused?, release?, slide,
                          release_line, set}} ] }
  ```
  `n` is the throw's number as its session page numbers it. `hand` is the
  thrower's hand for this throw (below). The record is trimmed: no `track`,
  `delivery`, `overlay` or `start`.
- Each watch's practice.json is read once per request, as `/api/me/practice`
  does. Sessions: the person's 50 newest of each kind (own, team) by
  `started_at`, as `sessions_for_user` caps today.

**Which throws are a person's.**
- In their own solo session: the throws `throw_count` counts today (in the
  window, not placed, not hidden, the colour rule applied).
- In a team session (Part 2): the throws assigned to them and not hidden.
- A throw is one throw however many sessions saw it: deduplicate by
  `(watch_id, throw id)`.
- **A team session governs the throws in its window.** When a session of one
  of the person's own teams ran on the same watch, every throw released inside
  that team session's window is the person's only if the team session assigns
  it to them. An unassigned throw, one assigned to someone else, or one the
  team called "Not ours" is not theirs, even though their solo session's
  window holds it. Only the person's own teams count (they cannot see anyone
  else's). This rule applies wherever a person's throws are counted: the
  report, the counts on My practice, and the solo session page, which shows
  such throws muted like hidden ones with "In Super 26/27's session".
- Starting or joining a team session stops the person's own active solo
  session on that sheet (end reason "stop"), so the overlap is the rare case
  of a member who never opened the team session.

**Hand per throw.** Solo session: `session.hand`, as today. Team session: the
assignee's `User.hand` when the report is read (so fixing a hand later fixes
old throws), "right" when unset.

**Sessions checklist.** Every session that has at least one of the person's
throws, newest first: "Sat 11/14, 9:12 · Sheet 3 · Super 26/27 · 14 of 52
throws yours", or "Thu 11/12, 10:05 · Sheet 2 · 17 throws". Unticked sessions
are kept in localStorage under `curlchart:practice-off` (per viewed player,
`curlchart:practice-off:<uid>`, as `shots-off` does), so new sessions are in.

**Groups.** In-turn, Out-turn, Turn not known (no curl measured). Turn =
`turnText(curl, hand)` (core/practice.mjs). Each group is a card:
- heading and count;
- summary: Weight median (range), Slide typical, Release typical, Set typical,
  Rotation median rpm. Typical = the median at the broom, "On the broom"
  within `ON_M` (2 in), else `N" wide|narrow`. Set typical is the median
  `line.set.m`, worded as the card words it (`setParts`);
- chart C;
- "Every throw (N)" table: Throw (session date · n), Slide, Release, Final,
  Weight, Rotation, ▶ clip. Rows use the card's own figure words
  (`aimFigures`, `figureWords`).
- **Report clips** have their own routes,
  `GET /api/me/practice/throws/{session_id}/{throw_id}/clip` and the twin
  `GET /api/players/{uid}/practice/throws/{session_id}/{throw_id}/clip`. Each
  checks that the throw is in the report owner's set (the rules above), and the
  twin also checks `shares_shots_with`. So a player can always play their own
  throws' clips, including after leaving a team. A teammate reading a shared
  report can play the clips of exactly the throws that report shows, as My
  shots' shared clips work, whichever team's session the throw came from. The
  session page's clip route stays the session-access one.

**Chart C (lines on the ice).** As the board, at phone width, side by side
panels on desktop and phone alike:
- Two panels, Slide (navy, the delivery chart's "before" colour) and Release
  (gold, "after"). Hack at the bottom, broom at the top, the hack-to-broom
  line dashed up the middle. Both hog lines drawn faintly. Across is stretched
  (the board uses ×15; the builder picks a stretch that fits ±18 in at the
  broom) and says so in the caption.
- Every throw is drawn against **its own broom**: depth is normalised hack to
  broom, and across is the line's miss at the broom (`at_broom.miss_m`) for
  that line. Narrow on the left, wide on the right, in the frame of the
  throw's turn. In "Turn not known", sides are the thrower's left and right.
- Slide panel: a line per throw from the hack to its slide miss.
- Release panel: a line per throw from the release point to its release
  miss. The release point's depth is `line.release[1]` when read, else a fixed
  typical depth; it starts on that throw's slide line, which is drawn faintly
  up to it.
- The middle throw (median miss) is drawn bold in each panel. A tick ruler at
  the broom (12 in each side) and a green on-the-broom patch (±2 in).
- Under each panel: typical and "half <lo>–<hi>" (quartiles). Under both: the
  set, typical and range.
- Throws without a slide line (older sessions, or a slide not shown) are left
  out of the Slide panel and counted in a note; they still draw in Release if
  they have one.

### Part 2: Team sessions

**Records.**
- `PracticeSession` gains:
  - `team_id: str | None` (None = a solo session, exactly as today);
  - `assigned: dict` = `{throw_id: {"to": uid, "by": uid}}`;
  - `players: list` = the distinct `to` uids, kept in step with `assigned`, so
    a person's report finds team sessions with one array-contains query.
  `user_id` stays the person who started it; `hand` is unused for a team
  session. `hidden` / `kept` / `color` keep their meaning for the whole team
  ("Not ours", "Ours after all", the team's colour).
- `User.hand: str | None` ("right" | "left"). Set by `PUT /api/me/hand`; a solo
  Start also saves the hand it was given. The page's localStorage hand stays as
  the solo Start's first guess.
- Repo: `sessions_for_team(team_id, limit)` and
  `sessions_with_player(uid, limit)`, both single-filter queries sorted in
  memory (memory repo and Firestore repo).

**Access.** `my_session` becomes "the person's own session, or a team session
of a team they are on now". It guards read, colour, stop, hide and clip, as
today. Anyone else gets the same 404. Note the starter's own team sessions
also match today's `user_id` lookups (`sessions_for_user`, the owner check,
`session_for`): every place that means "solo sessions" must filter
`team_id is None`, and every place that means "sessions I may open" must add
the team ones. The report reaches a team session through
`players` instead, so a player's own assigned throws stay in their report after
they leave the team; the session page itself does not.

**Start.** `POST /api/practice/sessions` accepts `team_id`. The starter must be
on the team (403 otherwise); the camera rule and rate limit apply to the
starter as today. If the team already has an active session on that sheet, the
answer is that session (join), with no new one made. A person's own solo
session on the same sheet may run alongside; the report's deduplication covers
it.

**Assign.** `PATCH /api/practice/sessions/{id}/throws/{tid}` takes
`{"player": uid | null}` on a team session (422 on a solo one). `uid` must be
a current member of the team; the throw must be in the session's window.
Last write wins, with a new per-person rate limit (hides have none today).
Body `{"hidden": ...}` keeps its current meaning. Throw ids contain a dot
(`t_1234.5`), so a per-throw Firestore update needs a quoted field path, or
the whole `assigned` map is written at once.

**Session view.** For a team session, `session_view` adds `team: {id, name,
members: [{id, name, hand}]}` and, per throw, `player: {id, name} | null`,
`assigned_by: name | null` and `hand` (the assignee's, for the Turn column).
`/api/me/practice` lists the person's team sessions too, with `team` and
"N of M throws yours".

**Page.**
- Sheet page, no session running: the Start card's "Practise as" offers Just
  me and each of the person's teams. Choosing a team shows its players with
  their hands ("Jo left · Alex not set (right)"); a person changes only their
  own hand, here or on the solo card.
- Sheet page, the person's team has an active session there: a Join card
  ("Super 26/27 is practising on sheet 3 · started by Sam at 9:12 · 14 throws
  so far", Join) instead of Start.
- Session page (team): heading "Sheet 3 · Super 26/27". The throw card gains
  "Who threw it?" with one 44 px button per member (the assigned one filled),
  a line "Jo throws left-handed, so this is Jo's in-turn. Set by Sam.", and
  "Not ours" in place of "Not my throw". The table gains a Player column;
  unassigned rows show a "Who?" button that brings the throw up on the card.
  Above the table: "N throws have no player yet · they stay out of everyone's
  report".
- Others' assignments appear on the next 3 s poll.

**Sensor timings belong to the sheet (user, 2026-11-14).** "Sensor data
should be applied to all rocks it can be on a sheet." Today a timing is kept
on the pusher's session and pairs only with that session's throws
(`add_timing`, `match_timings`). It changes to:
- A push still needs a session of the pusher's holding the time, solo or a
  team session of a team they are on now (`session_for` gains the team ones).
  That session says which sheet. The timing keeps its `session_id` and gains
  `watch_id`: the sheet's watch it was timed on.
- A timing pairs with **any throw on that watch** it matches by time (the
  same hog-line rule and `MATCH_S`), whoever threw it and whatever session
  shows it. Every session whose window holds the throw, solo or team, anyone's,
  shows that pairing on the throw. The report shows it wherever the throw
  appears.
- Unpaired timings show as "Sensor only" rows in every session on the watch
  whose window holds them. `has_sensors` is true for a session when any timing
  on its watch falls in its window.
- Pairing stays one throw to at most one timing. When two apps time the same
  rock, the closest timing is shown on the throw and the other is dropped,
  not listed as "Sensor only".
- Timings saved before this change have no `watch_id`: read it through their
  session.
- Repo: `timings_for_watch(watch_id)`.

This applies to solo sessions as much as team ones (two partners in their
own sessions on one sheet both see one app's timings), so it ships in Part 2
but is not limited to team sessions.

**Ending.** Unchanged clocks (stop, 15 min idle, 3 h, league, stream ended).
Any member can stop it; stopping ends it for everyone.

### Privacy page and wording (same change as each part)

- Part 1: My shots' sharing switch now also shares Practice shots; say so on
  the switch and in privacy.html ("Your shots").
- Part 2: privacy.html says a team session, its throws and clips are seen by
  everyone on the team; that it keeps who threw each rock in it and who said
  so; that a person's throwing hand is kept on their account; and that sensor
  timings an app sends are shown with the rocks they time on that sheet, to
  anyone whose session or report shows those rocks.

### Phasing and deploy

1. Part 1 on its own branch: the report on solo sessions, `User.hand` saved by
   a solo Start, the switch wording and privacy text. API and site only.
2. Part 2: team sessions, assignment, access, sensors, the report reading
   assigned throws, privacy text. API and site only.

Neither part touches the worker; each deploys as an API deploy. Confirm no
Firestore index is needed (single-field equality and array-contains are
automatic).

## Testing

- Service: which throws are a person's (solo, team, dedup, assignment
  overriding a solo session, hidden, colour); the access matrix for every team
  route (starter, member, former member, stranger → 404); start-as-join;
  assign validation (non-member, solo session, out-of-window throw); the
  report endpoints and the teammate twin with sharing on and off; sensor
  timings on the sheet (one app's timing shown in two people's solo sessions
  and in a team session on the same watch; two apps timing one rock; an old
  timing without `watch_id`).
- Core JS (pure, in core/, tested the way test_practice_js.py tests
  core/practice.mjs): grouping by turn, summaries and wording, chart C
  geometry (normalised depth, own-broom across, release start on the slide
  line, missing slide).
- Browser: the signed-in phone check at 390×844 (fake Firebase via CDP) for the
  report and for a two-member team session, both members' views.

## Calls I made (for the user to check)

- `/practice/shots` as the route and "Practice shots" as the name.
- No "who has it open" on a team session (cost of a write per poll).
- A team session governs the throws in its window: an overlapping solo
  session of a member gets only what the team assigns to them. Starting or
  joining a team session stops your own solo session on that sheet.
- Report clips are checked against the report owner's throws, so former
  members keep their own clips and a shared report plays exactly what it
  shows.
- When two apps time the same rock, the closest timing shows and the other is
  dropped.
- Hand read from the account when the report is read, so later fixes apply to
  old throws; unset counts as right-handed.
- A player keeps their assigned throws in their report after leaving the
  team; the session page itself needs current membership.
- Sensor timings belong to the sheet (the user's rule, above): a timing pairs
  with any throw on its watch, whoever threw it.
- One active team session per team per sheet; a second Start joins it.
- Existing My shots sharers now share practice too, with the switch's wording
  and the privacy page saying so.

## Left to the builder

- Exact stretch factor, panel sizes and desktop layout of chart C.
- Where the hand is set besides the Start cards, if anywhere.
- Rate-limit numbers for assignment.
- Payload trimming details beyond the fields listed.
- Copy wording beyond what is quoted here.
