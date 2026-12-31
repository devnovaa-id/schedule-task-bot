# Schedule Task

Bot Telegram pengingat kegiatan harian untuk jadwal padat. Setiap kegiatan
adalah blok waktu (`08:00-10:00 Kuliah`), bot mengingatkan sebelum blok dimulai,
mengulang sampai ditekan selesai, dan menampilkan sisa waktu kosong per hari.
Tampilan memakai kartu gambar yang digambar dengan Pillow dan menu tombol
bawah yang selalu terlihat.

Dibangun dengan Python 3.10+, [pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI),
[Pillow](https://python-pillow.org), dan [CairoSVG](https://cairosvg.org) untuk
merender ikon [Lucide](https://lucide.dev) di kartu. Data disimpan di SQLite.
Tanpa server database, tanpa cron, satu proses saja.

## Fitur

- **Blok waktu per jam.** Kegiatan punya jam mulai dan opsional jam selesai.
- **Garis waktu harian (`/today`).** Blok aktif sekarang, blok berikutnya,
  daftar kegiatan urut jam, celah kosong di antara blok, total waktu terpakai
  dan waktu kosong.
- **Pra-alert 10 menit sebelum** kegiatan, tepat di jendela 10 menit dan bisa
  dimatikan per jadwal. Jadwal yang ditambah setelah jendela itu lewat tidak
  mendapat pra-alert basi, hanya alert utama di jam mulai.
- **Alert ulang tiap 5 menit** sampai ditekan `Selesai` atau `Lewati`.
- **Tunda 5 atau 15 menit** langsung dari pesan pengingat.
- **Jadwal berulang** per hari dalam seminggu, atau **sekali jalan** dengan tanggal.
- **Deteksi bentrok** saat menambah jadwal yang tumpang tindih.
- **Kelola jadwal** lewat tombol: jeda, aktifkan lagi, hapus.
- **Kartu visual (Pillow).** Kartu sambutan, garis waktu harian, dan pengingat
digambar sebagai PNG dengan ikon Lucide, bukan tumpukan teks dan emoji.
- **Menu bawah permanen.** Empat tombol besar selalu ada: Hari Ini, Tambah
Jadwal, Semua Jadwal, Bantuan.
- **Kontrol satu ketuk.** Tombol jawaban memakai kata lengkap: Selesai, Lewati,
Tunda 5 menit, Tunda 15 menit. Wizard punya tombol cepat Tiap hari dan
Senin-Jumat.
- **Tahan restart.** Jadwal dan status hari ini ada di SQLite, bukan di memori.

## Cara Kerja Pengingat

Contoh untuk blok `08:00-10:00 Kuliah` dengan pra-alert 10 menit:

| Waktu | Kejadian |
|-------|----------|
| 07:50 | 🔔 Pra-alert "10 menit lagi", hanya dikirim di jendela 07:50–07:51 |
| 08:00 | ⏰ Alert utama, tombol ✅ Selesai, ⏭️ Lewati, ⏰ 5 menit, ⏰ 15 menit |
| 08:05 | 🔁 Alert ulang kalau belum dijawab |
| 08:10, 08:15, ... | 🔁 Terus berulang tiap 5 menit sampai dijawab |
| setelah ditunda | Alert berikutnya muncul saat waktu tunda habis |

Jadwal yang ditambahkan setelah jamnya lewat tidak akan berbunyi di hari itu.
Jadwal yang ditambahkan saat jendela pra-alert sudah lewat, misalnya pukul
11:04 untuk kegiatan 11:05, tidak mendapat pra-alert. Bot langsung memberi
alert utama pukul 11:05. Loop scheduler berjalan tiap 5 detik, jadi selisih
kirim paling banyak sekitar 5 detik.

## Struktur Proyek

```
schedule-task-bot/
├── schedule_task/
│   ├── __init__.py       versi paket
│   ├── __main__.py       entry point: python -m schedule_task
│   ├── config.py         pemuatan .env dan Settings
│   ├── models.py         dataclass Task, Progress, TaskDraft, konstanta
│   ├── engine.py         aturan jadwal murni tanpa I/O dan tanpa Telegram
│   ├── db.py             lapisan SQLite (Database)
│   ├── cards.py          render kartu PNG dengan Pillow dan ikon Lucide
│   ├── icons.py          loader ikon SVG Lucide dengan cache
│   ├── assets/icons/     file SVG Lucide dan lisensi ISC
│   ├── keyboards.py      semua keyboard dan format callback_data
│   ├── views.py          teks caption, pesan, dan format HTML
│   ├── handlers.py       handler perintah dan callback Telegram
│   └── scheduler.py      loop pengingat tiap 5 detik
├── tests/
│   └── test_engine.py    unit test engine, view, alur bot, dan scheduler
├── docs/
│   └── ARCHITECTURE.md   detail arsitektur dan panduan menambah fitur
├── .github/workflows/
│   └── ci.yml            jalankan tes di setiap push dan pull request
├── .env.example
├── CONTRIBUTING.md
├── LICENSE
├── README.md
└── requirements.txt
```

Pemisahan lapisan:

- `models.py` hanya bentuk data.
- `engine.py` hanya aturan dan perhitungan. Mudah dites dengan jam palsu.
- `db.py` hanya baca tulis SQLite.
- `icons.py` merender SVG Lucide menjadi gambar RGBA dan menyimpannya di cache.
- `cards.py` hanya menggambar kartu PNG dari model, tanpa I/O.
- `views.py` dan `keyboards.py` hanya tampilan.
- `handlers.py` merangkai Telegram ke `db` dan `engine`.
- `scheduler.py` mengirim pengingat tanpa peduli bagaimana jadwal dibuat.

Detail lengkap ada di [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Instalasi

Prasyarat: Python 3.10 atau lebih baru.

```bash
git clone https://github.com/devnovaa-id/schedule-task-bot.git
cd schedule-task-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Konfigurasi

Salin contoh konfigurasi lalu isi token dari [@BotFather](https://t.me/BotFather):

```bash
cp .env.example .env
```

| Variabel | Wajib | Default | Keterangan |
|----------|-------|---------|------------|
| `BOT_TOKEN` | ya | - | Token bot Telegram |
| `DB_PATH` | tidak | `./schedules.db` | Lokasi file SQLite |

`.env` sudah masuk `.gitignore`. Jangan pernah commit token.

## Menjalankan

Foreground:

```bash
venv/bin/python -m schedule_task
```

Latar belakang dengan log:

```bash
nohup venv/bin/python -m schedule_task >> bot.log 2>&1 &
```

Contoh unit systemd (`/etc/systemd/system/schedule-task.service`):

```ini
[Unit]
Description=Schedule Task Telegram Bot
After=network-online.target

[Service]
WorkingDirectory=/opt/schedule-task-bot
EnvironmentFile=/opt/schedule-task-bot/.env
ExecStart=/opt/schedule-task-bot/venv/bin/python -m schedule_task
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

## Perintah

| Perintah | Fungsi |
|----------|--------|
| `/start` atau `/menu` | Buka menu tombol |
| `/today` | Garis waktu hari ini, blok aktif, berikutnya, sisa waktu |
| `/add` | Tambah jadwal lewat wizard tombol, default hari ini |
| `/add 07:00 Ngaji` | Tambah cepat, aktif di hari ini saja, pra-alert 10 menit |
| `/add 08:00-10:00 Kuliah` | Tambah cepat dengan blok waktu |
| `/add 2026-12-31 09:00-11:00 UTS` | Tambah cepat sekali jalan |
| `/list` | Semua jadwal, tombol jeda dan hapus |
| `/batal` | Batalkan input yang sedang berjalan |
| `/help` | Bantuan singkat |

Format jam menerima `H:MM` atau `HH:MM`, pemisah blok `-`. Judul kegiatan
maksimal 80 karakter. Jadwal berulang baru otomatis aktif di hari saat
ditambahkan. Di layar konfirmasi tersedia tombol cepat Tiap hari dan
Senin–Jumat, atau ketuk nama hari untuk memilih hari lain.

Menu `/today` menampilkan kartu garis waktu berisi tombol ✅ dan ⏭️ untuk
setiap kegiatan yang belum selesai, jadi status bisa diubah tanpa menunggu
pengingat muncul. Tombol 🔄 Segarkan menggambar ulang kartu dengan waktu
terbaru.

## Data

Dua tabel di SQLite:

- `tasks`: satu baris per jadwal (`title`, `time`, `end_time`, `days` bitmask
  Senin sampai Minggu, `date` untuk sekali jalan, `pre_min`, `active`).
- `progress`: status per tugas per tanggal (`pre_sent`, `status` berisi
  `done`/`skipped`/`expired`, `snooze_until`, `last_alert`). Baris progress
  membuat status otomatis bersih di hari berikutnya.

Skema lengkap dan detail kolom ada di `schedule_task/db.py` dan
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tes

```bash
venv/bin/python -m unittest discover -s tests -v
```

Tes tidak membutuhkan token Telegram. Bot Telegram diganti objek palsu, jadi
alur wizard, tombol, scheduler, pengiriman ulang, dan render kartu PNG bisa
diuji offline.

## Kontribusi

Semua jenis kontribusi diterima: laporan bug, usulan fitur, perbaikan
dokumentasi, terjemahan, sampai pull request kode. Baca
[CONTRIBUTING.md](CONTRIBUTING.md).

## Lisensi

[MIT](LICENSE) © 2026 devnovaa-id. Bebas dipakai, diubah, dan dijual kembali
dengan mencantumkan lisensi yang sama.

Ikon kartu berasal dari [Lucide](https://lucide.dev) dengan lisensi ISC.
Salinan lisensi ada di `schedule_task/assets/icons/LICENSE`.
