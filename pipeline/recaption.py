#!/usr/bin/env python3
"""
recaption.py — edit SRT lalu burn ulang ke klip tanpa transkripsi.

Contoh:
  python recaption.py clip.mp4 --srt clip.srt --edit
  python recaption.py clip.mp4 --srt clip.srt --style bold --out clip-baru.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

import caption
import templates
from media import filter_path


def _probe(path: Path) -> tuple[int, int, bool]:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
    )
    if res.returncode != 0:
        raise SystemExit(f"ffprobe gagal: {res.stderr.decode(errors='replace')[:300]}")
    info = json.loads(res.stdout)
    video = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    if video is None:
        raise SystemExit("file tidak punya stream video")
    return (
        int(video["width"]),
        int(video["height"]),
        any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
    )


def style_options(
    style: str, box: bool | None, uppercase: bool | None
) -> tuple[bool, bool]:
    """Ikuti default CAPTION_STYLES kalau opsi tidak diberikan eksplisit."""
    cfg = caption.CAPTION_STYLES[style]
    return (
        cfg["box"] if box is None else box,
        cfg["uppercase"] if uppercase is None else uppercase,
    )


def editor_command() -> list[str]:
    value = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "vi"
    return shlex.split(value) or ["vi"]


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("clip", type=Path)
    ap.add_argument("--srt", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument(
        "--style",
        choices=tuple(caption.CAPTION_STYLES),
        default="default",
    )
    ap.add_argument(
        "--animation",
        choices=("fade", "pop", "none"),
        default="fade",
    )
    ap.add_argument("--pos", choices=("bottom", "top", "seam"), default="bottom")
    ap.add_argument(
        "--seam",
        type=float,
        default=0.5,
        metavar="F",
        help="posisi seam 0-1 kalau --pos seam (default 0.5)",
    )
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument(
        "--box",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="plat latar caption; default mengikuti --style",
    )
    ap.add_argument(
        "--uppercase",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="kapital caption; default mengikuti --style",
    )
    ap.add_argument(
        "--edit",
        action="store_true",
        help="buka SRT di $EDITOR sebelum burn",
    )
    args = ap.parse_args()

    clip = args.clip.expanduser().resolve()
    srt = args.srt.expanduser().resolve()
    if not clip.is_file():
        raise SystemExit(f"klip tidak ada: {clip}")
    if not srt.is_file():
        raise SystemExit(f"SRT tidak ada: {srt}")

    if args.edit:
        result = subprocess.run([*editor_command(), str(srt)])
        if result.returncode != 0:
            raise SystemExit("editor keluar dengan error")

    chunks = caption.parse_srt(srt)
    if not chunks:
        raise SystemExit(f"SRT kosong/tidak valid: {srt}")

    box, uppercase = style_options(args.style, args.box, args.uppercase)
    width, height, has_audio = _probe(clip)
    out = (
        args.out.expanduser().resolve()
        if args.out
        else clip.with_name(clip.stem + ".recaptioned.mp4")
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="clip-recaption-") as folder:
        work = Path(folder)
        ass = work / "captions.ass"
        caption.build_ass(
            chunks,
            width,
            height,
            ass,
            uppercase=uppercase,
            pos=args.pos,
            box=box,
            seam=args.seam,
            style=args.style,
            animation=args.animation,
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(clip),
            "-vf",
            f"subtitles={ass.name}:fontsdir={filter_path(templates.FONT_DIR)}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(args.crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
        ]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "160k"]
        else:
            cmd += ["-an"]
        cmd.append(str(out))
        res = subprocess.run(cmd, cwd=work, capture_output=True)
        if res.returncode != 0:
            raise SystemExit(
                "gagal burn caption: " + res.stderr.decode(errors="replace")[:500]
            )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
