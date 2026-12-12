# Board handicap ("H") cards: design

**Asked:** 2026-12-12. The user said Friday night's "H" card was "messing us up". They approved the fix: teach the card model an H, read it as a starting score, and show it on the site.

## Intent

The Friday Evening League has handicapped games. The scorekeeper hangs an "H" card on a team's row at the slot equal to its starting score. Example: a red H at slot 3 means red starts on 3, and red's end-1 card at slot 4 means red scored 1.

The card model only knows 1-9. It reads the H as a "1" just under `MIN_CONFIDENCE`. One unreadable card makes `per_end_from_cards` reject the whole board, so 27 of the 36 Friday games from 11/06 to 12/11 have no board scores, or only end 1. Clips from 11/20 Sheet 2 and 12/11 Sheet 3 confirm it. When the H is counted as the start, those boards match the stones.

## Goals

- Read the H card with the model, as a tenth class. This follows the user's standing preference for model fixes over rules.
- Treat an H as that team's starting score:
  - per-end scores count from it;
  - running totals and the final include it, since that's what the board shows.
- Show the handicap on the chart: an "H" column before end 1 in the score table.
- Carry the handicap into the rock-impact win probabilities, on branch `rock-impact`.

## Non-goals

- Deploying or reprocessing. Both come later, after the user sees the test results.
- Entering handicaps by hand on the site.
- Any league-specific rule.

## Approaches considered

1. **H class in the card model, plus H-aware arithmetic.** Chosen. The model says what the card is, and the board's own rules place it.
2. **Rule: an unreadable lowest card on a row is a handicap.** Rejected. It's a guess that would also swallow genuine misreads, and the user prefers model fixes.
3. **Keep the readable cards when one card fails.** Not needed for these games: the H was the only failure. It stays a separate idea.

## Decisions

- **Class value.** `digits.HANDICAP = 0`: the H is "end 0", the total before end 1. `LABELS` becomes `(1..9, 0)`. Card sets store the label as the string `"H"`, and the loaders map it to 0.
- **Rules for `per_end_from_cards`:**
  - at most one H per row, and it must be that row's lowest card (a `ScoreboardError` otherwise);
  - H is not an end, so it is outside the duplicate-end check;
  - that team's `prev` starts at the H slot.
- **`BoardScores.handicap`** is `{"red": n, "yellow": n}`, zeros when there is none. The scoreboard block carries `"handicap"`.
- **Timeline.**
  - `build_game(..., handicap=None)` starts `running` at the handicap.
  - The game gets `"handicap"`: the dict, or None when there is no H.
  - `final` still comes from the board, so it already includes the handicap.
  - Board-vs-detection agreement compares the board final minus the handicap.
  - `trim_to_start` and `apply_entered_scores` rebuild with the block's handicap.
- **Data.**
  - New set `datasets/board-cards-friday`, harvested from the five cached 12/11 Friday videos with `scripts/cards2627/harvest.py`.
  - Labels: the shipped model where it is confident, as in the October pass; H cards marked by hand from a contact sheet.
  - The 11/20 Sheet 2 clips, from another night, are held out as the H test set.
- **Gate.** The retrained model must:
  - keep the October gate's digit accuracy and wrong-read count on the existing sets;
  - read the held-out 11/20 H cards at 0.9999;
  - not raise any card from another night to H.

## Left to the builder

The exact training mix, H augmentation, and fold layout.
