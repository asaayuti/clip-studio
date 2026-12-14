# assets

Aset yang dipakai pipeline. Hanya aset berlisensi jelas yang ikut di repo;
watermark dan outro kampanye disimpan lokal dan tidak di-commit.

| File | Sumber | Dipakai untuk |
|---|---|---|
| `fonts/Anton-Regular.ttf` | Google Fonts (OFL) | judul `--template banner` |
| `fonts/Inter[opsz,wght].ttf` | Google Fonts (OFL) | hook + tag `--template hookbox` |
| `models/face_detection_yunet_2023mar.onnx` | OpenCV Zoo (MIT) | deteksi facecam YuNet |
| `templates/*.jpg` | contoh render dari pipeline | preview `--list-templates` |

Catatan:

- Watermark dan outro bersifat milik kampanye. Taruh file Anda sendiri di
  folder ini (mis. `watermark.png`, `outro.mp4`) lalu isi lewat form dashboard
  atau flag `--watermark` / `--outro`. Keduanya sudah di-`.gitignore`.
- Path aset divalidasi: kalau file tidak ada, job ditolak dengan 400 sebelum
  masuk antrean.
- Watermark sebaiknya tetap terbaca setelah diperkecil; default pipeline
  memakai lebar 14% output, kanan atas, opacity 1.0.
- Outro ditempel otomatis di akhir klip lewat `--outro`; kalau template Anda
  punya audio sendiri dan ingin dibisukan, tambahkan `--outro-mute`.
- Butuh watermark hanya untuk sebagian durasi? Pakai `--watermark-cover 0.75`.
