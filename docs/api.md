# HTTP and WebSocket API

StreamSight serves its UI and API from the same port (default `8080`). By default it listens only on `127.0.0.1`.
Start it with `--network` (or the "phones & other PCs can view" shortcut) to allow other devices.

> The API has no authentication. Only enable network access on networks you trust.

## REST

| Method | Path | Description |
|---|---|---|
| GET | `/api/state` | Status, active alarms, latest meter values, recording state |
| POST | `/api/cmd/{name}` | Run a command (below). JSON body optional |
| GET | `/api/settings` | Current settings |
| GET | `/api/devices` | DirectShow capture devices |
| GET | `/api/transcript.txt` · `.srt` · `.vtt` · `.json` | Transcript of the current session |
| GET | `/api/events.csv` | Alarm, marker and status history |
| GET | `/snapshot.jpg` | Latest video frame |
| GET | `/video.mjpg` | Live MJPEG preview |

### Commands

| Command | Body | Effect |
|---|---|---|
| `start` | `{"source": {...}}` (optional) | Start monitoring |
| `stop` | | Stop monitoring |
| `rec_start` / `rec_stop` | | Start / stop recording |
| `marker` | `{"label": "Act 2"}` | Add a timestamped marker |
| `ack` | | Acknowledge alarms (stops flashing) |
| `reset_loudness` | | Reset integrated loudness, max true peak and clip count |
| `clear_transcript` | | Clear the transcript |
| `settings` | `{"patch": {...}, "restart": true}` | Change settings |

Examples:

```powershell
curl.exe -X POST http://127.0.0.1:8080/api/cmd/marker -H "Content-Type: application/json" -d "{\"label\":\"Walk-in\"}"
curl.exe http://127.0.0.1:8080/api/state
```

**Bitfocus Companion / Stream Deck:** use the *Generic HTTP* module with a POST to `/api/cmd/marker`, `/api/cmd/ack`,
`/api/cmd/rec_start` and so on. To drive a tally or feedback, poll `/api/state` and check `alarms` (an empty list
means all clear) and `status.state` (`live`, `waiting`, `stalled` and so on).

## WebSocket

- `ws://host:8080/ws`: JSON messages, each with a type field `t`: `hello` (full state on connect), `m` (meter frame,
  20 per second: peak, RMS, true peak, momentary / short-term / integrated loudness, correlation, spectrum), `hist`
  (1 Hz history point), `status`, `alarms`, `caption` (partial and final lines), `vad`, `asr_status`, `event`, `rec`,
  `settings`, `transcript_cleared`.
- `ws://host:8080/ws/audio`: raw PCM for listen-in (16-bit little-endian, 48 kHz stereo).
