# xach: absurd 3D explainer shorts, rendered on your own PC

Brainrot "what if" premises, crude fast narration, troll captions, realistic-ish 3D in Blender.
Everything renders locally (Blender + ffmpeg + Kokoro voice + earshot sound). Claude writes the script
and scene specs; cheap models do the routine work (see CLAUDE.md).

## Setup on Windows (RTX 3060 / 5060)

Run in PowerShell, one at a time, then reopen PowerShell:

    winget install --id Git.Git -e
    winget install --id Python.Python.3.12 -e
    winget install --id Gyan.FFmpeg -e
    winget install --id BlenderFoundation.Blender -e

Then in the project folder:

    py -3.12 -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt
    python -m xach doctor

**Realistic humans (MPFB):** open Blender > Edit > Preferences > Get Extensions > search "MPFB" > Install.
Then get MPFB's free `makehuman_system_assets` pack (skins, hair, eyebrows, clothes; linked from MPFB's
documentation / asset download page) and load it in Blender's sidebar (N) > MPFB > Apply assets > Load pack. Then:

    python -m xach character characters/kevin.json

**Poly Haven** (free CC0 textures, HDRI lighting, models): `python -m xach polyhaven search "studio" --type hdris`.

## Make a video

    python -m xach new my-video            # or let Claude: /short <idea>
    python -m xach check   projects/my-video
    python -m xach preview projects/my-video     # stills + contact sheet: LOOK BEFORE RENDERING
    python -m xach render  projects/my-video     # final.mp4 (EEVEE on the GPU; --engine cycles for max realism)

Example script: `examples/black-hole-tictac/beats.json`. Docs: docs/STYLE.md (writing), docs/SCENES.md
(scene format and narration markup), docs/MODELS_3D.md (humans, models, textures).

## Narration markup

    {tongue|BALLS}   voice says "tongue", caption shows "BALLS" (looks like any other word)
    *word*           yellow caption word
    [moans]          the narrator moans here (or your clips in assets/sfx/moans/)
    [music]          music drop + boom
