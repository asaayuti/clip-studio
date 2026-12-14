#!/usr/bin/env python3
"""
live_clip.py — potong momen ramai dari stream berjalan (audio-only trigger).

Cara kerja:
  1. ffmpeg merekam stream ke segmen TS pendek di buffer sementara.
  2. Tiap segmen dianalisis loudness-nya (volumedetect).
  3. Lonjakan di atas baseline memicu klip: pre-roll + post-roll segmen
     digabung menjadi MP4.
  4. Buffer dibersihkan, klip disimpan ke folder output.

Contoh:
  python live_clip.py "https://...m3u8" -o clips/live --max-clips 3
  python live_clip.py video.mp4 --realtime --duration 60 -o /tmp/live
"""

from __future__ import annotations

import argparse
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from media import concat_quote

SEG_RE = re.compile(r"seg_(\d{6})\.ts$")
MEAN_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")


def _segments(folder: Path) -> dict[int, Path]:
    found: dict[int, Path] = {}
    for path in folder.glob("seg_*.ts"):
        match = SEG_RE.search(path.name)
        if match:
            found[int(match.group(1))] = path
    return found


def _level(path: Path) -> float:
    """Rata-rata loudness satu segmen; -90 kalau tidak ada audio."""
    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "info",
            "-i",
            str(path),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
    )
    text = (res.stderr or b"").decode(errors="replace")
    match = MEAN_RE.search(text)
    return float(match.group(1)) if match else -90.0


def _has_audio(path: Path) -> bool:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    return bool(res.stdout.strip())


def _concat(segs: list[Path], out: Path, list_path: Path) -> bool:
    list_path.write_text(
        "".join(f"file {concat_quote(path)}\n" for path in segs),
        encoding="utf-8",
    )
    copy_cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
    ]
    if segs and _has_audio(segs[0]):
        copy_cmd += ["-bsf:a", "aac_adtstoasc"]
    copy_cmd.append(str(out))
    if subprocess.run(copy_cmd).returncode == 0 and out.is_file():
        return True
    # fallback: encode ulang kalau codec TS tidak cocok dengan MP4
    encode_cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_path),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    return subprocess.run(encode_cmd).returncode == 0 and out.is_file()


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("source", help="URL HLS/RTMP atau file lokal")
    ap.add_argument("-o", "--out", type=Path, default=Path("clips/live"))
    ap.add_argument("--segment", type=float, default=2.0, help="detik per segmen")
    ap.add_argument("--pre", type=float, default=6.0, help="detik pre-roll")
    ap.add_argument("--post", type=float, default=10.0, help="detik post-roll")
    ap.add_argument("--cooldown", type=float, default=20.0)
    ap.add_argument("--threshold-db", type=float, default=8.0)
    ap.add_argument("--max-clips", type=int, default=3, help="0 = tanpa batas")
    ap.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="stop setelah N detik; 0 = selamanya",
    )
    ap.add_argument(
        "--realtime", action="store_true", help="perlambat file lokal seperti live"
    )
    ap.add_argument(
        "--reencode",
        action="store_true",
        help="encode ulang segmen dan paksa keyframe tiap segmen",
    )
    ap.add_argument("--keep-buffer", action="store_true")
    args = ap.parse_args()

    if args.segment < 0.5:
        raise SystemExit("--segment minimal 0.5 detik")
    if args.pre < 0 or args.post < 0:
        raise SystemExit("--pre/--post tidak boleh negatif")
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg tidak ada di PATH")

    args.out.mkdir(parents=True, exist_ok=True)
    buffer = Path(tempfile.mkdtemp(prefix=".live-", dir=args.out))
    cmd = ["ffmpeg", "-y", "-v", "warning"]
    if args.realtime:
        cmd += ["-re"]
    cmd += [
        "-i",
        args.source,
        "-map",
        "0:v:0?",
        "-map",
        "0:a:0?",
    ]
    if args.reencode:
        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{args.segment:g})",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
        ]
    else:
        cmd += ["-c", "copy"]
    cmd += [
        "-f",
        "segment",
        "-segment_time",
        f"{args.segment:.3f}",
        "-reset_timestamps",
        "1",
        "-segment_format",
        "mpegts",
        str(buffer / "seg_%06d.ts"),
    ]

    print(f"live: {args.source}")
    print(f"buffer: {buffer}")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    levels: deque[float] = deque(maxlen=60)
    analyzed: set[int] = set()
    started = time.monotonic()
    next_allowed = 0
    clips = 0
    stop = False
    try:
        while True:
            finished = proc.poll() is not None
            timed_out = bool(
                args.duration and time.monotonic() - started >= args.duration
            )
            found = _segments(buffer)
            numbers = sorted(found)
            # Saat recorder masih jalan, segmen terakhir mungkin masih ditulis.
            ready = numbers if finished else (numbers[:-1] if numbers else [])
            if not ready and (finished or timed_out):
                break
            for number in ready:
                if number in analyzed:
                    continue
                analyzed.add(number)
                level = _level(found[number])
                levels.append(level)
                baseline = (
                    sorted(levels)[len(levels) // 2] if len(levels) >= 3 else level
                )
                if (
                    number >= next_allowed
                    and len(levels) >= 3
                    and level > baseline + args.threshold_db
                ):
                    start = max(0, number - math.ceil(args.pre / args.segment))
                    end = number + math.ceil(args.post / args.segment)
                    print(
                        f"trigger {number:06d}: {level:.1f} dB "
                        f"(baseline {baseline:.1f}) -> segmen {start}-{end}"
                    )
                    deadline = time.monotonic() + (args.post + args.segment * 3)
                    while time.monotonic() < deadline:
                        have = _segments(buffer)
                        # butuh segmen setelah post-roll agar post-roll tertutup
                        if all(i in have for i in range(start, end + 2)):
                            break
                        if proc.poll() is not None:
                            break
                        time.sleep(0.25)
                    have = _segments(buffer)
                    recorder_done = proc.poll() is not None
                    if have and not recorder_done:
                        # segmen terakhir bisa masih ditulis; jangan di-concat
                        end = min(end, max(have) - 1)
                    segs = [have[i] for i in range(start, end + 1) if i in have]
                    if segs:
                        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                        out = args.out / f"live_{stamp}_{clips + 1:03d}.mp4"
                        if _concat(segs, out, buffer / "concat.txt"):
                            clips += 1
                            print(f"  simpan {out}")
                        else:
                            print("  gagal menyusun klip", file=sys.stderr)
                    next_allowed = end + math.ceil(args.cooldown / args.segment)
                    if args.max_clips and clips >= args.max_clips:
                        stop = True
                        break
            if stop or finished or timed_out:
                break
            time.sleep(0.25)
    except KeyboardInterrupt:
        print("\nberhenti oleh user")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not args.keep_buffer:
            shutil.rmtree(buffer, ignore_errors=True)
        else:
            print(f"buffer disimpan: {buffer}")
    print(f"selesai: {clips} klip di {args.out}")
    return 0 if clips else 1


if __name__ == "__main__":
    sys.exit(main())
