"""Regression coverage for actual decoder readiness and CPU fallback."""
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from transcriber import SR, Transcriber


@pytest.fixture
def startup(monkeypatch, tmp_path):
    import config
    import transcriber

    monkeypatch.setattr(config, "APP_DIR", str(tmp_path))
    monkeypatch.setattr(transcriber, "_add_cuda_dll_dirs", lambda: None)
    events = []
    calls = []
    failures = set()
    vads = []
    stt = Transcriber.__new__(Transcriber)
    stt.emit = events.append
    stt.status = "off"
    stt.status_detail = ""
    stt.model = None
    stt.model_key = None
    stt.vad = None

    class FakeModel:
        def __init__(self, src, device, compute_type):
            self.device = device
            calls.append(("construct", src, device, compute_type))

        def transcribe(self, audio, language, beam_size):
            assert audio.dtype == np.float32 and audio.shape == (SR,)
            assert language == "en" and beam_size == 1

            def segments():
                calls.append(("decode", self.device))
                if self.device in failures:
                    raise RuntimeError(f"{self.device} decode unavailable")
                yield SimpleNamespace(text="")

            return segments(), None

    def vad():
        vads.append("loaded")
        return object()

    ct = ModuleType("ctranslate2")
    ct.get_cuda_device_count = lambda: 1
    fw = ModuleType("faster_whisper")
    fw.WhisperModel = FakeModel
    fv = ModuleType("faster_whisper.vad")
    fv.get_vad_model = vad
    monkeypatch.setitem(sys.modules, "ctranslate2", ct)
    monkeypatch.setitem(sys.modules, "faster_whisper", fw)
    monkeypatch.setitem(sys.modules, "faster_whisper.vad", fv)
    return stt, events, calls, failures, vads


def test_cuda_generator_failure_falls_back_to_probed_cpu(startup):
    stt, events, calls, failures, vads = startup
    failures.add("cuda")
    assert stt._ensure_model({"model": "large-v3-turbo", "device": "auto"})
    assert calls == [
        ("construct", "large-v3-turbo", "cuda", "float16"), ("decode", "cuda"),
        ("construct", "small", "cpu", "int8"), ("decode", "cpu"),
    ]
    assert stt.device_used == "cpu"
    assert stt.model_name == "small"
    assert vads == ["loaded"]
    assert events[-1]["status"] == "ready"
    assert all(event["status"] != "ready" for event in events[:-1])


def test_cpu_probe_failure_does_not_report_ready(startup):
    stt, events, calls, failures, vads = startup
    failures.update(("cuda", "cpu"))
    assert not stt._ensure_model({"model": "large-v3-turbo", "device": "auto"})
    assert calls[-1] == ("decode", "cpu")
    assert stt.model is None
    assert not vads
    assert events[-1]["status"] == "error"


def test_successful_cpu_probe_reuses_model(startup):
    stt, events, calls, failures, vads = startup
    cfg = {"model": "large-v3-turbo", "device": "cpu"}
    assert stt._ensure_model(cfg)
    assert stt._ensure_model(cfg)
    assert calls == [("construct", "small", "cpu", "int8"), ("decode", "cpu")]
    assert vads == ["loaded"]
    assert events[-1]["status"] == "ready"



def test_real_silero_vad_accepts_live_window():
    # The application's endpointing uses this direct API even with vad_filter=False.
    from faster_whisper.vad import get_vad_model

    audio = np.zeros(62 * 512, dtype=np.float32)
    probs = np.asarray(get_vad_model()(audio)).reshape(-1)
    assert probs.shape == (62,)
    assert np.isfinite(probs).all()
    assert ((probs >= 0) & (probs <= 1)).all()
    assert probs.max() < 0.5
