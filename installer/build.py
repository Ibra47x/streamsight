"""Build the StreamSight online installer.

    python installer/build.py            # writes build/StreamSight.iss and runs Inno Setup 6 if found
    python installer/build.py --no-compile

The installer carries only StreamSight's own code (~2 MB). At install time it downloads every other
component from its official source and verifies each file's SHA-256 (pinned below and in wheels.json).
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "installer")

HF_T = "https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/"
HF_S = "https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/"
PYTHON = ("https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip", "python.zip",
          "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3")
FFMPEG = ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build.zip", "ffmpeg.zip",
          "f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48")
GPU_MODEL = [
    (HF_T + "model.bin", "t_model.bin", "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
    (HF_T + "config.json", "t_config.json", ""),
    (HF_T + "preprocessor_config.json", "t_preprocessor_config.json", ""),
    (HF_T + "tokenizer.json", "t_tokenizer.json", ""),
    (HF_T + "vocabulary.json", "t_vocabulary.json", ""),
]
CUDA = [
    ("https://files.pythonhosted.org/packages/20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/"
     "nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
     "cublas.zip", "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661"),
    ("https://files.pythonhosted.org/packages/3e/fe/ed733d2337cdde5af83f6520778c90d5fe6bd5e5cbca16e368e8392ae5f8/"
     "nvidia_cudnn_cu12-9.29.0.40-py3-none-win_amd64.whl",
     "cudnn.zip", "69e3b98a4307d9981cdb9503e252a9c7d1d760ded838b5728db98b714ba97088"),
]
CPU_MODEL = [
    (HF_S + "model.bin", "s_model.bin", "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    (HF_S + "config.json", "s_config.json", ""),
    (HF_S + "tokenizer.json", "s_tokenizer.json", ""),
    (HF_S + "vocabulary.txt", "s_vocabulary.txt", ""),
]
NL = "\n"


def adds(items):
    return NL.join(f"    AddItem('{u}', '{n}', '{s}');" for u, n, s in items)


def block(cond, items, indent="  "):
    return f"{indent}if {cond} then begin{NL}{adds(items)}{NL}{indent}end;"


def version():
    txt = open(os.path.join(ROOT, "app", "version.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', txt).group(1)


def find_iscc():
    for p in (shutil.which("ISCC"), shutil.which("iscc"),
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
              *sorted(glob.glob(r"C:\Program Files*\Inno Setup *\ISCC.exe"), reverse=True)):
        if p and os.path.exists(p):
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-compile", action="store_true")
    ap.add_argument("--url", default=os.environ.get("STREAMSIGHT_REPO_URL", "https://github.com/Ibra47x/streamsight"))
    args = ap.parse_args()

    wheels = [tuple(w) for w in json.load(open(os.path.join(HERE, "wheels.json"), encoding="utf-8"))]
    py_items = [PYTHON] + [(u, "w_" + fn, sha) for u, fn, sha in wheels]
    iss = open(os.path.join(HERE, "StreamSight.iss.in"), encoding="utf-8").read()
    iss = (iss.replace("{{COMMON}}", block("NeedPy", py_items) + NL + block("NeedFf", [FFMPEG]))
              .replace("{{GPU}}", block("NeedModel", GPU_MODEL, "      ") + NL + block("NeedCuda", CUDA, "      "))
              .replace("{{CPU}}", block("NeedModel", CPU_MODEL, "      ")))
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    out = os.path.join(ROOT, "build", "StreamSight.iss")
    open(out, "w", encoding="utf-8").write(iss)
    ver = version()
    print(f"wrote {out}  (version {ver}, {len(py_items) + 1} common downloads)")
    if args.no_compile:
        return 0
    iscc = find_iscc()
    if not iscc:
        print("Inno Setup 6 not found. Install it (winget install JRSoftware.InnoSetup) or use --no-compile.")
        return 1
    return subprocess.call([iscc, "/Qp", f"/DAppVersion={ver}", f"/DRoot={ROOT}", f"/DAppURL={args.url}", out])


if __name__ == "__main__":
    sys.exit(main())
