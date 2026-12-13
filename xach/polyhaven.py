"""Poly Haven (CC0, no credit needed): realistic textures, HDRI lighting and models, downloaded once into
assets/polyhaven/<id>/ and reused. Uses the public API (api.polyhaven.com); runs on your PC.

    python -m xach polyhaven search "brick wall" [--type textures|hdris|models]   -> ids to use
    python -m xach polyhaven get <id> [--res 2k]                                 -> download now (else on first use)

In a scene:  {"material": "ph:rusty_metal_02"}   a texture set as the object's material (needs UVs: primitives have them)
             "env": {"hdri": "studio_small_09"}    real studio lighting + reflections (background stays the gradient)
             {"shape": "model", "file": "ph:<model id>"}
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from .util import ASSETS, die, log

API = "https://api.polyhaven.com"
UA = {"User-Agent": "xach-video-pipeline"}
TEX_MAPS = {"Diffuse": "diff", "Rough": "rough", "nor_gl": "nor", "Displacement": "disp", "Metal": "metal"}


def _get(url: str):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _fetch(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(_get(url))
    tmp.replace(dest)


def search(words: str, kind: str | None = None, limit: int = 15) -> list:
    q = f"{API}/assets" + (f"?t={kind}" if kind else "")
    data = json.loads(_get(q))
    terms = [w.lower() for w in words.split()]
    hits = []
    for aid, a in data.items():
        hay = " ".join([aid, a.get("name", "")] + a.get("tags", []) + a.get("categories", [])).lower()
        score = sum(t in hay for t in terms)
        if score == len(terms):
            hits.append((a.get("download_count", 0), aid, a.get("name", ""), {0: "hdri", 1: "texture", 2: "model"}.get(a.get("type"))))
    hits.sort(reverse=True)
    return [(aid, name, t) for _, aid, name, t in hits[:limit]]


def get(aid: str, res: str = "2k") -> dict:
    """Download one asset; returns {"kind": ..., files...}. Cached in assets/polyhaven/<id>/."""
    d = ASSETS / "polyhaven" / aid
    meta = d / "files.json"
    if meta.exists():
        return json.loads(meta.read_text())
    try:
        files = json.loads(_get(f"{API}/files/{urllib.parse.quote(aid)}"))
    except Exception as ex:
        die(f"poly haven: cannot fetch '{aid}' ({ex}). Find ids with: python -m xach polyhaven search <words>")
    out = {"id": aid}
    if "hdri" in files:
        r = files["hdri"].get(res) or files["hdri"].get("1k")
        dest = d / f"{aid}_{res}.hdr"
        _fetch(r["hdr"]["url"], dest)
        out.update(kind="hdri", hdr=str(dest))
    elif "gltf" in files:
        r = files["gltf"].get(res) or files["gltf"].get("1k")
        g = r["gltf"]
        dest = d / Path(urllib.parse.urlparse(g["url"]).path).name
        _fetch(g["url"], dest)
        for rel, inc in g.get("include", {}).items():
            _fetch(inc["url"], d / rel)
        out.update(kind="model", file=str(dest))
    else:
        out["kind"] = "texture"
        for key, short in TEX_MAPS.items():
            if key in files:
                r = files[key].get(res) or files[key].get("1k")
                fmt = "jpg" if "jpg" in r else next(iter(r))
                dest = d / f"{aid}_{short}_{res}.{fmt}"
                _fetch(r[fmt]["url"], dest)
                out[short] = str(dest)
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps(out, indent=1))
    log(f"polyhaven: {aid} ({out['kind']}) -> {d.relative_to(ASSETS.parent)}")
    return out


def resolve_scene(scene: dict, res: str = "2k") -> dict:
    """Swap ph: references for local file paths before the scene goes to Blender (Blender itself stays offline)."""
    env = scene.get("env", {})
    if env.get("hdri") and not os.path.exists(str(env["hdri"])):
        env["hdri"] = get(env["hdri"], res)["hdr"]

    def walk(objs):
        for o in objs:
            m = o.get("material")
            if isinstance(m, str) and m.startswith("ph:"):
                o["material"] = "texture"
                o["maps"] = get(m[3:], res)
            f = o.get("file")
            if isinstance(f, str) and f.startswith("ph:"):
                o["file"] = get(f[3:], res)["file"]
            if isinstance(o.get("item"), dict):
                walk([o["item"]])
    walk(scene.get("objects", []))
    return scene
