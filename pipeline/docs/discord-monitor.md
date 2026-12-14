# Pantauan Discord MotionKlip

Otomatis tiap 5 menit (cron `*/5 * * * *`, Asia/Jakarta) lewat automation
`Pantau MotionKlip 5m`.

Update time-sensitive (mis. "DeanKT live 10 menit lagi") butuh jeda <5 menit,
jadi interval 5 menit dipakai supaya masih sempat standby. Pesan yang sudah
masuk sebelum baseline pertama tidak dilaporkan.

## Yang dipantau

- **Pengumuman & aturan** — semua channel `announcement`, `bahan-dan-rules`,
  `bahan-clip`, dan `status-claim` (pesan baru, termasuk embed).
- **Aset baru** — `watermark`, `sound-effect-motion`, `backsound-motion`,
  `meme-for-clip-motion`: hanya pesan dengan lampiran/link/embed/bot, bukan
  obrolan biasa.
- **Claim** — channel `claim-reward-*`: hanya pesan bot atau yang mention akun
  kita, supaya submission user lain tidak jadi spam.
- **Campaign baru** — channel campaign yang baru dibuat (diff daftar channel).
- **Sisa budget** — nama voice channel `💸┃Budget : N%` berubah.

Ringkasan dikirim ke sesi hanya kalau ada perubahan; kalau tidak ada apa-apa,
tidak ada notifikasi.

## Cara kerjanya

1. Automation memakai tab Chrome `motionklip-monitor` (keepOpen).
2. Di tab Discord, script pemantau disimpan di `localStorage`:
   - `mk_monitor_v2_script` — kode pemantau
   - `mk_monitor_v2` — state (`lastId`, daftar channel, label budget)
3. Script memanggil API Discord dari dalam sesi web yang sudah login
   (read-only: `GET /guilds/{id}/channels`, `GET /guilds/{id}/messages/search`).
   Satu kali jalan ±1–20 detik, ±1–20 request, jauh di bawah rate limit.
4. Hasil berupa digest teks; automation mengirimnya ke sesi ini.
5. Agent menjalankan `scripts/discord-notify.sh` dengan digest itu: menulis
   `docs/discord-feed.log` dan memunculkan notifikasi desktop (`notify-send`).

## Notifikasi & log

- Notifikasi desktop: judul **"Motion Klip — notif baru"**, isi 3 baris pertama
  digest (maks 160 karakter/baris).
- Push ke HP: **ntfy.sh**, topik disimpan di `scripts/.ntfy-topic` (mode 600).
  Topik = password: siapa pun yang tahu bisa membaca isinya, jadi jangan
  dibagikan dan ganti kalau bocor (hapus file, jalankan ulang script).
- Riwayat lengkap: `docs/discord-feed.log` (append, ada timestamp per blok).
- Jalur ini butuh OpenCode server + Chrome hidup; `notify-send` memakai
  `DBUS_SESSION_BUS_ADDRESS` sesi user (`unix:path=/run/user/1000/bus`).
- Tes manual:

  ```bash
  printf '%s\n' 'Tes notif' | ./scripts/discord-notify.sh
  ```


Karena memakai sesi login, ini otomatisasi akun user (bukan bot resmi).
Volumenya kecil dan read-only, tapi tetap ada risiko penilaian otomatis dari
Discord. Kalau mau nol risiko, matikan automation dan cek manual.

## Cek manual "notif motionclip"

Konvensi: kalau user bilang **"cek notif motionclip"**, laporkan notif
**1 jam terakhir**, bukan delta sejak cek terakhir.

- Jendela 60 menit: tab `motionklip-monitor` →
  `eval(localStorage.getItem('mk_window_script'))`.
- Hasilnya berbentuk digest dengan jam WIB, dikelompokkan Pengumuman / Aset /
  Claim. Tidak menyentuh `lastId` milik automation.
- Untuk rentang lain, ubah konstanta `WINDOW_MIN` di script tersebut.

## Perintah

Automation:

```
tools.automation.list()      # lihat status & nextDueAt
tools.automation.pause(id)   # hentikan sementara
tools.automation.resume(id)
tools.automation.delete(id)
```

## Kalau macet

- Pesan peringatan muncul setelah gagal 6× berturut-turut (Chrome tutup,
  browse putus, atau sesi Discord logout).
- `script_missing` = `localStorage` Discord terhapus. Minta agent memasang
  ulang script pemantau (baseline akan diambil lagi).
- Channel baru dengan pola nama di luar filter tidak ikut terpantau; tambahkan
  polanya di script kalau perlu.
