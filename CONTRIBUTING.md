# Kontribusi

Terima kasih sudah ingin membantu. Semua bentuk kontribusi diterima: laporan
bug, usulan fitur, perbaikan dokumentasi, terjemahan, tes, atau kode fitur.

## Melapor Bug

Buka issue di
[github.com/devnovaa-id/schedule-task-bot/issues](https://github.com/devnovaa-id/schedule-task-bot/issues)
dan sertakan:

- langkah yang dilakukan,
- perilaku yang diharapkan dan yang terjadi,
- pesan error atau potongan log (hapus token dan data pribadi),
- versi Python dan sistem operasi.

## Mengusulkan Fitur

Buka issue dengan label usulan. Jelaskan masalah yang ingin diselesaikan, bukan
hanya solusinya. Fitur kecil dengan ruang lingkup jelas boleh langsung dikirim
sebagai pull request.

## Alur Pull Request

1. Fork repositori dan buat branch dari `main`, misalnya
   `feat/prioritas-tugas`, `fix/snooze-lintas-tengah-malam`, atau
   `docs/contoh-systemd`.
2. Pasang dependensi: `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`.
3. Ubah kode dan tambah tes bila perilakunya berubah.
4. Jalankan seluruh tes: `python -m unittest discover -s tests -v`. Tes tidak
   butuh token atau jaringan, termasuk tes enkripsi database.
5. Pastikan tidak ada token, `DB_KEY`, file `.env`, atau file database yang
   ikut ter-commit.
6. Tulis judul dan deskripsi singkat tentang apa yang berubah dan mengapa.
7. Kirim pull request ke branch `main`.

## Gaya Kode

- Ikuti struktur modul yang ada di [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
  Aturan jadwal masuk `engine.py`, akses data masuk `db.py`, teks dan tombol
  masuk `views.py` dan `keyboards.py`, gambar kartu masuk `cards.py`, ikon
  Lucide baru masuk `schedule_task/assets/icons/`.
- Fungsi dan class diberi type hint dan docstring singkat.
- Komentar menjelaskan alasan, bukan mengulang isi baris.
- `engine.py` harus tetap murni: waktu dikirim sebagai argumen, tidak memanggil
  `datetime.now()` di dalam aturan.
- Ganti `callback_data` berarti memperbarui tabel kontrak di
  `docs/ARCHITECTURE.md`.
- Semua teks untuk pengguna ditulis di `views.py`, bukan di handler.

## Tes

Tes memakai `unittest` bawaan. Tidak ada jaringan dan tidak ada token yang
dibutuhkan. Tes baru harus memverifikasi perilaku yang terlihat pengguna atau
hasil fungsi murni, bukan detail implementasi.

## Keamanan

Jangan membuka issue publik untuk celah keamanan. Laporkan lewat jalur
pribadi ke pemelihara repositori dan sertakan langkah reproduksi. Baca
[docs/SECURITY.md](docs/SECURITY.md) untuk model ancaman dan prosedur rotasi.

## Lisensi Kontribusi

Dengan mengirim pull request, kontribusi dianggap dirilis di bawah
[Lisensi MIT](LICENSE) yang sama dengan proyek ini.
