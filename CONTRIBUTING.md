# Contributing to StreamSight

Thanks for helping. StreamSight is used during live shows, so reliability matters more than features.

## Reporting a bug

Open a [bug report](https://github.com/Ibra47x/streamsight/issues/new?template=bug_report.yml) and include:

- StreamSight version (title bar or installer name), Windows version, GPU
- Encoder or source (model and firmware) and the stream type (RTSP, SRT, HLS ...)
- What you expected and what happened
- The event log (**Export → Events CSV**) and `%LOCALAPPDATA%\StreamSight\streamsight.log`. Remove IP addresses or
  stream keys you don't want to publish

## Suggesting a feature

Open a [feature request](https://github.com/Ibra47x/streamsight/issues/new?template=feature_request.yml) that describes
the problem on your show, not only the solution. Questions and show-and-tell go in
[Discussions](https://github.com/Ibra47x/streamsight/discussions).

## Development setup

```powershell
git clone https://github.com/Ibra47x/streamsight.git
cd streamsight
python -m venv .venv; .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt     # plus -r requirements-gpu.txt for NVIDIA
winget install Gyan.FFmpeg
python app/launcher.py
```

Useful flags: `--headless` (no window), `--network` (listen on all interfaces), `--autostart` (start the saved source).

To feed a test stream without an encoder:

```powershell
ffmpeg -re -f lavfi -i testsrc2=size=1280x720:rate=30 -f lavfi -i "sine=frequency=1000:sample_rate=48000" -ac 2 -c:v libx264 -preset veryfast -c:a aac -f flv rtmp://127.0.0.1:1935/live/stream
```

## Pull requests

1. Open an issue first for anything larger than a small fix, so we can agree on the approach.
2. Branch from `main`, keep each PR to one change, and add or update tests in `tests/` for logic changes.
3. Run `python -m ruff check app tests` and `python -m pytest` before pushing. CI runs both.
4. Update `CHANGELOG.md` under **Unreleased** and the docs if behaviour changes.
5. Use clear commit messages in the imperative ("Fix HLS stall detection"). We follow
   [Conventional Commits](https://www.conventionalcommits.org/) loosely: `fix:`, `feat:`, `docs:`, `test:`, `ci:`.

Guidelines:

- **Alarms must not cry wolf.** Any new alarm needs a hold time and a test showing that short blips don't trigger it.
- **Don't add protocol-specific FFmpeg options without a fallback.** An unknown option aborts the whole input.
- **The UI must work without sound.** Anything shown only by audio, or only by colour, is a bug.
- **No new runtime dependencies** without discussion. The installer pins and hashes every file.

## Releasing (maintainers)

1. Bump `app/version.py`, move **Unreleased** entries in `CHANGELOG.md` under the new version.
2. Tag `vX.Y.Z` and push the tag. The release workflow builds the installer and drafts a GitHub release.
3. Review the draft notes and publish.

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE) and that you will
follow the [Code of Conduct](CODE_OF_CONDUCT.md).
