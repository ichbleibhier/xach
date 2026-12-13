"""Small shared helpers: paths, ffmpeg, json, hashing, terse logging."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONT_DIR = ASSETS / "fonts"
FONT_NAME = "Archivo Black"
W, H, FPS = 1080, 1920, 30


def log(msg: str) -> None:
    """One short line per step: output is read by an agent, so keep it terse."""
    print(msg, flush=True)


def die(msg: str) -> None:
    sys.exit(f"error: {msg}")


def load_json(p: Path):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def digest(*parts) -> str:
    h = hashlib.sha1()
    for part in parts:
        if isinstance(part, Path):
            part = f"{part}:{part.stat().st_mtime_ns if part.exists() else 0}"
        h.update(json.dumps(part, sort_keys=True, default=str).encode())
    return h.hexdigest()[:12]


def ffmpeg_bin() -> str:
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        die("ffmpeg not found. Windows: winget install Gyan.FFmpeg   (then reopen the terminal)")


def ffprobe_bin() -> str | None:
    p = shutil.which("ffprobe")
    if p:
        return p
    cand = Path(ffmpeg_bin()).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
    return str(cand) if cand.exists() else None


def run(cmd: list, cwd: Path | None = None, quiet: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-12:])
        die(f"{Path(str(cmd[0])).name} failed:\n{tail}")
    if not quiet and r.stdout.strip():
        log(r.stdout.strip())
    return r


def ffmpeg(args: list, cwd: Path | None = None) -> None:
    run([ffmpeg_bin(), "-hide_banner", "-v", "error", "-y", *args], cwd=cwd)


def duration(path: Path) -> float:
    fp = ffprobe_bin()
    if fp:
        r = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    import re
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


_ENC = None


def video_encoder() -> list:
    """NVENC on an NVIDIA card (fast on an RTX 3060/5060), libx264 otherwise. XACH_ENCODER=x264 forces CPU."""
    global _ENC
    if _ENC is None:
        want = os.environ.get("XACH_ENCODER", "auto")
        _ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]
        if want in ("auto", "nvenc"):
            r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-v", "error", "-f", "lavfi", "-i",
                                "color=black:s=256x256:d=0.1", "-c:v", "h264_nvenc", "-f", "null", "-"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                _ENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
    return _ENC + ["-pix_fmt", "yuv420p"]
