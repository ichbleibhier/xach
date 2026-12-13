"""Make a realistic-ish human ONCE with MPFB (MakeHuman for Blender) and save it as assets/characters/<name>.blend.
Scenes then load it with {"shape": "character", "name": "<name>"} at no further cost.

    blender -b --python xach/blender_character.py -- characters/kevin.json
    python -m xach character characters/kevin.json        (same thing, finds Blender for you)

Needs, inside Blender: the MPFB extension (Edit > Preferences > Get Extensions > "MPFB") and the free
"makehuman_system_assets" pack (MPFB sidebar > Apply assets > Load pack) for skins, hair, eyebrows and clothes.

Spec (all optional except name):
{"name": "kevin", "gender": 0.0 (0 female .. 1 male), "age": 0.5 (0 baby, 0.1875 teen ~13, 0.5 = 25, 1 = 90),
 "weight": 0.5, "muscle": 0.5, "height": 0.5, "proportions": 0.5,
 "african": 0.33, "asian": 0.33, "caucasian": 0.33,
 "skin": "young_caucasian_male", "hair": "short02", "eyebrows": "eyebrow001", "clothes": ["male_casualsuit01"],
 "rig": "mixamo", "targets": {"nose/nose-volume-incr": 0.6}, "subdiv": 1}
"""
import importlib
import json
import os
import sys

import bpy


def dyn(pkg, key):
    for name in list(sys.modules):
        if name.endswith(pkg):
            mod = importlib.import_module(name)
            if hasattr(mod, key):
                return getattr(mod, key)
    raise ImportError(f"MPFB is not enabled in this Blender ({pkg}). Install the MPFB extension first.")


def ensure_mpfb():
    try:
        dyn("mpfb.services.humanservice", "HumanService")
        return
    except ImportError:
        pass
    import addon_utils
    for mod in addon_utils.modules():
        if mod.__name__.endswith("mpfb"):
            addon_utils.enable(mod.__name__, default_set=True)
    dyn("mpfb.services.humanservice", "HumanService")


def asset(AssetService, name, subdir, ext):
    if not name:
        return None
    fname = name if name.endswith(ext) else name + ext
    p = AssetService.find_asset_absolute_path(fname, asset_subdir=subdir)
    if p is None:
        print(f"skip {subdir}/{fname}: not found (install makehuman_system_assets)")
    return p


def build(spec):
    ensure_mpfb()
    HumanService = dyn("mpfb.services.humanservice", "HumanService")
    TargetService = dyn("mpfb.services.targetservice", "TargetService")
    AssetService = dyn("mpfb.services.assetservice", "AssetService")
    LocationService = dyn("mpfb.services.locationservice", "LocationService")
    Props = dyn("mpfb.entities.objectproperties", "HumanObjectProperties")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    ensure_mpfb()
    body = HumanService.create_human()
    body.name = spec["name"] + "_body"
    for key in ("gender", "age", "weight", "muscle", "height", "proportions", "african", "asian", "caucasian"):
        if key in spec:
            Props.set_value(key, float(spec[key]), entity_reference=body)
    TargetService.reapply_macro_details(body)
    troot = LocationService.get_mpfb_data("targets")
    for t, w in spec.get("targets", {}).items():
        TargetService.load_target(body, os.path.join(troot, *t.split("/")) + ".target.gz", weight=float(w))

    sub = int(spec.get("subdiv", 1))
    skin = asset(AssetService, spec.get("skin", "young_caucasian_male" if spec.get("gender", 1) > 0.5 else
                                         "young_caucasian_female"), "skins", ".mhmat")
    if skin:
        HumanService.set_character_skin(skin, body, skin_type=spec.get("skin_type", "ENHANCED_SSS"))
    if spec.get("rig", "mixamo"):
        HumanService.add_builtin_rig(body, spec.get("rig", "mixamo"))
    parts = [("eyes", spec.get("eyes", "high-poly"), "Eyes"), ("eyebrows", spec.get("eyebrows", "eyebrow001"), "Eyebrows"),
             ("eyelashes", spec.get("eyelashes", "eyelashes01"), "Eyelashes"), ("teeth", "teeth_base", "Teeth"),
             ("tongue", "tongue01", "Tongue"), ("hair", spec.get("hair"), "Hair")]
    parts += [("clothes", c, "Clothes") for c in spec.get("clothes", [])]
    for subdir, name, kind in parts:
        p = asset(AssetService, name, subdir, ".mhclo")
        if p:
            HumanService.add_mhclo_asset(p, body, asset_type=kind, subdiv_levels=sub)

    # one collection named after the character: scenes append it whole
    coll = bpy.data.collections.new(spec["name"])
    bpy.context.scene.collection.children.link(coll)
    for ob in list(bpy.context.scene.objects):
        for c in list(ob.users_collection):
            c.objects.unlink(ob)
        coll.objects.link(ob)
    root = next((o for o in coll.objects if o.type == "ARMATURE"), body)
    root["xach_character"] = spec["name"]
    return coll


def main(argv):
    spec_path = argv[0]
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    out = argv[1] if len(argv) > 1 else os.path.join(os.environ.get("XACH_ASSETS", "assets"), "characters",
                                                    spec["name"] + ".blend")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    build(spec)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(out), compress=True)
    print(f"character: {out}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
