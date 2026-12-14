"""Helper media/ffmpeg yang dipakai pipeline clip-studio."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=False, **kw)


def probe(path: Path) -> dict:
    out = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    if out.returncode != 0:
        raise SystemExit(f"ffprobe gagal: {out.stderr.decode(errors='replace')[:400]}")
    return json.loads(out.stdout)


def has_audio(info: dict) -> bool:
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def duration_of(info: dict) -> float:
    """Durasi format; fallback ke durasi stream kalau format 'N/A' atau 0."""
    raw = info.get("format", {}).get("duration")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 0.0
    if value > 0:
        return value
    for stream in info.get("streams", []):
        try:
            stream_value = float(stream.get("duration"))
        except (TypeError, ValueError):
            continue
        if stream_value > 0:
            return stream_value
    return 0.0


def even(value: int) -> int:
    """Turunkan ke bilangan genap; yuv420p/libx264 butuh dimensi genap."""
    return value - (value % 2)


def scale_rect(
    rect: tuple[int, int, int, int], scale: float
) -> tuple[int, int, int, int]:
    """Skala kotak (x,y,w,h) antar resolusi; dipakai proxy 240p <-> sumber 720p."""
    return tuple(max(0, int(round(v * scale))) for v in rect)  # type: ignore[return-value]


def filter_path(path: Path) -> str:
    """Escape path untuk nilai opsi filter ffmpeg (mis. fontsdir=)."""
    text = str(path)
    for char in ("\\", ":", "'", "[", "]", ";", ","):
        text = text.replace(char, "\\" + char)
    return text


def write_json_atomic(path: Path, data: dict) -> None:
    """Tulis JSON lewat file sementara + rename agar pembaca tidak melihat file setengah."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def make_poster(video: Path, at: float, out: Path) -> Path | None:
    """Ambil satu frame dari klip jadi poster JPEG.

    Seek dua tahap: fast seek ke 2 detik sebelum target, lalu seek akurat
    di output. Seek input saja bisa mendarat di keyframe sebelumnya dan
    menampilkan frame yang salah pada proxy/VOD ber-GOP panjang.
    """
    pre = max(0.0, at - 2.0)
    delta = max(0.0, at - pre)
    res = run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{pre:.3f}",
            "-i",
            str(video),
            "-ss",
            f"{delta:.3f}",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out),
        ]
    )
    return out if res.returncode == 0 and out.is_file() else None


def fps_of(info: dict) -> float:
    """Frame rate nominal video, fallback 30 fps."""
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    rate = v.get("r_frame_rate") or "30/1"
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den)
    except (ValueError, ZeroDivisionError):
        return 30.0
    return fps if 1.0 <= fps <= 121.0 else 30.0


def concat_quote(path: Path) -> str:
    """Path untuk file list concat demuxer (single quote di-escape)."""
    return "'" + str(path).replace("'", "'\\''") + "'"


def append_outro(
    clip_path: Path,
    outro_path: Path,
    crf: int,
    mute: bool = False,
) -> Path:
    """
    Tempel video outro (mis. template 3 detik) di akhir klip.

    Outro di-encode ulang dengan parameter yang sama dengan klip utama
    (resolusi, fps, codec, audio), lalu digabung pakai concat demuxer -c copy
    supaya klip utama tidak di-encode dua kali.
    """
    info = probe(clip_path)
    v = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "video"), None
    )
    if not v:
        raise SystemExit(f"outro: stream video tidak ada di {clip_path}")
    w, h = int(v["width"]), int(v["height"])
    fps = fps_of(info)
    base_audio = has_audio(info)
    astream = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {}
    )
    ar = int(astream.get("sample_rate") or 48000)
    ac = int(astream.get("channels") or 2)
    cl = "mono" if ac == 1 else "stereo"

    oinfo = probe(outro_path)
    odur = duration_of(oinfo)
    if odur <= 0:
        raise SystemExit(f"outro: durasi tidak terbaca dari {outro_path}")

    needs_silence = base_audio and (mute or not has_audio(oinfo))
    tmp = clip_path.with_name(clip_path.stem + ".outro.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(outro_path)]
    if needs_silence:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r={ar}:cl={cl}"]
    cmd += [
        "-vf",
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.3f}",
        "-map",
        "0:v",
    ]
    if base_audio:
        cmd += ["-map", "1:a" if needs_silence else "0:a"]
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", str(ar), "-ac", str(ac)]
    else:
        cmd += ["-an"]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-t",
        f"{odur:.3f}",
        str(tmp),
    ]
    res = run(cmd)
    if res.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            "outro: encode gagal: " + res.stderr.decode(errors="replace")[:400]
        )

    list_path = clip_path.with_name(clip_path.stem + ".concat.txt")
    final = clip_path.with_name(clip_path.stem + ".with-outro.mp4")
    list_path.write_text(
        f"file {concat_quote(clip_path)}\nfile {concat_quote(tmp)}\n",
        encoding="utf-8",
    )
    try:
        res = run(
            [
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
                str(final),
            ]
        )
        if res.returncode != 0:
            raise SystemExit(
                "outro: concat gagal: " + res.stderr.decode(errors="replace")[:400]
            )
        final.replace(clip_path)
    finally:
        tmp.unlink(missing_ok=True)
        list_path.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
    return clip_path
