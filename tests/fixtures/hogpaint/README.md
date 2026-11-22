# Sheet 1 top panel, 2026-11-19

Two calibration medians of the same camera on the same day, rebuilt exactly as
`analyze` builds them (`frames.sample_keyframes(count=CALIB_FRAMES,
stride=CALIB_STRIDE)`, then `profile.panel_median` on the published top rect
`[812, 11, 298, 510]`, then `calibrate.solve(median, "bottom")`), BGR PNG.

- `dlVyl07Utxg` (Thursday Morning): the hosted chart had no hog line, "only 69
  columns lie on one curve (need 80)". A red marker in the panel's bottom-right
  corner, past the paint's end, pulled the first fit off the paint.
- `qiHKvfvDx-o` (Thursday Mens): the fit held, 171 columns, row 430.4 at col 0.

Used by `tests/test_hogpaint.py`. Do not hand-edit.
