"""A project is one video: projects/<slug>/beats.json plus everything rendered from it."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .util import ROOT, die, load_json

TEMPLATES = ROOT / "templates"

MOTIONS = {"push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down", "static", "orbit"}
DEFAULT_VOICE = {"engine": "kokoro", "voice": "am_michael", "speed": 1.12}


@dataclass
class Project:
    dir: Path
    data: dict

    @property
    def slug(self) -> str:
        return self.data["slug"]

    def p(self, *parts) -> Path:
        out = self.dir.joinpath(*parts)
        out.parent.mkdir(parents=True, exist_ok=True)
        return out

    @property
    def beats(self) -> list:
        return self.data["beats"]

    def shots(self):
        for b in self.beats:
            for s in b["shots"]:
                yield b, s

    @property
    def voice(self) -> dict:
        return {**DEFAULT_VOICE, **self.data.get("voice", {})}


def plain(text: str) -> str:
    """Narration without caption markup (*highlight*)."""
    return re.sub(r"\*([^*]+)\*", r"\1", text).strip()


def load(path: str | Path) -> Project:
    path = Path(path)
    d = path if path.is_dir() else path.parent
    f = d / "beats.json"
    if not f.exists():
        die(f"no beats.json in {d}")
    data = load_json(f)
    errs = validate(data)
    if errs:
        die("beats.json:\n  " + "\n  ".join(errs))
    return Project(d, data)


def validate(data: dict) -> list:
    e = []
    for k in ("slug", "beats"):
        if k not in data:
            e.append(f"missing '{k}'")
    if e:
        return e
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", data["slug"]):
        e.append("slug: lowercase letters, digits and dashes only")
    chars = data.get("characters", {})
    seen = set()
    total_words = 0
    for i, b in enumerate(data["beats"]):
        bid = b.get("id") or f"#{i}"
        if not b.get("text"):
            e.append(f"beat {bid}: empty text")
        total_words += len(plain(b.get("text", "")).split())
        if not b.get("shots"):
            e.append(f"beat {bid}: needs at least one shot")
        for s in b.get("shots", []):
            sid = s.get("id")
            if not sid or sid in seen:
                e.append(f"beat {bid}: shot id missing or duplicated ({sid})")
            seen.add(sid)
            if not (s.get("template") or s.get("scene") or s.get("file")):
                e.append(f"shot {sid}: needs 'template' (+'with'), 'scene' or 'file'")
            if s.get("template") and not (TEMPLATES / f"{s['template']}.json").exists():
                e.append(f"shot {sid}: no template '{s['template']}' (python -m xach templates)")
            if s.get("motion", "push_in") not in MOTIONS:
                e.append(f"shot {sid}: motion must be one of {sorted(MOTIONS)}")
            for o in (s.get("scene") or {}).get("objects", []):
                if isinstance(o, dict) and o.get("use") and o["use"] not in chars:
                    e.append(f"shot {sid}: object uses '{o['use']}', which is not in 'characters'")
        for x in b.get("sfx", []):
            if "want" not in x and "sound" not in x:
                e.append(f"beat {bid}: sfx entry needs 'want' (words) or 'sound' (earshot id)")
    if total_words > 230:
        e.append(f"script is {total_words} words: keep it under ~170 (about 60 s at short-form pace)")
    return e
