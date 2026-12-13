# Vendored skills

Copied (MIT) so every machine has the same versions without the skills.sh registry. Update by re-copying.

| skill | source | why it is here |
|---|---|---|
| earshot | github.com/Leonxlnx/earshot (skills/earshot) | sound effects + listening QA (free, CPU) |
| blender-core, blender-character-rigging, blender-animation, blender-lighting-lookdev, blender-stylized-npr | github.com/EL4CTEO/blender-skills | rig/retarget human models (MPFB, Mixamo), clay/toon look-dev |

The EL4CTEO docs write paths as `skills/blender-core/scripts/...`; here they live under `.claude/skills/blender-core/scripts/...`.
Only load these when a task needs them (character prep, rigging, look-dev) - never during a normal video run.
