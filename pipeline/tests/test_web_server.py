"""Test backend web lokal: builder argumen dan validasi input."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO))

from backend.assets import AssetStore  # noqa: E402
from backend.app import (  # noqa: E402
    JOB_SUFFIX,
    PRESETS,
    JobRequest,
    _log_tail,
    _safe_asset_name,
    _store_asset_file,
    build_command,
)


class BuildCommandTest(unittest.TestCase):
    def _args(self, **kwargs) -> list[str]:
        req = JobRequest(source="https://www.youtube.com/watch?v=abc", **kwargs)
        return build_command(req, REPO / "clips" / "web" / "test")

    def test_defaults_include_vertical_and_captions(self) -> None:
        args = self._args()
        self.assertIn("--vertical", args)
        self.assertIn("--captions", args)
        self.assertIn("--top", args)
        self.assertEqual(args[args.index("--top") + 1], "5")
        self.assertIn("--filter-motion", args)

    def test_watermark_and_outro_are_absolute(self) -> None:
        # Path validator hanya memeriksa keberadaan file, bukan jenis medianya.
        args = self._args(
            watermark="assets/templates/banner.jpg",
            outro="assets/templates/hookbox.jpg",
        )
        wm = args[args.index("--watermark") + 1]
        outro = args[args.index("--outro") + 1]
        self.assertEqual(Path(wm), ROOT / "assets" / "templates" / "banner.jpg")
        self.assertEqual(Path(outro), ROOT / "assets" / "templates" / "hookbox.jpg")

    def test_caption_box_false(self) -> None:
        args = self._args(caption_box=False)
        self.assertIn("--no-caption-box", args)

    def test_include_is_normalized(self) -> None:
        args = self._args(include=" 1-2, 3-4 ")
        self.assertEqual(args[args.index("--include") + 1], "1-2,3-4")

    def test_bad_facecam_is_rejected(self) -> None:
        with self.assertRaises(HTTPException):
            self._args(facecam="1,2,3")

    def test_no_optional_assets(self) -> None:
        args = self._args(watermark=None, outro=None)
        self.assertNotIn("--watermark", args)
        self.assertNotIn("--outro", args)

    def test_facecam_fill_default_and_override(self) -> None:
        args = self._args()
        self.assertEqual(args[args.index("--facecam-fill") + 1], "blur")
        args = self._args(facecam_fill="black")
        self.assertEqual(args[args.index("--facecam-fill") + 1], "black")
        args = self._args(facecam_fill="mirror")
        self.assertEqual(args[args.index("--facecam-fill") + 1], "mirror")


class ValidationTest(unittest.TestCase):
    def _build(self, **kwargs):
        return JobRequest(source="https://www.youtube.com/watch?v=abc", **kwargs)

    def test_include_with_exclude_rejected(self) -> None:
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self._build(include="1-2", exclude="3-4")

    def test_include_with_duration_plan_rejected(self) -> None:
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self._build(include="1-2", duration_plan="2x15-30")

    def test_hook_overlay_needs_text_and_vertical(self) -> None:
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self._build(hook_overlay=True)
        with self.assertRaises(ValidationError):
            self._build(hook_overlay=True, hook="halo", vertical=False)
        # kombinasi sah tetap diterima
        req = self._build(hook_overlay=True, hook="halo")
        self.assertTrue(req.hook_overlay)

    def test_hook_overlay_with_template_rejected(self) -> None:
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self._build(hook_overlay=True, hook="halo", template="banner", title="X")

    def test_max_len_below_min_rejected(self) -> None:
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self._build(min_len=60, max_len=30)


class PresetTest(unittest.TestCase):
    def test_preset_defaults_are_valid_job_fields(self) -> None:
        allowed = set(JobRequest.model_fields)
        for preset in PRESETS:
            unknown = set(preset["defaults"]) - allowed
            self.assertFalse(unknown, f"{preset['key']}: {unknown}")

    def test_layout_previews_exist(self) -> None:
        for key in ("split", "single", "banner"):
            path = REPO / "frontend" / "public" / "layouts" / f"{key}.jpg"
            self.assertTrue(path.is_file(), f"gambar layout hilang: {path}")


class DiskResultTest(unittest.TestCase):
    def test_log_tail_reads_last_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "job.log"
            path.write_text("\n".join(f"baris {i}" for i in range(50)) + "\n")
            tail = _log_tail(path, limit=5)
        self.assertEqual(tail, [f"baris {i}" for i in range(45, 50)])

    def test_log_tail_missing_file(self) -> None:
        self.assertEqual(_log_tail(None), [])
        self.assertEqual(_log_tail(Path("/tmp/tidak-ada-job.log")), [])

    def test_job_suffix_parses_outdir_name(self) -> None:
        match = JOB_SUFFIX.search("url-20261130-013858-ff20")
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "20261130-013858-ff20")


if __name__ == "__main__":
    unittest.main()


class AssetGuardTest(unittest.TestCase):
    """Pengaman upload/hapus aset: nama file dan path."""

    def test_safe_name_keeps_basename(self) -> None:
        self.assertEqual(_safe_asset_name("watermark", "logo.png"), "logo.png")
        self.assertEqual(
            _safe_asset_name("outro", "Outro Final.MP4"), "Outro Final.MP4"
        )

    def test_safe_name_strips_directories(self) -> None:
        self.assertEqual(
            _safe_asset_name("watermark", "../../etc/logo.png"), "logo.png"
        )

    def test_wrong_extension_rejected(self) -> None:
        with self.assertRaises(HTTPException):
            _safe_asset_name("watermark", "movie.mp4")
        with self.assertRaises(HTTPException):
            _safe_asset_name("outro", "logo.png")

    def test_unknown_kind_rejected(self) -> None:
        with self.assertRaises(HTTPException):
            _safe_asset_name("avatar", "logo.png")

    def test_hidden_or_empty_name_rejected(self) -> None:
        for name in ("", "   ", ".env.png"):
            with self.assertRaises(HTTPException):
                _safe_asset_name("watermark", name)


class AssetFileTest(unittest.TestCase):
    """Upload ulang tidak boleh membuat file salinan (-2, -3, ...)."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())

    def test_writes_new_file(self) -> None:
        target = self.dir / "logo.png"
        _store_asset_file(target, b"isi-baru")
        self.assertEqual(target.read_bytes(), b"isi-baru")
        self.assertEqual(len(list(self.dir.iterdir())), 1)

    def test_same_name_same_content_keeps_single_file(self) -> None:
        target = self.dir / "logo.png"
        _store_asset_file(target, b"isi-sama")
        _store_asset_file(target, b"isi-sama")
        self.assertEqual(len(list(self.dir.iterdir())), 1)
        self.assertEqual(target.read_bytes(), b"isi-sama")

    def test_same_name_different_content_updates_in_place(self) -> None:
        target = self.dir / "logo.png"
        _store_asset_file(target, b"versi-lama")
        _store_asset_file(target, b"versi-baru")
        self.assertEqual(len(list(self.dir.iterdir())), 1)
        self.assertEqual(target.read_bytes(), b"versi-baru")

    def test_does_not_create_numbered_copies(self) -> None:
        for _ in range(3):
            _store_asset_file(self.dir / "logo.png", b"isi")
        names = sorted(path.name for path in self.dir.iterdir())
        self.assertEqual(names, ["logo.png"])


class AssetStoreTest(unittest.TestCase):
    """Metadata aset di SQLite (tanpa operasi hapus/sembunyi)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "assets.db"
        self.store = AssetStore(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_add_and_list(self) -> None:
        self.store.add("watermark", "logo.png", "assets/logo.png", None)
        items = self.store.list("watermark")
        self.assertEqual([item["name"] for item in items], ["logo.png"])
        self.assertEqual(items[0]["value"], "assets/logo.png")

    def test_list_only_returns_matching_kind(self) -> None:
        self.store.add("watermark", "logo.png", "assets/logo.png", None)
        self.store.add("outro", "end.mp4", "assets/end.mp4", 1.5)
        self.assertEqual([i["name"] for i in self.store.list("outro")], ["end.mp4"])
        self.assertEqual(len(self.store.list("watermark")), 1)

    def test_add_same_value_keeps_single_row(self) -> None:
        self.store.add("watermark", "a.png", "assets/a.png", None)
        self.store.add("watermark", "a.png", "assets/a.png", None)
        self.assertEqual(len(self.store.list("watermark")), 1)

    def test_delete_removes_only_database_row(self) -> None:
        self.store.add("watermark", "a.png", "assets/a.png", None)
        self.assertTrue(self.store.delete("assets/a.png"))
        self.assertEqual(self.store.list("watermark"), [])

    def test_delete_unknown_returns_false(self) -> None:
        self.assertFalse(self.store.delete("assets/tidak-ada.png"))

    def test_seed_once_does_not_readd_deleted_assets(self) -> None:
        entries = {
            "watermark": [{"name": "a.png", "value": "assets/a.png", "size_mb": None}]
        }
        self.assertEqual(self.store.seed_once(entries), 1)
        self.store.delete("assets/a.png")
        self.assertEqual(self.store.seed_once(entries), 0)
        self.assertEqual(self.store.list("watermark"), [])

    def test_seed_is_idempotent(self) -> None:
        entries = [{"name": "a.png", "value": "assets/a.png", "size_mb": None}]
        self.assertEqual(self.store.seed("watermark", entries), 1)
        self.assertEqual(self.store.seed("watermark", entries), 0)
        self.assertEqual(len(self.store.list("watermark")), 1)

    def test_database_file_created(self) -> None:
        self.assertTrue(self.db.is_file())
