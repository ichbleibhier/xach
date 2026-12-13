# Working rules (keep Claude usage low)

- Python does the mechanical work for free: `python -m xach ...` (see README). Never re-implement steps by hand.
- Model routing: orchestration and QA on Haiku (`/short` skill, `qa-reviewer`, `shot-fixer`, `idea-scout`),
  scripts on Sonnet (`scriptwriter`), Opus only via the `fixer` agent for crashes a cheap attempt could not fix.
- Look only at contact sheets (`build/qa/*_sheet.jpg`), never individual frames; don't read xach/*.py unless debugging.
- Re-render only what changed: `--only b2a,b3b`. Long renders go in the background.
- **Show the user preview stills and wait for approval before committing anything.**
- Visual target: realistic humans (MPFB characters, `character_*` templates), Poly Haven HDRI/textures, cyan studio
  backgrounds; the mannequin is only a placeholder.
