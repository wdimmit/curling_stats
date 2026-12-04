# One rock, three lines on My shots (design)

Page: My shots, `/shots` (and a teammate's, `/shots?player=<uid>`). The user picked approach A on
12/04, from the phone mockup at https://claude.ai/artifact/JUtd5YMkFmDc1rZTcHy2Vf (version 3). The
earlier desktop mockups (A–E) are at https://claude.ai/artifact/Vz7nf6W1jdpMxzqTYxdGbJ. This design
builds their D.

## Intent

The user, 12/02: "see if we can come up with some improved charts that help separate the
contribution of slide and release". The charts are for two jobs: "deciding what to practise" and
"explaining a miss to a teammate". Of the mockups, the user chose D ("I like D"), then asked for it
on a phone. Two more asks came from the mockup review:

- "I do also want to see the existing distribution for each turn also".
- "I want to be able to toggle to the line chart from the dot chart also (of all shots)".

The user also said "Don't need the share button though".

Since 10/31 (schema 10) each rock can carry three lines, each read where it reaches the skip's broom:

- the **slide line** (from 2.74 m before the release to the release);
- the **release line** (the first 9 ft after the release);
- the **final line** (6.4–9.14 m).

On /shots today a rock's row shows the three as words ("2 ft 7 in wide") but never side by side. So a
player can't see how much of a miss came from the slide, how much the hand moved it at the release
(the set), and how much came after the release. "After the release" is the early curl, always
narrow, plus any sweeping before the hog.

On the user's own rocks, the release takes back about 43 % of a slide miss but adds about ±8 in of
its own. A player can only see that rock by rock if the three lines sit together.

## Goals

- From any rock row on /shots, one tap opens **the rock**: the sentence, the three numbers and the
  picture. On a phone all of it fits on the first screen, so a screenshot explains the miss.
- Under the rock, that rock among the rest of its turn group, in today's two charts (dots at the
  broom, and deliveries) behind one switch.
- On a phone, each turn group's two charts on /shots sit behind the same switch instead of stacked.

## Non-goals

- No share button and no generated image. The user said no.
- No new measurement. The rock view only shows `slide_m`, `release_m`, `miss_m`, `split_s` and the
  path, which `lineNumbers` and `aimFrame` already give. /measurements doesn't change.
- No server, API, pipeline or reprocess work. Everything comes from the rows /shots already loads.
- Not on the Practice shots report, the game page, or the viewer.
- Mockups A, B, C and E (the practise-first charts and the Set column) aren't part of this design.

## Anti-goals

- Don't make a rock's numbers disagree with its row, its game page or today's charts. They come from
  the same `nums` and `figures`.
- Don't slow /shots down. Opening a rock fetches nothing.
- Don't change what today's charts show, on a desktop or a phone. The switch only chooses which one
  is visible.

## Approaches (the user picked A)

- **A. The rock opens over My shots (picked).** Lines opens a rock view on top of the page,
  full-screen on a phone, from rows already in memory. Swiping steps through the turn group's rocks.
  The address gets a hash, so Back closes it and a link reopens it. The view can only be reached
  from /shots.
- B. A separate page per rock. The link is cleaner, but the page has to fetch the plays and every
  game's timeline again before it shows anything, which takes seconds. Swiping would need the group
  and the order carried in the address.
- C. Open under the row, as ▶ Clip does. This is the least new navigation, but it can't be one
  screen or take a swipe, and it pushes the list down.

## Design

### Entry: a Lines button on the row

- Every rock row that can be drawn gets a **Lines** button beside ▶ Clip and Watch ↗, on a desktop
  and a phone. On a phone the three share the row, as Clip and Watch do now.
  - A rock can be drawn when it has numbers for `slide_m`, `release_m` and `miss_m` and its turn is
    known.
  - Rocks from games charted before Oct 31 have no slide or release line, so they get no Lines
    button.
- The button holds a small picture of the three: a dashed broom tick with the slide (blue), release
  (orange) and final (aqua) dots on one line, in the thrower's frame.

### The rock view

It opens over the page: full-screen under 640 px, and on a wider screen a panel about 880 px wide
over a dimmed page. From the top:

1. **A bar** with ‹ My shots (close), then ‹ "2 of 47" ›.
   - The count runs over the drawable rocks of this turn group, in the group's order, under the
     page's current game and starred filters.
   - On a phone a sideways swipe steps too. On a desktop, ← → step and Esc closes.
2. **The title:** "End 2 · Rock 13". Under it: "Nov 29 v Hartung · Skip · Guard, in-turn".
3. **The sentence.** It follows the row on whether the hand moved the line (the user, 12/04: "The
   first option, note the error"). The set counts only when the row's does (`set_shown`: the move is
   more than twice its standard error), and the error is always given.
   - **Set shown:** "The slide was aimed **4 ft 6 in wide**. Your release moved it 2 ft 2 in
     narrower (± 7 in), closer to the broom, to **2 ft 4 in wide**. Past the hog it read **11 in
     wide**: the early curl moved it 1 ft 5 in narrower."
   - **Set not shown:** "The slide was aimed **1 ft 2 in wide**. The release read **9 in wide**, too
     close to the slide's to tell apart (the cameras' error here is ± 7 in). Past the hog it read
     **4 in wide**: the early curl moved it 5 in narrower."
   - The ± figure is twice the set's standard error (`set.se_m` from the document, the bar the set
     has to clear), to the inch.
   - Each of the three figures is underlined in its line's colour; the text itself stays in the ink
     colour.
   - "closer to" or "further from the broom" only shows on a shown set that changed the distance
     from the broom by more than 2 in.
4. **Three numbers:** Slide, Release, Final, each with a coloured dot.
   - The words under them: "where you aimed", then "hand 2 ft 2 in narrower ± 7 in" (or "within
     ± 7 in of the slide" when the set isn't shown), then "curl 1 ft 5 in narrower".
   - Tapping one fades the other two lines in the picture; tapping it again clears that.
5. **A panel with a switch,** From above | Step by step. It opens on From above. On a desktop the
   two sit side by side with no switch, as in desktop D.
   - **From above:** hack at the foot, broom at the top, as seen from the hack.
     - It shows the tracked path (grey), the release point ("let go"), and the slide, release and
       final lines running to their points at the broom.
     - The lines are labelled above the broom, pushed apart where they would touch.
     - Across is stretched per rock so the lines show apart. The caption gives the stretch ("Across
       is stretched 19×").
   - **Step by step:** three bars down the page.
     - Slide: from the broom to the slide line.
     - Set: from the slide line to the release line.
     - After release: from the release line to the final line.
     - Each bar is labelled ("aimed 4 ft 6 in wide", "hand: 2 ft 2 in narrower ± 7 in", "curl: 1 ft
       5 in narrower"), with a foot scale and "broom" at 0.
     - The Set bar carries a faint band of ± the error around the release end. When the set isn't
       shown, the bar is drawn faint and labelled "hand: within ± 7 in, can't tell".
6. **A caption** for the panel, then the actions **▶ Clip** (when the rock has a clip, playing as
   the row's does) and **Watch ↗**, pinned to the foot on a phone.
7. **Among your \<group\>** (for example "Among your in-turn draws"), under the panel. On a phone
   it's below the fold.
   - The switch **At the broom | Deliveries** comes first.
   - **At the broom** is today's dot chart (`missScatter`), with every rock of the group dimmed. This
     rock sits on its own row (its split) as three coloured dots joined by a line.
     - A second switch, **Final | Release | Slide**, chooses which line every rock's dot shows. Final
       is today's chart. This rock's dot for the chosen line is ringed.
     - A line of text above it gives the group's middle and spread, then where this rock sits. For
       example: "Your final line on in-turn draws sits 8 in wide in the middle, two-thirds within
       ± 9 in. This rock's: 11 in wide. 13 of your 48 were wider."
     - The middle is the median and the spread one standard deviation. The count of rocks with that
       line is shown, not assumed.
   - **Deliveries** is today's delivery chart (`deliveryOverlay`), with every other rock's path
     dimmed.
     - This rock's path is drawn in black, with an orange dot at the release.
     - Its slide, release and final lines are drawn as far as the chart reaches, heading for their
       points at the broom.
     - The Final | Release | Slide switch hides here.

All of it is drawn in the thrower's frame (+ right), as today's charts are. Wide sits on the left
for an in-turn and on the right for an out-turn, and every chart labels its sides. This differs
from desktop mockup D, which always put wide on the left; the phone mockup changed it and the user
approved that version.

### The group charts on a phone

- Under 700 px, where `.shotgrp-charts` stacks the two charts today, each group gets an **At the
  broom | Deliveries** switch over a single chart.
- It opens on At the broom. The choice is page-wide and isn't remembered.
- From 700 px up, the two charts stay side by side with no switch, as now.

### Address and Back

- Opening a rock pushes a history entry with a hash naming the rock (its `key`), for example
  `#rock=<key>`. Stepping replaces that entry, so Back closes the view instead of walking back
  through rocks.
- Opening /shots with that hash opens the rock once the rows have loaded. If the rock isn't among
  the loaded rows (filtered out, or not yours), the page opens as usual.
- A hash without `rock=` leaves the page as it is.

### A teammate's shots

- On `/shots?player=<uid>` the view works the same and read-only.
- The sentence drops "Your", for example "The release moved it…", and the section title reads "Among
  their in-turn draws".

## Constraints

- **Mirrored rocks.** For each turn group, `shotGroups` redraws some rocks mirrored (`framed`):
  rocks that curled against the group's way, so the whole group reads the same way round. Today that
  flips `miss_m` and the path, but not `slide_m` or `release_m`.
  - The rock view and its charts need all three lines and the path in the same frame.
  - Either `framed` also flips `slide_m` and `release_m`, or the rock view frames them itself.
  - A test should cover a mirrored rock.
- **Units and signs.** `nums` are metres, + to the thrower's right in the rock's own frame. The
  wording turns them into narrow and wide by the rock's turn, as `lineFigures` does. The sentence
  and the numbers must say the same as the row's Slide, Release and Final figures, to the inch.
- **Arithmetic that adds up (my call, 12/04).** The hand and curl amounts are the differences of the
  rounded figures as shown, so a screenshot always adds up (4 ft 6 in wide, 2 ft 2 in narrower, 2 ft
  4 in wide). They can be 1 in off the row's "± from the slide" note now and then. The row doesn't
  change.
- **Thresholds (my call, 12/04).**
  - "On the broom" uses the row's rule, `ON_M` (2 in), not the mockup's 1 in.
  - Whether the hand moved the line uses `set_shown`, never a fixed inch rule.
- **The set's error.** `lineNumbers` doesn't expose the set's standard error today. Add it to `nums`
  (for example `set_se_m`, from `line.set.se_m`), so the view can quote ± 2 × se. A rock with no
  `set` in its document (no release line) isn't drawable anyway.
- **The lines in the picture.**
  - Each line is drawn from where it was measured to its value at the broom: the slide from the
    slide stretch, the release from the release point, the final from the hog line.
  - Use the line's own start point from the document where there is one. Where there isn't, fall
    back to the path at that distance, as the mockup did.
- **Colours.** Slide #257de0, release #f47230 and final #00a383 in light, and #338ced, #e76624 and
  #00a888 in dark. These are the mockups' colours, checked for colour-blind separation. Text stays in
  the site's ink and muted tokens.
- **Touch.** Every control is at least 44 px. The swipe only steps on a mostly sideways move
  (|dx| > 50 px and |dx| > 2|dy|), so scrolling down to the group charts never steps.
- **Reduced motion.** The step animation (a short slide-in) is off under
  `prefers-reduced-motion`.

## Testing

- **Pure functions in node,** in the style of `tests/test_viewer_js.py`:
  - the sentence and the three numbers, for a shown set and an unshown one, with the ± figure;
  - that the hand and curl amounts add up from the shown figures;
  - which rocks are drawable;
  - stepping order and wrap-around;
  - the From above geometry: lines end at their broom values, the labels don't overlap, and the
    stretch;
  - the Step by step geometry;
  - the group middle and spread, and the "were wider" count;
  - a mirrored rock.
- **The phone check** at 390×844 with touch (see the headless phone recipe):
  - Lines opens the view, the first screen holds the sentence, numbers and picture, and a swipe
    steps.
  - Back closes the view, and the hash reopens it.
  - The group switch flips charts, and nothing scrolls sideways.
- **A desktop check:** the panel opens, the arrow keys step, and Esc closes.

## Left to the builder

- File names and the split between `core/` and `site/`. The existing pattern is drawing and wording
  in `core/*.mjs` and components in `site/*.jsx`.
- The exact hash format, as long as Back and reopening behave as above.
- How the desktop panel is built (a `<dialog>` or a fixed overlay), and focus handling inside it.
- The Lines button's picture scale.
- Whether the two chart switches share code with `MissScatter` and `DeliveryOverlay`, or wrap them.
