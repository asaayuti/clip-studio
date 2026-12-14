# clip-studio

Turn long videos (stream VODs, gameplay recordings, talk videos) into short,
social-ready vertical clips — fully local, CPU-only, no cloud service.

The pipeline finds the loud/funny/impactful moments, cuts them, optionally
reframes 16:9 → 9:16, and burns in word-by-word captions in the style of
Reels/TikTok. A local web dashboard sits on top of the CLI for tuning and
running jobs.

```
VOD → score moments → cut → reframe → caption → render → review
```

## How it works

Moments are scored with four adaptive signals. Each is normalised against a
rolling 5-minute baseline, so a loud section and a quiet section are judged
fairly against their own context.

| Signal | Weight | Catches |
|---|---|---|
| `onset` | 1.6 | sudden jumps — shouts, impacts, reactions |
| `talk` | 1.3 | mouth movement inside the facecam region |
| `chat` | 1.2 | spikes in messages per 10s (optional `--chat`) |
| `level` | 1.0 | generally loud sections |
| `cuts` | 0.6 | scene-change density |
| `motion` | 0.5 | frame motion (auto-bypassed on static video) |

`onset` is weighted highest on purpose: credits and long intros have high level
but low onset, so they no longer win.

## Requirements

- Python 3.12
- `ffmpeg` / `ffprobe` on `PATH`
- `yt-dlp` for URL input (installed from `pipeline/requirements.txt`)
- No GPU required — Whisper runs on CPU via `faster-whisper`

## Install

```bash
git clone <this-repo> clip-studio && cd clip-studio
uv venv --python 3.12
uv pip install --python .venv/bin/python -r pipeline/requirements.txt
# optional: face detection (YuNet) + OCR for cutscene filtering
uv pip install --python .venv/bin/python --no-deps -r pipeline/requirements-optional.txt
```

## Quick start

```bash
cd pipeline

# list candidate moments without encoding anything
../.venv/bin/python highlights.py video.mp4 --top 8 --dry-run

# review three frames per candidate before committing to a render
../.venv/bin/python highlights.py video.mp4 --top 8 --dry-run --contact-sheet

# export clips
../.venv/bin/python highlights.py video.mp4 --top 8

# vertical 9:16 + auto captions in Indonesian
../.venv/bin/python highlights.py video.mp4 --top 8 --vertical --captions --caption-lang id

# straight from YouTube, first 5 minutes only
../.venv/bin/python highlights.py "https://www.youtube.com/watch?v=XXXX" --limit 5 --top 3
```

Output lands in `clips/<name>_01.mp4`, … plus `manifest.json` (timestamps,
scores, signals, caption language, line counts) and `captions/*.ass|*.srt`.

Run `../.venv/bin/python highlights.py --help` for the full flag list, or read
[`pipeline/README.md`](pipeline/README.md) for every option with explanations,
including visual templates, facecam presets, and thumbnail styles.

## Local web dashboard

```bash
# from the repo root — FastAPI backend
uv pip install --python .venv/bin/python -r pipeline/requirements-web.txt
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765
```

```bash
# in another terminal — Next.js frontend
cd frontend
npm install
npm run dev
```

Open <http://127.0.0.1:3200>. API docs at <http://127.0.0.1:8765/docs>.
The dashboard is loopback-only and has no auth by design: it is a local tuning
tool, not a service. See [`frontend/README.md`](frontend/README.md) for LAN
access and known limitations.

## Project layout

```
frontend/   Next.js dashboard (tuning form, job monitor)
backend/    FastAPI API + single-worker job manager
pipeline/   Python modules, tests, benchmarks, docs, assets
clips/      rendered output (git-ignored)
output/     job output from the dashboard (git-ignored)
```

Key pipeline modules: `highlights.py` (CLI + scoring), `selection.py`,
`signals.py`, `render.py`, `caption.py`, `facecam.py`, `fetch.py`,
`live_clip.py`, `recaption.py`, `review.py`.

## Development

```bash
ruff check .
ruff format --check .
python -m unittest discover -s pipeline/tests -v
```

CI runs exactly the same three commands (see `.github/workflows/ci.yml`).

## License

MIT — see [LICENSE](LICENSE).
