# Rock impact: expected score and win probability per rock

Date: 2026-12-09. Status: design, awaiting approval.

## Intent

The owner wants to find the most interesting parts of a game to review. That
means the rocks that changed the most. Each rock is scored by how far it moved
the expected result: first the expected end score (A), then the chance of
winning the game (B). The output is a ranked list of rocks for each game, each
one linking straight to its spot in the video.

The owner reads it to decide what to rewatch. Nobody else reads it, and it is
not a site feature yet.

## Goals

- **A, expected end score.** For every state of an end (after rock *k*, k = 0..16),
  a probability distribution over how the end finishes for the hammer team,
  and its mean. A rock's impact is the change in that mean from the state
  before the rock to the state after it, taken from the throwing team's side.
- **B, win probability.** Combine A's distribution with the score, the ends
  left and the hammer to give the chance each team wins. A rock's impact is the
  change in win probability, again from the throwing team's side.
- **Review list.** For each game, the top rocks by |ΔWP| and the top rocks by
  |ΔE|. Each row shows end, rock number, thrower position, colour, shot type,
  ΔE, ΔWP and the score before and after, plus a deep link
  `https://curling.dimmit.net/g/<source_id>/#e=<end>&s=<shot>`. Also one list
  across the whole corpus of the biggest swings.
- Build A first and check it before starting B.

## Non-goals

- No site UI, API endpoint or Firestore field in this round. A site version
  would be a later request.
- No player ratings or "who played best" from summed impacts.
- No shot recommendation (which shot should have been played).
- No doubles in v1. It has different rules (positioned stones, the power play,
  ten rocks an end) and only ~80 games, so it needs its own model. My call; it
  can follow.

## Anti-goals

- **Tracking errors at the top of the list.** A phantom stone or a missed one
  creates a large fake swing. If the top of a game's list is mostly misreads,
  the tool has failed, even if the model is sound. Rocks whose before or after
  state is untrustworthy (`missing`, `state_known: false`, a stone appearing of
  the colour that did not throw, low-confidence stones in the house) are
  flagged in the list and left out of the corpus-wide ranking.
- **A black box.** For any rock the owner can see why it scored: the features
  before and after (who is shot, how many counting, guards), not only a number.

## Data

- **Corpus.** Every ready fours game from the public catalogue (`GET
  /api/games`, paged with `before`), and each game's timeline from
  `/g/<source_id>/timeline.json`. That is the same route as
  `~/curling-work/similar-throws`. Fetch one at a time, because parallel
  fetches got 503s. Keep everything in `~/curling-work/rock-impact/` (durable;
  not /tmp, not the scratchpad). Fetch fresh copies: 95 of the 227 timelines
  cached there are an older schema. The catalogue lists 484 fours games.
- **State.** `ends[].shots[k].stones` is the sheet after rock *k*: colour and
  x/y in house metres (tee at 0,0). Measured y reaches about 4.5 m toward the
  hog line, so most guards are seen. Long guards near the hog line may not be.
  The state before rock 1 is empty.
- **Hammer.** `ends[].hammer`. Rocks left per side follows from *k* and the
  fours throwing order.
- **Result.** `ends[].score` (the board's). It is null in about 28% of ends
  (407 of 1,472). When it is null, use `detected_score` (read from the final
  stones). If that is missing too, drop the end from training. Almost no ends
  are recorded as blanks. The club board most likely places no card for a
  blank, so blanks should sit among the ends with no board reading. Confirm
  that before training, because blanks are a real outcome for the hammer team.
- **Which score is true (owner's decision, 2026-12-09).** The board is the
  truth where it was read. Of ~930 fours ends with both readings, the board
  and the stones disagree in 154 (17%); 77 are off by 2 or more.
  - **Disagreement of 2 or more:** the end is flagged and kept out of training
    and the corpus-wide list, but still shown, marked, in its game's list.
  - **No board reading (28% of ends):** the stones' `detected_score` stands in,
    both for the end and for the running score after it. Every rock it affects
    carries a flag: that end's rocks for A, and every later rock for B.
  - **Close count (owner's rule):** only for ends with no board reading,
    where the stones' score is standing in. If the scoring call in the final
    stones comes down to less than 5 inches (0.127 m) on our measurements,
    treat the end the same way as a disagreement of 2 or more. When the board
    was read, the board decides and a close count changes nothing. My call on
    what "comes down to" means:
    - the gap between the farthest counting stone and the opponent's
      nearest stone; or, with no opposing stone in the house,
    - the farthest counting stone's distance from the house edge; or
    - any stone of either colour within 5 in of the edge, either side, so it
      could be in or out.

    Distances use `distance_to_tee`, measured the way `in_house` is.
- **Game context for B.** The score before each end comes from the ends before
  it, using the board where read and the stand-in above where not. The
  timeline's own `final` is null in most games, and its running score goes
  null after the first unread end, so don't rely on either. The game's length is the number of ends
  actually played. Real games have time limits and concessions, so the planned
  length isn't known, and in hindsight the ends actually played is the
  practical stand-in. A conceded game ends where it ended.

## Approaches considered

1. **Features + a small learned model for A, then a dynamic-programming win
   probability for B.** *Chosen by the owner (A then B).* Explainable, fits
   ~20k states, and B comes cheaply from A's distribution.
2. **A alone.** Simpler, but ranks a 1st-end swing the same as one in a tied
   last end, which is not what review wants.
3. **Simulating shot outcomes with the hit simulator.** Dropped: far more work,
   and it doesn't rank better for review.

## Design

### A: expected end score

- **Unit of data:** one row per (end, k) for k = 0..15, the state before rock
  k+1. Label: the end's result for the hammer team, clipped to −3..+4 (eight
  classes; blank = 0). The state after rock 16 is terminal: its value is the
  actual result, not a prediction.
- **Features (hammer-team-relative):** rocks thrown *k*; signed counting
  stones (+ for hammer, capped at ±4); shot stone's distance to the tee;
  hammer and non-hammer stones in the house; centre guards and corner guards
  for each side; whether the free guard zone still applies (fours: before the
  6th rock); whether the next rock is the hammer team's. The builder can add
  features. Each one must be something a curler would name.
- **Model:** a multinomial classifier over the eight classes, giving a full
  distribution. Gradient-boosted trees or multinomial logistic regression,
  whichever cross-validates better. The system scikit-learn on this box is
  broken (numpy ABI mismatch), so use a venv or a small numpy implementation.
  The builder decides which.
- **Validation:** cross-validation grouped by game; log-loss against a
  baseline that knows only *k* and the hammer; a calibration check of mean
  predicted against actual by bucket. The owner looks at a handful of ends
  with the values printed shot by shot before B starts.
- **Impact:** ΔE(rock k+1) = E[after] − E[before], negated when the non-hammer
  team threw it.

### B: win probability

- **End-start table:** P(end result | hammer) from all ends (as A at k = 0).
- **Win probability before an end:** WP(score diff, ends left, who has hammer),
  computed by recursion over the end-start table. Hammer passes to the team
  that didn't score; a blank keeps hammer with the same team (fours). A tie
  after the last end goes to an extra end, capped at a few. Doubles is out of
  scope.
- **Mid-end WP:** sum over A's distribution at state *k* of P(result) ×
  WP(new diff, ends left − 1, next hammer).
- **Impact:** ΔWP for the throwing team.

### Review list

- `rank.py <source_id | all>` writes markdown (and JSON beside it) to
  `~/curling-work/rock-impact/out/`: per game, the top 5 by |ΔWP| and the
  top 5 by |ΔE|, with flags, and a corpus-wide top 50.

## Where the code goes

- Scripts in `scripts/impact/` in the repo (fetch, features, train, wp, rank),
  committed like the other research kits under `scripts/`. Corpus, models and
  outputs go in `~/curling-work/rock-impact/`.
- Unit tests for feature extraction and the WP recursion only. The full test
  suite OOMs on this box, so run just those test files.
- Commit only this work's files, because others share the checkout. Main has
  unrelated uncommitted changes.

## Left to the builder

- Exact feature set beyond the ones named, model family, and any
  hyperparameters.
- Thresholds for the untrustworthy-state flag.
- Extra-end cap and how to handle the rare game with an unknown first hammer.
- Report formatting.
