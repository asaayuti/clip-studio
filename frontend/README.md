# clip-studio web (lokal)

Dashboard lokal untuk tuning dan menjalankan pipeline `highlights.py`.

## Jalankan

```bash
# dari root repo
uv pip install --python .venv/bin/python -r pipeline/requirements-web.txt
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765
```

```bash
cd frontend
npm install
npm run dev
```

Buka <http://127.0.0.1:3200>. API docs: <http://127.0.0.1:8765/docs>.

Untuk HP di Wi-Fi yang sama:

```bash
npm run dev:lan    # next dev -H 0.0.0.0 (origin LAN sudah di-allowlist)
# atau production: npm run build && npm run start:lan
```

Lalu buka `http://<IP-LAN-laptop>:3200`, mis.
`http://192.168.1.12:3200`. API tetap loopback dan di-proxy lewat Next.

Origin LAN yang boleh memakai dev server dicantumkan di
`allowedDevOrigins` (`frontend/next.config.ts`). Kalau IP laptop berubah
atau dipakai lewat tunnel, tambahkan di situ.

Catatan: ekstensi browser seperti pengelola VPN (mis. Urban VPN) menyuntik
atribut ke HTML sebelum React hidrasi dan memunculkan peringatan
"hydration mismatch" di console. Itu bukan bug aplikasi; nonaktifkan
ekstensi tersebut untuk origin ini kalau ingin console bersih.

## Fitur MVP

- Mode **Simpel** (opsi inti) dan **Advanced** (semua parameter, filter, dan
  opsi encoding); pilihan mode disimpan di browser.
- Tombol bahasa **EN/ID** di header: default English, seluruh label/placeholder/
  pesan status ikut berganti, pilihan disimpan di browser (localStorage).
- Preset GTA VI dan KOF.
- Kelola aset dari dashboard: kartu **+** untuk mengunggah watermark/outro
  (file ke `pipeline/assets/`, metadata ke SQLite `web-data/assets.db`), tombol
  **×** untuk menghapus aset dari dashboard. Yang dihapus **hanya baris
  database**; file asli di `pipeline/assets/` tetap utuh dan tidak pernah
  disentuh. Impor file dari disk hanya dilakukan sekali per database, jadi aset
  yang sudah dihapus tidak muncul lagi setelah reload.
  Mengunggah file dengan nama yang sudah ada tidak membuat salinan `-2`:
  isi identik memakai file yang sama, isi berbeda memperbarui file itu
  di tempat. Jadi satu nama = satu file, dan aset yang dihapus bisa
  dimunculkan lagi cukup dengan mengunggah ulang file yang sama.
- Tuning parameter: top/min/max, duration plan, include/exclude, limit,
  layout, facecam, game rect, template, caption, watermark, outro,
  filter cutscene/black/motion, dan opsi cache.
- Job queue satu worker, log live via polling, cancel job.
- Preview video, poster, thumbnail, caption, dan link download.
- Riwayat job terakhir.

## Arsitektur

- `backend/app.py`: FastAPI, validasi input, builder argv, job manager.
- `frontend/app/page.tsx`: form tuning + monitor.
- `frontend/next.config.ts`: rewrite `/api/*` ke `127.0.0.1:8765`.
- Output job: `clips/web/<nama-sumber>-<id>/`.

## Batasan

- Tanpa auth; bind ke loopback saja.
- Satu worker, cocok untuk laptop CPU-only.
- Job hilang dari daftar kalau API restart; file output tetap ada di disk.
- Tuning bobot scoring (`W_LEVEL`, dll.) belum diekspos; baru parameter CLI.
- Upload file dari browser belum ada; gunakan URL atau path lokal.
