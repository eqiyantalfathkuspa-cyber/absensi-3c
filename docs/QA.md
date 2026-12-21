# Pemeriksaan QA Fase 6-lite

## Pemeriksaan sebelum pilot

- Pastikan `terms.meetings_per_course` sesuai semester (seed pilot saat ini 18). Admin dapat membuka pertemuan sampai batas itu, tetapi nomor setelah batas harus ditolak. Rekap dan CSV tetap memiliki kolom `1..meetings_per_course`.
- `courses.first_meeting_no` harus default 1. Untuk mata kuliah yang pertemuan 1–11 telah dicatat di kertas, ubah pengaturan **Pertemuan pertama dalam sistem** menjadi 12; saran sesi dan validasi harus mulai dari 12.
- Batas `MAX_PER_DEVICE_PER_SESSION` harus dihitung dari `attendances.device_hash`: sesudah satu absen tersimpan, proses aplikasi dapat dimulai ulang dan perangkat yang sama tetap tidak dapat mengabsen mahasiswa lain pada sesi yang sama.
- Aplikasi harus dijalankan sebagai satu proses sampai Fase 5. Waitress di Windows dan Gunicorn Linux dengan `--workers 1`; batas percobaan klaim/login masih memakai memori proses.
- Buka Developer Tools, periksa respons halaman, `/s/<token>`, API, `app.js`, dan `styles.css`: CSP tidak memiliki `unsafe-inline`, `X-Content-Type-Options` bernilai `nosniff`, `Referrer-Policy` bernilai `no-referrer`, dan `Permissions-Policy` berisi `geolocation=(self)`. Browser Console tidak boleh melaporkan aset atau alur admin/absen diblokir CSP.
- Periksa endpoint health, buka/scan sesi percobaan, tutup sesi, ekspor CSV, dan lakukan backup/pemulihan SQLite pada salinan sebelum hari-H. Panduan langkah lengkap ada di [DEPLOY.md](DEPLOY.md).

## Persiapan
1. Isi `data/mahasiswa.csv` dengan roster uji yang disetujui.
2. Jalankan migrasi dan seed, lalu buat akun admin lewat CLI interaktif. Langkah lengkap ada di [README.md](../README.md).
3. Di `Kelola`, set koordinat lokasi uji dan radius yang sesuai. Untuk uji di luar radius, gunakan titik GPS perangkat yang memang berada di luar area tersebut.
4. Jalankan Flask dari `backend/` dengan `python app.py`. Untuk geolokasi di HP, jangan gunakan alamat LAN HTTP; gunakan HTTPS melalui Quick Tunnel.

## Membuka dari HP
Buka terminal kedua dan jalankan:

```powershell
cloudflared tunnel --url http://127.0.0.1:5000
```

Buka URL `https://…trycloudflare.com` yang dicetak oleh `cloudflared`. Untuk login admin di balik tunnel, atur `TRUST_PROXY=true` dan `SESSION_COOKIE_SECURE=true` di `.env`, lalu mulai ulang Flask sebelum membuka URL.

Quick Tunnel membuat server pengembangan dapat dijangkau dari internet selama proses berjalan. Gunakan hanya data uji dan akun dengan password kuat; hentikan tunnel setelah selesai. URL dapat berubah setiap kali tunnel dibuat ulang.

## Daftar uji manual

| Perangkat / keadaan | Pemeriksaan | Hasil |
|---|---|---|
| Laptop, Chrome/Edge | Beranda hanya menyediakan klaim kode 6 digit (tanpa pemilih sesi); jika tepat satu sesi terbuka, mata kuliah/pertemuan/waktu tutup tampil | ☐ |
| Laptop, admin komti | Saran jadwal hari/jam cocok; tombol satu ketukan membuka sesi dan Mode proyektor; `Ganti` membuka form manual | ☐ |
| Laptop, admin komti | Login, kode unik tampil sekali, hitung mundur, nama hadir terakhir, tutup sesi, logout | ☐ |
| Laptop, admin komti | Rekap per mata kuliah, ubah status, lihat tanda tangan, unduh CSV | ☐ |
| Laptop, admin komti | CRUD mata kuliah/mahasiswa/lokasi (koordinat kelas diketik manual, tanpa permintaan izin lokasi) dan verifikasi sesi wajib | ☐ |
| Laptop, akun dosen | Tab Kelola tidak tampil; sesi dan rekap tetap dapat digunakan | ☐ |
| Chrome Android | Buka URL HTTPS tunnel; layout tidak melebar horizontal; klaim kode, cari/pilih nama, lokasi, tanda tangan, dan Kirim berada dalam satu layar alur | ☐ |
| Chrome Android | Setelah klaim sesi berhasil, lokasi dimulai otomatis; pantau berhenti saat akurasi memenuhi batas atau setelah ±15 detik | ☐ |
| Chrome Android | Tolak izin atau uji GPS lambat; tombol `Coba lagi` hanya tampil saat gagal dan pesan menyarankan Chrome/Safari jika dibuka dalam browser aplikasi | ☐ |
| Safari iOS | Buka URL HTTPS tunnel; layout dan alur absen satu layar dapat digunakan | ☐ |
| Safari iOS | Setelah klaim sesi, izinkan lokasi untuk Safari; pastikan lokasi berjalan otomatis dan dapat dicoba lagi saat gagal | ☐ |
| Kamera bawaan Android | Pindai QR sesi terbuka; verifikasi klaim otomatis dan halaman langsung menampilkan mata kuliah/pertemuan tanpa pemilih sesi | ☐ |
| Kamera bawaan iOS | Pindai QR sesi; tautan dibuka di Safari, klaim otomatis berhasil, dan informasi sesi tampil | ☐ |
| Aplikasi pemindai lain | Pindai QR dari aplikasi lain; pilih buka di Chrome/Safari dan pastikan alur tetap satu origin | ☐ |
| Chrome Android / Safari iOS | Tiket hanya berada di memori halaman; tutup halaman, scan ulang, dan pastikan klaim baru berjalan | ☐ |
| Chrome Android / Safari iOS | Nama yang berhasil absen diingat hanya sebagai `student_id` lokal; sesi berikutnya menampilkan nama dan `Bukan saya?` | ☐ |
| Chrome Android / Safari iOS | QR kedaluwarsa setelah rotasi; halaman menampilkan pesan scan ulang dan kode cadangan | ☐ |
| Chrome Android / Safari iOS | Tutup sesi dari admin; scan QR yang sama dan pastikan klaim ditolak dengan pesan sesi ditutup | ☐ |
| QR kedaluwarsa | Pindai QR lama setelah beberapa putaran; UI meminta scan ulang dan menyediakan kode cadangan | ☐ |
| Sesi ditutup admin | Pindai QR setelah sesi ditutup; server menolak klaim dengan pesan sesi ditutup | ☐ |
| QR dari localhost | Buka proyektor di localhost; peringatan bahwa QR hanya dapat dibuka di komputer itu tampil | ☐ |
| Mode proyektor | QR besar dan tetap hitam di atas putih; rotasi QR, waktu tutup, dan hitungan hadir tampil | ☐ |
| Mode proyektor | Penghitung hadir dan nama mahasiswa terakhir diperbarui setiap 5 detik; kode cadangan dapat disembunyikan; tutup dan keluar berfungsi | ☐ |
| Mode proyektor | Periksa QR hitam di atas putih, quiet zone, rotasi sesuai hitung mundur, dan tidak ada animasi dekoratif | ☐ |
| Chrome Android / Safari iOS | Tanda tangan pendek/titik tidak mengaktifkan Kirim; goresan cukup panjang mengaktifkannya; Hapus mengosongkan kanvas | ☐ |
| Desktop / HP, mode gelap | Kontras teks, tombol, input, dialog, dan pesan tetap terbaca | ☐ |
| Browser, halaman beranda dan admin | Stylesheet/JS eksternal termuat; navigasi, login admin, form sesi, rekap, CSV, dan Mode proyektor tetap berfungsi tanpa pelanggaran CSP | ☐ |
| Admin, jumlah pertemuan 18 | Buka sesi pertemuan 18 diterima dan 19 ditolak; rekap/CSV tetap menampilkan kolom pertemuan 1–18 | ☐ |
| Admin, mata kuliah dimulai di pertemuan 12 | Setelah mengatur pertemuan pertama ke 12, saran membuka 12 (jika belum ada sesi) dan sesi 11 ditolak | ☐ |
| Perangkat yang sudah absen, proses baru | Simpan satu absen, mulai ulang aplikasi, lalu kirim dari device ID yang sama untuk mahasiswa lain; tetap ditolak dengan pesan input manual oleh admin | ☐ |
| Operator pilot | Health check berhasil, hanya satu proses aplikasi aktif, sesi dibuka/ditutup, dan ekspor CSV disimpan | ☐ |
| Backup SQLite | Jalankan backup harian, pulihkan ke salinan terpisah, lalu verifikasi health, mahasiswa, sesi, dan rekap tanpa menimpa database aktif | ☐ |
| Desktop / HP, izin lokasi ditolak | Pesan menjelaskan cara mengaktifkan izin dan tombol coba ulang berfungsi | ☐ |
| Perangkat di luar radius | API menolak absensi dan UI memberi langkah berikutnya | ☐ |
| Kode sesi salah | Uji kode tanpa `session_id`, lintas perangkat; API membatasi per perangkat dan total kegagalan 10 menit tanpa memblokir klaim QR | ☐ |
| Beberapa sesi terbuka | Masukkan kode tanpa pemilih sesi; pastikan kode unik mengidentifikasi sesi yang benar | ☐ |
| Tiket hampir kedaluwarsa | Biarkan halaman terbuka; tiket diperbarui otomatis, hanya selama sesi terbuka dan perangkat belum absen | ☐ |
| Sesi habis masa berlaku | UI memperbarui sesi; pengiriman ditolak server jika sesi telah kedaluwarsa | ☐ |
| Absen yang sudah tercatat | Ulangi permintaan identik dari perangkat sama; respons sukses/ID/waktu tetap sama, tetapi perangkat lain tetap menerima `absen_ganda` | ☐ |
| Jaringan terputus | Putuskan jaringan saat Kirim; data nama/lokasi/tanda tangan tidak hilang, tombol menjadi `Coba kirim lagi`, dan kirim ulang tidak membuat baris kedua | ☐ |
| Ukur kecepatan nyata, perangkat pernah dipakai | Pakai stopwatch dari halaman scan terbuka hingga Kirim berhasil; target ≤15 detik | ☐ |
| Ukur kecepatan nyata, perangkat pertama kali | Pakai stopwatch dari halaman scan terbuka hingga Kirim berhasil; target ≤25 detik | ☐ |

## Pemeriksaan ukuran dan aksesibilitas
- `frontend/index.html` dan `frontend/app.js` harus berukuran total di bawah 100 KB; tidak ada font eksternal yang dibutuhkan.
- Aset statis harus menyertakan ETag dan `Cache-Control`; layer reverse proxy/CDN boleh mengompres HTML/JS/CSS.
- Pada lebar layar HP, pastikan tidak ada scroll horizontal pada halaman; tabel rekap boleh bergulir di wadahnya sendiri.
- Uji navigasi keyboard dan indikator fokus. Periksa teks/pesan pada tema terang dan gelap.
- Lokasi mentah mahasiswa tidak boleh terlihat pada database bila `STORE_RAW_COORDS=false`.

Pengujian melalui browser dan tunnel yang sebenarnya harus dilakukan pada perangkat pengguna. Tes otomatis backend dan pemeriksaan sintaks JavaScript tidak menggantikan pemeriksaan izin GPS, responsivitas Safari iOS, atau kondisi jaringan HP.
