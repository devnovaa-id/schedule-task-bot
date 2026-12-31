# Schedule Task

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](https://www.python.org)
[![Database](https://img.shields.io/badge/database-SQLCipher%20AES--256-0f172a.svg)](docs/SECURITY.md)

![Schedule Task](docs/assets/banner.png)

Bot Telegram pengingat kegiatan harian untuk jadwal padat. Setiap kegiatan
adalah blok waktu (`08:00-10:00 Kuliah`), bot mengingatkan sebelum blok dimulai,
mengulang sampai ditekan selesai, dan menampilkan sisa waktu kosong per hari.
Tampilan memakai kartu gambar Pillow dengan ikon Lucide dan menu tombol bawah
yang selalu terlihat.

Dibangun dengan Python 3.10+, [pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI),
[Pillow](https://python-pillow.org), [CairoSVG](https://cairosvg.org), dan
[SQLCipher](https://www.zetetic.net/sqlcipher/). Satu proses, tanpa server
database, tanpa cron.

## Daftar Isi

- [Fitur](#fitur)
- [Arsitektur Singkat](#arsitektur-singkat)
- [Cara Kerja Pengingat](#cara-kerja-pengingat)
- [Keamanan](#keamanan)
- [Struktur Proyek](#struktur-proyek)
- [Instalasi](#instalasi)
- [Konfigurasi](#konfigurasi)
- [Menjalankan](#menjalankan)
- [Perintah dan Format Input](#perintah-dan-format-input)
- [Data](#data)
- [Tes](#tes)
- [Dokumentasi Lain](#dokumentasi-lain)
- [Kontribusi](#kontribusi)
- [Lisensi](#lisensi)

## Fitur

- **Blok waktu per jam.** Kegiatan punya jam mulai dan opsional jam selesai.
- **Garis waktu harian (`/today`).** Blok aktif sekarang, blok berikutnya,
  daftar kegiatan urut jam, celah kosong di antara blok, total waktu terpakai
  dan waktu kosong.
- **Pra-alert 10 menit sebelum** kegiatan, hanya di jendela waktu yang tepat.
  Jadwal yang ditambah setelah jendela itu lewat tidak mendapat pra-alert basi.
- **Alert ulang tiap 5 menit** sampai ditekan `Selesai` atau `Lewati`.
- **Tunda 5 atau 15 menit** langsung dari pesan pengingat.
- **Jadwal berulang** per hari dalam seminggu, atau **sekali jalan** dengan
  tanggal. Jadwal baru default ke hari ini saja, dengan tombol cepat Tiap hari
  dan Senin-Jumat.
- **Deteksi bentrok** saat menambah jadwal yang tumpang tindih.
- **Kartu visual.** Kartu sambutan, garis waktu, dan pengingat digambar Pillow
  dengan ikon Lucide. Tombol jawaban memakai kata lengkap.
- **Menu bawah permanen.** Empat tombol besar selalu tersedia: Hari Ini,
  Tambah Jadwal, Semua Jadwal, Bantuan.
- **Enkripsi database.** File SQLite dienkripsi penuh dengan SQLCipher AES-256.
- **Tahan restart.** Jadwal dan status hari ini ada di database terenkripsi.

## Arsitektur Singkat

```mermaid
flowchart LR
    User([Pengguna Telegram]) <-->|long polling| TG[Telegram Bot API]

    subgraph Bot["schedule_task (satu proses Python)"]
        direction TB
        H[handlers.py<br/>perintah dan tombol]
        S[scheduler.py<br/>loop tiap 5 detik]
        E[engine.py<br/>aturan murni]
        V[views.py + keyboards.py]
        C[cards.py + icons.py<br/>kartu PNG]
        DB[(SQLCipher<br/>schedules.db)]
    end

    TG <--> H
    TG <--> S
    H --> E
    H --> DB
    H --> V
    V --> C
    S --> E
    S --> DB
    S --> C
    E -. aturan yang sama .-> H
```

Penjelasan lengkap ada di [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Cara Kerja Pengingat

Contoh untuk blok `08:00-10:00 Kuliah` dengan pra-alert 10 menit:

| Waktu | Kejadian |
|-------|----------|
| 07:50 | Pra-alert "10 menit lagi", hanya dikirim di jendela 07:50–07:51 |
| 08:00 | Alert utama, tombol Selesai, Lewati, Tunda 5 menit, Tunda 15 menit |
| 08:05 | Alert ulang kalau belum dijawab |
| 08:10, 08:15, ... | Terus berulang tiap 5 menit sampai dijawab |
| setelah ditunda | Alert berikutnya muncul saat waktu tunda habis |

Jadwal yang ditambahkan setelah jamnya lewat tidak berbunyi di hari itu.
Jadwal yang ditambahkan saat jendela pra-alert sudah lewat, misalnya pukul
11:04 untuk kegiatan 11:05, tidak mendapat pra-alert. Alert utama muncul pukul
11:05. Loop scheduler berjalan tiap 5 detik, jadi selisih kirim paling banyak
sekitar 5 detik.

## Keamanan

- Database dienkripsi at-rest dengan **SQLCipher AES-256** memakai `DB_KEY`
  dari `.env`. Kunci baru dibuat dengan `python -m schedule_task.security`.
- Kunci diturunkan dengan PBKDF2-HMAC-SHA512 200.000 iterasi, lalu SQLCipher
  memakai raw key 256-bit sehingga koneksi berulang tetap cepat.
- File database dan `.env` diset permission `0600`.
- Database plaintext lama otomatis dienkripsi saat start pertama kali.
- Rotasi kunci tersedia lewat `python -m schedule_task.rekey`.
- Transport ke Telegram memakai HTTPS resmi Bot API. Token tidak pernah
  dicetak ke log.

Detail ancaman, batasan, dan prosedur rotasi ada di
[docs/SECURITY.md](docs/SECURITY.md).

## Struktur Proyek

```text
schedule-task-bot/
├── schedule_task/
│   ├── __init__.py       versi paket
│   ├── __main__.py       entry point: python -m schedule_task
│   ├── config.py         pemuatan .env dan Settings
│   ├── security.py       generator dan validasi DB_KEY
│   ├── rekey.py          rotasi kunci database
│   ├── models.py         dataclass Task, Progress, TaskDraft
│   ├── engine.py         aturan jadwal murni tanpa I/O dan Telegram
│   ├── db.py             SQLCipher: skema, query, migrasi, rekey
│   ├── icons.py          render ikon SVG Lucide dengan cache
│   ├── cards.py          render kartu PNG dengan Pillow
│   ├── keyboards.py      semua keyboard dan format callback_data
│   ├── views.py          caption, pesan, format HTML
│   ├── handlers.py       handler perintah dan callback Telegram
│   ├── scheduler.py      loop pengingat tiap 5 detik
│   └── assets/icons/     SVG Lucide dan lisensi ISC
├── tests/
│   └── test_engine.py    tes engine, kartu, keamanan, alur bot, scheduler
├── docs/
│   ├── ARCHITECTURE.md   diagram dan detail modul
│   ├── SECURITY.md       model ancaman dan enkripsi
│   └── assets/banner.png
├── ecosystem.config.cjs  konfigurasi PM2
├── run.py                launcher untuk PM2
├── .env.example
├── CONTRIBUTING.md
├── LICENSE
├── README.md
└── requirements.txt
```

## Instalasi

Prasyarat: Python 3.10 atau lebih baru dan pustaka sistem Cairo
(`libcairo2` di Debian/Ubuntu) untuk CairoSVG.

```bash
git clone https://github.com/devnovaa-id/schedule-task-bot.git
cd schedule-task-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Konfigurasi

Salin contoh konfigurasi lalu isi token dari
[@BotFather](https://t.me/BotFather) dan kunci database:

```bash
cp .env.example .env
python -m schedule_task.security   # cetak DB_KEY acak
chmod 600 .env
```

| Variabel | Wajib | Default | Keterangan |
|----------|-------|---------|------------|
| `BOT_TOKEN` | ya | - | Token bot Telegram |
| `DB_KEY` | ya | - | Kunci enkripsi database, minimal 32 karakter |
| `DB_PATH` | tidak | `./schedules.db` | Lokasi file SQLCipher |

`.env` sudah masuk `.gitignore`. Jangan pernah commit token atau `DB_KEY`.

## Menjalankan

Foreground:

```bash
venv/bin/python -m schedule_task
```

Latar belakang dengan log:

```bash
nohup venv/bin/python -m schedule_task >> bot.log 2>&1 &
```

Dengan PM2 (`ecosystem.config.cjs` sudah disediakan, interpreter memakai
`venv/bin/python` di folder proyek):

```bash
npm install -g pm2        # sekali saja, kalau pm2 belum ada
pm2 start ecosystem.config.cjs
pm2 logs schedule-task    # lihat log
pm2 restart schedule-task # setelah mengubah kode atau .env
pm2 stop schedule-task
pm2 save                  # simpan daftar proses
```

PM2 membaca `.env` lewat kode aplikasi, bukan dari konfigurasi PM2, jadi
token dan `DB_KEY` tetap di `.env` dengan mode `0600`. Restart otomatis aktif
(`autorestart: true`, jeda 5 detik) dan log memakai timestamp.

## Perintah dan Format Input

| Perintah | Fungsi |
|----------|--------|
| `/start` atau `/menu` | Buka kartu sambutan dan menu bawah |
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

Tombol di bawah kartu `/today` bisa menandai selesai atau melewati blok.
Tombol Segarkan menggambar ulang kartu dengan waktu terbaru.

## Data

Dua tabel di database terenkripsi:

- `tasks`: satu baris per jadwal (`title`, `time`, `end_time`, `days` bitmask
  Senin sampai Minggu, `date` untuk sekali jalan, `pre_min`, `active`).
- `progress`: status per tugas per tanggal (`pre_sent`, `status` berisi
  `done`/`skipped`/`expired`, `snooze_until`, `last_alert`).

Diagram relasi dan detail kolom ada di
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tes

```bash
venv/bin/python -m unittest discover -s tests -v
```

Tes tidak membutuhkan token Telegram atau jaringan. Bot diganti objek palsu,
sehingga alur wizard, tombol, scheduler, render kartu PNG, enkripsi database,
migrasi plaintext, dan rotasi kunci diuji offline.

## Dokumentasi Lain

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): diagram arsitektur, alur data,
  kontrak callback, model data, panduan menambah fitur.
- [docs/SECURITY.md](docs/SECURITY.md): enkripsi, model ancaman, rotasi kunci,
  dan prosedur insiden.
- [CONTRIBUTING.md](CONTRIBUTING.md): alur kontribusi, gaya kode, dan tes.

## Kontribusi

Semua jenis kontribusi diterima: laporan bug, usulan fitur, perbaikan
dokumentasi, terjemahan, sampai pull request kode. Baca
[CONTRIBUTING.md](CONTRIBUTING.md).

## Lisensi

[MIT](LICENSE) © 2026 devnovaa-id. Bebas dipakai, diubah, dan dijual kembali
dengan mencantumkan lisensi yang sama.

Ikon kartu berasal dari [Lucide](https://lucide.dev) dengan lisensi ISC.
Salinan lisensi ada di `schedule_task/assets/icons/LICENSE`.
