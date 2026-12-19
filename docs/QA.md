# Pemeriksaan QA Fase 4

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
| Laptop, Chrome/Edge | Beranda, data semester, pemilihan sesi/nama, hitung mundur WIB, dan navigasi Admin tampil | ☐ |
| Laptop, admin komti | Login, buka sesi, kode tampil sekali, hitung mundur, tutup sesi, logout | ☐ |
| Laptop, admin komti | Rekap per mata kuliah, ubah status, lihat tanda tangan, unduh CSV | ☐ |
| Laptop, admin komti | CRUD mata kuliah/mahasiswa/lokasi dan pengaturan kode sesi | ☐ |
| Laptop, akun dosen | Tab Kelola tidak tampil; sesi dan rekap tetap dapat digunakan | ☐ |
| Chrome Android | Buka URL HTTPS tunnel; layout tidak melebar horizontal; pilih sesi dan nama | ☐ |
| Chrome Android | Izinkan lokasi; tekan cek lokasi dan verifikasi status akurasi | ☐ |
| Safari iOS | Buka URL HTTPS tunnel; layout tidak melebar horizontal; navigasi dan form dapat digunakan | ☐ |
| Safari iOS | Izinkan lokasi untuk Safari; ambil lokasi kembali setelah dialog izin | ☐ |
| Chrome Android / Safari iOS | Gambar tanda tangan dengan jari, hapus, gambar ulang, dan kirim | ☐ |
| Desktop / HP, mode gelap | Kontras teks, tombol, input, dialog, dan pesan tetap terbaca | ☐ |
| Desktop / HP, izin lokasi ditolak | Pesan menjelaskan cara mengaktifkan izin dan tombol coba ulang berfungsi | ☐ |
| Perangkat di luar radius | API menolak absensi dan UI memberi langkah berikutnya | ☐ |
| Kode sesi salah | API menolak kode; pesan ramah muncul; percobaan tidak membuka akses | ☐ |
| Sesi habis masa berlaku | UI memperbarui sesi; pengiriman ditolak server jika sesi telah kedaluwarsa | ☐ |
| Absen yang sudah tercatat | UI menjelaskan bahwa absensi sudah diterima dan tidak mengirim ulang | ☐ |
| Jaringan terputus | UI menampilkan pesan koneksi, tombol kirim kembali aktif setelah proses selesai | ☐ |

## Pemeriksaan ukuran dan aksesibilitas
- `frontend/index.html` dan `frontend/app.js` harus berukuran total di bawah 100 KB (font eksternal tidak termasuk).
- Pada lebar layar HP, pastikan tidak ada scroll horizontal pada halaman; tabel rekap boleh bergulir di wadahnya sendiri.
- Uji navigasi keyboard dan indikator fokus. Periksa teks/pesan pada tema terang dan gelap.
- Lokasi mentah mahasiswa tidak boleh terlihat pada database bila `STORE_RAW_COORDS=false`.

Pengujian melalui browser dan tunnel yang sebenarnya harus dilakukan pada perangkat pengguna. Tes otomatis backend dan pemeriksaan sintaks JavaScript tidak menggantikan pemeriksaan izin GPS, responsivitas Safari iOS, atau kondisi jaringan HP.
