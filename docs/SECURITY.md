# Keamanan

Dokumen ini menjelaskan enkripsi data, model ancaman, batasan, dan prosedur
rotasi kunci atau token.

## Ringkasan

| Lapisan | Implementasi |
|---------|--------------|
| Data tersimpan | SQLCipher AES-256 pada seluruh file database |
| Integritas halaman | HMAC-SHA512 bawaan SQLCipher 4 |
| Kunci database | `DB_KEY` minimal 32 karakter dari `.env` |
| Derivasi kunci | PBKDF2-HMAC-SHA512 200.000 iterasi, salt aplikasi, raw key 256-bit |
| Memori proses | `PRAGMA cipher_memory_security = ON` |
| Izin file | database `0600`, `.env` `0600` |
| Transport | HTTPS resmi `api.telegram.org` lewat pyTelegramBotAPI |
| Token bot | hanya dari environment, tidak ditulis ke log atau database |

## Alur Kunci

```mermaid
flowchart TD
    A["DB_KEY di .env (0600)"] --> B["validate_key: minimal 32 karakter"]
    B --> C["PBKDF2-HMAC-SHA512<br/>200.000 iterasi + salt aplikasi"]
    C --> D["raw key 256-bit (hex)"]
    D --> E["PRAGMA key = x'<raw>'"]
    E --> F[(schedules.db<br/>AES-256 + HMAC-SHA512)]

    G["generate_key()"] --> H["secrets.token_urlsafe(32)"]
    H --> A
```

- Kunci dibuat acak dengan `python -m schedule_task.security`, 256 bit entropi.
- Raw key diturunkan sekali per passphrase dan di-cache di memori proses agar
  koneksi SQLCipher yang singkat dan sering tidak mengulang PBKDF2.
- Kunci tidak pernah dikirim ke Telegram, dicetak ke log, atau disimpan di
  database. Pesan error hanya menyebut nama variabel `DB_KEY`.

## Migrasi Database Plaintext

Jika `schedules.db` lama masih berupa SQLite biasa (header `SQLite format 3`),
`Database.init_schema` melakukan:

1. Membaca semua baris `tasks` dan `progress` dengan driver SQLite standar.
2. Menulis database baru terenkripsi di file sementara `.enc`.
3. Menutup dan mengganti file asli secara atomik dengan `os.replace`.
4. Mengatur izin file menjadi `0600`.

File plaintext asli tidak disalin ke backup. Jika proses gagal di tengah,
file sementara dihapus dan database asli tidak disentuh.

## Rotasi Kunci Database

Gunakan saat kunci diduga bocor atau ingin rutin mengganti kunci. Bot tidak
perlu berhenti untuk menyiapkan kunci baru, tetapi hentikan sementara saat
menjalankan perintah agar tidak ada tulis bersamaan.

```bash
NEW_DB_KEY="$(venv/bin/python -m schedule_task.security)" venv/bin/python -m schedule_task.rekey
```

Perintah membaca `DB_KEY` lama dan `NEW_DB_KEY` dari environment, menjalankan
`PRAGMA rekey`, lalu memverifikasi. Setelah berhasil:

1. Ganti nilai `DB_KEY` di `.env` dengan nilai `NEW_DB_KEY`.
2. Jalankan ulang bot.
3. Simpan kunci baru di pengelola rahasia Anda.

`rekey` memakai transaksi. Jika gagal, database tetap memakai kunci lama.

## Rotasi Token Bot

Jika token pernah tertulis di chat, log, screenshot, atau repositori:

1. Buka [@BotFather](https://t.me/BotFather), pilih `/revoke`, pilih bot.
2. Salin token baru ke `BOT_TOKEN` di `.env`.
3. Jalankan ulang bot.

Token lama langsung mati setelah `revoke`.

## Model Ancaman

| Skenario | Terlindungi | Catatan |
|----------|-------------|---------|
| File `schedules.db` dicuri dari backup atau disk | Ya | Isi terenkripsi AES-256, tanpa `DB_KEY` tidak bisa dibaca |
| File database dibaca proses lain di host | Ya | Perlu `DB_KEY`; file permission `0600` |
| `DB_KEY` dan database bocor bersamaan | Tidak | Simpan kunci terpisah dari backup database |
| Host atau akun root disusupi saat bot hidup | Tidak | Penyerang bisa membaca memori proses dan `.env` |
| Log aplikasi diperiksa | Ya | Token dan kunci tidak dicetak; telebot menyamarkan token |
| Pesan disadap di jaringan | Ya | Semua panggilan ke Telegram lewat HTTPS |
| Riwayat chat di cloud Telegram | Tidak | Pesan bot disimpan Telegram, bukan enkripsi ujung ke ujung |
| Data di memori proses | Sebagian | `cipher_memory_security` membersihkan buffer SQLCipher; string Python tetap ada di memori |

## Rekomendasi Operasional

- Jalankan bot dengan user sistem khusus, bukan root.
- Simpan `.env` di luar repositori dengan mode `0600`, atau pakai secret
  manager. Konfigurasi PM2 di `ecosystem.config.cjs` tidak menyimpan token
  atau `DB_KEY`; keduanya dibaca dari `.env` oleh aplikasi.
- Backup `schedules.db` secara terpisah dari `DB_KEY`.
- Aktifkan enkripsi disk penuh di server sebagai lapisan tambahan.
- Batasi akses server hanya untuk admin yang dipercaya.
- Perbarui dependensi secara berkala: `pip install -U -r requirements.txt`
  lalu jalankan tes sebelum deploy.

## Penanganan Insiden

1. Jika token bocor: `revoke` lewat BotFather, ganti `BOT_TOKEN`, restart bot.
2. Jika `DB_KEY` atau file database bocor: jalankan rotasi kunci, lalu ganti
   `DB_KEY` di `.env` dan restart bot.
3. Jika host disusupi:anggap seluruh data dan token bocor. Rotasi token dan
   kunci dari mesin bersih, lalu pindahkan bot ke host baru.
4. Periksa log akses dan `git log` untuk memastikan tidak ada rahasia yang
   ter-commit. `.gitignore` sudah mengecualikan `.env` dan `*.db`.

## Batasan

- Enkripsi melindungi data at-rest. Selama bot hidup, data yang dibutuhkan
  untuk mengirim pengingat ada di memori proses.
- Kunci disimpan di host yang sama dengan database pada konfigurasi default.
  Pemisahan kunci ke secret manager atau host lain memberi perlindungan lebih
  kuat terhadap pencurian disk.
- Bot tidak memakai enkripsi ujung ke ujung karena Telegram Bot API tidak
  menyediakannya untuk bot biasa.
