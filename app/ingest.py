"""FFmpeg ingest: one ffmpeg process per session, three local TCP taps.

  audio  -> 48 kHz stereo float32 PCM  (meters, alarms, transcription, listen-in)
  video  -> MJPEG preview frames       (browser <img>, lowest latency)
  record -> untouched copy as MPEG-TS  (recorder; always drained)

Auto-reconnects. In listen mode ffmpeg acts as the server (RTMP/SRT/RTSP/UDP).
"""
import os
import re
import shlex
import socket
import subprocess
import threading
import time

import numpy as np

from config import APP_DIR

_bundled = os.path.join(APP_DIR, "ffmpeg", "ffmpeg.exe")
FFMPEG = os.environ.get("STREAMSIGHT_FFMPEG") or (_bundled if os.path.exists(_bundled) else "ffmpeg")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def describe_source(src):
    m = src["mode"]
    if m == "listen":
        p, port = src["protocol"], int(src["port"])
        ip = lan_ip()
        if p == "rtmp":
            return {"push_url": f"rtmp://{ip}:{port}/{src['app']}", "stream_key": src["key"],
                    "full": f"rtmp://{ip}:{port}/{src['app']}/{src['key']}"}
        if p == "srt":
            return {"push_url": f"srt://{ip}:{port}?mode=caller", "full": f"srt://{ip}:{port}?mode=caller"}
        if p == "rtsp":
            return {"push_url": f"rtsp://{ip}:{port}/{src['app']}", "full": f"rtsp://{ip}:{port}/{src['app']}"}
        return {"push_url": f"udp://{ip}:{port}", "full": f"udp://{ip}:{port} (MPEG-TS)"}
    if m == "pull":
        return {"full": src["url"]}
    if m == "device":
        return {"full": f"Device: {src['device_video'] or '-'} / {src['device_audio'] or '-'}"}
    return {"full": f"File: {src['file']}"}


def input_args(src):
    m = src["mode"]
    a = []
    if src.get("low_latency"):
        a += ["-fflags", "+genpts", "-flags", "low_delay", "-probesize", "1M", "-analyzeduration", "1500000"]
    if src.get("extra_input_args"):
        a += shlex.split(src["extra_input_args"], posix=False)
    if m == "listen":
        p, port = src["protocol"], int(src["port"])
        if p == "rtmp":
            a += ["-listen", "1", "-i", f"rtmp://0.0.0.0:{port}/{src['app']}/{src['key']}"]
        elif p == "srt":
            a += ["-i", f"srt://0.0.0.0:{port}?mode=listener&transtype=live"]
        elif p == "rtsp":
            a += ["-rtsp_flags", "listen", "-i", f"rtsp://0.0.0.0:{port}/{src['app']}"]
        else:
            a += ["-i", f"udp://0.0.0.0:{port}?overrun_nonfatal=1&fifo_size=5000000"]
    elif m == "pull":
        url = src["url"].strip()
        # No protocol timeout flags: their names differ per protocol/FFmpeg build and an unknown
        # one aborts the whole input. The ingest watchdog restarts a connection that delivers nothing.
        low = url.lower()
        if low.startswith("rtsp"):
            a += ["-rtsp_transport", "tcp"]
        if ".m3u8" in low:
            # HLS arrives in whole segments; pace it out in real time so meters/captions flow smoothly
            a += ["-re", "-live_start_index", "-1"]
        a += ["-i", url]
    elif m == "device":
        spec = []
        if src.get("device_video"):
            spec.append(f"video={src['device_video']}")
        if src.get("device_audio"):
            spec.append(f"audio={src['device_audio']}")
        a += ["-f", "dshow", "-rtbufsize", "200M", "-i", ":".join(spec)]
    else:
        a += ["-re"]
        if src.get("loop"):
            a += ["-stream_loop", "-1"]
        a += ["-i", src["file"]]
    return a


def list_devices():
    try:
        p = subprocess.run([FFMPEG, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                           capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        out = {"audio": [], "video": []}
        for line in p.stderr.splitlines():
            mm = re.search(r'"([^"]+)"\s+\((audio|video|none)\)', line)
            if mm and "Alternative name" not in line and mm.group(2) in out:
                out[mm.group(2)].append(mm.group(1))
        return out
    except Exception as e:
        return {"audio": [], "video": [], "error": str(e)}


class _Tap:
    def __init__(self, name):
        self.name = name
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.srv.settimeout(0.5)
        self.port = self.srv.getsockname()[1]

    def close(self):
        try:
            self.srv.close()
        except Exception:
            pass


class Ingest:
    def __init__(self, settings, on_audio, on_video, on_record, on_status, on_log):
        self.settings = settings
        self.on_audio, self.on_video, self.on_record = on_audio, on_video, on_record
        self.on_status, self.on_log = on_status, on_log
        self.running = False
        self.proc = None
        self.thread = None
        self.state = "idle"
        self.detail = ""
        self.info = {}
        self.stats = {"fps": 0.0, "kbps": 0.0, "uptime": 0.0, "reconnects": 0}
        self.last_audio = 0.0
        self.last_video = 0.0
        self.session_start = None
        self._no_audio = False
        self._no_video = False
        self._rec_bytes = 0
        self._frames = 0

    # ------------------------------------------------------------------
    def start(self):
        self.stop()
        self.running = True
        self._no_audio = self._no_video = False
        self.stats["reconnects"] = 0
        self.thread = threading.Thread(target=self._loop, daemon=True, name="ingest")
        self.thread.start()

    def stop(self):
        self.running = False
        self._kill()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=5)
        self.thread = None
        self._set("idle", "Stopped")

    def _kill(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                p.stdin.write(b"q")
                p.stdin.flush()
            except Exception:
                pass
            try:
                p.wait(timeout=1.5)
            except Exception:
                p.kill()

    def _set(self, state, detail=""):
        if state != self.state or detail != self.detail:
            self.state, self.detail = state, detail
            self.on_status(state, detail)

    # ------------------------------------------------------------------
    def _build(self, taps):
        cfg = self.settings.get()
        src, vid = cfg["source"], cfg["video"]
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "info", "-nostats", "-progress", "pipe:1",
               "-stats_period", "1"]
        cmd += input_args(src)
        outputs = []
        if not self._no_audio:
            cmd += ["-map", "0:a:0?", "-vn", "-sn", "-dn", "-ac", "2", "-ar", "48000",
                    "-c:a", "pcm_f32le", "-f", "f32le", f"tcp://127.0.0.1:{taps['audio'].port}"]
            outputs.append("audio")
        if vid["enabled"] and not self._no_video:
            h = int(vid["max_height"])
            cmd += ["-map", "0:v:0?", "-an", "-sn", "-dn",
                    "-vf", f"scale=-2:'min({h},ih)':flags=fast_bilinear,fps={int(vid['fps'])}",
                    "-c:v", "mjpeg", "-q:v", str(int(vid["quality"])), "-pix_fmt", "yuvj420p",
                    "-f", "image2pipe", f"tcp://127.0.0.1:{taps['video'].port}"]
            outputs.append("video")
        cmd += ["-map", "0:v?", "-map", "0:a?", "-c", "copy", "-f", "mpegts",
                f"tcp://127.0.0.1:{taps['record'].port}"]
        outputs.append("record")
        return cmd, outputs, src

    def _loop(self):
        backoff = 1.0
        while self.running:
            taps = {k: _Tap(k) for k in ("audio", "video", "record")}
            cmd, outputs, src = self._build(taps)
            self.info = {"outputs": outputs, "video": None, "audio": None, "format": None,
                         "channels": 2, "source": describe_source(src)}
            if src["mode"] == "listen":
                self._set("waiting", f"Waiting for encoder on {describe_source(src)['full']}")
            else:
                self._set("connecting", "Connecting…")
            self.on_log("info", "ffmpeg " + " ".join(cmd[1:]))
            try:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            except FileNotFoundError:
                self._set("error", "ffmpeg not found. Install FFmpeg and add it to PATH.")
                self.running = False
                break
            got_data = threading.Event()
            errs = []
            threads = [
                threading.Thread(target=self._stderr_reader, args=(self.proc, outputs, errs), daemon=True),
                threading.Thread(target=self._progress_reader, args=(self.proc,), daemon=True),
            ]
            for k in outputs:
                threads.append(threading.Thread(target=self._tap_reader, args=(taps[k], self.proc, got_data),
                                                daemon=True))
            for t in threads:
                t.start()
            t_start = time.time()
            self.session_start = None
            while self.running and self.proc.poll() is None:
                time.sleep(0.25)
                now = time.time()
                if got_data.is_set():
                    if self.session_start is None:
                        self.session_start = now
                        backoff = 1.0
                    last = max(self.last_audio if "audio" in outputs else 0,
                               self.last_video if "video" in outputs else 0)
                    # segment-based sources (HLS) legitimately pause between segments
                    seg = ".m3u8" in (src.get("url") or "").lower() and src["mode"] == "pull"
                    stall_after = 10.0 if seg else 5.0
                    if now - last > stall_after:
                        self._set("stalled", f"No data for {now - last:.0f}s")
                        if now - last > stall_after + 15 and src["mode"] in ("pull", "device", "file"):
                            self.on_log("warn", "Stream stalled — restarting ffmpeg")
                            self._kill()
                    else:
                        self._set("live", "")
                    self.stats["uptime"] = now - self.session_start
                elif src["mode"] != "listen" and now - t_start > 30:
                    self.on_log("warn", "No data after 20s — restarting")
                    self._kill()
            self._kill()
            for t in taps.values():
                t.close()
            for t in threads:
                t.join(timeout=2)
            if not self.running:
                break
            err_txt = " | ".join(errs[-3:])
            if self.session_start:
                self._no_audio = self._no_video = False
            if self.session_start is None and not err_txt:
                err_txt = f"ffmpeg exited ({self.proc.returncode})"
            self.stats["reconnects"] += 1
            self._set("reconnecting", err_txt or "Stream ended — reconnecting")
            self.on_log("warn", f"Ingest ended: {err_txt or 'stream closed'}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 8.0)
        self.proc = None

    # ------------------------------------------------------------------
    def _tap_reader(self, tap, proc, got_data):
        conn = None
        while self.running and proc.poll() is None:
            try:
                conn, _ = tap.srv.accept()
                break
            except socket.timeout:
                continue
            except OSError:
                return
        if conn is None:
            return
        conn.settimeout(1.0)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        name = tap.name
        jbuf = bytearray()
        abuf = b""
        try:
            while self.running:
                try:
                    data = conn.recv(1 << 16)
                except socket.timeout:
                    if proc.poll() is not None:
                        break
                    continue
                if not data:
                    break
                now = time.time()
                if name == "audio":
                    got_data.set()
                    self.last_audio = now
                    abuf += data
                    n = (len(abuf) // 8) * 8
                    if n:
                        self.on_audio(np.frombuffer(abuf[:n], dtype=np.float32).copy())
                        abuf = abuf[n:]
                elif name == "video":
                    got_data.set()
                    self.last_video = now
                    jbuf += data
                    while True:
                        s = jbuf.find(b"\xff\xd8")
                        if s < 0:
                            jbuf.clear()
                            break
                        e = jbuf.find(b"\xff\xd9", s + 2)
                        if e < 0:
                            if s > 0:
                                del jbuf[:s]
                            break
                        self._frames += 1
                        self.on_video(bytes(jbuf[s:e + 2]))
                        del jbuf[:e + 2]
                else:
                    self._rec_bytes += len(data)
                    self.on_record(data)
        finally:
            conn.close()

    def _stderr_reader(self, proc, outputs, errs):
        in_input = False
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            if line.startswith("Input #"):
                in_input = True
                fm = re.match(r"Input #\d+, ([^,]+)", line)
                self.info["format"] = fm.group(1) if fm else None
                self.on_log("info", "Encoder connected: " + line)
            elif line.startswith("Output #") or line.startswith("Stream mapping"):
                in_input = False
            if in_input and "Stream #" in line:
                if ": Video:" in line and not self.info.get("video"):
                    self.info["video"] = line.split(": Video:", 1)[1].strip()[:160]
                elif ": Audio:" in line and not self.info.get("audio"):
                    desc = line.split(": Audio:", 1)[1].strip()
                    self.info["audio"] = desc[:160]
                    ch = 2
                    if re.search(r"\bmono\b", desc):
                        ch = 1
                    self.info["channels"] = ch
                self.on_status(self.state, self.detail)
            if "does not contain any stream" in line:
                mm = re.search(r"out#(\d+)", line)
                if mm:
                    idx = int(mm.group(1))
                    kind = outputs[idx] if idx < len(outputs) else None
                    if kind == "audio":
                        self._no_audio = True
                        self.on_log("warn", "Source has no audio track")
                    elif kind == "video":
                        self._no_video = True
                        self.on_log("info", "Source has no video track — audio only")
            low = line.lower()
            if any(k in low for k in ("error", "failed", "invalid", "refused", "not found", "denied",
                                      "timed out", "i/o error")) and "Last message repeated" not in line:
                errs.append(line[-200:])
                self.on_log("error", line[-300:])

    def _progress_reader(self, proc):
        last_t, last_bytes, last_frames = time.time(), 0, 0
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("progress="):
                now = time.time()
                dt = max(0.2, now - last_t)
                self.stats["kbps"] = round((self._rec_bytes - last_bytes) * 8 / 1000 / dt, 0)
                self.stats["fps"] = round((self._frames - last_frames) / dt, 1)
                last_t, last_bytes, last_frames = now, self._rec_bytes, self._frames

    @property
    def has_audio(self):
        return not self._no_audio

    @property
    def has_video(self):
        cfg = self.settings.get("video")
        return cfg["enabled"] and not self._no_video
