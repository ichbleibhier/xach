"""QA evidence for a cheap reviewer: ONE contact-sheet image (a frame per shot, labelled) and a few numbers,
instead of an agent opening many frames. ~1 image + ~200 tokens of text per check."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .project import Project
from .util import ffmpeg, ffmpeg_bin, log, save_json


def sheet(pr: Project, frames: list, out: Path, cols: int = 4, width: int = 1280) -> Path:
    """frames: [(label, image_or_video_path, t_seconds)]"""
    tiles = []
    tdir = pr.p("build", "qa", "tiles", "x").parent
    for i, (label, src, t) in enumerate(frames):
        if not Path(src).exists():
            continue
        tile = tdir / f"{i:03d}.png"
        tw = width // cols
        args = (["-ss", f"{t:.2f}"] if Path(src).suffix.lower() == ".mp4" else []) + ["-i", src]
        safe = re.sub(r"[^A-Za-z0-9_ .-]", "", label)[:24]
        ffmpeg([*args, "-frames:v", "1", "-vf",
                f"scale={tw}:-2,drawbox=y=0:w=iw:h=26:color=black@0.6:t=fill,"
                f"drawtext=text='{safe}':x=6:y=5:fontsize=16:fontcolor=white", tile])
        tiles.append(tile)
    if not tiles:
        return out
    rows = (len(tiles) + cols - 1) // cols
    ffmpeg(["-framerate", "1", "-i", tdir / "%03d.png", "-vf", f"tile={cols}x{rows}:padding=4:color=black",
            "-frames:v", "1", "-q:v", "4", out])
    for t in tiles:
        t.unlink()
    return out


def loudness(path: Path) -> dict:
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = r.stderr[r.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    p = re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
    return {"lufs": float(i.group(1)) if i else None, "true_peak": float(p.group(1)) if p else None}


def check_final(pr: Project, final: Path, durs: dict) -> dict:
    frames = [(sid, final, d["start"] + d["dur"] * 0.55) for sid, d in durs.items()]
    img = sheet(pr, frames, pr.p("build", "qa", "final_sheet.jpg"))
    lo = loudness(final)
    cut = json.loads(pr.p("build", "cut.json").read_text())
    res = {"sheet": str(img), "duration": round(cut["duration"], 1), **lo,
           "longest_shot": max(round(d["dur"], 2) for d in durs.values()),
           "shots": len(durs)}
    flags = []
    if lo["lufs"] is not None and not -16 <= lo["lufs"] <= -12:
        flags.append(f"loudness {lo['lufs']} LUFS (want -14)")
    if res["longest_shot"] > 4.5:
        flags.append(f"a shot holds {res['longest_shot']} s (style: <= 4 s)")
    if res["duration"] > 62:
        flags.append("over 60 s")
    res["flags"] = flags
    save_json(pr.p("build", "qa", "qa.json"), res)
    log(f"qa: sheet {Path(img).relative_to(pr.dir)}; {res['duration']} s, {lo['lufs']} LUFS, "
        f"flags: {'; '.join(flags) or 'none'}")
    return res
