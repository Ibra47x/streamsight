# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.1.1] - 2026-12-10

First public release. Identical to 1.1.0 (the private build) apart from the open-source repository, license and
release tooling.

### Changed
- Source published under the MIT license with CI, release automation and documentation.

## [1.1.0] - 2026-12-10

Private build; the fixes below are included in 1.1.1.

### Fixed
- RTSP, HTTP-TS and HTTP-FLV pull sources failed with `Option rw_timeout not found`. Protocol-specific timeout
  options are no longer passed; a watchdog restarts connections that stop delivering data instead.
- HLS sources dropped every few seconds. HLS input is now paced in real time and the stall threshold allows for
  segment-sized gaps.
- Silence and level alarms fired too often. Thresholds and hold times were retuned (silence: −60 dBFS for 10 s), and
  only unacknowledged critical alarms flash the screen.

### Changed
- The installer keeps components that are already installed, so updating downloads nothing.

## 1.0.0 (private preview)

### Added
- Live monitoring of RTMP, SRT, RTSP, UDP, HLS and HTTP streams, capture devices and media files.
- EBU R128 loudness metering, true peak, phase, balance, spectrogram and loudness history.
- Visual alarms with screen flash, desktop notifications and phone vibration.
- Real-time local captions with faster-whisper; transcript export to TXT/SRT/VTT/JSON.
- Pass-through recording with captions and event list; markers.
- REST and WebSocket API.
- Online Windows installer that downloads and verifies every component.

[Unreleased]: https://github.com/Ibra47x/streamsight/compare/v1.1.1...HEAD
[1.1.1]: https://github.com/Ibra47x/streamsight/releases/tag/v1.1.1
[1.1.0]: https://github.com/Ibra47x/streamsight/commit/997d71a
