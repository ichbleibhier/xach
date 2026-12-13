# beats.json and scene reference (compact; for the scriptwriter)

```jsonc
{
  "slug": "fart-in-space",                 // lowercase-dashes, = folder name under projects/
  "topic": "What if you farted in space?",
  "title": "What if you farted|in space?",  // top title for the first ~3 s; "|" = line break, last line yellow
  "voice": {"engine": "kokoro", "voice": "am_puck:0.6,am_michael:0.4", "speed": 1.15},
  "music": "playful",                      // playful | dark | warm | chip | space | none | path/to/file.mp3
  "crude": 2, "censor": "captions",        // see STYLE.md
  "characters": {"kevin": {"shape": "mannequin", "shirt": "#ff8a3d"}},   // reuse with {"use": "kevin", "at": [...]}
  "beats": [{
    "id": "b1",
    "text": "Narration with *yellow words*.",
    "sfx": [{"want": "a long wet fart", "at": 0.4}],          // optional; "at" = fraction of the beat
    "shots": [
      {"id": "b1a", "template": "person", "with": {"shirt": "#ff8a3d"}},
      {"id": "b1b", "template": "text_slam", "with": {"text": "BRUH"}, "impact": true, "weight": 0.7},
      {"id": "b1c", "scene": { ...full scene, below... }},
      {"id": "b1d", "file": "clips/my.mp4"}                    // a clip or still made elsewhere
    ]
  }]
}
```

Shot length = its beat's narration split by `weight` (default 1). `impact: true` = punch-in, shake, boom.
**Prefer templates** (`python -m xach templates` lists them with params). A template can take extra
`"add_objects": [...]`, `"add_anims": [...]` and a `"camera": {...}` override inside `with`.

## Scene

Units are metres, Z is up, the camera looks at `target`. Frame at distance 6 with lens 50 shows about
2.4 m wide x 4.3 m tall. Times `t` are FRACTIONS of the shot `[start, end]`.

```jsonc
{
  "env": {"bg": "#07080d", "bg2": "#22283d", "floor": false, "stars": false},   // bg bottom -> bg2 top
  "light": "studio",            // studio | rim_blue | warm | horror | inside | space | toxic  (+ "rim_color")
  "camera": {"pos": [0,-6,1.4], "target": [0,0,0.5], "lens": 50,
             "move": "push_in", // push_in pull_out orbit pan_left pan_right tilt_up tilt_down static
             "amount": 0.3, "dof": 2.8, "shake": 0},
  "objects": [{"name": "x", "shape": "blob", "at": [0,0,0.5], "size": 1.2, "rot": [0,0,0],
               "material": "clay", "color": "#ff7ac8"}],
  "anims": [{"obj": "x", "do": "wobble", "t": [0, 1], "ease": "inout"}]
}
```

**shapes**: `sphere blob egg capsule(length) cube(bevel) cylinder cone disc torus ring plane`,
`tube` (`points`: [[x,y,z],...], `radius`: veins, intestines, throats, straws),
`text` (`text`, `depth`), `mannequin` (clay person 1.8 m, feet at z=0: `skin shirt pants pose`=stand|arms_up|t),
`swarm` (`count spread item_size item:{shape} motion`=drift|flow|burst|orbit|rain `speed direction`),
`model` (`file` under assets/: .glb .fbx .obj .blend, fitted to 1 m then `size`; `action` = embedded clip name).
Options on any shape: `noise` (lumpy, 0.05-0.2), `subdiv`, `cut` ("-y" slices the camera side off = cross-section),
`alpha`, `emit`, `rough`, `parent`.

**materials**: `clay skin organ glossy plastic metal rock glass liquid emissive matte xray` (xray = glowing
see-through shell; put an organ inside a mannequin with material xray for "inside your body").

**anims** (`do`): `move`(to|by) `rotate`(by deg) `spin` `scale`(to) `pop_in` `pop_out` `grow` (tubes draw along
their path) `pulse` `bob` `wobble` `shake` (amount, hz) `squash` `follow`(path) `color`(to) `fade`(from,to)
`shatter`(pieces, force). eases: `linear in out inout back bounce elastic`.

Tips: one hero object, big in frame; 1-2 animations per shot; macro = lens 85 + dof 2; keep particles <= 150.
