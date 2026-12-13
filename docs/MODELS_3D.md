# Better humans and 3D models (free, local first)

The built-in `mannequin` and primitives cost nothing and render in seconds. When a video needs a better character
or a specific object, make it ONCE, save it under `assets/models/`, and reuse it with `"shape": "model"` forever:
zero tokens per video after that.

| need | best free route | notes |
|---|---|---|
| A good-looking stylized human | **MPFB 2** (MakeHuman for Blender, extensions.blender.org/add-ons/mpfb): sliders for body, age, face; one-click rig; then apply our `clay`/`skin` look | Output is CC0. Save as `assets/models/characters/<name>.blend`. |
| Ready-made rigged cartoon people + animations | **Quaternius** (quaternius.com, CC0) "Ultimate Animated Character Pack", "Universal Animation Library" | `.glb` with walk/run/idle/death clips: `"action": "Run"`. |
| Any motion (dance, fall, flex) | **Mixamo** (free Adobe login) -> FBX -> retarget with the vendored `blender-animation` skill | Needs a rigged character (MPFB or Quaternius). |
| Real objects, food, props, HDRIs | **Poly Haven** (CC0), **Poly Pizza** (CC0/CC-BY low-poly), **Sketchfab** (filter "Downloadable" + CC licence; credit CC-BY in the description) | Anatomy (stomach, heart, skeleton) is on Sketchfab. |
| A specific thing nobody made | **Hunyuan3D-2** (github.com/Tencent-Hunyuan/Hunyuan3D-2) image -> 3D on your RTX 3060: `mini` shape model fits 6 GB; texture with `--low_vram_mode` | Make a picture of the thing first, then mesh it. Laptop 5060 (8 GB): shape only. |
| Doing it by chatting with Claude in a live Blender | **mcp-for-blender** (github.com/ahujasid/mcp-for-blender, 38k stars): search/import Poly Haven, Sketchfab, Poly Pizza from chat | Token-heavy: use it for one-off asset prep, never inside the per-video loop. |

## Asset rules

- Put files under `assets/models/<kind>/<name>.<ext>`; reference them as `"file": "models/kind/name.glb"`.
- One character = one file, stored with the clips it needs. Register it in a video's `characters` block:
  `"kevin": {"shape": "model", "file": "models/characters/kevin.glb", "action": "Idle", "size": 1.8}`.
- Keep licences in `assets/models/CREDITS.md` (name, source URL, licence). CC-BY needs credit in the description.
- Big binaries stay out of git if you prefer: `assets/models/` can be ignored and synced another way.

## Which Claude does it (cost)

Asset prep is occasional: run it in a normal session on **Sonnet**, with the vendored skills
(`blender-core`, `blender-character-rigging`, `blender-animation`, `blender-lighting-lookdev`). Escalate to the
`fixer` agent (Opus) only if a rig or import is still broken after one cheap attempt.
