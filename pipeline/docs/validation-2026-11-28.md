# Validasi VOD nyata — 2026-11-28

## Sumber

- `samples/live/gta6-ep9.mp4`: 3 jam 42 menit, 1280x720, ±3,6 GB.
- Segmen validasi: 300–900 detik, disalin lossless ke
  `/tmp/opencode/validation/vod-segment.mp4` (10 menit).

## Run 1 — end-to-end campaign

Perintah utama:

```bash
../.venv/bin/python highlights.py /tmp/opencode/validation/vod-segment.mp4 \
  --top 3 --min 20 --max 45 --vertical --layout split \
  --facecam-detect yunet --no-facecam-preset \
  --captions --caption-lang id --caption-model small \
  --caption-style bold --caption-pos seam \
  --caption-source streamer --caption-ocr --snap-sentences \
  --watermark assets/motionklip-watermark-logo.png \
  --watermark-pos tr --watermark-width 18 --watermark-margin 3 \
  --outro assets/template-3s.mp4 \
  --poster --thumbnail --thumbnail-style impact \
  --post-auto --post-caption "Momen Windah main GTA VI" --hashtags auto \
  -o /tmp/opencode/validation/run1
```

Hasil: selesai 105 detik. Facecam terdeteksi `(0,286,326,208)`. Sembilan
kandidat disaring menjadi tiga.

| Klip | Rentang | Durasi | Skor | Isi visual | Caption |
|---|---|---:|---:|---|---|
| 01 | 445,5–465,5 | 20,0s | 4,79 | Layar map/menu, diselingi transisi gelap | 8 baris |
| 02 | 314,1–334,8 | 20,6s | 4,66 | Cutscene/room | 16 baris |
| 03 | 205,4–225,4 | 20,0s | 3,97 | Driving/gameplay | Tidak ada |

Semua output 1080x1920 dan berdurasi ±24 detik karena outro 3 detik.

Lulus:

- Deteksi facecam YuNet dan fallback.
- Split 9:16, caption seam, watermark logo, outro.
- SRT + ASS untuk klip 01/02; OCR aktif.
- Poster, thumbnail impact, caption.txt, hashtag auto GTA/Windah.
- Snap kalimat mengubah klip 02 dari 334,1 ke 334,8 detik.

Tidak lulus / perlu perhatian:

- Klip 01 memilih layar map/menu, bukan momen gameplay yang menarik.
- Klip 03 tidak punya caption (perlu dicek apakah memang tanpa dialog
  streamer atau terbuang oleh guard cutscene/OCR).
- Panel facecam ikut menampilkan sedikit HUD game di sekitar facecam.
- Thumbnail impact menutupi sebagian besar gameplay; masih terbaca, tetapi
  perlu review manual untuk campaign.

## Run 2 — dry-run VOD penuh

Perintah: `--top 5 --min 20 --max 45 --vertical --facecam 0,278,328,210
--no-skip-used --dry-run`.

Analisis selesai 336 detik. Lima kandidat teratas:

| # | Mulai | Skor | Isi frame tengah |
|---|---:|---:|---|
| 01 | 4815,4s | 8,16 | Cutscene Lucia |
| 02 | 5221,0s | 7,11 | Cutscene Andrea |
| 03 | 12445,2s | 7,00 | Transisi gelap |
| 04 | 2978,0s | 6,59 | Cutscene/gameplay |
| 05 | 6531,1s | 6,51 | Cutscene Monty |

Empat dari lima kandidat adalah cutscene; satu frame tengah hampir hitam.
Ini menunjukkan sinyal audio/scene/motion masih menghargai cutscene dan
transisi, belum spesifik momen streamer/gameplay.

## Run 3 — filter cutscene

Ditambahkan `--filter-cutscene` (opt-in) yang mengambil 8 frame sampel per
kandidat, membaca band subtitle bawah dengan OCR, lalu menghitung fraksi
frame berpola `Nama: dialog` (mis. `Lucia:What is this?`). Ambang default
0,34; ubah dengan `--filter-cutscene-ratio`.

Perintah: `--top 5 --min 20 --max 45 --vertical --layout split
--facecam 0,278,328,210 --no-skip-used --no-cache --filter-cutscene --dry-run`.

Hasil: 7 cutscene dibuang (rasio 38–88%), termasuk Lucia, Andrea, Monty,
dan kandidat 2978s. Lima kandidat awal menyusut jadi empat:

| # | Mulai | Skor | Isi frame tengah |
|---|---:|---:|---|
| 01 | 12445,2s | 7,00 | Gameplay malam sangat gelap |
| 02 | 7516,5s | 6,50 | Gameplay kamar (bukan cutscene) |
| 03 | 13342,6s | 6,41 | Scene karakter di tepi pantai |
| 04 | 10022,2s | 6,27 | Gameplay singkat lalu layar loading |

Pemisahan pada 8 kandidat uji: cutscene 0,375–0,875; map/room/drive 0,000.
Filter ini tidak menyentuh kandidat tanpa subtitle dialog.

Sisa masalah setelah filter:

- Layar loading/menu beranimasi masih lolos (gerak panel 6,09; tidak hitam).
- Scene malam sangat gelap masih lolos (hanya 10% frame di bawah ambang hitam).
- Cutscene tanpa pola `Nama:` (teks sudah dilokalisasi) masih lolos.

## Run 4 — performa `--limit` dan bug preset facecam

`--limit` sebelumnya hanya memotong array skor setelah seluruh video
didekode. Sekarang durasi analisis diteruskan ke `combine`, dan
`audio_envelope`/`visual_signals` memakai `-t` pada input.

Hasil pada VOD 3 jam 42 menit:

| Perintah | Sebelum | Sesudah |
|---|---:|---:|
| `--limit 5 --dry-run` | 336s | **15,3s** |

Segmen 10 menit tetap selesai sekitar 25 detik dan menghasilkan kandidat yang
sama seperti Run 1 (445,5s dan 314,1s).

Saat menguji `--limit`, terungkap bug facecam: deteksi otomatis mengambil
sampel mulai detik ke-30, yang pada VOD ini masih layar "THE STREAM IS
STARTING" berisi artwork dua orang. YuNet mendeteksi wajah di artwork
(`744,206,268,172`), menyimpannya sebagai preset `1280x720`, lalu preset itu
dipakai run berikutnya dan mengubah kandidat serta skor.

Perbaikan: sampel deteksi dipindah ke tengah video (`dur * 0.5`). Setelah
perbaikan, segmen 10 menit mendeteksi `(0,290,328,206)`, sesuai layout
gameplay. Preset buruk dihapus.

## Run 5 — cache ASR lintas run

Transkripsi per window sekarang di-cache di `~/.cache/clip-studio/asr/`.
Kunci cache mencakup path sumber, ukuran, mtime, rentang, model, bahasa,
prompt, dan `nsp`, jadi mengganti salah satunya memicu transkripsi baru.

Uji 5 detik audio (`speech-id.mp4`, model `small`, bahasa `id`):

| Panggilan | Waktu |
|---|---:|
| pertama (model + transkripsi) | 5,70s |
| kedua (cache hit) | 0,00s |
| `use_cache=False` | 1,85s |

`--no-cache` sekarang mematikan cache sinyal dan cache ASR.

## Run 6 — guard subtitle bawaan

Smoke test caption pada `speech-long.mp4` sempat menghasilkan "tanpa caption".
`detect_burned_subs` mode piksel melihat 98,8% band bawah terang (kartun),
lalu guard menganggap klip itu cutscene dan membuang caption.

Perbaikan: jika coverage >60% dan `--caption-ocr` tidak aktif, empat frame
dikonfirmasi dengan OCR lebih dulu. Tidak ada teks → span piksel diabaikan;
ada teks → caption tetap dibuang.

Hasil:

- `speech-long.mp4`: caption 20 baris, bahasa `id`.
- Potongan cutscene Lucia: tetap tanpa caption.

## Run 7 — contact sheet

`--contact-sheet` menulis `contact-sheet.jpg` berisi tiga frame per kandidat
(25%, 50%, 75%) beserta timestamp dan skor. Pada segmen 10 menit, sheet
langsung menunjukkan kandidat #01 diawali layar map dan #03 diakhiri map.
Dengan begitu kandidat bermasalah bisa dilewati lewat `--exclude` sebelum
encode, tanpa perlu menebak dari skor.

## Run 8 — include manual dan re-clip #12/#13

Dry-run 60–120 detik dan 30–60 detik pada #12/#13 menunjukkan masalah yang
sama: peak skor sering berupa map, menu kendaraan, atau dialog. Window lebih
pendek tidak mengubah peak, hanya memotongnya.

Karena itu re-clip memakai 10 timestamp final lama dari
`...gta-6-gameplay-13/main` dan `...gta-6-gameplay-12/full`, dirender ulang
lewat `--include` dengan style windah-logo. Hasil:

| VOD | Klip | Resolusi | Durasi | Caption |
|---|---:|---|---:|---|
| #13 | 10 | 1080x1920 | 34,0s (30s + outro) | 10/10 |
| #12 | 10 | 1080x1920 | 34,0s (30s + outro) | 10/10 |

Poster dan thumbnail impact juga dibuat untuk semua klip.

Catatan caption:

- `--caption-source streamer` membuang caption di klip story karena guard
  cutscene; batch ini memakai `all` agar dialog tetap tampil.
- Model `medium` gagal total di satu window #13 (3 kata); fallback ke `small`
  menghasilkan 80 kata, lalu dipakai. Fallback yang sama mengisi #13 #04.

## Run 9 — crop kepala facecam

Setelah revisi, kepala streamer terlihat terpotong. Ada dua penyebab:

1. Box #12 `(1637,590,283,270)` mulai di bawah garis rambut.
2. Bug utama: koordinat `--facecam` 1920x1080 dipakai langsung pada window
   fetch 1280x720. ffmpeg menggeser crop ke batas frame, sehingga hasilnya
   tidak sesuai box dan sebagian kepala terpotong.

Perbaikan:

- `_facecam_window_rect` menskalakan input manual mode URL dari referensi
  1920x1080 ke resolusi window; preset dan hasil deteksi otomatis tidak
  diskalakan karena sudah dalam koordinat window.
- Box final #12 dan #13: `(1637,535,283,315)`.
- Box #13 lama `(1548,520,372,340)` juga terlalu lebar dan ikut mengambil
  gameplay (map) di sisi kiri; sudah diganti.

10 klip #12 dan 10 klip #13 dirender ulang. Verifikasi frame penuh: rambut,
dahi, dan dagu terlihat; tidak ada map/gameplay di panel facecam.

## Run 10 — caption pindah baris

Klip 12-04 menunjukkan caption turun-naik. Ada dua sebab: auto-shrink font
per chunk dan event ASS yang overlap karena word timestamp Whisper melewati
batas cue. Libass menggeser event yang bertumpuk.

Perbaikan: font global per klip + clamp start/end event ke batas chunk dan
`prev_end`. Hasil ASS 12-04: **39 event, 0 overlap**. 5 klip final dan paket
posting dirender ulang. Commit: `3e12021`.

## Temuan

1. **Tinggi — bias cutscene.** Kandidat skor tertinggi pada VOD penuh adalah
   cutscene, bukan reaksi/gameplay streamer.
2. **Tinggi — transisi gelap lolos filter.** Kandidat #03 punya frame tengah
   hampir hitam; filter hitam/statis belum cukup.
3. **Sedang — menu/map lolos.** Kandidat 10 menit pertama adalah layar map.
4. **Sedang — verifikasi caption.** Klip 03 tanpa caption; perlu dibedakan
   antara “memang tidak ada dialog” dan “terbuang guard cutscene”.
5. **Rendah — crop facecam.** Box deteksi menyertakan sedikit HUD/background
   di sekitar facecam.
6. **Rendah — thumbnail.** Teks impact besar menutupi gameplay; masih layak
   tetapi perlu review campaign.

## Rekomendasi

1. Tambah filter opsional cutscene/menu: burned-subtitle coverage (OCR),
   deteksi UI, dan black-transition ratio.
2. Turunkan bobot scene-cut/level untuk cutscene, atau tambah sinyal
   “streamer talk” sebagai syarat minimum.
3. Sebelum auto-post, review manual 3–5 klip teratas.
4. Uji ulang setelah filter selection diubah; gunakan VOD penuh yang sama
   sebagai regression suite.

## Status

- Kode tidak diubah pada validasi ini.
- Preset uji `1280x720` yang tersimpan otomatis dihapus kembali.
- Artefak mentah ada di `/tmp/opencode/validation/` dan tidak di-commit.
