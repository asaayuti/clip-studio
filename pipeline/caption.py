"""
caption.py — subtitle otomatis bergaya Reels/TikTok untuk satu klip.

Alur: rentang klip -> wav 16k mono -> faster-whisper (word-level) -> chunk
2-3 kata -> ASS dengan kata aktif berwarna -> burn-in lewat libass.

Semua CPU (int8). Model di-cache selama proses hidup, jadi 8 klip = 1x load.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_MODEL = None
_MODEL_KEY = None

_OCR = None

OCR_BAND_TOP = 0.72
OCR_BAND_BOTTOM = 0.94
OCR_MIN_SCORE = 0.5
OCR_MIN_ALNUM = 3

# Gaya caption. default = perilaku lama; bold/boxed/clean mengambil ide Chopify.
CAPTION_STYLES: dict[str, dict] = {
    "default": {
        "font": "DejaVu Sans",
        "active": "&H0033E1FF&",  # kuning-oranye
        "outline": 0.07,
        "outline_box": 0.14,
        "shadow": 0.03,
        "words": 3,
        "box": True,
        "uppercase": True,
    },
    "bold": {
        "font": "Anton",
        "active": "&H00007AFF&",  # oranye #FF7A00 (BGR)
        "outline": 0.12,
        "outline_box": 0.16,
        "shadow": 0.04,
        "words": 2,
        "box": False,
        "uppercase": True,
    },
    "boxed": {
        "font": "DejaVu Sans",
        "active": "&H0000FFFF&",  # kuning #FFFF00 (BGR)
        "outline": 0.08,
        "outline_box": 0.18,
        "shadow": 0.0,
        "words": 3,
        "box": True,
        "uppercase": True,
    },
    "clean": {
        "font": "DejaVu Sans",
        "active": "&H00FFFFFF&",  # putih: tanpa highlight warna
        "outline": 0.06,
        "outline_box": 0.12,
        "shadow": 0.02,
        "words": 4,
        "box": False,
        "uppercase": False,
    },
    "neon": {
        "font": "Anton",
        "active": "&H00FFFF00&",  # cyan #00FFFF (BGR)
        "outline": 0.12,
        "outline_box": 0.16,
        "shadow": 0.05,
        "words": 2,
        "box": False,
        "uppercase": True,
    },
    "retro": {
        "font": "DejaVu Sans",
        "active": "&H0000A5FF&",  # oranye #FFA500 (BGR)
        "outline": 0.07,
        "outline_box": 0.18,
        "shadow": 0.03,
        "words": 3,
        "box": True,
        "uppercase": True,
    },
}


def load_model(size: str = "small"):
    """Cache model supaya tidak load ulang tiap klip."""
    global _MODEL, _MODEL_KEY
    if _MODEL is None or _MODEL_KEY != size:
        from faster_whisper import WhisperModel

        _MODEL = WhisperModel(
            size,
            device="cpu",
            compute_type="int8",
            cpu_threads=max(1, os.cpu_count() or 4),
        )
        _MODEL_KEY = size
    return _MODEL


@dataclass
class Word:
    start: float
    end: float
    text: str


def extract_wav(
    video: Path, wav: Path, start: float | None = None, dur: float | None = None
) -> bool:
    """Ambil audio 16k mono; start/dur memotong satu klip dari video panjang."""
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start is not None:
        cmd += ["-ss", f"{max(0.0, start):.3f}"]
    cmd += ["-i", str(video)]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(wav)]

    res = subprocess.run(cmd, capture_output=True)
    return res.returncode == 0 and wav.exists() and wav.stat().st_size > 1024


def _read_wav(wav: Path) -> "np.ndarray":
    """
    Baca wav 16-bit mono jadi float32 [-1, 1] tanpa PyAV.
    faster-whisper memakai av.open() saat diberi path; binding PyAV versi baru
    tidak lagi menerima argumennya, jadi kita suapkan array langsung.
    """
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("wav harus mono 16-bit")
        raw = w.readframes(w.getnframes())

    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(
    wav: Path,
    lang: str | None = None,
    model_size: str = "small",
    prompt: str | None = None,
    nsp: float = 0.6,
) -> tuple[list[Word], str]:
    """Transkripsi satu file wav. Return (words, bahasa terdeteksi)."""
    model = load_model(model_size)
    segments, info = model.transcribe(
        _read_wav(wav),
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
        condition_on_previous_text=False,
        # konteks bahasa membantu ejaan & istilah, mis. slang game Indonesia
        initial_prompt=prompt,
        # audio tanpa dialog (musik/SFX) gampang dipaksa jadi teks oleh whisper;
        # dua ambang ini yang menahan halusinasi paling sering
        no_speech_threshold=nsp,
        log_prob_threshold=-1.0,
    )

    words: list[Word] = []
    for seg in segments:
        if getattr(seg, "no_speech_prob", 0.0) > nsp:
            continue
        for w in seg.words or []:
            text = (w.word or "").strip()
            if text:
                words.append(Word(float(w.start), float(w.end), text))

    return words, (getattr(info, "language", None) or "?")[:2]


ASR_CACHE_VERSION = 1


def _asr_cache_dir() -> Path:
    """Folder cache transkripsi; bisa dioverride lewat env untuk test."""
    override = os.environ.get("CLIP_STUDIO_ASR_CACHE")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CACHE_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".cache"
    return root / "clip-studio" / "asr"


def _asr_cache_key(
    src: Path,
    start: float,
    dur: float,
    lang: str | None,
    model_size: str,
    prompt: str | None,
    nsp: float,
) -> str:
    """Kunci berdasarkan file sumber + window + opsi model, bukan isi wav."""
    try:
        stat = src.stat()
        stamp = f"{src.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"
    except OSError:
        stamp = str(src)
    raw = "|".join(
        [
            str(ASR_CACHE_VERSION),
            stamp,
            f"{start:.3f}",
            f"{dur:.3f}",
            lang or "",
            model_size,
            prompt or "",
            f"{nsp:.3f}",
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _asr_cache_load(path: Path) -> tuple[list[Word], str] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        words = [
            Word(float(item[0]), float(item[1]), str(item[2])) for item in data["words"]
        ]
        return words, str(data["language"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _asr_cache_save(path: Path, words: list[Word], language: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": ASR_CACHE_VERSION,
            "language": language,
            "words": [[w.start, w.end, w.text] for w in words],
        }
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            Path(tmp_name).replace(path)
        except Exception:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError:
        pass


def transcribe_range(
    src: Path,
    start: float,
    dur: float,
    lang: str | None = None,
    model_size: str = "small",
    prompt: str | None = None,
    nsp: float = 0.6,
    use_cache: bool = True,
) -> tuple[list[Word], str]:
    """Transkripsi satu rentang sumber tanpa meninggalkan wav sementara."""
    cache = None
    if use_cache:
        cache = (
            _asr_cache_dir()
            / f"{_asr_cache_key(src, start, dur, lang, model_size, prompt, nsp)}.json"
        )
        hit = _asr_cache_load(cache)
        if hit is not None:
            return hit
    with tempfile.TemporaryDirectory(prefix="clip-snap-") as folder:
        wav = Path(folder) / "range.wav"
        if not extract_wav(src, wav, start=start, dur=dur):
            result: tuple[list[Word], str] = ([], "?")
        else:
            result = transcribe(
                wav, lang=lang, model_size=model_size, prompt=prompt, nsp=nsp
            )
    if cache is not None:
        _asr_cache_save(cache, *result)
    return result


SENTENCE_END = (".", "!", "?", "…")


def sentence_spans(words: list[Word], gap: float = 0.7) -> list[tuple[float, float]]:
    """Gabungkan kata menjadi rentang kalimat berdasarkan jeda dan tanda baca."""
    if not words:
        return []
    spans: list[tuple[float, float]] = []
    start = words[0].start
    end = words[0].end
    for prev, word in zip(words, words[1:]):
        if word.start - end > gap or prev.text.endswith(SENTENCE_END):
            spans.append((start, end))
            start = word.start
        end = max(end, word.end)
    spans.append((start, end))
    return spans


BREAK_AFTER = tuple(".!?…,;:")

# kalimat yang hampir selalu halusinasi whisper saat audio cuma musik
HALLUCINATIONS = {
    "you",
    "you.",
    "thank you",
    "thank you.",
    "thanks",
    "thanks.",
    "thank you very much",
    "thanks for watching",
    "subscribe",
    "please subscribe",
    "bye",
    "bye.",
    "okay",
    "ok",
}


def _enough_speech(words: list[Word]) -> bool:
    """
    Tolak transkrip yang isinya terlalu tipis: audio musik/SFX sering dipaksa
    whisper jadi satu-dua kata ("YOU", "THANK YOU"). Lebih baik tanpa sub
    daripada sub ngawur.
    """
    if len(words) < 2:
        return False
    speech = sum(max(0.0, w.end - w.start) for w in words)
    if speech < 1.0:
        return False
    joined = " ".join(w.text for w in words).strip().lower()
    return joined not in HALLUCINATIONS


def chunk_words(
    words: list[Word],
    max_words: int = 3,
    max_chars: int = 14,
    max_dur: float = 2.4,
    gap: float = 0.5,
) -> list[list[Word]]:
    """Kelompokkan kata jadi baris pendek yang enak dibaca di layar HP."""
    chunks: list[list[Word]] = []
    cur: list[Word] = []

    for w in words:
        if cur:
            text_len = sum(len(x.text) + 1 for x in cur) + len(w.text)
            too_long = (
                len(cur) >= max_words
                or text_len > max_chars
                or w.end - cur[0].start > max_dur
                or w.start - cur[-1].end > gap
            )
            if too_long:
                chunks.append(cur)
                cur = []
        cur.append(w)
        if w.text.endswith(BREAK_AFTER):
            chunks.append(cur)
            cur = []

    if cur:
        chunks.append(cur)

    # buang chunk yang isinya cuma tanda baca
    return [c for c in chunks if any(re.search(r"\w", w.text) for w in c)]


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    """Escape karakter yang punya arti di ASS."""
    return (
        text.replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", "\\N")
    )


def _ocr_engine():
    """Muat RapidOCR (model PaddleOCR via ONNX) sekali per proses."""
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR = RapidOCR()
    return _OCR


def _ocr_text_ok(result) -> bool:
    """Terima hasil OCR hanya jika ada teks alfabet yang cukup yakin."""
    for item in result or []:
        try:
            text = str(item[1])
            score = float(item[2])
        except (IndexError, TypeError, ValueError):
            continue
        if score >= OCR_MIN_SCORE and sum(ch.isalnum() for ch in text) >= OCR_MIN_ALNUM:
            return True
    return False


def ocr_frame_texts(
    video: Path,
    at: float,
    src_size: tuple[int, int],
    band: bool = True,
    scale: int = 1,
) -> list[tuple[str, float]]:
    """Baca teks OCR satu frame; band=True hanya area subtitle bawah."""
    width, height = src_size
    if band:
        out_w = width
        out_h = max(2, int(height * (OCR_BAND_BOTTOM - OCR_BAND_TOP))) // 2 * 2
        band_y = int(height * OCR_BAND_TOP) // 2 * 2
        vf = f"crop={out_w}:{out_h}:0:{band_y}"
    else:
        out_w, out_h = width, height
        vf = "null"
    if scale > 1:
        vf += f",scale=iw*{scale}:ih*{scale}"
        out_w *= scale
        out_h *= scale
    if out_w < 16 or out_h < 16:
        return []
    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, at):.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-",
        ],
        capture_output=True,
    )
    size = out_w * out_h * 3
    if res.returncode != 0 or len(res.stdout) < size:
        return []
    frame = np.frombuffer(res.stdout[:size], np.uint8).reshape(out_h, out_w, 3)
    result, _ = _ocr_engine()(frame)
    texts: list[tuple[str, float]] = []
    for item in result or []:
        try:
            text = str(item[1]).strip()
            score = float(item[2])
        except (IndexError, TypeError, ValueError):
            continue
        if text and score >= 0.4:
            texts.append((text, score))
    return texts


_SPEAKER_LINE = re.compile(r"^[A-Za-z][A-Za-z'’.\- ]{0,30}:\s*\S")


def is_speaker_subtitle(text: str) -> bool:
    """True kalau teks OCR berbentuk subtitle dialog game `Nama: kalimat`.

    Cutscene GTA memakai pola ini ("Lucia:What is this?"), sedangkan HUD
    map/driving hanya menghasilkan token pendek tanpa titik dua.
    """
    text = " ".join(text.split())
    if not _SPEAKER_LINE.match(text):
        return False
    name, _, line = text.partition(":")
    name = name.strip()
    if not 2 <= len(name) <= 24:
        return False
    # nama orang tidak mengandung angka; buang label HUD seperti "TOPUP 50:"
    if any(ch.isdigit() for ch in name):
        return False
    return sum(ch.isalpha() for ch in line) >= 2


def speaker_subtitle_ratio(
    video: Path,
    start: float,
    dur: float,
    src_size: tuple[int, int],
    samples: int = 8,
    scale: int = 1,
) -> float:
    """Fraksi frame sampel yang punya subtitle `Nama: dialog`.

    Dipakai untuk menolak cutscene: dialog game muncul konsisten di band
    bawah, sementara gameplay hanya punya HUD tanpa pola nama.
    """
    if samples < 1 or dur <= 0:
        return 0.0
    hits = 0
    step = dur / (samples + 1)
    for i in range(1, samples + 1):
        texts = ocr_frame_texts(
            video, start + step * i, src_size, band=True, scale=scale
        )
        if any(is_speaker_subtitle(t) for t, score in texts if score >= OCR_MIN_SCORE):
            hits += 1
    return hits / samples


def _ocr_text_in_range(
    video: Path,
    start: float,
    dur: float,
    src_size: tuple[int, int],
    samples: int = 4,
) -> bool | None:
    """Konfirmasi teks di band subtitle; None kalau RapidOCR tidak terpasang."""
    try:
        _ocr_engine()
    except ImportError:
        return None
    step = dur / (samples + 1)
    for i in range(1, samples + 1):
        texts = ocr_frame_texts(video, start + step * i, src_size, band=True)
        for text, score in texts:
            if (
                score >= OCR_MIN_SCORE
                and sum(ch.isalnum() for ch in text) >= OCR_MIN_ALNUM
            ):
                return True
    return False


def _ocr_frame(
    engine,
    video: Path,
    at: float,
    src_size: tuple[int, int],
    scale: int = 1,
) -> bool:
    """OCR band bawah satu frame; return True kalau ada teks."""
    width, height = src_size
    band_h = max(2, int(height * (OCR_BAND_BOTTOM - OCR_BAND_TOP))) // 2 * 2
    band_y = int(height * OCR_BAND_TOP) // 2 * 2
    if width < 16 or band_h < 16:
        return False
    vf = f"crop={width}:{band_h}:0:{band_y}"
    if scale > 1:
        vf += f",scale=iw*{scale}:ih*{scale}"
    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, at):.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-",
        ],
        capture_output=True,
    )
    out_w = width * scale
    out_h = band_h * scale
    size = out_w * out_h * 3
    if res.returncode != 0 or len(res.stdout) < size:
        return False
    frame = np.frombuffer(res.stdout[:size], np.uint8).reshape(out_h, out_w, 3)
    result, _ = engine(frame)
    return _ocr_text_ok(result)


def _ocr_span(
    engine,
    video: Path,
    start: float,
    a: float,
    b: float,
    src_size: tuple[int, int],
) -> bool:
    """Coba beberapa titik/ukuran dalam satu span subtitle."""
    for frac in (0.5, 0.15, 0.85):
        if _ocr_frame(engine, video, start + a + (b - a) * frac, src_size):
            return True
    return _ocr_frame(engine, video, start + a + (b - a) * 0.5, src_size, scale=2)


def detect_burned_subs(
    video: Path,
    start: float,
    dur: float,
    src_size: tuple[int, int],
    ocr: bool = False,
) -> list[tuple[float, float]]:
    """
    Deteksi rentang waktu subtitle bawaan video (game/film) dari pikselnya:
    ambil band bawah-tengah, cari frame yang punya banyak piksel terang
    (teks putih). Rentang dikembalikan relatif ke awal klip.

    ocr=True memakai RapidOCR (model PaddleOCR via ONNX) untuk mengonfirmasi
    span terang, atau menyapu frame jika tidak ada span yang terdeteksi.
    """
    sw, sh = src_size
    bw = int(sw * 0.76) // 2 * 2
    bh = int(sh * 0.12) // 2 * 2
    bx = (sw - bw) // 2
    by = int(sh * 0.78)
    fps = 10

    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-t",
            f"{dur:.3f}",
            "-i",
            str(video),
            "-vf",
            f"crop={bw}:{bh}:{bx}:{by},fps={fps},format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    )
    buf = res.stdout
    n = len(buf) // (bw * bh)
    if n < 2:
        return []

    frames = np.frombuffer(buf[: n * bw * bh], np.uint8).reshape(n, bh, bw)
    bright = (frames > 190).mean(axis=(1, 2))
    on = bright > 0.004

    spans: list[tuple[float, float]] = []
    s = None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            spans.append((s / fps, i / fps))
            s = None
    if s is not None:
        spans.append((s / fps, len(on) / fps))

    # beri ruang: subtitle sering muncul sedikit sebelum/sesudah suara
    pad = 0.35
    padded = [(max(0.0, a - pad), b + pad) for a, b in spans]
    merged: list[tuple[float, float]] = []
    for a, b in padded:
        if merged and a - merged[-1][1] < 0.5:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    if not ocr:
        return merged

    try:
        engine = _ocr_engine()
    except Exception as exc:
        print(f"      OCR tidak tersedia: {exc}")
        return merged

    if merged:
        # Mode OCR: piksel terang tanpa teks dianggap UI/logo, bukan subtitle.
        confirmed = [
            (a, b)
            for a, b in merged[:8]
            if _ocr_span(engine, video, start, a, b, src_size)
        ]
        if confirmed:
            return confirmed
        # Subtitle pendek bergaya bisa gagal OCR; jangan buang sinyal lemah
        # yang cakupannya kecil. False positive UI panjang tetap dibuang.
        covered = sum(b - a for a, b in merged)
        if covered / max(dur, 0.1) < 0.35:
            return merged
        return []

    # Tidak ada span terang: sapu OCR 1 fps di band bawah.
    hits: list[float] = []
    t = 0.5
    while t < dur:
        if _ocr_frame(engine, video, start + t, src_size):
            hits.append(t)
        t += 1.0
    if not hits:
        return []
    ocr_spans = [(max(0.0, t - 0.6), t + 0.6) for t in hits]
    ocr_merged: list[tuple[float, float]] = []
    for a, b in ocr_spans:
        if ocr_merged and a - ocr_merged[-1][1] < 0.6:
            ocr_merged[-1] = (ocr_merged[-1][0], max(ocr_merged[-1][1], b))
        else:
            ocr_merged.append((a, b))
    return ocr_merged


def _drop_words_in_spans(
    words: list[Word], spans: list[tuple[float, float]]
) -> list[Word]:
    """Buang kata yang jatuh di rentang subtitle bawaan (bukan suara streamer)."""
    if not spans:
        return words
    keep = []
    for w in words:
        mid = (w.start + w.end) / 2
        if not any(a <= mid <= b for a, b in spans):
            keep.append(w)
    return keep


def build_ass(
    chunks: list[list[Word]],
    width: int,
    height: int,
    out: Path,
    uppercase: bool = True,
    pos: str = "bottom",
    box: bool = True,
    seam: float = 0.5,
    style: str = "default",
    animation: str = "fade",
) -> Path:
    """
    Tulis ASS: satu event per kata aktif, kata aktif diberi warna.

    Semua baris memakai satu ukuran font global (skala terkecil dari seluruh
    chunk), jadi teks tidak membesar-mengecil dan terlihat naik-turun.
    box=True memakai plat gelap semi-transparan di belakang teks
    (BorderStyle 3), supaya tetap kebaca walau latarnya rame.
    style memilih font/warna/ketebalan dari CAPTION_STYLES.
    animation: fade, pop, atau none.
    """
    cfg = CAPTION_STYLES.get(style)
    if cfg is None:
        pilihan = ", ".join(CAPTION_STYLES)
        raise SystemExit(f"caption style tidak dikenal: {style} ({pilihan})")
    if animation not in ("fade", "pop", "none"):
        raise SystemExit(f"caption animation tidak dikenal: {animation}")
    font_name = cfg["font"]
    hot_color = cfg["active"]
    outline_ratio = cfg["outline_box"] if box else cfg["outline"]
    shadow_ratio = 0.0 if box else cfg["shadow"]

    vertical = height > width
    fs = int(height / (20 if vertical else 12))

    def fit_scale(chunk: list[Word]) -> float:
        longest = max(len(w.text) for w in chunk)
        n_char = sum(len(w.text) + 1 for w in chunk) - 1
        scale = 1.0
        if n_char > 12:
            scale = 0.85
        if longest > 12:
            scale = min(scale, 0.75)
        return scale

    # satu ukuran font per klip: kalau tiap baris punya skala sendiri,
    # teks panjang-memendek dan terlihat naik-turun di seam
    global_scale = min((fit_scale(chunk) for chunk in chunks), default=1.0)
    font_size = int(fs * global_scale)
    outline = max(2, int(font_size * outline_ratio))
    shadow = 0 if box else max(1, int(font_size * shadow_ratio))
    margin = int(width * 0.06)

    if pos == "top":
        align = 8  # atas-tengah
        mv = int(height * (0.09 if vertical else 0.04))
    elif pos == "seam":
        # di bawah perbatasan dua panel (layout split), seperti clip gaming di
        # TikTok. Pakai anchor atas supaya box tumbuh ke bawah — kalau pakai
        # anchor bawah, baris yang lebih tinggi naik dan menutupi facecam.
        align = 8
        mv = int(height * seam) + max(8, int(height * 0.015))
    else:
        align = 2  # bawah-tengah
        mv = int(height * (0.22 if vertical else 0.07))

    border = 3 if box else 1  # 3 = plat kotak, 1 = outline teks
    outline_col = "&H99000000" if box else "&H00000000"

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
        f"Style: Reels,{font_name},{font_size},&H00FFFFFF,&H00FFFFFF,{outline_col},"
        f"&H80000000,-1,0,0,0,100,100,0,0,{border},{outline},{shadow},{align},"
        f"{margin},{margin},{mv},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]

    white = r"{\c&H00FFFFFF&}"
    hot = "{\\c" + hot_color + "}"

    def anim_tags(first: bool, last: bool) -> str:
        """Fade/pop hanya di awal/akhir chunk, bukan di setiap kata.

        Event ASS dibuat per kata; kalau tiap event punya fade, teks
        berkedip setiap pergantian kata.
        """
        if animation == "none":
            return ""
        if animation == "fade":
            if first and last:
                return r"{\fad(30,30)}"
            if first:
                return r"{\fad(30,0)}"
            if last:
                return r"{\fad(0,30)}"
            return ""
        if first and last:
            return r"{\fad(20,20)\fscx110\fscy110\t(0,120,\fscx100\fscy100)}"
        if first:
            return r"{\fad(20,0)\fscx110\fscy110\t(0,120,\fscx100\fscy100)}"
        if last:
            return r"{\fad(0,20)}"
        return ""

    for idx, chunk in enumerate(chunks):
        # jangan biarkan baris ini menumpuk dengan baris berikutnya
        next_start = chunks[idx + 1][0].start if idx + 1 < len(chunks) else None
        chunk_start = chunk[0].start
        chunk_end = chunk[-1].end + 0.25
        if next_start is not None:
            chunk_end = min(chunk_end, next_start)

        # uppercase diterapkan ke kata saja, bukan ke tag override (\c jangan ikut)
        texts = [w.text.upper() if uppercase else w.text for w in chunk]

        starts = [w.start for w in chunk]
        ends = starts[1:] + [chunk[-1].end + 0.25]
        if next_start is not None:
            ends[-1] = min(ends[-1], next_start)

        prev_end = chunk_start
        for i in range(len(chunk)):
            parts = []
            for j, txt in enumerate(texts):
                esc = _esc(txt)
                parts.append(f"{hot}{esc}{white}" if j == i else esc)
            text = " ".join(parts)

            # clamp ke batas chunk: word timestamp whisper bisa melewati
            # batas cue dan membuat event bertumpuk dengan chunk berikutnya
            start = min(max(starts[i], prev_end), chunk_end)
            end = min(max(ends[i], start + 0.12), chunk_end)
            if end <= start + 1e-3:
                continue
            prev_end = end
            tag = anim_tags(i == 0, i == len(chunk) - 1)
            lines.append(
                f"Dialogue: 0,{_ts(start)},{_ts(end)},Reels,,0,0,0,,{tag}{text}"
            )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def _srt_ts(t: float) -> str:
    total = max(0, int(round(t * 1000)))
    h, rem = divmod(total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(chunks: list[list[Word]], out: Path) -> Path:
    """Tulis SRT per chunk (teks asli), sejajar dengan cue yang dibakar."""
    lines: list[str] = []
    for idx, chunk in enumerate(chunks, 1):
        next_start = chunks[idx][0].start if idx < len(chunks) else None
        end = chunk[-1].end + 0.25
        if next_start is not None:
            end = min(end, next_start)
        start = chunk[0].start
        end = max(end, start + 0.12)
        text = " ".join(w.text for w in chunk).strip()
        lines.extend([str(idx), f"{_srt_ts(start)} --> {_srt_ts(end)}", text, ""])
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def first_srt_text(path: Path, max_words: int = 14) -> str:
    """Ambil teks cue pertama SRT untuk caption posting otomatis."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for i, line in enumerate(lines):
        if "-->" not in line:
            continue
        for text in lines[i + 1 :]:
            text = text.strip()
            if text:
                words = text.split()
                return " ".join(words[:max_words])
        break
    return ""


_SRT_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def _srt_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_srt(path: Path) -> list[list[Word]]:
    """Baca SRT menjadi chunk kata dengan timing proporsional per cue."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    chunks: list[list[Word]] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        timing_idx = next(
            (i for i, line in enumerate(lines) if _SRT_TIME.search(line)), None
        )
        if timing_idx is None:
            continue
        match = _SRT_TIME.search(lines[timing_idx])
        assert match is not None
        start = _srt_seconds(*match.groups()[:4])
        end = _srt_seconds(*match.groups()[4:])
        words = " ".join(lines[timing_idx + 1 :]).split()
        if not words or end <= start:
            continue
        step = (end - start) / len(words)
        chunks.append(
            [
                Word(start + i * step, start + (i + 1) * step, word)
                for i, word in enumerate(words)
            ]
        )
    return chunks


def make_subtitles(
    src: Path,
    start: float,
    dur: float,
    stem: str,
    workdir: Path,
    width: int,
    height: int,
    lang: str | None = None,
    model_size: str = "small",
    max_words: int = 3,
    pos: str = "bottom",
    prompt: str | None = None,
    source: str = "streamer",
    src_size: tuple[int, int] | None = None,
    nsp: float = 0.6,
    box: bool = True,
    seam: float = 0.5,
    style: str = "default",
    uppercase: bool = True,
    ocr: bool = False,
    animation: str = "fade",
    words_override: list[Word] | None = None,
    language_override: str | None = None,
    use_cache: bool = True,
) -> tuple[Path, Path, str, int] | None:
    """
    Transkripsi satu rentang klip dari video sumber lalu tulis ASS + SRT.

    source="streamer": buang kata yang waktunya berimpit dengan subtitle
    bawaan game/film — jadi caption besar hanya berisi omongan streamer.
    source="all": pakai semua hasil transkripsi.

    Return (ass, srt, bahasa, jumlah baris) atau None kalau tidak ada suara.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    if words_override is not None:
        words = words_override
        language = language_override or "?"
    else:
        words, language = transcribe_range(
            src,
            start,
            dur,
            lang=lang,
            model_size=model_size,
            prompt=prompt,
            nsp=nsp,
            use_cache=use_cache,
        )
        # model besar sesekali gagal total di audio ramai; coba model kecil
        # sebelum menyerah dan menganggap klip tidak punya dialog
        if len(words) < 5 and dur >= 10 and model_size not in ("tiny", "base", "small"):
            alt_words, alt_lang = transcribe_range(
                src,
                start,
                dur,
                lang=lang,
                model_size="small",
                prompt=prompt,
                nsp=nsp,
                use_cache=use_cache,
            )
            if len(alt_words) > len(words) * 2:
                words, language = alt_words, alt_lang

    if source == "streamer" and src_size:
        spans = detect_burned_subs(src, start, dur, src_size, ocr=ocr)
        if spans:
            covered = sum(b - a for a, b in spans)
            mostly_covered = covered / max(dur, 0.1) > 0.6
            if mostly_covered and not ocr:
                # band bawah yang terang belum tentu subtitle (kartun, langit,
                # gameplay terang). Konfirmasi teks dulu kalau OCR tersedia.
                confirmed = _ocr_text_in_range(src, start, dur, src_size)
                if confirmed is False:
                    spans = []
                    mostly_covered = False
            if mostly_covered:
                # klip cutscene: yang bersuara game, streamer cuma menonton.
                # caption besar akan salah orang — lebih baik tidak ada.
                # (diuji: gerakan mulut di klip cutscene justru lebih tinggi
                #  daripada klip gameplay, jadi tidak bisa dipakai sebagai gate)
                return None
            words = _drop_words_in_spans(words, spans)

    if not _enough_speech(words):
        return None

    chunks = chunk_words(words, max_words=max_words)
    if not chunks:
        return None

    ass = workdir / f"{stem}.ass"
    build_ass(
        chunks,
        width,
        height,
        ass,
        uppercase=uppercase,
        pos=pos,
        box=box,
        seam=seam,
        style=style,
        animation=animation,
    )
    srt = workdir / f"{stem}.srt"
    build_srt(chunks, srt)
    return ass, srt, language, len(chunks)
