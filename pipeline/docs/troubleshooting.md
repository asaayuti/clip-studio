# Troubleshooting clip-studio

Catatan masalah nyata saat render VOD Windah GTA VI #13 (28 Nov 2026) dan
solusinya. Urut sesuai kemunculan.

| Gejala | Penyebab | Solusi |
|---|---|---|
| Caption menutupi wajah | `--caption-pos top` dihitung dari kanvas penuh | `--caption-pos seam` |
| Wajah terpotong di panel facecam | Kotak crop lebih sempit dari kamera asli | Ukur ulang `--facecam` dari frame 1080p |
| Watermark band menutupi layar | Band selebar frame di 74–83% tinggi | Logo kecil pojok kanan atas |
| `Sign in to confirm you're not a bot` | yt-dlp tanpa cookie + JS runtime | Cookie Chrome + `--js-runtimes node` |
| `No video formats found!` | JS challenge (n) gagal, YouTube SABR | `yt-dlp-ejs` + Node, upgrade yt-dlp |
| `Requested format is not available` | Format proxy `229` dihapus YouTube | Fallback proxy `133` di `fetch.py` |
| Folder output bentrok | Nama stream sudah ada dan berisi file | Suffix `-2`, `-3`, ... |

## 1. Caption menutupi wajah

**Gejala.** Di layout split, caption muncul di panel facecam (menutupi dahi
atau mata), bukan di area gameplay.

**Penyebab.** `--caption-pos top` menghitung margin dari atas kanvas penuh
(1080x1920), sehingga jatuh di panel facecam. Margin ASS-nya terlihat sebagai
`Alignment 8` + `MarginV` kecil.

**Solusi.** Pakai posisi seam:

```bash
--caption-pos seam
```

`seam` menaruh caption tepat di batas facecam–gameplay (MarginV mengikuti
tinggi panel). `auto` juga memilih seam untuk split. Untuk layout single,
`top`/`bottom` aman.

**Verifikasi.** Ambil frame 1–2 detik dan pastikan teks caption tidak
menutupi wajah.

## 2. Facecam memotong wajah

**Gejala.** Pipi terpotong saat Windah bergerak ke kiri, atau atas kepala
hilang di beberapa adegan. Contoh: preset GTA VI #12 `1637,590,283,270`.

**Penyebab.** Kotak crop lebih sempit dari kotak kamera asli. Kamera #13
berada di sekitar `1548,550,372,310` (kanan bawah, menempel tepi kanan).

**Cara mengukur.**

1. Ambil frame 1080p saat layar gelap/loading (kamera paling mudah dilihat):

   ```bash
   ../.venv/bin/python fetch.py "$URL" --start 15000 --duration 2 \
     --video-format 299 -o /tmp/opencode/cam
   ffmpeg -y -v error -ss 0.5 -i /tmp/opencode/cam/win_00.mp4 \
     -frames:v 1 /tmp/opencode/cam.jpg
   ```

2. Deteksi area terang di kanan bawah, atau crop manual lalu lihat dengan
   tool `read`:

   ```bash
   ../.venv/bin/python - <<'PY'
   from PIL import Image
   import numpy as np
   im = np.asarray(Image.open('/tmp/opencode/cam.jpg').convert('L')).astype(int)
   h, w = im.shape
   q = im[:, int(w * 0.7):]
   ys, xs = np.where(q > 14)
   print('bbox', xs.min() + int(w * 0.7), xs.max(), ys.min(), ys.max())
   PY
   ```

**Solusi.** Perlebar crop sampai seluruh kamera masuk:

```bash
--facecam 1548,550,372,310
```

Panel split memakai `fit` (bukan cover-crop), jadi crop yang lebih lebar tidak
merusak aspek; wajah hanya tampil sedikit lebih kecil dengan latar blur.
Preset ini dipakai `style=logo-corner`.

**Catatan.** Kotak kamera bisa berubah antar stream. Probe tetap wajib dan
sesuaikan `--facecam` kalau layout berbeda.

## 3. Watermark menutupi layar

**Gejala.** Band `motionklip-watermark-new.png` menutupi 74–83% tinggi layar
selebar frame, sehingga gameplay tertutup.

**Data aset.**

| File | Ukuran kanvas | Area terlihat |
|---|---|---|
| `motionklip-watermark-new.png` | 1080x1920 | band y1418–1593 (7,1%) |
| `motionklip-watermark.png` | 1080x1920 | logo tengah bawah 390x158 |
| `motionklip-watermark-logo.png` | 399x168 | logo kecil |

**Opsi.**

1. Band baru, opacity 50%:

   ```bash
   --watermark "assets/motionklip-watermark-new.png" --watermark-opacity 0.5
   ```

2. Logo kecil pojok kanan atas facecam (dipakai `style=logo-corner`):

   ```bash
   --watermark "assets/motionklip-watermark-logo.png" \
   --watermark-pos tr --watermark-width 18 --watermark-margin 3
   ```

Aturan campaign tetap berlaku: watermark wajib muncul di semua klip. Jangan
menghapusnya; pilih varian yang paling tidak menutupi gameplay.

## 4. YouTube memblokir yt-dlp

**Gejala.**

- `ERROR: [youtube] ... Sign in to confirm you're not a bot`
- `ERROR: [youtube] ... No video formats found!`
- Debug: `n challenge solving failed`, `JS runtimes: none`, `SABR-only`

**Penyebab.** YouTube mewajibkan cookie + JS challenge untuk banyak video.
Tanpa cookie, yt-dlp kena bot check. Tanpa runtime JS, challenge `n` gagal dan
format hanya tersedia lewat SABR (tanpa URL).

**Perbaikan.**

1. Upgrade yt-dlp sekaligus solver JS dan pembaca cookie Chrome:

   ```bash
   uv tool install yt-dlp --with yt-dlp-ejs --with secretstorage --force
   ```

2. Simpan default di `~/.config/yt-dlp/config`:

   ```text
   --cookies-from-browser
   chrome
   --js-runtimes
   node
   ```

3. Pastikan Node terlihat:

   ```bash
   node -v
   ```

   Kalau Node dari nvm, path-nya ada di `~/.nvm/versions/node/<versi>/bin`.

4. Tes:

   ```bash
   yt-dlp -j -f 299 "https://www.youtube.com/watch?v=<id>" | head -c 200
   ```

**Catatan.** `--cookies-from-browser chrome` butuh `secretstorage`. Tanpa
modul itu muncul error `secretstorage not available`. `uv tool upgrade`
menghapus paket tambahan, jadi install ulang dengan `--with`.

## 5. Format proxy 229 hilang

**Gejala.** Pipeline berhenti setelah baris `audio cache`:

```text
yt-dlp gagal membaca metadata: ERROR: [youtube] ... Requested format is not available
```

**Penyebab.** `DEFAULT_PROXY_FORMAT = "229"` (HLS 240p) tidak lagi disediakan
YouTube untuk sesi ber-cookie.

**Solusi.** `fetch.py` sekarang mencoba format lain saat `229` gagal:

```python
try:
    self._proxy = _ytdlp_json(self.url, self.proxy_format)
except SystemExit:
    # 133 = 426x240 DASH, ukuran frame sama
    self._proxy = _ytdlp_json(self.url, "133/242/160")
```

Cache proxy tetap dicari dengan nama `<id>-426x240.mp4`, jadi unduhan lama
tetap dipakai.

## 6. Folder output bentrok

Jangan menimpa folder yang sudah berisi file. Pakai suffix baru
(`-2`, `-3`, ...) atau tanya user. Jangan menghapus output lama tanpa izin;
folder percobaan boleh dihapus setelah hasil final diverifikasi.

## 7. Caption naik-turun / pindah baris

Gejala: caption di seam terlihat bergeser ke bawah, mengecil, atau pindah
baris di tengah klip.

Penyebab:

- Auto-shrink per chunk: baris >12 karakter memakai font 85% dan kata >12
  karakter 75%, sehingga tinggi teks berubah-ubah.
- Event ASS overlap: timestamp kata dari Whisper bisa melewati batas cue,
  jadi event chunk berikutnya mulai di waktu yang sama. Libass menggeser
  event yang bertumpuk.
- Fade/pop dipasang di setiap event kata, sehingga teks berkedip di setiap
  pergantian kata.

Perbaikan yang sudah ada di `caption.py`:

- Satu ukuran font global per klip (skala terkecil dari semua chunk).
- Start/end event di-clamp ke `chunk_start`, `chunk_end`, dan `prev_end`,
  jadi tidak ada Dialogue yang overlap.
- Fade/pop hanya di kata pertama dan terakhir chunk; kata di tengah tidak
  punya tag animasi.
- Test regresi: `test_font_size_is_global_per_clip`,
  `test_no_overlapping_dialogue_events`, dan
  `test_fade_only_at_chunk_boundaries`.

Cek manual:

```bash
../.venv/bin/python - <<'PY'
import re
from pathlib import Path
p = Path("captions/clip.ass")
def t(s):
    h, m, rest = s.split(":"); sec, cs = rest.split(".")
    return int(h)*3600 + int(m)*60 + int(sec) + int(cs)/100
ev = []
for line in p.read_text().splitlines():
    m = re.match(r"Dialogue: 0,([\d:.]+),([\d:.]+),", line)
    if m:
        ev.append((t(m.group(1)), t(m.group(2))))
overlap = sum(1 for i,(a,b) in enumerate(ev) for c,d in ev[i+1:] if a < d and c < b)
print("events", len(ev), "overlap", overlap)
PY
```

Kalau `overlap` bukan 0, render ulang klip dengan `caption.py` terbaru.

## Verifikasi hasil

```bash
OUT="clips/<channel>/<slug>/<varian>"
for f in "$OUT"/*.mp4; do
  ffprobe -v error -show_entries stream=codec_type,width,height \
    -show_entries format=duration -of csv=p=0 "$f"
done
ls "$OUT"/captions/*.ass | wc -l
ls "$OUT"/*.caption.txt | wc -l
```

Yang harus lolos:

- Semua klip 1080x1920, punya video + audio.
- Durasi = durasi konten + 4 detik outro.
- Caption tidak menutupi wajah, watermark terlihat tanpa menutupi gameplay.
- Frame terakhir adalah outro GTA VI (kalau mode `gta6`).
- `manifest.json` mencatat watermark, outro, caption, dan hashtag yang benar.

## Referensi

- Preset render: `.opencode/commands/clip.md` (`style=logo-corner`,
  `style=dark-glass`).
- Ringkasan aturan channel: `AGENTS.md`.
- Monitor Discord: `docs/discord-monitor.md`.
