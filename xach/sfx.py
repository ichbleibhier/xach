"""Sound: an automatic sound-effect plan from the cut list and the animations, rendered by earshot in ONE call,
plus a music bed. Free and on the CPU; no agent tokens are spent placing ordinary whooshes and hits.

Auto cues (turn off with "sfx_auto": false in beats.json):
  every cut          a short whoosh just before the cut
  impact shots       a deep boom on the cut
  shatter / squash   a hit at that moment;  pop_in -> a pop
Your own cues: a beat's "sfx": [{"want": "a wet fart", "at": 0.4}]  ("at" = fraction of the beat; or "shot": id)
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from .project import Project
from .util import die, digest, load_json, log, save_json

AUTO = {
    "whoosh": {"sound": "whoosh/fast"},
    "boom": {"sound": "boom/deep"},
    "pop": {"sound": "thump/appear"},
    "hit": {"want": "a cartoon punch hit"},
    "riser": {"sound": "rise/tension"},
}
MUSIC = {"playful": "bed/playful", "warm": "bed/warm", "dark": "drone/dark", "chip": "bed/8bit", "space": "space_hum/ship"}


def earshot_cmd() -> list:
    exe = shutil.which("earshot")
    if exe:
        return [exe]
    try:
        import earshot  # noqa: F401
        return [sys.executable, "-m", "earshot"]
    except ImportError:
        die('earshot missing: pip install "earshot @ git+https://github.com/Leonxlnx/earshot"')


def plan(pr: Project, timing: dict, durs: dict) -> list:
    """[(time_s, sound_name, gain_db)] plus the spec entries earshot must render."""
    cues, specs = [], {}
    auto = pr.data.get("sfx_auto", True)
    beat_t = {b["id"]: b for b in timing["beats"]}

    def need(name, entry):
        specs.setdefault(name, entry)

    if auto:
        first = True
        for b, s in pr.shots():
            t = durs[s["id"]]["start"]
            if not first:
                need("whoosh", AUTO["whoosh"])
                cues.append((max(t - 0.12, 0), "whoosh", -10))
            first = False
            if s.get("impact"):
                need("boom", AUTO["boom"])
                cues.append((t, "boom", -6))
            scene = s.get("scene") or {}
            anims = scene.get("anims", []) + (s.get("with", {}) or {}).get("add_anims", [])
            for a in anims:
                kind = {"shatter": "boom", "squash": "hit", "pop_in": "pop"}.get(a.get("do"))
                if kind:
                    need(kind, AUTO[kind])
                    at = t + durs[s["id"]]["dur"] * float((a.get("t") or [0])[0])
                    cues.append((at, kind, -9 if kind == "pop" else -7))
    for b in pr.beats:
        for i, x in enumerate(b.get("sfx", [])):
            name = x.get("name") or f"{b['id']}_{i}"
            need(name, {k: v for k, v in x.items() if k in ("want", "sound", "dur", "pitch", "seed", "events")})
            if x.get("shot") in durs:
                t = durs[x["shot"]]["start"] + durs[x["shot"]]["dur"] * float(x.get("at", 0))
            else:
                bt = beat_t[b["id"]]
                t = bt["start"] + (bt["end"] - bt["start"]) * float(x.get("at", 0))
            cues.append((t, name, float(x.get("gain", -4))))
    # [cue] markers in the narration that the voice did not perform ([music], [boom], [fart] ...)
    markers = pr.data.get("sfx_markers", {})
    for w in timing.get("words", []):
        if "cue" not in w or "end" in w:
            continue
        c = w["cue"]
        if c == "music":
            need("boom", AUTO["boom"])
            cues.append((w["start"], "boom", -5))
            DROPS.append(w["start"])
            continue
        need(c, markers.get(c, {"want": c.replace("_", " ")}))
        cues.append((w["start"], c, -5))
    return sorted(cues), specs


DROPS = []


def make(pr: Project, timing: dict, durs: dict) -> dict:
    DROPS.clear()
    cues, specs = plan(pr, timing, durs)
    out_dir = pr.p("audio", "sfx", "x").parent
    music = pr.data.get("music", "playful")
    if music and music != "none" and not Path(pr.dir, str(music)).exists():
        mid = MUSIC.get(music, music)
        specs["_music"] = {"sound": mid, "loop": True, "dur": min(60, timing["duration"] + 2)}
    entries = [{"name": k, **v} for k, v in specs.items()]
    key = digest(entries)
    stamp = out_dir / "key"
    made = 0
    if entries and (not stamp.exists() or stamp.read_text() != key):
        spec = out_dir / "spec.json"
        save_json(spec, {"sounds": entries})
        r = subprocess.run(earshot_cmd() + ["make", "--spec", str(spec), "-o", str(out_dir)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            die("earshot failed:\n" + "\n".join((r.stderr or r.stdout).strip().splitlines()[-8:]))
        bad = [l for l in r.stdout.splitlines() if ": " in l and "clean" not in l and l.split(":")[0].endswith(".wav")]
        stand_in = [l for l in r.stdout.splitlines() if "makes no" in l]
        for l in bad + stand_in:
            log(f"  sfx note: {l.strip()[:160]}")
        stamp.write_text(key)
        made = len(entries)
    music_file = None
    if music and music != "none":
        music_file = Path(pr.dir, str(music)) if Path(pr.dir, str(music)).exists() else out_dir / "_music.wav"
    files = {e["name"]: str(out_dir / f"{e['name']}.wav") for e in entries if e["name"] != "_music"}
    result = {"music_drop": min(DROPS) if DROPS else None, "cues": [{"t": round(t, 3), "name": n, "gain": g, "file": files[n]} for t, n, g in cues if n in files],
              "music": str(music_file) if music_file else None}
    save_json(pr.p("build", "sfx.json"), result)
    log(f"sfx: {len(result['cues'])} cues, {len(files)} sounds ({made} rendered), music {music or 'none'}")
    return result
