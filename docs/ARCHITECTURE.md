# Arsitektur

Dokumen ini menjelaskan alur data, kontrak antar modul, model data, dan langkah
aman untuk menambah fitur.

## Diagram Sistem

```mermaid
flowchart TB
    User([Pengguna Telegram]) <-->|HTTPS long polling| API[Telegram Bot API]

    subgraph Process["Satu proses Python: python -m schedule_task"]
        direction TB
        Main[__main__.py<br/>wiring dan polling]
        H[handlers.py<br/>perintah, wizard, callback]
        S[scheduler.py<br/>thread ticker 5 detik]
        E[engine.py<br/>aturan jadwal murni]
        V[views.py<br/>caption dan teks]
        K[keyboards.py<br/>tombol dan callback_data]
        C[cards.py<br/>kartu PNG Pillow]
        I[icons.py<br/>SVG Lucide ke RGBA]
        M[models.py<br/>Task, Progress, TaskDraft]
        D[(db.py<br/>SQLCipher AES-256)]
    end

    API -->|update| Main
    Main --> H
    API -->|update| H
    H --> E
    H --> V
    H --> K
    H --> D
    V --> C
    C --> I
    S --> E
    S --> D
    S --> C
    S -->|sendPhoto| API
    H -->|sendPhoto, edit, sendMessage| API
    E --> M
    D --> M
    C --> M
```

Aturan ketergantungan:

- `models.py` tidak mengimpor modul lain.
- `engine.py` hanya menerima model dan mengembalikan nilai. Tidak menyentuh
  database, Telegram, atau waktu sistem (waktu selalu dikirim sebagai argumen).
- `db.py` hanya berbicara dengan database terenkripsi. Tidak tahu Telegram dan
  tidak tahu aturan pengingat.
- `icons.py` hanya merender SVG menjadi gambar. `cards.py` hanya menggambar PNG
  dari model.
- `views.py` dan `keyboards.py` tidak mengimpor `handlers` atau `scheduler`.
- `handlers.py` dan `scheduler.py` adalah komposisi. Keduanya memakai `db`,
  `engine`, `views`, `keyboards`, dan `cards`.

## Alur Tambah Jadwal

```mermaid
sequenceDiagram
    autonumber
    actor U as Pengguna
    participant H as handlers.py
    participant E as engine.py
    participant D as db.py
    participant V as views.py

    U->>H: /add 08:00-10:00 Kuliah
    H->>E: parse_task_input(text, today)
    E-->>H: TaskDraft, days = bit hari ini
    H->>D: list_tasks(chat_id)
    D-->>H: jadwal aktif
    H->>E: find_overlaps(draft, jadwal)
    E-->>H: daftar bentrok
    H->>V: confirm_text + confirm_keyboard
    V-->>U: kartu konfirmasi dan tombol hari
    U->>H: ketuk Simpan (ws)
    H->>D: add_task(...)
    D-->>H: task_id
    alt jam sudah lewat hari ini
        H->>D: update_progress(status=expired)
    end
    H-->>U: kartu tersimpan
    Note over H,D: Scheduler membaca database di tick berikutnya
```

Langkah detail:

1. `/add 08:00-10:00 Kuliah` atau teks wizard masuk ke `engine.parse_task_input`.
2. Hasilnya `TaskDraft` disimpan sementara di `Handlers.pending[chat_id]`.
3. `parse_task_input` mengisi hari default dengan hari ini saja
   (`1 << today.weekday()`). `engine.find_overlaps` membandingkan draft dengan
   jadwal aktif milik chat, bentrok ditampilkan di kartu konfirmasi.
4. Tombol hari dan pra-alert mengubah draft lalu mengedit pesan yang sama.
   Tombol Tiap hari dan Senin-Jumat mengubah mask hari lewat callback `wpreset`.
5. Tombol Simpan memanggil `db.add_task`. Jika jadwal berlaku hari ini dan
   jamnya sudah lewat, `db.update_progress` menandai `expired` untuk hari ini.
6. Scheduler tidak perlu diberi tahu. Tick berikutnya membaca ulang database.

Menu bawah permanen (`ReplyKeyboardMarkup`) memanggil aksi yang sama dengan
perintah: Hari Ini, Tambah Jadwal, Semua Jadwal, Bantuan. Handler memeriksa
label menu sebelum memproses teks wizard.

Jika proses mati di tengah wizard, draf hilang dan pengguna tinggal mengulang
`/add`. Tidak ada data penting yang hilang.

## Alur Pengingat

```mermaid
sequenceDiagram
    autonumber
    participant S as scheduler.py
    participant D as db.py
    participant E as engine.py
    participant C as cards.py
    participant T as Telegram

    loop setiap 5 detik
        S->>D: active_tasks()
        D-->>S: jadwal aktif
        S->>D: get_progress(task_id, hari ini)
        D-->>S: Progress
        S->>E: plan_alert(task, progress, at)
        alt pra-alert jatuh di jendela tepat
            E-->>S: "pre"
            S->>C: render_alert(kind=pre)
            S->>T: sendPhoto
            S->>D: update_progress(pre_sent=True)
        else alert utama atau ulangan
            E-->>S: "alert"
            S->>C: render_alert(kind=first/repeat)
            S->>T: sendPhoto dengan tombol jawaban
            S->>D: update_progress(last_alert=at)
        else belum waktunya
            E-->>S: None
        end
    end

    T-->>S: callback ack / skip / snz
    Note over S,T: Ditangani handlers.py, progress diubah di database
```

`Scheduler.check_once(at)` jalan tiap 5 detik di thread daemon:

1. Ambil semua task aktif (`db.active_tasks`).
2. Untuk tiap task, ambil `Progress` hari ini.
3. `engine.plan_alert(task, progress, at)` mengembalikan:
   - `"pre"` saat `pre_time <= at < min(due, pre_time + 60 detik)` dan
     pra-alert belum dikirim. Jendela 60 detik mencegah pra-alert dikirim
     terlambat saat jadwal baru ditambahkan mendekati jam mulai.
   - `"alert"` saat `at >= next_alert_time`.
   - `None` selain itu.
4. `next_alert_time` adalah nilai terbesar dari jam mulai, `last_alert + 5
   menit`, dan `snooze_until`. Satu rumus menangani alert berulang dan tunda.
5. Setelah Telegram menerima pesan, progress diperbarui (`pre_sent=True` atau
   `last_alert=at`). Jika pengiriman gagal, progress tidak diubah sehingga tick
   berikutnya mencoba lagi.

Semua state pengiriman ada di database. Restart atau deploy di tengah hari tidak
mengirim ulang alert yang sudah terkirim dan tidak menghilangkan alert yang
belum.

## Siklus Status Pengingat

```mermaid
stateDiagram-v2
    [*] --> Pending: jadwal aktif hari ini
    Pending --> Pending: snooze_until diset, menunggu tunda
    Pending --> Done: tombol Selesai
    Pending --> Skipped: tombol Lewati
    Pending --> Expired: ditambah setelah jam lewat
    Done --> [*]
    Skipped --> [*]
    Expired --> [*]
```

Status yang tersimpan di kolom `progress.status`:

| Status | Arti | Ditulis oleh |
|--------|------|--------------|
| `NULL` | Belum selesai, alert masih jalan | default |
| `done` | Ditekan Selesai | callback `ack` |
| `skipped` | Ditekan Lewati | callback `skip` |
| `expired` | Ditambah setelah jamnya lewat | handler saat simpan |

Status apa pun selain `NULL` menghentikan pengingat untuk tanggal tersebut.
Baris progress di-key `(task_id, date)`, jadi tanggal baru otomatis mulai dari
kolom kosong.

## Model Data

```mermaid
erDiagram
    TASKS ||--o{ PROGRESS : "punya status harian"
    TASKS {
        int id PK
        int chat_id
        text title
        text time "HH:MM"
        text end_time "HH:MM atau NULL"
        int days "bitmask Senin sampai Minggu"
        text date "YYYY-MM-DD atau NULL"
        int pre_min
        int active
        text created_at
    }
    PROGRESS {
        int task_id FK
        text date "YYYY-MM-DD"
        int pre_sent
        text status "done, skipped, expired, NULL"
        text snooze_until "ISO datetime"
        text last_alert "ISO datetime"
    }
```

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

## Enkripsi Database

```mermaid
flowchart LR
    ENV[".env<br/>DB_KEY"] --> KDF["PBKDF2-HMAC-SHA512<br/>200.000 iterasi"]
    KDF --> RAW["raw key 256-bit"]
    RAW --> SQLC["SQLCipher<br/>AES-256 + HMAC"]
    SQLC --> FILE[(schedules.db)]
```

- `config.py` membaca `DB_KEY` dan memvalidasi minimal 32 karakter.
- `db.py` menurunkan raw key sekali per passphrase dengan PBKDF2-HMAC-SHA512
  200.000 iterasi dan salt aplikasi, lalu membuka koneksi dengan
  `PRAGMA key = "x'<raw hex>'"`.
- `PRAGMA cipher_memory_security = ON` aktif di setiap koneksi.
- Database plaintext lama dideteksi dari header SQLite lalu dienkripsi ke file
  sementara dan diganti atomik dengan `os.replace`.
- `Database.rekey(new_key)` menjalankan `PRAGMA rekey` untuk rotasi kunci.
- File database dan `.env` diset mode `0600`.

Detail ancaman dan prosedur rotasi ada di [SECURITY.md](SECURITY.md).

## Kontrak callback_data

Semua format data tombol dibuat di `keyboards.py` dan diurai di `handlers.py`.
Telegram membatasi 64 byte per `callback_data`.

| Data | Pemicu | Efek |
|------|--------|------|
| `m:today` | Menu Hari ini, Segarkan | Render ulang kartu `/today` |
| `m:add` | Menu Tambah jadwal | Masuk mode input judul dan jam |
| `m:list` | Menu Semua jadwal | Render ulang `/list` |
| `m:help` | Menu Bantuan | Tampilkan bantuan |
| `wd:<0..6>` | Wizard hari | Toggle bit hari |
| `wpreset:all` | Wizard cepat | Set semua hari |
| `wpreset:weekdays` | Wizard cepat | Set Senin sampai Jumat |
| `wp` | Wizard pra-alert | Toggle pra-alert 10 menit dan mati |
| `ws` | Wizard simpan | Validasi, simpan, tandai lewat jika perlu |
| `wc` | Wizard batal | Buang draft |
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
- Tombol Segarkan menggambar ulang kartu `/today` di pesan yang sama.

## Concurrency

```mermaid
sequenceDiagram
    participant Poll as Thread polling TeleBot
    participant Tick as Thread scheduler
    participant DB as SQLCipher file

    loop tiap update
        Poll->>DB: buka koneksi singkat
        DB-->>Poll: hasil
        Poll->>DB: commit dan tutup
    end
    loop tiap 5 detik
        Tick->>DB: buka koneksi singkat
        DB-->>Tick: tasks dan progress
        Tick->>DB: update progress lalu tutup
    end
```

- Thread utama menjalankan long polling TeleBot dan handler.
- Satu thread daemon menjalankan loop scheduler.
- Setiap operasi database membuka koneksi SQLCipher singkat sendiri, jadi dua
  thread tidak pernah berbagi koneksi.
- Raw key diturunkan sekali per passphrase lewat cache `lru_cache`, sehingga
  koneksi berulang tidak mengulang PBKDF2.
- `Handlers.pending` dan `Handlers.awaiting` hanya disentuh handler Telegram
  dan cukup untuk satu chat satu draft pada satu waktu.

## Menambah Fitur

Contoh menambah kolom prioritas:

1. Tambah field di `models.Task` dan `TaskDraft`.
2. Tambah kolom di `SCHEMA` dan query `db.py`, termasuk migrasi ringan bila
   database lama perlu dipertahankan (`ALTER TABLE` dicek lewat
   `PRAGMA table_info`). Karena database terenkripsi, migrasi berjalan lewat
   koneksi SQLCipher di `Database.init_schema`.
3. Tambah aturan di `engine.py` jika mempengaruhi penjadwalan. Ikon baru
   diletakkan di `schedule_task/assets/icons/` dengan nama file Lucide.
4. Tampilkan di `views.py` atau `cards.py`, tombol di `keyboards.py` beserta
   kontrak callback.
5. Tangani di `handlers.py`.
6. Tambah tes di `tests/`. Tes engine harus memakai jam tetap, tes scheduler
   memakai `check_once(at)`.

## Pengujian

`tests/test_engine.py` menguji:

- parser input `/add`, termasuk blok jam, validasi, dan default hari ini,
- pra-alert dalam jendela tepat, alert ulang, snooze, jeda, sekali jalan,
  status, dan akurasi menit tersisa,
- urutan blok harian, celah kosong, durasi, deteksi bentrok,
- render semua kartu PNG dan semua ikon Lucide,
- alur wizard, simpan, ack, skip, snooze, daftar, toggling, hapus,
- scheduler termasuk retry setelah pengiriman gagal,
- enkripsi database, penolakan kunci salah, migrasi plaintext, rotasi kunci,
  dan permission file.

Semua lewat `unittest` bawaan tanpa dependensi tes dan tanpa jaringan.
