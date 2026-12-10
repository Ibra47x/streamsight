<div align="center">

<img src="installer/streamsight.png" width="96" alt="StreamSight icon">

# StreamSight

**See your audio.** A live-stream confidence monitor for AV and streaming operators. It shows loudness meters,
visual alarms and real-time AI captions, and an operator can run audio QC from it without listening.

[![CI](https://github.com/Ibra47x/streamsight/actions/workflows/ci.yml/badge.svg)](https://github.com/Ibra47x/streamsight/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Ibra47x/streamsight?sort=semver)](https://github.com/Ibra47x/streamsight/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6)

[**Download for Windows**](https://github.com/Ibra47x/streamsight/releases/latest) ·
[User guide](docs/user-guide.md) ·
[Encoder setup](docs/encoders.md) ·
[HTTP API](docs/api.md) ·
[Changelog](CHANGELOG.md)

</div>

![StreamSight monitoring a live stream with captions, meters and loudness verdict](docs/images/main.png)

## Why

Most stream monitoring assumes someone is wearing headphones. On a busy show the operator is often
watching five other things, is in a loud room, or is deaf or hard of hearing. StreamSight puts the audio
in front of the operator's eyes:

- **Large live captions** on the picture, so you know someone is actually talking and whether the right mic is open.
- **A plain-language verdict** (LEVEL GOOD, TOO LOUD +4 LU, TOO QUIET, SILENT, NO SIGNAL) instead of a meter you have to interpret.
- **Alarms that can't be missed.** The whole screen border flashes for a critical fault, the tab title changes, desktop
  notifications fire, and phones vibrate. None of it relies on sound.

It accepts any source. Encoders such as the Epiphan Pearl, hardware switchers, software encoders, IP cameras and capture
cards all work. It runs entirely on your own machine: no cloud, no account and no per-minute fees.

## Features

| | |
|---|---|
| **Inputs** | Receive RTMP · SRT (listener) · RTSP (publish) · UDP MPEG-TS. Pull RTSP · RTMP · SRT · HLS · HTTP-TS · HTTP-FLV. DirectShow capture devices · media files |
| **Loudness** | EBU R128 / ITU-R BS.1770 momentary, short-term and gated integrated loudness, LRA, 4× oversampled true peak, verified against the EBU Tech 3341 reference tone |
| **Meters** | L/R peak + RMS with peak hold and latching clip lights, phase correlation, balance, spectrogram, 15-minute loudness history, noise floor |
| **Alarms** | No signal · no audio track · silence · clipping · too loud / too quiet · one channel dead · phase inverted · 50/60 Hz mains hum · DC offset · no video · frozen video. Hold times prevent false alarms; every threshold is adjustable |
| **Captions** | Local speech recognition ([faster-whisper](https://github.com/SYSTRAN/faster-whisper) `large-v3-turbo` on NVIDIA GPUs, `small` on CPU), with live partial words, a confidence underline on uncertain words, a names-and-jargon vocabulary box, 99 languages, and translation to English |
| **Recording** | Records the original stream untouched (no re-encode) to MP4, with a matching `.srt` caption file and a timecoded event list. Markers can be dropped with one key |
| **Remote viewing** | Open the monitor from a phone, tablet or second PC on the same network |
| **Integration** | REST + WebSocket API for tally lights, Bitfocus Companion and Stream Deck. Exports transcripts as TXT / SRT / VTT / JSON and events as CSV |

![Advanced view with spectrogram, loudness history, phase and the event log](docs/images/advanced.png)

## Install

1. Download **`StreamSight-Setup-x.y.z.exe`** from the [latest release](https://github.com/Ibra47x/streamsight/releases/latest).
2. Run it. The installer is about 2 MB. It downloads Python, FFmpeg, the speech model and, if an NVIDIA GPU is
   present, the CUDA libraries, each from its official source with its SHA-256 checked. Allow 1–2 GB of download
   on first install.
3. Launch **StreamSight** from the Start menu.

Updating: run a newer installer over the old one. Components that are already installed are kept, so an update downloads nothing.

**Requirements:** Windows 10 or 11 (x64). An NVIDIA GPU with 4 GB or more of VRAM is recommended for the most accurate
captions. Without one, StreamSight uses a smaller model on the CPU.

## Quick start

**Pull from an encoder.** Click **Source**, choose **Open a URL** and paste the stream address, for example:

```text
rtsp://<encoder-ip>:557/stream_tcp.sdp
http://<encoder-ip>/streams/4/ts
srt://<encoder-ip>:9000
```

**Or let the encoder push to you.** Click **Source**, choose **Receive from encoder → RTMP**, then **Save & Start**. Point the
encoder at the URL the dialog shows (`rtmp://<this-pc>:1935/live`, key `stream`).

Per-encoder notes, including an Epiphan Pearl walkthrough, are in [docs/encoders.md](docs/encoders.md).

Keyboard: `S` start/stop · `R` record · `M` marker · `A` acknowledge · `V` simple/advanced · `C` captions · `F` full screen · `L` listen.

## Run from source

```powershell
git clone https://github.com/Ibra47x/streamsight.git
cd streamsight
python -m pip install -r requirements.txt   # add  -r requirements-gpu.txt  for NVIDIA
winget install Gyan.FFmpeg                   # or put ffmpeg.exe on PATH
python app/launcher.py                       # --network to allow other devices, --headless for no window
```

Run the tests with `python -m pip install -r requirements-dev.txt` then `python -m pytest`. Build the installer with
`python installer/build.py` (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)). The design is described in
[docs/architecture.md](docs/architecture.md).

## Roadmap

Ideas are tracked in [issues](https://github.com/Ibra47x/streamsight/issues). Candidates include multi-stream
grid view, NDI input, SMPTE timecode display, per-channel mapping for 5.1 / multichannel sources, macOS and Linux
packages, and caption output (CEA-608/708 and WebVTT push).

## Contributing

Bug reports from real shows are the most valuable thing you can send. Include the encoder model, the stream type and
the event log export. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, and see
[SECURITY.md](SECURITY.md) for reporting vulnerabilities privately.

## License

[MIT](LICENSE). StreamSight downloads and uses third-party components under their own licenses, including FFmpeg under
the GPL. They are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Product names are trademarks of their
owners and are used only to describe compatibility.
