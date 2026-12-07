"""Export the production models to ONNX for the Windows desktop app.

    python scripts/export_onnx.py [--out weights/onnx] [--check]

The desktop app runs the models on ONNX Runtime so that any GPU (DirectML) or
the CPU can read them (`detect/ortbackend.py`). Each model is exported from the
same ``.pt`` the hosted worker reads -- whatever `weights.py` resolves -- to
``<stem>.onnx``, which is the name ``CURLING_SCORE_WEIGHTS_DIR`` looks for.

The YOLO models keep a dynamic batch and image size, so the pipeline's
batching and ``imgsz`` choices hold as they are. The release model is
`releasemodel.build()`'s ResNet-18 in float32, taking what
`releasemodel.prepare` gives it.

``--check`` runs each export against its ``.pt`` on random inputs (release) or
the model's own sample image (YOLO) on the CPU and prints how far apart they
are. The real check is `tests/test_ortbackend.py` and a timeline A/B
(`scripts/compare_timelines.py`).
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np

from curling_score import weights as weights_mod

OPSET = 17

# Name -> resolver. The order is the order they are exported in.
YOLO_MODELS = {
    "stones": weights_mod.default_path,
    "receiving": weights_mod.receiving_path,
    "side": weights_mod.side_path,
    "broom": weights_mod.broom_path,
    "spin": weights_mod.spin_path,
}


CLUB_ROLES = {"overhead_model": "stones", "side_model": "side", "broom_model": "broom"}


def club_models():
    """``(role, path)`` for every model a club profile names, each club's in
    turn. A named file that is missing raises (`weights._club_model`): an
    installer without a club's model would read that club with Granite's."""
    from curling_score import clubs

    for club in clubs.CLUBS.values():
        for attr, role in CLUB_ROLES.items():
            path = weights_mod._club_model(attr, club)
            if path is not None:
                yield f"{club.name} {role}", Path(path)


def export_yolo(pt: Path, out: Path) -> Path:
    from ultralytics import YOLO

    made = Path(YOLO(str(pt)).export(format="onnx", dynamic=True, opset=OPSET,
                                     simplify=True, verbose=False))
    dest = out / (pt.stem + ".onnx")
    if made.resolve() != dest.resolve():
        shutil.move(str(made), dest)
    return dest


def export_release(pt: Path, out: Path) -> Path:
    import torch

    from curling_score.detect import releasemodel
    from curling_score.game import releasetime

    model = releasemodel.build()
    state = torch.load(str(pt), map_location="cpu", weights_only=True)
    model.load_state_dict({k: v.float() if v.is_floating_point() else v
                           for k, v in state.items()})
    model.eval()
    width, height = releasetime.CROP_PX
    dummy = releasemodel.prepare(torch.rand(2, 3, height, width))
    dest = out / (pt.stem + ".onnx")
    torch.onnx.export(
        model, (dummy,), str(dest), opset_version=OPSET, dynamo=False,
        input_names=["x"], output_names=["logit"],
        dynamic_axes={"x": {0: "n", 2: "h", 3: "w"}, "logit": {0: "n"}},
    )
    return dest


def check_release(pt: Path, onnx_path: Path) -> float:
    import torch

    from curling_score.detect import releasemodel
    from curling_score.game import releasetime

    width, height = releasetime.CROP_PX
    stacks = np.random.default_rng(0).random((16, 3, height, width), dtype=np.float32)
    torch_model = releasemodel.build()
    state = torch.load(str(pt), map_location="cpu", weights_only=True)
    torch_model.load_state_dict({k: v.float() if v.is_floating_point() else v
                                 for k, v in state.items()})
    a = releasemodel.p_off(torch_model.eval(), stacks)
    b = releasemodel.p_off(releasemodel.OnnxModel(str(onnx_path)), stacks)
    return float(np.abs(a - b).max())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", default="weights/onnx")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    done = {}
    for role, resolve in YOLO_MODELS.items():
        pt = resolve()
        if pt is None:
            print(f"{role}: no model configured, skipped", file=sys.stderr)
            continue
        pt = Path(pt)
        if pt.stem in done:
            continue
        done[pt.stem] = export_yolo(pt, out)
        print(f"{role}: {pt} -> {done[pt.stem]}")

    # Each club's own detectors (`clubs.Club.overhead_model` and the rest), so
    # the app reads another club's stream with the models trained on it.
    for club_role, pt in club_models():
        if pt.stem in done:
            continue
        done[pt.stem] = export_yolo(pt, out)
        print(f"{club_role}: {pt} -> {done[pt.stem]}")

    release = weights_mod.release_path()
    if release is not None:
        dest = export_release(Path(release), out)
        print(f"release: {release} -> {dest}")
        if args.check:
            print(f"release: max |p_off| difference {check_release(Path(release), dest):.5f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
