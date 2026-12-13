"""Does the card model read Friday's "H" handicap card -- and only it?

    python scripts/cards2627/gate_h.py [--harvest DIR] [--out weights.npz]
        [--videos A,B] [--skip-final] [--epochs 40] [--copies 8] [--json gate_h.json]

The H exists on one league night so far (12/11, five handicapped games), so
`gate2627.py`'s night folds cannot measure it: the night holding every H would
never train on one. This gate holds out a *sheet* at a time instead -- each of
12/11's five videos in turn -- and trains each fold on everything the shipping
model does (the printed row, the 2025-26 set, the reference cards, the 2026-27
set) plus the other four sheets' Friday cards. Every fold model, and the final
one trained on all of it, also reads `heldout-1120.npz`: 11/20 sheet 2, another
night, never trained on.

Scored at the shipped `MIN_CONFIDENCE`, per window:

* H read -- an H window called H;
* false H -- any other window called H, the failure that would invent a
  handicap, which no board check can catch;
* digit read/refused/wrong, as `gate_digits` counts them.

With `--harvest` (the Friday harvest's out dir) the final model also replays
each game's board the way `read_game_board` walks it -- latest read first, the
first that `per_end_from_cards` accepts -- and prints it beside the stones; each
fold model replays its own sheet's games, the boards it never trained on.
`--videos A,B` runs only those folds; `--skip-final` stops after them.

`--fold night` (the default since 12/13, when 11/06, 11/13 and 11/20 joined
12/11 as `--friday` sets) holds out a whole Friday night at a time instead of
a sheet: a night's five sheets share a scorekeeper and a set of cards, so a
sheet fold still trains on that night's H. `--fold video` is the 12/12 gate.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gate_digits as G          # noqa: E402
import train_conv_torch as T     # noqa: E402

from curling_score.game import digits as D            # noqa: E402
from curling_score.game import scoreboard as SB       # noqa: E402

FRIDAY = ("datasets/board-cards-friday/cards.npz",
          "datasets/board-cards-friday-1106-1120/cards.npz")
MANIFESTS = ("datasets/board-cards-friday/manifest.json",
             "datasets/board-cards-friday-1106-1120/manifest.json")
HELDOUT = "datasets/board-cards-friday/heldout-1120.npz"
TRAIN_SETS = (G.COLLECTED, "datasets/board-cards-2627/cards.npz")
H = str(D.HANDICAP)


def base(args):
    xp, yp = G.load_printed(args.glyphs)
    rows = [r for p in TRAIN_SETS for r in G.load_cards(p)[0]]
    x = [xp, np.stack([r[0] for r in rows])]
    y = [yp, np.array([int(r[1]) for r in rows], int)]
    ref = [(SB._normalise(g), int(e)) for g, e, _m in D.card_glyphs(args.ref_cards)
           if g is not None]
    x.append(np.stack([g for g, _ in ref]))
    y.append(np.array([e for _, e in ref], int))
    return np.concatenate(x), np.concatenate(y)


def score(model, rows):
    """Per-window tallies at the shipped threshold."""
    t = collections.Counter()
    for glyph, label, _vid, _sheet, _ident in rows:
        pred, conf = model.predict(glyph)
        called = pred if conf >= SB.MIN_CONFIDENCE else None
        truth = int(label) if label.isdigit() else None   # None: a phantom
        if truth == D.HANDICAP:
            t["h"] += 1
            t["h_read" if called == D.HANDICAP else
              "h_refused" if called is None else "h_wrong"] += 1
        elif truth is None:
            t["phantom"] += 1
            t["phantom_accepted"] += called is not None
            t["false_h"] += called == D.HANDICAP
        else:
            t["digit"] += 1
            t["digit_read" if called == truth else
              "digit_refused" if called is None else "digit_wrong"] += 1
            t["false_h"] += called == D.HANDICAP
    return dict(t)


def line(name, t):
    return (f"  {name}: H {t.get('h_read', 0)}/{t.get('h', 0)} read "
            f"({t.get('h_refused', 0)} refused, {t.get('h_wrong', 0)} wrong); "
            f"false H {t.get('false_h', 0)}; digits {t.get('digit_read', 0)}/"
            f"{t.get('digit', 0)} read, {t.get('digit_wrong', 0)} wrong; "
            f"phantoms accepted {t.get('phantom_accepted', 0)}/{t.get('phantom', 0)}")


def replay(model, harvest, manifest):
    """Each game's board as production would settle it, from the harvest's
    windows read by ``model``: walk back from the latest read, keep the first
    `per_end_from_cards` accepts."""
    games = {(g["source_id"], g["game_index"]): g for g in json.load(open(manifest))}
    by = collections.defaultdict(list)
    for f in sorted(glob.glob(os.path.join(harvest, "*", "reads.jsonl"))):
        for r in map(json.loads, open(f)):
            by[(r["source_id"], r["game_index"], r["t_s"])].append(r)
    out = {}
    for key in sorted({k[:2] for k in by}):
        g = games[key]
        times = sorted((k[2] for k in by if k[:2] == key), reverse=True)
        got = None
        for t in times:
            cards = {"yellow": [], "red": []}
            for r in by[key + (t,)]:
                win = cv2.imread(os.path.join(harvest, r["video_id"], "win", r["id"] + ".png"),
                                 cv2.IMREAD_GRAYSCALE)
                ink = SB.glyph_in_window(win) if win is not None else None
                end, conf = (model.predict(ink) if ink is not None and ink.size >= 4
                             else (None, 0.0))
                end = end if conf >= SB.MIN_CONFIDENCE else None
                cards[r["color"]].append(SB.Card(r["slot"], end, conf))
            board = SB.CardBoard(tuple(cards["yellow"]), tuple(cards["red"]))
            if board.is_blank():
                continue
            try:
                got = (t, SB.per_end_from_cards(board, len(g["ends"])))
                break
            except SB.ScoreboardError:
                continue
        stones = {e["number"]: e.get("detected") for e in g["ends"]}
        out[key] = (g, got, stones)
    return out


def print_replay(model, harvest, manifest, video=None):
    """One line per game: the walk-back's board, H first, then each end
    (* where it differs from the stones). ``video`` limits it to one video's
    games, so a fold model replays only the games it never saw."""
    for (sid, gi), (g, got, stones) in replay(model, harvest, manifest).items():
        if video is not None and g.get("video_id") != video:
            continue
        head = f"  {g['title'][:20]} g{gi} {sid[:8]}"
        if got is None:
            print(f"{head}: no usable read")
            continue
        t, sc = got
        ends = []
        for n in range(1, len(g["ends"]) + 1):
            b = sc.per_end.get(n)
            if b is None:
                ends.append("?")
                continue
            cell = (f"R{b['red']}" if b["red"] else f"Y{b['yellow']}" if b["yellow"] else "-")
            ends.append(cell + ("*" if stones.get(n) and stones[n] != b else ""))
        hc = ",".join(f"{c[0].upper()}{v}" for c, v in sc.handicap.items() if v) or "none"
        print(f"{head}: t={t:.0f} H {hc} | " + " ".join(ends) + f" | final {sc.final}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glyphs", default=G.PRINTED)
    ap.add_argument("--ref-cards", default="datasets/board-cards")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--copies", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--harvest", default=None)
    ap.add_argument("--manifest", default="datasets/board-cards-friday/manifest.json",
                    help="the --harvest's manifest, for the board replay")
    ap.add_argument("--friday", nargs="+", default=list(FRIDAY))
    ap.add_argument("--manifests", nargs="+", default=list(MANIFESTS),
                    help="every Friday set's manifest: which night each video is")
    ap.add_argument("--fold", choices=("night", "video"), default="night")
    ap.add_argument("--out", default=None, help="write the final weights here")
    ap.add_argument("--skip-folds", action="store_true")
    ap.add_argument("--videos", default=None,
                    help="comma list: run only these videos' folds")
    ap.add_argument("--skip-final", action="store_true")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    rows, phantoms = [], []
    for path in args.friday:
        r, ph = G.load_cards(path)
        rows += r
        phantoms += ph
    friday = rows + phantoms
    night = {}
    for path in args.manifests:
        for g in json.load(open(path)):
            # played_at is UTC; a Friday evening's games start after 00:00 UTC.
            t = datetime.datetime.fromisoformat(g["played_at"]) - datetime.timedelta(hours=8)
            night[g["video_id"]] = t.date().isoformat()

    def fold_of(vid):
        return night[vid] if args.fold == "night" else vid
    held_rows, held_ph = G.load_cards(HELDOUT)
    heldout = held_rows + held_ph
    xb, yb = base(args)
    videos = sorted({fold_of(r[2]) for r in friday})
    print(f"Friday set: {len(rows)} rows ({sum(r[1] == H for r in rows)} H) over "
          f"{len(videos)} {args.fold} folds; 11/20 S2 clips: {len(heldout)} "
          f"({sum(r[1] == H for r in heldout)} H); base {len(xb)} glyphs", flush=True)

    result = {"shipped": {"friday": score(D.load_default_model(), friday),
                          "heldout_1120": score(D.load_default_model(), heldout)}}
    print(line("shipped, Friday", result["shipped"]["friday"]))
    print(line("shipped, 11/20", result["shipped"]["heldout_1120"]), flush=True)

    if not args.skip_folds:
        for vid in videos:
            if args.videos and vid not in args.videos.split(","):
                continue
            train = [r for r in rows if fold_of(r[2]) != vid]
            x = np.concatenate([xb, np.stack([r[0] for r in train])])
            y = np.concatenate([yb, np.array([int(r[1]) for r in train], int)])
            t0 = time.time()
            model = T.fit(x, y, args.seed, epochs=args.epochs, copies=args.copies)
            held = [r for r in friday if fold_of(r[2]) == vid]
            result[f"fold_{vid}"] = {"held": score(model, held),
                                     "shipped": score(D.load_default_model(), held),
                                     "heldout_1120": score(model, heldout)}
            print(f"  fold {vid} ({time.time() - t0:.0f}s)", flush=True)
            print(line("  shipped, same windows", result[f"fold_{vid}"]["shipped"]))
            print(line("  its sheet", result[f"fold_{vid}"]["held"]))
            print(line("  11/20", result[f"fold_{vid}"]["heldout_1120"]), flush=True)
            if args.harvest and args.fold == "video":
                print("  its games' boards, never seen in training:")
                print_replay(model, args.harvest, args.manifest, video=vid)
                sys.stdout.flush()

    if args.skip_final:
        if args.json:
            json.dump(result, open(args.json, "w"), indent=1)
        return
    x = np.concatenate([xb, np.stack([r[0] for r in rows])])
    y = np.concatenate([yb, np.array([int(r[1]) for r in rows], int)])
    t0 = time.time()
    model = T.fit(x, y, args.seed, epochs=args.epochs, copies=args.copies)
    result["final"] = {"friday_in_sample": score(model, friday),
                       "heldout_1120": score(model, heldout)}
    print(f"  final ({time.time() - t0:.0f}s)")
    print(line("final, Friday (in sample)", result["final"]["friday_in_sample"]))
    print(line("final, 11/20", result["final"]["heldout_1120"]), flush=True)
    if args.out:
        model.save(args.out)
        print(f"wrote {args.out}")

    if args.harvest:
        print("\nboard replay, final model (H = handicap; * = differs from the stones):")
        print_replay(model, args.harvest, args.manifest)
    if args.json:
        json.dump(result, open(args.json, "w"), indent=1)


if __name__ == "__main__":
    main()
