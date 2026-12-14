# clip-studio — auto potong highlight + caption

Cari momen ramai di video panjang, potong jadi klip pendek, lalu transkripsi
dan bakar subtitle gaya Reels/TikTok. Semua jalan di CPU (tanpa CUDA),
butuh `ffmpeg` + `numpy` + `faster-whisper` (template visual juga butuh
`pillow`). Untuk input URL juga butuh `yt-dlp` + `curl`.

Ini bagian pertama dari pipeline yang di-tweet `@e1genqq`:
**VOD → cari momen → potong → caption**.

## Instalasi

Butuh Python 3.12, `ffmpeg`/`ffprobe`, dan `yt-dlp` (untuk input URL).

```bash
uv venv --python 3.12
uv pip install --python ../.venv/bin/python -r requirements.txt
# opsional: YuNet + OCR
uv pip install --python ../.venv/bin/python --no-deps \
  -r requirements-optional.txt
```

Kalau memakai venv biasa, `pip install -r requirements.txt` juga cukup.

## Pakai

```bash
cd ~/projects/web/clip-studio/pipeline

# lihat kandidat dulu tanpa encode
../.venv/bin/python highlights.py video.mp4 --top 8 --dry-run

# review frame tiap kandidat sebelum encode
../.venv/bin/python highlights.py video.mp4 --top 8 --dry-run --contact-sheet

# export klip
../.venv/bin/python highlights.py video.mp4 --top 8

# vertikal 9:16 + subtitle otomatis
../.venv/bin/python highlights.py video.mp4 --top 8 --vertical --captions

# suara Indonesia, paksa bahasa biar tidak salah deteksi
../.venv/bin/python highlights.py video.mp4 --top 8 --vertical --captions --caption-lang id

# tambah sinyal chat (lonjakan komentar)
../.venv/bin/python highlights.py video.mp4 --top 8 --chat chat.csv

# video statis / talking head: matikan sinyal gerakan
../.venv/bin/python highlights.py video.mp4 --no-motion

# langsung dari URL YouTube (unduh audio + proxy 240p saja)
../.venv/bin/python highlights.py "https://www.youtube.com/watch?v=XXXX" --top 5 \
  --vertical --captions --caption-lang id --caption-model medium

# uji cepat 5 menit pertama dari URL yang panjang
../.venv/bin/python highlights.py "https://www.youtube.com/watch?v=XXXX" --limit 5 --top 3
```

Hasil: `clips/<nama>_01.mp4`, dst + `manifest.json` (timestamp, skor, sinyal,
bahasa subtitle, jumlah baris) + `clips/captions/*.ass` dan `*.srt` kalau
subtitle dibuat. `--poster` menambah `<klip>.poster.jpg`;
`--thumbnail` menambah `<klip>.thumb.jpg`.
Kalau `--post-caption` / `--hashtags` / `--post-auto` diisi, tiap klip juga
dapat `<klip>.caption.txt` siap posting.

### Format chat.csv

Satu baris per pesan, timestamp di depan, teks bebas setelahnya:

```
0:12:04 wkwkwk
0:12:05 GG
00:12:07 itu gimana
754,pesan pakai detik juga boleh
```

## Flag

| Flag | Arti |
|---|---|
| `--top N` | jumlah klip (default 5) |
| `--include START-END[,..]` | render hanya rentang ini, lewati scoring |
| `--exclude START-END[,..]` | hindari rentang ini saat memilih kandidat |
| `--min` / `--max` | panjang klip dalam detik (15 / 45) |
| `--vertical` | crop tengah ke 1080x1920 |
| `--chat FILE` | sinyal tambahan dari lonjakan chat |
| `--no-motion` | matikan sinyal **dan** filter gerakan (talking head, menu statis) |
| `--no-cache` | paksa analisis ulang, abaikan cache sinyal + ASR |
| `--no-filter` | jangan saring kandidat hitam/statis/cutscene |
| `--filter-black 0.45` | ambang rasio frame nyaris hitam (0-1) |
| `--filter-motion 1.5` | ambang median gerakan panel gameplay |
| `--filter-cutscene` | buang cutscene bersubtitle `Nama: dialog` (opt-in, butuh OCR) |
| `--filter-cutscene-ratio 0.34` | ambang rasio frame sampel bersubtitle dialog |
| `--crf N` | kualitas x264, kecil = lebih bagus (default 20) |
| `--captions` | transkripsi + burn-in subtitle; juga menulis SRT |
| `--caption-lang id` | paksa bahasa (default deteksi otomatis) |
| `--caption-model small` | ukuran model: tiny/base/small/medium |
| `--caption-style bold` | `default`, `bold`, `boxed`, `clean`, `neon`, `retro` |
| `--caption-animation pop` | `fade` (default), `pop`, `none` |
| `--caption-words 3` | maksimal kata per baris subtitle (default 3; bold 2) |
| `--caption-pos auto` | `seam` untuk split (tidak menutupi game), `bottom` untuk single |
| `--caption-prompt "..."` | konteks/ejaan buat whisper (slang, istilah game) |
| `--caption-source all` | `streamer` (default) buang kata yang berimpit subtitle game; `all` pakai semua |
| `--caption-ocr` | konfirmasi subtitle bawaan game dengan OCR (RapidOCR/PaddleOCR via ONNX); hanya untuk `--caption-source streamer` |
| `--caption-nsp 0.8` | ambang no_speech whisper; naikkan kalau streamer bicara di atas audio game |
| `--caption-box` / `--no-caption-box` | plat latar caption; default mengikuti gaya |
| `--caption-uppercase` / `--no-caption-uppercase` | kapital caption; default mengikuti gaya |
| `--snap-sentences` | geser batas klip ke kalimat terdekat (Whisper, lebih lambat) |
| `--poster` | simpan frame poster `<klip>.poster.jpg` |
| `--thumbnail` | simpan thumbnail bergaya `<klip>.thumb.jpg` |
| `--thumbnail-style impact` | `impact`, `banner`, `minimal`, `boxed`, `neon` |
| `--thumbnail-text "..."` | teks thumbnail; default title/hook/caption/SRT/nama sumber |
| `--layout split` | panel facecam atas + gameplay bawah (default) |
| `--reframe face` | crop vertikal single mengikuti wajah YuNet |
| `--template banner` | template visual 4:5: bar putih + judul + emoji, facecam kiri atas |
| `--template hookbox` | template visual 9:16: facecam strip atas + kotak hook + tag |
| `--list-templates` | tampilkan daftar template + preview, lalu keluar |
| `--title "..."` | judul bar untuk `--template banner` (otomatis KAPITAL, emoji boleh) |
| `--hook "..."` | teks kotak hook; `**kata**` = merah, `\n`/`|` = baris baru |
| `--tag MotionKlip` | label merah di kotak hook (kosongkan untuk menyembunyikan) |
| `--hook-duration 3` | durasi kotak hook tampil di awal klip (detik) |
| `--facecam x,y,w,h` | posisi facecam manual (default: auto + preset) |
| `--game-rect x,y,w,h` | area gameplay manual untuk layout split (mis. layar HP KOF) |
| `--game-fit contain` | panel gameplay: `cover` (penuh, crop) atau `contain` (utuh + bar hitam) |
| `--loudnorm` | normalisasi audio ke -14 LUFS |
| `--watermark FILE` | tempel gambar watermark (PNG/WebP/JPG) di klip |
| `--watermark-pos tr` | posisi watermark: `tr`/`tl`/`br`/`bl` (default `tr`) |
| `--watermark-width 14` | lebar watermark dalam % lebar output |
| `--watermark-margin 4` | jarak watermark dari tepi dalam % lebar output |
| `--watermark-opacity 1.0` | opacity watermark 0-1 |
| `--watermark-cover 1.0` | fraksi durasi klip yang menampilkan watermark; `0.75` untuk syarat UGC MotionKlip |
| `--outro FILE` | video outro/template yang ditempel di akhir klip |
| `--outro-mute` | ganti audio outro jadi silent |
| `--post-caption "..."` | caption siap posting → `<klip>.caption.txt` |
| `--post-auto` | isi caption dari title/hook/SRT/nama sumber |
| `--hashtags auto` | hashtag heuristik generik dari judul (GTA/KOF/lainnya) |
| `--limit N` | batasi analisis + pencarian ke N menit pertama (uji cepat) |
| `--workers N` | koneksi paralel saat input berupa URL (default 8) |
| `--fetch-format 299` | format window video: 298/720p (default), 299/1080p untuk sumber 1440p |
| `--keep-fetch` | simpan window hasil unduh di `~/.cache/clip-studio/fetch` |
| `--dry-run` | cuma tampilkan timestamp, tanpa encode |
| `--contact-sheet` | buat `contact-sheet.jpg`: 3 frame per kandidat untuk review |
| `--debug` | kontribusi tiap sinyal per klip |
| `-o DIR` | folder output (default `clips/`) |

## Cara skornya kerja

Empat sinyal, masing-masing dinormalisasi adaptif (z-score terhadap baseline
bergerak 5 menit, jadi bagian video yang dasarnya keras/lembut tetap adil):

| Sinyal | Bobot | Menangkap |
|---|---|---|
| `onset` | 1.6 | lonjakan mendadak — teriak, impact, reaksi |
| `level` | 1.0 | bagian yang keras secara umum |
| `cuts` | 0.6 | kepadatan pergantian gambar (adegan ramai) |
| `motion` | 0.5 | gerakan gambar (auto-bypass kalau video statis) |
| `talk` | 1.3 | gerakan mulut di ROI facecam — penanda streamer bicara |
| `chat` | 1.2 | lonjakan jumlah pesan per 10 detik |

Onset sengaja paling berat: musik credit dan intro panjang punya level tinggi
tapi onset rendah, jadi tidak lagi menang. Dua bug yang sudah ditutup:
z-score meledak di ujung file (credit akhir) dan sinyal datar (tone konstan).

Batas klip melebar mengikuti skor sampai 30% puncak, lalu di-snap ke
pergantian scene terdekat supaya potongan tidak jatuh di tengah gerakan.

## Cache sinyal & saringan kandidat

Sinyal mentah (`level`, `onset`, `cuts`, `motion`, `talk`) disimpan di
`~/.cache/clip-studio/signals/<nama>-<hash>.npz`. Hash mencakup path, ukuran,
mtime, durasi, kotak facecam, dan ukuran frame — video yang diedit atau facecam
yang diubah otomatis dihitung ulang. Mengubah bobot atau mengambil `--top` lain
tidak menyentuh decode sama sekali.

Cache juga menyimpan daftar scene-cut. Sebelumnya satu run bisa mendekode
video yang sama **4x**: scene di `combine`, scene lagi di `main`, lalu motion
dan mulut sebagai proses terpisah. Sekarang tiga sinyal visual (scene-cut,
motion, mulut) dihitung dalam **satu decode** dengan tiga output ffmpeg.

Sebelum render, tiap kandidat diukur pada window-nya:

- rasio frame nyaris hitam (luma < 8) — membuang fade/transisi
- median gerakan panel gameplay (area facecam di tepi kiri dikecualikan) —
  membuang menu, map, dan layar loading yang statis

Kandidat yang lolos diurutkan ulang berdasarkan skor, lalu diambil `--top`.
Kalau semua tersaring, longgarkan `--filter-motion` / `--filter-black`, atau
pakai `--no-filter`.
`--contact-sheet` menulis `<outdir>/contact-sheet.jpg` berisi tiga frame
(25%, 50%, 75%) per kandidat, jadi transisi, menu, atau scene gelap bisa
dicek sebelum encode.
`--include "START-END,..."` melewati scoring dan filter, berguna untuk
merender ulang timestamp yang sudah dipilih manual:

```bash
../.venv/bin/python highlights.py video.mp4 \
  --include "12038-12068,2653-2683" -o clips/ulang
```

Filter cutscene bersifat opt-in: delapan frame per kandidat dibaca OCR pada
band subtitle bawah, lalu kandidat dibuang kalau minimal 34% frame memuat pola
`Nama: dialog` (mis. `Lucia:What is this?`). Butuh
`pip install -r requirements-optional.txt`. Filter ini tidak mendeteksi
cutscene yang teksnya sudah dilokalisasi tanpa nama penutur, atau layar
loading beranimasi; keduanya masih perlu review manual.

Terukur: sampel 5 menit **9 detik** (run pertama) dan 3,4 detik (cache hit).
VOD 3,7 jam **5:20** run pertama (sebelumnya 14:18), cache hit 9 detik.
Dengan `--limit 5`, VOD 3,7 jam turun dari **5:36** menjadi **15 detik** karena
audio dan visual hanya didekode 5 menit pertama.

## Mode URL: unduh audio + proxy, bukan 3,6 GB

`highlights.py` menerima URL YouTube langsung. Yang diunduh hanya yang dipakai:

1. **Audio penuh** (216 MB) lewat segmen HLS — untuk `level`/`onset` dan caption.
2. **Proxy 240p penuh** (320 MB) lewat HLS — untuk `cuts`, `motion`, `talk`.
3. **Window 720p** hanya untuk klip final (~33 MB untuk 5 klip).

Kenapa tidak audio saja? Diukur pada VOD yang sama: kandidat dari audio saja
**0 dari 5** sama dengan analisis penuh. Sinyal `talk` (bobot 1,3) plus
`motion`/`cuts` menggeser pilihan sejauh itu. Proxy 240p menutup selisihnya:
korelasi sinyal vs 720p **motion 0,999 / talk 0,996**, scene-cut 9/9 cocok,
pilihan final **4 dari 5** sama.

### Cara unduhnya

- **HLS, bukan byte-range DASH.** YouTube membatasi per koneksi *dan* per jenis
  stream. Terukur di mesin ini: DASH audio 140 = **32 KB/s**, DASH 240p =
  **48 KB/s**, DASH 720p = **520 KB/s** per koneksi; 8 koneksi paralel ke 720p
  = **4,07 MB/s**. Segmen HLS lebih cepat lagi: audio 234 = **4,10 MB/s**,
  video 240p (229) = **3,70 MB/s** dengan 12-16 koneksi.
- **`--download-sections` tetap lambat** walau tanpa `--force-keyframes-at-cuts`:
  `"*600-660"` → 14,35 MiB dalam 32 s = **0,45 MB/s** (ffmpeg, satu koneksi).
  Jadi segmen dipotong sendiri, bukan lewat opsi itu.
- **Window 720p** diambil dari `sidx` fragmented MP4: baca index (~27 KB), pilih
  fragment 6 detik yang menutupi kandidat, unduh paralel, gabung. Hasilnya
  **frame identik** dengan sumber (PSNR `inf` di t=600/630/659) dan audio
  **lag 0** (korelasi 1,0).
- Audio window di-encode ulang, bukan `-c copy`: potongan AAC yang mulai di
  tengah frame menaikkan `no_speech_prob` ke ~0,68 (ambang 0,6) sehingga
  whisper membuang semua segmen. Setelah encode ulang: 0,55.

### Angka sebelum/sesudah (VOD 3j42m, 1280x720 60fps)

| | sebelum (unduh penuh) | sesudah (mode URL) |
|---|---|---|
| byte diunduh | 3,79 GB | **570 MB** (216 + 320 + 33) |
| unduh | **28:36** (2,21 MB/s) | **~2:29** (audio 52,8 s + proxy 86,6 s + window 8,0 s) |
| analisis sinyal | 5:20 (720p penuh) | **44,5 s** (proxy 240p) |
| render 5 klip + caption `medium` | 1:44 | ~1:52 |
| **total sampai 5 klip** | **~35:40** | **~5:10** |

```bash
# baseline lama: unduh penuh 3,79 GB (1716 s)
time yt-dlp -f "298+140" URL -o gta6-ep9.mp4

# mode URL: audio 216,1 MB dalam 52,8 s (4,10 MB/s)
time ../.venv/bin/python fetch.py URL --audio-only -o ~/.cache/clip-studio/audio

# 5 klip + caption medium (cold: ~5:10; cache hit: 119,5 s)
time ../.venv/bin/python highlights.py URL --top 5 --vertical --captions \
  --caption-lang id --caption-model medium
```

Run kedua dengan parameter sama: sinyal cache hit, audio/proxy tidak diunduh
ulang, tinggal window + render = **119,5 s**. File: audio di
`~/.cache/clip-studio/audio/<id>.m4a`, proxy di
`~/.cache/clip-studio/proxy/<id>-<w>x<h>.mp4`.

## Sinyal `talk` (streamer bicara)

Di stream yang audionya didominasi game, energi audio tidak bisa dipakai untuk
tahu kapan streamer bicara. Karena itu ada sinyal tambahan: gerakan di area
mulut, dihitung dari ROI yang posisinya relatif terhadap kotak facecam
(30-80% lebar, 12-60% tinggi), di-grid 0,1 detik lalu di-z-score.

Bukti kenapa perlu: pada detik 181,8-182,1 di rekaman GTA VI, mulut terbuka
(tiga frame berturut-turut) sementara audio justru turun ke -40 dB — game
menang 25-30 dB atas mic streamer. Korelasi mulut vs audio di jendela itu
negatif (-0,55), jadi bukan desync (offset rekaman cuma -36 ms), melainkan
memang tidak ada suara streamer yang terdengar.

Konsekuensi: klip yang dipilih bergeser ke momen dia benar-benar ngomong.
Batasnya, sinyal ini proksi — gerakan tangan/angguk kepala di area yang sama
juga ikut terhitung.

## Caption (`caption.py`)

Rentang klip → wav 16k mono → `faster-whisper` word-level → dikelompokkan
2-3 kata per baris → ASS dengan **kata aktif berwarna kuning** → burn-in
libass dalam encode yang sama (bukan dua kali encode).

- Font DejaVu Sans Bold, ukuran ikut tinggi frame, margin bawah 20% (vertikal)
  supaya tidak ketutup UI TikTok/Reels.
- Model di-cache satu kali per run, jadi 8 klip tidak load model 8 kali.
- Kalau klip tidak ada dialog (musik/SFX saja), subtitle **tidak** dibuat.
  Whisper cenderung memaksa jadi teks di audio musik ("YOU", "THANK YOU"),
  jadi ada tiga lapis penjaga: `no_speech_threshold`, filter
  `no_speech_prob > 0.6` per segmen, dan guard durasi/daftar kalimat halusinasi.
- File `.ass` dan `.srt` disimpan di `clips/captions/` — bisa diedit tangan
  lalu di-burn ulang tanpa transkripsi ulang.
- Gaya caption: `default`, `bold` (Anton/Impact, 2 kata, highlight oranye),
  `boxed`, atau `clean`. `--snap-sentences` menggeser batas klip ke kalimat
  terdekat sebelum render (memakai Whisper, jadi lebih lambat).
- `--caption-ocr` memakai RapidOCR (model PaddleOCR via ONNX) untuk memastikan
  band bawah benar-benar berisi teks subtitle, bukan UI/logo terang. Ini opt-in
  karena OCR menambah waktu per klip.
- `--thumbnail` membuat `<klip>.thumb.jpg` dengan gaya `impact`, `banner`,
  `minimal`, atau `boxed`; `--thumbnail-text` menimpa teks otomatis.
- `--post-auto` menulis caption dari `--title`/`--hook`/cue SRT pertama/nama
  sumber. `--hashtags auto` memakai heuristik campaign (GTA/KOF/Windah) atau
  tag generik; isi manual kalau butuh tag khusus.
- `recaption.py` adalah alur editor SRT: edit file `.srt` (opsional lewat
  `--edit`), lalu burn ulang ke klip tanpa transkripsi.

Kecepatan CPU (Ryzen 5 6600H, 12 thread, model small int8):
kurang lebih **0,3x realtime** — 1 menit audio ≈ 18 detik. 3 klip (43 detik
audio, termasuk 3x encode) ≈ 18 detik total.

Ukur di stream GTA VI asli (15 detik audio): `small` 4,3s · `medium` 10s.
`medium` lebih akurat untuk audio game ("Cabron", "sangat dekat" benar;
`small` jadi "sangat kena-kena berbicara"). 4 klip + `medium` ≈ 1 menit 20.

## Layout split (format default)

Format clip gaming: panel atas facecam, panel bawah gameplay, caption besar
omongan streamer di perbatasan panel. **Ini layout default sekarang.**

```bash
../.venv/bin/python highlights.py stream.mp4 --top 4 --vertical \
  --captions --caption-lang id --caption-model medium
```

- **Posisi facecam otomatis**: kalau `--facecam x,y,w,h` tidak diisi, pipeline
  mendeteksi wajah dengan YuNet (butuh `opencv-python-headless` + model
  `assets/models/face_detection_yunet_2023mar.onnx`), mengelompokkan wajah
  antar-frame, lalu memperluas box wajah jadi panel facecam. Kalau YuNet tidak
  tersedia/gagal, fallback ke heuristik warna kulit. Hasilnya disimpan sebagai
  preset per resolusi di `~/.config/clip-studio/presets.json`. Run berikutnya
  di resolusi sama langsung pakai preset. Kalau keduanya gagal → fallback ke
  layout single.
- Paksa metode deteksi: `--facecam-detect yunet|skin|auto`.
  Tambahkan `--no-facecam-preset` untuk mengabaikan preset dan deteksi ulang.
- Timpa manual kapan saja: `--facecam 8,315,312,200`.
- **Subtitle bawaan game dibiarkan** — pembagiannya: caption besar = omongan
  streamer, subtitle kecil di bawah = milik game. Kalau mau dibuang:
  `--hide-src-subs 0.18` (potong 18% bawah panel gameplay).
- Panel facecam pakai *fit + latar blur*, bukan cover-crop. Cover-crop bikin
  wajah ke-zoom 3-4x dan pecah, karena cam di stream biasanya cuma ~300x200 px.
- Letterbox sumber dibuang otomatis lewat `cropdetect` (fallback: full frame).
- `--loudnorm` menargetkan -14 LUFS (standar platform). Referensi TikTok yang
  dicek ternyata -7 LUFS — itu kencang berlebihan, telinga penonton cepat lelah.
- Batas: kalau cam streamer berupa *cutout tanpa background* (green screen),
  panel atas tetap memperlihatkan gameplay di belakang tubuhnya.

## Reframe vertikal berbasis wajah

Untuk `--layout single --vertical`, crop default ada di tengah. Dengan
`--reframe face`, YuNet melacak wajah 2 fps, lintasannya dihaluskan, lalu crop
ffmpeg mengikuti posisi wajah. Ini pengganti praktis SAM2/BoxMOT untuk kasus
satu subjek; bukan facecam split.

```bash
../.venv/bin/python highlights.py video.mp4 --top 3 --vertical \
  --layout single --reframe face
```

## Template visual (pilih sebelum clip)

Template = kanvas + penataan facecam/gameplay + overlay teks. Cek daftarnya:

```bash
../.venv/bin/python highlights.py --list-templates
```

| Key | Kanvas | Gaya | Teks |
|---|---|---|---|
| `banner` | 1080x1350 (4:5) | bar putih di atas, facecam potret kiri atas, gameplay 4:5 | `--title` |
| `hookbox` | 1080x1920 (9:16) | facecam strip penuh di atas, gameplay di bawah | `--hook` + `--tag` |

Preview ada di `assets/templates/banner.jpg` dan
`assets/templates/hookbox.jpg`.

### `banner` — 4:5, judul + emoji

```bash
../.venv/bin/python highlights.py "URL" --top 5 \
  --template banner --title "MANDY BUKA MANDY 😭" \
  --facecam 0,316,268,200 \
  --captions --caption-lang id --caption-model medium \
  -o "clips/deankt/<nama-stream>"
```

- Judul otomatis KAPITAL; emoji ikut dirender berwarna (Noto Color Emoji).
- Facecam dipotong potret ±30% lebar kanvas, nempel di bawah banner.
- Bar putih 14,7% tinggi frame; game di-cover 4:5.
- Default potong 12% bawah gameplay supaya subtitle bawaan game hilang
  (bisa diubah dengan `--hide-src-subs`).

### `hookbox` — 9:16, hook 3 detik + tag

```bash
../.venv/bin/python highlights.py "URL" --top 5 \
  --template hookbox \
  --hook $'momen **lucu** malam ini\nnpc **ternyata** cuma\nbuat konten **Instagram**' \
  --tag MotionKlip --hook-duration 3 \
  --facecam 0,316,268,200 \
  -o "clips/deankt/<nama-stream>"
```

- `**kata**` = merah; `\n` atau `|` = baris baru. Baris yang kepanjangan
  di-wrap otomatis.
- Kotak hook + tag cuma muncul di awal klip (default 3 detik), lalu hilang.
- Facecam jadi strip penuh di atas (24,4% tinggi), di-crop dari atas supaya
  kepala tidak kepotong.
- `--tag ""` menyembunyikan label merah.

Catatan:

- Template menggantikan `--layout`; `--vertical` diabaikan kalau kanvas
  template bukan 9:16.
- `--facecam x,y,w,h` di contoh cuma koordinat stream yang dites; kalau
  preset sudah benar, boleh dihapus supaya auto/preset.
- `--template hookbox` wajib punya facecam; kalau preset/deteksi gagal,
  isi `--facecam x,y,w,h`.
- Semua teks + tag dicatat di `manifest.json`.
- Menambah template baru: tambah entri di `TEMPLATES` (`templates.py`) dan
  renderer overlay-nya. Tidak perlu mengubah `highlights.py`.

## Batas yang jujur

- **Reframe = crop tengah.** Belum ada face/object tracking (BoxMOT/SAM 2 butuh
  GPU; di Radeon 680M ini terlalu lambat). Kalau subjeknya di pinggir frame,
  hasil vertikal bisa kepotong.
- **Caption pakai model `small`.** Untuk istilah game/slang yang tidak umum,
  transkrip bisa salah (mis. "push" jadi "pus"). Naikkan `--caption-model medium`
  kalau akurasi lebih penting daripada kecepatan.
- **Highlight = heuristik audio/visual**, bukan model yang paham konteks.
  Momen lucu yang sunyi tidak akan terdeteksi — itu tugas sinyal chat.
- **Mode URL memakai proxy 240p** untuk memilih kandidat: 4 dari 5 klip sama
  dengan analisis 720p penuh, satu bisa bergeser (mis. 12.448 s vs 13.340 s).
  Caption juga bisa beda 1-2 baris karena window mulai di batas fragment
  (selisih sampai 6 detik dari detik kandidat).
- Aturan cutscene tetap jalan di mode URL: klip dengan subtitle bawaan >60%
  durasi tidak diberi caption besar (terukur 0,753 pada klip 12.448 s).
- 10 menit video ≈ 11 detik analisis+export (tanpa caption) di Ryzen 5 6600H.

## Struktur output per channel

Klip disimpan per channel. Satu stream = satu folder (slug judul live), varian
run masuk subfolder:

```
clips/
└── <channel>/
    └── <slug-judul-stream>/
        ├── buka-live.html
        └── main/
            ├── <prefix>_01.mp4
            ├── <prefix>_02.mp4
            ├── captions/*.ass
            ├── captions/*.srt
            └── manifest.json
```

```bash
# contoh: output langsung ke folder channel
../.venv/bin/python highlights.py "URL" --top 5 --vertical --captions \
  --caption-lang id --caption-model medium \
  -o "clips/<channel>/<slug-judul>/<varian>"
```

- Satu stream = satu folder (slug judul live), varian run di subfolder
  (`main`, `2`, ...), dan `buka-live.html` (opsional) membuka URL live di
  browser.
- Nama folder channel tanpa spasi, jadi path aman dipakai di shell dan bisa
  diklik langsung.
- Posisi facecam berbeda tiap channel/stream. Mulai dari deteksi otomatis
  YuNet, atau isi manual `--facecam x,y,w,h` dengan referensi 1920x1080;
  verifikasi ulang kalau layout stream berikutnya berubah.
- `--caption-pos auto` (default) menaruh caption di **perbatasan panel** untuk
  layout split, jadi gameplay tidak tertutup.
- Kalau pakai `--template`, folder `titles/` menyimpan PNG overlay (judul/hook)
  yang dipakai ulang; aman dihapus, nanti dibuat lagi.
- Font template adalah pengganti dekat (Anton/Inter, OFL), bukan font komersial
  referensi; proporsi banner/kotak sudah disamakan.

## Edit caption / re-burn

`.srt` di folder `captions/` bisa diedit dengan editor teks, lalu dibakar ulang
tanpa transkripsi:

```bash
../.venv/bin/python recaption.py clip.mp4 \
  --srt captions/clip.srt --edit \
  --style bold --animation pop
```

Tanpa `--edit`, file SRT langsung dibakar. Output default
`<klip>.recaptioned.mp4`; `--out` untuk nama lain.

Hasil transkripsi per window di-cache di `~/.cache/clip-studio/asr/` (kunci:
file sumber, rentang, model, bahasa, prompt, nsp). Menjalankan ulang pipeline
dengan klip yang sama tidak mengulang Whisper; `--no-cache` memaksa
transkripsi ulang. Kalau model `medium` menghasilkan <5 kata pada window
≥10 detik, pipeline otomatis mencoba `small` sebelum menyerah.

Guard cutscene memakai piksel band bawah. Kalau coverage >60% dan OCR
tersedia, empat frame dikonfirmasi lebih dulu supaya background terang
(kartun/gameplay) tidak membuang caption.

## Live clipping

`live_clip.py` merekam stream berjalan ke segmen TS, mendeteksi lonjakan
loudness, lalu menyimpan pre-roll + post-roll sebagai MP4:

```bash
../.venv/bin/python live_clip.py "https://...m3u8" \
  -o clips/live --max-clips 3 \
  --segment 2 --pre 6 --post 10 --cooldown 20
```

- `--threshold-db` mengatur sensitivitas terhadap baseline bergerak.
- `--realtime` berguna untuk menguji file lokal seperti live.
- `--reencode` memaksa keyframe per segmen; berguna untuk stream yang GOP-nya
  panjang, dengan biaya CPU lebih tinggi.
- Tanpa `--reencode`, segmen mengikuti keyframe stream; stream dengan keyframe
  rapat memberi batas klip lebih presisi.
- Ini POC audio-only: belum membaca chat dan belum menyusun ulang codec.
  `--max-clips 0` berarti tanpa batas; `Ctrl+C` untuk berhenti.

## Setup ulang

```bash
uv venv --python 3.12 .venv
uv pip install --python ../.venv/bin/python -r requirements.txt
# opsional: YuNet + OCR subtitle (dependensi dipin di requirements-optional.txt)
uv pip install --python ../.venv/bin/python onnxruntime
uv pip install --python ../.venv/bin/python --no-deps \
  -r requirements-optional.txt
```

Model whisper diunduh otomatis saat pertama dipakai (`small` ≈ 250 MB).
`samples/bbb.mp4` = Big Buck Bunny (Blender Foundation, CC-BY 3.0),
`samples/speech-id.mp4` + `speech-long.mp4` = TTS Indonesia buat tes caption.

## Web lokal

Dashboard Next.js + API FastAPI. Hanya untuk `127.0.0.1`—jangan expose ke
internet tanpa auth.

```bash
# terminal 1: API (dijalankan dari root repo)
uv pip install --python .venv/bin/python -r pipeline/requirements-web.txt
cd ~/projects/web/clip-studio
.venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 8765

# terminal 2: web
cd ~/projects/web/clip-studio/frontend
npm install
npm run dev
```

Buka `http://127.0.0.1:3200`. Dokumentasi API di
`http://127.0.0.1:8765/docs`. Hasil job masuk `clips/web/`.

Port 3000 dan 8000 bisa dipakai proses lain; web clip-studio memakai
**3200** dan API **8765**.

Untuk membuka dari HP di Wi-Fi yang sama, gunakan production build agar
tidak terkena blokir HMR dev:

```bash
cd ~/projects/web/clip-studio/frontend
npm run build
npm run start:lan
```

Lalu buka `http://<IP-LAN-laptop>:3200`, mis. `http://192.168.1.12:3200`.
Cek IP dengan `hostname -I`. API tetap loopback; Next mem-proxy `/api`.
Hanya untuk jaringan tepercaya karena belum ada auth.

## Test

```bash
../.venv/bin/python -m unittest discover -s tests -v
uvx ruff@0.15.22 check .
uvx ruff@0.15.22 format --check .
```

CI GitHub Actions menjalankan lint dan test yang sama pada setiap push/PR:
`.github/workflows/ci.yml`.
