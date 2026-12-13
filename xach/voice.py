"""Narration: one take per beat, then word timings for the captions.

Engines (beats.json "voice": {"engine": ...}):
  kokoro      local, free, CPU or GPU (default). Voices: am_michael, am_puck, am_adam, am_echo, am_fenrir, bm_george ...
  elevenlabs  paid API, ELEVENLABS_API_KEY + "voice_id". Use only when you want a premium/cloned voice.
  command     any local tool, e.g. a voice clone (Chatterbox, F5-TTS): "command": "python clone.py {text_file} {out}"
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import urllib.request
import wave
from pathlib import Path

import numpy as np

from .project import Project, plain, tokens
from .util import ROOT, die, digest, duration, ffmpeg, log, save_json, load_json

SR = 24000
GAP = 0.04          # silence between beats, seconds (short-form pacing: keep it tight)
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"


def models_dir() -> Path:
    d = Path(os.environ.get("XACH_MODELS", ROOT / "models"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_wav(path: Path, samples: np.ndarray, sr: int) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32767
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1)
        return data


_KOKORO = None


def _kokoro():
    global _KOKORO
    if _KOKORO is None:
        try:
            from kokoro_onnx import Kokoro
        except ImportError:
            die("kokoro-onnx missing: pip install kokoro-onnx")
        d = models_dir()
        for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
            if not (d / name).exists():
                log(f"downloading {name} (one time) ...")
                urllib.request.urlretrieve(KOKORO_URL + name, d / name)
        _KOKORO = Kokoro(str(d / "kokoro-v1.0.onnx"), str(d / "voices-v1.0.bin"))
    return _KOKORO


def _voice_arg(k, name: str):
    """'am_michael' or a blend 'am_michael:0.7,am_puck:0.3'."""
    if "," not in name and ":" not in name:
        return name
    mix = None
    for part in name.split(","):
        v, _, w = part.partition(":")
        vec = k.get_voice_style(v.strip()) * float(w or 1)
        mix = vec if mix is None else mix + vec
    return mix


def tts_kokoro(text: str, out: Path, cfg: dict) -> None:
    k = _kokoro()
    samples, sr = k.create(text, voice=_voice_arg(k, cfg["voice"]), speed=float(cfg.get("speed", 1.1)),
                           lang=cfg.get("lang", "en-us"))
    _write_wav(out, samples, sr)


def tts_elevenlabs(text: str, out: Path, cfg: dict) -> None:
    key = os.environ.get("ELEVENLABS_API_KEY") or die("set ELEVENLABS_API_KEY for the elevenlabs engine")
    vid = cfg.get("voice_id") or die("voice.voice_id is required for elevenlabs")
    body = json.dumps({"text": text, "model_id": cfg.get("model_id", "eleven_flash_v2_5"),
                       "voice_settings": {"stability": 0.4, "similarity_boost": 0.8, "speed": cfg.get("speed", 1.1)}})
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}", data=body.encode(),
                                 headers={"xi-api-key": key, "Content-Type": "application/json"})
    mp3 = out.with_suffix(".mp3")
    with urllib.request.urlopen(req, timeout=120) as r:
        mp3.write_bytes(r.read())
    ffmpeg(["-i", mp3, "-ac", "1", "-ar", SR, out])
    mp3.unlink()


def tts_command(text: str, out: Path, cfg: dict) -> None:
    tmpl = cfg.get("command") or die("voice.command is required for the command engine")
    tf = out.with_suffix(".txt")
    tf.write_text(text, encoding="utf-8")
    cmd = tmpl.format(text_file=str(tf), out=str(out), text=text)
    r = subprocess.run(cmd if os.name == "nt" else shlex.split(cmd), shell=os.name == "nt",
                       capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        die(f"voice command failed: {r.stderr.strip()[-400:]}")
    tf.unlink(missing_ok=True)


ENGINES = {"kokoro": tts_kokoro, "elevenlabs": tts_elevenlabs, "command": tts_command}


# cues the narrator performs: spoken by the same voice unless assets/sfx/<cue>/ holds your own clips
VOICE_CUES = {"moans": "Mmmmmh... ahhhh.", "moan": "Mmmmmh... ahhhh.", "laughs": "Hahahaha.", "screams": "Aaaaaaah!",
              "sighs": "Haaaahh.", "gasps": "Huhhh!", "burps": "Brrrrraaap."}


def speakable(text: str) -> str:
    t = text.replace("%", " percent").replace("&", " and ")
    return re.sub(r"\s+", " ", t).strip()


def segments(text: str) -> list:
    """A beat split at voice cues: [{"text": ..., "toks": [...]}, {"cue": "moans"}, ...]; other cues ride along."""
    out, cur = [], []
    for t in tokens(text):
        if "cue" in t and (t["cue"] in VOICE_CUES or _cue_files(t["cue"])):
            if cur:
                out.append({"toks": cur})
            out.append({"cue": t["cue"]})
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append({"toks": cur})
    return out


def _cue_files(cue: str) -> list:
    d = ROOT / "assets" / "sfx" / cue
    return sorted(p for p in d.glob("*") if p.suffix.lower() in (".wav", ".mp3", ".ogg", ".flac")) if d.is_dir() else []


def _trimmed(src_fn, out: Path, key: str, force: bool) -> np.ndarray:
    stamp = out.with_suffix(".key")
    if force or not out.exists() or not stamp.exists() or stamp.read_text() != key:
        raw = out.with_name(out.stem + "_raw.wav")
        src_fn(raw)
        ffmpeg(["-i", raw, "-ac", "1", "-ar", SR, "-af",
                "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                "silenceremove=start_periods=1:start_threshold=-45dB,areverse", out])
        raw.unlink(missing_ok=True)
        stamp.write_text(key)
    return _read_wav(out)


def make(pr: Project, force: bool = False) -> dict:
    cfg = pr.voice
    fn = ENGINES.get(cfg["engine"]) or die(f"unknown voice engine {cfg['engine']}")
    pieces, beats_t, words_out, t = [], [], [], 0.0
    cue_n = 0
    for b in pr.beats:
        b0 = t
        for si, seg in enumerate(segments(b["text"])):
            out = pr.p("audio", "seg", f"{b['id']}_{si}.wav")
            if "cue" in seg:
                files = _cue_files(seg["cue"])
                if files:
                    f = files[cue_n % len(files)]
                    a = _trimmed(lambda raw, f=f: ffmpeg(["-i", f, raw]), out, digest(str(f), f), force)
                else:
                    line = VOICE_CUES[seg["cue"]]
                    c2 = {**cfg, "speed": max(0.7, float(cfg.get("speed", 1.2)) * 0.75)}
                    a = _trimmed(lambda raw: fn(line, raw, c2), out, digest(c2, line), force)
                cue_n += 1
                words_out.append({"cue": seg["cue"], "beat": b["id"], "start": round(t, 3), "end": round(t + len(a) / SR, 3)})
            else:
                text = speakable(" ".join(x["say"] for x in seg["toks"] if "say" in x))
                a = _trimmed(lambda raw: fn(text, raw, cfg), out, digest(cfg, text), force)
                _spread(seg["toks"], b["id"], t, t + len(a) / SR, words_out)
            pieces.append(a)
            t += len(a) / SR
        beats_t.append({"id": b["id"], "start": round(b0, 3), "end": round(t, 3)})
        pieces.append(np.zeros(int(GAP * SR), np.float32))
        t += GAP
    vo = pr.p("audio", "vo.wav")
    _write_wav(vo, np.concatenate(pieces) if pieces else np.zeros(1, np.float32), SR)
    _refine_with_whisper(vo, words_out)
    timing = {"duration": round(t, 3), "beats": beats_t, "words": words_out}
    save_json(pr.p("build", "timing.json"), timing)
    log(f"voice: {len(pr.beats)} beats, {t:.1f} s, engine {cfg['engine']}/{cfg.get('voice', cfg.get('voice_id', ''))}")
    if t > 62:
        log(f"warning: {t:.0f} s is long for a short; trim the script (aim 30-50 s)")
    return timing


def _spread(toks: list, beat: str, t0: float, t1: float, out: list) -> None:
    """Spread a segment's words over its audio by length; non-voice cues ([music]) land where they sit."""
    said = [x for x in toks if "say" in x]
    weights = [max(len(re.sub(r"\W", "", x["say"])), 2) + (3 if re.search(r"[,.!?;:]$", x["say"]) else 0) for x in said]
    tot = sum(weights) or 1
    tt, wi = t0, 0
    for x in toks:
        if "cue" in x:
            out.append({"cue": x["cue"], "beat": beat, "start": round(tt, 3)})
            continue
        d = (t1 - t0) * weights[wi] / tot
        wi += 1
        out.append({"w": x["cap"], "say": x["say"], "hi": x["hi"], "beat": beat, "start": round(tt, 3), "end": round(tt + d, 3)})
        tt += d


def _refine_with_whisper(vo: Path, words_out: list) -> None:
    exact = _whisper_words(vo)
    said = [w for w in words_out if "say" in w]
    if exact and len(exact) == len(said):
        for w, (s, e) in zip(said, exact):
            w["start"], w["end"] = round(s, 3), round(e, 3)


def _whisper_words(vo: Path):
    if os.environ.get("XACH_WHISPER", "auto") == "off":
        return None
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    try:
        dev = "cuda" if os.environ.get("XACH_WHISPER_DEVICE", "auto") != "cpu" else "cpu"
        try:
            m = WhisperModel(os.environ.get("XACH_WHISPER_MODEL", "base.en"), device=dev,
                             compute_type="float16" if dev == "cuda" else "int8")
        except Exception:
            m = WhisperModel(os.environ.get("XACH_WHISPER_MODEL", "base.en"), device="cpu", compute_type="int8")
        segs, _ = m.transcribe(str(vo), word_timestamps=True, vad_filter=False)
        return [(w.start, w.end) for s in segs for w in (s.words or [])]
    except Exception as ex:   # never block a render on the optional aligner
        log(f"whisper alignment skipped: {ex}")
        return None
