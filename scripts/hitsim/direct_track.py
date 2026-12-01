"""The direct check's measurements: stone velocities just after a hit's contact, read
from cached overhead detections (curling_score.detect.cache's .npz files).

    python scripts/hitsim/direct_track.py --hits hits.jsonl --tl <tl dir> \
        --caches /c1 /c2 --out direct.jsonl

Rows: the hits.jsonl rows that replay.mjs's `replayable` passes (a sense of curl and an
rpm, R16) and that have a `contact_t` (R9). Each is matched to the cache file holding its
detections: the shot's track from its timeline (tl/<sid>.json), taken back to the camera
recording's clock when the document has one, matches the .npz in which at least 80% of
its samples have a detection of the shooter's colour within 0.02 m at the nearest frame
(within 0.06 s). Of several, the best fraction wins.

Measuring: every stone within 1.5 m of the shooter at contact_t is followed 0.5 s back
and 1.2 s on, linked frame to frame nearest first, each to a detection of its colour
within 0.25 m of where its last two links put it. The shooter is the stone of its colour
within 0.02 m of its track at contact_t; a struck stone is the one of its colour within
0.10 m of its place before the throw. The first-struck stone is the struck stone whose
place before the throw is nearest the shooter at contact_t. The shooter's incoming velocity is the least-squares line over 0.5 to
0.05 s before contact_t; carried along it, the shooter touches the first-struck stone
(centres 2R apart) at the touch. Each stone's outgoing velocity is the line over 0.1 to
0.6 s after the touch -- contact_t is only the first track sample within reach, up to
0.2 s before the stones meet. A velocity is {vx, vy, t, n}: t is the samples' mean time
(from contact_t before, from the touch after), n their count; it needs 3 samples.

One row per hit, in hits.jsonl order:
    {sid, end, rock, contact_t, file, match, touch: {id, dt, x, y}, shooter_at,
     shooter_v_before, shooter_v_after, struck: [{id, at, v_after}]}
or, for a hit that could not be measured, {sid, end, rock, contact_t, match, skip}.
`struck` lists the struck stones followed (within 1.5 m); a stone not found, or found
twice, or with under 3 samples after the touch, has a null `at` or `v_after`. Skips:
    no-file            no cache file matches the track
    shooter-not-seen   no shooter detection at contact_t
    struck-not-seen    no detection of the first-struck stone at contact_t
    ambiguous          more than one candidate for the shooter or the first-struck stone
    few-before         under 3 shooter samples before contact
    misses             the incoming line does not reach the first-struck stone
    few-after          under 3 samples of the shooter or the first-struck stone after the touch

Reads the arrays directly: it never runs the detector or loads a model.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from curling_score.detect.cache import _COLORS as COLORS
from curling_score.timeline import clock_offset_for

R_STONE = 0.142
MATCH_M = 0.02          # a track sample and its detection
MATCH_FRACTION = 0.8    # of the track's samples, for a file to match
FRAME_S = 0.06          # the nearest frame must be this close to a sample's time
NEAR_M = 1.5            # stones followed around the contact
FOLLOW_S = 1.2          # followed this long after contact_t
BACK_S = 0.5            # and this long before it
LINK_M = 0.25           # a link reaches this far from the predicted place
STRUCK_M = 0.10         # a struck stone's detection against its place before the throw
BEFORE_S = (-0.5, -0.05)   # the incoming window, from contact_t
AFTER_S = (0.1, 0.6)       # the outgoing window, from the touch
MIN_SAMPLES = 3


@dataclass
class Frames:
    """One cache file's detections: frame k's are rows first[k]:first[k+1]."""
    ts: np.ndarray
    first: np.ndarray
    color: np.ndarray
    xy: np.ndarray


def load_frames(path) -> Frames:
    with np.load(path) as z:
        ts, counts, color = z["ts"], z["counts"], z["color"]
        xy = np.stack([z["x_m"], z["y_m"]], axis=1)
    first = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
    return Frames(ts, first, color, xy)


def replayable(row) -> bool:
    """replay.mjs's `replayable` (R16): a sense of curl and an rpm."""
    rpm = row.get("rpm")
    return row.get("curl") in ("left", "right") and isinstance(rpm, (int, float)) and math.isfinite(rpm)


def camera_track(track, clock):
    """The track's [t, x, y] samples with t on the camera recording's clock."""
    if clock is None:
        return [tuple(p) for p in track]
    return [(t - clock_offset_for(clock, t), x, y) for t, x, y in track]


def _nearest_frames(frames: Frames, t):
    """Per time in t, the nearest frame's index, or -1 if none within FRAME_S."""
    t = np.asarray(t, dtype=float)
    k = np.clip(np.searchsorted(frames.ts, t), 1, len(frames.ts) - 1)
    k = np.where(np.abs(frames.ts[k - 1] - t) <= np.abs(frames.ts[k] - t), k - 1, k)
    return np.where(np.abs(frames.ts[k] - t) <= FRAME_S, k, -1)


def match_fraction(frames: Frames, track, color) -> float:
    """The share of the track's samples with a detection of `color` within MATCH_M at
    the nearest frame."""
    if len(frames.ts) < 2 or not track:
        return 0.0
    pts = np.asarray(track, dtype=float)
    k = _nearest_frames(frames, pts[:, 0])
    pts, k = pts[k >= 0], k[k >= 0]
    lo, n = frames.first[k], frames.first[k + 1] - frames.first[k]
    # every (sample, detection of its frame) pair, flat
    owner = np.repeat(np.arange(len(k)), n)
    det = np.repeat(lo - np.cumsum(n) + n, n) + np.arange(n.sum())
    near = (frames.color[det] == COLORS.index(color)) \
        & (np.hypot(*(frames.xy[det] - pts[owner, 1:]).T) <= MATCH_M)
    matched = np.zeros(len(k), dtype=bool)
    matched[owner[near]] = True
    return float(matched.sum()) / len(track)


def best_file(files: dict, track, color):
    """(key, fraction) of the file in `files` ({key: Frames}) that the track matches
    best, if that is at least MATCH_FRACTION; else (None, the best fraction)."""
    best, best_f = None, 0.0
    for key, frames in files.items():
        f = match_fraction(frames, track, color)
        if f > best_f:
            best, best_f = key, f
    return (best, best_f) if best_f >= MATCH_FRACTION else (None, best_f)


def _link(frames: Frames, k, tracks):
    """Hand frame k's detections to the tracks, nearest first: each to the track of its
    colour whose predicted place (the last link moved on at the last two links' velocity)
    it is nearest, within LINK_M."""
    lo, hi = frames.first[k], frames.first[k + 1]
    t = frames.ts[k]
    pairs = []
    for i, tr in enumerate(tracks):
        pts = tr["side"]
        t1, x1, y1 = pts[-1]
        vx = vy = 0.0
        if len(pts) > 1:
            t0, x0, y0 = pts[-2]
            vx, vy = (x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)
        px, py = x1 + vx * (t - t1), y1 + vy * (t - t1)
        for j in range(lo, hi):
            if frames.color[j] != tr["ci"]:
                continue
            d = math.hypot(frames.xy[j, 0] - px, frames.xy[j, 1] - py)
            if d <= LINK_M:
                pairs.append((d, i, j))
    taken_t, taken_d = set(), set()
    for d, i, j in sorted(pairs):
        if i in taken_t or j in taken_d:
            continue
        taken_t.add(i)
        taken_d.add(j)
        tracks[i]["side"].append((float(t), float(frames.xy[j, 0]), float(frames.xy[j, 1])))


def follow(frames: Frames, t0, centre):
    """Every stone within NEAR_M of `centre` in the frame nearest t0, followed BACK_S back
    and FOLLOW_S on: [{ci, seed: (x, y), pts: [(t, x, y)] in time order}], or None when
    no frame is near t0."""
    k0 = int(_nearest_frames(frames, [t0])[0])
    if k0 < 0:
        return None
    tracks = []
    for j in range(frames.first[k0], frames.first[k0 + 1]):
        x, y = (float(v) for v in frames.xy[j])
        if math.hypot(x - centre[0], y - centre[1]) <= NEAR_M:
            seed = (float(frames.ts[k0]), x, y)
            tracks.append({"ci": int(frames.color[j]), "seed": (x, y), "on": [seed], "back": [seed]})
    for side, ks in (("on", range(k0 + 1, len(frames.ts))), ("back", range(k0 - 1, -1, -1))):
        for tr in tracks:
            tr["side"] = tr[side]
        for k in ks:
            if (side == "on" and frames.ts[k] > frames.ts[k0] + FOLLOW_S) \
                    or (side == "back" and frames.ts[k] < frames.ts[k0] - BACK_S):
                break
            _link(frames, k, tracks)
    for tr in tracks:
        tr["pts"] = tr.pop("back")[:0:-1] + tr.pop("on")
        del tr["side"]
    return tracks


def fit_velocity(pts, t_ref, window):
    """The least-squares line through the samples whose time from t_ref is in `window`:
    {vx, vy, t (their mean time from t_ref), n}, or None under MIN_SAMPLES."""
    sel = [p for p in pts if window[0] - 1e-9 <= p[0] - t_ref <= window[1] + 1e-9]
    if len(sel) < MIN_SAMPLES:
        return None
    a = np.asarray(sel, dtype=float)
    t = a[:, 0] - t_ref
    tc = t - t.mean()
    stt = float(tc @ tc)
    return {"vx": round(float(tc @ (a[:, 1] - a[:, 1].mean())) / stt, 4),
            "vy": round(float(tc @ (a[:, 2] - a[:, 2].mean())) / stt, 4),
            "t": round(float(t.mean()), 3), "n": len(sel)}


def _candidates(tracks, ci, at, within):
    return [tr for tr in tracks if tr["ci"] == ci and math.hypot(tr["seed"][0] - at[0], tr["seed"][1] - at[1]) <= within]


def _xy(p):
    return {"x": round(p[0], 4), "y": round(p[1], 4)}


def measure(frames: Frames, hit, track, contact_t):
    """The hit's measured contact from one file's frames, its track and contact_t both on
    the camera's clock: the row's measurement fields, or {"skip": reason}."""
    sample = min(track, key=lambda p: abs(p[0] - contact_t))
    centre = (sample[1], sample[2])
    tracks = follow(frames, contact_t, centre)
    if tracks is None:
        return {"skip": "shooter-not-seen"}
    shooters = _candidates(tracks, COLORS.index(hit["color"]), centre, MATCH_M)
    if len(shooters) != 1:
        return {"skip": "ambiguous" if shooters else "shooter-not-seen"}
    shooter = shooters[0]
    others = [tr for tr in tracks if tr is not shooter]
    before = {b["id"]: b for b in hit["before"]}
    near = [before[s["id"]] for s in hit["finish"]["struck"]
            if math.hypot(before[s["id"]]["x"] - centre[0], before[s["id"]]["y"] - centre[1]) <= NEAR_M]
    if not near:
        return {"skip": "struck-not-seen"}
    found = {b["id"]: _candidates(others, COLORS.index(b["color"]), (b["x"], b["y"]), STRUCK_M) for b in near}
    first = min(near, key=lambda b: math.hypot(b["x"] - centre[0], b["y"] - centre[1]))
    if len(found[first["id"]]) != 1:
        return {"skip": "ambiguous" if found[first["id"]] else "struck-not-seen"}
    target = found[first["id"]][0]["seed"]

    v_before = fit_velocity(shooter["pts"], contact_t, BEFORE_S)
    if v_before is None:
        return {"skip": "few-before"}
    # Carried along its incoming line, the shooter is 2R from the struck stone's centre at
    # distance s on: the entering root of |at + u s - target| = 2R.
    at = shooter["seed"]
    speed = math.hypot(v_before["vx"], v_before["vy"])
    ux, uy = v_before["vx"] / speed, v_before["vy"] / speed
    dx, dy = target[0] - at[0], target[1] - at[1]
    proj = ux * dx + uy * dy
    disc = proj * proj - (dx * dx + dy * dy - (2 * R_STONE) ** 2)
    if disc < 0:
        return {"skip": "misses"}
    s = proj - math.sqrt(disc)
    touch_t = contact_t + s / speed

    struck = []
    for b in near:
        c = found[b["id"]]
        one = c[0] if len(c) == 1 else None
        struck.append({"id": b["id"], "at": _xy(one["seed"]) if one else None,
                       "v_after": fit_velocity(one["pts"], touch_t, AFTER_S) if one else None})
    v_after = fit_velocity(shooter["pts"], touch_t, AFTER_S)
    if v_after is None or next(x for x in struck if x["id"] == first["id"])["v_after"] is None:
        return {"skip": "few-after"}
    return {"touch": {"id": first["id"], "dt": round(touch_t - contact_t, 3), **_xy((at[0] + ux * s, at[1] + uy * s))},
            "shooter_at": _xy(at), "shooter_v_before": v_before, "shooter_v_after": v_after, "struck": struck}


def find_shot(doc, hit):
    """The shot of the hit's end whose track has a sample at contact_t."""
    for game in doc.get("games") or []:
        for end in game.get("ends") or []:
            if end.get("number") != hit["end"]:
                continue
            for shot in end.get("shots") or []:
                track = shot.get("track") or []
                if any(abs(p[0] - hit["contact_t"]) < 0.005 for p in track):
                    return shot
    return None


def _read_jsonl(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def run(hits_path, tl_dir, caches, out_path, log=lambda m: print(m, file=sys.stderr)):
    rows = [r for r in _read_jsonl(hits_path) if replayable(r) and r.get("contact_t") is not None]
    paths = sorted(p for c in caches for p in Path(c).glob("*.npz"))
    spans = {}
    for p in paths:
        with np.load(p) as z:
            ts = z["ts"]
        if len(ts):
            spans[p] = (float(ts[0]), float(ts[-1]))
    log(f"{len(rows)} rows; {len(spans)} cache files")
    loaded, docs, counts = {}, {}, {}

    def frames_of(p):
        if p not in loaded:
            loaded[p] = load_frames(p)
        return loaded[p]

    with open(out_path, "w") as out:
        for i, hit in enumerate(rows):
            sid = hit["sid"]
            if sid not in docs:
                docs.clear()
                docs[sid] = json.loads((Path(tl_dir) / f"{sid}.json").read_text())
            doc = docs[sid]
            shot = find_shot(doc, hit)
            if shot is None:
                raise ValueError(f"{sid} end {hit['end']}: no shot with a track sample at {hit['contact_t']}")
            clock = (doc.get("source") or {}).get("clock")
            track = camera_track(shot["track"], clock)
            t_contact = camera_track([[hit["contact_t"], 0, 0]], clock)[0][0]
            t_lo, t_hi = track[0][0] - FRAME_S, track[-1][0] + FRAME_S
            near = {p: frames_of(p) for p, (a, b) in spans.items() if a <= t_hi and b >= t_lo}
            key, frac = best_file(near, track, hit["color"])
            row = {"sid": sid, "end": hit["end"], "rock": hit["rock"], "contact_t": hit["contact_t"]}
            if key is None:
                m = {"match": round(frac, 3), "skip": "no-file"}
            else:
                m = {"file": key.name, "match": round(frac, 3), **measure(loaded[key], hit, track, t_contact)}
            row.update(m)
            counts[m.get("skip", "measured")] = counts.get(m.get("skip", "measured"), 0) + 1
            out.write(json.dumps(row) + "\n")
            if (i + 1) % 200 == 0:
                log(f"{i + 1}/{len(rows)} {counts}")
    log(f"done: {counts}")
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hits", required=True)
    ap.add_argument("--tl", required=True)
    ap.add_argument("--caches", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    run(a.hits, a.tl, a.caches, a.out)


if __name__ == "__main__":
    main()
