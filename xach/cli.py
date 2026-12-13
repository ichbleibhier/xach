"""xach: absurd 3D explainer shorts, rendered on your own PC.

    python -m xach doctor                      what is installed (GPU, Blender, ffmpeg, earshot, kokoro)
    python -m xach new <slug>                  start projects/<slug>/beats.json from the example
    python -m xach check   projects/<slug>     validate beats.json (free; run before anything else)
    python -m xach templates                   list scene templates and their params
    python -m xach polyhaven search "rusty metal" [--type textures|hdris|models]   free CC0 textures/HDRIs/models
    python -m xach character characters/kevin.json   build a realistic human once (Blender + MPFB)
    python -m xach preview projects/<slug>     voice + one still per shot + contact sheet (cheap look before render)
    python -m xach render  projects/<slug>     everything: voice, shots, sfx, captions, final.mp4, qa sheet
        --quality test|draft|final   --engine eevee|cycles   --only b1a,b2b   --force
    python -m xach voice|shots|sound|captions|cut projects/<slug>   one step at a time

Every step caches: changing one shot re-renders only that shot. Output is one line per step, made for agents.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import assemble, captions, project, qa, sfx, visuals, voice
from .util import ROOT, die, load_json, log, save_json


def _timing(pr):
    f = pr.dir / "build" / "timing.json"
    return load_json(f) if f.exists() else voice.make(pr)


def cmd_doctor(a):
    ok = lambda b: "ok " if b else "-- "
    gpu = "none"
    if shutil.which("nvidia-smi"):
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                           capture_output=True, text=True)
        gpu = r.stdout.strip() or "nvidia-smi found, no GPU listed"
    bl = visuals.blender_cmd()
    try:
        import kokoro_onnx  # noqa
        kok = True
    except ImportError:
        kok = False
    models = voice.models_dir()
    try:
        es = bool(sfx.earshot_cmd())
    except SystemExit:
        es = False
    try:
        import faster_whisper  # noqa
        fw = True
    except ImportError:
        fw = False
    from .util import ffmpeg_bin, video_encoder
    lines = [
        f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
        f"{ok(gpu != 'none')}GPU: {gpu}",
        f"{ok(bool(bl))}Blender: {' '.join(bl[:1]) if bl else 'not found (winget install BlenderFoundation.Blender, or XACH_BLENDER)'}",
        f"{ok(True)}ffmpeg: {ffmpeg_bin()}  encoder: {video_encoder()[1]}",
        f"{ok(es)}earshot (sfx/music)",
        f"{ok(kok)}kokoro-onnx (voice); models {'present' if (models / 'kokoro-v1.0.onnx').exists() else 'download on first use'}",
        f"{ok(fw)}faster-whisper (exact caption timing; optional)",
    ]
    if "GB" in gpu or "MiB" in gpu:
        mib = int("".join(c for c in gpu.split(",")[-1] if c.isdigit()) or 0)
        tip = ("EEVEE final at 1080x1920 is fine" if mib >= 7000 else "use --quality draft or engine eevee, keep swarms small")
        lines.append(f"   VRAM {mib // 1024} GB: {tip}")
    print("\n".join(lines))


def cmd_new(a):
    d = ROOT / "projects" / a.slug
    if (d / "beats.json").exists():
        die(f"{d} already exists")
    ex = load_json(ROOT / "examples" / "swallow-gum" / "beats.json")
    ex["slug"] = a.slug
    save_json(d / "beats.json", ex)
    log(f"new: {d / 'beats.json'} (from the example - replace its beats)")


def cmd_check(a):
    pr = project.load(a.project)
    for b, s in pr.shots():
        visuals.scene_for(pr, s)          # template params resolve
    n = sum(len(b["shots"]) for b in pr.beats)
    words = sum(len(project.plain(b["text"]).split()) for b in pr.beats)
    log(f"check: ok - {len(pr.beats)} beats, {n} shots, {words} words (~{words / 2.9:.0f} s)")


def cmd_templates(a):
    print(visuals.describe_templates())


def cmd_voice(a):
    voice.make(project.load(a.project), force=a.force)


def cmd_preview(a):
    pr = project.load(a.project)
    voice.make(pr)
    stills = visuals.preview(pr, quality=a.quality if a.quality != "final" else "draft", engine=a.engine, only=a.only)
    img = qa.sheet(pr, [(sid, p, 0) for sid, p in stills], pr.p("build", "qa", "preview_sheet.jpg"))
    log(f"preview sheet: {img.relative_to(pr.dir)}")


def cmd_shots(a):
    pr = project.load(a.project)
    visuals.render(pr, _timing(pr), a.quality, a.engine, a.only, a.force)


def cmd_sound(a):
    pr = project.load(a.project)
    t = _timing(pr)
    sfx.make(pr, t, visuals.shot_durations(pr, t))


def cmd_captions(a):
    pr = project.load(a.project)
    captions.make(pr, _timing(pr))


def cmd_cut(a):
    pr = project.load(a.project)
    t = _timing(pr)
    durs = visuals.shot_durations(pr, t)
    s = load_json(pr.dir / "build" / "sfx.json") if (pr.dir / "build" / "sfx.json").exists() else sfx.make(pr, t, durs)
    final = assemble.make(pr, t, durs, s, captions.make(pr, t), a.out)
    qa.check_final(pr, final, durs)


def cmd_render(a):
    pr = project.load(a.project)
    t = voice.make(pr, force=a.force)
    durs = visuals.render(pr, t, a.quality, a.engine, a.only, a.force)
    s = sfx.make(pr, t, durs)
    ass = captions.make(pr, t)
    final = assemble.make(pr, t, durs, s, ass, a.out)
    qa.check_final(pr, final, durs)


def cmd_polyhaven(a):
    from . import polyhaven
    if a.action == "search":
        for aid, name, kind in polyhaven.search(" ".join(a.words), a.type):
            print(f"{aid}  ({kind}) {name}")
    else:
        for aid in a.words:
            polyhaven.get(aid, a.res)


def cmd_character(a):
    """Build a realistic human once with MPFB inside Blender -> assets/characters/<name>.blend"""
    spec = Path(a.spec)
    name = load_json(spec)["name"]
    base = visuals.blender_cmd() or die("Blender not found")
    script = Path(__file__).with_name("blender_character.py")
    out = ROOT / "assets" / "characters" / f"{name}.blend"
    if base[0] == sys.executable:
        die("character needs the real Blender app with the MPFB extension (not the bpy wheel)")
    cmd = [base[0], "-b", "--python-exit-code", "1", "--python", str(script), "--", str(spec), str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not out.exists():
        tail = [l for l in (r.stderr + r.stdout).splitlines() if l.strip()][-12:]
        die("character build failed:\n" + "\n".join(tail))
    skipped = [l for l in r.stdout.splitlines() if l.startswith("skip ")]
    for l in skipped:
        log("  " + l)
    log(f"character: {out.relative_to(ROOT)}  (use: {{\"shape\": \"character\", \"character\": \"{name}\"}})")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xach", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    p = sub.add_parser("new"); p.add_argument("slug"); p.set_defaults(fn=cmd_new)
    sub.add_parser("templates").set_defaults(fn=cmd_templates)
    p = sub.add_parser("polyhaven"); p.add_argument("action", choices=["search", "get"]); p.add_argument("words", nargs="+")
    p.add_argument("--type", choices=["textures", "hdris", "models"]); p.add_argument("--res", default="2k")
    p.set_defaults(fn=cmd_polyhaven)
    p = sub.add_parser("character"); p.add_argument("spec"); p.set_defaults(fn=cmd_character)
    for name, fn in (("check", cmd_check), ("voice", cmd_voice), ("preview", cmd_preview), ("shots", cmd_shots),
                     ("sound", cmd_sound), ("captions", cmd_captions), ("cut", cmd_cut), ("render", cmd_render)):
        p = sub.add_parser(name)
        p.add_argument("project")
        p.add_argument("--quality", default=os.environ.get("XACH_QUALITY", "final"), choices=list(visuals.QUALITY))
        p.add_argument("--engine", default=os.environ.get("XACH_ENGINE", "eevee"), choices=["eevee", "cycles"])
        p.add_argument("--only", type=lambda s: [x.strip() for x in s.split(",") if x.strip()])
        p.add_argument("--force", action="store_true")
        p.add_argument("--out", default="final.mp4")
        p.set_defaults(fn=fn)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
