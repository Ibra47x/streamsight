# Architecture

```text
 source ──► FFmpeg (one process per session)
              ├─ audio  tap: f32le 48 kHz stereo ──► AudioAnalyzer ──► meters, AlarmEngine
              │                                         └─ 16 kHz mono ──► Transcriber (faster-whisper + Silero VAD)
              ├─ video  tap: MJPEG preview ─────────► /video.mjpg, frozen / no-video detection
              └─ record tap: original stream (-c copy, MPEG-TS) ──► Recorder ──► MP4 + .srt + events
                                       │
                         Hub (server.py) ──► FastAPI: REST, /ws JSON, /ws/audio ──► web UI (no build step)
```

| File | Role |
|---|---|
| `app/ingest.py` | Builds the FFmpeg command for each source type. Python listens on three local TCP ports and FFmpeg connects to them. Reads `-progress` stats, detects missing audio or video streams, and reconnects with a watchdog |
| `app/analysis.py` | `AudioAnalyzer`: K-weighting, momentary / short-term / gated integrated loudness, LRA, 4× true peak, correlation, balance, 96-band spectrum, hum, DC and noise floor, all in 50 ms blocks. `AlarmEngine`: conditions with on/off hold times |
| `app/transcriber.py` | Voice-activity endpointing, live partial results (beam 1) and final results (beam 5, word confidence), vocabulary prompt, hallucination filter, and GPU to CPU fallback |
| `app/recorder.py` | Writes the untouched stream aligned to TS packets, then remuxes it to MP4 on stop |
| `app/server.py` | `Hub` wires everything together. API, WebSockets, 1 Hz health monitor |
| `app/launcher.py` | Starts the server and opens a dedicated app window (Edge `--app`) |
| `app/config.py` | Defaults, persisted settings and schema migration |
| `web/` | Plain HTML/CSS/JS. Meters draw on canvas at the display refresh rate |
| `installer/` | Inno Setup template and build script for the online installer |

## Design choices

- **FFmpeg does all decoding.** Any input FFmpeg supports works, and protocol support improves with FFmpeg updates.
- **Pass-through recording.** The recording is the exact stream that arrived, so monitoring never alters what is archived.
- **Every alarm has hold times.** An alarm is meant to be acted on. Short blips that resolve themselves do not trigger one.
- **Everything runs locally.** No cloud service, so it works on isolated show networks and there are no costs per hour.
- **No front-end build step.** Contributors can edit `web/` and reload the page.

## Tests

`tests/` checks loudness against the EBU Tech 3341 reference tone, peak, true peak, phase, hum detection, the alarm
hold logic and the FFmpeg arguments for each source type. CI runs them on Windows and Linux.
