/* The weekly ice report's arithmetic: how much the ice curled each week of
 * the season, on all sheets together and on each sheet, and whether a week
 * differs clearly from the one before. The payload is the weekly endpoint's
 * (service/ice_weekly.py): columnar games and rocks, each game in a week
 * (a Sunday's date) and a slot (one league's draw of one weekday).
 *
 * Adjusted level. A two-way median polish of the whole season,
 *   reading ~ cell + slot,
 * takes each slot's usual curl out of every rock, so a week reads up or down
 * because the ice changed, not because a different mix of leagues threw on
 * that sheet. A cell is a week (all sheets) or a sheet and week. Its level is
 * its effect plus the median rock's slot effect, which puts levels on the
 * usual scale.
 *
 * Likely range. The game is the unit of evidence, so a cell's games are drawn
 * again with replacement; each draw's level is the median of its rocks less
 * their slot effects, plus the offset. The slot effects stay at the full
 * fit's, so the ranges are narrower than a consistent refit's (polish redone
 * on every draw, as the spike did): change ranges by about 3.5%, a cell's own
 * range by about 25%. A refit per draw is too slow for a season in a phone's
 * browser.
 *
 * A change is the difference of two cells' draws, matched by repetition, so
 * the range keeps what the two cells share.
 *
 * Values are inches. Typed arrays and a selection-based median keep a
 * season's 45,000 rocks, drawn 1,000 times over two sets of cells, in a
 * second or so. No Node-only imports: this runs in the browser. */

import { MIN_GAMES, MIN_ROCKS, quantile, rng } from "./ice.mjs";

const IN_PER_M = 100 / 2.54;
const SHEETS = [1, 2, 3, 4, 5];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
// Rocks a slot needs in each of two weeks to say whether its median went
// down or up, and (by night) to count in that night's median.
const SAME_DRAW_ROCKS = 3;
const NIGHT_ROCKS = 8;
const NIGHT_PAIRS = 3;

/* Reorders a[0..n) so a[k] is the k-th smallest and nothing before it is
 * larger (Hoare's selection). */
function select(a, k, n) {
  let lo = 0, hi = n - 1;
  while (lo < hi) {
    const p = a[lo], q = a[(lo + hi) >> 1], r = a[hi];
    const pivot = p < q ? (q < r ? q : (p < r ? r : p)) : (p < r ? p : (q < r ? r : q));
    let i = lo, j = hi;
    while (i <= j) {
      while (a[i] < pivot) i++;
      while (a[j] > pivot) j--;
      if (i <= j) { const t = a[i]; a[i] = a[j]; a[j] = t; i++; j--; }
    }
    if (k <= j) hi = j;
    else if (k >= i) lo = i;
    else return;
  }
}

/* The median of a[0..n), reordering them; NaN for none. */
function medianOf(a, n) {
  if (n === 0) return NaN;
  const k = n >> 1;
  select(a, k, n);
  if (n & 1) return a[k];
  let m = -Infinity;
  for (let i = 0; i < k; i++) if (a[i] > m) m = a[i];
  return (m + a[k]) / 2;
}

/* The indices 0..n grouped by `key` (0..k): `order` lists them group by
 * group, `start[g]..start[g + 1]` is group g's stretch of it. */
function groups(key, n, k) {
  const start = new Int32Array(k + 1);
  for (let i = 0; i < n; i++) start[key[i] + 1]++;
  for (let g = 0; g < k; g++) start[g + 1] += start[g];
  const at = start.slice(0, k), order = new Int32Array(n);
  for (let i = 0; i < n; i++) order[at[key[i]]++] = i;
  return { start, order };
}

/* Two-way median polish, y ~ cell + slot: `iters` rounds of the slots' medians
 * then the cells'. `level` is each cell's effect plus `offset`, the median
 * rock's slot effect, so it sits on the usual scale; NaN for a cell with no
 * rocks. y, cell and slot run rock by rock. */
export function polish(y, cell, slot, ncell, nslot, iters = 6) {
  const n = y.length;
  const bySlot = groups(slot, n, nslot), byCell = groups(cell, n, ncell);
  const ce = new Float64Array(ncell), se = new Float64Array(nslot), buf = new Float64Array(n);
  const sweep = (g, effect, other, otherOf) => {
    for (let i = 0; i < effect.length; i++) {
      let m = 0;
      for (let j = g.start[i]; j < g.start[i + 1]; j++) {
        const r = g.order[j];
        buf[m++] = y[r] - other[otherOf[r]];
      }
      if (m) effect[i] = medianOf(buf, m);
    }
  };
  for (let it = 0; it < iters; it++) {
    sweep(bySlot, se, ce, cell);
    sweep(byCell, ce, se, slot);
  }
  for (let r = 0; r < n; r++) buf[r] = se[slot[r]];
  const offset = n ? medianOf(buf, n) : 0;
  const level = Array.from(ce, (e, i) => (byCell.start[i + 1] > byCell.start[i] ? e + offset : NaN));
  return { level, slotEffect: Array.from(se), offset };
}

const finiteOrNull = v => (Number.isFinite(v) ? v : null);

/* The weekly report on one reading (`key`: "curl_m" or "tail_m"). See the
 * module's comment; `reps` is how many times a cell's games are drawn again. */
export function weekly(payload, key, { reps = 1000, seed = 7 } = {}) {
  const G = payload.games, R = payload.rocks;
  const ngames = G.sid.length;
  const todayWeek = payload.today_week;

  // ---- Weeks: those with a game, in date order.
  const weekKeys = [...new Set(G.week)].sort();
  const nw = weekKeys.length;
  const weekIx = new Map(weekKeys.map((w, i) => [w, i]));
  const gameWeek = Int32Array.from(G.week, w => weekIx.get(w));
  const weeks = weekKeys.map(week => ({
    week, soFar: false, pending: 0, games: 0, versions: {}, inputs: { youtube: 0, cameras: 0 }, input: "youtube",
  }));
  for (let g = 0; g < ngames; g++) {
    const w = weeks[gameWeek[g]];
    w.games++;
    if (G.pending[g]) { w.pending++; continue; }
    if (G.version[g] != null) w.versions[G.version[g]] = (w.versions[G.version[g]] || 0) + 1;
    if (G.input[g] === "youtube" || G.input[g] === "cameras") w.inputs[G.input[g]]++;
  }
  for (const w of weeks) {
    w.soFar = w.week === todayWeek || w.pending > 0;
    w.input = w.inputs.cameras === 0 ? "youtube" : w.inputs.youtube === 0 ? "cameras" : "mixed";
  }

  // ---- Rocks with this reading, in inches, laid out game by game.
  const counts = new Int32Array(ngames + 1);
  const ok = new Uint8Array(R.game.length);
  for (let i = 0; i < R.game.length; i++) {
    if (Number.isFinite(R[key][i])) { ok[i] = 1; counts[R.game[i] + 1]++; }
  }
  for (let g = 0; g < ngames; g++) counts[g + 1] += counts[g];
  const gStart = counts, n = gStart[ngames];
  const y = new Float64Array(n), slot = new Int32Array(n), turns = new Float64Array(n);
  const at = gStart.slice(0, ngames);
  for (let i = 0; i < R.game.length; i++) {
    if (!ok[i]) continue;
    const g = R.game[i], r = at[g]++;
    y[r] = R[key][i] * IN_PER_M;
    slot[r] = G.slot[g];
    turns[r] = R.turns[i] == null ? NaN : R.turns[i];
  }
  const nslot = Math.max(payload.slots.length, G.slot.reduce((m, s) => Math.max(m, s + 1), 0));
  const rand = rng(seed);

  /* The fit for one way of cutting the season into cells: `cellOfGame` is
   * each game's cell, or -1 for a game this cut leaves out. */
  const scheme = (cellOfGame, ncell) => {
    const keep = [];
    for (let g = 0; g < ngames; g++) if (cellOfGame[g] >= 0) for (let r = gStart[g]; r < gStart[g + 1]; r++) keep.push(r);
    const m = keep.length;
    const ky = new Float64Array(m), kc = new Int32Array(m), ks = new Int32Array(m);
    const cellOfRock = new Int32Array(n);
    for (let g = 0; g < ngames; g++) for (let r = gStart[g]; r < gStart[g + 1]; r++) cellOfRock[r] = cellOfGame[g];
    keep.forEach((r, i) => { ky[i] = y[r]; kc[i] = cellOfRock[r]; ks[i] = slot[r]; });
    const fit = polish(ky, kc, ks, ncell, nslot);

    // Each cell: its games (those with a rock), rocks, raw median, mean
    // turns, the versions and inputs its games were read with, and each
    // slot's median and rock count in it.
    const cellGames = Array.from({ length: ncell }, () => []);
    for (let g = 0; g < ngames; g++) if (cellOfGame[g] >= 0 && gStart[g + 1] > gStart[g]) cellGames[cellOfGame[g]].push(g);
    const stats = cellGames.map(gs => {
      let rocks = 0, tSum = 0, tN = 0;
      const versions = {}, inputs = { youtube: 0, cameras: 0 };
      for (const g of gs) {
        rocks += gStart[g + 1] - gStart[g];
        if (G.version[g] != null) versions[G.version[g]] = (versions[G.version[g]] || 0) + 1;
        if (G.input[g] === "youtube" || G.input[g] === "cameras") inputs[G.input[g]]++;
      }
      const all = new Float64Array(rocks), bySlot = new Map();
      let m2 = 0;
      for (const g of gs) {
        for (let r = gStart[g]; r < gStart[g + 1]; r++) {
          all[m2++] = y[r];
          if (!bySlot.has(slot[r])) bySlot.set(slot[r], []);
          bySlot.get(slot[r]).push(y[r]);
          if (!Number.isNaN(turns[r])) { tSum += turns[r]; tN++; }
        }
      }
      const slots = new Map();
      for (const [s, ys] of bySlot) slots.set(s, { n: ys.length, median: medianOf(Float64Array.from(ys), ys.length) });
      return { games: gs.length, rocks, median: medianOf(all, rocks), turns: tN ? tSum / tN : null, versions, inputs, slots };
    });
    const enough = stats.map((s, c) => s.games >= MIN_GAMES && s.rocks >= MIN_ROCKS && Number.isFinite(fit.level[c]));

    // Draw each sufficient cell's games again; its level each time. Each
    // slot's effect and the offset are held at the full fit's, so the
    // ranges leave out their spread. A consistent refit (polish redone on
    // every draw) widens change ranges by about 3.5%, and a cell's own
    // range by about 25% (the offset swings; it cancels in a change).
    const resid = new Float64Array(n);
    for (let r = 0; r < n; r++) resid[r] = y[r] - fit.slotEffect[slot[r]];
    const draws = new Float64Array(reps * ncell);
    let buf = new Float64Array(1024);
    for (let rep = 0; rep < reps; rep++) {
      for (let c = 0; c < ncell; c++) {
        if (!enough[c]) continue;
        const gs = cellGames[c], picks = new Int32Array(gs.length);
        let need = 0;
        for (let j = 0; j < gs.length; j++) {
          picks[j] = gs[Math.floor(rand() * gs.length)];
          need += gStart[picks[j] + 1] - gStart[picks[j]];
        }
        if (need > buf.length) buf = new Float64Array(need * 2);
        let m2 = 0;
        for (let j = 0; j < picks.length; j++) {
          for (let r = gStart[picks[j]], e = gStart[picks[j] + 1]; r < e; r++) buf[m2++] = resid[r];
        }
        draws[rep * ncell + c] = medianOf(buf, m2) + fit.offset;
      }
    }
    return { fit, stats, enough, draws, ncell };
  };

  // Cell indexes: a week for all sheets; a sheet and week for the sheets.
  const allCut = scheme(gameWeek, nw);
  const sheetOfGame = Int32Array.from(G.sheet, s => SHEETS.indexOf(s));
  const sheetCut = scheme(Int32Array.from(gameWeek, (w, g) => (sheetOfGame[g] < 0 ? -1 : sheetOfGame[g] * nw + w)), SHEETS.length * nw);

  const rangeOf = (cut, c) => {
    const col = new Float64Array(reps);
    for (let rep = 0; rep < reps; rep++) col[rep] = cut.draws[rep * cut.ncell + c];
    col.sort();
    return { lo: quantile(col, 0.025), hi: quantile(col, 0.975) };
  };

  const panel = (sheet, cut, cellOf) => {
    const cells = weeks.map((wk, w) => {
      const c = cellOf(w), s = cut.stats[c];
      const out = { week: wk.week, level: null, lo: null, hi: null, median: finiteOrNull(s.median),
                    rocks: s.rocks, games: s.games, turns: s.turns, versions: s.versions, inputs: s.inputs,
                    soFar: wk.soFar };
      if (cut.enough[c]) {
        out.level = cut.fit.level[c];
        Object.assign(out, rangeOf(cut, c));
      }
      return out;
    });
    const changes = [];
    for (let w = 1; w < nw; w++) {
      const a = cellOf(w - 1), b = cellOf(w);
      const ch = { from: weeks[w - 1].week, to: weeks[w].week, diff: null, lo: null, hi: null, clear: false,
                   lower: 0, higher: 0, of: 0, soFar: weeks[w - 1].soFar || weeks[w].soFar };
      if (cut.enough[a] && cut.enough[b]) {
        const d = new Float64Array(reps);
        for (let rep = 0; rep < reps; rep++) d[rep] = cut.draws[rep * cut.ncell + b] - cut.draws[rep * cut.ncell + a];
        d.sort();
        ch.diff = cut.fit.level[b] - cut.fit.level[a];
        ch.lo = quantile(d, 0.025);
        ch.hi = quantile(d, 0.975);
        ch.clear = ch.lo > 0 || ch.hi < 0;
      }
      // The same draw in both weeks, with rocks enough in each to say.
      for (const [s, sa] of cut.stats[a].slots) {
        const sb = cut.stats[b].slots.get(s);
        if (!sb || sa.n < SAME_DRAW_ROCKS || sb.n < SAME_DRAW_ROCKS) continue;
        ch.of++;
        if (sb.median < sa.median) ch.lower++;
        else if (sb.median > sa.median) ch.higher++;
      }
      changes.push(ch);
    }
    return { sheet, cells, changes };
  };

  const panels = [panel(null, allCut, w => w), ...SHEETS.map((s, i) => panel(s, sheetCut, w => i * nw + w))];

  // The newest week that isn't so far, against the week before it.
  let summary = null;
  for (let w = nw - 1; w >= 0; w--) {
    if (weeks[w].soFar) continue;
    if (w > 0) {
      const { from, to, diff, lo, hi, clear, lower, higher, of, soFar } = panels[0].changes[w - 1];
      summary = { from, to, diff, lo, hi, clear, lower, higher, of, soFar };
    }
    break;
  }

  // By night: for each weekday, the median of its draws' changes, week
  // against week (all sheets pooled), over the newest few pairs.
  const nights = DAYS.filter(day => payload.slots.some(s => s.day === day)).map(day => {
    const mine = payload.slots.map((s, i) => (s.day === day ? i : -1)).filter(i => i >= 0);
    const changes = [];
    for (let w = Math.max(1, nw - NIGHT_PAIRS); w < nw; w++) {
      const diffs = [];
      for (const s of mine) {
        const a = allCut.stats[w - 1].slots.get(s), b = allCut.stats[w].slots.get(s);
        if (a && b && a.n >= NIGHT_ROCKS && b.n >= NIGHT_ROCKS) diffs.push(b.median - a.median);
      }
      changes.push({ from: weeks[w - 1].week, to: weeks[w].week,
                     median: diffs.length ? medianOf(Float64Array.from(diffs), diffs.length) : null,
                     lower: diffs.filter(d => d < 0).length, of: diffs.length });
    }
    return { day, changes };
  });

  return { weeks, panels, summary, nights, leftOut: payload.left_out ?? 0 };
}
