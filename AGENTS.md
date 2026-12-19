# AGENTS.md
Proyek: Absensi Kelas 3C FH UMPR. Baca `docs/ARCHITECTURE.md` sebelum mengubah kode, dan `docs/AGENT_PROMPT.md` untuk urutan kerja.

## Aturan
- Bahasa UI dan komentar pengguna: Bahasa Indonesia. Nama kode (variabel, tabel, endpoint): Inggris.
- Frontend: HTML/CSS/JS murni, tanpa framework dan tanpa build step. Total halaman < 100 KB di luar font.
- Backend: Python 3.11+, Flask, SQLAlchemy. Koneksi database hanya lewat `DATABASE_URL`.
- Jangan pernah menaruh password, token, atau kredensial database di kode atau di git. Pakai `.env` (di-ignore) dan sediakan `.env.example`.
- Semua validasi (lokasi, kode sesi, duplikat, waktu) dilakukan di **server**, bukan hanya di browser.
- Gaya UI mengikuti `frontend/index.html`: kartu bergaris tebal, huruf kapital Anton, biru aksen, mode gelap. **Tidak ada animasi dekoratif / teks berjalan.**
- Kerjakan per fase, commit kecil, jalankan tes sebelum menyatakan selesai, lalu berhenti dan minta konfirmasi.
- Tanyakan dulu jika ada keputusan yang belum jelas; jangan menebak jenis database atau koordinat kelas.
