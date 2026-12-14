"""Test regresi untuk perbaikan review (tanpa network/model whisper)."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import highlights  # noqa: E402
import caption  # noqa: E402
import recaption  # noqa: E402
import templates  # noqa: E402


class SafeCaptionStemTest(unittest.TestCase):
    def test_filter_characters_removed(self) -> None:
        for raw in ["Video #3: Part 1, Fix's", "a[b]c;d", "emoji 😭 saja"]:
            safe = highlights._safe_caption_stem(raw)
            self.assertRegex(safe, r"^[A-Za-z0-9._-]+$")
            self.assertTrue(safe)

    def test_plain_stem_kept(self) -> None:
        self.assertEqual(highlights._safe_caption_stem("clip_01"), "clip_01")

    def test_empty_stem_falls_back(self) -> None:
        self.assertEqual(highlights._safe_caption_stem("😭😭"), "clip")


class AtomicJsonTest(unittest.TestCase):
    def test_roundtrip_and_no_temp_left(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "manifest.json"
            highlights._write_json_atomic(path, {"a": 1, "clips": []})
            self.assertEqual(json.loads(path.read_text()), {"a": 1, "clips": []})
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])


class FetchTempNamesTest(unittest.TestCase):
    def test_temp_paths_are_unique(self) -> None:
        from fetch import _temp_dir, _temp_file

        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "video.m4a"
            files = {_temp_file(dest, ".part") for _ in range(3)}
            dirs = {_temp_dir(dest, "chunks") for _ in range(3)}
            self.assertEqual(len(files), 3)
            self.assertEqual(len(dirs), 3)


class PanelCropTest(unittest.TestCase):
    def test_right_bottom_facecam_excluded(self) -> None:
        self.assertEqual(
            highlights._panel_crop((1920, 1080), (1500, 700, 420, 380)),
            (0, 0, 1500, 1080),
        )

    def test_left_facecam_excluded(self) -> None:
        self.assertEqual(
            highlights._panel_crop((1920, 1080), (8, 315, 312, 200)),
            (320, 0, 1600, 1080),
        )

    def test_bottom_facecam_excluded(self) -> None:
        self.assertEqual(
            highlights._panel_crop((1920, 1080), (700, 800, 500, 280)),
            (0, 0, 1920, 800),
        )

    def test_no_facecam_uses_full_frame(self) -> None:
        self.assertEqual(highlights._panel_crop((1920, 1080), None), (0, 0, 1920, 1080))


class YuNetHelpersTest(unittest.TestCase):
    def test_sample_size_landscape(self) -> None:
        self.assertEqual(highlights._detect_sample_size((1920, 1080)), (640, 360))

    def test_sample_size_portrait(self) -> None:
        self.assertEqual(highlights._detect_sample_size((1080, 1920)), (360, 640))

    def test_face_box_expands_to_facecam(self) -> None:
        cam = highlights._facecam_from_face((56.0, 156.0, 31.0, 39.0), 640, 360)
        self.assertIsNotNone(cam)
        assert cam is not None
        x, y, w, h = cam
        self.assertLessEqual(x, 10)
        self.assertGreater(w, 120)
        self.assertLess(w, 180)
        self.assertGreater(h, 70)
        self.assertLess(h, 110)
        self.assertGreater(y, 130)


class CaptionHelpersTest(unittest.TestCase):
    def test_build_srt(self) -> None:
        chunks = [
            [caption.Word(0.0, 0.5, "Halo")],
            [caption.Word(0.6, 0.8, "dunia")],
        ]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "clip.srt"
            caption.build_srt(chunks, out)
            text = out.read_text()
        self.assertIn("00:00:00,000 --> 00:00:00,600", text)
        self.assertIn("Halo", text)
        self.assertIn("dunia", text)

    def test_ocr_text_filter(self) -> None:
        self.assertTrue(caption._ocr_text_ok([[None, "Raymond: Yo, Ray", 0.9]]))
        self.assertFalse(caption._ocr_text_ok([[None, "...", 0.9]]))
        self.assertFalse(caption._ocr_text_ok([[None, "Hello", 0.2]]))

    def test_speaker_subtitle_pattern(self) -> None:
        self.assertTrue(caption.is_speaker_subtitle("Lucia:What is this?"))
        self.assertTrue(caption.is_speaker_subtitle("Monty: Closer ladies!"))
        self.assertFalse(caption.is_speaker_subtitle("TOP UP"))
        self.assertFalse(caption.is_speaker_subtitle("R2"))
        self.assertFalse(caption.is_speaker_subtitle("CHANGEPOSE"))
        self.assertFalse(caption.is_speaker_subtitle("TOPUP 50: promonya"))

    def test_speaker_subtitle_ratio(self) -> None:
        calls: list[float] = []

        def fake_texts(_video, at, _size, band=True, scale=1):
            calls.append(at)
            if len(calls) <= 2:
                return [("Lucia:Hi", 0.9)]
            return [("TOP UP", 0.9)]

        with patch.object(caption, "ocr_frame_texts", fake_texts):
            ratio = caption.speaker_subtitle_ratio(
                Path("x.mp4"), 100.0, 8.0, (640, 360)
            )
        self.assertEqual(ratio, 0.25)
        self.assertEqual(len(calls), 8)
        self.assertAlmostEqual(calls[0], 100.0 + 8.0 / 9.0)

    def test_first_srt_text(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "clip.srt"
            path.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nHalo dunia\n\n"
                "2\n00:00:01,000 --> 00:00:02,000\nBaris kedua\n"
            )
            self.assertEqual(caption.first_srt_text(path, max_words=2), "Halo dunia")

    def test_parse_srt_words(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "clip.srt"
            path.write_text("1\n00:00:01,000 --> 00:00:03,000\nHalo dunia\n")
            chunks = caption.parse_srt(path)
        self.assertEqual(len(chunks), 1)
        self.assertEqual([w.text for w in chunks[0]], ["Halo", "dunia"])
        self.assertAlmostEqual(chunks[0][0].start, 1.0)
        self.assertAlmostEqual(chunks[0][1].start, 2.0)

    def test_sentence_spans_break_on_punctuation_and_gap(self) -> None:
        words = [
            caption.Word(0.0, 0.5, "Halo."),
            caption.Word(0.6, 1.0, "Dunia"),
            caption.Word(2.0, 2.4, "Lagi"),
        ]
        self.assertEqual(
            caption.sentence_spans(words),
            [(0.0, 0.5), (0.6, 1.0), (2.0, 2.4)],
        )

    def test_bold_style_uses_anton_and_orange(self) -> None:
        chunks = [[caption.Word(0.0, 0.5, "Halo")]]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "bold.ass"
            caption.build_ass(chunks, 1080, 1920, out, style="bold", box=False)
            text = out.read_text()
        self.assertIn("Style: Reels,Anton", text)
        self.assertIn("&H00007AFF&", text)

    def test_pop_animation_tag(self) -> None:
        chunks = [[caption.Word(0.0, 0.5, "Halo")]]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "pop.ass"
            caption.build_ass(chunks, 1080, 1920, out, animation="pop")
            text = out.read_text()
        self.assertIn(r"\t(0,120,\fscx100\fscy100)", text)

    def test_font_size_is_global_per_clip(self) -> None:
        chunks = [
            [
                caption.Word(0.0, 0.3, "LOCK"),
                caption.Word(0.3, 0.6, "IN"),
                caption.Word(0.6, 0.9, "DULU,"),
            ],
            [caption.Word(1.0, 1.3, "OK")],
        ]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "global.ass"
            caption.build_ass(chunks, 1080, 1920, out)
            text = out.read_text()
        self.assertIn("Style: Reels,DejaVu Sans,81,", text)
        for line in text.splitlines():
            if line.startswith("Dialogue:"):
                self.assertNotIn(r"\fs", line)

    def test_no_overlapping_dialogue_events(self) -> None:
        chunks = [
            [
                caption.Word(0.0, 0.5, "satu"),
                caption.Word(1.0, 1.3, "dua"),
            ],
            [caption.Word(1.0, 1.4, "tiga")],
        ]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "no-overlap.ass"
            caption.build_ass(chunks, 1080, 1920, out)
            text = out.read_text()

        def seconds(ts: str) -> float:
            h, m, rest = ts.split(":")
            s, cs = rest.split(".")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 100

        events = []
        for line in text.splitlines():
            match = re.match(r"Dialogue: 0,([\d:.]+),([\d:.]+),", line)
            if match:
                events.append((seconds(match.group(1)), seconds(match.group(2))))
        events.sort()
        self.assertGreaterEqual(len(events), 2)
        for (_, end), (start, _) in zip(events, events[1:]):
            self.assertLessEqual(end, start + 1e-6)

    def test_fade_only_at_chunk_boundaries(self) -> None:
        chunks = [
            [
                caption.Word(0.0, 0.3, "satu"),
                caption.Word(0.3, 0.6, "dua"),
                caption.Word(0.6, 0.9, "tiga"),
            ]
        ]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "fade.ass"
            caption.build_ass(chunks, 1080, 1920, out, animation="fade")
            text = out.read_text()
        dialogues = [line for line in text.splitlines() if line.startswith("Dialogue:")]
        self.assertIn(r"\fad(30,0)", dialogues[0])
        self.assertNotIn(r"\fad", dialogues[1])
        self.assertIn(r"\fad(0,30)", dialogues[-1])

    def test_all_caption_styles_build(self) -> None:
        chunks = [[caption.Word(0.0, 0.5, "Halo")]]
        with tempfile.TemporaryDirectory() as folder:
            for style in caption.CAPTION_STYLES:
                out = Path(folder) / f"{style}.ass"
                caption.build_ass(
                    chunks,
                    1080,
                    1920,
                    out,
                    style=style,
                    box=caption.CAPTION_STYLES[style]["box"],
                )
                self.assertTrue(out.is_file())

    def test_burned_sub_false_positive_keeps_caption(self) -> None:
        words = [
            caption.Word(0.0, 0.6, "Halo"),
            caption.Word(0.6, 1.2, "dunia"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch.object(
                    caption, "detect_burned_subs", lambda *a, **k: [(0.0, 2.0)]
                ),
                patch.object(caption, "_ocr_text_in_range", lambda *a, **k: False),
                patch.object(
                    caption, "transcribe_range", lambda *a, **k: (words, "id")
                ),
            ):
                result = caption.make_subtitles(
                    Path("tidak-dibaca.mp4"),
                    0.0,
                    2.0,
                    "clip",
                    Path(folder),
                    640,
                    360,
                    source="streamer",
                    src_size=(640, 360),
                )
        self.assertIsNotNone(result)

    def test_burned_sub_confirmed_drops_caption(self) -> None:
        words = [
            caption.Word(0.0, 0.6, "Halo"),
            caption.Word(0.6, 1.2, "dunia"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch.object(
                    caption, "detect_burned_subs", lambda *a, **k: [(0.0, 2.0)]
                ),
                patch.object(caption, "_ocr_text_in_range", lambda *a, **k: True),
                patch.object(
                    caption, "transcribe_range", lambda *a, **k: (words, "id")
                ),
            ):
                result = caption.make_subtitles(
                    Path("tidak-dibaca.mp4"),
                    0.0,
                    2.0,
                    "clip",
                    Path(folder),
                    640,
                    360,
                    source="streamer",
                    src_size=(640, 360),
                )
        self.assertIsNone(result)

    def test_medium_falls_back_to_small(self) -> None:
        small_words = [
            caption.Word(i * 0.5, (i + 1) * 0.5, f"kata{i}") for i in range(8)
        ]
        calls: list[str] = []

        def fake_range(_src, _start, _dur, **kwargs):
            model = kwargs.get("model_size", "small")
            calls.append(model)
            if model == "medium":
                return [caption.Word(0.0, 0.5, "satu")], "id"
            return small_words, "id"

        with tempfile.TemporaryDirectory() as folder:
            with patch.object(caption, "transcribe_range", fake_range):
                result = caption.make_subtitles(
                    Path("tidak-dibaca.mp4"),
                    0.0,
                    30.0,
                    "clip",
                    Path(folder),
                    640,
                    360,
                    model_size="medium",
                    source="all",
                )
        self.assertIsNotNone(result)
        self.assertEqual(calls, ["medium", "small"])

    def test_make_subtitles_with_word_override(self) -> None:
        words = [
            caption.Word(0.0, 0.8, "Halo"),
            caption.Word(0.9, 1.8, "dunia"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            result = caption.make_subtitles(
                Path("tidak-dibaca.mp4"),
                0.0,
                2.0,
                "clip",
                work,
                1080,
                1920,
                source="all",
                words_override=words,
                language_override="id",
                box=False,
            )
            self.assertIsNotNone(result)
            assert result is not None
            ass, srt, language, lines = result
            self.assertTrue(ass.is_file())
            self.assertTrue(srt.is_file())
            self.assertEqual(language, "id")
            self.assertEqual(lines, 1)


class ThumbnailTest(unittest.TestCase):
    def test_all_styles_render(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            frame = Path(folder) / "frame.jpg"
            Image.new("RGB", (640, 360), (80, 120, 160)).save(frame)
            for style in templates.THUMBNAIL_STYLES:
                out = Path(folder) / f"{style}.jpg"
                templates.render_thumbnail(
                    frame, "Momen gila hari ini", 360, 640, out, style
                )
                self.assertTrue(out.is_file())
                self.assertGreater(out.stat().st_size, 1000)

    def test_long_text_is_truncated(self) -> None:
        _, lines = templates._thumb_fit(
            "kata panjang " * 40,
            lambda size: templates._inter(size, 700),
            240,
            90,
            40,
            max_lines=2,
        )
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith("…"))


class RecaptionTest(unittest.TestCase):
    def test_style_defaults(self) -> None:
        self.assertEqual(recaption.style_options("bold", None, None), (False, True))
        self.assertEqual(recaption.style_options("clean", None, None), (False, False))
        self.assertEqual(recaption.style_options("default", None, None), (True, True))
        self.assertEqual(recaption.style_options("bold", True, False), (True, False))

    def test_editor_command_with_arguments(self) -> None:
        with patch.dict(os.environ, {"EDITOR": "code --wait"}):
            self.assertEqual(recaption.editor_command(), ["code", "--wait"])


class AutoHashtagTest(unittest.TestCase):
    def test_gta_tags(self) -> None:
        tags = highlights.auto_hashtags("GTA VI momen")
        self.assertIn("#GTAVI", tags)
        self.assertNotIn("#windahbasudara", tags)

    def test_generic_tags(self) -> None:
        tags = highlights.auto_hashtags("podcast biasa")
        self.assertIn("#shorts", tags)
        self.assertNotIn("#motionklip", tags)  # branding kampanye tidak lagi di kode


class FaceCropTest(unittest.TestCase):
    def test_expression_follows_face(self) -> None:
        expr, y = highlights.face_crop_expression(
            [(0.0, 0.2), (1.0, 0.5)],
            (1920, 1080),
            1080,
            1920,
        )
        self.assertEqual(y, 0)
        self.assertIn("if(lt(t,1.00),143,1167)", expr)

    def test_expression_centers_portrait_y(self) -> None:
        _, y = highlights.face_crop_expression(
            [(0.0, 0.5)],
            (1080, 2400),
            1080,
            1920,
        )
        self.assertGreater(y, 0)


class FacecamWindowTest(unittest.TestCase):
    def test_manual_remote_is_scaled(self) -> None:
        rect = (1637, 535, 283, 315)
        scaled = highlights._facecam_window_rect(
            rect, (1280, 720), manual=True, remote=True
        )
        self.assertEqual(scaled, (1091, 357, 189, 210))

    def test_preset_and_local_are_not_scaled(self) -> None:
        rect = (1637, 535, 283, 315)
        self.assertEqual(
            highlights._facecam_window_rect(
                rect, (1280, 720), manual=False, remote=True
            ),
            rect,
        )
        self.assertEqual(
            highlights._facecam_window_rect(
                rect, (1280, 720), manual=True, remote=False
            ),
            rect,
        )
        self.assertEqual(
            highlights._facecam_window_rect(
                rect, (1920, 1080), manual=True, remote=True
            ),
            rect,
        )


class DurationFallbackTest(unittest.TestCase):
    def test_format_na_uses_stream_duration(self) -> None:
        info = {
            "format": {"duration": "N/A"},
            "streams": [{"duration": "12.5"}],
        }
        self.assertEqual(highlights.duration_of(info), 12.5)

    def test_no_duration_returns_zero(self) -> None:
        self.assertEqual(highlights.duration_of({}), 0.0)

    def test_format_zero_uses_stream_duration(self) -> None:
        info = {
            "format": {"duration": "0"},
            "streams": [{"duration": "12.5"}],
        }
        self.assertEqual(highlights.duration_of(info), 12.5)


class DedupeRetryTest(unittest.TestCase):
    def test_pool_expands_until_enough_candidates(self) -> None:
        dur = 500.0
        n = int(dur / highlights.FRAME_S) + 1
        score = np.zeros(n, dtype=np.float32)
        for t in range(10, 491, 10):
            score[int(t / highlights.FRAME_S)] = 5.0
        # 45 momen pertama sudah pernah dipakai, 4 momen terakhir masih segar
        used = [(float(t - 2), float(t + 8), "old") for t in range(10, 451, 10)]
        kept, candidates = highlights.pick_unused(
            score, dur, 4, 5.0, 8.0, [], used, no_filter=True
        )
        self.assertEqual(len(kept), 4)
        self.assertGreater(len(candidates), 32)


class LoadUsedRangesTest(unittest.TestCase):
    def test_reads_manifest_from_custom_root(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "stream" / "varian" / "manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(
                json.dumps(
                    {
                        "source": "https://www.youtube.com/watch?v=abcdefghijk",
                        "clips": [{"start": 10.0, "end": 20.0}],
                    }
                )
            )
            used = highlights.load_used_ranges("yt:abcdefghijk", root)
            self.assertEqual(used, [(10.0, 20.0, "varian")])


class HookboxBoundsTest(unittest.TestCase):
    def test_long_hook_stays_on_canvas(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "hook.png"
            templates.render_hookbox(
                "INI HOOK YANG SANGAT PANJANG SEKALI " * 12,
                "MotionKlip",
                1080,
                1920,
                out,
            )
            alpha = Image.open(out).getchannel("A")
            bbox = alpha.getbbox()
            self.assertIsNotNone(bbox)
            assert bbox is not None
            self.assertGreaterEqual(bbox[0], 0)
            self.assertGreaterEqual(bbox[1], 0)
            self.assertLess(bbox[2], 1080)
            self.assertLess(bbox[3], 1920)


if __name__ == "__main__":
    unittest.main()
