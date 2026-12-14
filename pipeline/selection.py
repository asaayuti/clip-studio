"""Pemilihan klip, dedupe, snap kalimat, dan rencana durasi."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import caption

FRAME_S = 0.1  # resolusi envelope: 100 ms


@dataclass
class Clip:
    start: float
    end: float
    score: float
    peak: float

    @property
    def duration(self) -> float:
        return self.end - self.start


# --- dedupe: jangan potong ulang momen yang sudah pernah jadi klip ----------

_YT_ID = re.compile(r"(?:v=|/live/|/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})")


def source_key(source: str) -> str:
    """Identitas sumber stabil: video id YouTube, atau path file yang di-resolve."""
    m = _YT_ID.search(source)
    if m:
        return f"yt:{m.group(1)}"
    try:
        return f"file:{Path(source).expanduser().resolve()}"
    except OSError:
        return f"file:{source}"


def parse_exclude(spec: str | None) -> list[tuple[float, float, str]]:
    """'4441-4501,1200-1300' -> [(4441.0, 4501.0, '--exclude'), ...]"""
    if not spec:
        return []
    out: list[tuple[float, float, str]] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", part)
        if not m:
            raise SystemExit(
                f"--exclude tidak valid: '{part}' (contoh: 4441-4501,1200-1300)"
            )
        lo, hi = sorted((float(m.group(1)), float(m.group(2))))
        if hi - lo < 1:
            raise SystemExit(f"--exclude terlalu pendek: '{part}'")
        out.append((lo, hi, "--exclude"))
    return out


def load_used_ranges(key: str, root: Path) -> list[tuple[float, float, str]]:
    """Rentang yang sudah pernah diekspor untuk sumber ini, dari manifest lama."""
    used: list[tuple[float, float, str]] = []
    seen: set[Path] = set()
    if not key or not root.is_dir():
        return used
    for man in root.rglob("manifest.json"):
        real = man.resolve()
        if real in seen:  # hindari manifest ganda lewat path alias
            continue
        seen.add(real)
        try:
            data = json.loads(real.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if source_key(str(data.get("source", ""))) != key:
            continue
        for c in data.get("clips", []):
            try:
                used.append((float(c["start"]), float(c["end"]), real.parent.name))
            except (KeyError, TypeError, ValueError):
                continue
    return used


def used_overlap(
    clip: Clip, used: list[tuple[float, float, str]], tol: float = 1.0
) -> tuple[float, float, str] | None:
    """Rentang lama yang bertumpuk (>tol detik) dengan kandidat, kalau ada."""
    for lo, hi, label in used:
        if clip.start < hi - tol and clip.end > lo + tol:
            return lo, hi, label
    return None


def drop_used(
    clips: list[Clip],
    used: list[tuple[float, float, str]],
    verbose: bool = True,
) -> list[Clip]:
    kept: list[Clip] = []
    for c in clips:
        hit = used_overlap(c, used)
        if hit:
            if verbose:
                print(
                    f"      lewat {c.start:7.1f}s ({c.duration:4.1f}s): "
                    f"sudah dipakai {hit[2]} ({hit[0]:.1f}-{hit[1]:.1f}s)"
                )
        else:
            kept.append(c)
    return kept


def pick(
    score: np.ndarray,
    dur: float,
    top: int,
    min_len: float,
    max_len: float,
    cuts: list[float],
) -> list[Clip]:
    if score.size == 0:
        return []

    # kandidat = local maxima, ambil yang paling kuat dulu
    order = np.argsort(score)[::-1]
    accepted: list[Clip] = []
    taken = np.zeros(score.size, dtype=bool)

    for idx in order:
        if len(accepted) >= top:
            break
        peak = idx * FRAME_S
        if score[idx] <= 0.35 or taken[max(0, idx - 1) : idx + 2].any():
            continue

        # batas alami: melebar selama skor masih di atas 30% puncak
        thr = score[idx] * 0.3
        lo = idx
        while lo > 0 and score[lo - 1] > thr and (idx - lo) * FRAME_S < max_len / 2:
            lo -= 1
        hi = idx
        while (
            hi < score.size - 1
            and score[hi + 1] > thr
            and (hi - idx) * FRAME_S < max_len / 2
        ):
            hi += 1

        start, end = lo * FRAME_S, (hi + 1) * FRAME_S
        # patuhi panjang minimum dengan menambah konteks
        if end - start < min_len:
            extra = (min_len - (end - start)) / 2
            start, end = start - extra, end + extra
        if end - start > max_len:
            start, end = peak - max_len / 2, peak + max_len / 2

        # snap ke scene cut terdekat supaya potongan tidak di tengah gerakan
        for t in cuts:
            if abs(t - start) < 1.5:
                start = min(start, t)
            if abs(t - end) < 1.5:
                end = t
        start, end = max(0.0, start), min(dur, end)
        if end - start < 5:
            continue

        # tolak kalau tumpang tindih dengan klip yang sudah diterima
        if any(start < c.end + 1 and end > c.start - 1 for c in accepted):
            continue

        accepted.append(Clip(start, end, float(score[idx]), peak))
        taken[max(0, int(start / FRAME_S)) : int(end / FRAME_S)] = True

    return sorted(accepted, key=lambda c: c.start)


def pick_unused(
    score: np.ndarray,
    dur: float,
    top: int,
    min_len: float,
    max_len: float,
    cuts: list[float],
    used: list[tuple[float, float, str]],
    no_filter: bool = False,
) -> tuple[list[Clip], list[Clip]]:
    """
    Pilih klip sambil melebarkan pool sampai jumlahnya cukup atau kandidat habis.

    Kembalikan (klip yang belum dipakai, kandidat mentah pool terakhir) supaya
    pemanggil bisa mencetak detail kandidat yang dilewati sekali saja.
    """
    initial = top if no_filter else min(24, max(top * 3, top + 4))
    if used:
        initial = min(60, max(initial, top * 8, top + 12))
    pool = max(1, initial)
    limit = max(240, pool)
    while True:
        raw = pick(score, dur, pool, min_len, max_len, cuts)
        kept = drop_used(raw, used, verbose=False) if used else raw
        if len(kept) >= top or len(raw) < pool or pool >= limit:
            return kept, raw
        pool = min(limit, pool * 2)


def snap_clips_to_sentences(
    clips: list[Clip],
    src: Path,
    *,
    lang: str | None,
    model_size: str,
    prompt: str | None,
    nsp: float,
    min_len: float,
    max_len: float,
    pad: float = 3.0,
    use_cache: bool = True,
) -> tuple[
    list[Clip],
    dict[tuple[float, float], tuple[list[caption.Word], str]],
]:
    """Geser batas klip ke awal/akhir kalimat terdekat (opsional, butuh Whisper)."""
    snapped: list[Clip] = []
    transcripts: dict[tuple[float, float], tuple[list[caption.Word], str]] = {}
    for clip in clips:
        window_start = max(0.0, clip.start - pad)
        window_dur = clip.duration + 2 * pad
        try:
            words, language = caption.transcribe_range(
                src,
                window_start,
                window_dur,
                lang=lang,
                model_size=model_size,
                prompt=prompt,
                nsp=nsp,
                use_cache=use_cache,
            )
        except Exception as exc:
            print(f"      snap {clip.start:.1f}s dilewati: {exc}")
            snapped.append(clip)
            continue

        spans = [
            (window_start + a, window_start + b)
            for a, b in caption.sentence_spans(words)
        ]
        if not spans:
            snapped.append(clip)
            continue

        new_start = min(spans, key=lambda s: abs(s[0] - clip.start))[0]
        new_end = min(spans, key=lambda s: abs(s[1] - clip.end))[1]
        if abs(new_start - clip.start) > pad:
            new_start = clip.start
        if abs(new_end - clip.end) > pad:
            new_end = clip.end
        duration = new_end - new_start
        if duration < min_len or duration > max_len:
            snapped.append(clip)
            continue
        # jangan biarkan snapping menabrak klip lain (termasuk yang belum diproses)
        if any(
            new_start < other.end + 1 and new_end > other.start - 1
            for other in clips
            if other is not clip
        ):
            snapped.append(clip)
            continue

        peak = min(max(clip.peak, new_start), new_end)
        if abs(new_start - clip.start) > 0.05 or abs(new_end - clip.end) > 0.05:
            print(
                f"      snap {clip.start:7.1f}-{clip.end:7.1f}s -> "
                f"{new_start:7.1f}-{new_end:7.1f}s"
            )
        transcripts[(new_start, new_end)] = (
            [
                caption.Word(
                    window_start + word.start,
                    window_start + word.end,
                    word.text,
                )
                for word in words
            ],
            language,
        )
        snapped.append(Clip(new_start, new_end, clip.score, peak))
    return snapped, transcripts


def parse_duration_plan(text: str) -> list[tuple[int, float, float]]:
    """
    Parse rencana durasi per grup, mis. '4x15-30,3x30-60,3x60-120'.

    Hasil: [(jumlah_klip, min_detik, max_detik), ...].
    """
    groups: list[tuple[int, float, float]] = []
    for part in text.split(","):
        part = part.strip()
        m = re.fullmatch(
            r"(\d+)\s*[xX*]\s*(\d+(?:\.\d+)?)\s*[-\u2013]\s*(\d+(?:\.\d+)?)",
            part,
        )
        if not m:
            raise SystemExit(
                f"--duration-plan tidak valid: '{part}' "
                "(contoh: 4x15-30,3x30-60,3x60-120)"
            )
        count = int(m.group(1))
        lo = float(m.group(2))
        hi = float(m.group(3))
        if count <= 0 or lo < 5 or hi < lo:
            raise SystemExit(
                f"--duration-plan tidak valid: '{part}' "
                "(jumlah > 0, min >= 5, max >= min)"
            )
        groups.append((count, lo, hi))
    if not groups:
        raise SystemExit("--duration-plan kosong")
    return groups
