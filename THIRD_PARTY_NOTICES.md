# Third-party components

StreamSight's own source code is MIT licensed (see [LICENSE](LICENSE)). The repository does not contain any of the
components below. The Windows installer downloads them at install time from the official source shown, verifies
each file's SHA-256, and installs them alongside StreamSight. Each remains under its own license.

| Component | Source | License |
|---|---|---|
| Python 3.12 (embeddable) | python.org | [PSF License](https://docs.python.org/3/license.html) |
| FFmpeg 9.1 "full" build by Gyan Doshi | github.com/GyanD/codexffmpeg | [GPL v3](https://www.gnu.org/licenses/gpl-3.0.html). StreamSight runs FFmpeg as a separate program and does not link to it. FFmpeg source: https://ffmpeg.org/download.html |
| faster-whisper | PyPI | MIT |
| CTranslate2 | PyPI | MIT |
| Whisper `large-v3-turbo` / `small` weights (CTranslate2 conversions) | huggingface.co | MIT (OpenAI Whisper) |
| Silero VAD (bundled in faster-whisper) | PyPI | MIT |
| PyAV | PyPI | BSD-3-Clause |
| NumPy, SciPy | PyPI | BSD-3-Clause |
| FastAPI, Starlette, Pydantic, Uvicorn, AnyIO, h11, websockets, httptools, watchfiles, click, colorama, python-dotenv, PyYAML | PyPI | MIT / BSD |
| tokenizers, huggingface_hub, hf-xet, httpx, tqdm, filelock, fsspec, packaging, protobuf, flatbuffers, opentelemetry-api, truststore, idna and other dependencies | PyPI | Apache-2.0 / MIT / BSD / MPL-2.0 |
| onnxruntime | PyPI | MIT |
| NVIDIA cuBLAS and cuDNN runtime libraries (only on PCs with an NVIDIA GPU) | PyPI (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) | [NVIDIA Software License Agreement](https://docs.nvidia.com/cuda/eula/) |

The exact files, versions and hashes are pinned in [`installer/wheels.json`](installer/wheels.json) and
[`installer/build.py`](installer/build.py).

Epiphan, Pearl, NVIDIA, Windows and other product names are trademarks of their respective owners. StreamSight is
not affiliated with or endorsed by them.
