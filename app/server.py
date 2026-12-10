"""StreamSight server: wires ingest -> analysis/alarms/transcription/recorder -> browser UI.

Run:  python app/server.py [--host 0.0.0.0] [--port 8080] [--open]
"""
import argparse
import asyncio
import collections
import contextlib
import hashlib
import json
import os
import sys
import threading
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from analysis import AlarmEngine, AudioAnalyzer  # noqa: E402
from config import DATA_DIR, RES_DIR, Settings  # noqa: E402
from ingest import Ingest, describe_source, lan_ip, list_devices  # noqa: E402
from recorder import Recorder  # noqa: E402
from transcriber import Transcriber  # noqa: E402

VERSION = "1.0.0"
WEB = os.path.join(RES_DIR, "web")


# ---------------------------------------------------------------------- helpers
def fmt_ts(sec, sep=","):
    sec = max(0.0, sec)
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms == 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def build_subs(entries, offset_wall=None, vtt=False):
    out = ["WEBVTT", ""] if vtt else []
    n = 0
    for e in entries:
        if not e.get("text"):
            continue
        if offset_wall is not None:
            st, en = e["wall"] - offset_wall, e["wall"] - offset_wall + (e["end"] - e["start"])
            if en < 0:
                continue
        else:
            st, en = e["start"], e["end"]
        n += 1
        sep = "." if vtt else ","
        if not vtt:
            out.append(str(n))
        out.append(f"{fmt_ts(st, sep)} --> {fmt_ts(en, sep)}")
        out.append(e["text"])
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------- hub
class Hub:
    def __init__(self):
        self.settings = Settings()
        self.loop = None
        self.clients = set()          # asyncio.Queue per UI client
        self.audio_clients = set()
        self.frame = None
        self.frame_ev = None
        self.frame_hash = None
        self.frame_same_since = None
        self.transcript = []
        self.events = collections.deque(maxlen=3000)
        self.history = collections.deque(maxlen=900)   # 15 min @ 1 Hz
        self._hist_acc = None
        self.audio_wall0 = None
        self.acked = set()
        self._last_logs = {}
        self.auto_rec = False
        self.last_meter = None
        self.was_live = False

        self.analyzer = AudioAnalyzer()
        self.alarms = AlarmEngine(self._alarm_emit)
        self.transcriber = Transcriber(lambda: self.settings.get("transcription"), self._asr_emit)
        self.recorder = Recorder(self.settings, self._rec_event)
        self.ingest = Ingest(self.settings, self._on_audio, self._on_video, self.recorder.write,
                             self._on_status, self._log)
        threading.Thread(target=self._monitor, daemon=True, name="monitor").start()

    # ---------------- broadcasting (thread-safe)
    def broadcast(self, msg):
        if self.loop is None:
            return
        data = json.dumps(msg, separators=(",", ":"))
        self.loop.call_soon_threadsafe(self._fanout, data)

    def _fanout(self, data):
        for q in list(self.clients):
            if q.full():
                with contextlib.suppress(Exception):
                    q.get_nowait()
            q.put_nowait(data)

    def event(self, kind, text, severity="info", extra=None):
        e = {"ts": time.time(), "kind": kind, "text": text, "severity": severity}
        if extra:
            e.update(extra)
        self.events.append(e)
        try:
            with open(os.path.join(DATA_DIR, "events.log"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{kind}\t{severity}\t{text}\n")
        except Exception:
            pass
        self.broadcast({"t": "event", "e": e})

    def _log(self, level, text):
        now = time.time()
        if now - self._last_logs.get(text, 0) < 10:
            return
        self._last_logs[text] = now
        if len(self._last_logs) > 500:
            self._last_logs.clear()
        print(f"[{level}] {text}", flush=True)
        if level != "info" or text.startswith("Encoder connected"):
            self.event("log", text, "warning" if level != "info" else "info")

    # ---------------- callbacks
    def _alarm_emit(self, aid, active, info):
        if not active:
            self.acked.discard(aid)
        self.event("alarm_on" if active else "alarm_off",
                   f"{info['label']}{' — ' + info.get('detail', '') if active and info.get('detail') else ''}"
                   if active else f"{info['label']} cleared",
                   info["severity"] if active else "ok", {"alarm": aid})
        self.broadcast({"t": "alarms", "list": self.alarm_list()})

    def alarm_list(self):
        out = self.alarms.snapshot()
        for a in out:
            a["acked"] = a["id"] in self.acked
        return out

    def _asr_emit(self, msg):
        if msg["t"] == "caption" and self.audio_wall0:
            msg["wall"] = self.audio_wall0 + msg["start"]
            if msg["final"] and msg["text"]:
                msg["id"] = len(self.transcript)
                self.transcript.append(msg)
        self.broadcast(msg)

    def _rec_event(self, kind, info):
        if kind == "rec_start":
            self.event("rec", f"Recording started: {os.path.basename(info['path'])}", "info")
        elif kind == "rec_stop":
            self.event("rec", f"Recording stopped ({info['bytes'] / 1e6:.1f} MB)", "info")
            if self.settings.get("recording")["save_transcript"]:
                base = info["path"][:-3]
                segs = [e for e in self.transcript if info["started"] - 1 <= e.get("wall", 0) <= info["ended"]]
                try:
                    with open(base + ".srt", "w", encoding="utf-8") as f:
                        f.write(build_subs(segs, offset_wall=info["started"]))
                    with open(base + "_events.txt", "w", encoding="utf-8") as f:
                        for e in self.events:
                            if info["started"] <= e["ts"] <= info["ended"]:
                                f.write(f"{fmt_ts(e['ts'] - info['started'])}\t{e['kind']}\t{e['text']}\n")
                except Exception as ex:
                    self._log("warn", f"Could not save transcript: {ex}")
        else:
            self.event("rec", f"Saved {info['path']}" + (f" — {info['note']}" if info.get("note") else ""),
                       "ok" if not info.get("note") else "warning")
        self.broadcast({"t": "rec", "status": self.recorder.status()})

    def _on_status(self, state, detail):
        self.broadcast({"t": "status", **self.status_payload()})
        if state in ("live", "waiting", "reconnecting", "idle", "error"):
            self.event("status", f"{state.upper()}{': ' + detail if detail else ''}",
                       "ok" if state == "live" else ("critical" if state == "error" else "info"))
        rc = self.settings.get("recording")
        if state == "live" and rc["auto_record"] and not self.recorder.active:
            self.auto_rec = True
            self.recorder.start()
        if state in ("reconnecting", "idle") and self.auto_rec and self.recorder.active:
            self.auto_rec = False
            self.recorder.stop()

    def _on_audio(self, arr):
        if self.audio_wall0 is None:
            self.audio_wall0 = time.time() - 0.0
        frames, mono16 = self.analyzer.feed(arr)
        self.transcriber.push(mono16)
        cfg = self.settings.get()
        ch = self.ingest.info.get("channels", 2)
        live = self.ingest.state in ("live", "stalled")
        for fr in frames:
            if live:
                self.alarms.evaluate_audio(fr, self.analyzer, cfg["alarms"], cfg["loudness"], ch)
            fr.update({"t": "m", "i": self.analyzer.integrated, "lra": self.analyzer.lra,
                       "tpmax": round(self.analyzer.tp_max, 1), "clips": self.analyzer.clip_count,
                       "nf": None if self.analyzer.noise_floor is None else round(self.analyzer.noise_floor, 1),
                       "hum": self.analyzer.hum, "sp": round(self.transcriber.speech_prob, 2)})
            self.last_meter = fr
            self.broadcast(fr)
            # 1 Hz history
            now = int(time.time())
            acc = self._hist_acc
            if acc is None or acc["ts"] != now:
                if acc is not None:
                    self.history.append(acc)
                    self.broadcast({"t": "hist", "h": acc})
                acc = self._hist_acc = {"ts": now, "s": -120.0, "pk": -120.0, "sp": 0.0}
            acc["s"] = max(acc["s"], fr["s"])
            acc["pk"] = max(acc["pk"], max(fr["pk"]))
            acc["sp"] = max(acc["sp"], fr["sp"])
        if self.audio_clients and self.loop:
            pcm = (np.clip(arr, -1, 1) * 32767).astype("<i2").tobytes()
            self.loop.call_soon_threadsafe(self._fan_audio, pcm)

    def _fan_audio(self, pcm):
        for q in list(self.audio_clients):
            if q.qsize() > 20:
                continue
            q.put_nowait(pcm)

    def _on_video(self, jpeg):
        h = hashlib.md5(jpeg).digest()
        now = time.time()
        if h != self.frame_hash:
            self.frame_hash = h
            self.frame_same_since = now
        if self.loop:
            self.loop.call_soon_threadsafe(self._new_frame, jpeg)

    def _new_frame(self, jpeg):
        self.frame = jpeg
        ev, self.frame_ev = self.frame_ev, asyncio.Event()
        if ev:
            ev.set()

    # ---------------- 1 Hz monitor
    def _monitor(self):
        while True:
            time.sleep(1.0)
            try:
                ing = self.ingest
                cfg = self.settings.get("alarms")
                running = ing.running
                live = ing.state in ("live",)
                if live:
                    self.was_live = True
                lost = running and not live and (self.was_live or ing.state in ("stalled", "error"))
                self.alarms.set("no_signal", lost, 5.0, 2.0,
                                "stream dropped - " + (ing.detail or ing.state) if self.was_live else ing.detail)
                if running and live:
                    self.alarms.set("no_audio", not ing.has_audio, 0, 1)
                    nv = cfg["no_video"]
                    if ing.has_video and ing.info.get("video"):
                        ref = max(ing.last_video, ing.session_start or 0)
                        self.alarms.set("no_video", nv["enabled"] and time.time() - ref > nv["seconds"],
                                        0, 1, "")
                    else:
                        self.alarms.set("no_video", False, hold_off=0)
                    vf = cfg["video_frozen"]
                    frozen = (vf["enabled"] and self.frame_same_since is not None
                              and time.time() - self.frame_same_since > vf["seconds"])
                    self.alarms.set("video_frozen", frozen, 0, 1, "identical frames")
                if not running or not live:
                    keep = ("no_signal",) if running else ()
                    self.alarms.clear_all(keep=keep)
                self.broadcast({"t": "status", **self.status_payload()})
            except Exception as e:
                print("monitor error:", e, flush=True)

    def status_payload(self):
        ing = self.ingest
        return {"state": ing.state, "detail": ing.detail, "running": ing.running, "info": ing.info,
                "stats": ing.stats, "rec": self.recorder.status(),
                "asr": {"status": self.transcriber.status, "detail": self.transcriber.status_detail},
                "source": describe_source(self.settings.get("source"))}

    # ---------------- commands
    def command(self, cmd, args):
        args = args or {}
        if cmd == "start":
            if args.get("source"):
                self.settings.update({"source": args["source"]})
            self.analyzer.reset()
            self.transcriber.reset()
            self.audio_wall0 = None
            self.frame = None
            self.frame_same_since = None
            self.alarms.clear_all()
            self.was_live = False
            self.ingest.start()
            self.event("status", "Started " + describe_source(self.settings.get("source"))["full"])
        elif cmd == "stop":
            self.was_live = False
            if self.recorder.active:
                self.recorder.stop()
            threading.Thread(target=self.ingest.stop, daemon=True).start()
        elif cmd == "rec_start":
            self.auto_rec = False
            self.recorder.start()
        elif cmd == "rec_stop":
            self.recorder.stop()
        elif cmd == "marker":
            label = (args.get("label") or "").strip() or f"Marker {sum(1 for e in self.events if e['kind'] == 'marker') + 1}"
            st = (time.time() - self.audio_wall0) if self.audio_wall0 else 0
            self.event("marker", label, "info", {"st": round(st, 2)})
        elif cmd == "ack":
            ids = args.get("ids") or [a["id"] for a in self.alarms.snapshot()]
            self.acked.update(ids)
            self.broadcast({"t": "alarms", "list": self.alarm_list()})
        elif cmd == "reset_loudness":
            self.analyzer.reset_stats()
            self.event("info", "Loudness statistics reset")
        elif cmd == "clear_transcript":
            self.transcript.clear()
            self.broadcast({"t": "transcript_cleared"})
        elif cmd == "settings":
            old = self.settings.get()
            new = self.settings.update(args.get("patch") or {})
            if old["transcription"]["model"] != new["transcription"]["model"] or \
                    old["transcription"]["device"] != new["transcription"]["device"]:
                self.transcriber.reload()
            self.broadcast({"t": "settings", "settings": new})
            if self.ingest.running and (old["source"] != new["source"] or old["video"] != new["video"]) \
                    and args.get("restart", True):
                self.command("start", {})
        else:
            return {"ok": False, "error": f"unknown command {cmd}"}
        return {"ok": True}

    def hello(self):
        return {"t": "hello", "version": VERSION, "settings": self.settings.get(), **self.status_payload(),
                "alarms": self.alarm_list(), "transcript": self.transcript[-500:],
                "events": list(self.events)[-300:], "history": list(self.history), "lan_ip": lan_ip()}


hub = Hub()


@contextlib.asynccontextmanager
async def lifespan(app):
    hub.loop = asyncio.get_running_loop()
    hub.frame_ev = asyncio.Event()
    yield
    hub.ingest.stop()
    hub.recorder.stop()


app = FastAPI(title="StreamSight", version=VERSION, lifespan=lifespan)


@app.get("/")
async def index():
    return FileResponse(os.path.join(WEB, "index.html"), headers={"Cache-Control": "no-cache"})


@app.websocket("/ws")
async def ws_main(ws: WebSocket):
    await ws.accept()
    q = asyncio.Queue(maxsize=400)
    hub.clients.add(q)
    await ws.send_text(json.dumps(hub.hello()))

    async def sender():
        while True:
            await ws.send_text(await q.get())

    task = asyncio.create_task(sender())
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            res = await asyncio.to_thread(hub.command, msg.get("cmd"), msg.get("args"))
            if msg.get("rid"):
                await q.put(json.dumps({"t": "reply", "rid": msg["rid"], **res}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.clients.discard(q)
        task.cancel()


@app.websocket("/ws/audio")
async def ws_audio(ws: WebSocket):
    await ws.accept()
    q = asyncio.Queue()
    hub.audio_clients.add(q)
    try:
        while True:
            await ws.send_bytes(await q.get())
    except Exception:
        pass
    finally:
        hub.audio_clients.discard(q)


@app.get("/video.mjpg")
async def mjpeg(request: Request):
    async def gen():
        while True:
            if await request.is_disconnected():
                break
            ev = hub.frame_ev
            try:
                await asyncio.wait_for(ev.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                continue
            f = hub.frame
            if f:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(f)).encode()
                       + b"\r\n\r\n" + f + b"\r\n")
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-cache, no-store"})


@app.get("/snapshot.jpg")
async def snapshot():
    if not hub.frame:
        return PlainTextResponse("no frame", status_code=404)
    from fastapi.responses import Response
    return Response(hub.frame, media_type="image/jpeg")


# ---------------- REST API (automation / future integrations)
@app.get("/api/state")
async def api_state():
    return {**hub.status_payload(), "alarms": hub.alarm_list(), "meter": hub.last_meter}


@app.post("/api/cmd/{name}")
async def api_cmd(name: str, request: Request):
    try:
        args = await request.json()
    except Exception:
        args = {}
    return await asyncio.to_thread(hub.command, name, args)


@app.get("/api/settings")
async def api_settings():
    return hub.settings.get()


@app.get("/api/devices")
async def api_devices():
    return await asyncio.to_thread(list_devices)


@app.get("/api/transcript.{fmt}")
async def api_transcript(fmt: str):
    stamp = time.strftime("%Y-%m-%d_%H-%M")
    hdr = {"Content-Disposition": f'attachment; filename="transcript_{stamp}.{fmt}"'}
    if fmt == "json":
        return JSONResponse(hub.transcript, headers=hdr)
    if fmt == "srt":
        return PlainTextResponse(build_subs(hub.transcript), headers=hdr)
    if fmt == "vtt":
        return PlainTextResponse(build_subs(hub.transcript, vtt=True), headers=hdr)
    lines = []
    for e in hub.transcript:
        lines.append(f"[{time.strftime('%H:%M:%S', time.localtime(e.get('wall', 0)))}] {e['text']}")
    return PlainTextResponse("\n".join(lines), headers=hdr)


@app.get("/api/events.csv")
async def api_events():
    rows = ["time,kind,severity,text"]
    for e in hub.events:
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"]))
        rows.append(f'{t},{e["kind"]},{e["severity"]},"{e["text"].replace(chr(34), chr(39))}"')
    return PlainTextResponse("\n".join(rows), headers={"Content-Disposition": 'attachment; filename="events.csv"'})


app.mount("/static", StaticFiles(directory=WEB), name="static")


def main():
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="StreamSight — visual stream & audio monitor")
    srv = hub.settings.get("server")
    ap.add_argument("--host", default=srv["host"], help="0.0.0.0 to allow phones/tablets on your LAN")
    ap.add_argument("--port", type=int, default=srv["port"])
    ap.add_argument("--open", action="store_true", help="open the browser")
    ap.add_argument("--autostart", action="store_true", help="start ingest with the saved source")
    a = ap.parse_args()
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '127.0.0.1') else a.host}:{a.port}/"
    print(f"\n  StreamSight {VERSION}\n  Open: {url}")
    if a.host == "0.0.0.0":
        print(f"  LAN:  http://{lan_ip()}:{a.port}/")
    print()
    if a.open:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    if a.autostart:
        threading.Timer(1.0, lambda: hub.command("start", {})).start()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
