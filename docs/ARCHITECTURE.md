# Arsitektur — Absensi Kelas 3C FH UMPR

## 1. Gambaran
```
 HP / laptop mahasiswa
┌──────────────────────┐   HTTPS   ┌─────────────────────────────────────┐
│ Browser              │ ────────► │ Cloudflare Tunnel (quick tunnel)    │
│ HTML/CSS/JS murni    │ ◄──────── │        │                            │
└──────────────────────┘ same-origin│        ▼                            │
                                   │ Flask: API + frontend statis       │
                                   │        │ SQLAlchemy                 │
                                   │        ▼                            │
                                   │ SQLite (dev), MySQL/PostgreSQL*     │
                                   └─────────────────────────────────────┘
```
- Flask menyajikan frontend dan API dari origin yang sama; `frontend/config.js` memakai `API_BASE = ""`.
- Cloudflare Quick Tunnel memberi HTTPS tanpa membuka port. HTTPS wajib karena browser hanya mengizinkan geolokasi di HTTPS.
- Server tidak perlu IP publik.
*Database produksi dapat dipilih melalui `DATABASE_URL`; skema menghindari fitur khusus SQLite.

## 2. Stack (default, bisa diubah lewat konfirmasi)
| Lapisan | Pilihan | Alasan |
|---|---|---|
| Frontend | HTML/CSS/JS murni, tanpa build | Ringan, mudah di-host, mudah dirawat agent |
| Backend | Python 3.11 + Flask + SQLAlchemy + Gunicorn | Cocok dengan database apa pun lewat `DATABASE_URL` |
| Database | SQLite lokal; MySQL/PostgreSQL melalui `DATABASE_URL` | Mudah dipindah saat deployment |
| Migrasi | Alembic (atau `create_all` untuk versi awal) | Aman untuk pergantian semester |
| Keamanan tambahan | Flask-Limiter, Flask-CORS, argon2/bcrypt | Batasi percobaan dan origin |
| Tunnel | cloudflared sebagai service systemd | Tidak membuka port |

## 3. Alur absen
1. Dosen/admin membuka **sesi**: pilih mata kuliah + pertemuan, server membuat **kode sesi** 6 digit dan jendela waktu (default 30 menit). Kode ditampilkan di layar kelas.
2. Mahasiswa membuka website, memilih sesi terbuka, memilih nama, dan memasukkan kode.
3. Browser mengambil lokasi (`enableHighAccuracy`), mahasiswa menggambar tanda tangan.
4. `POST /attendance`. Server memeriksa berurutan: sesi masih terbuka → kode benar → akurasi GPS ≤ `MAX_ACCURACY_M` (default 100 m) → jarak ≤ radius → belum absen (UNIQUE) → ukuran tanda tangan. Waktu dicatat dari jam **server**.
5. Hasil tampil di rekap admin; baris yang mencurigakan diberi flag.

## 4. Model data
| Tabel | Kolom utama |
|---|---|
| `terms` | id, name, class_name, meetings_per_course, is_active |
| `locations` | id, term_id, name, lat, lng, radius_m |
| `courses` | id, term_id, code, name, sks, lecturer, day, time_text, room |
| `students` | id, term_id, nim (unik, boleh kosong), name, is_active |
| `sessions` | id, course_id, meeting_no (1-18), code_hash, opens_at, closes_at, opened_by, status |
| `attendances` | id, session_id, student_id, status (hadir/izin/sakit/alpa), distance_m, accuracy_m, signature (BLOB/TEXT ≤ 60 KB), device_hash, flag, created_at |
| `admins` | id, username, password_hash, password_version, role (komti/dosen/superadmin) |
| `audit_logs` | id, admin_id, action, entity_type, entity_id, before_json, after_json, created_at |

Aturan: `UNIQUE(session_id, student_id)` dan `UNIQUE(course_id, meeting_no)` pada `sessions`. Koordinat mentah mahasiswa **tidak disimpan** secara default (cukup jarak dan akurasi), diatur flag `STORE_RAW_COORDS=false`.
Pengaturan `require_session_code` disimpan per semester pada `terms`.

Perkiraan ukuran: 5.508 absen × maksimal 60 KB ≈ 330 MB di batas atas, realistisnya sekitar 3-8 KB per tanda tangan (WebP/PNG kecil) sehingga ±15-45 MB per semester.

## 5. API (`/api/v1`)
Publik
- `GET /health`
- `GET /config` → semester, daftar mata kuliah, daftar nama mahasiswa (id + nama saja)
- `GET /sessions/open` → sesi yang sedang terbuka (tanpa kode)
- `POST /attendance` → `{session_id, student_id, code, lat, lng, accuracy, signature, device_id}`

Admin (butuh login)
- `POST /admin/login`, `POST /admin/logout`, `POST /admin/password` (ganti password sendiri)
- `GET /admin/csrf` → token CSRF untuk header `X-CSRF-Token` di setiap permintaan perubahan, termasuk login/logout
- `POST /admin/sessions`, `POST /admin/sessions/{id}/close`, `GET /admin/sessions`
- `GET /admin/rekap?course_id=`
- `PATCH /admin/attendance/{id}` (ubah status: izin/sakit/alpa/hadir) dan `POST /admin/attendance` (input manual)
- `GET /admin/attendance/{id}/signature`
- `GET /admin/export.csv?course_id=`
- CRUD `/admin/courses`, `/admin/students`, `/admin/location`
- `GET/PATCH /admin/settings` untuk pengaturan semester, termasuk kode sesi wajib
- `POST /admin/term/rollover` → salin mata kuliah, kosongkan absensi, arsipkan semester lama

Cookie sesi admin ber-HttpOnly dan SameSite=Lax. Flag Secure aktif saat request HTTPS, termasuk di belakang satu proxy tepercaya. `komti` dan `superadmin` memiliki akses penuh; `dosen` hanya dapat mengelola sesi dan membaca rekap. Login dibatasi lima kegagalan per IP setiap 15 menit. Akun dibuat melalui CLI interaktif; reset password memakai `python manage.py reset-password --username <nama>`, meminta password dua kali, dan mencatat audit tanpa password/hash. Perubahan password menaikkan `password_version`; cookie sesi menyimpan versinya dan seluruh sesi dengan versi lama ditolak. Admin dapat mengganti password sendiri melalui `POST /admin/password` (CSRF, rate limit, dan password lama wajib). Password tidak ditaruh di `.env`. `SECRET_KEY` wajib diisi dengan nilai acak minimal 32 karakter; aplikasi menolak startup jika kosong atau terlalu pendek.

Format error seragam: `{"error": "kode", "message": "teks Indonesia"}` dengan kode HTTP yang tepat.
Semua timestamp respons API adalah UTC ISO 8601 dengan akhiran `Z`. Frontend mengubahnya ke zona WIB (`Asia/Jakarta`) hanya untuk tampilan.

## 6. Keamanan dan anti-curang
- Validasi semua di server; browser hanya untuk kenyamanan.
- Kode sesi disimpan ter-hash, kedaluwarsa otomatis, dan dibatasi 5 kegagalan per perangkat serta 200 kegagalan per sesi dalam 10 menit. Saat ini penghitung rate limit disimpan di memori satu proses; pada Fase 5 akan dipindahkan ke penyimpanan bersama agar konsisten lintas worker/restart.
- Geofence + batas akurasi GPS. **GPS tetap bisa dipalsukan**, jadi kode sesi dari dosen adalah lapisan utama. Tambahan: flag jika satu `device_hash` dipakai banyak nama dalam satu sesi.
- Admin: password di-hash, cookie HttpOnly + Secure + SameSite, sesi diinvalidasi dengan `password_version`, rate limit login/perubahan password.
- CORS hanya menambahkan header untuk origin yang terdaftar di `ALLOWED_ORIGINS`; same-origin adalah default. Semua query lewat ORM. Teks dari pengguna dibuat sebagai text nodes saat dirender.
- Tanda tangan hanya bisa dilihat admin. Daftar nama publik hanya berisi nama, tanpa NIM.
- Privasi: tampilkan pemberitahuan singkat di halaman absen bahwa lokasi hanya dipakai saat absen. Sebaiknya dapat persetujuan dosen/prodi karena ada data mahasiswa.
- Backup harian (dump database) dan uji pemulihan.

## 7. Deployment
1. **Uji perangkat:** jalankan `python app.py` dari `backend/`, lalu di terminal lain `cloudflared tunnel --url http://127.0.0.1:5000`. Buka URL HTTPS Quick Tunnel pada HP.
2. Di balik tunnel, set `TRUST_PROXY=true` dan `SESSION_COOKIE_SECURE=true` agar Flask mengenali HTTPS dan cookie admin berflag Secure. Backend harus tetap hanya terikat ke loopback.
3. **Domain permanen:** pada Fase 6, buat tunnel bernama, arahkan subdomain ke service Gunicorn, dan pasang unit systemd/backup sesuai `docs/DEPLOY.md`.
4. **Database produksi:** atur `DATABASE_URL` ke MySQL/PostgreSQL dan gunakan akun database khusus dengan hak minimal.
5. Same-origin tetap dipertahankan, sehingga frontend tidak perlu di-host terpisah atau mengganti `API_BASE`.

## 8. Rencana pengembangan
- Versi awal: satu kelas (3C), satu semester.
- Berikutnya: banyak kelas (`class_name` dipindah ke tabel `classes`), izin/sakit dengan lampiran, rekap PDF, notifikasi kehadiran di bawah 75%.

## 9. Keputusan yang masih terbuka (default sementara)
| Hal | Default | Perlu konfirmasi |
|---|---|---|
| Jenis database | SQLite lokal; migrasi melalui `DATABASE_URL` | Tidak untuk pengembangan |
| Identitas mahasiswa | pilih nama; NIM hanya disimpan admin | Sudah diputuskan |
| Kode sesi dosen | wajib, dapat diubah admin per semester | Sudah diputuskan |
| Radius lokasi kelas | 200 m | Verifikasi di lapangan |
| Koordinat lokasi kelas | belum diisi | Admin perlu mengisi |
| API saat uji HP | Cloudflare Quick Tunnel | URL sementara |
| Domain permanen | belum ada; direncanakan Fase 6 | Pilih sebelum deployment |
