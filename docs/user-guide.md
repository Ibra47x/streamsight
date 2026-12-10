# User guide

## The screen

| Area | Meaning |
|---|---|
| **Status pill** | OFFLINE · WAITING · CONNECTING · **LIVE** · STALLED · RECONNECTING · ERROR |
| **Activity badge** (on video) | **SPEECH** (blue) · **SOUND / MUSIC** (purple) · **SILENCE** (red). The bar shows how sure the AI is that someone is talking |
| **Glow around the picture** | Pulses with loudness. Green is normal, red is too loud |
| **L / R meters** | Peak (faint), RMS (solid), peak-hold line, latching **CLIP** lights |
| **Verdict box** | ✓ LEVEL GOOD · ▲ TOO LOUD +n LU · ▼ TOO QUIET −n LU · SILENT · NO SIGNAL |
| **Loudness bar** | Green zone is your target ± tolerance. The arrow is short-term loudness |
| **Captions** | Finished lines in white. Words still being spoken are in grey italics |
| **Transcript** | Timestamped. Words the AI is unsure of are dimmed and underlined (hover to see the confidence). Alarms and markers are interleaved |

**Advanced view** (`V`) adds the spectrogram, a 15-minute loudness history, phase and balance meters, max true
peak, LRA, noise floor, clip counter, stream bitrate / fps / reconnects, the event log, and **Listen** (plays the
audio on this device for a hearing colleague).

## Alarms

| Alarm | Severity | Default trigger |
|---|---|---|
| NO SIGNAL | critical | Stream was live and stopped arriving for 5 s |
| NO AUDIO TRACK | critical | Stream has no audio |
| SILENCE | critical | Peak below −60 dBFS for 10 s |
| CLIPPING | warning | Sample peak at or above −0.1 dBFS |
| TOO LOUD / TOO QUIET | warning | Short-term loudness outside target ± tolerance (−16 LUFS ± 6) for 5 s / 15 s |
| ONE CHANNEL DEAD | warning | One side silent while the other has audio, 3 s |
| PHASE INVERTED | warning | Correlation below −0.3 for 3 s |
| MAINS HUM | warning | 50 or 60 Hz harmonics standing out for 10 s |
| DC OFFSET | info | Sustained DC offset |
| NO VIDEO | warning | No picture for 3 s |
| VIDEO FROZEN | warning | Identical frames for 10 s (off by default) |

When an alarm is raised, a chip appears in the alarm bar. Critical alarms blink and flash the screen border until
you press **Acknowledge** (`A`). The chip stays until the problem clears. Thresholds, hold times, screen flash,
desktop notifications and phone vibration are all in **⚙ Settings**.

For a broadcast delivery spec, set the loudness target to −23 LUFS (EBU R128) or −24 LKFS (ATSC A/85). The default
of −16 LUFS suits streaming platforms.

## Captions

Captions run locally. On an NVIDIA GPU the default model is `large-v3-turbo`, and without a GPU it is `small`.
In **Settings → Transcription** you can:

- pick a language, or leave it on auto-detect
- translate any language to English
- add **Names & jargon** (presenters, products, places) so they are spelled correctly
- adjust how quickly a line is finished and how sensitive the speech detector is

## Recording

**REC** (`R`) saves the incoming stream without re-encoding. On stop you get an `.mp4`, a matching `.srt` and an
`_events.txt` with timecoded alarms and markers. The default folder is `Videos\StreamSight`. Auto-record (start
recording whenever the stream goes live) is in Settings.

**Marker** (`M`) adds a timestamped flag. Right-click it, or Shift+click, to name it.

## Viewing from other devices

Start **StreamSight (phones & other PCs can view)** from the Start menu, then open `http://<this-pc-ip>:8080` on any
device on the same network. Phones vibrate on alarms.

## Keyboard

`S` start/stop · `R` record · `M` marker · `A` acknowledge · `V` simple/advanced · `C` captions on video ·
`F` or double-click full screen · `L` listen

## Files

| What | Where (installed) |
|---|---|
| Settings | `%LOCALAPPDATA%\StreamSight\settings.json` |
| Log | `%LOCALAPPDATA%\StreamSight\streamsight.log` |
| Event history | `%LOCALAPPDATA%\StreamSight\events.log` |
| Recordings | `%USERPROFILE%\Videos\StreamSight` |
