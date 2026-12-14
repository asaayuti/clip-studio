"""Backend lokal clip-studio: API job, preset, dan serving hasil render."""

from __future__ import annotations

import json
import queue
import re
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
)
from pydantic import BaseModel, Field, model_validator

from backend.assets import AssetStore

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "pipeline"
HIGHLIGHTS = PIPELINE / "highlights.py"
WEB_OUT = ROOT / "clips" / "web"
ASSET_DIR = PIPELINE / "assets"
MAX_LOG_LINES = 4000
JOB_SUFFIX = re.compile(r"-(\d{8}-\d{6}-[0-9a-f]{4})$")

SAFE_RECT = re.compile(r"^-?\d+(?:,-?\d+){3}$")
SAFE_RANGE = re.compile(r"^[\d.,:\-\s]+$")


class JobRequest(BaseModel):
    source: str = Field(min_length=1)
    preset: str = "gameplay"

    top: int = Field(default=5, ge=1, le=50)
    min_len: float = Field(default=20, ge=5, le=600)
    max_len: float = Field(default=60, ge=5, le=900)
    duration_plan: str | None = None
    exclude: str | None = None
    include: str | None = None
    limit: float | None = Field(default=None, ge=1, le=600)
    dry_run: bool = False
    contact_sheet: bool = True
    debug: bool = False

    vertical: bool = True
    layout: Literal["split", "single"] = "split"
    facecam: str | None = None
    facecam_detect: Literal["auto", "yunet", "skin"] = "auto"
    no_facecam_preset: bool = False
    facecam_ratio: float = Field(default=0.5, ge=0.25, le=0.6)
    facecam_fill: Literal["blur", "black", "cover", "mirror"] = "blur"
    game_rect: str | None = None
    game_fit: Literal["cover", "contain"] = "cover"
    reframe: Literal["center", "face"] = "center"
    template: str | None = None
    title: str | None = None
    hook: str | None = None
    tag: str | None = None
    hook_duration: float = Field(default=3.0, ge=0.5, le=15)
    hook_overlay: bool = False
    hook_style: Literal["white", "dark"] = "white"

    captions: bool = True
    caption_lang: str = "id"
    caption_model: Literal["tiny", "base", "small", "medium"] = "small"
    caption_style: Literal["default", "bold", "boxed", "clean", "neon", "retro"] = (
        "default"
    )
    caption_animation: Literal["fade", "pop", "none"] = "fade"
    caption_words: int = Field(default=3, ge=1, le=6)
    caption_pos: Literal["auto", "bottom", "top", "seam"] = "auto"
    caption_source: Literal["streamer", "all"] = "all"
    caption_ocr: bool = False
    caption_nsp: float = Field(default=0.8, ge=0.0, le=1.0)
    caption_prompt: str | None = None
    caption_box: bool | None = None
    caption_uppercase: bool | None = None
    snap_sentences: bool = False

    watermark: str | None = None
    watermark_pos: Literal["tr", "tl", "br", "bl"] = "tr"
    watermark_width: float = Field(default=22, gt=0, le=100)
    watermark_margin: float = Field(default=3, ge=0, le=50)
    watermark_opacity: float = Field(default=1.0, ge=0, le=1)
    watermark_cover: float = Field(default=1.0, gt=0, le=1)
    outro: str | None = None
    outro_mute: bool = False
    loudnorm: bool = False

    poster: bool = True
    thumbnail: bool = True
    thumbnail_style: Literal["impact", "banner", "minimal", "boxed", "neon"] = "impact"
    thumbnail_text: str | None = None
    post_auto: bool = True
    post_caption: str | None = None
    hashtags: str | None = None

    chat: str | None = None
    filter_cutscene: bool = False
    filter_cutscene_ratio: float = Field(default=0.34, gt=0, le=1)
    filter_black: float = Field(default=0.45, gt=0, le=1)
    filter_motion: float = Field(default=1.5, ge=0)
    no_filter: bool = False
    no_motion: bool = False
    no_cache: bool = False
    no_skip_used: bool = False
    crf: int = Field(default=20, ge=10, le=35)
    fetch_format: str | None = None
    workers: int = Field(default=8, ge=1, le=16)

    @model_validator(mode="after")
    def _check_combinations(self) -> "JobRequest":
        """Tolak kombinasi yang pasti ditolak pipeline, sebelum antre.

        Tanpa ini job masuk antrean lalu gagal setelah menunggu worker,
        padahal kesalahannya bisa diketahui saat submit.
        """
        include = (self.include or "").strip()
        if include and (self.exclude or "").strip():
            raise ValueError("include dan exclude tidak bisa digabung")
        if include and (self.duration_plan or "").strip():
            raise ValueError("include dan duration_plan tidak bisa digabung")
        if self.max_len < self.min_len:
            raise ValueError("max_len harus >= min_len")
        if self.hook_overlay:
            if self.template:
                raise ValueError("hook_overlay tidak bisa digabung dengan template")
            if not self.vertical:
                raise ValueError("hook_overlay butuh vertical (kanvas 9:16)")
            if not (self.hook or "").strip():
                raise ValueError("hook_overlay butuh teks hook")
        if self.template == "banner" and not (self.title or "").strip():
            raise ValueError("template banner butuh title")
        return self


PRESETS = [
    {
        "key": "gameplay",
        "name": "Gameplay split",
        "description": "Split 9:16, facecam bottom right, captions on the seam.",
        "defaults": {
            "top": 5,
            "min_len": 20,
            "max_len": 60,
            "vertical": True,
            "layout": "split",
            "facecam": "1637,535,283,315",
            "facecam_fill": "mirror",
            "captions": True,
            "caption_lang": "id",
            "caption_model": "small",
            "caption_source": "all",
            "caption_nsp": 0.8,
            "caption_pos": "seam",
            "caption_box": False,
            "watermark_width": 22,
            "watermark_margin": 3,
            "thumbnail_style": "impact",
            "post_auto": True,
        },
    },
    {
        "key": "fighting",
        "name": "Fullscreen fighting",
        "description": "Fullscreen fighting game, facecam bottom right, captions for all dialogue.",
        "defaults": {
            "top": 5,
            "min_len": 30,
            "max_len": 60,
            "vertical": True,
            "layout": "split",
            "facecam": "1500,700,420,380",
            "game_rect": "0,0,1920,1020",
            "game_fit": "cover",
            "captions": True,
            "caption_lang": "id",
            "caption_model": "small",
            "caption_source": "all",
            "caption_nsp": 0.8,
            "caption_pos": "seam",
            "caption_box": False,
            "watermark_width": 14,
            "post_auto": True,
        },
    },
]


def _asset_path(value: str, *, label: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PIPELINE / path
    path = path.resolve()
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"{label} tidak ada: {path}")
    return path


def _source_value(value: str) -> str:
    value = value.strip()
    if re.match(r"^https?://", value, re.I):
        return value
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PIPELINE / path
    path = path.resolve()
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"sumber tidak ada: {path}")
    return str(path)


def _rect(value: str, label: str) -> str:
    value = value.replace(" ", "")
    if not SAFE_RECT.match(value):
        raise HTTPException(status_code=400, detail=f"{label} harus x,y,w,h: {value!r}")
    return value


def _range(value: str, label: str) -> str:
    if not SAFE_RANGE.match(value):
        raise HTTPException(status_code=400, detail=f"{label} tidak valid")
    return value.replace(" ", "")


def build_command(req: JobRequest, outdir: Path) -> list[str]:
    """Bangun argv highlights.py tanpa shell agar input tidak diinjeksi."""
    args = [
        sys.executable,
        "-u",
        str(HIGHLIGHTS),
        _source_value(req.source),
        "-o",
        str(outdir),
        "--top",
        str(req.top),
        "--min",
        str(req.min_len),
        "--max",
        str(req.max_len),
        "--crf",
        str(req.crf),
        "--layout",
        req.layout,
        "--facecam-detect",
        req.facecam_detect,
        "--facecam-ratio",
        str(req.facecam_ratio),
        "--facecam-fill",
        req.facecam_fill,
        "--game-fit",
        req.game_fit,
        "--reframe",
        req.reframe,
        "--caption-lang",
        req.caption_lang,
        "--caption-model",
        req.caption_model,
        "--caption-style",
        req.caption_style,
        "--caption-animation",
        req.caption_animation,
        "--caption-words",
        str(req.caption_words),
        "--caption-pos",
        req.caption_pos,
        "--caption-source",
        req.caption_source,
        "--caption-nsp",
        str(req.caption_nsp),
        "--watermark-pos",
        req.watermark_pos,
        "--watermark-width",
        str(req.watermark_width),
        "--watermark-margin",
        str(req.watermark_margin),
        "--watermark-opacity",
        str(req.watermark_opacity),
        "--watermark-cover",
        str(req.watermark_cover),
        "--thumbnail-style",
        req.thumbnail_style,
        "--filter-black",
        str(req.filter_black),
        "--filter-motion",
        str(req.filter_motion),
        "--filter-cutscene-ratio",
        str(req.filter_cutscene_ratio),
        "--hook-duration",
        str(req.hook_duration),
        "--hook-style",
        req.hook_style,
        "--workers",
        str(req.workers),
    ]
    if req.vertical:
        args.append("--vertical")
    if req.duration_plan:
        args += ["--duration-plan", req.duration_plan]
    if req.exclude:
        args += ["--exclude", _range(req.exclude, "--exclude")]
    if req.include:
        args += ["--include", _range(req.include, "--include")]
    if req.limit is not None:
        args += ["--limit", str(req.limit)]
    if req.dry_run:
        args.append("--dry-run")
    if req.contact_sheet:
        args.append("--contact-sheet")
    if req.debug:
        args.append("--debug")
    if req.facecam:
        args += ["--facecam", _rect(req.facecam, "--facecam")]
    if req.no_facecam_preset:
        args.append("--no-facecam-preset")
    if req.game_rect:
        args += ["--game-rect", _rect(req.game_rect, "--game-rect")]
    if req.template:
        args += ["--template", req.template]
    if req.title:
        args += ["--title", req.title]
    if req.hook:
        args += ["--hook", req.hook]
    if req.tag:
        args += ["--tag", req.tag]
    if req.hook_overlay:
        args.append("--hook-overlay")
    if req.captions:
        args.append("--captions")
    if req.caption_ocr:
        args.append("--caption-ocr")
    if req.caption_prompt:
        args += ["--caption-prompt", req.caption_prompt]
    if req.caption_box is True:
        args.append("--caption-box")
    elif req.caption_box is False:
        args.append("--no-caption-box")
    if req.caption_uppercase is True:
        args.append("--caption-uppercase")
    elif req.caption_uppercase is False:
        args.append("--no-caption-uppercase")
    if req.snap_sentences:
        args.append("--snap-sentences")
    if req.watermark:
        args += ["--watermark", str(_asset_path(req.watermark, label="watermark"))]
    if req.outro:
        args += ["--outro", str(_asset_path(req.outro, label="outro"))]
    if req.outro_mute:
        args.append("--outro-mute")
    if req.loudnorm:
        args.append("--loudnorm")
    if req.poster:
        args.append("--poster")
    if req.thumbnail:
        args.append("--thumbnail")
    if req.thumbnail_text:
        args += ["--thumbnail-text", req.thumbnail_text]
    if req.post_auto:
        args.append("--post-auto")
    if req.post_caption:
        args += ["--post-caption", req.post_caption]
    if req.hashtags:
        args += ["--hashtags", req.hashtags]
    if req.chat:
        args += ["--chat", str(_asset_path(req.chat, label="chat"))]
    if req.filter_cutscene:
        args.append("--filter-cutscene")
    if req.no_filter:
        args.append("--no-filter")
    if req.no_motion:
        args.append("--no-motion")
    if req.no_cache:
        args.append("--no-cache")
    if req.no_skip_used:
        args.append("--no-skip-used")
    if req.fetch_format:
        args += ["--fetch-format", req.fetch_format]
    return args


@dataclass
class Job:
    id: str
    request: dict
    command: list[str]
    outdir: Path
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    returncode: int | None = None
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    clips: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    process: subprocess.Popen | None = field(default=None, repr=False)
    log_path: Path | None = field(default=None, repr=False)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "returncode": self.returncode,
            "source": self.request.get("source"),
            "preset": self.request.get("preset"),
            "outdir": str(self.outdir.relative_to(ROOT)),
            "clip_count": len(self.clips),
            "error": self.error,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[Job] = queue.Queue()
        self._lock = threading.Lock()
        WEB_OUT.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._worker, daemon=True).start()

    def submit(self, req: JobRequest) -> Job:
        if req.max_len < req.min_len:
            raise HTTPException(status_code=400, detail="max harus >= min")
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        source = req.source.strip()
        stem = Path(source).stem if not re.match(r"^https?://", source, re.I) else "url"
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("._-")[:40] or "clip"
        outdir = WEB_OUT / f"{stem}-{job_id}"
        command = build_command(req, outdir)
        job = Job(
            id=job_id,
            request=req.model_dump(),
            command=command,
            outdir=outdir,
        )
        with self._lock:
            self._jobs[job_id] = job
        self._queue.put(job)
        return job

    def get(self, job_id: str) -> Job:
        self._adopt_finished()
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job tidak ada")
        return job

    def list(self) -> list[Job]:
        self._adopt_finished()
        with self._lock:
            jobs = list(self._jobs.values())
        return sorted(jobs, key=lambda job: job.created_at, reverse=True)

    def _adopt_finished(self) -> None:
        """Daftarkan hasil yang sudah ada di disk setelah API restart.

        Job yang selesai saat proses API mati tetap punya manifest.json;
        tanpa ini dashboard kehilangan hasilnya.
        """
        for manifest in WEB_OUT.glob("*/manifest.json"):
            match = JOB_SUFFIX.search(manifest.parent.name)
            if not match:
                continue
            job_id = match.group(1)
            with self._lock:
                if job_id in self._jobs:
                    continue
            try:
                data = json.loads(manifest.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            clips = data.get("clips")
            candidates = data.get("candidates")
            has_clips = isinstance(clips, list) and bool(clips)
            # Dry run tidak menghasilkan klip, tapi kandidat + contact sheet
            # tetap berharga; adopsi agar riwayatnya tidak hilang.
            has_candidates = isinstance(candidates, list) and bool(candidates)
            if not has_clips and not has_candidates:
                continue
            finished = manifest.stat().st_mtime
            job = Job(
                id=job_id,
                request={"source": str(data.get("source") or ""), "preset": None},
                command=[],
                outdir=manifest.parent,
                status="done",
                created_at=finished,
                finished_at=finished,
                returncode=0,
                clips=clips,
                candidates=candidates if isinstance(candidates, list) else [],
                log_path=manifest.parent / "job.log",
            )
            with self._lock:
                self._jobs.setdefault(job_id, job)

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            job.status = "cancelled"
            process = job.process
        if process is not None and process.poll() is None:
            _kill_group(process)
        return job

    def _worker(self) -> None:
        while True:
            job = self._queue.get()
            if job.status == "cancelled":
                job.finished_at = time.time()
                continue
            job.outdir.mkdir(parents=True, exist_ok=True)
            log_path = job.outdir / "job.log"
            job.log_path = log_path
            with self._lock:
                job.status = "running"
                job.started_at = time.time()
            try:
                # Log ke file, bukan pipe: kalau proses API mati/restart,
                # highlights.py tetap jalan dan tidak kena BrokenPipe.
                with open(log_path, "w", encoding="utf-8", buffering=1) as log_file:
                    process = subprocess.Popen(
                        job.command,
                        cwd=str(PIPELINE),
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        text=True,
                        start_new_session=True,
                    )
                    with self._lock:
                        job.process = process
                    rc = process.wait()
                with self._lock:
                    job.returncode = rc
                    if job.status != "cancelled":
                        job.status = "done" if rc == 0 else "failed"
                        if rc != 0:
                            job.error = f"highlights.py keluar dengan kode {rc}"
                    job.finished_at = time.time()
                    job.process = None
                if rc == 0 and job.status == "done":
                    job.clips = _read_manifest(job.outdir)
                    job.candidates = _read_candidates(job.outdir)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    job.status = "failed"
                    job.error = str(exc)
                    job.finished_at = time.time()
                    job.logs.append(f"ERROR: {exc}")
            finally:
                self._queue.task_done()


def _read_manifest(outdir: Path) -> list[dict]:
    path = outdir / "manifest.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    clips = data.get("clips") or []
    return clips if isinstance(clips, list) else []


def _read_candidates(outdir: Path) -> list[dict]:
    """Kandidat dari manifest (dipakai setelah API restart)."""
    path = outdir / "manifest.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("candidates") or []
    return items if isinstance(items, list) else []


def _log_tail(path: Path | None, limit: int = 400) -> list[str]:
    """Baca ekor log dari file; aman kalau file belum ada."""
    if path is None:
        return []
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 262_144))
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    return data.splitlines()[-limit:]


def _kill_group(process: subprocess.Popen, grace: float = 5.0) -> None:
    """Matikan proses beserta anak-anaknya (ffmpeg, yt-dlp).

    Job dijalankan dengan `start_new_session=True`, jadi SIGTERM ke PID
    induk saja tidak menyentuh ffmpeg/yt-dlp. Kirim ke seluruh grup proses
    lalu paksa SIGKILL kalau belum berhenti setelah `grace` detik.
    """
    try:
        pid = process.pid
    except AttributeError:  # proses sudah direap
        return
    try:
        group = os.getpgid(pid)
    except (ProcessLookupError, OSError):
        group = None
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            if group is not None:
                os.killpg(group, sig)
            elif sig is signal.SIGTERM:
                process.send_signal(sig)
        except (ProcessLookupError, OSError):
            break
        try:
            process.wait(timeout=grace)
            break
        except subprocess.TimeoutExpired:
            continue


_CANDIDATE_RE = re.compile(
    r"^\s*#(\d+)\s+([\d.]+)s\s*->\s*([\d.]+)s\s+\(([\d.]+)s\)\s+skor\s+([\d.]+)"
)


def _candidate_lines(log_path: Path | None, logs: list[str]) -> list[dict]:
    """Kandidat final dari log ("#01 12.3s -> 40.1s ... skor 1.00")."""
    lines = _log_tail(log_path, limit=400) if log_path else logs[-400:]
    found: list[dict] = []
    for line in lines:
        match = _CANDIDATE_RE.match(line)
        if not match:
            continue
        index, start, end, dur, score = match.groups()
        found.append(
            {
                "index": int(index),
                "start": float(start),
                "end": float(end),
                "duration": float(dur),
                "score": float(score),
            }
        )
    return found


def _contact_sheet_name(outdir: Path) -> str | None:
    """Nama berkas contact sheet di folder job, kalau sudah dibuat."""
    path = outdir / "contact-sheet.jpg"
    if path.is_file() and path.stat().st_size > 0:
        return path.name
    return None


def _job_public(job: Job, *, logs: bool = True) -> dict:
    payload = job.summary()
    if not logs:
        payload["logs"] = []
    elif job.log_path is not None:
        payload["logs"] = _log_tail(job.log_path)
    else:
        payload["logs"] = job.logs[-400:]
    clips = []
    for clip in job.clips:
        item = dict(clip)
        name = item.get("file")
        if name:
            item["url"] = f"/api/jobs/{job.id}/files/{quote(str(name))}"
        for key in ("poster", "thumbnail"):
            name = item.get(key)
            if name:
                item[f"{key}_url"] = f"/api/jobs/{job.id}/files/{quote(str(name))}"
        post = item.get("post_caption")
        if isinstance(post, dict) and post.get("file"):
            item["caption_url"] = f"/api/jobs/{job.id}/files/{quote(str(post['file']))}"
        clips.append(item)
    payload["clips"] = clips
    sheet = _contact_sheet_name(job.outdir)
    payload["contact_sheet_url"] = (
        f"/api/jobs/{job.id}/files/{quote(sheet)}" if sheet else None
    )
    payload["clip_candidates"] = job.candidates or _candidate_lines(
        job.log_path, job.logs
    )
    return payload


manager = JobManager()
app = FastAPI(title="clip-studio local", version="0.1.0")


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """Kesalahan isi form -> 400 dengan pesan singkat.

    Pesan default Pydantic (422) ikut mengembalikan seluruh payload input,
    jadi diringkas menjadi daftar alasan saja.
    """
    reasons = []
    for item in exc.errors():
        msg = str(item.get("msg") or "")
        reasons.append(msg.removeprefix("Value error, "))
    return JSONResponse(
        status_code=400,
        content={"detail": reasons or ["permintaan tidak valid"]},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3200",
        "http://localhost:3000",
        "http://localhost:3200",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "root": str(ROOT),
        "pipeline": str(PIPELINE),
        "jobs": len(manager.list()),
    }


@app.get("/api/presets")
def presets() -> dict:
    return {"presets": PRESETS}


@app.get("/api/templates")
def templates() -> dict:
    return {"templates": ["banner"]}


ASSET_KINDS = {
    "watermark": (".png", ".webp", ".jpg", ".jpeg"),
    "outro": (".mp4", ".mov", ".webm"),
}


def _asset_candidates(kind: str, folders: tuple[Path, ...]) -> list[dict]:
    """Daftar aset di folder tertentu, hanya ekstensi yang cocok."""
    suffixes = ASSET_KINDS[kind]
    seen: dict[str, dict] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            try:
                rel = path.relative_to(PIPELINE).as_posix()
            except ValueError:
                rel = str(path)
            if rel in seen:
                continue
            size = path.stat().st_size
            seen[rel] = {
                "value": rel,
                "name": path.name,
                "size_mb": round(size / 1e6, 2) if kind == "outro" else None,
            }
    return list(seen.values())


ASSET_DB = ROOT / "web-data" / "assets.db"
asset_store = AssetStore(ASSET_DB)


def _seed_assets() -> None:
    """Sinkronkan file di disk ke database (mis. file yang disalin manual)."""
    asset_store.seed("watermark", _asset_candidates("watermark", (ASSET_DIR,)))
    asset_store.seed(
        "outro", _asset_candidates("outro", (ASSET_DIR, ASSET_DIR / "outro"))
    )


@app.get("/api/assets")
def assets() -> dict:
    """Aset watermark/outro dari database, plus jumlah yang disembunyikan."""
    _seed_assets()
    return {
        "watermark": asset_store.list("watermark"),
        "outro": asset_store.list("outro"),
        "hidden_count": asset_store.hidden_count(),
    }


@app.post("/api/assets/restore")
def restore_assets() -> dict:
    """Tampilkan lagi semua aset yang pernah disingkirkan."""
    return {"ok": True, "restored": asset_store.restore_all()}


@app.get("/api/assets/file")
def asset_file(path: str) -> FileResponse:
    """Sajikan aset di dalam folder assets/ saja (untuk pratinjau)."""
    target = (PIPELINE / path).resolve()
    try:
        target.relative_to(ASSET_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="path tidak valid") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="aset tidak ada")
    return FileResponse(target)


MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _asset_kind(kind: str) -> tuple[str, ...]:
    allowed = ASSET_KINDS.get(kind)
    if not allowed:
        raise HTTPException(status_code=400, detail=f"jenis aset tidak dikenal: {kind}")
    return allowed


def _safe_asset_name(kind: str, name: str) -> str:
    """Nama file yang aman: hanya basename, tanpa file tersembunyi."""
    allowed = _asset_kind(kind)
    safe = Path(name or "").name.strip()
    if not safe or safe.startswith("."):
        raise HTTPException(status_code=400, detail="nama file tidak valid")
    if Path(safe).suffix.lower() not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"format {kind} harus salah satu: {', '.join(allowed)}",
        )
    return safe


def _asset_target(path: str) -> Path:
    """Path aset di dalam assets/; menolak path di luar folder itu."""
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = PIPELINE / target
    target = target.resolve()
    try:
        target.relative_to(ASSET_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="path tidak valid") from exc
    return target


def _unique_asset_path(name: str) -> Path:
    """Hindari menimpa file lama: tambah -2, -3, ... sebelum ekstensi."""
    target = ASSET_DIR / name
    if not target.exists():
        return target
    stem, suffix = Path(name).stem, Path(name).suffix
    for index in range(2, 1000):
        candidate = ASSET_DIR / f"{stem}-{index}{suffix}"
        if not candidate.exists():
            return candidate
    raise HTTPException(status_code=409, detail="terlalu banyak file dengan nama sama")


@app.post("/api/assets")
async def upload_asset(kind: str, name: str, request: Request) -> dict:
    """Simpan aset baru dari dashboard ke folder assets/."""
    safe = _safe_asset_name(kind, name)
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="file kosong")
    if len(body) > MAX_UPLOAD_BYTES:
        limit = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=413, detail=f"file terlalu besar (maks {limit} MB)"
        )
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    target = _unique_asset_path(safe)
    try:
        target.relative_to(ASSET_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="path tidak valid") from exc
    target.write_bytes(body)
    value = f"{ASSET_DIR.name}/{target.name}"
    size_mb = round(len(body) / (1024 * 1024), 2)
    asset_store.add(kind, target.name, value, size_mb if kind == "outro" else None)
    return {"ok": True, "value": value, "name": target.name, "size_mb": size_mb}


@app.delete("/api/assets")
def delete_asset(path: str) -> dict:
    """Singkirkan aset dari galeri; file di disk tetap utuh."""
    if not asset_store.hide(path):
        raise HTTPException(status_code=404, detail="aset tidak ada di daftar")
    return {"ok": True, "hidden": path}


@app.post("/api/jobs")
def create_job(req: JobRequest) -> dict:
    job = manager.submit(req)
    return _job_public(job, logs=False)


@app.get("/api/jobs")
def list_jobs() -> dict:
    return {"jobs": [job.summary() for job in manager.list()[:30]]}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    return _job_public(manager.get(job_id))


@app.get("/api/jobs/{job_id}/log", response_class=PlainTextResponse)
def get_log(job_id: str) -> str:
    job = manager.get(job_id)
    if job.log_path is not None:
        return "\n".join(_log_tail(job.log_path, limit=MAX_LOG_LINES))
    return "\n".join(job.logs)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    return _job_public(manager.cancel(job_id), logs=False)


@app.get("/api/jobs/{job_id}/files/{name:path}")
def get_file(job_id: str, name: str) -> FileResponse:
    job = manager.get(job_id)
    path = (job.outdir / name).resolve()
    try:
        path.relative_to(job.outdir.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="path tidak valid") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file tidak ada")
    return FileResponse(path, filename=path.name)


def main() -> None:
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8765,
        reload=False,
    )


if __name__ == "__main__":
    main()
