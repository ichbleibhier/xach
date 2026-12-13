"""Final cut with ffmpeg: one segment per shot (hard cuts, punch-in + shake on impact shots, camera motion on
stills), the sound mix (voice, bleeps, effects, music ducked under the voice, -14 LUFS) and burned captions."""
from __future__ import annotations

import os
from pathlib import Path

from .captions import bleeps
from .project import Project
from .util import FONT_DIR, FPS, H, W, digest, duration, ffmpeg, log, save_json, video_encoder

IMG = {".png", ".jpg", ".jpeg", ".webp"}
COVER = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1"
STILL_MOTION = {   # zoompan expressions for stills (z: zoom, x/y: top-left of the window)
    "push_in": ("1.0+0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
    "pull_out": ("1.10-0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
    "pan_left": ("1.12", "(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"),
    "pan_right": ("1.12", "(iw-iw/zoom)*on/{n}", "ih/2-(ih/zoom/2)"),
    "tilt_up": ("1.12", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*(1-on/{n})"),
    "tilt_down": ("1.12", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*on/{n}"),
    "static": ("1.03", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),
}


def segment(pr: Project, shot: dict, dur: float) -> Path:
    out = pr.p("build", "seg", f"{shot['id']}.mp4")
    src = pr.dir / "shots" / f"{shot['id']}.mp4"
    if not src.exists() and shot.get("file"):
        src = pr.dir / shot["file"]
    impact = bool(shot.get("impact"))
    key = digest(str(src), src if src.exists() else 0, round(dur, 3), impact, shot.get("motion"))
    stamp = out.with_suffix(".key")
    if out.exists() and stamp.exists() and stamp.read_text() == key:
        return out
    n = max(int(round(dur * FPS)), 1)
    fx = []
    if src.exists() and src.suffix.lower() in IMG:
        z, x, y = STILL_MOTION.get(shot.get("motion", "push_in"), STILL_MOTION["push_in"])
        inp = ["-loop", "1", "-framerate", FPS, "-t", f"{dur:.3f}", "-i", src]
        fx += [f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2}",
               f"zoompan=z='{z.format(n=n)}':x='{x.format(n=n)}':y='{y.format(n=n)}':d=1:s={W}x{H}:fps={FPS}"]
    elif src.exists():
        inp = ["-i", src]
        fx += [COVER, f"fps={FPS}", f"tpad=stop_mode=clone:stop_duration={dur:.3f}", f"trim=duration={dur:.3f}",
               "setpts=PTS-STARTPTS"]
    else:
        inp = ["-f", "lavfi", "-i", f"color=c=0x101018:s={W}x{H}:r={FPS}:d={dur:.3f}"]
    if impact:   # punch in 12% and settle, with a short decaying shake
        fx += [f"zoompan=z='1+0.12*max(0,1-in_time/0.3)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}",
               "crop=w=iw-48:h=ih-48:x='24+22*sin(t*57)*max(0,1-t/0.4)':y='24+22*cos(t*43)*max(0,1-t/0.4)'",
               f"scale={W}:{H}"]
    fx += ["format=yuv420p"]
    ffmpeg([*inp, "-vf", ",".join(fx), "-frames:v", n, "-r", FPS, "-an", *video_encoder(), out])
    stamp.write_text(key)
    return out


def mix(pr: Project, timing: dict, sfx: dict, total: float) -> Path:
    out = pr.p("build", "mix.wav")
    inputs, fc = ["-i", pr.dir / "audio" / "vo.wav"], []
    bl = bleeps(pr, timing)
    vo = "[0:a]aresample=48000,aformat=channel_layouts=stereo"
    if bl:
        cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in bl)
        vo += f",volume=0:enable='{cond}'"
        fc.append(f"sine=f=1000:r=48000:d={total:.3f},volume=0.18,volume=0:enable='not({cond})',"
                  f"aformat=channel_layouts=stereo[beep]")
    fc.append(vo + ",asplit=2[vo][key]")
    layers = ["[vo]"] + (["[beep]"] if bl else [])
    idx = 1
    for c in sfx.get("cues", []):
        if not Path(c["file"]).exists():
            continue
        inputs += ["-i", c["file"]]
        ms = int(c["t"] * 1000)
        fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={c['gain']}dB,adelay={ms}|{ms}[s{idx}]")
        layers.append(f"[s{idx}]")
        idx += 1
    music = sfx.get("music")
    if music and Path(music).exists():
        inputs += ["-stream_loop", "-1", "-i", music]
        mvol = float(pr.data.get("music_db", -17))
        drop = (f"volume='if(lt(t,{sfx['music_drop']:.3f}),0.25,1)':eval=frame," if sfx.get("music_drop") else "")
        fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},volume={mvol}dB,"
                  f"{drop}afade=t=out:st={max(total - 1.2, 0):.3f}:d=1.2[mus]")
        fc.append("[mus][key]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[duck]")
        layers.append("[duck]")
    else:
        fc.append("[key]anullsink")
    fc.append(f"{''.join(layers)}amix=inputs={len(layers)}:normalize=0:duration=longest,atrim=0:{total:.3f},"
              f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[out]")
    ffmpeg([*inputs, "-filter_complex", ";".join(fc), "-map", "[out]", "-ac", "2", out])
    return out


def _filter_path(p: Path, base: Path) -> str:
    try:
        s = os.path.relpath(p, base)
    except ValueError:                     # another drive on Windows
        s = str(p)
    return s.replace("\\", "/").replace(":", "\\:")


def make(pr: Project, timing: dict, durs: dict, sfx: dict, ass: Path, out_name: str = "final.mp4") -> Path:
    segs = [segment(pr, s, durs[s["id"]]["dur"]) for _, s in pr.shots()]
    lst = pr.p("build", "concat.txt")
    lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in segs), encoding="utf-8")
    video = pr.p("build", "video.mp4")
    ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", video])
    total = duration(video)
    audio = mix(pr, timing, sfx, total)
    out = pr.dir / out_name
    vf = (f"subtitles={_filter_path(ass, pr.dir)}:fontsdir={_filter_path(FONT_DIR, pr.dir)},"
          f"unsharp=5:5:0.35,format=yuv420p")
    ffmpeg(["-i", video, "-i", audio, "-vf", vf, *video_encoder(), "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart", out], cwd=pr.dir)
    save_json(pr.p("build", "cut.json"), {"shots": durs, "duration": total})
    log(f"final: {out.name} {total:.1f} s, {len(segs)} shots")
    return out
