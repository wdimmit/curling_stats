"""The release model: is the thrower's hand on the handle, or off it?

A ResNet-18 classifies a stack of three grey crops of the delivery lane from
the long camera facing the thrower (`releasetime.stacks` builds them) as "hand
on" (0) or "hand off" (1). `p_off` gives the probability of "off" per stack;
`game/releasetime.py` reads the release from where it flips. Loaded lazily,
like `spinmodel.default_model`, so importing this needs no torch, GPU or
weights.

The weights file is a float16 `state_dict` of :func:`build`'s model. On CUDA
the model runs in half precision, on the CPU in float32 -- and on the CPU only
when asked for (`CPU_ENV_VAR`).

The Windows desktop app ships the model exported to ONNX instead
(`scripts/export_onnx.py`: :func:`build`'s network, float32, fed what
:func:`prepare` gives). A ``.onnx`` weights file runs on ONNX Runtime --
DirectML on any GPU (`detect/ortbackend.py`) -- through the same
:func:`prepare` and batching.
"""
from __future__ import annotations

import functools
import logging
import os

import numpy as np

log = logging.getLogger(__name__)

# Without CUDA a read costs ~1.85 s a rock, ~30 s an end: a worker that lost
# its GPU would add about half again to a live end's time for the one field.
# So the read is off on a machine with no GPU unless this is "1".
CPU_ENV_VAR = "CURLING_SCORE_RELEASE_CPU"

INPUT_SCALE = 2.0
NORM = (0.45, 0.225)
BATCH = 128


def build():
    """The untrained network: a ResNet-18 with a single "hand off" logit."""
    import torch
    from torchvision.models import resnet18

    model = resnet18(weights=None)
    model.fc = torch.nn.Linear(512, 1)
    return model


def prepare(x):
    """A float tensor ``(N, 3, H, W)`` in 0..1, as the model reads it: upsampled
    by INPUT_SCALE (bilinear) and normalised with NORM. Training applies this
    after augmentation, so training and serving share the one transform."""
    import torch

    x = torch.nn.functional.interpolate(
        x, scale_factor=INPUT_SCALE, mode="bilinear", align_corners=False)
    return (x - NORM[0]) / NORM[1]


class OnnxModel:
    """The exported network behind `p_off`'s interface: ``(N, 3, H, W)``
    prepared float32 in, one logit per row out."""

    def __init__(self, path: str):
        from curling_score.detect import ortbackend

        self.session = ortbackend.session(path)
        self.input = self.session.get_inputs()[0].name

    def logits(self, x: np.ndarray) -> np.ndarray:
        return self.session.run(None, {self.input: x.astype("float32")})[0]


@functools.lru_cache(maxsize=2)
def _load(path: str):
    from curling_score.detect import ortbackend

    if ortbackend.is_onnx(path):
        return OnnxModel(path)

    import torch

    cuda = torch.cuda.is_available()
    model = build()
    # weights_only: a weights file must not be able to unpickle arbitrary code.
    state = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict({k: v.float() if v.is_floating_point() else v
                           for k, v in state.items()})
    model = model.half().cuda() if cuda else model.float()
    return model.eval()


def runs_here() -> bool:
    """Whether the release read runs on this machine: on a GPU, or on the CPU
    when `CPU_ENV_VAR` asks for it. An ONNX model's GPU is whatever ONNX
    Runtime can drive (`ortbackend.accelerated`), CUDA or not."""
    if os.environ.get(CPU_ENV_VAR) == "1":
        return True
    from curling_score import weights as weights_mod
    from curling_score.detect import ortbackend

    try:
        onnx = ortbackend.is_onnx(weights_mod.release_path())
    except FileNotFoundError:
        onnx = False
    if onnx:
        return ortbackend.accelerated()
    import torch

    return torch.cuda.is_available()


def default_model():
    """The release model, or None when none is configured, or when there is
    no GPU and the CPU was not asked for (`runs_here`)."""
    from curling_score import weights as weights_mod
    path = weights_mod.release_path()
    if path is None:
        return None
    if not runs_here():
        log.warning("no GPU: the release read is off (~30 s an end on the CPU); "
                    "set %s=1 to read releases on the CPU", CPU_ENV_VAR)
        return None
    return _load(str(path))


def p_off(model, stacks: np.ndarray) -> np.ndarray:
    """The probability the hand is off the handle, one per stack: ``stacks`` is
    ``(N, 3, H, W)`` float32 in 0..1, as `releasetime.stacks` gives it."""
    import torch

    if isinstance(model, OnnxModel):
        out = []
        for i in range(0, len(stacks), BATCH):
            x = prepare(torch.from_numpy(np.ascontiguousarray(stacks[i:i + BATCH])).float())
            logits = torch.from_numpy(model.logits(x.numpy()))
            out.append(torch.sigmoid(logits.float()).reshape(-1).numpy())
        return np.concatenate(out) if out else np.zeros(0, dtype="float32")

    param = next(model.parameters())
    out = []
    with torch.no_grad():
        for i in range(0, len(stacks), BATCH):
            x = torch.from_numpy(np.ascontiguousarray(stacks[i:i + BATCH])).to(param.device)
            logits = model(prepare(x.float()).to(param.dtype))
            out.append(torch.sigmoid(logits.float()).reshape(-1).cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0, dtype="float32")
