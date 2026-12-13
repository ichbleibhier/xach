"""Burned-in captions as an ASS file: 1-3 words at a time, big white type with a black outline, *highlighted*
words in yellow, a small pop as each group lands, and the hook title at the top for the first seconds.

Censoring ("censor" in beats.json): "none" | "captions" (f**k on screen, voice untouched) | "bleep" (both).
"""
from __future__ import annotations

import re
from pathlib import Path

from .project import Project
from .util import FONT_NAME, H, W, log

SWEARS = {"fuck", "fucking", "fucked", "fucker", "motherfucker", "shit", "shitting", "shitty", "bullshit", "bitch",
          "bitches", "ass", "asshole", "dick", "dickhead", "piss", "pissed", "cock", "cunt", "bastard", "damn",
          "goddamn", "crap", "wtf", "tits", "prick", "twat", "wanker", "bollocks"}
MILD = {"damn", "crap", "piss", "pissed", "ass"}   # usually fine for ads; left alone unless censor_mild


def is_swear(word: str, mild: bool) -> bool:
    w = re.sub(r"[^a-z]", "", word.lower())
    return w in SWEARS and (mild or w not in MILD)


def mask(word: str) -> str:
    m = re.match(r"^(\W*)(\w)(\w*?)(\w?)(\W*)$", word)
    if not m:
        return word
    a, first, mid, last, z = m.groups()
    return f"{a}{first}{'*' * len(mid)}{last}{z}"


def _ts(t: float) -> str:
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def groups(words: list, max_words: int = 3, max_chars: int = 16) -> list:
    out, cur = [], []
    for w in words:
        cur.append(w)
        txt = " ".join(x["w"].strip("*") for x in cur)
        if len(cur) >= max_words or len(txt) >= max_chars or re.search(r"[,.!?;:]$", w["w"].strip("*")):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def make(pr: Project, timing: dict) -> Path:
    d = pr.data
    censor = d.get("censor", "none")
    mild = bool(d.get("censor_mild", False))
    cap = d.get("captions", {})
    size = int(cap.get("size", 96))
    yellow = cap.get("highlight", "&H006BD3FF")     # ASS colours are &HAABBGGRR -> #FFD36B
    y = int(cap.get("y", 0.66) * H)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT_NAME},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,{max(5, size // 14)},4,5,60,60,0,1
Style: Title,{FONT_NAME},{int(size * 1.05)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,{max(6, size // 12)},5,8,60,60,{int(H * 0.09)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    words = timing["words"]
    gs = groups(words, int(cap.get("words", 3)))
    for i, g in enumerate(gs):
        start = g[0]["start"]
        end = gs[i + 1][0]["start"] if i + 1 < len(gs) else g[-1]["end"] + 0.4
        end = min(end, g[-1]["end"] + 0.6)
        parts = []
        for w in g:
            txt = w["w"]
            hi = txt.startswith("*")
            txt = txt.strip("*")
            if censor in ("captions", "bleep") and is_swear(txt, mild):
                txt = mask(txt)
            txt = _esc(txt.upper() if cap.get("upper", True) else txt)
            parts.append(f"{{\\c{yellow}}}{txt}{{\\c&H00FFFFFF}}" if hi else txt)
        pop = "{\\fscx78\\fscy78\\t(0,90,\\fscx108\\fscy108)\\t(90,150,\\fscx100\\fscy100)}"
        ev.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{{\\pos({W // 2},{y})}}{pop}{' '.join(parts)}")
    title = d.get("title")
    if title:
        lines = [l.strip() for l in title.split("|") if l.strip()]
        body = "\\N".join(_esc(l.upper()) if j < len(lines) - 1 or len(lines) == 1 else f"{{\\c{yellow}}}{_esc(l.upper())}"
                          for j, l in enumerate(lines))
        t_end = float(d.get("title_seconds", min(3.0, timing["beats"][0]["end"] + 0.3)))
        anim = "{\\fad(120,200)\\fscx85\\fscy85\\t(0,140,\\fscx100\\fscy100)}"
        ev.append(f"Dialogue: 2,{_ts(0)},{_ts(t_end)},Title,,0,0,0,,{anim}{body}")
    out = pr.p("build", "captions.ass")
    out.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    log(f"captions: {len(gs)} groups, censor={censor}")
    return out


def bleeps(pr: Project, timing: dict) -> list:
    """(start, end) of words to bleep in the voice."""
    if pr.data.get("censor") != "bleep":
        return []
    mild = bool(pr.data.get("censor_mild", False))
    return [(w["start"], w["end"]) for w in timing["words"] if is_swear(w["w"].strip("*"), mild)]
