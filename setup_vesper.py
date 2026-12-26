"""Automated setup for Vesper: creates .venv, installs requirements, and downloads voice & ASR models."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PY = VENV / "Scripts" / "python.exe"
MODELS = ROOT / "models"

KOKORO_FILES = {
    MODELS / "kokoro" / "kokoro-v1.0.onnx": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    MODELS / "kokoro" / "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}

HF_MODELS = [
    ("npario/Breeze-TTS-2-GGUF", "breeze-tts-2-q4_k.gguf", MODELS / "breeze"),
    ("ggml-org/Qwen3-ASR-1.7B-GGUF", "qwen3-asr-1.7b-q8_0.gguf", MODELS / "ears"),
]


def _run(cmd: list[str]) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.check_call(cmd, cwd=str(ROOT))


def ensure_venv() -> Path:
    if not VENV_PY.exists():
        print("[1/4] Creating Python virtual environment (.venv)...")
        _run([sys.executable, "-m", "venv", str(VENV)])
    else:
        print("[1/4] Virtual environment (.venv) already exists.")
    print("[2/4] Installing Python dependencies from requirements.txt...")
    _run([str(VENV_PY), "-m", "pip", "install", "--upgrade", "pip"])
    _run([str(VENV_PY), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    return VENV_PY


def _download_url(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1024:
        print(f"  - Already present: {dest.relative_to(ROOT)}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  - Downloading {dest.name}...")
    urllib.request.urlretrieve(url, str(tmp))
    os.replace(tmp, dest)


def download_models(py: Path) -> None:
    print("[3/4] Checking bundled voice reference & downloading voice/ASR models...")
    ref_wav = ROOT / "emma" / "voice" / "voice.wav"
    ref_txt = ROOT / "emma" / "voice" / "voice.txt"
    if ref_wav.exists() and ref_txt.exists():
        print("  - Emma voice reference found (emma/voice/voice.wav).")
    else:
        print("  ! Warning: emma/voice/voice.wav or voice.txt missing.")

    for dest, url in KOKORO_FILES.items():
        try:
            _download_url(url, dest)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! Could not download {dest.name}: {exc}")

    code = (
        "from huggingface_hub import hf_hub_download\n"
        "from pathlib import Path\n"
        "import shutil\n"
        f"items = {[(repo, fname, str(out)) for repo, fname, out in HF_MODELS]!r}\n"
        "for repo, fname, out_dir in items:\n"
        "    target = Path(out_dir) / fname\n"
        "    if target.exists() and target.stat().st_size > 1024:\n"
        "        print('  - Already present:', target)\n"
        "        continue\n"
        "    Path(out_dir).mkdir(parents=True, exist_ok=True)\n"
        "    print('  - Downloading', fname, 'from', repo, '...')\n"
        "    try:\n"
        "        got = hf_hub_download(repo_id=repo, filename=fname, local_dir=out_dir)\n"
        "        print('    Saved:', got)\n"
        "    except Exception as e:\n"
        "        print('  ! Failed to download', fname, ':', e)\n"
    )
    subprocess.call([str(py), "-c", code], cwd=str(ROOT))


def check_external_tools() -> None:
    print("[4/4] Checking external runtime binaries...")
    audio_exe = ROOT / "voice_engine" / "audiocpp_server.exe"
    agy_local = ROOT / "agy" / "agy.exe"
    agy_sys = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    print(f"  - audio.cpp (Breeze/Qwen GPU runtime): {'OK' if audio_exe.exists() else 'MISSING (place audiocpp_server.exe in voice_engine/ for GPU TTS/ASR; CPU fallback Kokoro/Whisper still works)'}")
    print(f"  - Antigravity CLI (agy.exe): {'OK' if (agy_local.exists() or agy_sys.exists()) else 'MISSING (install Antigravity CLI and sign in)'}")
    print("\nSetup complete. Run 'Start Vesper.cmd' to launch Vesper.")


def main() -> None:
    py = ensure_venv()
    download_models(py)
    check_external_tools()


if __name__ == "__main__":
    main()
