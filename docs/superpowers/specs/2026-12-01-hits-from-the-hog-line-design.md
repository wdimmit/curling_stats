# Hits thrown from the hog line (short design)

Approved by the user 12/01 ("looks good"). Page: the hit simulator, `/hits/try`.

## Intent

The user, 12/01: "We should show the rock coming all the way in from the hog line, not just the
impact." A player trying a shot should see it as it would be thrown: the rock sliding in from the
hog line along its curl, into the stone it hits. Today a hit appears at the contact point and plays
from there, which hides the approach.

## How it works today

- `planThrow` (frontend/core/hitsim-throw.mjs) puts the thrown stone at the contact, with its speed
  from the weight map and its heading from the fitted contact heading. `backAlong` runs that stone
  backwards through the ice to the hog line: that is the dashed approach line the page draws, and
  `plan.start` is its state at the hog line. `blockedBy` is the first other stone the approach
  touches.
- `throwAndRun` plays from the contact, or from `plan.start` only with `{anyway: true}` on a blocked
  approach. The page greys out Throw when the approach is blocked and offers "Throw anyway".
- Draws already start at the hog line (`throwDraw`).

## Change

- Every hit is played from the hog line: `throwAndRun` always adds the thrown stone at `plan.start`.
  The `anyway` option goes.
- A blocked approach plays the way it would really go: the rock hits the ringed stone first. Throw is
  always enabled for a valid hit; the "Throw anyway" button goes. The prompt for a blocked line
  becomes "How much rock: N%. Another stone is in the way (ringed): thrown, it hits that stone
  first." (wording is my call).
- "Try this shot" replays from a game get the approach too (they use the same Throw).
- Draws, the controls, the dashed approach line before a throw, and the hit check are unchanged.

## Evidence

A probe over 140 hits (splits 7.5-11.5 s, in- and out-turn, impact angles from full to thin, both
sides of a target off the centre line), live params: run from `plan.start`, every stone finishes
within 3 mm of the run from the contact (median 0.4 mm), so the contact the hit check measured is
the one the page plays. It costs about 1 ms per throw. Replays get 2-4 s longer.

## Approaches

- **A. Play from the hog-line start the engine already computes (picked).** The approach is the
  backwards run from the checked contact, so the contact, cut and outcome stay what the hit check
  measured; guards in the way get hit for real.
- B. Run forward from the hog line with the draw's hog heading, aiming the line at the contact
  point. The contact heading would then come from the hog-line heading fit plus the curl, not the
  contact heading the hits were checked on, so the checked accuracy would no longer apply as is.
- C. Draw the approach as animation only, then play from the contact. A rock would slide through a
  guard in the way, which a player would rightly call wrong.

## Goals, non-goals, anti-goals

- Goal: every hit's replay shows the rock from the hog line in.
- Non-goals: changing how hits are aimed (target, impact point, weight, turn), the draw mode, the
  fits or the checks; a slow-motion or speed control.
- Anti-goal: a replay whose contact differs from the planned one (the probe bounds it at 3 mm; a
  test pins it).

## Left to the builder

- Tests: `throwAndRun` always starts the thrown stone at the hog line (the first frame's shooter
  y = 6.401) and ends within a few mm of a run from the contact; a blocked line plays off the
  blocker; the old `anyway` test is replaced.
- This supersedes the hit simulator design's "Blocked approach" behaviour
  (docs/superpowers/specs/2026-11-30-hit-simulator-design.md): note it there.
- Rebuild and commit the bundles.
