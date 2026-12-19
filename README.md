# Absensi Kelas 3C FH UMPR

Website absensi kelas berbasis geolokasi dan tanda tangan digital. Backend Flask menyajikan frontend HTML/CSS/JavaScript dari origin yang sama; database pengembangan memakai SQLite melalui `DATABASE_URL`.

## Isi proyek
- `frontend/`: antarmuka mahasiswa dan admin, tanpa framework/build step.
- `backend/`: API Flask, model SQLAlchemy, migrasi Alembic, seed, dan tes.
- `data/seed-3c.json`: data awal semester dan mata kuliah.
- `data/mahasiswa.csv`: templat roster; isi nama dan NIM mahasiswa sebelum seed.
- `docs/ARCHITECTURE.md`: skema, alur API, dan catatan keamanan.
- `docs/QA.md`: daftar pemeriksaan manual laptop dan perangkat seluler.

## Menyiapkan pengembangan lokal
Jalankan dari PowerShell di folder proyek:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Masukkan hasil perintah terakhir ke `SECRET_KEY` di `.env` (minimal 32 karakter). Jangan commit `.env`. Pertahankan `DATABASE_URL=sqlite:///absensi.db` untuk pengembangan lokal.

```powershell
Set-Location backend
python -m alembic upgrade head
python seed.py
python -m pytest -v
python manage.py create-admin --username komti --role komti
python manage.py create-admin --username wakil-komti --role superadmin
python app.py
```

`create-admin` meminta password secara interaktif (minimal 12 karakter). Server tersedia di `http://127.0.0.1:5000`; buka alamat itu untuk halaman mahasiswa/admin. Health check: `GET /api/v1/health`.
Setelah migrasi, reset password admin dari terminal interaktif dengan `python manage.py reset-password --username komti`. Password baru diminta dua kali; semua sesi admin lama otomatis tidak berlaku. Admin yang sudah login juga dapat mengganti password melalui tombol **Ganti password**.

Isi `data/mahasiswa.csv` dengan daftar mahasiswa sebenarnya sebelum seed. Jika file itu belum tersedia, seed memakai `data/mahasiswa.example.csv` dan mencatat peringatan; CSV contoh kosong sehingga tidak menambahkan mahasiswa. Seed aman dijalankan berulang kali. Koordinat lokasi kelas belum disetel; admin harus mengisinya di Kelola sebelum absensi dapat diterima.

## Uji dari HP melalui Cloudflare Quick Tunnel
Jalankan backend lokal seperti di atas. Di terminal kedua:

```powershell
cloudflared tunnel --url http://127.0.0.1:5000
```

Buka URL `https://…trycloudflare.com` yang ditampilkan dari HP. Agar cookie admin menggunakan HTTPS di belakang tunnel, atur `TRUST_PROXY=true` dan `SESSION_COOKIE_SECURE=true` di `.env`, lalu mulai ulang backend. Quick Tunnel bersifat sementara dan URL-nya berubah; jangan gunakan sebagai deployment permanen.

Langkah uji manual terperinci, termasuk Chrome Android dan Safari iOS, ada di [docs/QA.md](docs/QA.md).

## Cakupan saat ini
Fase 0–4 mencakup database/migrasi, seed, API publik, API admin, UI mahasiswa dan admin, serta panduan QA. Deployment permanen, penguatan lintas-proses, dan rollover semester merupakan fase lanjutan.
