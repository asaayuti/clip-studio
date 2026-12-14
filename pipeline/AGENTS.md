# clip-studio — working rules

## Repo layout

```
clip-studio/
  frontend/   Next.js dashboard
  backend/    FastAPI API + job manager
  pipeline/   Python modules, tests, bench, docs, scripts, assets, requirements
  .venv/      virtualenv at the repo root (used by every part)
  clips/ samples/   output & samples (stay at the root)
```

- Every command in this file is written **from inside `pipeline/`** (`cd pipeline`),
  because the modules and `assets/` live there. The venv stays at the root:
  `../.venv/bin/python`.
- From the repo root, run `.venv/bin/python pipeline/highlights.py ...` and refer
  to assets as `pipeline/assets/...`.
- Backend: `.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765`.
  It runs the pipeline with cwd `pipeline/` and still writes output to
  `clips/web/`.

## Clarify before executing

- **If an instruction is ambiguous or can be read more than one way, ask through
  the `question` tool first** — do not guess and start editing code.
- If the user already mentioned a specific object in the previous message,
  make sure the change targets that object, not a broader area.

## Commits

- **Commit after every finished change.** Once the relevant tests/lint pass,
  commit immediately instead of stacking changes in the working tree. Stage the
  changed files explicitly and leave unrelated files or folders alone.

## Output per channel

- Clips are stored per channel: `clips/<channel>/<stream>/<variant>/`.
- One stream = one folder, named after a slug of the live title (lowercase,
  non-alphanumerics become `-`). Runs go into a subfolder: `main`, `2`, `3`, or
  a label (`full`, `clip8-dark`, `30s`).
- Keep channel folder names free of spaces so paths stay shell-safe.

## Referencing files in answers (OpenCode Desktop)

- Put the **absolute path** in inline code, **one path per line**, not inside a
  bullet list/table/tree, and no other text on that line.
- Verified working format: label on its own line, absolute path on the next
  line, spec on the line after. Example:

  **Clip 01**
  `/absolute/path/to/clips/<channel>/<stream>/<clip>.mp4`

  1080x1920 · 19 seconds · 10 MB
- Verify with `browser.tabs.open({ path })`; `shown: "file"` means the path
  resolved. Never rely on a bare filename.

## Pipeline tips

- Check one frame first whenever the stream layout changes.
- `--contact-sheet --dry-run` writes `contact-sheet.jpg` with three frames per
  candidate; use it before encoding, especially when top candidates are
  menus/transitions/dark scenes.
- `--include "START-END,..."` skips scoring and filters; use it to re-render old
  timestamps or manually picked moments from a contact sheet.
- Mixed durations: `--duration-plan "4x15-30,3x30-60,3x60-120"` — clip count per
  group × min-max seconds; the total must equal `--top`. The pipeline picks the
  longest group first so long windows do not run out of candidates.
- If a render fails (captions covering a face, cropped facecam, watermark over
  the screen, or yt-dlp blocked by YouTube), read `docs/troubleshooting.md`
  before changing flags.
- `--captions` also writes `.srt` into `captions/`. `--snap-sentences` shifts
  clip boundaries to the nearest sentence (Whisper). `--poster` saves
  `<clip>.poster.jpg`.
- Whisper results per window are cached in `~/.cache/clip-studio/asr/`; re-running
  the same clip does not re-transcribe. `--no-cache` forces it.
- Caption defaults: no background plate (`--no-caption-box`) unless the user asks
  for it. Styles: `--caption-style default|bold|boxed|clean|neon|retro`,
  `--caption-animation fade|pop|none`.
- `recaption.py clip.mp4 --srt captions/clip.srt --edit` edits and re-burns
  without transcribing again.
- Live clipping (proof of concept):
  `live_clip.py "URL" -o clips/live --max-clips 3`. Audio-only trigger, no chat
  signal, and segment boundaries follow stream keyframes; use `--reencode` when
  the GOP is long.
- `--layout single --vertical --reframe face` tracks the face with YuNet to crop
  around it.
- `--caption-ocr` uses RapidOCR/PaddleOCR via ONNX to confirm on-screen game
  subtitles are real text. Only relevant with `--caption-source streamer`.
- `--thumbnail` builds `impact|banner|minimal|boxed|neon` thumbnails;
  `--post-auto` writes captions from title/hook/SRT/source name.

## Visual templates (choose before clipping)

```bash
../.venv/bin/python highlights.py --list-templates
```

- `--template banner --title "TITLE 😭"` → 1080x1350 (4:5), white bar + capital
  title + emoji, facecam top-left.
- `--template hookbox --hook $'line one\nline **two**' --tag YOURTAG`
  → 1080x1920 (9:16), facecam strip on top, hook box + tag for 3 seconds.
- `**word**` = red; `\n` or `|` = new line.
- A template replaces `--layout`; `--vertical` is ignored when the template
  canvas is not 9:16.
- `hookbox` requires a facecam (`--facecam x,y,w,h` if the preset fails).
- Preview: `assets/templates/banner.jpg`, `assets/templates/hookbox.jpg`.

## Private setup

Campaign-specific presets, channel IDs, folder rules, and automation notes live
in `pipeline/AGENTS.local.md`, which is **not** committed. Keep personal and
campaign details there, not in this file.
