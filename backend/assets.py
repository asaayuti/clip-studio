"""Metadata aset dashboard (SQLite).

File aset tetap tinggal di `pipeline/assets/`; database hanya menyimpan daftar
dan ukuran. Menghapus aset dari dashboard hanya menghapus baris database —
file di disk tidak pernah disentuh.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    value TEXT NOT NULL UNIQUE,
    size_mb REAL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class AssetStore:
    """Daftar aset di SQLite; tanpa ketergantungan eksternal."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def seed(self, kind: str, entries: list[dict]) -> int:
        """Masukkan file yang sudah ada di disk ke database (idempoten)."""
        added = 0
        now = time.time()
        with self._connect() as conn:
            for entry in entries:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO assets"
                    " (kind, filename, value, size_mb, created_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (
                        kind,
                        entry["name"],
                        entry["value"],
                        entry.get("size_mb"),
                        now,
                    ),
                )
                added += cur.rowcount
        return added

    def seed_once(self, entries: dict[str, list[dict]]) -> int:
        """Impor file di disk satu kali saja.

        Tanpa penanda ini, aset yang sudah dihapus dari database akan muncul
        lagi setiap daftar dibuka karena file aslinya tetap ada di disk.
        """
        with self._connect() as conn:
            done = conn.execute(
                "SELECT value FROM meta WHERE key = 'seeded'"
            ).fetchone()
        if done:
            return 0
        added = 0
        for kind, items in entries.items():
            added += self.seed(kind, items)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', '1')"
            )
        return added

    def delete(self, value: str) -> bool:
        """Hapus satu baris dari database; file di disk tidak disentuh."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM assets WHERE value = ?", (value,))
        return cur.rowcount > 0

    def list(self, kind: str) -> list[dict]:
        """Aset yang sedang tampil di galeri."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT filename AS name, value, size_mb FROM assets"
                " WHERE kind = ?"
                " ORDER BY filename COLLATE NOCASE",
                (kind,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add(self, kind: str, name: str, value: str, size_mb: float | None) -> None:
        """Tambah aset baru; nama yang sama hanya diperbarui metadatanya."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO assets (kind, filename, value, size_mb, created_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(value) DO UPDATE SET"
                "  kind = excluded.kind,"
                "  filename = excluded.filename,"
                "  size_mb = excluded.size_mb",
                (kind, name, value, size_mb, time.time()),
            )

    def hide(self, value: str) -> bool:
        """Singkirkan dari galeri tanpa menyentuh file di disk."""
        with self._connect() as conn:
            cur = conn.execute("UPDATE assets SET hidden = 1 WHERE value = ?", (value,))
        return cur.rowcount > 0

    def restore_all(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("UPDATE assets SET hidden = 0 WHERE hidden = 1")
        return cur.rowcount

    def hidden_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM assets WHERE hidden = 1"
            ).fetchone()
        return int(row["total"])
