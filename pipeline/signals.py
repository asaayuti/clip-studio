"""Sinyal audio, visual, chat, cache, dan skor gabungan."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path

import numpy as np

from media import run
from selection import FRAME_S

AUDIO_SR = 8000
SMOOTH_S = 1.5
BASELINE_S = 300.0
W_LEVEL = 1.0
W_ONSET = 1.6
W_CUTS = 0.6
W_MOTION = 0.5
W_TALK = 1.3
CHAT_WEIGHT = 1.2
SILENCE_DB = -45.0
MOTION_FPS = 2
MOTION_W, MOTION_H = 64, 36
MOTION_STATIC_P90 = 2.0
CACHE_VERSION = 2


def audio_envelope(path: Path, max_s: float | None = None) -> np.ndarray:
    """RMS per FRAME_S dalam dBFS. Array kosong kalau tidak ada audio."""
    cmd = ["ffmpeg", "-v", "error"]
    if max_s is not None:
        cmd += ["-t", f"{max(0.0, max_s):.3f}"]
    cmd += [
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(AUDIO_SR),
        "-f",
        "s16le",
        "-",
    ]
    pcm = run(cmd)
    if pcm.returncode != 0 or not pcm.stdout:
        return np.array([])

    samples = np.frombuffer(pcm.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    hop = int(AUDIO_SR * FRAME_S)
    n = len(samples) // hop
    if n < 2:
        return np.array([])

    frames = samples[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    return 20.0 * np.log10(np.maximum(rms, 1e-6))


def chat_signal(path: Path, dur: float, bin_s: float = 10.0) -> np.ndarray:
    """
    CSV/TXT berisi timestamp per baris: 'hh:mm:ss' atau detik, teks opsional.
    Output: jumlah pesan per bin_s detik.
    """
    n = max(1, int(math.ceil(dur / bin_s)))
    counts = np.zeros(n, dtype=np.float32)
    rx = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d+))?")

    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        t = None
        if m := rx.match(line):
            h = int(m.group(1) or 0)
            t = h * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            if m.group(4):
                t += float("0." + m.group(4))
        else:
            head = re.split(r"[,\t;\s]", line, maxsplit=1)[0]
            try:
                t = float(head)
            except ValueError:
                continue
        i = int(t // bin_s)
        if 0 <= i < n:
            counts[i] += 1

    # z-score terhadap median bergerak supaya bagian ramai normal tidak dominan
    win = max(3, min(int(120 / bin_s), len(counts)))
    base = np.convolve(counts, np.ones(win) / win, mode="same")
    return np.clip((counts - base) / (base.std() + 1e-6), 0, None)


def robust_z(x: np.ndarray, min_scale: float = 1.0) -> np.ndarray:
    """
    z-score adaptif: baseline = rata-rata bergerak, skala = std bergerak.

    - Window di ujung video dinormalisasi ke cakupan sebenarnya, kalau tidak
      baseline mendekati nol dan z meledak (credit akhir file jadi juara).
    - Skala diberi lantai `min_scale`: sinyal datar (tone konstan, frame diam)
      punya std ~0, tanpa lantai noise kecil dianggap lonjakan raksasa.
    """
    win = max(3, min(int(BASELINE_S / FRAME_S), len(x)))
    k = np.ones(win) / win
    cover = np.convolve(np.ones_like(x), k, mode="same")
    cover = np.maximum(cover, 1e-6)
    base = np.convolve(x, k, mode="same") / cover
    dev = np.abs(x - base)
    scale = np.convolve(dev, k, mode="same") / cover * 1.4826 + min_scale
    return (x - base) / scale


def _cache_root() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    folder = base / "clip-studio" / "signals"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _cache_file(
    path: Path,
    dur: float,
    cam: tuple[int, int, int, int] | None,
    src_size: tuple[int, int] | None,
    use_motion: bool,
    chat: Path | None,
    visual: Path | None = None,
) -> Path:
    """Nama file cache dari identitas sumber + parameter yang memengaruhi sinyal."""
    st = path.stat()
    chat_key = None
    if chat is not None:
        try:
            cs = chat.stat()
            chat_key = [str(chat), cs.st_size, round(cs.st_mtime, 3)]
        except OSError:
            chat_key = [str(chat)]
    visual_key = None
    if visual is not None:
        try:
            vs = visual.stat()
            visual_key = [str(visual), vs.st_size, round(vs.st_mtime, 3)]
        except OSError:
            visual_key = [str(visual)]
    raw = json.dumps(
        {
            "v": CACHE_VERSION,
            "path": str(path),
            "size": st.st_size,
            "mtime": round(st.st_mtime, 3),
            "dur": round(dur, 3),
            "cam": list(cam) if cam else None,
            "src_size": list(src_size) if src_size else None,
            "motion": use_motion,
            "chat": chat_key,
            "visual": visual_key,
        },
        sort_keys=True,
    )
    digest = hashlib.sha1(raw.encode()).hexdigest()[:16]
    return _cache_root() / f"{path.stem}-{digest}.npz"


def _compute_signals(
    path: Path,
    dur: float,
    chat: Path | None,
    use_motion: bool,
    cam: tuple[int, int, int, int] | None,
    src_size: tuple[int, int] | None,
    visual: Path | None = None,
) -> tuple[dict, dict, list[float]]:
    n = int(dur / FRAME_S) + 1
    comps = {
        "level": np.zeros(n, dtype=np.float32),
        "onset": np.zeros(n, dtype=np.float32),
        "cuts": np.zeros(n, dtype=np.float32),
        "motion": np.zeros(n, dtype=np.float32),
        "talk": np.zeros(n, dtype=np.float32),
        "chat": np.zeros(n, dtype=np.float32),
    }
    meta = {
        "audio": False,
        "scenes": 0,
        "chat": False,
        "motion_gate": "off",
        "motion_p90": None,
        "talk": "off",
    }

    env = audio_envelope(path, dur)
    if env.size > 2:
        meta["audio"] = True
        env = np.pad(env, (0, max(0, n - env.size)))[:n]
        loud = np.clip(env - SILENCE_DB, 0, None)  # buang ambience senyap
        comps["level"] = np.maximum(robust_z(loud), 0)

        # onset: kenaikan mendadak, bukan level tinggi yang mengalun
        # (musik credit / intro panjang = level tinggi, onset rendah)
        rise = np.clip(np.diff(env, prepend=env[0]), 0, None)
        k = max(1, int(0.5 / FRAME_S))
        rise = np.convolve(rise, np.ones(k) / k, mode="same")[:n]
        comps["onset"] = np.maximum(robust_z(rise), 0)

    mv, talk_sig, cuts = visual_signals(visual or path, dur, cam, src_size)
    if cuts:
        meta["scenes"] = len(cuts)
        # kepadatan cut per 20 detik: adegan ramai = banyak potongan
        marks = np.zeros(n, dtype=np.float32)
        for t in cuts:
            marks[min(n - 1, int(t / FRAME_S))] += 1
        k = max(3, int(20 / FRAME_S))
        dens = np.convolve(marks, np.ones(k), mode="same")[:n]
        comps["cuts"] = np.clip(dens / (np.percentile(dens, 90) + 1e-6), 0, 3)

    if chat is not None:
        meta["chat"] = True
        cs = chat_signal(chat, dur)
        up = int(10 / FRAME_S)
        for i, v in enumerate(cs):
            if v <= 0:
                continue
            comps["chat"][i * up : i * up + up] += CHAT_WEIGHT * float(v)

    if use_motion:
        if mv.size > 4:
            p90 = float(np.percentile(mv, 90))
            meta["motion_p90"] = round(p90, 2)
            if p90 < MOTION_STATIC_P90:
                # video memang low-motion (talking head): jangan dihukum
                meta["motion_gate"] = "bypass"
            else:
                meta["motion_gate"] = "on"
                step = max(1, int(round((1 / MOTION_FPS) / FRAME_S)))
                up = np.repeat(mv, step)[:n]
                up = np.pad(up, (0, max(0, n - up.size)))
                k = max(1, int(1 / FRAME_S))
                up = np.convolve(up, np.ones(k) / k, mode="same")[:n]
                comps["motion"] = np.clip(robust_z(up), 0, 3)

    if cam is not None and src_size is not None:
        comps["talk"] = talk_sig
        meta["talk"] = "on"

    return comps, meta, cuts


def combine(
    path: Path,
    dur: float,
    chat: Path | None,
    use_motion: bool = True,
    cam: tuple[int, int, int, int] | None = None,
    src_size: tuple[int, int] | None = None,
    use_cache: bool = True,
    visual: Path | None = None,
) -> tuple[np.ndarray, dict]:
    """
    Gabungkan sinyal jadi skor. Hasil sinyal mentah di-cache per sumber,
    jadi mengubah bobot / mengambil kandidat lain tidak mengulang decode.

    `visual` dipakai kalau audio dan video ada di file berbeda (mode URL:
    audio penuh + proxy 240p), supaya sinyal visual tetap dihitung penuh.
    """
    cache = (
        _cache_file(path, dur, cam, src_size, use_motion, chat, visual)
        if use_cache
        else None
    )
    comps = None
    meta: dict = {}
    cuts: list[float] = []
    hit = False

    if cache is not None and cache.exists():
        try:
            with np.load(cache, allow_pickle=False) as z:
                comps = {
                    key: z[key].astype(np.float32)
                    for key in ("level", "onset", "cuts", "motion", "talk", "chat")
                }
                meta = json.loads(str(z["meta"]))
                cuts = [float(v) for v in z["cuts_ts"]]
            hit = True
        except Exception:
            comps = None  # cache rusak / versi lain: hitung ulang

    if comps is None:
        comps, meta, cuts = _compute_signals(
            path, dur, chat, use_motion, cam, src_size, visual
        )
        if cache is not None:
            tmp: Path | None = None
            try:
                fd, name = tempfile.mkstemp(
                    prefix=f".{cache.stem}.", suffix=".npz", dir=cache.parent
                )
                os.close(fd)
                tmp = Path(name)
                np.savez_compressed(
                    tmp,
                    **{k: v.astype(np.float32) for k, v in comps.items()},
                    cuts_ts=np.asarray(cuts, dtype=np.float64),
                    meta=np.asarray(json.dumps(meta)),
                )
                tmp.replace(cache)
            except Exception:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
                # cache gagal ditulis bukan alasan menggagalkan analisis

    meta["cuts"] = cuts
    meta["cache"] = "hit" if hit else ("miss" if cache is not None else "off")

    score = (
        W_LEVEL * comps["level"]
        + W_ONSET * comps["onset"]
        + W_CUTS * comps["cuts"]
        + W_MOTION * comps["motion"]
        + W_TALK * comps["talk"]
        + comps["chat"]
    ).astype(np.float32)

    # smooth supaya pemilihan puncak stabil
    w = max(1, int(SMOOTH_S / FRAME_S))
    score = np.convolve(score, np.ones(w) / w, mode="same")[: score.size]

    meta["components"] = comps
    return score, meta


# ------------------------------------------------------------- clip picking


# -------------------------------------------------------------------- export


def _talk_curve(frames: np.ndarray, dur: float, fps: int) -> np.ndarray:
    """Gerakan frame kecil -> kurva 0,1 detik yang sudah di-z-score."""
    if frames.shape[0] < 3:
        return np.zeros(int(dur / FRAME_S) + 1)
    motion = np.abs(np.diff(frames.astype(np.float32), axis=0)).mean(axis=(1, 2))
    step = max(1, int(round((1 / fps) / FRAME_S)))
    up = np.repeat(motion, step)
    target = int(dur / FRAME_S) + 1
    up = np.pad(up, (0, max(0, target - up.size)))[:target]
    k = max(1, int(1.0 / FRAME_S))
    up = np.convolve(up, np.ones(k) / k, mode="same")[:target]
    return np.clip(robust_z(up), 0, 3)


def visual_signals(
    path: Path,
    dur: float,
    cam: tuple[int, int, int, int] | None = None,
    src_size: tuple[int, int] | None = None,
) -> tuple[np.ndarray, np.ndarray, list[float]]:
    """
    Tiga sinyal visual dalam SATU decode: gerakan gambar (2 fps), gerakan
    mulut (10 fps), dan timestamp scene-cut.

    Dulu masing-masing dijalankan sebagai proses ffmpeg sendiri, jadi video
    yang sama didekode 3x. Sekarang satu filter graph dengan tiga output.
    """
    talk_box = None
    if cam is not None and src_size is not None:
        x, y, w, h = cam
        rx = x + int(w * 0.30)
        ry = y + int(h * 0.12)
        rw = max(16, int(w * 0.50)) // 2 * 2
        rh = max(16, int(h * 0.48)) // 2 * 2
        rw = min(rw, (src_size[0] - rx) // 2 * 2)
        rh = min(rh, (src_size[1] - ry) // 2 * 2)
        if rw >= 16 and rh >= 16:
            talk_box = (rx, ry, rw, rh)

    tmp = Path(tempfile.mkdtemp(prefix="clip-visual-"))
    mfile = tmp / "motion.raw"
    tfile = tmp / "talk.raw"
    try:
        if talk_box:
            graph = (
                "[0:v]split=3[s0][s1][s2];"
                f"[s0]fps={MOTION_FPS},scale={MOTION_W}:{MOTION_H},format=gray[m];"
                f"[s1]crop={talk_box[2]}:{talk_box[3]}:{talk_box[0]}:{talk_box[1]},"
                "fps=10,scale=32:24,format=gray[t];"
                "[s2]select='gt(scene,0.25)',metadata=print[sc]"
            )
        else:
            graph = (
                "[0:v]split=2[s0][s1];"
                f"[s0]fps={MOTION_FPS},scale={MOTION_W}:{MOTION_H},format=gray[m];"
                "[s1]select='gt(scene,0.25)',metadata=print[sc]"
            )

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
        ]
        if dur > 0:
            # batasi input, bukan output: tiga output di bawah ikut berhenti
            cmd += ["-t", f"{dur:.3f}"]
        cmd += [
            "-i",
            str(path),
            "-filter_complex",
            graph,
            "-map",
            "[m]",
            "-f",
            "rawvideo",
            "-y",
            str(mfile),
        ]
        if talk_box:
            cmd += ["-map", "[t]", "-f", "rawvideo", "-y", str(tfile)]
        cmd += ["-map", "[sc]", "-f", "null", "-"]
        res = run(cmd)

        text = (res.stderr or b"").decode(errors="replace")
        cuts = [float(v) for v in re.findall(r"pts_time:([0-9.]+)", text)]

        mraw = mfile.read_bytes() if mfile.exists() else b""
        mb = MOTION_W * MOTION_H
        mn = len(mraw) // mb
        if mn >= 2:
            mf = (
                np.frombuffer(mraw[: mn * mb], np.uint8)
                .reshape(mn, MOTION_H, MOTION_W)
                .astype(np.float32)
            )
            diff = np.abs(np.diff(mf, axis=0)).mean(axis=(1, 2))
            motion = np.concatenate([[diff[0]], diff])
        else:
            motion = np.array([])

        if talk_box:
            traw = tfile.read_bytes() if tfile.exists() else b""
            tn = len(traw) // (32 * 24)
            talk = (
                _talk_curve(
                    np.frombuffer(traw[: tn * 32 * 24], np.uint8).reshape(tn, 24, 32),
                    dur,
                    10,
                )
                if tn >= 3
                else np.zeros(int(dur / FRAME_S) + 1)
            )
        else:
            talk = np.zeros(int(dur / FRAME_S) + 1)

        return motion, talk, cuts
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
