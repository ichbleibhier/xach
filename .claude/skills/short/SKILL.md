---
name: short
description: Make one absurd 3D brainrot explainer short (TikTok/YouTube Shorts) end to end on this PC - premise, script, Blender render, voice, sfx, captions, final MP4. Use for /short <idea> or any request to make a video.
model: haiku
---
# /short <idea or "surprise me">

You are the cheap orchestrator. Delegate thinking to agents; run the CLI yourself; never read Python source,
rendered frames or WAVs. Keep replies to the user short.

1. **Premise.** If the user gave no clear what-if, use the `idea-scout` agent and let the user pick (one question).
2. **Script.** Use the `scriptwriter` agent (Sonnet) with: the premise, a slug, crude level (default 2) and
   censor (default "captions"). Show the user the narration lines it returns. **Gate: wait for "ok" or edits.**
   Small wording edits: make them yourself in beats.json, then `python -m xach check projects/<slug>`.
3. **Preview.** `python -m xach preview projects/<slug>` (draft stills, about 1 min on the GPU). Then use the
   `qa-reviewer` agent on `build/qa/preview_sheet.jpg`. If it lists problems, use `shot-fixer` once and preview
   only those shots (`--only`). Do not loop more than twice; show the sheet to the user if still unsure.
4. **Render.** `python -m xach render projects/<slug>` in the background (final 1080x1920; EEVEE on the RTX GPU).
   It caches, so a re-run only redoes what changed.
5. **Check.** `qa-reviewer` on `build/qa/final_sheet.jpg` + `build/qa/qa.json`. Fix with `shot-fixer` +
   `render --only <ids>` if needed.
6. **Deliver**: the path `projects/<slug>/final.mp4`, its length and loudness from the last qa line, and a
   ready-to-paste caption + 3-5 hashtags (write these yourself, one line each).

Errors: if a command fails, read its last lines and try one obvious fix (missing tool -> `python -m xach doctor`).
If it still fails, hand the error to the `fixer` agent (Opus). Never use Opus for anything else.
