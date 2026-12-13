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

from .project import Project, plain
from .util import ROOT, die, digest, duration, ffmpeg, log, save_json, load_json

SR = 24000
GAP = 0.10          # silence between beats, seconds (short-form pacing: keep it tight)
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


def speakable(text: str) -> str:
    t = plain(text)
    t = t.replace("%", " percent").replace("&", " and ")
    return re.sub(r"\s+", " ", t)


def make(pr: Project, force: bool = False) -> dict:
    cfg = pr.voice
    fn = ENGINES.get(cfg["engine"]) or die(f"unknown voice engine {cfg['engine']}")
    pieces, beats_t, t, made = [], [], 0.0, 0
    for b in pr.beats:
        out = pr.p("audio", f"vo_{b['id']}.wav")
        key = digest(cfg, speakable(b["text"]))
        stamp = out.with_suffix(".key")
        if force or not out.exists() or not stamp.exists() or stamp.read_text() != key:
            raw = out.with_name(out.stem + "_raw.wav")
            fn(speakable(b["text"]), raw, cfg)
            ffmpeg(["-i", raw, "-ac", "1", "-ar", SR, "-af",
                    "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                    "silenceremove=start_periods=1:start_threshold=-45dB,areverse", out])
            raw.unlink(missing_ok=True)
            stamp.write_text(key)
            made += 1
        a = _read_wav(out)
        d = len(a) / SR
        beats_t.append({"id": b["id"], "start": round(t, 3), "end": round(t + d, 3)})
        pieces += [a, np.zeros(int(GAP * SR), np.float32)]
        t += d + GAP
    vo = pr.p("audio", "vo.wav")
    _write_wav(vo, np.concatenate(pieces) if pieces else np.zeros(1, np.float32), SR)
    timing = {"duration": round(t, 3), "beats": beats_t, "words": words(pr, vo, beats_t)}
    save_json(pr.p("build", "timing.json"), timing)
    log(f"voice: {len(pr.beats)} beats ({made} new), {t:.1f} s, engine {cfg['engine']}/{cfg.get('voice', cfg.get('voice_id', ''))}")
    if t > 62:
        log(f"warning: {t:.0f} s is long for a short; trim the script (aim 35-55 s)")
    return timing


def words(pr: Project, vo: Path, beats_t: list) -> list:
    """Word timings. faster-whisper (exact) when installed, else spread over each beat by length (close enough
    for 1-3 word caption groups)."""
    tokens = []           # (word as written with markup, beat id)
    for b in pr.beats:
        for w in re.findall(r"\*[^*]+\*|\S+", b["text"]):
            if w.startswith("*"):
                inner = w.strip("*").split()
                tokens += [("*" + x + "*", b["id"]) for x in inner]
            else:
                tokens.append((w, b["id"]))
    exact = _whisper_words(vo)
    out = []
    if exact and abs(len(exact) - len(tokens)) <= max(2, len(tokens) // 20):
        # align by index; whisper's own spelling is dropped, the script's spelling and markup are kept
        for i, (w, bid) in enumerate(tokens):
            s, e = exact[min(i, len(exact) - 1)]
            out.append({"w": w, "beat": bid, "start": round(s, 3), "end": round(e, 3)})
        return out
    bt = {b["id"]: b for b in beats_t}
    for b in pr.beats:
        ws = [w for w, bid in tokens if bid == b["id"]]
        weights = [max(len(re.sub(r"\W", "", w)), 2) + (3 if re.search(r"[,.!?;:]$", w) else 0) for w in ws]
        span = bt[b["id"]]["end"] - bt[b["id"]]["start"]
        t = bt[b["id"]]["start"]
        tot = sum(weights) or 1
        for w, k in zip(ws, weights):
            d = span * k / tot
            out.append({"w": w, "beat": b["id"], "start": round(t, 3), "end": round(t + d, 3)})
            t += d
    return out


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
