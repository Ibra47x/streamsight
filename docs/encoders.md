# Connecting an encoder

StreamSight works with any source FFmpeg can open. There are two ways to connect, and pulling is usually easier
because nothing on the encoder needs changing.

| | Pull (StreamSight opens the encoder's stream) | Push (encoder sends to StreamSight) |
|---|---|---|
| Setup on the encoder | Enable the stream output | Add a destination pointing at this PC |
| Firewall | Nothing to open on this PC | Allow StreamSight on private networks |
| Best protocols | RTSP over TCP, HTTP-TS, SRT | RTMP, SRT |

## Latency by protocol (pull)

| Protocol | Typical delay | Notes |
|---|---|---|
| RTSP (TCP) | under 1 s | Recommended for LAN monitoring. StreamSight always requests TCP transport |
| HTTP MPEG-TS | about 1 s | Simple and robust |
| HTTP-FLV | about 1 s | |
| SRT | 0.2–1 s | Set the encoder as listener; StreamSight calls it |
| HLS | 6–20 s | Works, but arrives in whole segments. Use it only when nothing else is available |

## Epiphan Pearl (Pearl-2, Pearl Mini, Pearl Nano)

Each Pearl channel publishes several outputs. Replace `<pearl-ip>` and the channel number `4` with your own:

```text
rtsp://<pearl-ip>:557/stream_tcp.sdp           # RTSP, recommended
http://<pearl-ip>/streams/4/ts                 # MPEG-TS over HTTP
http://<pearl-ip>/streams/4/flv                # FLV over HTTP
http://<pearl-ip>/streams/4/hls/stream.m3u8    # HLS (higher latency)
```

In StreamSight: **Source → Open a URL**, paste one of these, then **Save & Start**.

To push instead, add an RTMP stream on the channel's **Streaming** page with URL `rtmp://<this-pc-ip>:1935/live` and
stream key `stream`, then select **Source → Receive from encoder → RTMP** in StreamSight.

## Software encoders, switchers and cameras

- **RTMP push:** in the encoder's custom server field, enter `rtmp://<this-pc-ip>:1935/live` and use the stream key `stream`.
- **SRT push:** use caller mode to `srt://<this-pc-ip>:9000` and choose **Receive from encoder → SRT** in StreamSight.
- **IP cameras:** most publish RTSP. Paste the camera's RTSP URL into **Open a URL**.
- **Capture cards and USB devices:** choose **Capture device** and pick the video and audio inputs.

## Troubleshooting

| Symptom | Check |
|---|---|
| Pill stays **CONNECTING** | Open the URL in VLC on the same PC. If VLC cannot play it, the address or network is wrong |
| **WAITING** never turns **LIVE** (push) | Windows Firewall: allow StreamSight on private networks (the installer offers this). Confirm the encoder is using this PC's LAN IP |
| **NO AUDIO TRACK** | The encoder channel has no audio source assigned |
| Captions slow | Settings → Transcription → model `small`, or check that the status line says `on CUDA` |
