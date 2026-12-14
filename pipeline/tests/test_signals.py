"""Golden test sinyal: nilai dibekukan agar refactor tidak mengubah skor."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import signals  # noqa: E402


class RobustZTest(unittest.TestCase):
    def test_golden_values(self) -> None:
        x = np.array([0, 1, 2, 3, 4], dtype=float)
        expected = [-0.574284, -0.287142, 0.0, 0.287142, 0.574284]
        np.testing.assert_allclose(signals.robust_z(x), expected, atol=1e-6)


class ChatSignalTest(unittest.TestCase):
    def test_golden_values(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            chat = Path(folder) / "chat.txt"
            chat.write_text("0:00:05 halo\n0:00:06 halo2\n0:00:35 halo3\n")
            result = signals.chat_signal(chat, 60, 10)
        expected = [11.141646, 0.0, 0.0, 3.342494, 0.0, 0.0]
        np.testing.assert_allclose(result, expected, atol=1e-5)


class CombineGoldenTest(unittest.TestCase):
    def test_golden_score(self) -> None:
        def fake_audio(_path, max_s=None):
            return np.linspace(-30, -5, 101, dtype=np.float32)

        def fake_visual(_path, _dur, cam=None, src_size=None):
            motion = np.linspace(0, 3, 20, dtype=np.float32)
            talk = np.linspace(0, 2, 101, dtype=np.float32)
            return motion, talk, [2.0, 5.0, 8.0]

        with (
            patch.object(signals, "audio_envelope", fake_audio),
            patch.object(signals, "visual_signals", fake_visual),
        ):
            score, meta = signals.combine(
                Path("tidak-dibaca.mp4"),
                10.0,
                None,
                use_motion=True,
                cam=(0, 0, 1, 1),
                src_size=(100, 100),
                use_cache=False,
            )

        self.assertEqual(score.shape, (101,))
        np.testing.assert_allclose(
            score[:5],
            [0.264689, 0.305758, 0.348552, 0.393070, 0.439314],
            atol=1e-5,
        )
        self.assertAlmostEqual(float(score.max()), 4.221161, places=5)
        self.assertAlmostEqual(float(score.mean()), 2.131069, places=5)
        self.assertEqual(meta["scenes"], 3)
        self.assertEqual(meta["motion_gate"], "on")
        self.assertEqual(len(meta["components"]["cuts"]), 101)


if __name__ == "__main__":
    unittest.main()
