#!/usr/bin/env python3
"""
bench_edit.py — benchmark "skill video editor" gaya Kreatorlab/Voynan.

Tujuan: mengukur berapa usaha sebenarnya untuk menghasilkan edit talking-head
bergaya: jump cut, subtitle per kata, grade, zoom, dan hook title.

Bukan produk. Ini alat ukur. Output ke bench/out/, tidak menyentuh clips/.

Contoh:
  .venv/bin/python bench/bench_edit.py ../samples/speech-id.mp4 --style clean
  .venv/bin/python bench/bench_edit.py ../samples/speech-id.mp4 --style impact
"""

from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import caption  # noqa: E402

FONT_DIR = ROOT / "assets" / "fonts"


def ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def esc(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", "\\N")
    )


# ------------------------------------------------------------------ cut plan


def speech_spans(words: list[caption.Word], gap: float = 0.55, pad: float = 0.12):
    """Gabungkan kata jadi rentang bicara; jeda > gap akan dipotong."""
    if not words:
        return []
    spans: list[list[float]] = [[words[0].start, words[0].end]]
    for w in words[1:]:
        if w.start - spans[-1][1] > gap:
            spans.append([w.start, w.end])
        else:
            spans[-1][1] = max(spans[-1][1], w.end)
    return [(max(0.0, a - pad), b + pad) for a, b in spans]


def remap_words(words: list[caption.Word], spans):
    """Buang kata di luar rentang, lalu geser waktunya ke timeline hasil cut."""
    out: list[caption.Word] = []
    cursor = 0.0
    for a, b in spans:
        for w in words:
            mid = (w.start + w.end) / 2
            if a <= mid <= b:
                out.append(
                    caption.Word(
                        cursor + max(0.0, w.start - a),
                        cursor + max(0.0, min(w.end, b) - a),
                        w.text,
                    )
                )
        cursor += b - a
    return out, cursor


# ------------------------------------------------------------------ subtitles


def build_ass(
    chunks: list[list[caption.Word]],
    width: int,
    height: int,
    out: Path,
    style: str,
) -> Path:
    if style == "impact":
        font, fs, outline, shadow, border = "Anton", 78, 6, 2, 1
        align, margin_v = 5, 0
        uppercase = True
        active = r"{\c&H002EE6FF&}"  # kuning-oranye (BBGGRR)
        y = int(height * 0.60)
        hook = True
    else:
        font, fs, outline, shadow, border = "Inter", 50, 3, 0, 1
        align, margin_v = 2, int(height * 0.18)
        uppercase = False
        active = r"{\c&H0033E1FF&}"
        y = 0
        hook = False

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{font},{fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,{border},{outline},{shadow},{align},"
        f"{int(width * 0.06)},{int(width * 0.06)},{margin_v},1",
        f"Style: Hook,Anton,{int(fs * 0.78)},&H0000D7FF,&H0000D7FF,&H00000000,"
        f"&H80000000,-1,0,0,0,100,100,1,0,1,6,2,5,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]

    white = r"{\c&H00FFFFFF&}"

    if hook:
        lines.append(
            f"Dialogue: 0,{ts(0)},{ts(2.2)},Hook,,0,0,0,,"
            r"{\fad(120,120)\pos(360,170)}MOMEN GILA"
        )

    for idx, chunk in enumerate(chunks):
        next_start = chunks[idx + 1][0].start if idx + 1 < len(chunks) else None
        texts = [w.text.upper() if uppercase else w.text for w in chunk]
        ends = [c.start for c in chunk[1:]] + [chunk[-1].end + 0.22]
        if next_start is not None:
            ends[-1] = min(ends[-1], next_start)

        for i in range(len(chunk)):
            parts = []
            for j, txt in enumerate(texts):
                parts.append(f"{active}{esc(txt)}{white}" if j == i else esc(txt))
            text = " ".join(parts)
            start = chunk[i].start
            end = max(ends[i], start + 0.12)
            pos = f"\\pos({width // 2},{y})" if y else ""
            lines.append(
                f"Dialogue: 0,{ts(start)},{ts(end)},Cap,,0,0,0,,"
                f"{{\\fad(40,40){pos}}}{text}"
            )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# ------------------------------------------------------------------ render


def render(
    src: Path,
    out: Path,
    ass: Path,
    spans,
    duration: float,
    width: int,
    height: int,
    fps: int,
    style: str,
    threads: int,
    offset: float = 0.0,
) -> None:
    n = len(spans)
    filters = []
    for i, (a, b) in enumerate(spans):
        a += offset
        b += offset
        filters.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
        filters.append(
            f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]"
        )
    concat_in = "".join(f"[v{i}][a{i}]" for i in range(n))
    filters.append(f"{concat_in}concat=n={n}:v=1:a=1[vc][ac]")

    grade = "eq=contrast=1.06:saturation=1.08:brightness=0.01"
    if style == "impact":
        grade += ",vignette=PI/5"

    filters.append(
        f"[vc]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps},{grade},"
        f"ass=filename={ass}:fontsdir={FONT_DIR}[v]"
    )
    filters.append(
        "[ac]highpass=f=80,acompressor=threshold=-18dB:ratio=3:attack=5:"
        "release=120,loudnorm=I=-16:TP=-1.5:LRA=11[a]"
    )

    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-i",
        str(src),
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-threads",
        str(threads),
        str(out),
    ]
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    t0 = time.time()
    res = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.time() - t0
    after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    if res.returncode != 0:
        print(res.stderr[-4000:], file=sys.stderr)
        raise SystemExit(f"ffmpeg gagal ({res.returncode})")
    print(
        f"  render {style}: {elapsed:.1f}s, ffmpeg peak RSS "
        f"{max(after, before) / 1024:.0f} MB, {out.stat().st_size / 1e6:.1f} MB"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("--style", choices=["clean", "impact", "both"], default="both")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--dur", type=float, default=18.0)
    ap.add_argument("--width", type=int, default=720)
    ap.add_argument("--height", type=int, default=1280)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--model", default="small")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--outdir", type=Path, default=Path(__file__).parent / "out")
    args = ap.parse_args()

    args.outdir.mkdir(parents=True, exist_ok=True)
    work = args.outdir / "_work"
    work.mkdir(exist_ok=True)

    t0 = time.time()
    wav = work / "clip.wav"
    if not caption.extract_wav(args.src, wav, start=args.start, dur=args.dur):
        raise SystemExit("gagal ambil audio")
    words, lang = caption.transcribe(wav, lang="id", model_size=args.model, nsp=0.6)
    if len(words) < 2:
        raise SystemExit("tidak ada speech yang cukup")
    print(f"transkrip: {len(words)} kata, bahasa={lang}, {time.time() - t0:.1f}s")

    spans = speech_spans(words)
    remapped, duration = remap_words(words, spans)
    print(
        f"cut: {len(spans)} segmen, {duration:.1f}s "
        f"(dari {args.dur:.1f}s, hemat {args.dur - duration:.1f}s)"
    )

    styles = ["clean", "impact"] if args.style == "both" else [args.style]
    metrics = {
        "src": str(args.src),
        "model": args.model,
        "lang": lang,
        "words": len(words),
        "segments": len(spans),
        "source_dur": args.dur,
        "output_dur": round(duration, 2),
        "styles": {},
    }

    for style in styles:
        max_words = 2 if style == "impact" else 4
        max_chars = 12 if style == "impact" else 18
        chunks = caption.chunk_words(
            remapped, max_words=max_words, max_chars=max_chars, max_dur=1.6
        )
        ass = work / f"{style}.ass"
        build_ass(chunks, args.width, args.height, ass, style)
        out = args.outdir / f"{args.src.stem}-{style}.mp4"
        t1 = time.time()
        render(
            args.src,
            out,
            ass,
            spans,
            duration,
            args.width,
            args.height,
            args.fps,
            style,
            args.threads,
            offset=args.start,
        )
        metrics["styles"][style] = {
            "file": str(out),
            "seconds": round(time.time() - t1, 1),
            "chunks": len(chunks),
            "size_mb": round(out.stat().st_size / 1e6, 2),
        }

    metrics["total_seconds"] = round(time.time() - t0, 1)
    metrics["py_peak_rss_mb"] = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    )
    (args.outdir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
