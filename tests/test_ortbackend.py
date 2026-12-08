"""Running the models as ONNX (`detect/ortbackend.py`), as the desktop app does."""

import numpy as np
import pytest

from curling_score import weights as weights_mod
from curling_score.detect import ortbackend, releasemodel

CPU, DML, CUDA = ortbackend.CPU, ortbackend.DML, ortbackend.CUDA


class TestProviders:
    def test_the_cpu_when_there_is_no_gpu(self, monkeypatch):
        monkeypatch.delenv(ortbackend.CPU_ENV_VAR, raising=False)
        assert ortbackend.providers([CPU]) == [CPU]
        assert not ortbackend.accelerated([CPU])

    def test_directml_first_when_it_is_there(self, monkeypatch):
        monkeypatch.delenv(ortbackend.CPU_ENV_VAR, raising=False)
        assert ortbackend.providers([DML, CPU]) == [DML, CPU]
        assert ortbackend.accelerated([DML, CPU])

    def test_cuda_before_directml(self, monkeypatch):
        monkeypatch.delenv(ortbackend.CPU_ENV_VAR, raising=False)
        assert ortbackend.providers([DML, CUDA, CPU]) == [CUDA, CPU]

    def test_the_cpu_when_asked_for(self, monkeypatch):
        monkeypatch.setenv(ortbackend.CPU_ENV_VAR, "1")
        assert ortbackend.providers([DML, CPU]) == [CPU]

    def test_a_request_for_the_cpu_alone_gets_the_gpu_first(self, monkeypatch):
        monkeypatch.delenv(ortbackend.CPU_ENV_VAR, raising=False)
        assert ortbackend._best_first([CPU], [DML, CPU]) == [DML, CPU]
        assert ortbackend._best_first(None, [DML, CPU]) == [DML, CPU]

    def test_a_request_naming_another_provider_is_left_alone(self):
        asked = [(CUDA, {"device_id": 1}), CPU]
        assert ortbackend._best_first(asked, [DML, CUDA, CPU]) is asked


class TestWeightsDir:
    def test_an_onnx_file_there_wins(self, tmp_path, monkeypatch):
        monkeypatch.delenv(weights_mod.ENV_VAR, raising=False)
        monkeypatch.setenv(weights_mod.DIR_ENV_VAR, str(tmp_path))
        (tmp_path / "overhead-3.onnx").write_bytes(b"x")
        (tmp_path / "overhead-3.pt").write_bytes(b"x")
        assert weights_mod.default_path() == tmp_path / "overhead-3.onnx"

    def test_a_pt_there_is_used_when_there_is_no_onnx(self, tmp_path, monkeypatch):
        monkeypatch.delenv(weights_mod.ENV_VAR, raising=False)
        monkeypatch.setenv(weights_mod.DIR_ENV_VAR, str(tmp_path))
        (tmp_path / "overhead-3.pt").write_bytes(b"x")
        assert weights_mod.default_path() == tmp_path / "overhead-3.pt"

    def test_every_model_resolves_through_it(self, tmp_path, monkeypatch):
        for var in (weights_mod.SIDE_ENV_VAR, weights_mod.BROOM_ENV_VAR,
                    weights_mod.SPIN_ENV_VAR, weights_mod.RELEASE_ENV_VAR,
                    weights_mod.RECEIVING_ENV_VAR):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv(weights_mod.DIR_ENV_VAR, str(tmp_path))
        for name in ("long-1", "broom4", "spin1", "release1", "overhead-5"):
            (tmp_path / f"{name}.onnx").write_bytes(b"x")
        assert weights_mod.side_path() == tmp_path / "long-1.onnx"
        assert weights_mod.broom_path() == tmp_path / "broom4.onnx"
        assert weights_mod.spin_path() == tmp_path / "spin1.onnx"
        assert weights_mod.release_path() == tmp_path / "release1.onnx"
        assert weights_mod.receiving_path() == tmp_path / "overhead-5.onnx"

    def test_a_pinned_model_still_beats_it(self, tmp_path, monkeypatch):
        pinned = tmp_path / "pinned.pt"
        pinned.write_bytes(b"x")
        (tmp_path / "overhead-3.onnx").write_bytes(b"x")
        monkeypatch.setenv(weights_mod.DIR_ENV_VAR, str(tmp_path))
        monkeypatch.setenv(weights_mod.ENV_VAR, str(pinned))
        assert weights_mod.default_path() == pinned


class TestLoadYolo:
    def test_an_onnx_model_is_told_its_task(self, monkeypatch):
        import ultralytics

        made = []
        monkeypatch.setattr(ultralytics, "YOLO", lambda *a, **kw: made.append((a, kw)) or "m")
        monkeypatch.setattr(ortbackend, "install", lambda: True)
        ortbackend.load_yolo("w/spin1.onnx", task="pose")
        ortbackend.load_yolo("w/broom4.onnx")
        ortbackend.load_yolo("w/broom4.pt")
        assert made == [(("w/spin1.onnx",), {"task": "pose"}),
                        (("w/broom4.onnx",), {"task": "detect"}),
                        (("w/broom4.pt",), {})]


def _tiny_release_onnx(path):
    """A stand-in for the exported release model: ``(N, 3, H, W)`` -> ``(N, 1)``."""
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnx")

    torch.manual_seed(0)
    net = torch.nn.Sequential(
        torch.nn.Conv2d(3, 4, 3, stride=2), torch.nn.ReLU(),
        torch.nn.AdaptiveAvgPool2d(1), torch.nn.Flatten(), torch.nn.Linear(4, 1)).eval()
    torch.onnx.export(net, (torch.rand(2, 3, 64, 96),), str(path), opset_version=17,
                      dynamo=False, input_names=["x"], output_names=["logit"],
                      dynamic_axes={"x": {0: "n", 2: "h", 3: "w"}, "logit": {0: "n"}})
    return net


class TestReleaseOnnx:
    def test_p_off_matches_the_torch_model(self, tmp_path):
        pytest.importorskip("onnxruntime")
        torch = pytest.importorskip("torch")
        net = _tiny_release_onnx(tmp_path / "r.onnx")
        stacks = np.random.default_rng(1).random((5, 3, 107, 160), dtype=np.float32)
        got = releasemodel.p_off(releasemodel.OnnxModel(str(tmp_path / "r.onnx")), stacks)
        with torch.no_grad():
            want = torch.sigmoid(net(releasemodel.prepare(torch.from_numpy(stacks)))).reshape(-1)
        assert got.shape == (5,)
        assert np.allclose(got, want.numpy(), atol=1e-5)

    def test_load_picks_onnx_by_suffix(self, tmp_path):
        pytest.importorskip("onnxruntime")
        _tiny_release_onnx(tmp_path / "r.onnx")
        releasemodel._load.cache_clear()
        assert isinstance(releasemodel._load(str(tmp_path / "r.onnx")), releasemodel.OnnxModel)

    def test_an_onnx_release_model_runs_where_onnx_has_a_gpu(self, tmp_path, monkeypatch):
        (tmp_path / "release1.onnx").write_bytes(b"x")
        monkeypatch.setenv(weights_mod.RELEASE_ENV_VAR, str(tmp_path / "release1.onnx"))
        monkeypatch.delenv(releasemodel.CPU_ENV_VAR, raising=False)
        monkeypatch.setattr(ortbackend, "accelerated", lambda available=None: True)
        assert releasemodel.runs_here()
        monkeypatch.setattr(ortbackend, "accelerated", lambda available=None: False)
        assert not releasemodel.runs_here()
        monkeypatch.setenv(releasemodel.CPU_ENV_VAR, "1")
        assert releasemodel.runs_here()


def test_install_makes_sessions_prefer_the_gpu(tmp_path, monkeypatch):
    onnxruntime = pytest.importorskip("onnxruntime")
    _tiny_release_onnx(tmp_path / "r.onnx")
    asked = []
    monkeypatch.setattr(ortbackend, "_best_first",
                        lambda requested, available=None: asked.append(requested) or [CPU])
    shipped = onnxruntime.InferenceSession
    monkeypatch.setattr(onnxruntime, "InferenceSession",
                        getattr(shipped, "_ortbackend_base", shipped))
    ortbackend.install.cache_clear()
    try:
        assert ortbackend.install()
        session = onnxruntime.InferenceSession(str(tmp_path / "r.onnx"),
                                               providers=["CPUExecutionProvider"])
        assert session.get_providers() == [CPU]
        assert asked == [["CPUExecutionProvider"]]
    finally:
        ortbackend.install.cache_clear()


def test_loading_an_onnx_model_turns_ultralytics_autoinstall_off(monkeypatch):
    """ultralytics would pip-install plain onnxruntime over the DirectML build."""
    import ultralytics
    from ultralytics.utils import checks

    monkeypatch.setattr(checks, "AUTOINSTALL", True)
    monkeypatch.setenv("YOLO_AUTOINSTALL", "true")
    monkeypatch.setattr(ultralytics, "YOLO", lambda *a, **kw: "m")
    monkeypatch.setattr(ortbackend, "install", lambda: True)
    ortbackend.load_yolo("w/broom4.onnx")
    assert checks.AUTOINSTALL is False
    assert __import__("os").environ["YOLO_AUTOINSTALL"] == "false"


def test_the_page_says_when_onnxruntime_will_not_load(monkeypatch):
    import builtins

    real = builtins.__import__

    def fake(name, *a, **kw):
        if name == "onnxruntime":
            raise ImportError("DLL load failed")
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake)
    assert "will not load" in ortbackend.device_name()


def test_sessions_count_their_calls_time_and_shapes(tmp_path, monkeypatch):
    onnxruntime = pytest.importorskip("onnxruntime")
    _tiny_release_onnx(tmp_path / "release1.onnx")
    shipped = onnxruntime.InferenceSession
    monkeypatch.setattr(onnxruntime, "InferenceSession",
                        getattr(shipped, "_ortbackend_base", shipped))
    monkeypatch.setattr(ortbackend, "_stats", {})
    ortbackend.install.cache_clear()
    try:
        ortbackend.install()
        session = onnxruntime.InferenceSession(str(tmp_path / "release1.onnx"),
                                               providers=[CPU])
        for n in (1, 2, 2):
            session.run(None, {"x": np.zeros((n, 3, 64, 96), np.float32)})
        assert ortbackend.stats().startswith("release1 3 calls ")
        assert ortbackend.stats().endswith(" 2 shapes")
    finally:
        ortbackend.install.cache_clear()


def test_directml_runs_one_at_a_time_and_other_providers_do_not_wait():
    assert ortbackend._lock_for(ortbackend.DML) is ortbackend._GPU_LOCK
    with ortbackend._lock_for(CPU):          # a no-op context, not the GPU lock
        assert not ortbackend._GPU_LOCK.locked()


def test_the_lock_can_be_turned_off_for_the_crash_repro(monkeypatch):
    monkeypatch.setenv(ortbackend.NO_LOCK_ENV_VAR, "1")
    assert ortbackend._lock_for(ortbackend.DML) is not ortbackend._GPU_LOCK



def test_a_session_holds_its_providers_lock_across_each_run(tmp_path, monkeypatch):
    onnxruntime = pytest.importorskip("onnxruntime")
    _tiny_release_onnx(tmp_path / "release1.onnx")

    class Counting:
        held = entered = 0

        def __enter__(self):
            Counting.entered += 1
            Counting.held += 1

        def __exit__(self, *_):
            Counting.held -= 1

    shipped = onnxruntime.InferenceSession
    base = getattr(shipped, "_ortbackend_base", shipped)
    monkeypatch.setattr(onnxruntime, "InferenceSession", base)
    monkeypatch.setattr(ortbackend, "_lock_for", lambda provider: Counting())
    seen = []
    real_run = base.run
    monkeypatch.setattr(base, "run", lambda self, *a, **k: seen.append(Counting.held) or real_run(self, *a, **k))
    ortbackend.install.cache_clear()
    try:
        ortbackend.install()
        session = onnxruntime.InferenceSession(str(tmp_path / "release1.onnx"), providers=[CPU])
        session.run(None, {"x": np.zeros((1, 3, 64, 96), np.float32)})
        session.run(None, {"x": np.zeros((2, 3, 64, 96), np.float32)})
    finally:
        ortbackend.install.cache_clear()
    assert seen == [1, 1] and Counting.entered == 3 and Counting.held == 0   # the build + 2 runs



def test_a_session_is_built_under_its_providers_lock(tmp_path, monkeypatch):
    onnxruntime = pytest.importorskip("onnxruntime")
    _tiny_release_onnx(tmp_path / "release1.onnx")
    asked = []

    class Recording:
        def __init__(self, provider):
            asked.append(provider)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    shipped = onnxruntime.InferenceSession
    monkeypatch.setattr(onnxruntime, "InferenceSession", getattr(shipped, "_ortbackend_base", shipped))
    monkeypatch.setattr(ortbackend, "_lock_for", Recording)
    monkeypatch.setattr(ortbackend, "_best_first",
                        lambda requested, available=None: [ortbackend.DML, CPU])
    real_init = onnxruntime.InferenceSession.__init__

    def init_on_cpu(self, path, sess_options=None, providers=None, provider_options=None, **kw):
        # No DirectML here: build on the CPU, but the lock was asked for DirectML.
        real_init(self, path, sess_options, providers=[CPU], **kw)

    monkeypatch.setattr(onnxruntime.InferenceSession, "__init__", init_on_cpu)
    ortbackend.install.cache_clear()
    try:
        ortbackend.install()
        onnxruntime.InferenceSession(str(tmp_path / "release1.onnx"), providers=[CPU])
    finally:
        ortbackend.install.cache_clear()
    assert asked[0] == ortbackend.DML
