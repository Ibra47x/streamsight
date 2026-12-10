"""Settings: defaults + persisted overrides in data/settings.json."""
import copy
import json
import os
import sys
import threading

FROZEN = getattr(sys, "frozen", False)
INSTALLED = FROZEN or os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installed.flag"))
# APP_DIR: where bundled extras live (ffmpeg/, cuda/, models/). RES_DIR: bundled web UI.
if FROZEN:
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
    ROOT = APP_DIR
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "StreamSight")
    DEFAULT_REC = os.path.join(os.path.expanduser("~"), "Videos", "StreamSight")
else:
    ROOT = APP_DIR = RES_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.exists(os.path.join(ROOT, "installed.flag")):
        # installed by the online setup: program folder is read-only, keep user data elsewhere
        DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "StreamSight")
        DEFAULT_REC = os.path.join(os.path.expanduser("~"), "Videos", "StreamSight")
    else:
        DATA_DIR = os.path.join(ROOT, "data")
        DEFAULT_REC = os.path.join(ROOT, "recordings")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")

DEFAULTS = {
    "schema": 2,
    "source": {
        # listen = any encoder pushes to us; pull = we open a URL;
        # device = DirectShow capture device; file = local media file
        "mode": "listen",
        "protocol": "rtmp",          # listen: rtmp | srt | udp | rtsp
        "port": 1935,
        "app": "live",
        "key": "stream",
        "url": "",                   # pull: rtmp://, rtsp://, srt://, http(s)://...m3u8, udp://, etc.
        "device_audio": "",
        "device_video": "",
        "file": "",
        "loop": True,
        "low_latency": True,
        "extra_input_args": "",
    },
    "video": {"enabled": True, "max_height": 540, "fps": 15, "quality": 5},
    "transcription": {
        "enabled": True,
        "model": "large-v3-turbo",
        "device": "auto",            # auto | cuda | cpu
        "language": "auto",
        "task": "transcribe",        # transcribe | translate (to English)
        "beam_size": 5,
        "partials": True,
        "partial_interval": 0.7,
        "endpoint_ms": 600,
        "max_segment_s": 12,
        "vad_threshold": 0.5,
        "vocabulary": "",            # names / jargon to bias recognition
    },
    "loudness": {"target_lufs": -16.0, "tolerance": 6.0},
    "alarms": {
        "silence":      {"enabled": True, "threshold_db": -60.0, "seconds": 10.0},
        "clip":         {"enabled": True, "threshold_db": -0.1},
        "too_loud":     {"enabled": True, "seconds": 5.0},
        "too_quiet":    {"enabled": True, "seconds": 15.0},
        "channel_dead": {"enabled": True, "seconds": 3.0},
        "phase":        {"enabled": True, "threshold": -0.3, "seconds": 3.0},
        "hum":          {"enabled": True},
        "dc_offset":    {"enabled": True},
        "no_video":     {"enabled": True, "seconds": 3.0},
        "video_frozen": {"enabled": False, "seconds": 10.0},
        "flash_screen": True,
        "notifications": True,
        "vibrate": True,
    },
    "recording": {"folder": "", "auto_record": False, "remux_mp4": True, "save_transcript": True},
    "server": {"host": "127.0.0.1", "port": 8080},
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        os.makedirs(DATA_DIR, exist_ok=True)
        saved = {}
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
            except Exception:
                saved = {}
        if saved.get("schema", 1) < DEFAULTS["schema"]:
            # alarm/loudness defaults were retuned in schema 2: drop the old saved values
            saved.pop("alarms", None)
            saved.pop("loudness", None)
            saved["schema"] = DEFAULTS["schema"]
        self.data = _merge(DEFAULTS, saved)
        if not self.data["recording"]["folder"]:
            self.data["recording"]["folder"] = DEFAULT_REC

    def get(self, section=None):
        with self._lock:
            return copy.deepcopy(self.data[section] if section else self.data)

    def update(self, patch):
        with self._lock:
            self.data = _merge(self.data, patch)
            tmp = SETTINGS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, SETTINGS_PATH)
            return copy.deepcopy(self.data)
