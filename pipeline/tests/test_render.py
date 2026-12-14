"""Test render per layout pada video sintetis pendek."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import highlights  # noqa: E402
import render  # noqa: E402
import templates  # noqa: E402


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "butuh ffmpeg/ffprobe",
)
class RenderLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="clip-render-"))
        cls.sample = cls.tmp / "sample.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15:duration=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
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

    def _size(self, path: Path) -> tuple[int, int]:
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
        stream = json.loads(res.stdout)["streams"][0]
        return int(stream["width"]), int(stream["height"])

    def _export(self, index: int, **kwargs) -> Path:
        out, _ = highlights.export(
            self.sample,
            highlights.Clip(0.0, 2.0, 5.0, 1.0),
            index,
            self.tmp,
            crf=30,
            **kwargs,
        )
        return out

    def test_single_vertical(self) -> None:
        out = self._export(
            1,
            vertical=True,
            src_size=(320, 180),
            layout="single",
        )
        self.assertEqual(self._size(out), (1080, 1920))

    def test_split_vertical(self) -> None:
        out = self._export(
            2,
            vertical=True,
            src_size=(320, 180),
            layout="split",
            facecam=(200, 100, 100, 80),
        )
        self.assertEqual(self._size(out), (1080, 1920))

    def test_split_horizontal(self) -> None:
        out = self._export(
            3,
            vertical=False,
            src_size=(320, 180),
            layout="split",
            facecam=(200, 100, 100, 80),
        )
        self.assertEqual(self._size(out), (320, 180))

    def test_banner_template(self) -> None:
        overlay = templates.build_overlay(
            templates.TEMPLATES["banner"],
            title="JUDUL UJI",
            outdir=self.tmp,
        )
        out = self._export(
            4,
            vertical=True,
            src_size=(320, 180),
            layout="single",
            facecam=(200, 100, 100, 80),
            overlay=overlay,
        )
        self.assertEqual(self._size(out), (1080, 1350))

    def test_hook_overlay_on_single(self) -> None:
        # Hook overlay berdiri sendiri: harus jalan di layout single tanpa
        # watermark (dulu grafnya tidak memakai overlay sama sekali).
        hook = templates.build_overlay(
            templates.HOOK_OVERLAY,
            hook="HOOK UJI",
            tag="MotionKlip",
            outdir=self.tmp,
        )
        out = self._export(
            5,
            vertical=True,
            src_size=(320, 180),
            layout="single",
            facecam=(200, 100, 100, 80),
            hook_overlay=hook,
        )
        self.assertEqual(self._size(out), (1080, 1920))

    def test_hook_overlay_graph_uses_input_once(self) -> None:
        # Regresi: hook dulu ditempel dua kali saat watermark kosong,
        # sehingga [1:v] dikonsumsi ulang tanpa split.
        hook = templates.build_overlay(
            templates.HOOK_OVERLAY,
            hook="HOOK UJI",
            tag="MotionKlip",
            outdir=self.tmp,
        )
        graphs: list[str] = []
        original = render.run

        def spy(cmd, **kwargs):
            if "-filter_complex" in cmd:
                graphs.append(cmd[cmd.index("-filter_complex") + 1])
            return original(cmd, **kwargs)

        render.run = spy
        try:
            self._export(
                7,
                vertical=True,
                src_size=(320, 180),
                layout="split",
                facecam=(200, 100, 100, 80),
                hook_overlay=hook,
            )
        finally:
            render.run = original
        self.assertTrue(graphs, "graf filter tidak terbentuk")
        graph = graphs[0]
        self.assertEqual(graph.count("[1:v]"), 1, graph)
        self.assertEqual(graph.count("[ovl]overlay"), 1, graph)

    def test_hook_overlay_on_split(self) -> None:
        hook = templates.build_overlay(
            templates.HOOK_OVERLAY,
            hook="HOOK UJI",
            tag="MotionKlip",
            outdir=self.tmp,
        )
        out = self._export(
            6,
            vertical=True,
            src_size=(320, 180),
            layout="split",
            facecam=(200, 100, 100, 80),
            hook_overlay=hook,
        )
        self.assertEqual(self._size(out), (1080, 1920))


if __name__ == "__main__":
    unittest.main()
