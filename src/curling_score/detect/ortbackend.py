"""Running the models as ONNX, on whatever GPU the machine has.

The hosted worker reads the ``.pt`` weights with CUDA torch. The Windows
desktop app cannot count on an NVIDIA card, so it ships the same models
exported to ONNX (`scripts/export_onnx.py`) and runs them on ONNX Runtime's
DirectML provider, which drives NVIDIA, AMD and Intel GPUs alike, falling back
to the CPU.

Ultralytics reads an ``.onnx`` file itself -- the same letterbox, decode and
NMS as for a ``.pt`` -- but only ever asks ONNX Runtime for CUDA, CoreML or the
CPU. :func:`install` wraps ``onnxruntime.InferenceSession`` so a request for
the CPU alone is given DirectML first when it is there. Nothing else about how
ultralytics runs a model changes, so the boxes come out of the same code.

``CURLING_SCORE_ORT_CPU=1`` keeps every session on the CPU (to time the
fallback, or to get round a driver that misbehaves).
"""
from __future__ import annotations

import functools
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

DML = "DmlExecutionProvider"
CUDA = "CUDAExecutionProvider"
CPU = "CPUExecutionProvider"
CPU_ENV_VAR = "CURLING_SCORE_ORT_CPU"


def is_onnx(path) -> bool:
    return path is not None and Path(str(path)).suffix.lower() == ".onnx"


def _available() -> list[str]:
    try:
        import onnxruntime
    except ImportError:
        return []
    return list(onnxruntime.get_available_providers())


def providers(available=None) -> list[str]:
    """The providers to run a session on, best first."""
    available = _available() if available is None else list(available)
    if os.environ.get(CPU_ENV_VAR) == "1":
        return [CPU]
    for gpu in (CUDA, DML):
        if gpu in available:
            return [gpu, CPU]
    return [CPU]


def accelerated(available=None) -> bool:
    """Whether ONNX sessions will run on a GPU here."""
    return providers(available)[0] != CPU


def _best_first(requested, available=None):
    """``requested`` with a GPU put in front when it asked for the CPU alone.

    A request naming any other provider is left as it is: it knew what it
    wanted. Entries may be names or ``(name, options)`` pairs."""
    names = [p[0] if isinstance(p, (tuple, list)) else p for p in (requested or [])]
    if names and set(names) != {CPU}:
        return requested
    return providers(available)


@functools.lru_cache(maxsize=1)
def install() -> bool:
    """Make every ``onnxruntime.InferenceSession`` prefer the GPU. Idempotent;
    False when ONNX Runtime is not installed."""
    try:
        import onnxruntime
    except ImportError:
        return False
    # The class ONNX Runtime shipped, even if an earlier install wrapped it.
    base = getattr(onnxruntime.InferenceSession, "_ortbackend_base",
                   onnxruntime.InferenceSession)

    class Session(base):
        _ortbackend_base = base

        def __init__(self, path_or_bytes, sess_options=None, providers=None,
                     provider_options=None, **kwargs):
            chosen = _best_first(providers)
            if chosen is not providers:
                provider_options = None
            names = [p[0] if isinstance(p, (tuple, list)) else p for p in (chosen or [])]
            # A session is built on DirectML under the same lock as Run: the
            # last crash had one detect thread building its session (ultralytics
            # does it at the first predict) while the other ran.
            with _lock_for(names[0] if names else CPU):
                super().__init__(path_or_bytes, sess_options, providers=chosen,
                                 provider_options=provider_options, **kwargs)
            self._ortbackend_name = (Path(str(path_or_bytes)).stem
                                     if isinstance(path_or_bytes, (str, os.PathLike)) else "model")
            self._ortbackend_lock = _lock_for(self.get_providers()[0])
            log.info("onnx session on %s", self.get_providers()[0])

        def run(self, output_names, input_feed, run_options=None):
            with self._ortbackend_lock:
                start = time.perf_counter()
                try:
                    return super().run(output_names, input_feed, run_options)
                finally:
                    _record(self._ortbackend_name, time.perf_counter() - start, input_feed)

    onnxruntime.InferenceSession = Session
    return True


# DirectML runs one Run (or session build) at a time across the process. ONNX Runtime documents
# that a DirectML session takes no concurrent Run calls; an end's stone
# detection runs two sessions of the same model on two threads
# (`sequence._DetectBehind`), and on an RTX 4070 (2026-12-07, three times) the
# app died of an access violation inside Run seconds into the first end's
# detection -- the first place two sessions overlap. The letterbox and NMS
# either side of Run still overlap; only the GPU work queues.
_GPU_LOCK = threading.Lock()
NO_LOCK_ENV_VAR = "CURLING_SCORE_ORT_NO_LOCK"     # for the crash repro only


def _lock_for(provider: str):
    import contextlib

    if provider == DML and os.environ.get(NO_LOCK_ENV_VAR) != "1":
        return _GPU_LOCK
    return contextlib.nullcontext()


# Per model: [calls, seconds, the input shapes seen]. A GPU provider can be
# slow on a shape it has not seen (it builds its kernels for each), so the
# count of shapes is what tells that apart from slow running.
_stats: dict[str, list] = {}
_stats_lock = threading.Lock()


def _record(name: str, seconds: float, feed) -> None:
    shapes = tuple(tuple(getattr(v, "shape", ())) for v in (feed or {}).values())
    with _stats_lock:
        entry = _stats.setdefault(name, [0, 0.0, set()])
        entry[0] += 1
        entry[1] += seconds
        entry[2].add(shapes)


def stats() -> str:
    """Each model's calls, time inside ONNX Runtime and input shapes so far,
    busiest first: "overhead-5 1200 calls 64.1 s 3 shapes; ..."."""
    with _stats_lock:
        rows = sorted(_stats.items(), key=lambda kv: -kv[1][1])
        return "; ".join(f"{name} {calls} calls {secs:.1f} s {len(shapes)} shapes"
                         for name, (calls, secs, shapes) in rows)


def load_yolo(path, task: str | None = None):
    """An ultralytics model from ``path``, ``.pt`` or ``.onnx``.

    An exported file does not carry its task the way a checkpoint does, and
    ultralytics guesses it from the file name, so a pose model must say so."""
    from ultralytics import YOLO

    if is_onnx(path):
        no_autoinstall()
        install()
        return YOLO(str(path), task=task or "detect")
    return YOLO(str(path))


def no_autoinstall() -> None:
    """Stop ultralytics pip-installing packages it thinks are missing.

    Loading an ``.onnx`` model, it checks for the distributions ``onnx`` and
    ``onnxruntime`` by name. The desktop app ships ``onnxruntime-directml``,
    which provides the same module under another name, so the check fails
    and, left on, ultralytics runs ``pip install onnxruntime`` into the app's
    Python mid-run: the plain build lands in the same folder as the DirectML
    one, whose DLLs Windows holds locked, and the module no longer imports
    (seen on an RTX 4070 PC, 2026-12-07: "ONNX Runtime not installed"). With
    auto-install off the check only logs, and the import that follows finds
    the DirectML build."""
    os.environ["YOLO_AUTOINSTALL"] = "false"
    try:
        from ultralytics.utils import checks
    except ImportError:
        return
    checks.AUTOINSTALL = False


def session(path):
    """A plain ONNX Runtime session for a model ultralytics does not run."""
    import onnxruntime

    install()
    return onnxruntime.InferenceSession(str(path), providers=providers())


def device_name() -> str:
    """What the models will run on, for people: "DirectML (GPU)", "CPU"."""
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return "CPU (ONNX Runtime will not load: reinstall the app)"
    best = providers()[0]
    return {DML: "DirectML (GPU)", CUDA: "CUDA (GPU)"}.get(best, "CPU")
