# Slide close up: plan

Spec: `docs/superpowers/specs/2026-12-28-slide-zoom-design.md`. Built natively, one branch (`slide-zoom`).

1. **Geometry** (`core/constants.mjs`, `core/delivery.mjs`): `SLIDEBOX`; a `back` line in `deliveryGeometry` for a box
   with `back: true`; `slideGeometry(shot)` = that plus `band` (hack to tee) and `released` (text, or null). Other boxes'
   output unchanged. Tests: `TestSlideGeometry`.
2. **Back** (`runtime/backClose.mjs`): `pushBack(onBack)` returns the undo. Keeps the URL the page wrote while open.
3. **Dialog** (`viewer/SlideDialog.jsx`), opened by `viewer/Delivery.jsx`'s tab through `App.jsx`, and by
   `site/Practice.jsx`. Styles in both stylesheets.
4. **Check** in headless Chrome at 390x844 and 375x553 with touch: tap opens, swipe still steps and does not open, X and
   Back close, Back after the cursor moved stays on the new rock; the practice card.

Review focus: no release read; release in view; a rock off to one side; a rock with no broom; the video stepping while open.
