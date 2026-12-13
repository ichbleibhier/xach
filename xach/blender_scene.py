"""Build and render one shot in Blender from a small JSON scene spec.

Runs INSIDE Blender (no xach imports, standard library + bpy only):
    blender -b --factory-startup --python xach/blender_scene.py -- shot.json OUT_DIR [--still]
or with the bpy wheel:  python xach/blender_scene.py shot.json OUT_DIR [--still]

The spec is written by an agent, so it is short and forgiving: times are FRACTIONS of the shot (0..1) because the
shot's length comes from the narration later; sizes are metres; Z is up; the camera looks toward its target.
Every key is optional except objects' names when animated. Reference: docs/SCENES.md.
"""
import json
import math
import os
import random
import sys

import bpy
import bmesh
from mathutils import Vector, Euler

# ----------------------------------------------------------------------------------------------- helpers


def hexcol(c, alpha=1.0):
    if isinstance(c, (list, tuple)):
        v = list(c) + [alpha] * (4 - len(c))
        return v[:4]
    c = (c or "#cccccc").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    srgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in srgb]
    return lin + [alpha]


def vec3(v, default=(0, 0, 0)):
    if v is None:
        return Vector(default)
    if isinstance(v, (int, float)):
        return Vector((v, v, v))
    return Vector((list(v) + [0, 0, 0])[:3])


EASE = {
    "linear": lambda t: t,
    "in": lambda t: t * t * t,
    "out": lambda t: 1 - (1 - t) ** 3,
    "inout": lambda t: 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2,
    "back": lambda t: 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
    "elastic": lambda t: 0 if t == 0 else 1 if t == 1 else 2 ** (-10 * t) * math.sin((t * 10 - 0.75) * 2 * math.pi / 3) + 1,
}


def _bounce(t):
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


EASE["bounce"] = _bounce


def set_input(node, names, value):
    for n in names if isinstance(names, (list, tuple)) else [names]:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return node.inputs[n]
    return None


# ----------------------------------------------------------------------------------------------- materials

MAT_PRESETS = {
    # the soft "clay toy" look of 3D explainer shorts: subsurface, satin sheen, a light coat
    "clay":     dict(rough=0.45, sss=0.25, coat=0.15),
    "skin":     dict(rough=0.5, sss=0.6, coat=0.05),
    "organ":    dict(rough=0.25, sss=0.8, coat=0.5),
    "glossy":   dict(rough=0.15, coat=0.6),
    "plastic":  dict(rough=0.3, coat=0.3),
    "metal":    dict(rough=0.25, metal=1.0),
    "rock":     dict(rough=0.9),
    "glass":    dict(rough=0.02, trans=1.0, ior=1.45),
    "liquid":   dict(rough=0.05, trans=0.9, ior=1.33, coat=0.3),
    "emissive": dict(rough=0.5, emit=4.0),
    "xray":     dict(xray=True),
    "matte":    dict(rough=1.0),
    "candy":    dict(rough=0.22, coat=0.7, sss=0.15, speckle=True),     # speckled sugar shell (jawbreaker look)
    "skin_real": dict(rough=0.42, sss=0.35, coat=0.0),
    "wax":      dict(rough=0.35, sss=0.5, coat=0.2),
}
_mat_cache = {}


def material(kind="clay", color="#d9a07a", emit=None, rough=None, alpha=1.0, name=None, maps=None, tex_scale=1.0):
    key = (kind, str(color), emit, rough, alpha, name, json.dumps(maps, sort_keys=True), tex_scale)
    if key in _mat_cache:
        return _mat_cache[key]
    p = MAT_PRESETS.get(kind, MAT_PRESETS["clay"])
    m = bpy.data.materials.new(name or f"{kind}_{len(_mat_cache)}")
    if hasattr(m, "use_nodes") and not m.use_nodes:
        m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    out = nt.nodes.get("Material Output")
    col = hexcol(color)
    if kind == "texture" and maps:
        _texture_material(nt, bsdf, out, maps, float(tex_scale))
        _mat_cache[key] = m
        return m
    if p.get("xray"):
        # see-through glowing shell: fresnel edge glow over transparency (the "see inside the body" look)
        for n in list(nt.nodes):
            if n != out:
                nt.nodes.remove(n)
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.35
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = col
        em.inputs["Strength"].default_value = emit or 2.0
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(lw.outputs["Facing"], mix.inputs["Fac"])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        _blend(m)
    else:
        set_input(bsdf, "Base Color", col)
        set_input(bsdf, "Roughness", rough if rough is not None else p.get("rough", 0.5))
        set_input(bsdf, "Metallic", p.get("metal", 0.0))
        if p.get("sss"):
            set_input(bsdf, ["Subsurface Weight", "Subsurface"], p["sss"])
            set_input(bsdf, "Subsurface Radius", Vector((1.0, 0.35, 0.2)))
            set_input(bsdf, "Subsurface Scale", 0.08)
        if p.get("coat"):
            set_input(bsdf, ["Coat Weight", "Clearcoat"], p["coat"])
        set_input(bsdf, ["Sheen Weight", "Sheen"], 0.2 if kind in ("clay", "skin") else 0.0)
        if p.get("trans"):
            set_input(bsdf, ["Transmission Weight", "Transmission"], p["trans"])
            set_input(bsdf, "IOR", p.get("ior", 1.45))
        if p.get("speckle"):
            vor = nt.nodes.new("ShaderNodeTexVoronoi")
            vor.inputs["Scale"].default_value = 18.0
            lt = nt.nodes.new("ShaderNodeMath")
            lt.operation, lt.inputs[1].default_value = "LESS_THAN", 0.3
            hsv = nt.nodes.new("ShaderNodeHueSaturation")
            hsv.inputs["Saturation"].default_value, hsv.inputs["Value"].default_value = 2.0, 1.4
            mixc = nt.nodes.new("ShaderNodeMix")
            mixc.data_type = "RGBA"
            a_in = next(i for i in mixc.inputs if i.identifier == "A_Color")
            b_in = next(i for i in mixc.inputs if i.identifier == "B_Color")
            res = next(o for o in mixc.outputs if o.identifier == "Result_Color")
            a_in.default_value = col
            nt.links.new(vor.outputs["Distance"], lt.inputs[0])
            nt.links.new(vor.outputs["Color"], hsv.inputs["Color"])
            nt.links.new(lt.outputs[0], mixc.inputs["Factor"])
            nt.links.new(hsv.outputs["Color"], b_in)
            nt.links.new(res, bsdf.inputs["Base Color"])
        e = emit if emit is not None else p.get("emit")
        if e:
            set_input(bsdf, ["Emission Color", "Emission"], col)
            set_input(bsdf, "Emission Strength", e)
        if alpha < 1 or p.get("trans"):
            set_input(bsdf, "Alpha", alpha)
            _blend(m)
    _mat_cache[key] = m
    return m


def _texture_material(nt, bsdf, out, maps, scale):
    """A Poly Haven texture set, box-projected in object space (no UVs needed)."""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale, scale, scale)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    def img(path, color=True):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path, check_existing=True)
        if not color:
            n.image.colorspace_settings.name = "Non-Color"
        n.projection, n.projection_blend = "BOX", 0.25
        nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])
        return n
    if maps.get("diff"):
        nt.links.new(img(maps["diff"]).outputs["Color"], bsdf.inputs["Base Color"])
    if maps.get("rough"):
        nt.links.new(img(maps["rough"], False).outputs["Color"], bsdf.inputs["Roughness"])
    if maps.get("metal"):
        nt.links.new(img(maps["metal"], False).outputs["Color"], bsdf.inputs["Metallic"])
    if maps.get("nor"):
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(img(maps["nor"], False).outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if maps.get("disp"):
        dn = nt.nodes.new("ShaderNodeDisplacement")
        dn.inputs["Scale"].default_value = 0.02
        nt.links.new(img(maps["disp"], False).outputs["Color"], dn.inputs["Height"])
        nt.links.new(dn.outputs["Displacement"], out.inputs["Displacement"])


def _blend(m):
    for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
        if hasattr(m, attr):
            try:
                setattr(m, attr, val)
            except Exception:
                pass
    if hasattr(m, "use_transparency_overlap"):
        m.use_transparency_overlap = True


def assign(obj, mat):
    if obj.type in ("MESH", "CURVE", "FONT", "SURFACE", "META"):
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    for c in obj.children:
        assign(c, mat)


# ----------------------------------------------------------------------------------------------- shapes


def _link(obj, coll=None):
    (coll or bpy.context.scene.collection).objects.link(obj)
    return obj


def _mesh_obj(name, build):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    build(bm)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return _link(bpy.data.objects.new(name, me))


def make_shape(o, font_path=None):
    shape = o.get("shape", "sphere")
    name = o.get("name") or f"{shape}_{len(bpy.data.objects)}"
    seg = int(o.get("segments", 48))
    if shape in ("sphere", "blob", "capsule", "egg"):
        def b(bm):
            bmesh.ops.create_icosphere(bm, subdivisions=4 if shape in ("blob", "egg") else 3, radius=0.5)
            if shape in ("capsule", "egg"):
                h = float(o.get("length", 1.0)) / 2
                for v in bm.verts:
                    if shape == "capsule":
                        v.co.z += h if v.co.z > 0 else -h
                    else:
                        v.co.z *= 1.35
                        v.co.x *= 1 - 0.18 * v.co.z
                        v.co.y *= 1 - 0.18 * v.co.z
        obj = _mesh_obj(name, b)
    elif shape in ("cube", "box"):
        obj = _mesh_obj(name, lambda bm: bmesh.ops.create_cube(bm, size=1.0))
        bev = obj.modifiers.new("bevel", "BEVEL")
        bev.width = float(o.get("bevel", 0.06))
        bev.segments = 4
        for p in obj.data.polygons:
            p.use_smooth = False
    elif shape in ("cylinder", "cone", "disc"):
        r2 = 0.0 if shape == "cone" else 0.5
        depth = 0.08 if shape == "disc" else 1.0
        obj = _mesh_obj(name, lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=0.5,
                                                                radius2=r2, depth=depth))
        bev = obj.modifiers.new("bevel", "BEVEL")
        bev.width = 0.02
        bev.segments = 3
        bev.limit_method = "ANGLE"
    elif shape == "torus" or shape == "ring":
        bpy.ops.mesh.primitive_torus_add(major_radius=0.5, minor_radius=float(o.get("thickness", 0.12)),
                                         major_segments=seg, minor_segments=max(12, seg // 3))
        obj = bpy.context.active_object
        obj.name = name
        for p in obj.data.polygons:
            p.use_smooth = True
    elif shape == "plane":
        obj = _mesh_obj(name, lambda bm: bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5))
    elif shape == "tube":
        cu = bpy.data.curves.new(name, "CURVE")
        cu.dimensions = "3D"
        sp = cu.splines.new("BEZIER")
        pts = o.get("points") or [[-1, 0, 0], [0, 0, 0.5], [1, 0, 0]]
        sp.bezier_points.add(len(pts) - 1)
        for bp, p in zip(sp.bezier_points, pts):
            bp.co = vec3(p)
            bp.handle_left_type = bp.handle_right_type = "AUTO"
        cu.bevel_depth = float(o.get("radius", 0.08))
        cu.bevel_resolution = 6
        cu.use_fill_caps = True
        obj = _link(bpy.data.objects.new(name, cu))
    elif shape == "text":
        cu = bpy.data.curves.new(name, "FONT")
        cu.body = str(o.get("text", "TEXT"))
        cu.align_x, cu.align_y = "CENTER", "CENTER"
        cu.extrude = float(o.get("depth", 0.08))
        cu.bevel_depth = 0.015
        if font_path and os.path.exists(font_path):
            cu.font = bpy.data.fonts.load(font_path, check_existing=True)
        obj = _link(bpy.data.objects.new(name, cu))
        obj.rotation_euler = Euler((math.radians(90), 0, 0))
    elif shape == "model":
        obj = import_model(o, name)
    elif shape == "swarm":
        obj = make_swarm(o, name)
    elif shape == "mannequin":
        obj = make_mannequin(o, name)
    elif shape == "character":
        obj = load_character(o, name)
    elif shape == "set":
        obj = load_set(o, name)
    elif shape == "arrow":
        obj = make_arrow(o, name)
    elif shape == "rings":
        obj = make_rings(o, name)
    elif shape == "layers":
        obj = make_layers(o, name)
    else:
        raise ValueError(f"unknown shape '{shape}'")

    if shape in ("blob", "egg") or o.get("noise"):
        tex = bpy.data.textures.new(name + "_noise", "CLOUDS")
        tex.noise_scale = float(o.get("noise_scale", 0.35))
        d = obj.modifiers.new("lumps", "DISPLACE")
        d.texture = tex
        d.strength = float(o.get("noise", 0.12))
        d.mid_level = 0.5
    if shape in ("sphere", "blob", "egg", "capsule") or o.get("subdiv"):
        s = obj.modifiers.new("smooth", "SUBSURF")
        s.levels = s.render_levels = int(o.get("subdiv", 1))

    GROUPS = ("model", "swarm", "mannequin", "character", "set", "arrow", "rings", "layers")
    if shape not in GROUPS:
        assign(obj, material(o.get("material", "clay"), o.get("color", "#d9a07a"), o.get("emit"),
                             o.get("rough"), float(o.get("alpha", 1.0)), maps=o.get("maps"),
                             tex_scale=o.get("tex_scale", 1.0)))
    sz = o.get("size", 1.0)
    obj.scale = Vector((obj.scale.x * vec3(sz).x, obj.scale.y * vec3(sz).y, obj.scale.z * vec3(sz).z))
    obj.location = vec3(o.get("at"))
    r = vec3(o.get("rot"))
    obj.rotation_euler = Euler((obj.rotation_euler.x + math.radians(r.x), obj.rotation_euler.y + math.radians(r.y),
                                obj.rotation_euler.z + math.radians(r.z)))
    if shape == "text":          # keep words inside the frame: shrink to max_width metres (about 85% of frame width)
        bpy.context.view_layer.update()
        mw = float(o.get("max_width", 1.5))
        if obj.dimensions.x > mw:
            obj.scale = obj.scale * (mw / obj.dimensions.x)
    if o.get("cut") and shape != "layers":
        for part in [obj] + list(obj.children_recursive):
            if part.type == "MESH" and part.data.polygons:
                cutaway(part, o["cut"])
    return obj


def cutaway(obj, side):
    """Cross-section: slice the object in half along an axis ("x", "-x", "y", "-y", "z", "-z")."""
    axis = side.strip("-+")
    sign = -1 if side.startswith("-") else 1
    c = bpy.data.objects.new(obj.name + "_cutter", bpy.data.meshes.new(obj.name + "_cutter"))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(c.data)
    bm.free()
    _link(c)
    bpy.context.view_layer.update()
    big = max(obj.dimensions) * 2 + 2
    c.scale = (big, big, big)
    off = Vector((0, 0, 0))
    setattr(off, axis, sign * big / 2)
    c.location = obj.matrix_world.translation + off
    c.hide_render = c.hide_viewport = True
    m = obj.modifiers.new("cut", "BOOLEAN")
    m.operation, m.object = "DIFFERENCE", c
    if hasattr(m, "solver"):
        for solver in ("MANIFOLD", "EXACT"):      # Manifold (Blender 4.5+) is many times faster
            try:
                m.solver = solver
                break
            except TypeError:
                continue


def import_model(o, name):
    path = o.get("file", "")
    if not os.path.isabs(path):
        path = os.path.join(os.environ.get("XACH_ASSETS", ""), path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"model file not found: {path}")
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".blend":
        with bpy.data.libraries.load(path) as (src, dst):
            dst.objects = src.objects
        for ob in dst.objects:
            _link(ob)
    else:
        raise ValueError(f"unsupported model type {ext}")
    new = [ob for ob in bpy.data.objects if ob not in before]
    root = _link(bpy.data.objects.new(name, None))
    for ob in new:
        if ob.parent is None:
            ob.parent = root
    # fit the model inside a 1 m box so "size" means metres, like every other shape
    bpy.context.view_layer.update()
    pts = [ob.matrix_world @ Vector(c) for ob in new if ob.type == "MESH" for c in ob.bound_box]
    if pts:
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        k = 1.0 / max(max(hi - lo), 1e-6)
        centre = (lo + hi) / 2
        for ob in new:
            if ob.parent is root:
                ob.location = (ob.location - centre) * k
                ob.scale = ob.scale * k
    if o.get("material"):
        assign(root, material(o["material"], o.get("color", "#d9a07a")))
    act = o.get("action")
    if act:
        a = bpy.data.actions.get(act) or next((x for x in bpy.data.actions if act.lower() in x.name.lower()), None)
        if a:
            for ob in new:
                if ob.type == "ARMATURE":
                    ob.animation_data_create()
                    ob.animation_data.action = a
                    if hasattr(ob.animation_data, "action_slot") and getattr(a, "slots", None):
                        ob.animation_data.action_slot = a.slots[0]
    return root


def make_mannequin(o, name):
    """A stylized clay person built from primitives (about 1.8 m tall, feet at z=0): big head, cartoon eyes,
    shirt, trousers. No assets needed; for a real character use shape "model" with a .glb/.blend from assets/."""
    root = _link(bpy.data.objects.new(name, None))
    skin = o.get("skin", "#e8b48f")
    shirt, pants = o.get("shirt", "#3d7bff"), o.get("pants", "#2b2f3a")
    pose = o.get("pose", "stand")
    kind = o.get("material", "clay")
    xr = kind == "xray"

    def part(nm, shp, at, size, color, rot=(0, 0, 0), **kw):
        ob = make_shape({"name": f"{name}_{nm}", "shape": shp, "at": at, "size": size, "rot": rot,
                         "material": kind if (xr or nm not in ("eyeL", "eyeR", "pupilL", "pupilR")) else "glossy",
                         "color": color, **kw})
        ob.parent = root
        return ob
    part("head", "sphere", [0, 0, 1.55], [0.42, 0.40, 0.46], skin)
    part("torso", "capsule", [0, 0, 1.05], [0.42, 0.28, 0.5], shirt, length=0.5)
    part("hips", "capsule", [0, 0, 0.72], [0.38, 0.26, 0.25], pants, length=0.2)
    for side, sx in (("L", -1), ("R", 1)):
        part("leg" + side, "capsule", [0.11 * sx, 0, 0.36], [0.15, 0.15, 0.5], pants, length=0.9)
        part("shoe" + side, "capsule", [0.11 * sx, -0.05, 0.04], [0.16, 0.26, 0.1], "#1d1d22", rot=(90, 0, 0), length=0.4)
        if pose == "arms_up":
            arm_at, arm_rot = [0.33 * sx, 0, 1.72], (0, 14 * sx, 0)
        elif pose == "t":
            arm_at, arm_rot = [0.62 * sx, 0, 1.3], (0, 90 * sx, 0)
        else:
            arm_at, arm_rot = [0.3 * sx, 0, 0.92], (0, -7 * sx, 0)
        part("arm" + side, "capsule", arm_at, [0.11, 0.11, 0.45], shirt, rot=arm_rot, length=0.85)
        if not xr and o.get("eyes", True):
            part("eye" + side, "sphere", [0.1 * sx, -0.18, 1.6], 0.11, "#ffffff")
            part("pupil" + side, "sphere", [0.1 * sx, -0.23, 1.6], 0.05, "#111111")
    return root


def _asset_path(rel, sub):
    base = os.environ.get("XACH_ASSETS", "")
    for cand in (rel, os.path.join(base, rel), os.path.join(base, sub, rel), os.path.join(base, sub, rel + ".blend")):
        if cand and os.path.exists(cand):
            return cand
    raise FileNotFoundError(f"{sub[:-1]} '{rel}' not found under assets/{sub}")


def _append_blend(path, coll_name=None):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if coll_name and coll_name in src.collections:
            dst.collections = [coll_name]
        else:
            dst.objects = list(src.objects)
    obs = []
    for c in getattr(dst, "collections", []) or []:
        obs += list(c.all_objects)
    obs += [o for o in (getattr(dst, "objects", []) or []) if o]
    for ob in obs:
        if not ob.users_scene:
            _link(ob)
    return obs


def load_character(o, name):
    """A human made once with `python -m xach character` (MPFB) or any rigged .blend/.glb/.fbx in assets/characters.
    "height" in metres (default 1.75); "action": a Mixamo .fbx under assets/anims or an action name; "pose_frame"."""
    key = o.get("character") or o.get("file") or o.get("name")
    path = _asset_path(key, "characters/")
    before = set(bpy.data.objects)
    if path.endswith(".blend"):
        _append_blend(path, os.path.splitext(os.path.basename(path))[0])
    else:
        import_model({"file": path}, name + "_raw")
    new = [ob for ob in bpy.data.objects if ob not in before]
    root = _link(bpy.data.objects.new(name, None))
    for ob in new:
        if ob.parent is None or ob.parent not in new:
            ob.parent = root
    bpy.context.view_layer.update()
    pts = [ob.matrix_world @ Vector(c) for ob in new if ob.type == "MESH" for c in ob.bound_box]
    if pts:
        zlo, zhi = min(p.z for p in pts), max(p.z for p in pts)
        k = float(o.get("height", 1.75)) / max(zhi - zlo, 1e-6)
        root.scale = (k, k, k)
        root["xach_k"] = k
    arm = next((ob for ob in new if ob.type == "ARMATURE"), None)
    act = o.get("action")
    if arm and act:
        apply_action(arm, act, int(o.get("action_offset", 0)))
    return root


def apply_action(arm, act, offset=0):
    a = None
    if act.lower().endswith(".fbx"):
        path = _asset_path(act, "anims/")
        before_o, before_a = set(bpy.data.objects), set(bpy.data.actions)
        bpy.ops.import_scene.fbx(filepath=path, automatic_bone_orientation=False, ignore_leaf_bones=True)
        new_a = [x for x in bpy.data.actions if x not in before_a]
        a = new_a[0] if new_a else None
        for ob in [x for x in bpy.data.objects if x not in before_o]:
            bpy.data.objects.remove(ob, do_unlink=True)
    else:
        a = bpy.data.actions.get(act) or next((x for x in bpy.data.actions if act.lower() in x.name.lower()), None)
    if not a:
        print(f"warning: action {act} not found")
        return
    arm.animation_data_create()
    track = arm.animation_data.nla_tracks.new()
    strip = track.strips.new(a.name, int(1 + offset), a)
    strip.extrapolation = "HOLD"
    if hasattr(strip, "action_slot") and getattr(a, "slots", None):
        try:
            strip.action_slot = a.slots[0]
        except Exception:
            pass
    strip.repeat = max(1.0, 600 / max(a.frame_range[1] - a.frame_range[0], 1))


def load_set(o, name):
    """A whole environment (classroom, kitchen, bathroom) from assets/sets/<file>.blend|.glb, placed as authored."""
    path = _asset_path(o.get("file", name), "sets/")
    before = set(bpy.data.objects)
    if path.endswith(".blend"):
        _append_blend(path)
    else:
        if path.lower().endswith((".glb", ".gltf")):
            bpy.ops.import_scene.gltf(filepath=path)
        else:
            bpy.ops.import_scene.fbx(filepath=path)
    root = _link(bpy.data.objects.new(name, None))
    for ob in bpy.data.objects:
        if ob not in before and ob is not root and (ob.parent is None):
            if ob.type in ("CAMERA",):
                bpy.data.objects.remove(ob, do_unlink=True)
                continue
            ob.parent = root
    return root


def make_arrow(o, name):
    """A chunky 3D arrow, 1 m long, pointing +Z (use rot to aim it)."""
    root = _link(bpy.data.objects.new(name, None))
    mat = material(o.get("material", "glossy"), o.get("color", "#7a1f4d"))
    shaft = _mesh_obj(name + "_shaft", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=24,
                                                                       radius1=0.07, radius2=0.07, depth=0.62))
    shaft.location = (0, 0, 0.31)
    head = _mesh_obj(name + "_head", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=24,
                                                                     radius1=0.2, radius2=0.0, depth=0.38))
    head.location = (0, 0, 0.81)
    for ob in (shaft, head):
        ob.parent = root
        assign(ob, mat)
    return root


RINGS = {}


def make_rings(o, name):
    """Concentric glowing rings that keep expanding outward and fading: heat, sound, shockwaves, radiation."""
    root = _link(bpy.data.objects.new(name, None))
    n = int(o.get("count", 5))
    kids = []
    for i in range(n):
        bpy.ops.mesh.primitive_torus_add(major_radius=0.5, minor_radius=float(o.get("thickness", 0.025)),
                                         major_segments=96, minor_segments=12)
        r = bpy.context.active_object
        r.name = f"{name}_{i}"
        for p in r.data.polygons:
            p.use_smooth = True
        m = material("emissive", o.get("color", "#ff2a45"), emit=float(o.get("emit", 2.5)), name=f"{name}_m{i}")
        _blend(m)
        assign(r, m)
        r.parent = root
        kids.append(r)
    RINGS[name] = dict(kids=kids, speed=float(o.get("speed", 1.0)), max=float(o.get("spread", 2.0)))
    return root


def bake_rings(frames):
    fps = bpy.context.scene.render.fps
    for rg in RINGS.values():
        n = len(rg["kids"])
        for i, r in enumerate(rg["kids"]):
            b = r.material_slots[0].material.node_tree.nodes.get("Principled BSDF")
            for f in range(1, frames + 1):
                ph = ((f / fps) * 0.6 * rg["speed"] + i / n) % 1.0
                s = 0.15 + ph * rg["max"]
                r.scale = (s, s, s)
                r.keyframe_insert("scale", frame=f)
                if b:
                    a = min(1.0, ph * 6) * (1 - ph) ** 0.7
                    b.inputs["Alpha"].default_value = a
                    b.inputs["Alpha"].keyframe_insert("default_value", frame=f)


def make_layers(o, name):
    """Concentric shells (jawbreaker, onion, planet core, skin layers), each its own colour; cut to show them."""
    root = _link(bpy.data.objects.new(name, None))
    cols = o.get("colors") or ["#ff5d8f", "#ffffff", "#ffd36b", "#5db8ff", "#7dff3d", "#c13dff", "#ff8a3d"]
    n = len(cols)
    for i, c in enumerate(cols):
        r = 1.0 - i / n * 0.9
        shell = make_shape({"name": f"{name}_{i}", "shape": o.get("item", "sphere"), "size": r,
                            "material": o.get("material", "candy") if i == 0 else o.get("inner_material", "clay"),
                            "color": c, "noise": o.get("noise", 0)})
        shell.parent = root
        if o.get("cut"):
            cutaway(shell, o["cut"])
    return root


SWARMS = {}


def make_swarm(o, name):
    """Many small things (cells, bacteria, coins, debris) sharing one mesh; motion is baked per frame later."""
    root = _link(bpy.data.objects.new(name, None))
    rng = random.Random(o.get("seed", 7))
    item = dict(o.get("item", {}))
    item.setdefault("shape", "blob")
    item.setdefault("material", o.get("material", "clay"))
    item.setdefault("color", o.get("color", "#e85d75"))
    proto = make_shape({**item, "name": name + "_proto", "at": [0, 0, 0], "size": 1.0})
    proto.hide_render = proto.hide_viewport = True
    n = int(o.get("count", 60))
    spread = vec3(o.get("spread", 2.0))
    isz = float(o.get("item_size", 0.15))
    kids = []
    for i in range(n):
        ob = bpy.data.objects.new(f"{name}_{i}", proto.data)
        for mod in proto.modifiers:
            nm = ob.modifiers.new(mod.name, mod.type)
            for attr in ("strength", "texture", "mid_level", "levels", "render_levels", "width", "segments"):
                if hasattr(mod, attr):
                    setattr(nm, attr, getattr(mod, attr))
        _link(ob)
        ob.parent = root
        base = Vector((rng.uniform(-1, 1) * spread.x, rng.uniform(-1, 1) * spread.y, rng.uniform(-1, 1) * spread.z))
        ob.location = base
        s = isz * rng.uniform(0.7, 1.3)
        ob.scale = (s, s, s)
        ob.rotation_euler = Euler([rng.uniform(0, 6.28) for _ in range(3)])
        kids.append((ob, base, rng.random(), Vector([rng.uniform(-1, 1) for _ in range(3)]).normalized()))
    SWARMS[name] = dict(kids=kids, motion=o.get("motion", "drift"), speed=float(o.get("speed", 1.0)),
                        dir=vec3(o.get("direction", [0, 0, 1])))
    return root


def bake_swarms(frames):
    for sw in SWARMS.values():
        for ob, base, ph, rd in sw["kids"]:
            for f in range(1, frames + 1):
                t = (f - 1) / max(frames - 1, 1)
                m, sp = sw["motion"], sw["speed"]
                if m == "flow":
                    p = base + sw["dir"] * (t * sp * 3) + rd * 0.05 * math.sin(6.28 * (t * 2 + ph))
                elif m == "burst":
                    p = base * 0.05 + (base + rd) * EASE["out"](t) * sp * 1.5
                elif m == "orbit":
                    a = t * sp * 3.14 + ph
                    p = Vector((base.x * math.cos(a) - base.y * math.sin(a), base.x * math.sin(a) + base.y * math.cos(a), base.z))
                elif m == "rain":
                    p = Vector((base.x, base.y, base.z + 2 - ((t * sp * 4 + ph * 4) % 4)))
                else:  # drift
                    p = base + rd * 0.25 * sp * math.sin(6.28 * (t + ph))
                ob.location = p
                ob.keyframe_insert("location", frame=f)
                ob.rotation_euler.z = ph * 6.28 + t * sp * 2
                ob.keyframe_insert("rotation_euler", index=2, frame=f)


# ----------------------------------------------------------------------------------------------- animation


def keyframes(frames, a):
    t0, t1 = (list(a.get("t", [0, 1])) + [1])[:2]
    f0 = 1 + round(t0 * (frames - 1))
    f1 = max(f0 + 1, 1 + round(t1 * (frames - 1)))
    return f0, f1, EASE.get(a.get("ease", "inout"), EASE["inout"])


def animate(objs, a, frames):
    ob = objs.get(a.get("obj"))
    if ob is None:
        raise KeyError(f"anim refers to unknown object '{a.get('obj')}'")
    do = a.get("do", "move")
    f0, f1, ease = keyframes(frames, a)
    loc0, rot0, sc0 = ob.location.copy(), ob.rotation_euler.copy(), ob.scale.copy()

    def each(fn, start=f0, end=f1):
        for f in range(start, end + 1):
            fn(ease((f - start) / max(end - start, 1)), f)

    if do == "move":
        tgt = vec3(a["to"]) if "to" in a else loc0 + vec3(a.get("by"))
        each(lambda k, f: (setattr(ob, "location", loc0.lerp(tgt, k)), ob.keyframe_insert("location", frame=f)))
    elif do in ("rotate", "spin"):
        by = vec3(a.get("by", [0, 0, 360 if do == "spin" else 90]))
        def r(k, f):
            ob.rotation_euler = Euler((rot0.x + math.radians(by.x) * k, rot0.y + math.radians(by.y) * k,
                                       rot0.z + math.radians(by.z) * k))
            ob.keyframe_insert("rotation_euler", frame=f)
        if do == "spin":
            ease = EASE["linear"]
        each(r)
    elif do in ("scale", "grow_to"):
        tgt = Vector([sc0[i] * vec3(a.get("to", 1.5))[i] for i in range(3)])
        each(lambda k, f: (setattr(ob, "scale", sc0.lerp(tgt, k)), ob.keyframe_insert("scale", frame=f)))
    elif do == "pop_in":
        ease = EASE["back"]
        if f0 > 1:
            ob.scale = (0, 0, 0)
            ob.keyframe_insert("scale", frame=1)
        each(lambda k, f: (setattr(ob, "scale", sc0 * max(k, 0)), ob.keyframe_insert("scale", frame=f)))
    elif do == "pop_out":
        ease = EASE["in"]
        each(lambda k, f: (setattr(ob, "scale", sc0 * (1 - k)), ob.keyframe_insert("scale", frame=f)))
    elif do in ("pulse", "bob", "wobble", "shake"):
        amt, hz = float(a.get("amount", 0.12)), float(a.get("hz", 2.0))
        fps = bpy.context.scene.render.fps
        def osc(_k, f):
            w = math.sin(2 * math.pi * hz * (f - f0) / fps)
            if do == "pulse":
                ob.scale = sc0 * (1 + amt * max(w, 0) ** 2)
                ob.keyframe_insert("scale", frame=f)
            elif do == "bob":
                ob.location = loc0 + Vector((0, 0, amt * w))
                ob.keyframe_insert("location", frame=f)
            elif do == "wobble":
                ob.scale = Vector((sc0.x * (1 + amt * w), sc0.y * (1 + amt * w), sc0.z * (1 - amt * w)))
                ob.keyframe_insert("scale", frame=f)
            else:
                ob.location = loc0 + Vector((amt * math.sin(f * 2.1), amt * math.cos(f * 1.7), amt * 0.5 * math.sin(f * 2.9)))
                ob.keyframe_insert("location", frame=f)
        each(osc)
    elif do == "squash":            # a cartoon hit: flatten, overshoot, settle
        def sq(k, f):
            s = 1 - 0.45 * math.sin(math.pi * min(k * 2, 1)) + 0.15 * math.sin(math.pi * max(k * 2 - 1, 0))
            ob.scale = Vector((sc0.x / math.sqrt(s), sc0.y / math.sqrt(s), sc0.z * s))
            ob.keyframe_insert("scale", frame=f)
        ease = EASE["linear"]
        each(sq)
    elif do == "follow":
        pts = [vec3(p) for p in a["path"]]
        def fol(k, f):
            x = k * (len(pts) - 1)
            i = min(int(x), len(pts) - 2)
            ob.location = pts[i].lerp(pts[i + 1], x - i)
            ob.keyframe_insert("location", frame=f)
        each(fol)
    elif do == "grow":              # a tube draws itself along its path; anything else scales up from zero
        if ob.type == "CURVE":
            each(lambda k, f: (setattr(ob.data, "bevel_factor_end", k), ob.data.keyframe_insert("bevel_factor_end", frame=f)))
        else:
            each(lambda k, f: (setattr(ob, "scale", sc0 * k), ob.keyframe_insert("scale", frame=f)))
    elif do in ("color", "fade"):
        mats = [s.material for s in getattr(ob, "material_slots", []) if s.material]
        for m in mats:
            m2 = m.copy()
            for s in ob.material_slots:
                if s.material == m:
                    s.material = m2
            b = m2.node_tree.nodes.get("Principled BSDF")
            if not b:
                continue
            if do == "color":
                c0, c1 = list(b.inputs["Base Color"].default_value), hexcol(a.get("to", "#ff0000"))
                def col(k, f, b=b, c0=c0, c1=c1):
                    b.inputs["Base Color"].default_value = [c0[i] + (c1[i] - c0[i]) * k for i in range(4)]
                    b.inputs["Base Color"].keyframe_insert("default_value", frame=f)
                each(col)
            else:
                _blend(m2)
                a0, a1 = float(a.get("from", 1.0)), float(a.get("to", 0.0))
                def fd(k, f, b=b):
                    b.inputs["Alpha"].default_value = a0 + (a1 - a0) * k
                    b.inputs["Alpha"].keyframe_insert("default_value", frame=f)
                each(fd)
    elif do == "shatter":           # burst into chunks of the same material
        n = int(a.get("pieces", 40))
        rng = random.Random(a.get("seed", 3))
        mat = ob.material_slots[0].material if getattr(ob, "material_slots", None) else material()
        r = max(ob.dimensions) / 2 or 0.5
        ob.keyframe_insert("scale", frame=f0)
        ob.scale = (0, 0, 0)
        ob.keyframe_insert("scale", frame=f0 + 1)
        me = bpy.data.meshes.new("chunk")
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.5)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        force = float(a.get("force", 2.5))
        for i in range(n):
            c = _link(bpy.data.objects.new(f"{ob.name}_chunk{i}", me))
            d = Vector([rng.uniform(-1, 1) for _ in range(3)]).normalized()
            s = r * rng.uniform(0.08, 0.25)
            start = ob.location + d * r * 0.5
            end = start + d * force * rng.uniform(0.6, 1.2) + Vector((0, 0, -0.6))
            c.scale = (0, 0, 0)
            c.keyframe_insert("scale", frame=max(f0, 1))
            for f in range(f0 + 1, f1 + 1):
                k = EASE["out"]((f - f0) / max(f1 - f0, 1))
                c.location = start.lerp(end, k)
                c.scale = (s, s, s) if k < 0.85 else tuple([s * (1 - (k - 0.85) / 0.15)] * 3)
                c.rotation_euler = Euler((k * 6 * d.x, k * 6 * d.y, k * 6 * d.z))
                for p in ("location", "scale", "rotation_euler"):
                    c.keyframe_insert(p, frame=f)
    else:
        raise ValueError(f"unknown anim 'do': {do}")


# ----------------------------------------------------------------------------------------------- world, light, camera

ENV_PRESETS = {
    # the bright cyan studio of current 3D explainer shorts (default)
    "cyan":  {"bg": "#3aa6cc", "bg2": "#b9e6f4", "ambient": "#cfeefa", "ambient_strength": 0.45},
    "white": {"bg": "#cfd6dc", "bg2": "#ffffff", "ambient": "#ffffff", "ambient_strength": 0.6},
    "pink":  {"bg": "#e26a8f", "bg2": "#ffd1df", "ambient": "#ffe3ec", "ambient_strength": 0.9},
    "dark":  {"bg": "#07080d", "bg2": "#1c2236", "ambient": "#2a3040", "ambient_strength": 0.6},
    "inside": {"bg": "#2a0710", "bg2": "#7a1f2e", "ambient": "#ff9aa8", "ambient_strength": 0.5},
    "space": {"bg": "#000000", "bg2": "#050816", "ambient": "#1a2238", "ambient_strength": 0.15, "stars": True},
}

LIGHT_PRESETS = {
    "bright":  ("#fffaf2", "#ffffff", "#d6f1ff", 1700, 1100),     # high-key, soft: realistic props on cyan
    #           key colour   rim colour   rim2 colour  key W   rim W
    "studio":  ("#fff4e8", "#7fb4ff", "#ffb36b", 900, 1400),
    "rim_blue": ("#ffffff", "#4f8bff", "#4f8bff", 700, 2000),
    "warm":    ("#ffd9a8", "#ff8a3d", "#ffcf8a", 1000, 1200),
    "horror":  ("#c9d6ff", "#ff2a2a", "#3d5cff", 400, 2400),
    "inside":  ("#ffb3a8", "#ff4d6d", "#ffd0c2", 600, 1600),     # inside a body: warm red rims
    "space":   ("#ffffff", "#6aa9ff", "#000000", 1600, 900),
    "toxic":   ("#e9ffd6", "#7dff3d", "#c13dff", 700, 2000),
}


def world(env):
    sc = bpy.context.scene
    w = sc.world or bpy.data.worlds.new("World")
    sc.world = w
    if hasattr(w, "use_nodes") and not w.use_nodes:
        w.use_nodes = True
    env = {**ENV_PRESETS.get(env.get("preset", "cyan"), ENV_PRESETS["cyan"]), **env}
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    # what the camera sees: a vertical gradient; what lights the scene: a dim ambient colour
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hexcol(env.get("bg", "#07080d"))
    ramp.color_ramp.elements[1].color = hexcol(env.get("bg2", "#1c2236"))
    nt.links.new(tc.outputs["Window"], sep.inputs[0])
    nt.links.new(sep.outputs["Y"], ramp.inputs["Fac"])
    bg_cam = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(ramp.outputs["Color"], bg_cam.inputs["Color"])
    bg_amb = nt.nodes.new("ShaderNodeBackground")
    bg_amb.inputs["Color"].default_value = hexcol(env.get("ambient", "#2a3040"))
    bg_amb.inputs["Strength"].default_value = float(env.get("ambient_strength", 0.6))
    if env.get("hdri") and os.path.exists(str(env["hdri"])):     # real studio light + reflections (Poly Haven)
        et = nt.nodes.new("ShaderNodeTexEnvironment")
        et.image = bpy.data.images.load(env["hdri"], check_existing=True)
        nt.links.new(et.outputs["Color"], bg_amb.inputs["Color"])
        bg_amb.inputs["Strength"].default_value = float(env.get("hdri_strength", 1.0))
        if env.get("show_hdri"):
            nt.links.new(et.outputs["Color"], bg_cam.inputs["Color"])
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(bg_amb.outputs[0], mix.inputs[1])
    nt.links.new(bg_cam.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    if env.get("stars"):
        rng = random.Random(11)
        me = bpy.data.meshes.new("star")
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.5)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(material("emissive", "#ffffff", emit=8))
        for i in range(400):
            s = _link(bpy.data.objects.new(f"star{i}", me))
            s.location = Vector((rng.uniform(-40, 40), rng.uniform(25, 60), rng.uniform(-30, 40)))
            k = rng.uniform(0.03, 0.12)
            s.scale = (k, k, k)
    if env.get("floor"):
        f = make_shape({"name": "_floor", "shape": "plane", "size": 60, "at": [0, 0, float(env.get("floor_z", 0))],
                        "material": "matte", "color": env.get("floor_color", env.get("bg2", "#1c2236"))})
        f.data.polygons[0].use_smooth = False


def lights(spec, target):
    preset = spec.get("light", "bright")
    key_c, rim_c, rim2_c, key_w, rim_w = LIGHT_PRESETS.get(preset, LIGHT_PRESETS["studio"])
    key_c, rim_c = spec.get("key_color", key_c), spec.get("rim_color", rim_c)
    k = float(spec.get("light_scale", 1.0))

    def area(name, color, watts, pos, size):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy, ld.color, ld.size = watts * k, hexcol(color)[:3], size
        ob = _link(bpy.data.objects.new(name, ld))
        ob.location = target + Vector(pos)
        c = ob.constraints.new("TRACK_TO")
        c.target = TARGET
        return ob
    area("key", key_c, key_w, (-3.5, -4.0, 4.0), 3.0)
    area("fill", "#ffffff", key_w * 0.15, (4.0, -3.0, 1.0), 4.0)
    area("rim", rim_c, rim_w, (3.0, 3.5, 2.5), 1.5)
    if rim2_c != "#000000":
        area("rim2", rim2_c, rim_w * 0.7, (-3.5, 3.0, 1.5), 1.5)


TARGET = None


def camera(spec, frames):
    global TARGET
    c = spec.get("camera", {})
    tgt = vec3(c.get("target", [0, 0, 0.5]))
    TARGET = _link(bpy.data.objects.new("_target", None))
    TARGET.location = tgt
    cd = bpy.data.cameras.new("cam")
    cd.lens = float(c.get("lens", 50))
    cd.clip_start, cd.clip_end = 0.01, 500
    if c.get("dof"):
        cd.dof.use_dof = True
        cd.dof.focus_object = TARGET
        cd.dof.aperture_fstop = float(c.get("dof"))
    cam = _link(bpy.data.objects.new("cam", cd))
    bpy.context.scene.camera = cam
    tr = cam.constraints.new("TRACK_TO")
    tr.target, tr.track_axis, tr.up_axis = TARGET, "TRACK_NEGATIVE_Z", "UP_Y"
    p0 = vec3(c.get("pos", [0, -6, 1.5]))
    move, amt = c.get("move", "push_in"), float(c.get("amount", 0.25))
    off = p0 - tgt
    dist = off.length
    right = off.cross(Vector((0, 0, 1))).normalized()
    ease = EASE.get(c.get("ease", "inout"), EASE["inout"])
    shake = float(c.get("shake", 0.0))
    rng = random.Random(5)
    ph = [rng.uniform(0, 6) for _ in range(6)]
    for f in range(1, frames + 1):
        k = ease((f - 1) / max(frames - 1, 1))
        p = p0.copy()
        if move == "push_in":
            p = tgt + off * (1 - amt * k)
        elif move == "pull_out":
            p = tgt + off * (1 + amt * k)
        elif move == "orbit":
            a = math.radians(90 * amt * 2) * (k - 0.5)
            p = tgt + Vector((off.x * math.cos(a) - off.y * math.sin(a), off.x * math.sin(a) + off.y * math.cos(a), off.z))
        elif move in ("pan_left", "pan_right"):
            d = right * dist * amt * (k - 0.5) * (1 if move == "pan_right" else -1)
            p = p0 + d
            TARGET.location = tgt + d
            TARGET.keyframe_insert("location", frame=f)
        elif move in ("tilt_up", "tilt_down"):
            d = Vector((0, 0, dist * amt * (k - 0.5) * (1 if move == "tilt_up" else -1)))
            TARGET.location = tgt + d
            TARGET.keyframe_insert("location", frame=f)
        if shake:
            p = p + Vector((math.sin(f * 0.9 + ph[0]) + 0.5 * math.sin(f * 2.3 + ph[1]),
                            0.3 * math.sin(f * 1.1 + ph[2]),
                            math.sin(f * 1.3 + ph[3]) + 0.5 * math.sin(f * 2.9 + ph[4]))) * shake * 0.02 * dist
        cam.location = p
        cam.keyframe_insert("location", frame=f)
    return tgt


# ----------------------------------------------------------------------------------------------- render


def setup_render(spec, frames, still):
    sc = bpy.context.scene
    r = sc.render
    w, h = spec.get("res", [1080, 1920])
    r.resolution_x, r.resolution_y, r.resolution_percentage = int(w), int(h), 100
    r.fps = int(spec.get("fps", 30))
    sc.frame_start, sc.frame_end = 1, frames
    engine = spec.get("engine", "eevee").lower()
    if engine == "cycles":
        r.engine = "CYCLES"
        cy = sc.cycles
        cy.samples = int(spec.get("samples", 96))
        cy.use_denoising = True
        cy.max_bounces = 6
        dev = _gpu_cycles()
        cy.device = "GPU" if dev else "CPU"
    else:
        r.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in _engines() else "BLENDER_EEVEE_NEXT"
        ee = sc.eevee
        for attr, val in (("taa_render_samples", int(spec.get("samples", 64))), ("use_raytracing", True),
                          ("use_shadows", True), ("use_gtao", True), ("use_bloom", True)):
            if hasattr(ee, attr):
                try:
                    setattr(ee, attr, val)
                except Exception:
                    pass
    r.use_motion_blur = bool(spec.get("motion_blur", True))
    r.use_persistent_data = True          # keep BVH/shaders between frames: big speed-up for animations
    try:
        sc.view_settings.view_transform = "AgX"
        looks = [i.identifier for i in sc.view_settings.bl_rna.properties["look"].enum_items]
        want = spec.get("look", "AgX - Punchy")
        sc.view_settings.look = want if want in looks else next((l for l in looks if "Punchy" in l or "High" in l), "None")
    except Exception:
        pass
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"


def _engines():
    return [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]


def _gpu_cycles():
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == kind]
                if devs:
                    for d in prefs.devices:
                        d.use = d.type == kind
                    return kind
            except Exception:
                continue
    except Exception:
        pass
    return None


def build(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    frames = max(2, int(spec.get("frames", 90)))
    setup_render(spec, frames, False)
    world(spec.get("env", {}))
    tgt = camera(spec, frames)
    lights(spec, tgt)
    objs = {}
    for o in spec.get("objects", []):
        ob = make_shape(o, spec.get("font"))
        objs[ob.name] = ob
        if o.get("name"):
            objs[o["name"]] = ob
    for o in spec.get("objects", []):
        if o.get("parent") and o["parent"] in objs:
            objs[o.get("name")].parent = objs[o["parent"]]
    bake_swarms(frames)
    bake_rings(frames)
    for a in spec.get("anims", []):
        animate(objs, a, frames)
    return frames


def main(argv):
    still = "--still" in argv
    args = [a for a in argv if not a.startswith("--")]
    spec_path, out_dir = args[0], args[1]
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    os.makedirs(out_dir, exist_ok=True)
    frames = build(spec)
    sc = bpy.context.scene
    if still:
        sc.frame_set(int(frames * float(spec.get("still_at", 0.6))) or 1)
        sc.render.filepath = os.path.join(out_dir, "still.png")
        bpy.ops.render.render(write_still=True)
    else:
        sc.render.filepath = os.path.join(out_dir, "f_")
        bpy.ops.render.render(animation=True)
    if spec.get("save_blend"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out_dir, "scene.blend"))
    print(f"rendered {'still' if still else frames} -> {out_dir}")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    main(argv)
