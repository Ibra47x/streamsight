"""Recorder: writes the untouched stream copy (MPEG-TS) and remuxes to MP4 on stop."""
import datetime
import os
import shutil
import subprocess
import threading
import time

from ingest import FFMPEG, NO_WINDOW


class Recorder:
    def __init__(self, settings, on_event):
        self.settings = settings
        self.on_event = on_event
        self.f = None
        self.path = None
        self.started = None
        self.bytes = 0
        self._synced = False
        self._lock = threading.Lock()

    @property
    def active(self):
        return self.f is not None

    def start(self):
        with self._lock:
            if self.f:
                return self.path
            folder = self.settings.get("recording")["folder"]
            os.makedirs(folder, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self.path = os.path.join(folder, f"StreamSight_{stamp}.ts")
            self.f = open(self.path, "wb", buffering=1 << 20)
            self.started = time.time()
            self.bytes = 0
            self._synced = False
        self.on_event("rec_start", {"path": self.path})
        return self.path

    def write(self, data: bytes):
        if not self.f:
            return
        with self._lock:
            if not self.f:
                return
            if not self._synced:
                # align to a TS packet boundary (0x47 every 188 bytes)
                for i in range(min(len(data), 188)):
                    if data[i] == 0x47 and (i + 188 >= len(data) or data[i + 188] == 0x47):
                        data = data[i:]
                        self._synced = True
                        break
                if not self._synced:
                    return
            self.f.write(data)
            self.bytes += len(data)

    def stop(self):
        with self._lock:
            if not self.f:
                return None
            self.f.close()
            self.f = None
            path, started = self.path, self.started
        info = {"path": path, "started": started, "ended": time.time(), "bytes": self.bytes}
        self.on_event("rec_stop", info)
        if self.settings.get("recording")["remux_mp4"] and self.bytes > 0:
            threading.Thread(target=self._remux, args=(path,), daemon=True).start()
        return info

    def _remux(self, ts_path):
        mp4 = ts_path[:-3] + ".mp4"
        try:
            p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", ts_path,
                                "-map", "0", "-c", "copy", "-movflags", "+faststart", mp4],
                               capture_output=True, timeout=3600, creationflags=NO_WINDOW)
            if p.returncode == 0 and os.path.exists(mp4) and os.path.getsize(mp4) > 0:
                os.remove(ts_path)
                self.on_event("rec_saved", {"path": mp4})
            else:
                if os.path.exists(mp4):
                    os.remove(mp4)
                self.on_event("rec_saved", {"path": ts_path, "note": "kept .ts (MP4 remux failed)"})
        except Exception as e:
            self.on_event("rec_saved", {"path": ts_path, "note": f"kept .ts ({e})"})

    def status(self):
        folder = self.settings.get("recording")["folder"]
        free = None
        try:
            os.makedirs(folder, exist_ok=True)
            free = shutil.disk_usage(folder).free
        except Exception:
            pass
        return {"active": self.active, "path": self.path if self.active else None,
                "elapsed": (time.time() - self.started) if self.active else 0,
                "bytes": self.bytes if self.active else 0, "free": free, "folder": folder}
