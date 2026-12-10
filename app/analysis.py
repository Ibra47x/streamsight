"""Audio metering (EBU R128 / ITU-R BS.1770), spectrum, hum/DC detection and alarm engine.

Input: 48 kHz stereo float32. Output: one meter frame per 50 ms block.
"""
import collections
import math
import time

import numpy as np
from scipy.signal import firwin, lfilter, lfilter_zi, resample_poly

SR = 48000
BLOCK = 2400          # 50 ms
NBANDS = 96
FFT_N = 4096
HUM_N = 16384
EPS = 1e-12

# BS.1770 K-weighting at 48 kHz
K1_B = np.array([1.53512485958697, -2.69169618940638, 1.19839281085285])
K1_A = np.array([1.0, -1.69065929318241, 0.73248077421585])
K2_B = np.array([1.0, -2.0, 1.0])
K2_A = np.array([1.0, -1.99004745483398, 0.99007225036621])


def db(x):
    return 20.0 * math.log10(max(float(x), 1e-6))


def lufs_from_ms(ms):
    return -0.691 + 10.0 * math.log10(max(ms, EPS))


class AudioAnalyzer:
    def __init__(self):
        self.reset()
        # spectrum band mapping
        freqs = np.fft.rfftfreq(FFT_N, 1.0 / SR)
        edges = np.geomspace(25, 20000, NBANDS + 1)
        self._band_idx = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            idx = np.where((freqs >= lo) & (freqs < hi))[0]
            if len(idx) == 0:
                idx = np.array([int(np.argmin(np.abs(freqs - math.sqrt(lo * hi))))])
            self._band_idx.append(idx)
        self._win = np.hanning(FFT_N).astype(np.float32)
        self._win_norm = 2.0 / self._win.sum()
        self._hum_win = np.hanning(HUM_N).astype(np.float32)
        self._hum_norm = 2.0 / self._hum_win.sum()
        self._hum_freqs = np.fft.rfftfreq(HUM_N, 1.0 / SR)
        # 48k -> 16k decimator for speech recognition
        self._dec_taps = firwin(95, 7200, fs=SR).astype(np.float64)
        self._dec_zi = lfilter_zi(self._dec_taps, [1.0]) * 0.0

    def reset(self):
        self._pending = np.zeros((0, 2), dtype=np.float32)
        z1 = lfilter_zi(K1_B, K1_A)
        z2 = lfilter_zi(K2_B, K2_A)
        self._zi1 = np.stack([z1 * 0, z1 * 0], axis=1)
        self._zi2 = np.stack([z2 * 0, z2 * 0], axis=1)
        self._blocks = collections.deque(maxlen=60)          # per-block K-weighted mean square (summed ch)
        self._gating = collections.deque(maxlen=4 * 3600 * 10)  # 400 ms block loudness every 100 ms (4 h)
        self._st_hist = collections.deque(maxlen=20 * 60 * 20)  # short-term values for LRA (20 min @ 20 Hz/2)
        self._ring = np.zeros(HUM_N, dtype=np.float32)
        self._corr = 1.0
        self._nblocks = 0
        self.tp_max = -120.0
        self.clip_count = 0
        self.integrated = None
        self.lra = None
        self._rms_hist = collections.deque(maxlen=600)
        self.noise_floor = None
        self.hum = None            # (freq, prominence_db) when detected this second
        self._dc = np.zeros(2)
        self.samples_in = 0
        if hasattr(self, "_dec_taps"):
            self._dec_zi = self._dec_zi * 0.0

    def reset_stats(self):
        self._gating.clear()
        self._st_hist.clear()
        self.tp_max = -120.0
        self.clip_count = 0
        self.integrated = None
        self.lra = None

    # ------------------------------------------------------------------
    def feed(self, interleaved: np.ndarray):
        """Returns (list_of_meter_frames, mono16k ndarray)."""
        x = interleaved.reshape(-1, 2)
        self.samples_in += len(x)
        buf = np.concatenate([self._pending, x]) if len(self._pending) else x
        nfull = len(buf) // BLOCK
        frames = []
        speech = []
        for i in range(nfull):
            blk = buf[i * BLOCK:(i + 1) * BLOCK]
            frames.append(self._process_block(blk))
            speech.append(self._decimate(blk))
        self._pending = buf[nfull * BLOCK:].copy()
        mono16 = np.concatenate(speech) if speech else np.zeros(0, dtype=np.float32)
        return frames, mono16

    def _decimate(self, blk):
        mono = blk.mean(axis=1).astype(np.float64)
        y, self._dec_zi = lfilter(self._dec_taps, [1.0], mono, zi=self._dec_zi)
        return y[::3].astype(np.float32)

    def _process_block(self, blk):
        self._nblocks += 1
        a = np.abs(blk)
        peak = a.max(axis=0)
        rms = np.sqrt((blk.astype(np.float64) ** 2).mean(axis=0))
        # true peak (4x oversampled)
        tp = np.abs(resample_poly(blk, 4, 1, axis=0)).max(axis=0)
        tpd = [db(tp[0]), db(tp[1])]
        self.tp_max = max(self.tp_max, max(tpd))
        # K-weighted loudness
        k, self._zi1 = lfilter(K1_B, K1_A, blk, axis=0, zi=self._zi1)
        k, self._zi2 = lfilter(K2_B, K2_A, k, axis=0, zi=self._zi2)
        ms = float((k ** 2).mean(axis=0).sum())
        self._blocks.append(ms)
        bl = list(self._blocks)
        mom = lufs_from_ms(np.mean(bl[-8:])) if len(bl) >= 1 else -120.0
        st = lufs_from_ms(np.mean(bl)) if len(bl) >= 1 else -120.0
        if self._nblocks % 2 == 0 and len(bl) >= 8:
            self._gating.append(mom)
            if len(bl) >= 60:
                self._st_hist.append(st)
        if self._nblocks % 20 == 0:
            self._compute_integrated()
        # correlation / balance
        l, r = blk[:, 0].astype(np.float64), blk[:, 1].astype(np.float64)
        sll, srr = (l * l).sum(), (r * r).sum()
        if sll > 1e-9 and srr > 1e-9:
            c = (l * r).sum() / math.sqrt(sll * srr)
            self._corr = 0.8 * self._corr + 0.2 * c
        bal = 10 * math.log10((srr + EPS) / (sll + EPS)) if (sll + srr) > 1e-9 else 0.0
        # DC
        self._dc = 0.985 * self._dc + 0.015 * blk.mean(axis=0)  # ~3 s time constant
        # ring buffer for FFTs
        mono = blk.mean(axis=1)
        self._ring = np.roll(self._ring, -BLOCK)
        self._ring[-BLOCK:] = mono
        seg = self._ring[-FFT_N:] * self._win
        mag = np.abs(np.fft.rfft(seg)) * self._win_norm
        sdb = 20 * np.log10(mag + 1e-10)
        bands = np.array([sdb[idx].max() for idx in self._band_idx])
        spec = np.clip((bands + 100.0) * 2.55, 0, 255).astype(np.uint8).tolist()
        # noise floor + hum each second
        rms_db = db(rms.max())
        self._rms_hist.append(rms_db)
        if self._nblocks % 20 == 0:
            self.noise_floor = float(np.percentile(self._rms_hist, 10))
            self._detect_hum()
        return {
            "pk": [round(db(peak[0]), 1), round(db(peak[1]), 1)],
            "rms": [round(db(rms[0]), 1), round(db(rms[1]), 1)],
            "tp": [round(tpd[0], 1), round(tpd[1], 1)],
            "m": round(mom, 1),
            "s": round(st, 1),
            "corr": round(float(self._corr), 2),
            "bal": round(max(-30.0, min(30.0, bal)), 1),
            "spec": spec,
            "dc": [round(float(self._dc[0]), 4), round(float(self._dc[1]), 4)],
        }

    def _compute_integrated(self):
        g = np.array(self._gating)
        g = g[g > -70.0]
        if len(g):
            ms = 10 ** ((g + 0.691) / 10)
            rel = lufs_from_ms(ms.mean()) - 10.0
            g2 = ms[g > rel]
            self.integrated = round(lufs_from_ms(g2.mean()), 1) if len(g2) else None
        s = np.array(self._st_hist)
        s = s[s > -70.0]
        if len(s) > 20:
            ms = 10 ** ((s + 0.691) / 10)
            rel = lufs_from_ms(ms.mean()) - 20.0
            s2 = s[s > rel]
            if len(s2) > 10:
                self.lra = round(float(np.percentile(s2, 95) - np.percentile(s2, 10)), 1)

    def _detect_hum(self):
        seg = self._ring * self._hum_win
        mag = 20 * np.log10(np.abs(np.fft.rfft(seg)) * self._hum_norm + 1e-10)
        f = self._hum_freqs
        base_mask = (f > 30) & (f < 400)
        floor = np.median(mag[base_mask])
        best = None
        for f0 in (50.0, 60.0):
            proms, peaks = [], []
            for h in (1, 2, 3):
                m = (f > f0 * h - 1.6) & (f < f0 * h + 1.6)
                pk = mag[m].max()
                peaks.append(pk)
                proms.append(pk - floor)
            prom = float(np.mean(proms))
            if prom > 25.0 and max(peaks) > -70.0 and (best is None or prom > best[1]):
                best = (f0, round(prom, 1))
        self.hum = best


class AlarmEngine:
    """Evaluates conditions with on-delays and emits transitions."""

    DEFS = {
        "no_signal":    ("NO SIGNAL", "critical"),
        "no_audio":     ("NO AUDIO TRACK", "critical"),
        "silence":      ("SILENCE", "critical"),
        "clip":         ("CLIPPING", "warning"),
        "too_loud":     ("TOO LOUD", "warning"),
        "too_quiet":    ("TOO QUIET", "warning"),
        "channel_dead": ("ONE CHANNEL DEAD", "warning"),
        "phase":        ("PHASE INVERTED", "warning"),
        "hum":          ("MAINS HUM", "warning"),
        "dc_offset":    ("DC OFFSET", "info"),
        "no_video":     ("NO VIDEO", "warning"),
        "video_frozen": ("VIDEO FROZEN", "warning"),
    }

    def __init__(self, emit):
        self.emit = emit          # emit(alarm_id, active: bool, info: dict)
        self.active = {}          # id -> {"since":, "detail":}
        self._cond_since = {}
        self._clear_since = {}

    def set(self, aid, cond, hold_on=0.0, hold_off=1.0, detail=""):
        now = time.time()
        if cond:
            self._clear_since.pop(aid, None)
            t0 = self._cond_since.setdefault(aid, now)
            if aid not in self.active and now - t0 >= hold_on:
                self.active[aid] = {"since": now, "detail": detail}
                label, sev = self.DEFS[aid]
                self.emit(aid, True, {"label": label, "severity": sev, "detail": detail})
            elif aid in self.active and detail:
                self.active[aid]["detail"] = detail
        else:
            self._cond_since.pop(aid, None)
            if aid in self.active:
                t1 = self._clear_since.setdefault(aid, now)
                if now - t1 >= hold_off:
                    del self.active[aid]
                    self._clear_since.pop(aid, None)
                    label, sev = self.DEFS[aid]
                    self.emit(aid, False, {"label": label, "severity": sev})

    def clear_all(self, keep=()):
        for aid in list(self.active):
            if aid not in keep:
                self.set(aid, False, hold_off=0)

    def snapshot(self):
        out = []
        for aid, a in self.active.items():
            label, sev = self.DEFS[aid]
            out.append({"id": aid, "label": label, "severity": sev, "since": a["since"], "detail": a["detail"]})
        return out

    def evaluate_audio(self, fr, an: AudioAnalyzer, cfg_alarms, cfg_loud, source_channels):
        A = cfg_alarms
        pk = max(fr["pk"])
        st = fr["s"]
        tgt, tol = cfg_loud["target_lufs"], cfg_loud["tolerance"]
        if A["silence"]["enabled"]:
            self.set("silence", pk < A["silence"]["threshold_db"], A["silence"]["seconds"], 0.5,
                     f"peak {pk:.0f} dBFS")
        else:
            self.set("silence", False, hold_off=0)
        if A["clip"]["enabled"]:
            clipping = max(fr["pk"]) >= A["clip"]["threshold_db"]
            if clipping:
                an.clip_count += 1
            self.set("clip", clipping, 0.15, 3.0, f"peak {max(fr['pk']):+.1f} dBFS")
        else:
            self.set("clip", False, hold_off=0)
        audible = pk > A["silence"]["threshold_db"]
        self.set("too_loud", A["too_loud"]["enabled"] and st > tgt + tol, A["too_loud"]["seconds"], 2.0,
                 f"{st:.1f} LUFS (target {tgt:g})")
        self.set("too_quiet", A["too_quiet"]["enabled"] and audible and st < tgt - tol,
                 A["too_quiet"]["seconds"], 2.0, f"{st:.1f} LUFS (target {tgt:g})")
        if source_channels >= 2 and A["channel_dead"]["enabled"]:
            l, r = fr["rms"]
            dead = (l < -65 and r > -45) or (r < -65 and l > -45)
            side = "LEFT" if l < r else "RIGHT"
            self.set("channel_dead", dead, A["channel_dead"]["seconds"], 1.0, f"{side} channel silent")
        else:
            self.set("channel_dead", False, hold_off=0)
        if source_channels >= 2 and A["phase"]["enabled"]:
            self.set("phase", audible and fr["corr"] < A["phase"]["threshold"], A["phase"]["seconds"], 2.0,
                     f"correlation {fr['corr']:+.2f}")
        else:
            self.set("phase", False, hold_off=0)
        if A["hum"]["enabled"] and an.hum:
            self.set("hum", True, 10.0, 5.0, f"{an.hum[0]:.0f} Hz, +{an.hum[1]:.0f} dB")
        else:
            self.set("hum", False, hold_off=3.0)
        dc = max(abs(fr["dc"][0]), abs(fr["dc"][1]))
        self.set("dc_offset", A["dc_offset"]["enabled"] and dc > 0.03, 5.0, 3.0, f"{dc * 100:.1f}%")
