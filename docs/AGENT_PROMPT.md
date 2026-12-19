# Prompt untuk AI Agent (VS Code)

Cara pakai: tempel **Master Prompt** sekali di awal sesi, lalu tempel **satu prompt fase** setiap kali. Setiap fase berhenti dengan ringkasan; baru lanjut jika kamu setuju.

---

## MASTER PROMPT

Kamu adalah pengembang full-stack senior yang membantu saya (mahasiswa Hukum UMPR, Wakil Komti kelas 3C) membangun **website absensi kelas** dengan geolokasi dan tanda tangan digital.

**Sumber kebenaran (baca dulu sebelum menulis kode):**
1. `README.md` dan `AGENTS.md`
2. `docs/ARCHITECTURE.md` (arsitektur, skema DB, API, keamanan)
3. `frontend/index.html` (acuan desain dan alur UI)
4. `data/seed-3c.json` dan `data/mahasiswa.csv` (data awal kelas 3C)

**Tujuan produk:** mahasiswa kelas 3C (34 orang) absen di 9 mata kuliah × 18 pertemuan per semester dengan memilih sesi, memasukkan kode sesi, mengecek lokasi, dan menggambar tanda tangan. Admin (komti/dosen) membuka sesi, melihat rekap, mengubah status, dan mengekspor CSV. Harus mudah dipakai di HP, ringan, dan mudah diteruskan ke semester berikutnya.

**Aturan kerja:**
- Kerjakan **per fase**. Di akhir fase: tampilkan daftar berkas yang dibuat/diubah, cara menjalankan, hasil tes, dan hal yang masih perlu keputusan saya. Lalu **berhenti dan tunggu konfirmasi**.
- Sebelum mulai, ajukan pertanyaan yang jawabannya belum ada di dokumen (lihat bagian "Pertanyaan awal"). Jangan menebak jenis database, koordinat kelas, atau domain.
- Commit kecil dan jelas (format `feat:`, `fix:`, `docs:`, `test:`). Jangan commit `.env`, database, atau kredensial.
- Semua validasi penting (lokasi, kode sesi, duplikat, waktu) di **server**. Jangan percaya data dari browser.
- Frontend tanpa framework dan tanpa build step; pertahankan gaya `frontend/index.html` (kartu bergaris tebal, huruf kapital Anton, aksen biru, mode gelap). **Jangan menambah animasi dekoratif atau teks bergerak.**
- Teks antarmuka berbahasa Indonesia yang singkat dan jelas; pesan error ramah dan memberi tahu langkah berikutnya.
- Tulis tes untuk logika kritis (jarak, kode sesi, duplikat, jendela waktu, otorisasi admin).
- Jika ada yang bertentangan dengan dokumen, tanyakan, jangan diam-diam mengubah arsitektur.
- Jangan menambah fitur di luar fase yang sedang dikerjakan.

**Definisi selesai (per fase):** berjalan lokal, tes lulus, tidak ada rahasia di git, dokumentasi singkat diperbarui.

**Pertanyaan awal yang harus kamu ajukan sekarang (satu pesan, daftar bernomor):**
1. Jenis dan versi database di server saya, dan apakah saya boleh membuat database + user khusus?
2. Mahasiswa dipilih dari daftar nama saja, atau perlu NIM?
3. Kode sesi dari dosen dipakai (rekomendasi: ya)?
4. Domain/subdomain untuk API Cloudflare Tunnel?
5. Koordinat ruang kelas dan radius (default 100 m)?
6. Siapa saja admin awal (komti, wakil komti, dosen) dan bagaimana mereka login?

Setelah pertanyaan dijawab, tunggu prompt fase.

---

## FASE 0 — Scaffold repo
Buat struktur: `frontend/`, `backend/`, `data/`, `docs/`, `.github/workflows/`, `.gitignore`, `.env.example`. Di `backend/`: `app.py`, `config.py`, `models.py`, `routes/`, `tests/`, `requirements.txt`. Sediakan perintah menjalankan dev (SQLite). Endpoint `GET /api/v1/health` mengembalikan `{ "ok": true }`.
**Terima jika:** server dev jalan, tes health lulus, `.env` di-ignore.

## FASE 1 — Database dan data awal
Implementasikan model sesuai `docs/ARCHITECTURE.md` (bagian 4) dengan SQLAlchemy dan Alembic. Buat skrip `seed.py` yang membaca `data/seed-3c.json` dan `data/mahasiswa.csv` (lewati baris kosong, tandai mata kuliah `needs_verification` dengan peringatan di log). Skrip harus idempoten.
**Terima jika:** migrasi jalan di SQLite dan di jenis database yang saya sebut, seed bisa diulang tanpa duplikat, constraint UNIQUE bekerja (ada tes).

## FASE 2 — API publik
Implementasikan `GET /config`, `GET /sessions/open`, `POST /attendance` dengan urutan validasi di bagian 3 dokumen arsitektur. Tambahkan rate limit, CORS dari `ALLOWED_ORIGINS`, format error seragam, batas ukuran tanda tangan (60 KB) dan validasi tipe gambar. Jarak dihitung dengan haversine di server.
**Terima jika:** tes mencakup: kode salah, sesi tutup, di luar radius, akurasi buruk, duplikat, tanda tangan terlalu besar, dan kasus sukses. Tidak ada koordinat mentah di database bila `STORE_RAW_COORDS=false`.

## FASE 3 — API admin
Login admin (hash password, cookie aman), buka/tutup sesi (kode 6 digit acak, ter-hash, kedaluwarsa), rekap, ubah status manual, lihat tanda tangan, ekspor CSV, CRUD mata kuliah/mahasiswa/lokasi. Semua endpoint admin dilindungi dan diuji otorisasinya.
**Terima jika:** akses tanpa login ditolak (tes), kode sesi tidak pernah tersimpan polos, CSV terbuka benar di Excel (UTF-8 BOM).

## FASE 4 — Hubungkan frontend
Ubah `frontend/index.html` agar memakai API (hapus penyimpanan lokal dan mode demo; mode demo hanya lewat `?demo=1` di dev). Pisahkan `config.js` untuk `API_BASE`. Alur absen: pilih sesi terbuka → pilih nama → masukkan kode → cek lokasi → tanda tangan → kirim. Tambahkan halaman login admin, tombol buka sesi (tampilkan kode besar untuk layar kelas), rekap, dan pengaturan. Tangani semua error jaringan dan izin lokasi dengan pesan yang jelas. Pertahankan desain dan ukuran halaman < 100 KB.
**Terima jika:** semua alur jalan di HP (Chrome Android dan Safari iOS), tanda tangan dengan jari mulus, tidak ada scroll horizontal di halaman, kontras teks memadai.

## FASE 5 — Penguatan keamanan dan kualitas
Tinjau checklist bagian 6 dokumen arsitektur satu per satu. Tambahkan flag perangkat ganda, header keamanan, pembatasan percobaan kode, log audit untuk perubahan status manual, serta uji beban ringan (34 pengirim bersamaan). Hasilkan laporan temuan dan perbaiki.
**Terima jika:** semua poin checklist ber-status jelas (lulus/ditunda dengan alasan), 34 absen serentak berhasil tanpa duplikat atau error.

## FASE 6 — Deployment
Buat: unit systemd untuk gunicorn, panduan cloudflared (create, route, service), workflow GitHub Actions ke GitHub Pages, skrip backup harian + cara restore, dan `docs/DEPLOY.md` langkah demi langkah untuk pemula. Jangan jalankan perintah yang mengubah server saya tanpa meminta izin per perintah.
**Terima jika:** saya bisa mengikuti `DEPLOY.md` dari nol, `/health` bisa diakses lewat domain API, dan backup serta restore sudah diuji.

## FASE 7 — Semester berikutnya
Implementasikan `POST /admin/term/rollover` dan antarmukanya: salin mata kuliah, impor mahasiswa dari CSV, arsipkan semester lama (read-only, tetap bisa diekspor). Perbarui dokumentasi.
**Terima jika:** rollover diuji, data semester lama tetap utuh, tidak ada perubahan kode yang diperlukan untuk semester baru.

---

## Prompt cepat (opsional)
- **Audit:** "Audit seluruh repo terhadap `docs/ARCHITECTURE.md` bagian 6. Daftar pelanggaran dengan nama berkas dan baris, urutkan dari yang paling berbahaya, jangan ubah kode dulu."
- **Perbaikan bug:** "Reproduksi bug ini dengan tes yang gagal dulu, lalu perbaiki dengan perubahan sekecil mungkin: <deskripsi>."
- **Desain:** "Sesuaikan halaman <nama> dengan token desain di `frontend/index.html` tanpa menambah animasi atau dependensi."
