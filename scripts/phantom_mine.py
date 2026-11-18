#!/usr/bin/env python
"""Mine the receiving panel's phantom deliveries for overhead-5's next round.

A "phantom" is a delivery candidate the receiving panel's detector (overhead-5)
offers and the end's fit then drops: the audit's "saw 17 deliveries, X threw
9". On 11/17 Tuesday Super League sheet 4 three of them were one sweeper's
head, seen from above, read as a yellow stone while he swept a red rock in
(scripts/replay_end.py with --weights overhead-5). The published shots were
right -- the fit dropped it -- but the model is wrong on that frame, and a
phantom can fill a gap when a real rock is missed. These frames go to /label
(label_players.py publish --dataset hard --starts), where the stones and the
players are boxed as they are, and into the next overhead-5 set.

    docker run --rm --gpus all --memory 10g \\
        -v /data/wdd/standin-cache:/c1:ro -v /data/wdd/curling-cache:/c2:ro \\
        -v <repo>/scripts:/scripts:ro -v <out>:/out \\
        --entrypoint python curling-worker:standin /scripts/phantom_mine.py \\
        mine --caches /c1 /c2 --exclude /scripts/../datasets/overhead-4/exclude-videos.txt \\
        --out /out [--deadline 17:30] [--only VIDEO ...]

Every end of a run made with overhead-5 on the receiving panel whose audit
saw more deliveries than an end has, and --other-ends of every other run's
ends (overhead-3's runs: what overhead-5 would offer there is unknown), is
replayed as the pipeline reads it: overhead-5 on the receiving panel of the
strip proxy, overhead-3 on the throwing one, the second pass, the releases,
the clearing and the fit (as replay_end.py does; no long camera). Each
candidate the fit drops gives up to FRAMES_PER_PHANTOM frames of its track,
its surest boxes first: ``phantom_player`` where the box lies inside one of
overhead-5's own player boxes in that frame (a head, a shoe, a broom in a
player's hands), else ``phantom_other`` (a stone's track split in two, a
stone at the panel's edge...). A frame is the receiving panel cut from the
cached video at the run's calibration rect, as player_mine.py cuts them:

    images/<stem>.jpg   the panel
    labels/<stem>.txt   overhead-3's stones (0 red, 1 yellow; 448, conf 0.25),
                        the pre-boxes members fix -- overhead-3 does not read
                        the 11/17 sweeper's head, so it is not pre-boxed
    starts/<stem>.txt   overhead-5's players (class 2, conf >= START_CONF, with
                        a confidence column), the player pre-boxes
    picks.jsonl         one row a frame: video, t, kind, rect, stem, panel,
                        game, end, colour, conf, where the phantom was
    mined/<video>.json  the video's rows, so a rerun skips it

`contact` draws picks.jsonl's frames, the phantom ringed, for a look first.
The caches are read-only and the detection cache is not used: nothing is
written beside a worker's files.
"""

import argparse
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import player_mine as PM  # noqa: E402

FRAMES_PER_PHANTOM = 2
# Two frames of one phantom at least this far apart.
MIN_FRAME_GAP_S = 1.0
# A box this close (metres) to the phantom's track point is the phantom.
MATCH_M = 0.3
START_CONF = 0.45
STONE_CONF, STONE_IMGSZ = 0.25, 448
JPEG_QUALITY = 95
OTHER_ENDS = 3
O5_TAG = "house-overhead-5"


def _ends(doc, other_ends: int, rng):
    """(game, end) pairs to replay: every over-counted end of an overhead-5 run,
    else ``other_ends`` of the run's ends at random."""
    if doc.get("format"):
        return []          # doubles: the fit here counts a fours end
    pairs = [(g, e) for g in doc.get("games", []) for e in g.get("ends", [])]
    if O5_TAG in (doc.get("processing_version") or ""):
        return [(g, e) for g, e in pairs
                if (e.get("deliveries_seen") or 0) > len(e.get("shots") or [])]
    rng.shuffle(pairs)
    return pairs[:other_ends]


def _run_up(doc, game, e):
    """Where the end's run-up starts, as replay_end.py works it out."""
    from curling_score import analyze as A

    earlier = [x for x in game["ends"] if x["number"] < e["number"]]
    if not earlier:
        earlier = [x for g in doc["games"] if g["index"] < game["index"] for x in g["ends"]]
    prev_close = None
    if earlier:
        prev = max(earlier, key=lambda x: x["end_s"])
        rests = [s["t_rest_s"] for s in prev["shots"] if s.get("t_rest_s") is not None]
        prev_close = min(prev["end_s"], max(rests)) if rests else prev["end_s"]
    return A.run_up_from(prev_close, e["start_s"])


def phantoms(read_path, setup, far, end, from_s, det5, det3):
    """The candidates the fit drops, each with its frames, as replay_end.py
    builds the end: ``[(delivery, {t: Seen})]``."""
    from curling_score import analyze as A
    from curling_score.detect import delivery as D, release, sequence
    from curling_score.game import fit, secondpass
    from curling_score.geometry import constants as C

    seq = list(sequence.detect_end(read_path, setup, end, A.SHOT_FPS, det5,
                                   use_cache=False, from_s=from_s))
    ds = [d for d in D.find_deliveries(seq, view_x_limit_m=setup.view_x_limit_m,
                                       view_y_min_m=setup.view_y_min_m)
          if d.t_enter >= from_s]
    rec = secondpass.search(seq, secondpass.gaps_to_search(ds, end.start_s, end.end_s), ds)
    ds = sorted(ds + rec, key=lambda d: d.t_enter)
    far_seq = list(sequence.detect_span(read_path, far, from_s, end.end_s,
                                        release.RELEASE_FPS, det3, use_cache=False))
    _, matched, settled = release.find_and_pair(far_seq, far.view_y_min_m, ds, seq,
                                                since=from_s, view_x_limit_m=far.view_x_limit_m)
    ds = sorted(ds + settled, key=lambda d: d.t_enter)
    cleared = fit.drop_clearing(ds, seq, fit.released_ids(matched, settled),
                                per_end=C.STONES_PER_END)
    kept = fit.fit_end(cleared, paired=fit.paired_ids(matched))
    # Dropped by the fit, not by the clearing (real stones being moved), and
    # not a release standing in for an arrival (no box of its own here).
    frames = {round(t, 3): seen for t, seen in seq}
    return [(d, frames) for d in cleared if d not in kept and d.release is None]


def _boxes_of(d, frames):
    """The phantom's own boxes along its track: (t, detection, inside a player)."""
    out = []
    for t, x, y in d.track:
        seen = frames.get(round(t, 3))
        if seen is None:
            continue
        best = min((s for s in seen if s.color == d.color),
                   key=lambda s: (s.x_m - x) ** 2 + (s.y_m - y) ** 2, default=None)
        if best is None or ((best.x_m - x) ** 2 + (best.y_m - y) ** 2) ** 0.5 > MATCH_M:
            continue
        inside = any(p.x0_px <= best.x_px <= p.x1_px and p.y0_px <= best.y_px <= p.y1_px
                     for p in getattr(seen, "players", ()))
        out.append((t, best, inside))
    return out


def choose_frames(boxes, n=FRAMES_PER_PHANTOM, gap=MIN_FRAME_GAP_S):
    """Up to ``n`` of a phantom's boxes, surest first, ``gap`` apart; a box
    inside a player first among equals."""
    picked = []
    for t, det, inside in sorted(boxes, key=lambda b: (not b[2], -float(b[1].confidence))):
        if all(abs(t - p[0]) >= gap for p in picked):
            picked.append((t, det, inside))
        if len(picked) == n:
            break
    return sorted(picked, key=lambda p: p[0])


def _yolo_lines(result, classes, w, h, with_conf=False):
    lines = []
    if result.boxes is None:
        return lines
    for b, c, cf in zip(result.boxes.xyxy.cpu().numpy(), result.boxes.cls.cpu().numpy(),
                        result.boxes.conf.cpu().numpy()):
        if int(c) not in classes:
            continue
        x0, y0, x1, y1 = max(0.0, b[0]), max(0.0, b[1]), min(float(w), b[2]), min(float(h), b[3])
        if x1 <= x0 or y1 <= y0:
            continue
        line = f"{int(c)} {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} {(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}"
        lines.append(line + (f" {float(cf):.3f}" if with_conf else ""))
    return lines


def mine_video(vid, doc, video, root, out: Path, models, other_ends, rng, deadline, caches=()):
    import importlib.util

    import cv2
    from curling_score import analyze as A
    from curling_score.game import segment
    from curling_score.ingest import proxy

    spec = importlib.util.spec_from_file_location("replay_end", Path(_HERE) / "replay_end.py")
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    det5, det3, o3, o5 = models
    setups, panels = R._compute_setups(video)
    strip = proxy.strip_rect(panels.top, panels.bottom)
    # The video and its proxy may be in different caches (a reprocess hard-linked
    # the video into the other worker's cache and built its proxy there).
    read_path = next((p for p in (proxy.proxy_path(vid, strip, r) for r in [root, *caches])
                      if p.is_file()), None)
    if read_path is None:
        return {"video": vid, "skipped": "no proxy for this calibration's strip"}
    read_setups = A._proxy_setups(setups, strip)
    cal = doc.get("calibration") or {}
    rows, ends_done = [], 0
    for game, e in _ends(doc, other_ends, rng):
        if deadline and time.time() > deadline:
            break
        house = e["house"]
        rect = (PM._panel(cal.get(house) or {}) or (None,))[0]
        if rect is None:
            continue
        end = segment.EndSegment(number=e["number"], house=house,
                                 start_s=e["start_s"], end_s=e["end_s"])
        found = phantoms(read_path, read_setups[house], read_setups[A.OTHER_HOUSE[house]],
                         end, _run_up(doc, game, e), det5, det3)
        ends_done += 1
        for d, frames in found:
            for t, det, inside in choose_frames(_boxes_of(d, frames)):
                kind = "phantom_player" if inside else "phantom_other"
                ft, img = PM._frame(video, t, rect)
                if img is None:
                    continue
                stem = PM.stem_for(vid, house, t, kind)
                h, w = img.shape[:2]
                cv2.imwrite(str(out / "images" / f"{stem}.jpg"), img,
                            [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                r3 = o3.predict(img, imgsz=STONE_IMGSZ, conf=STONE_CONF, verbose=False)[0]
                (out / "labels" / f"{stem}.txt").write_text(
                    "".join(x + "\n" for x in _yolo_lines(r3, (0, 1), w, h)))
                r5 = o5.predict(img, imgsz=STONE_IMGSZ, conf=START_CONF, verbose=False)[0]
                (out / "starts" / f"{stem}.txt").write_text(
                    "".join(x + "\n" for x in _yolo_lines(r5, (2,), w, h, with_conf=True)))
                rows.append({"video": vid, "t": round(ft, 2), "kind": kind, "rect": list(rect),
                             "stem": stem, "panel": house, "game": game["index"],
                             "end": e["number"], "color": d.color,
                             "conf": round(float(det.confidence), 3),
                             "phantom_px": [round(det.x_px, 1), round(det.y_px, 1)],
                             "phantom_m": [round(det.x_m, 3), round(det.y_m, 3)],
                             "track_frames": len(d.track), "reason": d.reason,
                             "processing_version": doc.get("processing_version")})
    return {"video": vid, "ends": ends_done, "rows": rows}


def cmd_mine(args) -> int:
    from ultralytics import YOLO

    from curling_score.detect import yolo

    out = args.out
    for sub in ("images", "labels", "starts", "mined"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    exclude = PM.read_exclude(args.exclude)
    found = PM.newest_timelines(args.caches)
    vids = [v for v in found if v not in exclude and (not args.only or v in args.only)]
    # The overhead-5 runs first: their over-counts are known to be there.
    vids.sort(key=lambda v: (O5_TAG not in (found[v][0].get("processing_version") or ""), v))
    deadline = None
    if args.deadline and ":" in args.deadline:
        hh, mm = (int(x) for x in args.deadline.split(":"))
        deadline = datetime.now().replace(hour=hh, minute=mm, second=0).timestamp()
    elif args.deadline:
        deadline = float(args.deadline)      # epoch seconds: a container's clock is UTC
    det5 = yolo.YoloDetector(args.house_weights, conf=0.30, device=None, imgsz=448)
    det5.model.overrides["half"] = True
    det3 = yolo.YoloDetector(args.weights, conf=0.30, device=None, imgsz=448)
    det3.model.overrides["half"] = True
    models = (det5, det3, YOLO(args.weights), YOLO(args.house_weights))
    rng = random.Random(args.seed)
    picks = out / "picks.jsonl"
    for vid in vids:
        done = out / "mined" / f"{vid}.json"
        if done.exists():
            continue
        if deadline and time.time() > deadline:
            print("deadline reached", flush=True)
            break
        doc, video = found[vid]
        root = video.parent.parent
        t0 = time.time()
        try:
            res = mine_video(vid, doc, video, root, out, models, args.other_ends, rng, deadline,
                             caches=args.caches)
        except Exception as err:  # noqa: BLE001 -- one bad video must not stop the run
            res = {"video": vid, "error": f"{type(err).__name__}: {err}"}
        done.write_text(json.dumps(res))
        with picks.open("a") as f:
            for row in res.get("rows", []):
                f.write(json.dumps(row) + "\n")
        kinds = {}
        for row in res.get("rows", []):
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        print(f"{vid}: {res.get('ends', 0)} ends, {kinds or res.get('error') or res.get('skipped') or 'none'}"
              f" ({time.time() - t0:.0f} s)", flush=True)
    return 0


def cmd_contact(args) -> int:
    """picks.jsonl's frames, the phantom ringed (magenta), overhead-5's player
    pre-boxes in green, overhead-3's stones in their colours."""
    import cv2

    rows = [json.loads(x) for x in (args.out / "picks.jsonl").read_text().splitlines() if x.strip()]
    if args.kind:
        rows = [r for r in rows if r["kind"] == args.kind]
    tiles = []
    for r in rows[: args.max]:
        img = cv2.imread(str(args.out / "images" / f"{r['stem']}.jpg"))
        h, w = img.shape[:2]
        for name, colour in (("labels", None), ("starts", (0, 200, 0))):
            p = args.out / name / f"{r['stem']}.txt"
            for line in (p.read_text().splitlines() if p.is_file() else []):
                c, cx, cy, bw, bh = (float(v) for v in line.split()[:5])
                col = colour or ((0, 0, 230) if int(c) == 0 else (0, 200, 255))
                cv2.rectangle(img, (int((cx - bw / 2) * w), int((cy - bh / 2) * h)),
                              (int((cx + bw / 2) * w), int((cy + bh / 2) * h)), col, 1)
        x, y = r["phantom_px"]
        # phantom_px is in the proxy panel's pixels, which match the cut panel's.
        cv2.circle(img, (int(x), int(y)), 22, (255, 0, 255), 2)
        cv2.putText(img, f"{r['video'][:6]} {r['t']:.0f} {r['kind'][8:]} {r['conf']:.2f}", (3, 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1)
        tiles.append(cv2.resize(img, (220, int(220 * h / w))))
    if not tiles:
        print("no picks")
        return 1
    cols = args.cols
    th = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, th - t.shape[0], 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
             for t in tiles]
    while len(tiles) % cols:
        tiles.append(tiles[0] * 0 + 255)
    grid = cv2.vconcat([cv2.hconcat(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    cv2.imwrite(str(args.out / f"contact-{args.kind or 'all'}.jpg"), grid, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(len(rows), "frames ->", args.out / f"contact-{args.kind or 'all'}.jpg")
    return 0


def main(argv=None) -> int:
    from curling_score import weights as W

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("--caches", nargs="+", required=True, type=Path)
    m.add_argument("--exclude", nargs="+", required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--only", nargs="+")
    m.add_argument("--other-ends", type=int, default=OTHER_ENDS)
    m.add_argument("--deadline", help="HH:MM local, or epoch seconds: start nothing after it")
    m.add_argument("--seed", type=int, default=0)
    m.add_argument("--weights", default=str(W.default_path()))
    m.add_argument("--house-weights", default=str(W.receiving_path()))
    c = sub.add_parser("contact")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--kind")
    c.add_argument("--max", type=int, default=60)
    c.add_argument("--cols", type=int, default=10)
    args = ap.parse_args(argv)
    return cmd_mine(args) if args.cmd == "mine" else cmd_contact(args)


if __name__ == "__main__":
    sys.exit(main())
