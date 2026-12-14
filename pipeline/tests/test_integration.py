"""Integration test yang memakai ffmpeg pada video sintetis pendek."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "butuh ffmpeg/ffprobe",
)
class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="clip-test-"))
        cls.sample = cls.tmp / "sample.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15:duration=6",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=0.8*sin(2*PI*440*t)*(between(t\\,1\\,2)"
            "+between(t\\,4\\,5)):s=16000:d=6",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-g",
            "15",
            "-keyint_min",
            "15",
            "-sc_threshold",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(cls.sample),
        ]
        res = subprocess.run(cmd, capture_output=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.decode(errors="replace")[:500])

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _probe_size(self, path: Path) -> tuple[int, int]:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
        )
        info = json.loads(res.stdout)
        stream = info["streams"][0]
        return int(stream["width"]), int(stream["height"])

    def test_signal_duration_limit(self) -> None:
        sys.path.insert(0, str(ROOT))
        import signals

        part = signals.audio_envelope(self.sample, max_s=2.0)
        full = signals.audio_envelope(self.sample)
        self.assertLessEqual(len(part), int(2.0 / signals.FRAME_S) + 2)
        self.assertLess(len(part), len(full))

        motion, _talk, cuts = signals.visual_signals(self.sample, 2.0)
        self.assertGreater(len(motion), 0)
        self.assertLessEqual(len(motion), int(2.0 * signals.MOTION_FPS) + 3)
        if cuts:
            self.assertLessEqual(max(cuts), 2.5)

    def test_include_bypasses_scoring(self) -> None:
        out = self.tmp / "include-out"
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT / "highlights.py"),
                str(self.sample),
                "--include",
                "1.0-2.5",
                "--no-cache",
                "-o",
                str(out),
            ],
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual(len(manifest["clips"]), 1)
        clip = manifest["clips"][0]
        self.assertAlmostEqual(clip["start"], 1.0, places=2)
        self.assertAlmostEqual(clip["end"], 2.5, places=2)
        self.assertTrue((out / clip["file"]).is_file())

    def test_contact_sheet(self) -> None:
        from PIL import Image

        import review
        from selection import Clip

        out = self.tmp / "contact-sheet.jpg"
        clips = [
            Clip(0.0, 2.0, 1.0, 1.0),
            Clip(3.0, 5.0, 0.5, 0.5),
        ]
        result = review.build_contact_sheet(self.sample, clips, out)
        self.assertEqual(result, out)
        with Image.open(out) as img:
            self.assertGreater(img.width, 0)
            self.assertGreater(img.height, 0)

    def test_asr_cache_reuses_result(self) -> None:
        import caption

        with tempfile.TemporaryDirectory() as folder:
            calls: list[Path] = []

            def fake_transcribe(wav, **_kwargs):
                calls.append(wav)
                return [caption.Word(0.1, 0.5, "halo")], "id"

            with (
                patch.dict(os.environ, {"CLIP_STUDIO_ASR_CACHE": folder}),
                patch.object(caption, "transcribe", fake_transcribe),
            ):
                first = caption.transcribe_range(self.sample, 0.0, 2.0)
                second = caption.transcribe_range(self.sample, 0.0, 2.0)
                third = caption.transcribe_range(self.sample, 0.0, 2.0, use_cache=False)

        self.assertEqual(first, second)
        self.assertEqual(third, second)
        self.assertEqual(len(calls), 2)

    def test_recaption_burns_edited_srt(self) -> None:
        srt = self.tmp / "edit.srt"
        srt.write_text(
            "1\n00:00:00,200 --> 00:00:01,200\nHalo dunia\n\n"
            "2\n00:00:02,000 --> 00:00:03,000\nBaris kedua\n"
        )
        out = self.tmp / "recaptioned.mp4"
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT / "recaption.py"),
                str(self.sample),
                "--srt",
                str(srt),
                "--out",
                str(out),
                "--style",
                "bold",
            ],
            capture_output=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        self.assertTrue(out.is_file())
        self.assertEqual(self._probe_size(out), (320, 180))

    def test_live_clip_reencode(self) -> None:
        outdir = self.tmp / "live"
        outdir.mkdir(exist_ok=True)
        res = subprocess.run(
            [
                sys.executable,
                str(ROOT / "live_clip.py"),
                str(self.sample),
                "-o",
                str(outdir),
                "--reencode",
                "--segment",
                "1",
                "--pre",
                "1",
                "--post",
                "1",
                "--threshold-db",
                "3",
                "--cooldown",
                "2",
                "--max-clips",
                "1",
            ],
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        clips = list(outdir.glob("*.mp4"))
        self.assertEqual(len(clips), 1)
        self.assertGreater(clips[0].stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
