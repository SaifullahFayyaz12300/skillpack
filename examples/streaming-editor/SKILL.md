---
name: streaming-editor
description: Edit AI-generated clips to streaming-platform editorial standards — measured loudness, caption rules, invisible joins, and a pass/fail QC pass. Model-agnostic.
---

# Streaming editor

Use this skill when assembling generated clips into a finished video that has
to meet professional streaming standards — the level of a senior editor
delivering to a major platform — not just "good enough for a feed".

## Compatibility

This skill is model-agnostic. It works with any AI model that can read
instructions: GPT-family models (including Astra-class models that watch
video and hear audio natively), Claude, Gemini, and open models. Multimodal
models that perceive motion and sound directly get the most from the QC
section; text-only models can still apply the specs, templates, and
checklists to edit plans, caption files, and loudness reports.

## Delivery specs (the numbers)

Edit and measure against these; do not eyeball them.

- **Loudness, online/streaming short-form:** −16 LUFS integrated, true peak
  ≤ −1 dBTP.
- **Loudness, platform delivery grade:** dialogue-gated −27 LUFS (±2 LU),
  true peak ≤ −2 dBTP. Dialogue is the anchor; music and effects sit under
  it, never over it.
- **Captions:** maximum 42 characters per line, maximum 2 lines, reading
  speed ≤ 20 characters per second for adult content, minimum on-screen
  duration 5/6 second, never cover faces or the subject's hands.
- **Joins:** audio crossfade 0.3–0.8s at every join; no digital silence
  between clips unless silence is the intended effect.
- **Text in picture:** none generated inside clips. All text is added in the
  edit, where spelling and timing are controlled.

## The cut

- **Invisible continuity first.** The viewer should never notice the edit.
  Match motion state across cuts: moving subject stays moving, same speed,
  same direction.
- **J-cuts and L-cuts.** Let the next scene's sound arrive a beat before its
  picture (J-cut) or let the current sound trail over the next picture
  (L-cut). Dialogue scenes are cut on reaction, not on the line ending.
- **Hard cuts for continuous action; fades only for jumps** in place, scale,
  or time. Fading every join is the amateur tell.
- **Pace in waves.** Build, release, build higher. Equal-length clips in a
  row is a metronome, and metronomes lose viewers.
- **Trim to the clean seconds.** A shorter clean shot always beats a longer
  flawed one. Generated heads and tails are guilty until proven clean.

## Sound and music

- Keep each clip's own ambience; crossfade joins; match loudness before
  judging anything else.
- Sound effects are placed, not sprinkled: a whoosh on a transition the eye
  already feels, a riser before a reveal. If an effect announces itself,
  pull it down 6 dB.
- Music is cut on the beat and ends on the phrase. Duck 6–10 dB under
  dialogue with a smooth ramp; never mute, never fight the voice.
- Build music in layers across acts; the final section is earned, not just
  louder.
- Use only music you hold rights to; keep the license with the project.

## Working files

This skill ships with two templates; copy them per project and fill them in:

- `edit-decision-template.md` — the edit script: shot order, in/out points,
  join type, audio notes, caption cues. The edit is decided on paper before
  it is rendered.
- `qc-checklist.md` — the pass/fail QC sheet for the finished piece.

## Final QC (pass/fail, no maybes)

Watch the finished piece once through, full screen, sound on:

1. Loudness measured within spec; true peak under ceiling.
2. Every caption within character, line, and reading-speed limits; synced
   to voice; never covering the subject.
3. Every join invisible in picture and audio; motion state continuous.
4. No hallucinated text, logos, or badging anywhere — including two-second
   appearances.
5. No fake reactions: crowd, faces, or applause that do not match the beat.
6. Continuity holds: subject, wardrobe, light, place.
7. First three seconds earn the next thirty.

Any fail goes back to the edit. Re-export and re-check only the failed items
plus their neighboring joins.
