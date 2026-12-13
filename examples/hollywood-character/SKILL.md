---
name: hollywood-character
description: Give an AI-generated character Hollywood-level life and believable performance across short generated clips.
---

# Hollywood character

Use this skill when generating or directing a recurring character in AI video —
a presenter, a mascot, a fictional host — especially across many short clips
that must feel like one continuous performance.

## Lock the identity first

Before generating anything, write an identity lock and reuse it verbatim in
every prompt:

- Face, hair, age, build — specific, not generic ("ginger quiff, round face,
  early thirties", not "a man").
- Wardrobe — exact garments and colors; the same outfit every clip unless the
  story changes it on purpose.
- Voice — tone, pace, accent; keep the same voice model/settings throughout.
- Set — the character's home environment, described identically each time.

Never paraphrase the lock between clips. Small wording changes drift the face.

## Performance rules

- **Restraint reads as real.** Big expressions, wide gestures, and constant
  smiling read as fake acting. Ask for small, specific beats: a pause before
  the punchline, a glance aside, a half-smile.
- **One action per clip.** A generated clip survives one clear action. Two or
  three actions in ten seconds produces mush. Chain clips instead.
- **Medium-wide framing.** Keep the character wide enough that hands and face
  are not in close-up; close-ups are where generated acting falls apart.
- **No prop handling.** Characters should not pick up, grip, or hand over
  objects — fingers and contact physics fail. Pre-place the prop in the scene
  and have the character point at it, tap it, or react to it.
- **Constant light.** Lighting must not change inside a clip. State it in the
  prompt; a light shift mid-clip breaks the illusion instantly.
- **Crowds stay hidden.** If there is an audience, show backs and silhouettes
  and carry the reaction in audio (laughter, applause). Generated crowd faces
  reacting in sync look fake, and a crowd that appears mid-video after an
  empty start is worse.

## Directing a scene

1. Write the beat sheet: setup, build, punchline/payoff — one clip each.
2. Generate from a locked reference still of the character where the tool
   allows it; animate the still rather than regenerating from text.
3. Chain clips by end-frame: the last frame of clip N is the starting
   reference for clip N+1, so pose, light, and set carry over.
4. Review each clip against the identity lock before accepting it. Reject
   drift early; do not try to fix a drifted face in the edit.

## Common failures to reject on sight

- Face or hairstyle changes between clips.
- Wardrobe color shifts under different light.
- Hands merging with props, extra fingers in close-up.
- Exaggerated "acting" — mugging, over-gesturing, frozen grin.
- Readable text appearing on clothing, signs, or props that should be blank.
