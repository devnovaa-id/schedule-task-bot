# Arsitektur

Dokumen ini menjelaskan alur data, kontrak antar modul, dan langkah aman untuk
menambah fitur.

## Diagram Modul

```
                 ┌──────────────────────────────┐
   Telegram ───▶ │  handlers.py                 │
   update        │  perintah, wizard, callback  │
                 └───────┬──────────────┬───────┘
                         │              │
                         ▼              ▼
                 ┌──────────────┐  ┌──────────────┐
                 │  engine.py   │  │  views.py    │
                 │  aturan murni│  │  caption HTML│
                 └──────▲───────┘  │  keyboards.py│
                        │          │  tombol      │
                        │          │  cards.py    │
                        │          │  kartu PNG   │
                        │          └──────┬───────┘
                        │                 │
                 ┌──────┴───────┐         │
   thread ──────▶│ scheduler.py │─────────┘
   ticker        │  check_once  │
                 └──────┬───────┘
                        │
                        ▼
                 ┌──────────────┐  ┌──────────────┐
                 │  db.py       │◀─▶ models.py    │
                 │  SQLite      │  │ Task        │
                 └──────────────┘  │ Progress    │
                                   │ TaskDraft   │
                                   └──────────────┘
```

Aturan ketergantungan:

- `models.py` tidak mengimpor modul lain.
- `engine.py` hanya menerima model dan mengembalikan nilai. Tidak menyentuh
  database, Telegram, atau waktu sistem (waktu selalu dikirim sebagai argumen).
- `db.py` hanya berbicara dengan SQLite. Tidak tahu Telegram, tidak tahu aturan
  pengingat.
- `cards.py` hanya menggambar PNG dari model. Tanpa database dan tanpa
  Telegram.
- `views.py` dan `keyboards.py` tidak mengimpor `handlers` atau `scheduler`.
- `handlers.py` dan `scheduler.py` adalah komposisi. Keduanya memakai `db`,
  `engine`, `views`, dan `keyboards`.

## Alur Tambah Jadwal

1. `/add 08:00-10:00 Kuliah` atau teks wizard masuk ke `engine.parse_task_input`.
2. Hasilnya `TaskDraft` disimpan sementara di `Handlers.pending[chat_id]`.
3. `engine.parse_task_input` mengisi hari default dengan hari ini saja
   (`1 << today.weekday()`). `engine.find_overlaps` membandingkan draft dengan
   jadwal aktif milik chat, bentrok ditampilkan di kartu konfirmasi.
4. Tombol hari dan pra-alert mengubah draft lalu mengedit pesan yang sama.
   Tombol Tiap hari dan Senin-Jumat mengubah mask hari lewat callback
   `wpreset`.
5. Tombol Simpan memanggil `db.add_task`. Jika jadwal berlaku hari ini dan
   jamnya sudah lewat, `db.update_progress` menandai `expired` untuk hari ini
   supaya tidak ada alert basi.
6. Scheduler tidak perlu diberi tahu. Tick berikutnya membaca ulang database.

Menu bawah permanen (`ReplyKeyboardMarkup`) memanggil aksi yang sama dengan
perintah: Hari Ini, Tambah Jadwal, Semua Jadwal, Bantuan. Handler memeriksa
label menu sebelum memproses teks wizard.

Jika proses mati di tengah wizard, draf hilang dan pengguna tinggal mengulang
`/add`. Tidak ada data penting yang hilang.

## Alur Pengingat

`Scheduler.check_once(at)` jalan tiap 5 detik di thread daemon:

1. Ambil semua task aktif (`db.active_tasks`).
2. Untuk tiap task, ambil `Progress` hari ini.
3. `engine.plan_alert(task, progress, at)` mengembalikan:
   - `"pre"` saat `pre_time <= at < min(due, pre_time + 60 detik)` dan
     pra-alert belum dikirim. Jendela 60 detik mencegah pra-alert dikirim
     terlambat saat jadwal baru ditambahkan mendekati jam mulai,
   - `"alert"` saat `at >= next_alert_time`,
   - `None` selain itu.
4. `next_alert_time` adalah nilai terbesar dari jam mulai, `last_alert + 5
   menit`, dan `snooze_until`. Satu rumus menangani alert berulang dan tunda.
5. Setelah Telegram menerima pesan, progress diperbarui (`pre_sent=True` atau
   `last_alert=at`). Jika pengiriman gagal, progress tidak diubah sehingga tick
   berikutnya mencoba lagi.

Semua state pengiriman ada di database. Restart atau deploy di tengah hari tidak
mengirim ulang alert yang sudah terkirim dan tidak menghilangkan alert yang
belum.

## Status Progress

| Status | Arti | Ditulis oleh |
|--------|------|--------------|
| `NULL` | Belum selesai, alert masih jalan | default |
| `done` | Ditekan ✅ Selesai | callback `ack` |
| `skipped` | Ditekan ⏭️ Lewati | callback `skip` |
| `expired` | Ditambah setelah jamnya lewat | handler saat simpan |

Status apa pun selain `NULL` menghentikan pengingat untuk tanggal tersebut.
Baris progress di-key `(task_id, date)`, jadi tanggal baru otomatis mulai dari
kolom kosong.

## Kontrak callback_data

Semua format data tombol dibuat di `keyboards.py` dan diurai di `handlers.py`.
Telegram membatasi 64 byte per `callback_data`.

| Data | Pemicu | Efek |
|------|--------|------|
| `m:today` | Menu 📅 | Render ulang `/today` |
| `m:add` | Menu ➕ | Masuk mode input judul dan jam |
| `m:list` | Menu 📋 | Render ulang `/list` |
| `m:help` | Menu ❓ | Tampilkan bantuan |
| `wd:<0..6>` | Wizard hari | Toggle bit hari |
| `wp` | Wizard pra-alert | Toggle pra-alert 10 menit dan mati |
| `ws` | Wizard simpan | Validasi, simpan, tandai lewat jika perlu |
| `wc` | Wizard batal | Buang draft |
| `wpreset:all` | Wizard cepat | Set semua hari |
| `wpreset:weekdays` | Wizard cepat | Set Senin sampai Jumat |
| `ack:<task_id>:<YYYY-MM-DD>` | Alert, `/today` | Tandai selesai |
| `skip:<task_id>:<YYYY-MM-DD>` | Alert, `/today` | Tandai lewati |
| `snz:<task_id>:<YYYY-MM-DD>:<menit>` | Alert | Set `snooze_until` |
| `tog:<task_id>` | `/list` | Balik `active` |
| `del:<task_id>` | `/list` | Hapus task dan progressnya |

Tanggal disertakan di callback pengingat supaya tombol pada pesan lama tetap
menulis ke tanggal yang benar.

## Kartu Visual

`cards.py` menggambar tiga kartu PNG dengan Pillow dan font DejaVu Sans.
Ikon diambil dari `schedule_task/assets/icons/*.svg` (Lucide, lisensi ISC) dan
dirender oleh `icons.py` memakai CairoSVG, lalu di-cache per nama, ukuran, dan
warna. Tiga kartu yang digambar:

- `render_welcome()`: banner `/start` dengan badge ikon per fitur.
- `render_today(blocks, progress, at)`: garis waktu, dua panel ringkasan
  (Sekarang dan Berikutnya), blok berwarna sesuai status, celah kosong, dan
  footer total waktu.
- `render_alert(task, at, kind)`: pengingat dengan tema warna dan ikon berbeda
  untuk `pre` (kuning, lonceng), `first` (ungu, alarm), dan `repeat` (merah
  muda, panah ulang), plus bilah progres blok berjalan.

Semua fungsi mengembalikan bytes PNG, sehingga mudah diuji dan dipakai ulang.
Telegram menerima kartu lewat `send_photo`:

- `/start` mengirim `render_welcome()` dengan caption dan reply menu.
- `/today` mengirim `render_today()` dengan caption dan inline keyboard.
- Scheduler mengirim `render_alert()` dengan caption dan tombol jawaban.
- Saat tombol dijawab, handler memakai `edit_message_media` untuk kartu
  `/today` dan `edit_message_caption` untuk kartu pengingat, jadi chat tidak
  dipenuhi pesan baru. Jika edit media gagal, handler mengirim kartu baru.
- Tombol 🔄 Segarkan menggambar ulang kartu `/today` di pesan yang sama.

## Model Data

`tasks`:

| Kolom | Tipe | Keterangan |
|-------|------|------------|
| `id` | INTEGER PK | autoincrement |
| `chat_id` | INTEGER | pemilik jadwal |
| `title` | TEXT | nama kegiatan |
| `time` | TEXT | jam mulai `HH:MM` |
| `end_time` | TEXT NULL | jam selesai blok `HH:MM` |
| `days` | INTEGER | bitmask, bit 0 Senin sampai bit 6 Minggu |
| `date` | TEXT NULL | tanggal sekali jalan `YYYY-MM-DD` |
| `pre_min` | INTEGER | menit pra-alert, 0 berarti mati |
| `active` | INTEGER | 1 aktif, 0 dijeda |
| `created_at` | TEXT | ISO timestamp |

`progress`:

| Kolom | Tipe | Keterangan |
|-------|------|------------|
| `task_id` | INTEGER FK | cascade hapus bersama task |
| `date` | TEXT | tanggal `YYYY-MM-DD` |
| `pre_sent` | INTEGER | 0/1 |
| `status` | TEXT NULL | `done`, `skipped`, `expired`, atau NULL |
| `snooze_until` | TEXT NULL | ISO datetime dengan offset |
| `last_alert` | TEXT NULL | ISO datetime dengan offset |

Waktu dihitung dengan `zoneinfo.ZoneInfo("Asia/Jakarta")` dari stdlib. Ubah
`engine.TZ` jika bot dipakai di zona waktu lain. Zona waktu Indonesia tidak
memakai DST, jadi penjumlahan timedelta aman.

## Concurrency

- Thread utama menjalankan long polling TeleBot dan handler.
- Satu thread daemon menjalankan loop scheduler.
- Setiap operasi database membuka koneksi SQLite singkat sendiri, jadi dua
  thread tidak pernah berbagi koneksi.
- `Handlers.pending` dan `Handlers.awaiting` hanya disentuh handler Telegram
  dan cukup untuk satu chat satu draft pada satu waktu.

## Menambah Fitur

Contoh menambah kolom prioritas:

1. Tambah field di `models.Task` dan `TaskDraft`.
2. Tambah kolom di `SCHEMA` dan query `db.py`, termasuk migrasi ringan bila
   database lama perlu dipertahankan (`ALTER TABLE` dicek lewat
   `PRAGMA table_info`).
3. Tambah aturan di `engine.py` jika mempengaruhi penjadwalan. Ikon baru
   diletakkan di `schedule_task/assets/icons/` dengan nama file Lucide.
4. Tampilkan di `views.py` atau `cards.py`, tombol di `keyboards.py` beserta
   kontrak callback.
5. Tangani di `handlers.py`.
6. Tambah tes di `tests/`. Tes engine harus memakai jam tetap, tes scheduler
   memakai `check_once(at)`.

## Pengujian

`tests/test_engine.py` menguji:

- parser input `/add`, termasuk blok jam dan validasi,
- pra-alert, alert ulang, snooze, jeda, sekali jalan, dan status,
- urutan blok harian, celah kosong, durasi, deteksi bentrok,
- alur wizard, simpan, ack, skip, snooze, daftar, toggling, hapus,
- scheduler termasuk retry setelah pengiriman gagal,
- render semua kartu PNG (ukuran dan format valid).

Semua lewat `unittest` bawaan tanpa dependensi tes dan tanpa jaringan.
