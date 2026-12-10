"""Loudness, peak and stereo measurements checked against known signals (EBU R128 / ITU-R BS.1770)."""
import numpy as np
import pytest

from analysis import SR, AudioAnalyzer


def run(signal_lr, seconds=None):
    """Feed a (n, 2) float32 signal in 100 ms chunks, return the analyzer and the last meter frame."""
    an = AudioAnalyzer()
    frames = []
    step = SR // 10
    for i in range(0, len(signal_lr), step):
        f, _ = an.feed(np.ascontiguousarray(signal_lr[i:i + step], dtype=np.float32).reshape(-1))
        frames += f
    return an, frames[-1]


def sine(freq, dbfs, seconds, phase_r=0.0):
    t = np.arange(int(SR * seconds)) / SR
    amp = 10 ** (dbfs / 20)
    return np.stack([amp * np.sin(2 * np.pi * freq * t), amp * np.sin(2 * np.pi * freq * t + phase_r)], axis=1)


def test_ebu_1khz_reference():
    # EBU Tech 3341: 1 kHz sine at -23 dBFS on both channels reads -23.0 LUFS (+/- 0.1)
    an, fr = run(sine(1000, -23.0, 12))
    assert fr["m"] == pytest.approx(-23.0, abs=0.1)
    assert fr["s"] == pytest.approx(-23.0, abs=0.1)
    assert an.integrated == pytest.approx(-23.0, abs=0.1)


def test_peak_and_true_peak():
    an, fr = run(sine(997, -6.0, 2))
    assert max(fr["pk"]) == pytest.approx(-6.0, abs=0.1)
    assert max(fr["tp"]) == pytest.approx(-6.0, abs=0.2)


def test_phase_correlation():
    _, same = run(sine(440, -20, 2))
    _, inverted = run(sine(440, -20, 2, phase_r=np.pi))
    assert same["corr"] > 0.95
    assert inverted["corr"] < -0.95


def test_silence_reads_floor():
    _, fr = run(np.zeros((SR * 2, 2)))
    assert max(fr["pk"]) <= -100


def test_mains_hum_detected():
    t = np.arange(SR * 4) / SR
    hum = 0.05 * (np.sin(2 * np.pi * 50 * t) + 0.5 * np.sin(2 * np.pi * 100 * t) + 0.3 * np.sin(2 * np.pi * 150 * t))
    an, _ = run(np.stack([hum, hum], axis=1))
    assert an.hum is not None and an.hum[0] == 50.0


def test_speech_path_is_16k():
    an = AudioAnalyzer()
    _, mono16 = an.feed(sine(440, -20, 1).astype(np.float32).reshape(-1))
    assert abs(len(mono16) - 16000) <= 1600
