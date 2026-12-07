"""Run the stone detector the way an end does -- two copies on two threads,
batches of full-resolution panels -- to reproduce (or rule out) the DirectML
access violation the desktop app hit at the start of every first end.

    python scripts/dml_stress.py [--threads 2] [--batches 6] [--batch 64]

``CURLING_SCORE_ORT_NO_LOCK=1`` lets the sessions run concurrently, as before
the fix in `ortbackend`. A crash ends the process (0xC0000005 on Windows), so
run each arm in its own process.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

import numpy as np


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batches", type=int, default=6)
    parser.add_argument("--batch", type=int, default=64)
    args = parser.parse_args(argv)

    from curling_score import weights
    from curling_score.detect import ortbackend

    path = weights.default_path()
    models = [ortbackend.load_yolo(path) for _ in range(args.threads)]
    rng = np.random.default_rng(0)
    # The end's panel: 294 wide, 527 high, as on the Granite stream.
    panels = [rng.integers(0, 255, (527, 294, 3), dtype=np.uint8) for _ in range(args.batch)]
    for m in models:                           # load the sessions on this thread, as the app does
        m.predict(panels[:1], imgsz=448, conf=0.25, verbose=False)
    print(f"{path.name} on {ortbackend.device_name()}, {args.threads} threads x "
          f"{args.batches} batches of {args.batch}", flush=True)

    errors = []

    def work(k):
        try:
            for i in range(args.batches):
                t = time.perf_counter()
                models[k].predict(panels, imgsz=448, conf=0.25, verbose=False)
                print(f"  thread {k} batch {i}: {time.perf_counter() - t:.1f} s", flush=True)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(k,)) for k in range(args.threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(ortbackend.stats(), flush=True)
    if errors:
        print("errors:", errors, flush=True)
        return 1
    print("finished", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
