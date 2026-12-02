# Phone pass and the rock slider (short design)

Page: the hit simulator, `/hits/try`. The user picked A from the mockups 12/02 ("A looks good";
mockups at https://claude.ai/artifact/4CG5oBub3ge4SReQUBfMkE, built on the live engine).

## Intent

The user, 12/02: "the phone UI isn't great. It's hard to scroll", and "both desktop and phone need a
refinement to allow fine adjustments of the impact point more easily."

- **Scrolling.** In set-up the sheet takes every touch (`touch-action: none`), so a swipe that
  starts on it doesn't scroll the page. On a 390 px phone the sheet is about 585 px tall, most of the
  screen, so the only places to scroll are the thin strips beside it. Throw is above the sheet and
  weight and turn are below it, so each change means crossing the sheet twice.
- **Fine aim.** The strike point is set by where you tap around the target. A stone is about 18 px
  across on a phone and 24 px on a desktop, so a 1 px slip moves the point about 3°.

## Approaches (the user picked A)

- **A. A "how much rock" slider with ‹ › steps (picked).** One row, exact on any screen. It uses
  the "how much rock" wording the prompt already shows, and it doesn't need a touch on the sheet,
  where touches on a phone compete with scrolling.
- B. Drag the strike point like a lever: the farther out you pull, the finer it moves. It adds no
  controls, but nothing on screen shows that it's there.
- C. A close-up of the target to drag the point in. It's the most visual, but on a phone it costs
  about 100 px of the pinned bar.

## Design

### The rock slider (hit mode, phone and desktop)

- A slider for how much of the target the thrown stone covers, and on which side. Its left end is
  thin on the target's left side, the middle is a full hit, and its right end is thin on the right
  side ("left" and "right" as the thrower sees them, which is also left and right on screen). It runs
  from 99 % on one side through 100 % to 99 % on the other, in 1 % steps.
- ‹ and › buttons either side move it 1 %. On a desktop the arrow keys move it too, since it's a
  native range input. Tick labels under it: "thin · left", "full", "right · thin".
- Tapping around the target still sets the point; the slider follows it. Picking a target still
  starts at a full hit on the up-sheet side, as now.
- The prompt names the side: "How much rock: 74%, on its left side." A full hit reads "How much
  rock: 100% (full)." The hint becomes "Tap around the target for a rough pick, then fine-tune with
  ‹ ›." (wording is my call).
- 1 % of rock is 0.6–0.9° of cut between a full hit and 25 % rock, about 1.8° at 5 %, and about
  4° at the thinnest 1 %. Nothing finer than 1 % is offered.
- With no target, the slider is disabled but stays in place, so the sheet doesn't move.
- **When the weight, turn or spin changes, the rock % and side stay, and the strike point turns
  with the line** (my call). Today the point stays fixed on the stone and the % drifts: an
  in-turn/out-turn switch moves it a few %. With a slider that would make the slider jump on its own.
  A point on the far side (the "can't reach that side" case) turns with the line too.

### The phone layout (PHONE_QUERY, as now)

- **Swipes scroll.** A swipe that starts on bare ice scrolls the page. Only a press that starts on
  a stone (or, in draw mode, the draw target) is grabbed, and that one never scrolls. Taps act as
  now. Mouse behaviour is unchanged.
- **A bar pinned to the bottom of the screen holds Throw.** In hit mode it also holds the readout
  ("74% rock · left side", plus "· a stone is in the way" when blocked, or a short reason when the
  hit can't be thrown) and the ‹ slider › row beside Throw. In draw mode it holds a short line
  about the draw and Throw. During a replay it holds Replay and Back to set-up, with "Coming in from
  the hog line…" until the replay ends. Then it shows the outcome ("Left play: …"), with the guard
  note when one applies.
- **The top row is the Hit | Draw switch and Clear.** The switch is disabled during a replay, as
  now. The "Back to the game" block, when there is one, stays above that row.
- The sheet's height is capped so that the whole sheet and the bar fit on the screen together.
  Throw and Replay scroll the sheet into view clear of the bar.
- The prompt stays above the sheet, and the controls stay below it.

### Desktop

- The layout is unchanged except for the rock slider row, which goes between the prompt and the
  sheet in hit mode (hidden in draw mode).

## Goals, non-goals, anti-goals

- Goals: a phone page that scrolls with an ordinary swipe; a strike point adjustable in 1 % steps on
  any screen; Throw reachable without scrolling back up.
- Non-goals: B's lever drag and C's close-up; draw aiming; the engine, the fits and the checks.
- Anti-goal: a swipe that moves a stone or the aim when it was meant to scroll, or a drag on a stone
  that scrolls the page instead.

## Checking it works

- Unit tests on the rock ↔ strike-point conversion:
  - it round-trips at every 1 % step;
  - it agrees with `planThrow`'s `rockCovered`;
  - a negative value strikes the left side;
  - a change of weight or turn keeps the rock % and side.
- Headless Chrome at 390×844 with touch:
  - a swipe on bare ice scrolls the page;
  - a drag on a stone moves it without scrolling;
  - ‹ and › step 1 %;
  - Throw in the bar plays the shot, and the outcome shows in the bar.
- Headless Chrome at desktop size: the slider row works and the arrow keys step it.
- The user's Firefox for Android after deploy. Headless Chrome isn't Firefox, and the scroll and grab
  rule depends on the browser honouring `preventDefault` on `touchstart`.

## Left to the builder

- Where the rock ↔ strike-point conversion lives (a pure helper beside the other page helpers in
  core/hitsim-ui.mjs) and what it's called.
- The bar's exact look, within the mockup's.
- Rebuild and commit the bundles.
