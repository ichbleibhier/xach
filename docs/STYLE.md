# Style bible (read by the scriptwriter; keep it short)

The format: a 3D "what happens if..." explainer short, 30-55 s, vertical, narrated fast, cut every 2-4 s, with
**absurd brainrot premises and crude, funny narration**. The science underneath is real; the premise and the
delivery are unhinged.

## Premise

- One absurd, specific, physical what-if: "What if you swallowed 500 pieces of gum", "What if you farted in space",
  "What if a mosquito drank Red Bull", "What if you ate only Takis for a month", "What if your skeleton left your body".
- Numbers make it funnier and more clickable: 500 pieces, 10,000 bees, one month, 3 seconds.
- A recurring dumb character helps (Kevin, Big Chungus 69, "this guy"): add it under `characters` and reuse it.
- Real outcome, stated plainly: the joke lands harder when the facts are right. No medical advice, no dares
  presented as safe, nothing that targets real private people.

## Script (beats)

- 4-6 beats, 100-150 words total (35-55 s at speed 1.15). One beat = one or two sentences = 2 shots.
- **Beat 1 is the hook (under 3 s of speech before the premise is clear)**: state the absurd premise as if it is
  happening right now. "This is Kevin, and Kevin just swallowed 500 pieces of gum."
- Every line opens the next question (the curiosity loop): "...and his stomach is like, what the hell is this." ->
  "Stomach acid attacks it. And does absolutely nothing." -> "But here's the problem..."
- Escalate: each beat worse or weirder than the last. Use "but", "and then", "here's the problem".
- Payoff in the last beat: the real outcome + one dumb closing joke. No "like and subscribe".
- Mark 1-3 punch words per beat with `*asterisks*`: they turn yellow in the captions.
- Write for the ear: short words, contractions, present tense, second person or the character. Spell numbers the
  way they should be said if Kokoro might misread them ("five hundred" is safer than "500" inside a sentence).

## Crude language dial (`"crude": 0-3` in beats.json, default 2)

| level | sounds like | platform note |
|---|---|---|
| 0 | clean, goofy ("his stomach is like, what is this") | safe everywhere |
| 1 | mild ("what the heck", "butt", "turd", "absolute idiot") | safe everywhere |
| 2 | crude ("what the hell", "pissed", "crap", "dumbass", toilet humour) | fine on TikTok/Shorts; keep strong swears out of the first 7 s |
| 3 | swearing ("what the f***") | YouTube limits ads if strong swears are in the first 7 s or frequent; set `"censor": "bleep"` |

Crude means funny-crude (toilet humour, insults aimed at the dumb character, deadpan reactions), not slurs or
anything hateful. `"censor": "captions"` masks swears on screen only; `"bleep"` also beeps the voice.

## Picture

- Soft clay-toy 3D (subsurface "clay"/"organ" materials), dark gradient studio backgrounds, coloured rim lights.
- Alternate wide (the character / the thing) with macro or cutaway (inside the body, inside the object).
- Every shot moves: camera push/orbit/tilt, plus at least one animated object. Mark the hit moments `"impact": true`
  (punch-in + shake + boom). Big moments: `text_slam` with the number or reaction word ("500", "BRUH", "NOPE").
- Keep the top 15% clear on beat 1 (the title sits there) and the area around 66% height clear (captions).

## Sound (automatic, see xach/sfx.py)

Whoosh on every cut, boom on impacts, pops/hits on animations; add 0-2 custom cues per beat with plain words
(`{"want": "a wet fart", "at": 0.5}`). Music: `playful` (pizzicato, best for brainrot), `dark`, `warm`, `chip`, or a
file. Voice: Kokoro `am_puck`/`am_michael` blend at speed 1.12-1.2 reads young, fast and casual.
