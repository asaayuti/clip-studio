#!/usr/bin/env python3
"""
highlight-cutter: cari momen ramai di sebuah video, potong jadi klip pendek.

Sinyal yang dipakai (semua jalan di CPU, tanpa GPU):
  1. loudness audio  -> momen teriak/impact/musik naik
  2. scene change    -> momen visual "keras" walau audionya datar
  3. motion          -> gerbang: buang musik credit/title di gambar statis
  4. chat/comments   -> lonjakan jumlah pesan (opsional, --chat)

Contoh:
  python highlights.py gameplay.mp4 --top 5
  python highlights.py vod.mp4 --top 8 --chat chat.csv --vertical
  python highlights.py vod.mp4 --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from dataclasses import asdict
from pathlib import Path

import caption
import review
import templates
from media import (
    append_outro,
    duration_of,
    even as _even,
    has_audio,
    make_poster,
    probe,
    scale_rect as _scale_rect,
    write_json_atomic as _write_json_atomic,
)
from facecam import (
    _detect_sample_size,  # noqa: F401 - re-export untuk test/API lama
    _facecam_from_face,  # noqa: F401
    _panel_crop,  # noqa: F401
    detect_content_rect,
    detect_facecam,
    face_crop_expression,  # noqa: F401
    panel_stats,
)
from selection import (
    Clip,
    FRAME_S,  # noqa: F401 - re-export untuk test/API lama
    drop_used,
    load_used_ranges,
    parse_duration_plan,
    parse_exclude,
    pick,
    pick_unused,
    snap_clips_to_sentences,
    source_key,
)
from signals import combine
from render import _safe_caption_stem, export  # noqa: F401 - re-export API lama

FILTER_BLACK = 0.45  # kandidat dengan >45% frame nyaris hitam dibuang
FILTER_MOTION = 1.5  # panel gameplay nyaris diam = menu/loading, dibuang
FILTER_CUTSCENE = 0.34  # >34% frame sampel bersubtitle "Nama: dialog" = cutscene


# ---------------------------------------------------------------- utilities


def _facecam_window_rect(
    facecam: tuple[int, int, int, int] | None,
    src_size: tuple[int, int],
    *,
    manual: bool,
    remote: bool,
) -> tuple[int, int, int, int] | None:
    """Skalakan `--facecam` 1920x1080 ke resolusi window fetch mode URL.

    Preset dan hasil deteksi otomatis sudah dalam koordinat window, jadi
    hanya input manual yang perlu diskalakan.
    """
    if facecam is None or not manual or not remote:
        return facecam
    if src_size[0] == 1920:
        return facecam
    return _scale_rect(facecam, src_size[0] / 1920.0)


def auto_hashtags(text: str) -> str:
    """Hashtag heuristik generik dari judul/teks; bisa dioverride manual."""
    low = text.lower()
    tags: list[str] = []
    if "gta" in low:
        tags += ["#GTAVI", "#gaming"]
    if "kof" in low or "king of fighters" in low:
        tags += ["#KOFLegend", "#KingOfFighters", "#fightinggames"]
    if not tags:
        tags += ["#shorts", "#reels", "#tiktok"]
    return " ".join(dict.fromkeys(tags))


PRESET_FILE = Path.home() / ".config" / "clip-studio" / "presets.json"


def _load_presets() -> dict:
    try:
        return json.loads(PRESET_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _save_preset(key: str, rect: tuple[int, int, int, int]) -> None:
    data = _load_presets()
    data[key] = list(rect)
    try:
        _write_json_atomic(PRESET_FILE, data)
    except OSError:
        pass


# ------------------------------------------------------------------ signals


# ---------------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "input",
        type=str,
        nargs="?",
        help="file lokal atau URL YouTube (kosong kalau --list-templates)",
    )
    ap.add_argument("-o", "--outdir", type=Path, default=Path("clips"))
    ap.add_argument("--top", type=int, default=5, help="jumlah klip (default 5)")
    ap.add_argument("--min", dest="min_len", type=float, default=15.0)
    ap.add_argument("--max", dest="max_len", type=float, default=45.0)
    ap.add_argument(
        "--duration-plan",
        default=None,
        metavar="PLAN",
        help="rencana durasi per grup, mis. '4x15-30,3x30-60,3x60-120'; "
        "menimpa --top/--min/--max",
    )
    ap.add_argument(
        "--chat", type=Path, help="CSV timestamp chat untuk sinyal tambahan"
    )
    ap.add_argument("--vertical", action="store_true", help="crop 9:16 1080x1920")
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument(
        "--no-motion",
        action="store_true",
        help="matikan gerbang motion (untuk video statis / talking head)",
    )
    ap.add_argument(
        "--no-cache",
        action="store_true",
        help="jangan pakai cache sinyal atau cache ASR (paksa hitung ulang)",
    )
    ap.add_argument(
        "--no-filter",
        action="store_true",
        help="jangan saring kandidat hitam/statis/cutscene sebelum render",
    )
    ap.add_argument(
        "--no-skip-used",
        dest="skip_used",
        action="store_false",
        default=True,
        help="jangan lewati momen yang sudah pernah diekspor untuk sumber ini "
        "(default: dilewati, dibaca dari manifest di --clips-root)",
    )
    ap.add_argument(
        "--clips-root",
        type=Path,
        default=None,
        help="root manifest klip lama untuk dedupe (default: ./clips)",
    )
    ap.add_argument(
        "--exclude",
        metavar="START-END[,..]",
        default=None,
        help='rentang detik yang tidak boleh dipilih, mis. "4441-4501,1200-1300"',
    )
    ap.add_argument(
        "--include",
        metavar="START-END[,..]",
        default=None,
        help='hanya render rentang ini, lewati scoring, mis. "4456-4486,6816-6846"',
    )
    ap.add_argument(
        "--filter-black",
        type=float,
        default=FILTER_BLACK,
        metavar="PCT",
        help=f"buang kandidat dengan frame hitam di atas PCT (0-1, default {FILTER_BLACK})",
    )
    ap.add_argument(
        "--filter-motion",
        type=float,
        default=FILTER_MOTION,
        metavar="N",
        help=f"buang kandidat dengan gerakan panel di bawah N (default {FILTER_MOTION})",
    )
    ap.add_argument(
        "--filter-cutscene",
        action="store_true",
        help="buang kandidat yang punya subtitle dialog game (cutscene)",
    )
    ap.add_argument(
        "--filter-cutscene-ratio",
        type=float,
        default=FILTER_CUTSCENE,
        metavar="PCT",
        help="ambang rasio frame bersubtitle dialog untuk --filter-cutscene "
        f"(0-1, default {FILTER_CUTSCENE})",
    )
    ap.add_argument(
        "--debug", action="store_true", help="tampilkan kontribusi tiap sinyal per klip"
    )
    ap.add_argument(
        "--captions",
        action="store_true",
        help="transkripsi + burn-in subtitle (juga menulis SRT)",
    )
    ap.add_argument(
        "--caption-lang",
        default=None,
        help="paksa bahasa subtitle (id/en/...); default deteksi otomatis",
    )
    ap.add_argument(
        "--caption-model",
        default="small",
        help="ukuran model whisper: tiny/base/small/medium (default small)",
    )
    ap.add_argument(
        "--caption-style",
        choices=tuple(caption.CAPTION_STYLES),
        default="default",
        help="gaya caption: " + ", ".join(caption.CAPTION_STYLES),
    )
    ap.add_argument(
        "--caption-animation",
        choices=("fade", "pop", "none"),
        default="fade",
        help="animasi caption: fade (default), pop, atau none",
    )
    ap.add_argument(
        "--caption-words",
        type=int,
        default=None,
        help="maksimal kata per baris subtitle (default 3; bold 2)",
    )
    ap.add_argument(
        "--caption-pos",
        choices=("auto", "bottom", "top", "seam"),
        default="auto",
        help="posisi subtitle; auto = seam untuk split, bottom untuk single",
    )
    ap.add_argument(
        "--caption-source",
        choices=("streamer", "all"),
        default="streamer",
        help="streamer = caption besar hanya omongan streamer (dialog game "
        "yang punya subtitle bawaan dilewati); all = semua suara",
    )
    ap.add_argument(
        "--caption-ocr",
        action="store_true",
        help="konfirmasi subtitle bawaan game dengan OCR (RapidOCR/PaddleOCR; "
        "lebih lambat; hanya untuk --caption-source streamer)",
    )
    ap.add_argument(
        "--caption-nsp",
        type=float,
        default=0.6,
        metavar="F",
        help="ambang no_speech whisper (default 0.6); naikkan ke 0.8 kalau "
        "streamer bicara di atas audio game yang ramai",
    )
    ap.add_argument(
        "--caption-prompt",
        default=None,
        help="konteks/ejaan awal buat whisper (mis. slang & istilah game)",
    )
    ap.add_argument(
        "--caption-box",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="plat latar caption; default mengikuti --caption-style",
    )
    ap.add_argument(
        "--caption-uppercase",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="huruf kapital caption; default mengikuti --caption-style",
    )
    ap.add_argument(
        "--snap-sentences",
        action="store_true",
        help="geser batas klip ke kalimat terdekat (butuh whisper, lebih lambat)",
    )
    ap.add_argument(
        "--reframe",
        choices=("center", "face"),
        default="center",
        help="crop vertikal single: center atau face-track YuNet",
    )
    ap.add_argument(
        "--layout",
        choices=("split", "single"),
        default="split",
        help="split = panel facecam di atas, gameplay di bawah (default)",
    )
    ap.add_argument(
        "--template",
        choices=tuple(templates.TEMPLATES),
        default=None,
        metavar="KEY",
        help="template visual (mis. banner); lihat --list-templates",
    )
    ap.add_argument(
        "--list-templates",
        action="store_true",
        help="tampilkan template yang tersedia lalu keluar",
    )
    ap.add_argument(
        "--title",
        default=None,
        help="judul bar untuk --template banner; otomatis KAPITAL, emoji boleh",
    )
    ap.add_argument(
        "--hook",
        default=None,
        help="teks kotak hook untuk --hook-overlay; "
        "**kata** = merah, \\n atau | = baris baru",
    )
    ap.add_argument(
        "--tag",
        default="",
        help="label kecil di kotak hook (mis. CLIP; kosongkan untuk menyembunyikan)",
    )
    ap.add_argument(
        "--hook-duration",
        type=float,
        default=3.0,
        metavar="DETIK",
        help="durasi kotak hook tampil di awal klip (default 3.0)",
    )
    ap.add_argument(
        "--hook-overlay",
        action="store_true",
        help="tambahkan kotak hook ke layout split/single tanpa template; "
        "butuh --vertical dan --hook",
    )
    ap.add_argument(
        "--hook-style",
        choices=("white", "dark"),
        default="white",
        help="gaya kotak hook: white (default) atau dark glass",
    )
    ap.add_argument(
        "--facecam",
        default=None,
        help="posisi facecam x,y,w,h; mode URL memakai referensi 1920x1080, "
        "file lokal memakai resolusi sumber "
        "(default: preset tersimpan, lalu deteksi otomatis)",
    )
    ap.add_argument(
        "--facecam-detect",
        choices=("auto", "yunet", "skin"),
        default="auto",
        help="metode deteksi facecam: auto (YuNet + fallback skin), yunet, "
        "atau skin; nilai selain auto memaksa deteksi ulang tanpa preset",
    )
    ap.add_argument(
        "--no-facecam-preset",
        action="store_true",
        help="abaikan preset facecam tersimpan dan jalankan deteksi ulang",
    )
    ap.add_argument(
        "--facecam-ratio",
        type=float,
        default=0.5,
        metavar="F",
        help="fraksi tinggi panel facecam pada layout split "
        "(default 0.5; 0.4 = facecam 40%%, gameplay 60%%)",
    )
    ap.add_argument(
        "--facecam-fill",
        choices=["blur", "black", "cover", "mirror"],
        default="blur",
        help="isi sisa lebar panel facecam: blur (default), black, "
        "cover (zoom penuh), atau mirror (pantulan tepi facecam)",
    )
    ap.add_argument(
        "--game-rect",
        default=None,
        help="area gameplay manual x,y,w,h untuk layout split "
        "(default: deteksi letterbox otomatis)",
    )
    ap.add_argument(
        "--game-fit",
        choices=("cover", "contain"),
        default="cover",
        help="gameplay di panel split: cover = penuh (crop), "
        "contain = utuh + bar hitam (untuk layar HP vertikal)",
    )
    ap.add_argument(
        "--hide-src-subs",
        type=float,
        default=None,
        metavar="PCT",
        help="potong PCT (0-0.4) bawah frame gameplay untuk buang subtitle "
        "bawaan game; default 0.12 untuk --template, 0 untuk layout split",
    )
    ap.add_argument(
        "--loudnorm",
        action="store_true",
        help="normalisasi loudness ke -14 LUFS (standar TikTok/IG/YT)",
    )
    ap.add_argument(
        "--watermark",
        type=Path,
        default=None,
        help="gambar watermark (PNG/WebP/JPG) yang ditempel di klip",
    )
    ap.add_argument(
        "--watermark-pos",
        choices=("tr", "tl", "br", "bl"),
        default="tr",
        help="posisi watermark: tr/tl/br/bl (default tr)",
    )
    ap.add_argument(
        "--watermark-width",
        type=float,
        default=14.0,
        metavar="PCT",
        help="lebar watermark dalam persen lebar output (default 14)",
    )
    ap.add_argument(
        "--watermark-margin",
        type=float,
        default=4.0,
        metavar="PCT",
        help="jarak watermark dari tepi dalam persen lebar output (default 4)",
    )
    ap.add_argument(
        "--watermark-opacity",
        type=float,
        default=1.0,
        metavar="F",
        help="opacity watermark 0-1 (default 1.0)",
    )
    ap.add_argument(
        "--watermark-cover",
        type=float,
        default=1.0,
        metavar="PCT",
        help="fraksi durasi klip yang menampilkan watermark, 0-1 "
        "(default 1; pakai 0.75 kalau brief kampanye mensyaratkan watermark sebagian)",
    )
    ap.add_argument(
        "--outro",
        type=Path,
        default=None,
        help="video outro (mis. template 3 detik) yang ditempel di akhir klip",
    )
    ap.add_argument(
        "--outro-mute",
        action="store_true",
        help="buang audio outro, ganti silent (audio klip utama tetap)",
    )
    ap.add_argument(
        "--post-caption",
        default=None,
        help="caption siap posting; ditulis ke <klip>.caption.txt",
    )
    ap.add_argument(
        "--hashtags",
        default=None,
        help='hashtag untuk caption; isi "auto" untuk heuristik generik, '
        'atau mis. "#GTAVI #gaming"',
    )
    ap.add_argument(
        "--poster",
        action="store_true",
        help="simpan frame poster <klip>.poster.jpg di samping tiap klip",
    )
    ap.add_argument(
        "--thumbnail",
        action="store_true",
        help="simpan thumbnail bergaya <klip>.thumb.jpg",
    )
    ap.add_argument(
        "--thumbnail-style",
        choices=templates.THUMBNAIL_STYLES,
        default="impact",
        help="gaya thumbnail: impact, banner, minimal, boxed, neon",
    )
    ap.add_argument(
        "--thumbnail-text",
        default=None,
        help="teks thumbnail; default title/hook/caption/SRT/nama sumber",
    )
    ap.add_argument(
        "--post-auto",
        action="store_true",
        help="tulis <klip>.caption.txt dari title/hook/SRT/nama sumber",
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="tampilkan klip, jangan encode"
    )
    ap.add_argument(
        "--contact-sheet",
        action="store_true",
        help="buat contact-sheet.jpg berisi 3 frame per kandidat untuk review",
    )
    ap.add_argument(
        "--limit",
        type=float,
        default=None,
        metavar="MENIT",
        help="batasi pencarian kandidat ke N menit pertama (untuk uji cepat)",
    )
    ap.add_argument(
        "--fetch-format",
        default=None,
        help="format video window saat input URL (default 298 = 1280x720; "
        "299 = 1920x1080 untuk sumber 1440p)",
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=8,
        help="koneksi paralel saat mengunduh dari URL (default 8)",
    )
    ap.add_argument(
        "--keep-fetch",
        action="store_true",
        help="jangan hapus window hasil unduh di ~/.cache/clip-studio/fetch",
    )
    args = ap.parse_args()

    t_start = time.monotonic()
    timings: dict[str, float] = {}

    if args.list_templates:
        print(templates.format_list())
        return 0
    if not args.input:
        ap.error("input wajib diisi (atau pakai --list-templates)")

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} tidak ada di PATH")

    if args.duration_plan is None:
        if args.min_len < 5:
            raise SystemExit("--min minimal 5 detik (batas pemilihan klip)")
        if args.max_len < args.min_len:
            raise SystemExit("--max harus >= --min")
    if args.hide_src_subs is not None and not 0 <= args.hide_src_subs <= 0.4:
        raise SystemExit("--hide-src-subs harus 0-0.4")
    if args.caption_words is not None and args.caption_words <= 0:
        raise SystemExit("--caption-words harus > 0")
    if args.include and args.exclude:
        raise SystemExit("--include dan --exclude tidak bisa digabung")
    if args.include and args.duration_plan:
        raise SystemExit("--include dan --duration-plan tidak bisa digabung")
    if args.filter_cutscene:
        if not 0 < args.filter_cutscene_ratio <= 1:
            raise SystemExit("--filter-cutscene-ratio harus di antara 0 dan 1")
        try:
            import rapidocr_onnxruntime  # noqa: F401
        except ImportError as exc:
            raise SystemExit(
                "--filter-cutscene butuh paket rapidocr-onnxruntime: "
                "pip install -r requirements-optional.txt"
            ) from exc
    tpl = None
    if args.template:
        tpl = templates.get_template(args.template)
        if tpl.style == "banner" and not (args.title or "").strip():
            raise SystemExit('--template banner butuh --title "..."')
        print(f"template: {tpl.name} ({tpl.width}x{tpl.height})")
        if args.vertical and (tpl.width, tpl.height) != (1080, 1920):
            print("      --vertical diabaikan; kanvas ikut template")

    if args.watermark is not None:
        args.watermark = args.watermark.expanduser().resolve()
        if not args.watermark.is_file():
            raise SystemExit(f"watermark tidak ada: {args.watermark}")
        if not 0 < args.watermark_width <= 100:
            raise SystemExit("--watermark-width harus 0-100")
        if not 0 <= args.watermark_margin <= 50:
            raise SystemExit("--watermark-margin harus 0-50")
        if not 0 <= args.watermark_opacity <= 1:
            raise SystemExit("--watermark-opacity harus 0-1")
        if not 0 < args.watermark_cover <= 1:
            raise SystemExit("--watermark-cover harus 0-1")

    if args.outro is not None:
        args.outro = args.outro.expanduser().resolve()
        if not args.outro.is_file():
            raise SystemExit(f"outro tidak ada: {args.outro}")

    watermark = None
    if args.watermark is not None:
        wm_info = probe(args.watermark)
        wm_v = next(
            (s for s in wm_info.get("streams", []) if s.get("codec_type") == "video"),
            {},
        )
        watermark = {
            "path": args.watermark,
            "pos": args.watermark_pos,
            "width": args.watermark_width,
            "margin": args.watermark_margin,
            "opacity": args.watermark_opacity,
            "cover": args.watermark_cover,
            "size": (int(wm_v.get("width") or 0), int(wm_v.get("height") or 0)),
        }

    remote = None
    proxy = None
    proxy_size = None
    cam_proxy = None
    t_source = time.monotonic()
    if re.match(r"^https?://", args.input.strip(), re.I):
        from fetch import DEFAULT_VIDEO_FORMAT, RemoteVideo

        print(f"[1/4] sumber URL: {args.input}")
        remote = RemoteVideo(
            args.input,
            video_format=args.fetch_format or DEFAULT_VIDEO_FORMAT,
            workers=args.workers,
        )
        dur = remote.duration
        src_size = remote.size
        if dur <= 0:
            raise SystemExit("durasi video tidak terbaca dari URL")
        cache_audio = (
            Path.home() / ".cache" / "clip-studio" / "audio" / f"{remote.video_id}.m4a"
        )
        src, audio_secs = remote.download_audio(cache_audio)
        if audio_secs <= 0:
            print(f"      audio cache: {src}")
        else:
            mb = src.stat().st_size / 1e6
            print(
                f"      audio {mb:.0f} MB dalam {audio_secs:.1f}s "
                f"({mb / audio_secs:.2f} MB/s) -> {src}"
            )
        proxy_size = remote.proxy_size
        proxy_path = (
            Path.home()
            / ".cache"
            / "clip-studio"
            / "proxy"
            / f"{remote.video_id}-{proxy_size[0]}x{proxy_size[1]}.mp4"
        )
        proxy, proxy_secs = remote.download_proxy(proxy_path)
        if proxy_secs <= 0:
            print(f"      proxy cache: {proxy}")
        else:
            mb = proxy.stat().st_size / 1e6
            print(
                f"      proxy {proxy_size[0]}x{proxy_size[1]} {mb:.0f} MB "
                f"dalam {proxy_secs:.1f}s ({mb / proxy_secs:.2f} MB/s)"
            )
    else:
        src = Path(args.input).expanduser().resolve()
        if not src.exists():
            raise SystemExit(f"file tidak ada: {src}")

        info = probe(src)
        dur = duration_of(info)
        if dur <= 0:
            raise SystemExit("durasi video tidak terbaca")

        print(
            f"[1/3] analisis {src.name} ({dur:.0f}s, "
            f"audio={'ya' if has_audio(info) else 'tidak'})"
        )
        vstream = next(
            (s for s in info.get("streams", []) if s.get("codec_type") == "video"), {}
        )
        src_size = (
            int(vstream.get("width") or 1920),
            int(vstream.get("height") or 1080),
        )

    timings["source_s"] = round(time.monotonic() - t_source, 1)

    facecam = None
    if args.facecam:
        try:
            facecam = tuple(int(v) for v in args.facecam.split(","))
            if len(facecam) != 4:
                raise ValueError
        except ValueError:
            raise SystemExit("--facecam harus 4 angka: x,y,w,h")

    if not 0.25 <= args.facecam_ratio <= 0.6:
        raise SystemExit("--facecam-ratio harus antara 0.25 dan 0.6")

    game_rect_override = None
    if args.game_rect:
        try:
            game_rect_override = tuple(int(v) for v in args.game_rect.split(","))
            if len(game_rect_override) != 4:
                raise ValueError
        except ValueError:
            raise SystemExit("--game-rect harus 4 angka: x,y,w,h")
        gx, gy, gw, gh = game_rect_override
        if (
            gx < 0
            or gy < 0
            or gw <= 0
            or gh <= 0
            or gx + gw > src_size[0]
            or gy + gh > src_size[1]
        ):
            raise SystemExit(
                f"--game-rect di luar frame {src_size[0]}x{src_size[1]}: "
                f"{gx},{gy},{gw},{gh}"
            )

    key = f"{src_size[0]}x{src_size[1]}"
    use_preset = not args.no_facecam_preset and args.facecam_detect == "auto"
    if facecam is None and use_preset:
        preset = _load_presets().get(key)
        if preset and len(preset) == 4:
            facecam = tuple(int(v) for v in preset)
            print(f"      facecam dari preset {key}: {facecam}")
    if facecam is None and remote is not None:
        cam_p = detect_facecam(
            proxy,
            dur * 0.5,
            proxy_size,
            method=args.facecam_detect,
        )
        if cam_p:
            facecam = _scale_rect(cam_p, src_size[0] / proxy_size[0])
            _save_preset(key, facecam)
            print(f"      facecam terdeteksi (proxy): {facecam} (preset {key})")
    if facecam is None and remote is None:
        # jangan sampel awal stream: layar "starting soon" berisi artwork
        # yang bisa dideteksi YuNet sebagai wajah dan merusak preset
        facecam = detect_facecam(
            src,
            dur * 0.5,
            src_size,
            method=args.facecam_detect,
        )
        if facecam:
            _save_preset(key, facecam)
            print(f"      facecam terdeteksi: {facecam} (preset {key})")
    if remote is not None and args.facecam and facecam is not None:
        # koordinat manual mengikuti frame stream 1920x1080; window fetch
        # biasanya 1280x720, jadi skalakan sebelum dipakai crop ffmpeg
        scaled = _facecam_window_rect(facecam, src_size, manual=True, remote=True)
        if scaled != facecam:
            facecam = scaled
            print(
                f"      facecam diskalakan ke window "
                f"{src_size[0]}x{src_size[1]}: {facecam}"
            )
    if remote is not None and facecam is not None:
        cam_proxy = _scale_rect(facecam, proxy_size[0] / src_size[0])

    t_signals = time.monotonic()
    analysis_dur = dur
    if args.limit:
        analysis_dur = min(dur, args.limit * 60.0)
        print(f"      batas pencarian: {analysis_dur / 60:.1f} menit pertama")
    score, meta = combine(
        src,
        analysis_dur,
        args.chat,
        use_motion=not args.no_motion,
        cam=cam_proxy if remote is not None else facecam,
        src_size=proxy_size if remote is not None else src_size,
        use_cache=not args.no_cache,
        visual=proxy if remote is not None else None,
    )
    print(
        f"      sinyal: audio={meta['audio']} scene-cut={meta['scenes']} "
        f"chat={meta['chat']} motion={meta['motion_gate']} talk={meta['talk']} "
        f"cache={meta['cache']}"
        + (f" (p90={meta['motion_p90']})" if meta["motion_p90"] is not None else "")
        + (
            f" (visual dari proxy {proxy_size[0]}x{proxy_size[1]})"
            if remote is not None
            else ""
        )
    )

    timings["signals_s"] = round(time.monotonic() - t_signals, 1)

    cuts = meta["cuts"]
    span = analysis_dur
    t_select = time.monotonic()
    include = parse_exclude(args.include) if args.include else []
    used: list[tuple[float, float, str]] = parse_exclude(args.exclude)
    if args.skip_used and not include:
        clips_root = (args.clips_root or (Path.cwd() / "clips")).expanduser()
        used += load_used_ranges(source_key(args.input or ""), clips_root)
    if used:
        print(f"      dedupe: {len(used)} rentang dihindari")
    plan = (
        parse_duration_plan(args.duration_plan)
        if args.duration_plan and not include
        else None
    )
    if include:
        args.top = len(include)
        args.no_filter = True
        raw = []
        for a, b, _label in include:
            a = max(0.0, a)
            b = min(span, b)
            if b - a >= 1.0:
                raw.append(Clip(a, b, 1.0, (a + b) / 2))
        print(f"      --include: {len(raw)} window manual (scoring dilewati)")
        if not raw:
            raise SystemExit("--include tidak berisi rentang valid")
    elif plan:
        total = sum(count for count, _, _ in plan)
        if args.top != total:
            print(f"      duration-plan: {total} klip (--top {args.top} diabaikan)")
        args.top = total
        raw = []
    else:
        raw, candidates = pick_unused(
            score,
            span,
            args.top,
            args.min_len,
            args.max_len,
            cuts,
            used,
            no_filter=args.no_filter,
        )
        if used:
            # log detail sekali dari pool terakhir, bukan setiap kali pool melebar
            drop_used(candidates, used)
        if not raw:
            if used:
                print(
                    "semua kandidat sudah pernah diekspor untuk sumber ini "
                    "(atau masuk --exclude). Coba --no-skip-used, atau kecilkan "
                    "--exclude."
                )
            else:
                print(
                    "tidak ada momen yang cukup kuat. Coba --min 8 atau turunkan ambang."
                )
            return 1

    # Mode URL: sinyal visual dihitung dari proxy 240p penuh (korelasi 0,999
    # dengan 720p), jadi kandidat sama bagusnya tanpa mengunduh 3,3 GB.
    windows: dict[tuple[float, float], tuple[Path, float]] = {}
    fetch_dir = None

    def stats_of(c: Clip) -> dict:
        if remote is not None:
            return panel_stats(proxy, c.start, c.duration, proxy_size, cam_proxy)
        return panel_stats(src, c.start, c.duration, src_size, facecam)

    def reject_reason(c: Clip) -> str | None:
        st = stats_of(c)
        if st["black"] > args.filter_black:
            return f"frame hitam {st['black'] * 100:.0f}%"
        if not args.no_motion and st["motion"] < args.filter_motion:
            # --no-motion berarti sumbernya memang statis (talking head):
            # jangan buang kandidat hanya karena panelnya tidak bergerak
            return f"panel statis ({st['motion']:.2f})"
        if args.filter_cutscene:
            scan = proxy if remote is not None else src
            size = proxy_size if remote is not None else src_size
            scale = 2 if (size[1] < 480) else 1
            ratio = caption.speaker_subtitle_ratio(
                scan, c.start, c.duration, size, scale=scale
            )
            if ratio >= args.filter_cutscene_ratio:
                return f"cutscene ({ratio * 100:.0f}% subtitle dialog)"
        return None

    clips: list[Clip] = []
    if plan:
        print(f"{'[3/4]' if remote else '[2/3]'} rencana durasi: {args.duration_plan}")
        # pilih grup terpanjang dulu supaya window panjang tidak kehabisan
        # kandidat yang sudah dipakai window pendek
        selected_by_group: dict[tuple[int, float, float], list[Clip]] = {}
        ordered = sorted(plan, key=lambda g: g[2], reverse=True)
        for count, lo, hi in ordered:
            initial = count if args.no_filter else min(40, max(count * 5, count + 8))
            if used:
                initial = min(80, max(initial, count * 10, count + 16))
            pool = max(1, initial)
            limit = max(240, pool)
            while True:
                candidates = pick(score, span, pool, lo, hi, cuts)
                raw_g = (
                    drop_used(candidates, used, verbose=False) if used else candidates
                )
                passed = []
                rejected: list[tuple[Clip, str]] = []
                for c in raw_g:
                    # jangan pilih ulang momen yang sudah dipakai grup lain
                    if any(c.start < s.end + 1 and c.end > s.start - 1 for s in clips):
                        continue
                    if not args.no_filter:
                        reason = reject_reason(c)
                        if reason:
                            rejected.append((c, reason))
                            continue
                    passed.append(c)
                if len(passed) >= count or len(raw_g) < pool or pool >= limit:
                    break
                pool = min(limit, pool * 2)
            if used:
                drop_used(candidates, used)
            for c, reason in rejected:
                print(f"      buang {c.start:7.1f}s ({c.duration:4.1f}s): {reason}")
            selected = sorted(passed, key=lambda c: c.score, reverse=True)[:count]
            selected_by_group[(count, lo, hi)] = selected
            clips.extend(selected)
            print(
                f"      grup {count}x{lo:g}-{hi:g}s: {len(selected)}/{count} kandidat"
            )
        # kembalikan urutan output sesuai urutan plan (pendek -> panjang)
        clips = [c for group in plan for c in selected_by_group.get(group, [])]
        if len(clips) < args.top:
            print(f"      hanya {len(clips)}/{args.top} kandidat dari rencana")
    elif args.no_filter:
        clips = sorted(raw, key=lambda c: c.score, reverse=True)[: args.top]
    else:
        filter_label = (
            "hitam / statis / cutscene" if args.filter_cutscene else "hitam / statis"
        )
        print(
            f"{'[3/4]' if remote else '[2/3]'} saring {len(raw)} kandidat "
            f"({filter_label})"
        )
        passed = []
        for c in raw:
            reason = reject_reason(c)
            if reason:
                print(f"      buang {c.start:7.1f}s ({c.duration:4.1f}s): {reason}")
            else:
                passed.append(c)
        clips = sorted(passed, key=lambda c: c.score, reverse=True)[: args.top]
        if len(clips) < args.top:
            print(f"      hanya {len(clips)}/{args.top} kandidat lolos saringan")

    if not clips:
        print("semua kandidat tersaring. Coba --no-filter atau turunkan ambang.")
        return 1

    snap_transcripts: dict[tuple[float, float], tuple[list[caption.Word], str]] = {}
    if args.snap_sentences:
        print("      snap batas kalimat (whisper)...")
        snap_min = min([c.duration for c in clips] + [args.min_len])
        snap_max = max([c.duration for c in clips] + [args.max_len, 5.0]) + 1.0
        clips, snap_transcripts = snap_clips_to_sentences(
            clips,
            src,
            lang=args.caption_lang,
            model_size=args.caption_model,
            prompt=args.caption_prompt,
            nsp=args.caption_nsp,
            min_len=snap_min,
            max_len=snap_max,
            use_cache=not args.no_cache,
        )

    print(f"{'[3/4]' if remote else '[2/3]'} {len(clips)} kandidat final")
    for i, c in enumerate(clips, 1):
        print(
            f"      #{i:02d}  {c.start:7.1f}s -> {c.end:7.1f}s  "
            f"({c.duration:4.1f}s)  skor {c.score:.2f}"
        )

    timings["select_s"] = round(time.monotonic() - t_select, 1)

    contact_sheet = None
    if args.contact_sheet:
        sheet_src = proxy if remote is not None else src
        contact_sheet = review.build_contact_sheet(
            sheet_src, clips, args.outdir / "contact-sheet.jpg"
        )
        if contact_sheet is not None:
            print(f"      contact sheet: {contact_sheet}")

    timings["download_s"] = 0.0
    # Dry run hanya butuh proxy untuk contact sheet, jadi jangan unduh
    # window video berkualitas penuh — hemat bandwidth dan disk.
    if remote is not None and not args.dry_run:
        print(f"[4/4] unduh {len(clips)} window video (fragment terpilih)")
        t_download = time.monotonic()
        fetch_dir = (
            Path.home()
            / ".cache"
            / "clip-studio"
            / "fetch"
            / f"{remote.video_id}-{os.getpid()}"
        )
        plan = [(max(0.0, c.start - 1.5), min(dur, c.end + 1.5)) for c in clips]
        got = remote.fetch(plan, fetch_dir, audio=src)
        timings["download_s"] = round(time.monotonic() - t_download, 1)
        for c, (wp, ws, _we) in zip(clips, got):
            windows[(c.start, c.end)] = (wp, c.start - ws)
        total_mb = sum(p.stat().st_size for p, _ in windows.values()) / 1e6
        dl, secs = getattr(remote, "last_download", (0, 0.0))
        speed = (dl / 1e6 / secs) if secs else 0.0
        print(
            f"      {len(windows)} window, {total_mb:.1f} MB di disk; "
            f"{dl / 1e6:.1f} MB terunduh dalam {secs:.1f}s ({speed:.2f} MB/s)"
        )

    args.outdir.mkdir(parents=True, exist_ok=True)
    caps = None
    if args.captions:
        style_name = args.caption_style
        style_cfg = caption.CAPTION_STYLES[style_name]
        words = (
            args.caption_words if args.caption_words is not None else style_cfg["words"]
        )
        box = args.caption_box if args.caption_box is not None else style_cfg["box"]
        uppercase = (
            args.caption_uppercase
            if args.caption_uppercase is not None
            else style_cfg["uppercase"]
        )
        caps = {
            "lang": args.caption_lang,
            "model": args.caption_model,
            "words": words,
            "pos": args.caption_pos,
            "prompt": args.caption_prompt,
            "source": args.caption_source,
            "nsp": args.caption_nsp,
            "ocr": args.caption_ocr,
            "box": box,
            "seam": args.facecam_ratio,
            "style": style_name,
            "uppercase": uppercase,
            "animation": args.caption_animation,
            "cache": not args.no_cache,
        }
        print(
            f"      caption: model={args.caption_model} "
            f"bahasa={args.caption_lang or 'auto'} style={style_name}"
        )

    layout = args.layout
    overlay = None
    if tpl is not None:
        # template menangani komposisi sendiri; layout lama tidak dipakai
        layout = "single"
        overlay = templates.build_overlay(
            tpl,
            title=args.title or "",
            hook=args.hook or "",
            tag=args.tag or "",
            outdir=args.outdir,
            hook_duration=args.hook_duration,
            hook_style=args.hook_style,
        )
        print(f"      overlay template: {overlay['path'].name}")
    elif layout == "split" and facecam is None:
        print(
            "      facecam tidak terdeteksi → fallback ke layout single.\n"
            "      set manual: --facecam x,y,w,h"
        )
        layout = "single"

    hook_overlay = None
    if args.hook_overlay:
        if tpl is not None:
            raise SystemExit("--hook-overlay tidak bisa digabung dengan --template")
        if not args.vertical:
            raise SystemExit("--hook-overlay butuh --vertical (kanvas 1080x1920)")
        if not args.hook:
            raise SystemExit('--hook-overlay butuh --hook "teks hook"')
        hook_overlay = templates.build_overlay(
            templates.HOOK_OVERLAY,
            hook=args.hook,
            tag=args.tag,
            outdir=args.outdir,
            hook_duration=args.hook_duration,
            hook_style=args.hook_style,
        )
        print(f"      overlay hook: {hook_overlay['path'].name}")

    if caps is not None:
        if caps["pos"] == "auto":
            # split: caption di perbatasan panel, jangan menutupi gameplay
            caps["pos"] = "seam" if layout == "split" else "bottom"
        print(f"      caption posisi: {caps['pos']} (layout {layout})")

    print(f"{'[4/4]' if remote else '[3/3]'} export ke {args.outdir}/")

    def source_for(c: Clip) -> tuple[Path, float]:
        if remote is not None:
            return windows[(c.start, c.end)]
        return src, c.start

    manifest = []
    rect = None
    if game_rect_override is not None:
        gx, gy, gw, gh = game_rect_override
        rect = (gw, gh, gx, gy)
    if layout == "split" and rect is None:
        wsrc, wstart = source_for(clips[0])
        rect = detect_content_rect(wsrc, wstart + 1.0, src_size)
        print(
            f"      area gameplay terdeteksi: {rect[0]}x{rect[1]} di ({rect[2]},{rect[3]})"
        )
    elif layout == "split" and rect is not None:
        print(
            f"      area gameplay manual: {rect[0]}x{rect[1]} di ({rect[2]},{rect[3]})"
        )
    subs_crop = args.hide_src_subs
    if subs_crop is None:
        subs_crop = 0.12 if tpl is not None else 0.0
    if subs_crop:
        print(f"      subtitle bawaan game dipotong {subs_crop * 100:.0f}% bawah")

    signals = {k: v for k, v in meta.items() if k != "components"}
    if tpl is not None:
        canvas_w, canvas_h = tpl.size
    elif args.vertical:
        canvas_w, canvas_h = 1080, 1920
    else:
        canvas_w, canvas_h = _even(src_size[0]), _even(src_size[1])

    hashtags = args.hashtags
    if hashtags and hashtags.strip().lower() == "auto":
        context = " ".join(
            part
            for part in (
                args.title,
                args.hook,
                args.post_caption,
                args.thumbnail_text,
                remote.title if remote is not None else args.input,
            )
            if part
        )
        hashtags = auto_hashtags(context)

    payload: dict = {
        "source": args.input if remote is not None else str(src),
        "duration": dur,
        "signals": signals,
        "vertical": canvas_h > canvas_w,
        "canvas": [canvas_w, canvas_h],
        "clips": manifest,
        "timings": dict(timings),
    }
    if contact_sheet is not None:
        payload["contact_sheet"] = contact_sheet.name
    if tpl is not None:
        payload["template"] = {
            "key": tpl.key,
            "name": tpl.name,
            "canvas": list(tpl.size),
            "title": args.title,
        }
    if hook_overlay is not None:
        payload["hook_overlay"] = {
            "hook": args.hook,
            "tag": args.tag,
            "duration": args.hook_duration,
            "style": args.hook_style,
        }
    if layout == "split":
        payload["facecam_ratio"] = args.facecam_ratio
    if args.reframe == "face" and layout == "single":
        payload["reframe"] = "face"
    if remote is not None:
        payload["fetch"] = {
            "audio": str(src),
            "audio_mb": round(src.stat().st_size / 1e6, 1),
            "proxy": str(proxy),
            "proxy_mb": round(proxy.stat().st_size / 1e6, 1),
            "proxy_size": list(proxy_size or []),
            "video_mb": round(
                sum(p.stat().st_size for p, _ in windows.values()) / 1e6, 1
            ),
            "signals_from_proxy": True,
        }
    if watermark is not None or args.outro is not None:
        payload["branding"] = {
            "watermark": str(args.watermark) if args.watermark else None,
            "watermark_cover": args.watermark_cover if args.watermark else None,
            "outro": str(args.outro) if args.outro else None,
            "outro_mute": args.outro_mute if args.outro else None,
        }
    if args.post_caption or hashtags or args.post_auto:
        payload["post_caption"] = {
            "caption": args.post_caption,
            "hashtags": hashtags,
            "auto": args.post_auto,
        }

    if args.dry_run:
        # Dry run tidak meng-encode, tapi tetap simpan manifest berisi
        # kandidat + contact sheet supaya dashboard bisa menampilkan hasilnya
        # dan job tetap ada setelah API restart.
        candidates = [
            {
                "index": i,
                "start": c.start,
                "end": c.end,
                "duration": c.duration,
                "score": c.score,
            }
            for i, c in enumerate(clips, 1)
        ]
        timings["total_s"] = round(time.monotonic() - t_start, 1)
        payload["timings"] = timings
        payload["clips"] = manifest
        payload["candidates"] = candidates
        payload["dry_run"] = True
        args.outdir.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(args.outdir / "manifest.json", payload)
        print("      manifest.json (dry run)")
        if contact_sheet is not None:
            print(f"      contact sheet: {contact_sheet}")
        return 0

    t_export = time.monotonic()
    for i, c in enumerate(clips, 1):
        t_clip = time.monotonic()
        if caps is not None:
            print(f"      #{i:02d} transkripsi...", flush=True)
        wsrc, wstart = source_for(c)
        pre_words = None
        pre_lang = None
        snapped = snap_transcripts.get((c.start, c.end))
        if snapped:
            abs_words, language = snapped
            pre_words = [
                caption.Word(
                    word.start - wstart,
                    word.end - wstart,
                    word.text,
                )
                for word in abs_words
                if word.end > wstart and word.start < wstart + c.duration
            ]
            pre_lang = language if pre_words else None
            if not pre_words:
                pre_words = None
        out, cap_info = export(
            wsrc,
            Clip(wstart, wstart + c.duration, c.score, c.peak),
            i,
            args.outdir,
            args.vertical,
            args.crf,
            caps=caps,
            src_size=src_size,
            layout=layout,
            facecam=facecam,
            facecam_ratio=args.facecam_ratio,
            facecam_fill=args.facecam_fill,
            loudnorm=args.loudnorm,
            game_rect=rect,
            game_fit=args.game_fit,
            subs_crop=subs_crop,
            out_stem=remote.video_id if remote is not None else None,
            watermark=watermark,
            overlay=overlay,
            hook_overlay=hook_overlay,
            reframe=args.reframe,
            words_override=pre_words,
            language_override=pre_lang,
        )
        if args.outro is not None:
            out = append_outro(out, args.outro, args.crf, args.outro_mute)
        poster = None
        poster_at = min(
            max(0.12, c.peak - c.start),
            max(0.12, c.duration - 0.12),
        )
        if args.poster:
            poster = make_poster(out, poster_at, out.with_suffix(".poster.jpg"))
        thumb = None
        if args.thumbnail:
            auto_text = (
                args.thumbnail_text
                or args.title
                or args.hook
                or args.post_caption
                or ""
            )
            if not auto_text and cap_info and args.caption_source == "streamer":
                auto_text = caption.first_srt_text(
                    args.outdir / "captions" / cap_info["srt"]
                )
            if not auto_text:
                auto_text = remote.title if remote is not None else src.stem
            thumb_frame = poster
            temp_frame = None
            if thumb_frame is None:
                temp_frame = out.with_suffix(".thumb-frame.jpg")
                thumb_frame = make_poster(out, poster_at, temp_frame)
            if thumb_frame is not None:
                thumb = templates.render_thumbnail(
                    thumb_frame,
                    " ".join(auto_text.replace("**", "").split()[:14]),
                    canvas_w,
                    canvas_h,
                    out.with_suffix(".thumb.jpg"),
                    args.thumbnail_style,
                )
            if temp_frame is not None:
                temp_frame.unlink(missing_ok=True)
        post_file = None
        if args.post_caption or hashtags or args.post_auto:
            parts: list[str] = []
            if args.post_caption:
                parts.append(args.post_caption.strip())
            elif args.post_auto:
                auto_text = args.thumbnail_text or args.title or args.hook or ""
                if not auto_text and cap_info and args.caption_source == "streamer":
                    auto_text = caption.first_srt_text(
                        args.outdir / "captions" / cap_info["srt"]
                    )
                if not auto_text:
                    auto_text = remote.title if remote is not None else src.stem
                parts.append(" ".join(auto_text.replace("**", "").split()[:14]))
            if hashtags:
                parts.append(hashtags.strip())
            text = " ".join(part for part in parts if part)
            if text:
                post_file = out.with_name(out.stem + ".caption.txt")
                post_file.write_text(text + "\n", encoding="utf-8")
        size_mb = out.stat().st_size / 1e6
        note = ""
        if cap_info:
            note = f"  [sub {cap_info['language']}, {cap_info['lines']} baris + SRT]"
        elif caps is not None:
            note = "  [tanpa caption]"
        print(f"      {out.name}  {size_mb:.1f} MB{note}")
        entry = {**asdict(c), "file": out.name, "size_mb": round(size_mb, 2)}
        if tpl is not None:
            entry["template"] = tpl.key
        if cap_info:
            entry["captions"] = cap_info
        if poster is not None:
            entry["poster"] = poster.name
        if thumb is not None:
            entry["thumbnail"] = thumb.name
        if watermark is not None:
            entry["watermark"] = {
                "file": args.watermark.name,
                "pos": args.watermark_pos,
                "width_pct": args.watermark_width,
                "opacity": args.watermark_opacity,
                "cover": args.watermark_cover,
            }
        if args.outro is not None:
            entry["outro"] = args.outro.name
        if post_file is not None:
            entry["post_caption"] = {
                "file": post_file.name,
                "hashtags": hashtags,
                "auto": args.post_auto,
            }
        entry["render_s"] = round(time.monotonic() - t_clip, 1)
        manifest.append(entry)

        # Simpan progres per klip: kalau klip berikutnya gagal, klip yang
        # sudah jadi tetap tercatat dan tidak dipotong ulang oleh dedupe.
        payload["timings"] = {
            **timings,
            "export_s": round(time.monotonic() - t_export, 1),
        }
        _write_json_atomic(args.outdir / "manifest.json", payload)

    timings["export_s"] = round(time.monotonic() - t_export, 1)
    timings["total_s"] = round(time.monotonic() - t_start, 1)
    payload["timings"] = timings
    payload["clips"] = manifest
    _write_json_atomic(args.outdir / "manifest.json", payload)
    print("      manifest.json")
    print(
        "      waktu: "
        f"sumber {timings['source_s']:.0f}s, sinyal {timings['signals_s']:.0f}s, "
        f"pilih {timings['select_s']:.0f}s, unduh {timings['download_s']:.0f}s, "
        f"export {timings['export_s']:.0f}s, total {timings['total_s']:.0f}s"
    )
    if fetch_dir is not None and not args.keep_fetch:
        shutil.rmtree(fetch_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
