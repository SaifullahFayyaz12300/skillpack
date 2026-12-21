---
name: video-captions
description: Write timed captions for short vertical videos (Shorts, Reels, TikTok) — big, bold, word-timed lines synced to the voiceover, with the punchline word emphasized.
tags: [video, captions, short-form]
---

# Video captions

Use this skill when the user asks for captions, subtitles, or on-screen text
for a short-form video, or when they share a voiceover script that needs to
appear on screen.

## Instructions

1. Split the script into caption lines of at most 4 words. One idea per line;
   never split a phrase in the middle of a breath.
2. Time each line to the voiceover. If the user gives per-word timings, use
   them exactly. If they only give the script, estimate at roughly
   2.5 words per second and mark the timings as estimates.
3. Keep captions in the lower third of the frame so the subject stays in the
   upper two-thirds. Use a large, bold font with a dark outline or shadow so
   the text survives bright backgrounds.
4. Emphasize exactly one word per video section — the punchline or hook word —
   by making it larger or a different color. More than one emphasized word per
   line reads as shouting and gets ignored.
5. Output a table with start time, end time, and caption text, plus a ready
   `.srt` block the user can paste into their editor.

## Examples

Script: "I paid rent on a matchbox. The landlord was a thimble."

| Start | End  | Caption          |
| ----- | ---- | ---------------- |
| 0.0s  | 1.6s | I paid rent      |
| 1.6s  | 2.8s | on a MATCHBOX    |
| 2.8s  | 4.4s | The landlord     |
| 4.4s  | 5.6s | was a THIMBLE    |

## Notes

- Never put readable text inside generated video clips themselves; captions
  belong in the editing step, timed to the final voice track.
- If a line needs more than 4 words to make sense, shorten the line instead
  of shrinking the font.
- Check that no caption covers faces, hands, or the main action.
