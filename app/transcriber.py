"""Real-time speech-to-text: Silero VAD endpointing + faster-whisper (GPU when available).

Emits partial hypotheses while someone is talking and a final, word-confidence-scored
segment when they pause (or the segment reaches max length).
"""
import glob
import os
import queue
import re
import threading
import time

import numpy as np

SR = 16000
VAD_CHUNK = 512  # 32 ms

HALLUCINATIONS = re.compile(
    r"^(thank(s| you)( so much)?( for watching)?[.!]?|you|bye[.!]?|"
    r"please subscribe.*|subtitles by.*|\.+|♪+)$", re.I)


def _add_cuda_dll_dirs():
    """Bundled cuda/ folder (installed app) or pip nvidia-* wheels (dev)."""
    from config import APP_DIR
    bundled = os.path.join(APP_DIR, "cuda")
    if os.path.isdir(bundled):
        os.add_dll_directory(bundled)
        os.environ["PATH"] = bundled + os.pathsep + os.environ.get("PATH", "")
        return
    try:
        import nvidia  # noqa
        for p in glob.glob(os.path.join(list(nvidia.__path__)[0], "*", "bin")):
            try:
                os.add_dll_directory(p)
            except Exception:
                pass
            os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


class Transcriber:
    def __init__(self, get_cfg, emit):
        self.get_cfg = get_cfg      # () -> transcription settings dict
        self.emit = emit            # emit(dict)
        self.q = queue.Queue(maxsize=2000)
        self.model = None
        self.model_key = None
        self.vad = None
        self.status = "off"
        self.status_detail = ""
        self.speech_prob = 0.0
        self.samples_total = 0      # 16k samples received since reset
        self.context = ""
        self._stop = False
        self._reset_flag = False
        self._lock = threading.Lock()
        self.last_decode_ms = 0
        self.thread = threading.Thread(target=self._run, daemon=True, name="transcriber")
        self.thread.start()

    # ---------------------------------------------------------------- API
    def push(self, mono16: np.ndarray):
        if len(mono16) == 0:
            return
        try:
            self.q.put_nowait(mono16)
        except queue.Full:
            pass

    def reset(self):
        self._reset_flag = True

    def reload(self):
        self.model_key = None

    def _set_status(self, s, detail=""):
        if s != self.status or detail != self.status_detail:
            self.status, self.status_detail = s, detail
            self.emit({"t": "asr_status", "status": s, "detail": detail})

    # ---------------------------------------------------------------- model
    def _ensure_model(self, cfg):
        dev = cfg["device"]
        key = (cfg["model"], dev)
        if self.model is not None and self.model_key == key:
            return True
        self._set_status("loading", f"Loading {cfg['model']}… (first use downloads it)")
        self.model = None
        try:
            _add_cuda_dll_dirs()
            import ctranslate2
            from faster_whisper import WhisperModel
            from faster_whisper.vad import get_vad_model

            from config import APP_DIR
            if dev == "auto":
                dev = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            name = cfg["model"]
            if dev == "cpu" and name.startswith(("large", "distil-large", "medium", "turbo")):
                name = "small"  # keep captions real-time without a GPU
            local = os.path.join(APP_DIR, "models", name)
            src = local if os.path.isfile(os.path.join(local, "model.bin")) else name
            ct = "float16" if dev == "cuda" else "int8"
            def load_and_probe(source, device, compute_type):
                model = WhisperModel(source, device=device, compute_type=compute_type)
                # faster-whisper starts decoding only when its segment iterator is consumed.
                segments, _ = model.transcribe(np.zeros(SR, dtype=np.float32), language="en", beam_size=1)
                list(segments)
                return model

            try:
                m = load_and_probe(src, dev, ct)
            except Exception as e:
                if dev != "cuda":
                    raise
                self._set_status("loading", f"GPU failed ({e}); falling back to CPU")
                m = None
            if m is None:
                # Leave the exception scope before loading the CPU fallback; the
                # failed GPU model may still be retained by the traceback.
                dev, ct = "cpu", "int8"
                local = os.path.join(APP_DIR, "models", "small")
                src = local if os.path.isfile(os.path.join(local, "model.bin")) else "small"
                name = "small"
                m = load_and_probe(src, dev, ct)
            self.vad = get_vad_model()
            self.model = m
            self.model_key = key
            self.device_used = dev
            self.model_name = name
            self._set_status("ready", f"{name} on {dev.upper()}")
            return True
        except Exception as e:
            self.model_key = key  # don't hot-loop; user can change settings to retry
            self._set_status("error", f"Model load failed: {e}")
            return False

    # ---------------------------------------------------------------- loop
    def _run(self):
        utter = []          # chunks of current utterance
        utter_start = 0     # sample index of utterance start
        preroll = np.zeros(0, dtype=np.float32)
        recent = np.zeros(0, dtype=np.float32)
        in_speech = False
        silence_ms = 0.0
        last_partial = 0.0
        last_vad_emit = 0.0
        while not self._stop:
            cfg = self.get_cfg()
            if not cfg["enabled"]:
                self._set_status("off", "Transcription disabled")
                self.model = None
                self.model_key = None
                time.sleep(0.3)
                while not self.q.empty():
                    self.q.get_nowait()
                continue
            if not self._ensure_model(cfg):
                time.sleep(1.0)
                while not self.q.empty():
                    self.q.get_nowait()
                continue
            if self._reset_flag:
                self._reset_flag = False
                utter, in_speech, silence_ms = [], False, 0.0
                preroll = np.zeros(0, dtype=np.float32)
                recent = np.zeros(0, dtype=np.float32)
                self.samples_total = 0
                self.context = ""
            # gather ~250 ms of audio
            got = []
            deadline = time.time() + 0.25
            while time.time() < deadline:
                try:
                    got.append(self.q.get(timeout=max(0.01, deadline - time.time())))
                except queue.Empty:
                    break
            if not got:
                continue
            new = np.concatenate(got)
            start_idx = self.samples_total
            self.samples_total += len(new)

            # --- VAD over a sliding 2 s window
            recent = np.concatenate([recent, new])[-SR * 2:]
            n = (len(recent) // VAD_CHUNK) * VAD_CHUNK
            probs = np.zeros(1)
            if n >= VAD_CHUNK:
                probs = np.asarray(self.vad(recent[-n:])).reshape(-1)
            new_chunks = max(1, int(round(len(new) / VAD_CHUNK)))
            tail = probs[-new_chunks:]
            self.speech_prob = float(tail.max())
            thr = cfg["vad_threshold"]
            now = time.time()
            if now - last_vad_emit > 0.2:
                self.emit({"t": "vad", "p": round(self.speech_prob, 2)})
                last_vad_emit = now

            if not in_speech:
                if self.speech_prob >= thr:
                    in_speech = True
                    silence_ms = 0.0
                    utter = [preroll, new]
                    utter_start = start_idx - len(preroll)
                    last_partial = now
                else:
                    preroll = np.concatenate([preroll, new])[-int(SR * 0.4):]
                continue

            utter.append(new)
            # trailing silence measured on this tick's chunks
            quiet = float((tail < max(0.05, thr - 0.15)).mean()) * len(new) / SR * 1000
            silence_ms = silence_ms + quiet if self.speech_prob < thr else 0.0
            audio = np.concatenate(utter)
            dur = len(audio) / SR
            if silence_ms >= cfg["endpoint_ms"] or dur >= cfg["max_segment_s"]:
                self._decode(audio, utter_start, cfg, final=True)
                in_speech = False
                utter = []
                preroll = audio[-int(SR * 0.3):] if dur >= cfg["max_segment_s"] else np.zeros(0, np.float32)
                if dur >= cfg["max_segment_s"] and self.speech_prob >= thr:
                    # speech continues: start the next utterance straight away
                    in_speech, silence_ms = True, 0.0
                    utter = [preroll]
                    utter_start = self.samples_total - len(preroll)
                continue
            if cfg["partials"] and now - last_partial >= cfg["partial_interval"] and dur >= 0.6:
                if self.last_decode_ms < cfg["partial_interval"] * 1000 * 0.8:
                    self._decode(audio, utter_start, cfg, final=False)
                last_partial = time.time()

    def _decode(self, audio, start_sample, cfg, final):
        t0 = time.time()
        lang = None if cfg["language"] in ("auto", "", None) else cfg["language"]
        # A punctuated seed keeps Whisper writing proper sentences (capitals, commas, full stops).
        prompt = "Hello, and welcome. Here is the live broadcast."
        vocab = (cfg.get("vocabulary") or "").strip()
        if vocab:
            prompt += " Names: " + vocab + "."
        if self.context:
            prompt += " " + self.context[-200:]
        try:
            segs, info = self.model.transcribe(
                audio,
                language=lang,
                task=cfg["task"],
                beam_size=cfg["beam_size"] if final else 1,
                best_of=1,
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=prompt or None,
                word_timestamps=final,
                vad_filter=False,
                without_timestamps=not final,
            )
            segs = list(segs)
        except Exception as e:
            self._set_status("error", f"Decode error: {e}")
            return
        self.last_decode_ms = (time.time() - t0) * 1000
        words, texts = [], []
        for s in segs:
            t = s.text.strip()
            if not t:
                continue
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
                continue
            if HALLUCINATIONS.match(t) and (s.no_speech_prob > 0.3 or len(audio) < SR * 2):
                continue
            texts.append(t)
            if final and s.words:
                for w in s.words:
                    words.append({"w": w.word, "p": round(float(w.probability), 2),
                                  "s": round((start_sample / SR) + w.start, 2)})
        text = " ".join(texts).strip()
        st = start_sample / SR
        msg = {
            "t": "caption",
            "final": final,
            "text": text,
            "start": round(st, 2),
            "end": round(st + len(audio) / SR, 2),
            "lang": getattr(info, "language", None),
            "lang_p": round(float(getattr(info, "language_probability", 0) or 0), 2),
            "ms": int(self.last_decode_ms),
        }
        if final:
            msg["words"] = words
            if text:
                self.context = (self.context + " " + text)[-400:]
        if text or final:
            self.emit(msg)
        if self.status != "ready":
            self._set_status("ready", f"{getattr(self, 'model_name', cfg['model'])} on {getattr(self, 'device_used', '?').upper()}")
