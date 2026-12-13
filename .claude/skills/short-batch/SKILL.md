---
name: short-batch
description: Make several brainrot 3D shorts in one go - one idea pass, parallel scripts, then sequential GPU renders. Use for /short-batch <n> [theme].
model: haiku
---
# /short-batch <n> [theme]

1. `idea-scout` once for 2n premises (with the theme). Show them; the user picks n (one question).
2. Start n `scriptwriter` agents **in parallel** (one per premise, distinct slugs).
3. Show all narrations together. Gate: one approval for the batch (user may drop or edit some).
4. Render one after another in ONE background command (the GPU does one at a time):
   `python -m xach render projects/<a> && python -m xach render projects/<b> && ...`
   (preview + qa-reviewer per video only if the user asked for checks; otherwise rely on the final QA).
5. `qa-reviewer` on each final sheet; one `shot-fixer` round at most per video.
6. Report a table: slug, length, LUFS, path, one-line caption.
