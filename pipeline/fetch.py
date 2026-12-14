#!/usr/bin/env python3
"""
fetch.py — unduh hanya bagian video yang dipakai.

Kenapa ada: YouTube membatasi tiap koneksi ke ~0,5 MB/s, tetapi batas itu
per koneksi, bukan per IP. Unduhan penuh lewat satu koneksi jadi ~28 menit
untuk VOD 3,7 jam. Dengan 8 koneksi paralel kecepatan agregat ~4 MB/s, dan
kalau yang diunduh cuma audio + fragment video di sekitar kandidat, total
byte turun dari 3,6 GB ke ~220 MB.

Format YouTube `298` (720p60) adalah fragmented MP4: `ftyp` + `moov` +
`sidx`, lalu pasangan `moof`/`mdat` per ~6 detik. `sidx` memetakan waktu ke
offset byte, jadi tiap fragment bisa diambil dengan HTTP Range dan
digabung kembali tanpa re-encode.

Dipakai oleh `highlights.py` untuk input URL, dan bisa dipanggil langsung:

  python fetch.py URL --audio-only
  python fetch.py URL --start 600 --duration 60 -o potongan.mp4
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

DEFAULT_VIDEO_FORMAT = "298"  # 1280x720 60fps H.264
DEFAULT_PROXY_FORMAT = "229"  # 426x240 30fps HLS (4/5 pilihan sama dengan 720p)
DEFAULT_AUDIO_FORMAT = "140/140-1/140-0/bestaudio"  # multi-audio: 140-1 = original
DEFAULT_AUDIO_HLS = "234/234-1/234-0"  # m3u8 AAC; suffix -1 = original
DEFAULT_WORKERS = 8
AUDIO_WORKERS = 16
CHUNK = 16 << 20  # 16 MiB per request untuk unduhan penuh
RETRIES = 4


# ---------------------------------------------------------------- utilities


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True)


def _mb(n: float) -> float:
    return n / 1e6


def _fmt_t(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _temp_file(dest: Path, suffix: str) -> Path:
    """File sementara unik di folder tujuan (aman untuk proses paralel)."""
    fd, name = tempfile.mkstemp(prefix=f".{dest.stem}.", suffix=suffix, dir=dest.parent)
    os.close(fd)
    return Path(name)


def _temp_dir(dest: Path, label: str) -> Path:
    """Folder sementara unik; jangan pakai nama tetap yang bisa saling hapus."""
    return Path(tempfile.mkdtemp(prefix=f".{dest.stem}.{label}-", dir=dest.parent))


def is_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), re.I))


def _http_range(url: str, start: int, end: int, dest: Path) -> None:
    """Ambil byte [start, end] inklusif. curl dulu (paling stabil), urllib cadangan."""
    want = end - start + 1
    last = None
    for attempt in range(RETRIES):
        dest.unlink(missing_ok=True)
        if shutil.which("curl"):
            res = _run(
                [
                    "curl",
                    "-sS",
                    "-L",
                    "--fail",
                    # Jangan batasi total waktu: YouTube men-throttle audio DASH
                    # ke ~32 KB/s per koneksi, jadi chunk 16 MiB butuh ~8 menit
                    # dan `--max-time 180` membuat range tidak pernah utuh.
                    # Hentikan hanya kalau koneksi benar-benar mandek.
                    "--speed-limit",
                    "2048",
                    "--speed-time",
                    "90",
                    "--max-time",
                    "1800",
                    "-r",
                    f"{start}-{end}",
                    "-o",
                    str(dest),
                    url,
                ]
            )
            if res.returncode == 0 and dest.exists() and dest.stat().st_size == want:
                return
            last = (res.stderr or b"").decode(errors="replace").strip()[:160]
        else:
            try:
                req = urllib.request.Request(
                    url,
                    headers={
                        "Range": f"bytes={start}-{end}",
                        "User-Agent": "Mozilla/5.0",
                        "Accept-Encoding": "identity",
                    },
                )
                with urllib.request.urlopen(req, timeout=90) as r:
                    data = r.read()
                if len(data) == want:
                    dest.write_bytes(data)
                    return
                last = f"byte kurang: {len(data)}/{want}"
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last = str(exc)
        time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"range {start}-{end} gagal: {last}")


def _curl_full(url: str, dest: Path) -> None:
    """Unduh satu URL utuh (segmen HLS, playlist, dsb)."""
    last = None
    for attempt in range(RETRIES):
        dest.unlink(missing_ok=True)
        res = _run(
            ["curl", "-sS", "-L", "--fail", "--max-time", "120", "-o", str(dest), url]
        )
        if res.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
            return
        last = (res.stderr or b"").decode(errors="replace").strip()[:160]
        time.sleep(0.3 * (attempt + 1))
    raise RuntimeError(f"unduh {url[:80]}... gagal: {last}")


def _download_urls(
    urls: list[str], workdir: Path, workers: int = AUDIO_WORKERS
) -> tuple[list[Path], float]:
    workdir.mkdir(parents=True, exist_ok=True)
    paths = [workdir / f"s_{i:05d}.bin" for i in range(len(urls))]
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(_curl_full, u, p) for u, p in zip(urls, paths)]
        for fut in futures:
            fut.result()
    return paths, time.monotonic() - t0


def _http_range_bytes(url: str, start: int, end: int) -> bytes:
    tmp = Path(tempfile.mkdtemp(prefix="clip-fetch-")) / "range.bin"
    try:
        _http_range(url, start, end, tmp)
        return tmp.read_bytes()
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


def _download_many(
    url: str,
    ranges: list[tuple[int, int]],
    workdir: Path,
    workers: int = DEFAULT_WORKERS,
) -> tuple[list[Path], float]:
    """
    Unduh beberapa range paralel ke file terpisah, kembalikan path urut + detik.

    curl dipakai sebagai proses terpisah, bukan urllib di thread: koneksi TLS
    Python yang di-thread ternyata hanya menghasilkan ~0,3 MB/s agregat,
    sedangkan 8 proses curl stabil ~4 MB/s.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    paths = [workdir / f"r_{i:04d}.bin" for i in range(len(ranges))]
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [
            pool.submit(_http_range, url, a, b, p) for (a, b), p in zip(ranges, paths)
        ]
        for fut in futures:
            fut.result()
    return paths, time.monotonic() - t0


# ------------------------------------------------------------------ yt-dlp


def _ytdlp_json(url: str, fmt: str) -> dict:
    if not shutil.which("yt-dlp"):
        raise SystemExit("yt-dlp tidak ada di PATH")
    res = _run(["yt-dlp", "-j", "--no-playlist", "--no-warnings", "-f", fmt, url])
    if res.returncode != 0:
        raise SystemExit(
            "yt-dlp gagal membaca metadata: "
            + res.stderr.decode(errors="replace").strip()[:400]
        )
    # -j pada playlist bisa mengeluarkan beberapa baris JSON; ambil yang terakhir
    line = res.stdout.decode(errors="replace").strip().splitlines()[-1]
    return json.loads(line)


# -------------------------------------------------------------- sidx / fmp4


@dataclass
class Fragment:
    index: int
    start: float
    duration: float
    offset: int
    size: int

    @property
    def end(self) -> float:
        return self.start + self.duration


def _boxes(buf: bytes):
    off = 0
    while off + 8 <= len(buf):
        size = int.from_bytes(buf[off : off + 4], "big")
        typ = buf[off + 4 : off + 8]
        header = 8
        if size == 1:
            if off + 16 > len(buf):
                return
            size = int.from_bytes(buf[off + 8 : off + 16], "big")
            header = 16
        elif size == 0:
            size = len(buf) - off
        yield typ, off, size, header
        if size < 8:
            return
        off += size


def parse_sidx(head: bytes) -> tuple[bytes, list[Fragment]]:
    """
    Kembalikan (init_segment, fragments). `init_segment` = ftyp+moov, tanpa
    sidx, supaya file hasil gabungan tidak membawa index yang salah.
    """
    sidx = None
    init_end = None
    for typ, off, size, header in _boxes(head):
        if typ == b"moov":
            init_end = off + size
        elif typ == b"sidx":
            sidx = (off, size)
            break
        elif typ == b"moof":
            break
    if sidx is None or init_end is None:
        raise SystemExit("format ini bukan fragmented MP4 dengan sidx")
    off, size = sidx
    body = head[off + 8 : off + size]
    version = body[0]
    pos = 4
    _ref_id = struct.unpack(">I", body[pos : pos + 4])[0]
    pos += 4
    timescale = struct.unpack(">I", body[pos : pos + 4])[0]
    pos += 4
    if version == 0:
        earliest = struct.unpack(">I", body[pos : pos + 4])[0]
        pos += 4
        first_offset = struct.unpack(">I", body[pos : pos + 4])[0]
        pos += 4
    else:
        earliest = struct.unpack(">Q", body[pos : pos + 8])[0]
        pos += 8
        first_offset = struct.unpack(">Q", body[pos : pos + 8])[0]
        pos += 8
    pos += 2  # reserved
    count = struct.unpack(">H", body[pos : pos + 2])[0]
    pos += 2

    fragments: list[Fragment] = []
    t = earliest / timescale
    byte = init_end + size + first_offset
    for i in range(count):
        if pos + 12 > len(body):
            break
        word = struct.unpack(">I", body[pos : pos + 4])[0]
        pos += 4
        dur = struct.unpack(">I", body[pos : pos + 4])[0] / timescale
        pos += 4
        pos += 4  # SAP
        ref_size = word & 0x7FFFFFFF
        ref_type = word >> 31
        if ref_type == 0:  # media, bukan index
            fragments.append(Fragment(i, t, dur, byte, ref_size))
        t += dur
        byte += ref_size
    return head[:init_end], fragments


class RemoteVideo:
    """Satu sumber YouTube: metadata, audio penuh, dan fragment video."""

    def __init__(
        self,
        url: str,
        video_format: str = DEFAULT_VIDEO_FORMAT,
        proxy_format: str = DEFAULT_PROXY_FORMAT,
        audio_format: str = DEFAULT_AUDIO_FORMAT,
        audio_hls: str = DEFAULT_AUDIO_HLS,
        workers: int = DEFAULT_WORKERS,
    ) -> None:
        self.url = url
        self.workers = max(1, workers)
        self.audio_hls = audio_hls
        self.proxy_format = proxy_format
        self.video = _ytdlp_json(url, video_format)
        self.audio = _ytdlp_json(url, audio_format)
        self.video_url = str(self.video.get("url") or "")
        self.audio_url = str(self.audio.get("url") or "")
        if not self.video_url.startswith("http"):
            raise SystemExit(
                f"format video '{video_format}' tidak menghasilkan satu URL; "
                "pakai format single seperti 298/299"
            )
        if not self.audio_url.startswith("http"):
            raise SystemExit(
                f"format audio '{audio_format}' tidak menghasilkan satu URL"
            )
        self.duration = float(self.video.get("duration") or 0.0)
        self.size = (
            int(self.video.get("width") or 0),
            int(self.video.get("height") or 0),
        )
        if self.size[0] <= 0 or self.size[1] <= 0:
            raise SystemExit(
                f"dimensi video tidak terbaca dari format '{video_format}'"
            )
        self.video_size = int(
            self.video.get("filesize") or self.video.get("filesize_approx") or 0
        )
        self.audio_size = int(
            self.audio.get("filesize") or self.audio.get("filesize_approx") or 0
        )
        self.video_id = str(self.video.get("id") or "video")
        self.title = str(self.video.get("title") or self.video_id)
        self._init: bytes | None = None
        self._frags: list[Fragment] | None = None
        self._proxy: dict | None = None

    # -- proxy untuk analisis ---------------------------------------------
    def proxy_meta(self) -> dict:
        if self._proxy is None:
            try:
                self._proxy = _ytdlp_json(self.url, self.proxy_format)
            except SystemExit:
                # YouTube kadang menghapus format HLS lama (229).
                # 133 = 426x240 DASH dengan ukuran frame yang sama.
                self._proxy = _ytdlp_json(self.url, "133/242/160")
        return self._proxy

    @property
    def proxy_size(self) -> tuple[int, int]:
        p = self.proxy_meta()
        return (int(p.get("width") or 426), int(p.get("height") or 240))

    def download_proxy(self, dest: Path) -> tuple[Path, float]:
        """Video resolusi rendah penuh (default 144p) untuk analisis visual."""
        if dest.exists() and dest.stat().st_size > 1_000_000:
            self.proxy_bytes = 0
            return dest, 0.0
        dest.parent.mkdir(parents=True, exist_ok=True)

        segs = self._hls_segments(self.proxy_format)
        if segs:
            path, secs = self._hls_download(dest, segs, video=True)
            self.proxy_bytes = path.stat().st_size
            return path, secs

        meta = self.proxy_meta()
        size = int(meta.get("filesize") or meta.get("filesize_approx") or 0)
        if not size:
            raise SystemExit("ukuran proxy tidak terbaca")
        ranges = [(a, min(size - 1, a + CHUNK - 1)) for a in range(0, size, CHUNK)]
        chunk_dir = _temp_dir(dest, "chunks")
        tmp = _temp_file(dest, ".part")
        try:
            paths, secs = _download_many(meta["url"], ranges, chunk_dir, self.workers)
            with open(tmp, "wb") as out:
                for p in paths:
                    with open(p, "rb") as fh:
                        shutil.copyfileobj(fh, out, 4 << 20)
            tmp.replace(dest)
        finally:
            shutil.rmtree(chunk_dir, ignore_errors=True)
            tmp.unlink(missing_ok=True)
        self.proxy_bytes = dest.stat().st_size
        return dest, secs

    # -- index ------------------------------------------------------------
    def _index(self) -> tuple[bytes, list[Fragment]]:
        if self._frags is None:
            head = _http_range_bytes(self.video_url, 0, (2 << 20) - 1)
            self._init, self._frags = parse_sidx(head)
        return self._init, self._frags

    @property
    def fragments(self) -> list[Fragment]:
        return self._index()[1]

    def _select(self, start: float, end: float) -> list[Fragment]:
        frags = self.fragments
        if not frags:
            raise SystemExit("tidak ada fragment di index")
        lo = max(0.0, start)
        hi = min(self.duration, end)
        picked = [f for f in frags if f.end > lo and f.start < hi]
        if not picked:  # jaga-jaga untuk video sangat pendek
            picked = [min(frags, key=lambda f: abs(f.start - lo))]
        return picked

    # -- HLS --------------------------------------------------------------
    def _hls_segments(self, fmt: str | None = None) -> list[str]:
        """
        Daftar URL segmen dari playlist HLS.

        Ini jalur cepat: permintaan per segmen tidak kena throttle seperti
        byte-range DASH (audio 140 ~32 KB/s, video 133 ~48 KB/s), sedangkan
        segmen HLS jalan 3-6 MB/s dengan 12-16 koneksi.
        """
        fmt = fmt or self.audio_hls
        if not fmt:
            return []
        res = _run(
            [
                "yt-dlp",
                "-g",
                "--no-playlist",
                "--no-warnings",
                "-f",
                fmt,
                self.url,
            ]
        )
        if res.returncode != 0:
            return []
        lines = res.stdout.decode(errors="replace").strip().splitlines()
        if not lines:
            return []
        playlist = lines[-1]
        res = _run(["curl", "-sS", "-L", "--max-time", "60", playlist])
        if res.returncode != 0:
            return []
        text = res.stdout.decode(errors="replace")
        # Master playlist berisi URL varian, bukan segmen. Tanpa #EXTINF,
        # remux akan gagal; biarkan pemanggil fallback ke jalur DASH/range.
        if "#EXTINF" not in text:
            return []
        return [ln.strip() for ln in text.splitlines() if ln.strip().startswith("http")]

    def _hls_download(
        self, dest: Path, segs: list[str], video: bool
    ) -> tuple[Path, float]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        seg_dir = _temp_dir(dest, "segs")
        ts = _temp_file(dest, ".ts")
        tmp = _temp_file(dest, ".part")
        try:
            paths, secs = _download_urls(segs, seg_dir, AUDIO_WORKERS)
            with open(ts, "wb") as out:
                for p in paths:
                    with open(p, "rb") as fh:
                        shutil.copyfileobj(fh, out, 4 << 20)
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(ts)]
            if not video:
                cmd += ["-vn"]
            cmd += ["-c", "copy", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
            res = _run(cmd)
            if res.returncode != 0:
                raise SystemExit(
                    "gagal remux HLS: " + res.stderr.decode(errors="replace")[:300]
                )
            tmp.replace(dest)
            return dest, secs
        finally:
            shutil.rmtree(seg_dir, ignore_errors=True)
            ts.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)

    # -- audio ------------------------------------------------------------
    def download_audio(self, dest: Path) -> tuple[Path, float]:
        """
        Audio penuh untuk analisis.

        Jalur utama HLS (format 234): segmen ~6 detik, diunduh paralel.
        URL DASH audio-only di-throttle YouTube ke ~32 KB/s per koneksi,
        jadi HLS jauh lebih cepat. Kalau HLS tidak tersedia, fallback range.
        """
        if dest.exists() and dest.stat().st_size > 1_000_000:
            # file ditulis lewat .part + rename, jadi ukuran >1 MB berarti utuh
            self.audio_bytes = 0
            return dest, 0.0
        dest.parent.mkdir(parents=True, exist_ok=True)

        segs = self._hls_segments(self.audio_hls)
        if segs:
            path, secs = self._hls_download(dest, segs, video=False)
            self.audio_bytes = path.stat().st_size
            return path, secs

        size = self.audio_size
        if not size:
            raise SystemExit("ukuran audio tidak terbaca dari metadata")
        ranges = [(a, min(size - 1, a + CHUNK - 1)) for a in range(0, size, CHUNK)]
        chunk_dir = _temp_dir(dest, "chunks")
        tmp = _temp_file(dest, ".part")
        try:
            paths, secs = _download_many(
                self.audio_url, ranges, chunk_dir, self.workers
            )
            with open(tmp, "wb") as out:
                for p in paths:
                    with open(p, "rb") as fh:
                        shutil.copyfileobj(fh, out, 4 << 20)
            tmp.replace(dest)
        finally:
            shutil.rmtree(chunk_dir, ignore_errors=True)
            tmp.unlink(missing_ok=True)
        self.audio_bytes = dest.stat().st_size
        return dest, secs

    # -- video ------------------------------------------------------------
    def fetch(
        self,
        windows: list[tuple[float, float]],
        workdir: Path,
        audio: Path | None = None,
    ) -> list[tuple[Path, float, float]]:
        """
        Unduh fragment untuk semua window, lalu tulis satu file per window.

        Kembalikan [(path, abs_start, abs_end)]; window dipotong pada batas
        fragment terdekat sehingga `abs_start` bisa sedikit lebih awal dari
        yang diminta. Timestamp file di-reset ke 0.

        Kalau `audio` diisi (hasil download_audio), tiap window diberi audio
        dari file penuh pada rentang yang sama, supaya caption/export bisa
        bekerja dengan offset lokal tanpa perubahan API.
        """
        init, _ = self._index()
        workdir.mkdir(parents=True, exist_ok=True)

        # kumpulkan fragment unik supaya window yang beririsan tidak
        # mengunduh byte yang sama dua kali
        plans = [self._select(a, b) for a, b in windows]
        uniq = {f.index: f for plan in plans for f in plan}
        chunk_dir = Path(tempfile.mkdtemp(prefix="chunks-", dir=workdir))
        try:
            paths, dl_secs = _download_many(
                self.video_url,
                [(f.offset, f.offset + f.size - 1) for f in uniq.values()],
                chunk_dir,
                self.workers,
            )
            chunks = {f.index: p.read_bytes() for f, p in zip(uniq.values(), paths)}
        finally:
            shutil.rmtree(chunk_dir, ignore_errors=True)
        total = sum(f.size for f in uniq.values())
        self.last_download = (total, dl_secs)  # buat laporan

        out: list[tuple[Path, float, float]] = []
        for i, plan in enumerate(plans):
            abs_start, abs_end = plan[0].start, plan[-1].end
            raw = workdir / f"win_{i:02d}_v.mp4"
            raw.write_bytes(init + b"".join(chunks[f.index] for f in plan))
            final = workdir / f"win_{i:02d}.mp4"
            if audio is not None:
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{abs_start:.3f}",
                    "-i",
                    str(audio),
                    "-i",
                    str(raw),
                    "-map",
                    "0:a",
                    "-map",
                    "1:v",
                    "-t",
                    f"{abs_end - abs_start:.3f}",
                    # audio di-encode ulang, bukan -c copy: potongan AAC yang
                    # mulai di tengah frame menaikkan no_speech_prob (~0,68 vs
                    # 0,36) sehingga whisper membuang semua segmen.
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    "-reset_timestamps",
                    "1",
                    str(final),
                ]
            else:
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(raw),
                    "-c",
                    "copy",
                    "-reset_timestamps",
                    "1",
                    str(final),
                ]
            res = _run(cmd)
            if res.returncode != 0 or not final.exists():
                raise SystemExit(
                    "gagal merapikan window: "
                    + res.stderr.decode(errors="replace")[:300]
                )
            raw.unlink(missing_ok=True)
            out.append((final, abs_start, abs_end))
        return out


# ---------------------------------------------------------------------- CLI


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url")
    ap.add_argument("-o", "--out", type=Path, default=Path("fetch_out"))
    ap.add_argument("--start", type=float, default=None, help="awal potongan (detik)")
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--audio-only", action="store_true")
    ap.add_argument(
        "--audio-from",
        type=Path,
        default=None,
        help="file audio penuh untuk ditempel ke window",
    )
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--video-format", default=DEFAULT_VIDEO_FORMAT)
    ap.add_argument("--audio-format", default=DEFAULT_AUDIO_FORMAT)
    args = ap.parse_args()

    rv = RemoteVideo(
        args.url,
        video_format=args.video_format,
        audio_format=args.audio_format,
        workers=args.workers,
    )
    print(
        f"{rv.video_id}  {_fmt_t(rv.duration)}  {rv.size[0]}x{rv.size[1]}  "
        f"video {_mb(rv.video_size):.0f} MB  audio {_mb(rv.audio_size):.0f} MB  "
        f"{len(rv.fragments)} fragment"
    )
    if args.audio_only:
        dest = args.out / f"{rv.video_id}.m4a"
        path, secs = rv.download_audio(dest)
        if secs:
            print(
                f"audio: {_mb(path.stat().st_size):.1f} MB dalam {secs:.1f}s "
                f"({_mb(path.stat().st_size) / secs:.2f} MB/s)"
            )
        print(path)
        return 0

    start = 0.0 if args.start is None else args.start
    wins = rv.fetch([(start, start + args.duration)], args.out, audio=args.audio_from)
    path, a, b = wins[0]
    dl, secs = getattr(rv, "last_download", (0, 0.0))
    print(
        f"video: {path}  window {a:.2f}-{b:.2f}s  "
        f"({path.stat().st_size / 1e6:.1f} MB), terunduh {_mb(dl):.1f} MB "
        f"dalam {secs:.1f}s ({_mb(dl) / secs:.2f} MB/s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
