"""Render/export klip: layout, caption, watermark, overlay, dan ffmpeg graph."""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path

import caption
from facecam import detect_face_track, face_crop_expression
from media import even, filter_path, run
from selection import Clip

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
_UNSAFE_ASS_STEM = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_caption_stem(stem: str) -> str:
    """Nama file ASS yang aman dipakai di filter ffmpeg `subtitles=`."""
    safe = _UNSAFE_ASS_STEM.sub("_", stem).strip("._-")
    if not safe:
        safe = "clip"
    if len(safe) > 96:
        digest = hashlib.sha1(stem.encode("utf-8")).hexdigest()[:8]
        safe = f"{safe[:80].rstrip('._-')}-{digest}"
    return safe


def export(
    src: Path,
    clip: Clip,
    index: int,
    outdir: Path,
    vertical: bool,
    crf: int,
    caps: dict | None = None,
    src_size: tuple[int, int] = (1920, 1080),
    layout: str = "single",
    facecam: tuple[int, int, int, int] | None = None,
    facecam_ratio: float = 0.5,
    facecam_fill: str = "blur",
    loudnorm: bool = False,
    game_rect: tuple[int, int, int, int] | None = None,
    game_fit: str = "cover",
    subs_crop: float = 0.0,
    out_stem: str | None = None,
    watermark: dict | None = None,
    overlay: dict | None = None,
    hook_overlay: dict | None = None,
    reframe: str = "center",
    words_override: list[caption.Word] | None = None,
    language_override: str | None = None,
) -> tuple[Path, dict | None]:
    """
    Encode satu klip. Kalau `caps` diisi, transkripsi klip itu lebih dulu
    lalu burn-in subtitle dalam encode yang sama (bukan dua kali encode).

    layout="split" meniru format clip gaming: panel atas facecam, panel bawah
    gameplay, dua-duanya di-crop terpisah. `facecam` = (x, y, w, h) di frame
    sumber; tanpa itu layout tetap single.

    `overlay` = hasil templates.build_overlay(): PNG judul/hook + geometri
    (kanvas, tinggi banner/strip facecam, durasi hook).

    `watermark` = dict berisi path, pos, width, margin, opacity, cover;
    gambar di-overlay setelah subtitle supaya tetap terlihat.
    """
    out = (outdir / f"{out_stem or src.stem}_{index:02d}.mp4").resolve()
    if overlay is not None:
        w, h = overlay["canvas"]
    else:
        w, h = (1080, 1920) if vertical else src_size
    w, h = even(w), even(h)
    if game_rect is None:
        game_rect = (src_size[0], src_size[1], 0, 0)

    parts: list[str] = []
    vf: list[str] = []
    base: str | None = None
    hook_pending: dict | None = hook_overlay
    complex_graph = False

    if overlay is not None and overlay["kind"] == "banner":
        complex_graph = True
        banner_h = overlay["banner_h"]
        game_h = h - banner_h
        gw, gh, gx, gy = game_rect
        if subs_crop > 0:
            gh = int(gh * (1.0 - min(0.4, subs_crop)))
        gw -= gw % 2
        gh -= gh % 2
        # gameplay di bawah bar, bukan cover-crop 4:5 penuh: area game
        # 1080x1152 (0,94) sama seperti referensi, jadi tidak terlalu zoom.
        parts.append(
            f"[0:v]crop={gw}:{gh}:{gx}:{gy},"
            f"scale={w}:{game_h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{game_h}[game]"
        )
        parts.append("[1:v]format=rgba[banner]")
        parts.append("[banner][game]vstack=inputs=2[base]")
        label = "base"
        if facecam is not None:
            fx, fy, fw, fh = facecam
            fw -= fw % 2
            fh -= fh % 2
            cam_w = max(2, int(w * overlay["facecam_frac"])) & ~1
            cam_h = max(2, round(cam_w / overlay["facecam_aspect"])) & ~1
            parts.append(
                f"[0:v]crop={fw}:{fh}:{fx}:{fy},"
                f"scale={cam_w}:{cam_h}:force_original_aspect_ratio=increase,"
                f"crop={cam_w}:{cam_h}[cam]"
            )
            parts.append(f"[{label}][cam]overlay=0:{banner_h}[screen]")
            label = "screen"
        base = label
    elif layout == "split" and facecam is not None:
        complex_graph = True
        fx, fy, fw, fh = facecam
        cam_h = int(round(h * facecam_ratio)) & ~1
        cam_h = max(2, min(h - 2, cam_h))
        game_h = h - cam_h
        fw -= fw % 2
        fh -= fh % 2

        # panel atas: facecam versi "fit" di atas latar blur —
        # cover-crop murni akan nge-zoom 3x dan bikin wajah pecah.
        # `facecam_fill` memilih isi sisa lebar: blur (default), black, cover.
        blur = max(2, min(22, cam_h // 8, w // 8))
        if facecam_fill == "cover":
            parts.append(
                f"[0:v]crop={fw}:{fh}:{fx}:{fy},"
                f"scale={w}:{cam_h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{cam_h}[cam]"
            )
        elif facecam_fill == "mirror":
            # panel dipendekkan sampai lebarnya pas kanvas (rasio facecam
            # dipertahankan, tanpa zoom tambahan) — tidak ada sisa lebar,
            # jadi tanpa pantulan, tanpa blur, dan tanpa bar.
            cam_h = max(2, min(cam_h, int(round(w * fh / fw)) & ~1))
            cam_h = min(h - 2, cam_h)
            game_h = h - cam_h
            parts.append(
                f"[0:v]crop={fw}:{fh}:{fx}:{fy},"
                f"scale={w}:{cam_h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{cam_h}[cam]"
            )
        elif facecam_fill == "black":
            parts.append(
                f"[0:v]crop={fw}:{fh}:{fx}:{fy},"
                f"scale={w}:{cam_h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{cam_h}:(ow-iw)/2:(oh-ih)/2:color=black[cam]"
            )
        else:
            parts.append(f"[0:v]crop={fw}:{fh}:{fx}:{fy},split[c1][c2]")
            parts.append(
                f"[c1]scale={w}:{cam_h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{cam_h},boxblur={blur}:2,eq=brightness=-0.06[bg]"
            )
            parts.append(
                f"[c2]scale={w}:{cam_h}:force_original_aspect_ratio=decrease[fg]"
            )
            parts.append("[bg][fg]overlay=(W-w)/2:(H-h)/2[cam]")

        # panel bawah: gameplay, letterbox dibuang dulu
        gw, gh, gx, gy = game_rect
        # subtitle bawaan game (biasanya di 10-15% bawah) dipotong supaya
        # tidak dobel dengan subtitle kita
        if subs_crop > 0:
            gh = int(gh * (1.0 - min(0.4, subs_crop)))
        gw -= gw % 2
        gh -= gh % 2
        if game_fit == "contain":
            # game vertikal (mis. layar HP KOF): tampilkan utuh, sisi kosong
            # diisi hitam. increase+crop akan memotong atas/bawah layar HP.
            parts.append(
                f"[0:v]crop={gw}:{gh}:{gx}:{gy},"
                f"scale={w}:{game_h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{game_h}:(ow-iw)/2:(oh-ih)/2:color=black[game]"
            )
        else:
            parts.append(
                f"[0:v]crop={gw}:{gh}:{gx}:{gy},"
                f"scale={w}:{game_h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{game_h}[game]"
            )
        parts.append("[cam][game]vstack=inputs=2[stack]")
        base = "stack"
    elif vertical:
        if reframe == "face":
            track = detect_face_track(
                src, clip.start, clip.duration, src_size, prefer=facecam
            )
            if track:
                expr, crop_y = face_crop_expression(track, src_size, w, h)
                vf.append(
                    f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                    f"crop={w}:{h}:x='{expr}':y={crop_y}"
                )
            else:
                vf.append(
                    f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
                )
        else:
            vf.append(
                f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
            )
    elif (w, h) != src_size:
        # sumber berukuran ganjil: jaga output tetap genap seperti canvas
        vf.append(f"scale={w}:{h}")

    cap_info = None
    workdir = outdir / "captions"
    subs = None
    if caps is not None:
        t_cap = time.monotonic()
        cap_stem = _safe_caption_stem(out.stem)
        res = caption.make_subtitles(
            src,
            clip.start,
            clip.duration,
            cap_stem,
            workdir,
            w,
            h,
            lang=caps.get("lang"),
            model_size=caps.get("model", "small"),
            max_words=caps.get("words", 3),
            pos=caps.get("pos", "bottom"),
            prompt=caps.get("prompt"),
            source=caps.get("source", "streamer"),
            src_size=src_size,
            nsp=caps.get("nsp", 0.6),
            ocr=caps.get("ocr", False),
            box=caps.get("box", True),
            seam=caps.get("seam", 0.5),
            style=caps.get("style", "default"),
            uppercase=caps.get("uppercase", True),
            animation=caps.get("animation", "fade"),
            words_override=words_override,
            language_override=language_override,
            use_cache=caps.get("cache", True),
        )
        if res:
            ass, srt, language, n_lines = res
            subs = f"subtitles={ass.name}:fontsdir={filter_path(FONT_DIR)}"
            cap_info = {
                "language": language,
                "lines": n_lines,
                "file": ass.name,
                "srt": srt.name,
                "style": caps.get("style", "default"),
                "animation": caps.get("animation", "fade"),
                "uppercase": caps.get("uppercase", True),
                "ocr": caps.get("ocr", False),
                "transcribe_s": round(time.monotonic() - t_cap, 1),
            }

    if complex_graph:
        if subs:
            parts.append(f"[{base}]{subs}[vsub]")
        else:
            parts.append(f"[{base}]null[vsub]")
        cur = "vsub"
        # hook ditempel sekali saja di blok setelah subtitle/watermark
    else:
        if subs:
            vf.append(subs)
        cur = None

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{clip.start:.3f}",
        "-i",
        str(src),
    ]
    if overlay is not None:
        # overlay judul/hook statis, di-loop selama klip
        cmd += ["-loop", "1", "-framerate", "30", "-i", str(overlay["path"])]
    elif hook_overlay is not None:
        # hook overlay untuk layout split/single (tanpa mengganti template)
        cmd += ["-loop", "1", "-framerate", "30", "-i", str(hook_overlay["path"])]
    if watermark is not None:
        # watermark gambar statis: loop selama klip, overlay di akhir graph
        cmd += ["-loop", "1", "-framerate", "30", "-i", str(watermark["path"])]
    cmd += [
        "-t",
        f"{clip.duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
    ]

    if watermark is not None or hook_pending is not None:
        wm_idx = 2 if (overlay is not None or hook_overlay is not None) else 1
        if not complex_graph:
            chain = ",".join(vf) or "null"
            parts.append(f"[0:v]{chain}[vsub]")
            cur = "vsub"
            complex_graph = True
    if watermark is not None:
        wm_size = watermark.get("size") or (0, 0)
        full_frame = wm_size == (w, h)
        if full_frame:
            # aset kampanye: PNG 1080x1920, logo sudah di posisi final.
            # jangan di-scale 14% — overlay 1:1 supaya posisinya benar.
            parts.append(
                f"[{wm_idx}:v]scale={w}:{h},format=rgba,"
                f"colorchannelmixer=aa={watermark['opacity']}[wm]"
            )
            x, y = "0", "0"
        elif wm_size == (1080, 1920) and (w, h) != (1080, 1920):
            # watermark full-frame 9:16 di kanvas lain (mis. 4:5): cover-crop
            # ke rasio kanvas, jangan dikecilkan — logo tetap di posisi bawah.
            parts.append(
                f"[{wm_idx}:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},format=rgba,"
                f"colorchannelmixer=aa={watermark['opacity']}[wm]"
            )
            x, y = "0", "0"
        else:
            wm_w = max(2, int(w * watermark["width"] / 100.0))
            margin = max(0, int(w * watermark["margin"] / 100.0))
            pos = watermark["pos"]
            if pos in ("tr", "br"):
                x = f"W-w-{margin}"
            else:
                x = str(margin)
            if pos in ("tr", "tl"):
                y = str(margin)
            else:
                y = f"H-h-{margin}"
            parts.append(
                f"[{wm_idx}:v]scale={wm_w}:-2,format=rgba,"
                f"colorchannelmixer=aa={watermark['opacity']}[wm]"
            )
        enable = ""
        cover = float(watermark["cover"])
        if cover < 1.0:
            start = clip.duration * (1.0 - cover) / 2.0
            end = start + clip.duration * cover
            enable = f":enable='between(t,{start:.3f},{end:.3f})'"
        parts.append(f"[{cur}][wm]overlay={x}:{y}{enable}[vout]")
        cur = "vout"

    if hook_pending is not None:
        # kotak hook paling depan, watermark disembunyikan di area yang
        # tertutup kotak selama beberapa detik pertama
        parts.append("[1:v]format=rgba[ovl]")
        parts.append(
            f"[{cur}][ovl]overlay=0:0:"
            f"enable='lte(t,{hook_pending['hook_seconds']:.3f})'[vhook]"
        )
        cur = "vhook"

    if complex_graph:
        cmd += ["-filter_complex", ";".join(parts), "-map", f"[{cur}]", "-map", "0:a?"]
    else:
        chain = ",".join(vf)
        if chain:
            cmd += ["-vf", chain]

    if loudnorm:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

    cmd.append(str(out))

    # cwd = folder captions supaya path ASS bisa dipakai relatif (escape aman)
    res = run(cmd, cwd=str(workdir) if cap_info else None)
    if res.returncode != 0:
        raise SystemExit(
            f"ffmpeg export gagal untuk klip {index}: "
            f"{res.stderr.decode(errors='replace')[:400]}"
        )
    return out, cap_info
