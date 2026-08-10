# RegLineage terminal recording assets

These files come from one verified, silent terminal capture of the frozen public commit
`9324bb10a7b4f9ee407ff5057e9ca028bc7b18a2`. They are presentation assets, not new runtime evidence.

The lightweight GIF is committed for the README. Raw MOV/MP4 sources stay local and are ignored to keep the repository small.

## Best starting point

Use `reglineage-terminal-proof-loop.gif` for the Kassi-style terminal animation. It is a 19-second,
10-keyframe loop made from the real master recording. It compresses the same completed run into a
progressive visual replay and holds the final restoration proof for five seconds.

Use the MP4 files when the slide editor needs trimming, autoplay controls, or sharper text. They are
silent H.264, 1920×1080 clips, ready for PowerPoint or upload to Google Drive for Google Slides.

## Asset map

| File | Length | Use on the slide | Narration anchor |
|---|---:|---|---|
| `00-reglineage-demo-master.mov` | 2:40 | Source archive only | Full terminal story; trim rather than rerecord |
| `01-public-context.mp4` | 15.25s | Setup / source proof | Exact public SHA and checksum-bound January 2024 historical replay |
| `02-rehearsal-start.mp4` | 5.25s | Real execution begins | The 22-step governed rehearsal is actually launched |
| `03-rehearsal-complete.mp4` | 4s | Transition after execution | The run completed and wrote evidence outside the repository |
| `04-governance-change.mp4` | 14s | Detection / restriction | Injected change, observed bounded poll, 22 steps, 21 tools, unaffected overall tool still active |
| `05-approval-boundaries.mp4` | 14s | Repair controls | Separate repair and publication approvals, quarantine, fresh readback, old tool superseded |
| `06-fresh-client.mp4` | 14s | Durability / discovery | Fresh official-SDK STDIO process discovers the repaired active tools |
| `07-governed-aggregate.mp4` | 15s | Result | Registered borough-v2 aggregate returns eight borough rows, not arbitrary SQL |
| `08-restoration.mp4` | 10s | Close / limits | PASS, no replay network use, restoration receipt, and bounded claims |

## Recommended deck sequence

For a short deck, use only four clips:

1. `01-public-context.mp4`
2. `04-governance-change.mp4`
3. `05-approval-boundaries.mp4`
4. `07-governed-aggregate.mp4`

Use `08-restoration.mp4` on the final technical slide if there is room. Use the GIF instead of those
clips when one looping hero visual is enough.

## Editor settings

- PowerPoint: Insert → Video → This Device, then set Start to **Automatically** and enable **Loop
  until Stopped** only for a background proof loop. Use Trim Video for shorter holds.
- Google Slides: upload MP4 files to Google Drive, insert them as Drive videos, and set playback to
  start automatically. Insert the GIF as an image.
- Preserve the 16:9 aspect ratio. Cropping the Terminal title bar is safe; do not crop evidence labels
  or values.
- The assets are silent so live narration or a recorded voiceover can explain meaning without
  competing terminal audio.

## Claim boundary

Describe this as a checksum-verified historical replay, an injected governance event observed by
bounded complete-snapshot polling, a strict local adapter, and a fresh client-neutral STDIO protocol
test. Do not call it current traffic, CDC, live GMS, authenticated identity, legal compliance,
autonomous approval, self-healing, tamper-proof storage, or a production deployment.

The GIF is a time-compressed replay of keyframes from the same real run. Do not describe its timing as
the live wall-clock execution speed.

## Prompt for another slideshow agent

> Use the assets in `docs/submission/captures/`. Prefer the terminal proof-loop GIF as the hero visual
> and MP4 clips 04, 05, and 07 on technical slides. Preserve aspect ratio and evidence text. Do not
> alter labels or claim named-client MCP invocation; `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` is the
> supported wording.

Master SHA-256:
`23e327d6b2479d05b49dd3c5b544d4ffc9eeadc2d676bbcafdd81faac3da3509`
