"""Shots: turn each shot's scene (or template) into frames with Blender, then an MP4 per shot.

A shot in beats.json takes ONE of:
  "template": "macro_inside", "with": {...}   a ready-made scene from templates/ (cheapest for an agent to write)
  "scene": {...}                              a full scene spec (docs/SCENES.md)
  "file": "my_clip.mp4" / "img.png"           a clip or still you made elsewhere (stills get camera motion later)
"""
from __future__ import annotations

import copy
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .project import Project
from .util import FONT_DIR, FPS, H, ROOT, W, die, digest, ffmpeg, load_json, log, save_json, video_encoder

TEMPLATES = ROOT / "templates"
SCENE_PY = Path(__file__).with_name("blender_scene.py")
QUALITY = {
    #          render size     eevee samples  cycles samples
    "test":   ((216, 384), 4, 4),       # smoke test of the whole pipeline in seconds
    "draft":  ((540, 960), 16, 24),
    "final":  ((1080, 1920), 64, 128),
}


# ------------------------------------------------------------------------------------------- templates


def template_names() -> list:
    return sorted(p.stem for p in TEMPLATES.glob("*.json"))


def expand_template(name: str, params: dict) -> dict:
    f = TEMPLATES / f"{name}.json"
    if not f.exists():
        die(f"no template '{name}'. Have: {', '.join(template_names())}")
    t = load_json(f)
    vals = {**t.get("_params", {}), **(params or {})}
    vals = {k: (v["default"] if isinstance(v, dict) and "default" in v else v) for k, v in vals.items()}
    missing = [k for k, v in vals.items() if v is None]
    if missing:
        die(f"template {name} needs: {', '.join(missing)}")

    def sub(x):
        if isinstance(x, str):
            if x.startswith("{{") and x.endswith("}}") and x.count("{{") == 1:
                return copy.deepcopy(vals.get(x[2:-2].strip(), x))
            for k, v in vals.items():
                x = x.replace("{{" + k + "}}", str(v))
            return x
        if isinstance(x, list):
            return [sub(i) for i in x]
        if isinstance(x, dict):
            return {k: sub(v) for k, v in x.items() if not k.startswith("_")}
        return x
    scene = sub(t)
    for k in ("objects", "anims"):          # extra objects/anims the shot adds on top of the template
        if params and params.get("add_" + k):
            scene.setdefault(k, []).extend(params["add_" + k])
    if params and params.get("camera"):
        scene["camera"] = {**scene.get("camera", {}), **params["camera"]}
    return scene


def describe_templates() -> str:
    out = []
    for n in template_names():
        t = load_json(TEMPLATES / f"{n}.json")
        ps = ", ".join(f"{k}={json.dumps(v.get('default') if isinstance(v, dict) else v)}"
                       for k, v in t.get("_params", {}).items())
        out.append(f"{n}: {t.get('_about', '')}\n    params: {ps}")
    return "\n".join(out)


# ------------------------------------------------------------------------------------------- shot timing


def shot_durations(pr: Project, timing: dict) -> dict:
    """Each beat's narration span split over its shots (by 'weight'); the last shot of a beat also covers the gap."""
    bt = {b["id"]: b for b in timing["beats"]}
    out = {}
    beats = pr.beats
    for i, b in enumerate(beats):
        start = bt[b["id"]]["start"]
        end = bt[beats[i + 1]["id"]]["start"] if i + 1 < len(beats) else timing["duration"] + 0.6
        ws = [float(s.get("weight", 1)) for s in b["shots"]]
        t = start
        for s, w in zip(b["shots"], ws):
            d = (end - start) * w / sum(ws)
            out[s["id"]] = {"start": round(t, 3), "dur": round(d, 3)}
            t += d
    return out


def scene_for(pr: Project, shot: dict) -> dict | None:
    if shot.get("scene"):
        sc = copy.deepcopy(shot["scene"])
    elif shot.get("template"):
        sc = expand_template(shot["template"], shot.get("with", {}))
    else:
        return None
    # characters: an object {"use": "boy"} pulls a reusable object from beats.json "characters"
    chars = pr.data.get("characters", {})
    objs = []
    for o in sc.get("objects", []):
        if isinstance(o, dict) and o.get("use") in chars and isinstance(chars[o["use"]], dict):
            o = {**chars[o["use"]], **{k: v for k, v in o.items() if k != "use"}}
        objs.append(o)
    sc["objects"] = objs
    if "ph:" in json.dumps(sc) or sc.get("env", {}).get("hdri"):
        from . import polyhaven
        sc = polyhaven.resolve_scene(sc)
    return sc


# ------------------------------------------------------------------------------------------- blender


def blender_cmd() -> list | None:
    env = os.environ.get("XACH_BLENDER")
    if env:
        return [env, "-b", "--factory-startup", "--python-exit-code", "1", "--python"]
    exe = shutil.which("blender")
    if not exe and os.name == "nt":
        found = sorted(glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"))
        exe = found[-1] if found else None
    if exe:
        return [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python"]
    try:                                  # the bpy wheel (pip install bpy) works too
        import importlib.util
        if importlib.util.find_spec("bpy"):
            return [sys.executable, "-W", "ignore"]
    except Exception:
        pass
    return None


def run_blender(spec_path: Path, out_dir: Path, still: bool) -> None:
    base = blender_cmd() or die("Blender not found. Install Blender 4.2+ (winget install BlenderFoundation.Blender) "
                                "or set XACH_BLENDER to blender.exe")
    if base[0] == sys.executable:
        cmd = base + [str(SCENE_PY), str(spec_path), str(out_dir)] + (["--still"] if still else [])
    else:
        cmd = base + [str(SCENE_PY), "--", str(spec_path), str(out_dir)] + (["--still"] if still else [])
    env = {**os.environ, "XACH_ASSETS": str(ROOT / "assets")}
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0 or ("still.png" if still else "f_0001.png") not in os.listdir(out_dir):
        err = [l for l in (r.stderr + r.stdout).splitlines() if any(k in l for k in ("Error", "error", "Traceback", "File \""))]
        die(f"blender failed for {spec_path.parent.name}:\n" + "\n".join(err[-10:] or (r.stderr or r.stdout).splitlines()[-10:]))


def full_spec(pr: Project, scene: dict, frames: int, quality: str, engine: str) -> dict:
    (w, h), ee_s, cy_s = QUALITY[quality]
    return {**scene, "res": [w, h], "fps": FPS, "frames": frames, "engine": engine,
            "samples": scene.get("samples", ee_s if engine == "eevee" else cy_s),
            "font": str(FONT_DIR / "ArchivoBlack-Regular.ttf")}


# ------------------------------------------------------------------------------------------- commands


def preview(pr: Project, quality="draft", engine="eevee", only=None) -> list:
    """One still per shot, cheap, for the QA contact sheet before the full render."""
    stills = []
    for b, s in pr.shots():
        if only and s["id"] not in only:
            continue
        sc = scene_for(pr, s)
        d = pr.p("build", "preview", s["id"], "x").parent
        if sc is None:
            f = s.get("file")
            if f and Path(pr.dir, f).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                stills.append((s["id"], pr.dir / f))
            continue
        spec = full_spec(pr, sc, 30, quality, engine)
        key = digest(spec, SCENE_PY)
        old_key = (d / "key").read_text() if (d / "key").exists() else ""
        if not (d / "still.png").exists() or old_key != key:
            save_json(d / "spec.json", spec)
            run_blender(d / "spec.json", d, still=True)
            (d / "key").write_text(key)
        stills.append((s["id"], d / "still.png"))
    log(f"preview: {len(stills)} stills in build/preview")
    return stills


def render(pr: Project, timing: dict, quality="final", engine="eevee", only=None, force=False) -> dict:
    durs = shot_durations(pr, timing)
    made, kept, t0 = 0, 0, time.time()
    for b, s in pr.shots():
        if only and s["id"] not in only:
            continue
        out = pr.p("shots", f"{s['id']}.mp4")
        sc = scene_for(pr, s)
        if sc is None:
            if not s.get("file"):
                log(f"  {s['id']}: no scene/template/file - will show a black card")
            continue
        frames = math.ceil(durs[s["id"]]["dur"] * FPS) + 2
        spec = full_spec(pr, sc, frames, quality, engine)
        key = digest(spec, SCENE_PY)
        stamp = out.with_suffix(".key")
        if not force and out.exists() and stamp.exists() and stamp.read_text() == key:
            kept += 1
            continue
        d = pr.p("build", "frames", s["id"], "x").parent
        for old in d.glob("f_*.png"):
            old.unlink()
        save_json(d / "spec.json", spec)
        ts = time.time()
        run_blender(d / "spec.json", d, still=False)
        ffmpeg(["-framerate", FPS, "-i", d / "f_%04d.png", "-vf",
                f"scale={W}:{H}:flags=lanczos,format=yuv420p", *video_encoder(), out])
        stamp.write_text(key)
        shutil.rmtree(d, ignore_errors=True)
        made += 1
        log(f"  {s['id']}: {frames} frames in {time.time() - ts:.0f} s")
    log(f"render: {made} shots rendered, {kept} unchanged, {time.time() - t0:.0f} s ({quality}, {engine})")
    return durs
