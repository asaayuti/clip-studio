"""Deteksi facecam, tracking wajah, panel stats, dan cropdetect."""

from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np

from media import even, run

DARK_LUMA = 8
YUNET_MODEL = Path(
    os.environ.get("CLIP_STUDIO_YUNET_MODEL")
    or (
        Path(__file__).resolve().parent
        / "assets"
        / "models"
        / "face_detection_yunet_2023mar.onnx"
    )
).expanduser()
YUNET_SCORE = 0.7
YUNET_FPS = 2
FACE_EXPAND_X = 4.5
FACE_EXPAND_Y = 2.2
FACE_BIAS_Y = 0.06


def detect_content_rect(
    src: Path, at: float, src_size: tuple[int, int]
) -> tuple[int, int, int, int]:
    """
    Deteksi area gambar sebenarnya (buang letterbox/pillarbox) pakai cropdetect.
    Fallback ke seluruh frame kalau gagal.
    """
    res = run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{max(0.0, at):.3f}",
            "-i",
            str(src),
            "-frames:v",
            "1",
            "-vf",
            "cropdetect=24:2:0",
            "-f",
            "null",
            "-",
        ]
    )
    text = (res.stderr or b"").decode(errors="replace")
    hits = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", text)
    if not hits:
        return (src_size[0], src_size[1], 0, 0)
    w, h, x, y = (int(v) for v in hits[-1])
    if w < 64 or h < 64 or w > src_size[0] or h > src_size[1]:
        return (src_size[0], src_size[1], 0, 0)
    return (w, h, x, y)


def _detect_sample_size(src_size: tuple[int, int]) -> tuple[int, int]:
    """Resolusi sampel deteksi; sisi terpanjang 640 px, tetap genap."""
    w, h = src_size
    if w <= 0 or h <= 0:
        return 640, 360
    if w >= h:
        return 640, max(64, even(round(640 * h / w)))
    return max(64, even(round(640 * w / h))), 640


def _sample_rgb(
    src: Path,
    at: float,
    dur: float,
    width: int,
    height: int,
    fps: int,
) -> np.ndarray:
    """Sampel frame RGB untuk deteksi wajah; array (n, h, w, 3) uint8."""
    res = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, at):.3f}",
            "-i",
            str(src),
            "-t",
            str(dur),
            "-vf",
            f"fps={fps},scale={width}:{height}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    frame_bytes = width * height * 3
    n = len(res.stdout) // frame_bytes if res.stdout else 0
    if n < 1:
        return np.empty((0, height, width, 3), dtype=np.uint8)
    return np.frombuffer(res.stdout[: n * frame_bytes], np.uint8).reshape(
        n, height, width, 3
    )


def _load_yunet(width: int, height: int):
    """Muat model YuNet opsional. Return (cv2, detector, alasan_gagal)."""
    try:
        import cv2
    except ImportError:
        return None, None, "opencv-python-headless belum terpasang"
    if not hasattr(cv2, "FaceDetectorYN"):
        return None, None, "OpenCV tidak memiliki FaceDetectorYN"
    if not YUNET_MODEL.is_file():
        return None, None, f"model tidak ada: {YUNET_MODEL}"
    try:
        detector = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL), "", (width, height), YUNET_SCORE, 0.3, 5000
        )
        detector.setInputSize((width, height))
    except Exception as exc:  # model rusak / versi OpenCV tidak cocok
        return None, None, f"gagal memuat model: {exc}"
    return cv2, detector, None


def _facecam_from_face(
    face: tuple[float, float, float, float],
    sw: int,
    sh: int,
) -> tuple[int, int, int, int] | None:
    """Perluas box wajah (piksel sampel) menjadi perkiraan panel facecam."""
    x, y, w, h = face
    if w <= 0 or h <= 0:
        return None
    cx = (x + w / 2) / sw
    cy = (y + h / 2) / sh + FACE_BIAS_Y
    bw = w * FACE_EXPAND_X / sw
    bh = h * FACE_EXPAND_Y / sh
    # area cam overlay biasanya 10-42% lebar dan 12-58% tinggi frame
    if not (0.10 <= bw <= 0.42 and 0.12 <= bh <= 0.58):
        return None
    x0 = max(0, round((cx - bw / 2) * sw))
    x1 = min(sw, round((cx + bw / 2) * sw))
    y0 = max(0, round((cy - bh / 2) * sh))
    y1 = min(sh, round((cy + bh / 2) * sh))
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return None
    return x0, y0, x1 - x0, y1 - y0


def detect_facecam_yunet(
    src: Path, at: float, src_size: tuple[int, int], dur: float = 30.0
) -> tuple[int, int, int, int] | None:
    """
    Deteksi facecam dengan YuNet: wajah dikelompokkan antar-frame, lalu
    box wajah terbesar yang konsisten diperluas menjadi area panel.

    Butuh opencv-python-headless dan model di assets/models/. Kalau tidak
    tersedia, pemanggil bisa fallback ke heuristik warna kulit.
    """
    sw, sh = _detect_sample_size(src_size)
    cv2, detector, reason = _load_yunet(sw, sh)
    if detector is None:
        print(f"      YuNet tidak tersedia: {reason}")
        return None

    frames = _sample_rgb(src, at, dur, sw, sh, YUNET_FPS)
    if frames.shape[0] < 3:
        print("      YuNet: frame sampel kurang")
        return None

    boxes: list[tuple[float, float, float, float]] = []
    for frame in frames:
        bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        _, faces = detector.detect(bgr)
        if faces is None:
            continue
        for face in faces:
            x, y, w, h = (float(v) for v in face[:4])
            score = float(face[-1])
            if score >= YUNET_SCORE and w >= 10 and h >= 10:
                boxes.append((x, y, w, h))

    if not boxes:
        print("      YuNet: wajah tidak terdeteksi di sampel")
        return None

    centers = np.array(
        [[b[0] + b[2] / 2, b[1] + b[3] / 2] for b in boxes], dtype=np.float32
    )
    # pilih cluster wajah yang paling sering muncul (facecam stabil)
    best_idx = 0
    best_count = -1
    for i, (cx, cy) in enumerate(centers):
        dist = np.hypot(
            (centers[:, 0] - cx) / sw,
            (centers[:, 1] - cy) / sh,
        )
        count = int((dist < 0.10).sum())
        if count > best_count:
            best_idx, best_count = i, count
    bx, by = centers[best_idx]
    dist = np.hypot((centers[:, 0] - bx) / sw, (centers[:, 1] - by) / sh)
    cluster = [b for b, d in zip(boxes, dist) if d < 0.10]
    face = tuple(float(v) for v in np.median(np.asarray(cluster), axis=0))
    cam = _facecam_from_face(face, sw, sh)  # type: ignore[arg-type]
    if cam is None:
        print(f"      YuNet: box wajah tidak wajar ({best_count} deteksi)")
        return None

    sx, sy = src_size[0] / sw, src_size[1] / sh
    rect = (
        int(cam[0] * sx),
        int(cam[1] * sy),
        int(cam[2] * sx),
        int(cam[3] * sy),
    )
    if rect[2] <= 64 or rect[3] <= 48:
        return None
    print(f"      YuNet: {best_count} deteksi konsisten -> {rect}")
    return rect


def detect_facecam_skin(
    src: Path, at: float, src_size: tuple[int, int], dur: float = 30.0
) -> tuple[int, int, int, int] | None:
    """
    Fallback heuristik warna kulit:
    sampel ~20 frame kecil, hitung peta "sering ada kulit", pilih kuadran
    terkuat, ambil bbox-nya lalu lebarkan 1,6x.

    Ini bukan face detection sungguhan — cukup untuk cam overlay di sudut,
    dan selalu bisa ditimpa manual dengan --facecam x,y,w,h.
    """
    sw, sh = 320, 180
    raw = _sample_rgb(src, at, dur, sw, sh, 1)
    n = raw.shape[0]
    if n < 3:
        return None

    frames = raw.astype(np.float32)
    r, g, b = frames[..., 0], frames[..., 1], frames[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    skin = (y > 60) & (cb > 77) & (cb < 130) & (cr > 133) & (cr < 180)
    heat = skin.mean(axis=0)

    qh, qw = sh // 2, sw // 2
    quads = {
        "kiri-bawah": (slice(qh, sh), slice(0, qw)),
        "kanan-bawah": (slice(qh, sh), slice(qw, sw)),
        "kiri-atas": (slice(0, qh), slice(0, qw)),
        "kanan-atas": (slice(0, qh), slice(qw, sw)),
    }
    name = max(quads, key=lambda k: heat[quads[k]].mean())
    rows_sl, cols_sl = quads[name]
    q = heat[rows_sl, cols_sl]
    rows = q.mean(axis=1)
    cols = q.mean(axis=0)
    if rows.max() <= 0 or cols.max() <= 0:
        return None

    ri = np.where(rows > rows.max() * 0.35)[0]
    ci = np.where(cols > cols.max() * 0.35)[0]
    if ri.size == 0 or ci.size == 0:
        return None

    x0 = cols_sl.start + int(ci.min())
    x1 = cols_sl.start + int(ci.max())
    y0 = rows_sl.start + int(ri.min())
    y1 = rows_sl.start + int(ri.max())

    # lebarkan supaya badan ikut, bukan cuma wajah
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w = (x1 - x0) * 1.7
    h = (y1 - y0) * 1.7
    x0, y0 = max(0, int(cx - w / 2)), max(0, int(cy - h / 2))
    x1, y1 = min(sw, int(cx + w / 2)), min(sh, int(cy + h / 2))

    # wajar atau tidak: cam overlay biasanya 10-40% lebar, 12-55% tinggi
    if not (0.10 <= (x1 - x0) / sw <= 0.42 and 0.12 <= (y1 - y0) / sh <= 0.58):
        return None

    sx, sy = src_size[0] / sw, src_size[1] / sh
    rect = (int(x0 * sx), int(y0 * sy), int((x1 - x0) * sx), int((y1 - y0) * sy))
    return rect if rect[2] > 64 and rect[3] > 48 else None


def detect_facecam(
    src: Path,
    at: float,
    src_size: tuple[int, int],
    dur: float = 30.0,
    method: str = "auto",
) -> tuple[int, int, int, int] | None:
    """Deteksi facecam: YuNet kalau tersedia, dengan fallback heuristik skin."""
    if method not in ("auto", "yunet", "skin"):
        raise ValueError(f"metode deteksi tidak dikenal: {method}")
    if method in ("auto", "yunet"):
        cam = detect_facecam_yunet(src, at, src_size, dur)
        if cam is not None:
            return cam
        if method == "yunet":
            return None
        print("      fallback ke deteksi warna kulit")
    return detect_facecam_skin(src, at, src_size, dur)


def detect_face_track(
    src: Path,
    at: float,
    dur: float,
    src_size: tuple[int, int],
    fps: int = 2,
    prefer: tuple[int, int, int, int] | None = None,
) -> list[tuple[float, float]]:
    """Lacak pusat wajah per sampel; return [(detik, cx ternormalisasi)]."""
    sw, sh = _detect_sample_size(src_size)
    cv2, detector, reason = _load_yunet(sw, sh)
    if detector is None:
        print(f"      face track tidak tersedia: {reason}")
        return []
    frames = _sample_rgb(src, at, dur, sw, sh, fps)
    if frames.shape[0] < 3:
        return []

    prefer_cx = prefer_cy = None
    if prefer is not None:
        px, py, pw, ph = prefer
        prefer_cx = (px + pw / 2) / src_size[0]
        prefer_cy = (py + ph / 2) / src_size[1]

    values: list[float] = []
    last_cx: float | None = None
    for frame in frames:
        bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        _, faces = detector.detect(bgr)
        candidates: list[tuple[float, float, float]] = []
        if faces is not None:
            for face in faces:
                x, y, w, h = (float(v) for v in face[:4])
                score = float(face[-1])
                if score < YUNET_SCORE or w < 8 or h < 8:
                    continue
                cx = (x + w / 2) / sw
                cy = (y + h / 2) / sh
                candidates.append((w * h, cx, cy))
        chosen = None
        if candidates:
            pool = candidates
            if prefer_cx is not None and prefer_cy is not None:
                inside = [
                    c
                    for c in pool
                    if abs(c[1] - prefer_cx) < 0.12 and abs(c[2] - prefer_cy) < 0.15
                ]
                pool = inside or pool
            if last_cx is not None:
                near = [c for c in pool if abs(c[1] - last_cx) < 0.15]
                pool = near or pool
            chosen = max(pool, key=lambda c: c[0])
        values.append(chosen[1] if chosen is not None else np.nan)
        if chosen is not None:
            last_cx = chosen[1]

    arr = np.asarray(values, dtype=np.float32)
    good = np.isfinite(arr)
    if not good.any():
        return []
    idx = np.arange(arr.size)
    arr = np.interp(idx, idx[good], arr[good])
    # haluskan lintasan supaya crop tidak bergerak kasar
    kernel = np.ones(5, dtype=np.float32) / 5.0
    padded = np.pad(arr, (2, 2), mode="edge")
    arr = np.convolve(padded, kernel, mode="valid")
    return [(i / fps, float(arr[i])) for i in range(arr.size)]


def face_crop_expression(
    points: list[tuple[float, float]],
    src_size: tuple[int, int],
    out_w: int,
    out_h: int,
) -> tuple[str, int]:
    """Ekspresi x(t) + offset y untuk crop vertikal yang mengikuti wajah."""
    if not points:
        return "0", 0
    sw, sh = src_size
    scale = max(out_w / sw, out_h / sh)
    scaled_w = sw * scale
    scaled_h = sh * scale
    max_x = max(0.0, scaled_w - out_w)
    y = max(0, round((scaled_h - out_h) / 2))
    xs = [min(max(cx * scaled_w - out_w / 2, 0.0), max_x) for _, cx in points]
    times = [t for t, _ in points]
    expr = f"{int(round(xs[-1]))}"
    for i in range(len(times) - 2, -1, -1):
        expr = f"if(lt(t,{times[i + 1]:.2f}),{int(round(xs[i]))},{expr})"
    return expr, y


def _panel_crop(
    src_size: tuple[int, int],
    cam: tuple[int, int, int, int] | None,
) -> tuple[int, int, int, int]:
    """Area gameplay tanpa facecam yang menempel di salah satu tepi frame."""
    sw, sh = src_size
    x0 = y0 = 0
    cw, ch = sw, sh
    if cam is not None:
        cx, cy, cwid, chei = cam
        edge_x = max(2, round(sw * 0.02))
        edge_y = max(2, round(sh * 0.02))
        if cwid < sw * 0.6 and cx <= edge_x:
            x0 = min(max(0, cx + cwid), max(0, sw - 64))
            cw = sw - x0
        elif cwid < sw * 0.6 and cx + cwid >= sw - edge_x:
            cw = min(sw, max(64, cx))
        elif chei < sh * 0.6 and cy <= edge_y:
            y0 = min(max(0, cy + chei), max(0, sh - 64))
            ch = sh - y0
        elif chei < sh * 0.6 and cy + chei >= sh - edge_y:
            ch = min(sh, max(64, cy))

    cw = min(sw, max(64, cw))
    ch = min(sh, max(64, ch))
    cw -= cw % 2
    ch -= ch % 2
    x0 = min(max(0, x0), max(0, sw - cw))
    y0 = min(max(0, y0), max(0, sh - ch))
    return x0, y0, cw, ch


def panel_stats(
    path: Path,
    start: float,
    dur: float,
    src_size: tuple[int, int],
    cam: tuple[int, int, int, int] | None = None,
    fps: int = 4,
) -> dict:
    """
    Statistik cepat satu kandidat: rasio frame hitam + gerakan panel gameplay.

    Facecam yang menempel di tepi (kiri/kanan/atas/bawah) dikeluarkan dari
    crop, supaya gerakan wajah streamer tidak dihitung sebagai gerakan game.
    """
    x0, y0, cw, ch = _panel_crop(src_size, cam)
    if cw < 32 or ch < 32:
        return {"black": 0.0, "motion": 0.0, "frames": 0}

    res = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-t",
            f"{dur:.3f}",
            "-i",
            str(path),
            "-vf",
            f"crop={cw}:{ch}:{x0}:{y0},fps={fps},scale=64:36,format=gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    raw = res.stdout
    fw, fh = 64, 36
    n = len(raw) // (fw * fh) if raw else 0
    if n < 2:
        return {"black": 1.0, "motion": 0.0, "frames": n}

    frames = (
        np.frombuffer(raw[: n * fw * fh], np.uint8)
        .reshape(n, fh, fw)
        .astype(np.float32)
    )
    luma = frames.mean(axis=(1, 2))
    motion = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    return {
        "black": float((luma < DARK_LUMA).mean()),
        "motion": float(np.median(motion)) if motion.size else 0.0,
        "frames": n,
    }
