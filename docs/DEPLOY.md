# Panduan deployment pilot Absensi 3C

Panduan ini untuk satu kelas pilot (31 mahasiswa). Simpan `.env` dan backup di lokasi yang hanya dapat diakses akun operator; jangan masukkan rahasia tunnel, database, atau `.env` ke Git.

## Prasyarat bersama

- Windows atau Linux yang stabil, Python 3.11+, koneksi internet, dan `cloudflared`.
- Satu checkout aplikasi. Jalankan migrasi/seed hanya dengan persetujuan operator dan setelah backup database.
- Siapkan `.env` dari `.env.production.example`; buat `SECRET_KEY` acak minimal 32 karakter. Untuk Quick Tunnel, isi `TRUST_PROXY=true` dan `SESSION_COOKIE_SECURE=true`.
- Instal dependensi ke virtual environment dari folder proyek:

  ```powershell
  python -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
  ```

- Pastikan roster kelas sudah dimasukkan oleh operator ke database, lokasi kelas dan radius telah diverifikasi, serta jumlah pertemuan semester sesuai seed (saat ini 18). Atur "Pertemuan pertama dalam sistem" ke 12 untuk mata kuliah yang pertemuan 1–11-nya telah direkap di kertas. Rekap dan CSV tetap menampilkan kolom penuh dari pertemuan 1 sampai jumlah semester.
- Jalankan aplikasi sebagai **satu proses saja** sampai Fase 5. Rate limiter klaim/login masih dalam memori proses. Gunakan satu Waitress process di Windows atau Gunicorn dengan `--workers 1` di Linux. Jangan menjalankan beberapa salinan aplikasi bersamaan.

## Jalur A — Pilot cepat tanpa domain (Windows)

1. Salin `.env.production.example` menjadi `.env`, isi `SECRET_KEY`, dan biarkan `PUBLIC_BASE_URL` kosong. Pastikan database yang dipakai adalah database pilot yang benar.
2. Dari PowerShell folder proyek, mulai aplikasi:

   ```powershell
   .\scripts\start-server.ps1
   ```

   Script mengikat Waitress ke `127.0.0.1:5000`; port aplikasi tidak dibuka langsung ke internet.
3. Buka PowerShell kedua dan mulai Quick Tunnel:

   ```powershell
   .\scripts\start-tunnel.ps1
   ```

4. Buka URL HTTPS `https://….trycloudflare.com` yang ditampilkan. Gunakan URL yang sama untuk admin dan QR, login admin, lalu cek `https://….trycloudflare.com/api/v1/health`.
5. **URL Quick Tunnel berubah setiap kali tunnel dimulai ulang. Jangan restart tunnel di tengah sesi absensi.** Jika proses perlu dihentikan, tutup sesi terlebih dahulu, umumkan URL baru, lalu buka sesi baru.

Alamat Quick Tunnel bersifat sementara dan cocok hanya untuk pilot terkontrol; batasi akses operator, gunakan password kuat, dan tutup tunnel setelah kelas.

## Jalur B — Domain Cloudflare dan tunnel bernama

1. Hubungkan domain yang dikelola Cloudflare, pilih subdomain khusus (mis. `absensi.example.org`), dan buat tunnel bernama dari dashboard Cloudflare atau `cloudflared tunnel create absensi-3c`.
2. Simpan file kredensial tunnel di luar repository dengan izin baca hanya untuk akun layanan. Jangan masukkan kredensial tunnel atau token ke skrip, `.env.example`, atau Git. Arahkan DNS:

   ```powershell
   cloudflared tunnel route dns absensi-3c absensi.example.org
   ```

3. Konfigurasikan tunnel bernama agar meneruskan host tersebut ke `http://127.0.0.1:5000`, lalu gunakan `PUBLIC_BASE_URL=https://absensi.example.org`. Pastikan header HTTPS/proxy dipercaya hanya melalui konfigurasi Cloudflare yang terkontrol.
4. Jalankan aplikasi sebagai layanan otomatis:
   - **Windows:** Task Scheduler (akun layanan khusus, "Run whether user is logged on or not") atau NSSM. Programnya Waitress dari `.venv\Scripts\waitress-serve.exe`, argumen `--listen=127.0.0.1:5000 app:app`, working directory `backend`. Jalankan tunnel bernama sebagai layanan terpisah.
   - **Linux:** jalankan Gunicorn dari direktori `backend` sebagai unit systemd milik akun layanan terbatas:

     ```sh
     .venv/bin/gunicorn --workers 1 --bind 127.0.0.1:5000 app:app
     ```

     Atur `WorkingDirectory` ke folder `backend`, `EnvironmentFile` ke `.env` yang dibatasi izinnya, `Restart=on-failure`, dan jalankan `cloudflared tunnel run absensi-3c` sebagai unit systemd terpisah. Jangan menaikkan jumlah Gunicorn worker sebelum rate limiter dipindah ke penyimpanan bersama.
5. Pantau status layanan dan tunnel. Uji URL domain HTTPS, login admin, pembukaan QR, dan endpoint health sebelum hari-H.

## Checklist hari-H

1. Periksa ruang/koordinat dan radius lokasi, jumlah mahasiswa terdaftar, semester, jumlah pertemuan, serta awal nomor pertemuan per mata kuliah.
2. Nyalakan database host, satu proses aplikasi, lalu tunnel. Pastikan URL domain/Quick Tunnel benar.
3. Buka `https://<domain>/api/v1/health`; lanjutkan hanya jika health check berhasil. Login admin dari URL publik yang sama.
4. Buka Mode proyektor dan pindai QR percobaan dari ponsel. Pastikan tautan HTTPS, lokasi diizinkan, dan kode cadangan tersedia.
5. Buka sesi yang benar, tampilkan proyektor, pantau jumlah hadir; jangan restart proses aplikasi atau tunnel saat sesi berlangsung.
6. Setelah kelas, tutup sesi dari admin, pastikan rekap/CSV sesuai, lalu simpan ekspor dan backup database ke lokasi terlindung.

## Backup dan pemulihan SQLite

- Buat backup harian; simpan sedikitnya satu salinan terenkripsi di media terpisah. Uji pemulihan berkala pada salinan, bukan database produksi.
- Di Windows, script memakai SQLite online backup sehingga aman saat database sedang dipakai:

  ```powershell
  .\scripts\backup-db.ps1
  ```

  Secara default sumbernya `backend\instance\absensi.db` dan hasil berada di folder `backups`. Sesuaikan parameter bila `DATABASE_URL` memakai path lain.
- Untuk memulihkan: hentikan aplikasi terlebih dahulu, salin file backup yang telah diverifikasi ke path database yang tepat, simpan file database rusak sebagai bukti, lalu hidupkan satu proses aplikasi. Periksa `/api/v1/health`, login admin, semester, jumlah mahasiswa, sesi, dan rekap sebelum dipakai lagi. Jangan menimpa database aktif.

## Mengganti `SECRET_KEY`

1. Tutup semua sesi absensi dan buat backup database.
2. Hentikan aplikasi, ganti `SECRET_KEY` di `.env` dengan nilai acak baru (minimal 32 karakter), lalu batasi izin file.
3. Mulai ulang satu proses dan uji login. Cookie admin, tiket, dan token QR lama tidak lagi berlaku; seluruh QR sesi terbuka harus dianggap kedaluwarsa. Buka ulang sesi sebelum menampilkan QR.

## Rencana mundur ke kertas

Siapkan lembar absen cetak, daftar nama, pulpen, dan jam pencatatan sebelum kelas. Jika internet, tunnel, GPS, atau server bermasalah, tutup sesi digital bila bisa, umumkan perpindahan ke kertas, catat mata kuliah/pertemuan/waktu dan tandai daftar secara manual. Jangan minta mahasiswa mengulang absen di aplikasi setelah lembar kertas terisi. Setelah layanan pulih, admin dapat memasukkan hasil ke rekap secara manual dan menyimpan lembar asli sesuai aturan prodi.
