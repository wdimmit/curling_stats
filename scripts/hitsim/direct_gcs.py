"""The direct check's measurements over the cloud copies of the workers' detection caches.

    gcloud storage cp -n "gs://<bucket>/detcache/<video>/*.npz" <dir>/<video>/     # per wanted video
    python scripts/hitsim/direct_gcs.py --hits hits.jsonl --tl <tl dir> --caches <dir> --out direct-gcs.jsonl

A worker uploads every detection cache file it writes analysing a VOD to the store as
detcache/<video>/<digest>.npz (service/worker.py; live runs upload none), so the cloud holds the
detections of every recorded game the workers read, where a laptop cache holds only its own. The
files are copied per video into <dir>/<video>/; this runs direct_track.run once per video over that
video's directory alone -- run keeps every file it reads in memory, and one game's files are a few
tens of MB where all of them are gigabytes -- and writes the rows of every hit whose video has a
directory, in hits.jsonl order. A row's `file` is "<video>/<digest>.npz".
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import direct_track  # noqa: E402


def by_video(hits, video_of, have):
    """The hit rows grouped by their game's video, for the videos in `have`, each in hits order."""
    out = {}
    for h in hits:
        v = video_of[h["sid"]]
        if v in have:
            out.setdefault(v, []).append(h)
    return out


def run(hits_path, tl_dir, caches, out_path, log=print):
    hits = [json.loads(line) for line in open(hits_path) if line.strip()]
    video_of = {sid: json.loads((Path(tl_dir) / f"{sid}.json").read_text())["source"]["video_id"]
                for sid in {h["sid"] for h in hits}}
    have = {p.name for p in Path(caches).iterdir() if p.is_dir() and any(p.glob("*.npz"))}
    rows, tally = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        hp, op = Path(tmp) / "hits.jsonl", Path(tmp) / "out.jsonl"
        for v, hs in sorted(by_video(hits, video_of, have).items()):
            hp.write_text("".join(json.dumps(h) + "\n" for h in hs))
            counts = direct_track.run(hp, tl_dir, [Path(caches) / v], op, log=lambda m: None)
            for r in map(json.loads, open(op)):
                rows[(r["sid"], r["end"], r["rock"])] = r
            for k, n in counts.items():
                tally[k] = tally.get(k, 0) + n
            log(f"{v}: {len(hs)} rows, {counts}")
    with open(out_path, "w") as out:
        for h in hits:
            r = rows.get((h["sid"], h["end"], h["rock"]))
            if r is not None:
                out.write(json.dumps(r) + "\n")
    log(f"done: {tally}")
    return tally


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hits", required=True)
    ap.add_argument("--tl", required=True)
    ap.add_argument("--caches", required=True, help="the directory holding one <video>/ directory per video")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    run(a.hits, a.tl, a.caches, a.out)


if __name__ == "__main__":
    main()
