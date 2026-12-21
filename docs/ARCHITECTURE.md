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
| Backend | Python 3.11 + Flask + SQLAlchemy; Waitress (Windows) / Gunicorn (Linux) | Cocok dengan database apa pun lewat `DATABASE_URL`; jalankan satu proses |
| Database | SQLite lokal; MySQL/PostgreSQL melalui `DATABASE_URL` | Mudah dipindah saat deployment |
| Migrasi | Alembic (atau `create_all` untuk versi awal) | Aman untuk pergantian semester |
| Keamanan tambahan | Flask-Limiter, Flask-CORS, argon2/bcrypt | Batasi percobaan dan origin |
| Tunnel | cloudflared sebagai service systemd | Tidak membuka port |

## 3. Alur absen
1. Dosen/admin membuka **sesi**: pilih mata kuliah + pertemuan, server membuat kode cadangan 6 digit yang unik di antara sesi terbuka serta rahasia QR acak baru untuk sesi. Nomor pertemuan valid dari nilai `courses.first_meeting_no` sampai `terms.meetings_per_course`; saran memakai hari dan jam saat ini (WIB) dan dimulai dari pertemuan pertama sistem bila belum ada sesi. Admin tetap dapat mengganti saran melalui form.
2. Sesi ditampilkan dalam **Mode proyektor**. QR `/s/<token>` berisi token HMAC stateless berdasarkan ID sesi dan jendela waktu; token berlaku pada jendela sekarang dan sebelumnya. `QR_ROTATE_SECONDS=0` membuat token tidak berputar. QR tetap hitam di atas putih. Penghitung QR dan sesi serta jumlah hadir diperbarui tanpa animasi dekoratif.
3. Halaman scan mengklaim sesi secara otomatis. Tanpa QR, halaman utama hanya meminta kode 6 digit; server mencari kode di antara sesi terbuka tanpa memerlukan `session_id`. Kesalahan kode dibatasi 5 kegagalan per perangkat dan 200 kegagalan total lintas perangkat dalam 10 menit. Penghitung kode terpisah dari klaim token QR dan tidak memakai IP.
4. `POST /sessions/claim` menerbitkan tiket bertanda tangan yang berlaku selama `TICKET_MINUTES` (default 10), terikat pada sesi serta hash ID perangkat. Tiket berada hanya dalam memori halaman. Tiket dapat diperbarui otomatis saat hampir kedaluwarsa, maksimal 30 menit sejak pertama diterbitkan, selama sesi masih terbuka dan perangkat belum absen.
5. Setelah klaim berhasil, browser meminta lokasi secara otomatis dengan `watchPosition`; pemantauan berhenti saat akurasi memenuhi `MAX_ACCURACY_M` atau setelah 15 detik. Lokasi tidak diminta di beranda atau panel admin. Mahasiswa memilih/cari nama, menandatangani di kanvas, lalu mengirim dalam satu layar. Setelah sukses, hanya `student_id` disimpan lokal untuk mengingat nama; ini tidak mengubah validasi server.
6. `POST /attendance` memvalidasi sesi, tiket (bila diwajibkan), perangkat, akurasi, radius, mahasiswa, tanda tangan, dan duplikat. Maksimal `MAX_PER_DEVICE_PER_SESSION` (default 1) absensi per perangkat/sesi dihitung dari baris `attendances.device_hash` di database, sehingga tetap berlaku setelah proses dimulai ulang. Pengunci untuk mencegah dua kiriman serentak tetap berada di proses; jangan menjalankan lebih dari satu proses sebelum Fase 5. Ulang kirim untuk sesi, mahasiswa, dan hash perangkat yang sama mengembalikan hasil tersimpan; selain kombinasi persis itu tetap ditolak sebagai absen ganda. Pengaturan verifikasi yang dimatikan tetap mengizinkan alur tanpa tiket. Waktu dicatat dari jam **server**.
7. Hasil tampil di rekap admin dan Mode proyektor; proyektor menampilkan jumlah serta nama terakhir yang hadir.

## 4. Model data
| Tabel | Kolom utama |
|---|---|
| `terms` | id, name, class_name, meetings_per_course, is_active |
| `locations` | id, term_id, name, lat, lng, radius_m |
| `courses` | id, term_id, code, name, sks, lecturer, day, time_text, room, first_meeting_no (default 1) |
| `students` | id, term_id, nim (unik, boleh kosong), name, is_active |
| `sessions` | id, course_id, meeting_no (1..`terms.meetings_per_course`, tidak di bawah `courses.first_meeting_no`), code_hash, qr_secret, opens_at, closes_at, opened_by, status |
| `attendances` | id, session_id, student_id, status (hadir/izin/sakit/alpa), distance_m, accuracy_m, signature (BLOB/TEXT ≤ 60 KB), device_hash, flag, created_at |
| `admins` | id, username, password_hash, password_version, role (komti/dosen/superadmin) |
| `audit_logs` | id, admin_id, action, entity_type, entity_id, before_json, after_json, created_at |

Aturan: `UNIQUE(session_id, student_id)` dan `UNIQUE(course_id, meeting_no)` pada `sessions`. Koordinat mentah mahasiswa **tidak disimpan** secara default (cukup jarak dan akurasi), diatur flag `STORE_RAW_COORDS=false`.
Pengaturan `require_session_code` (UI: **verifikasi sesi wajib (QR atau kode)**) disimpan per semester pada `terms`. `meetings_per_course` menentukan batas nomor pertemuan dan jumlah kolom rekap/CSV; `first_meeting_no` diatur per mata kuliah dan default 1. Untuk kuliah yang pertemuan 1–11-nya telah dicatat di kertas, atur nilai ini ke 12 tanpa menghilangkan kolom 1–11 di rekap.

Perkiraan ukuran: 5.508 absen × maksimal 60 KB ≈ 330 MB di batas atas, realistisnya sekitar 3-8 KB per tanda tangan (WebP/PNG kecil) sehingga ±15-45 MB per semester.

## 5. API (`/api/v1`)
Publik
- `GET /health`
- `GET /config` → semester, daftar mata kuliah, daftar nama mahasiswa (id + nama saja), batas akurasi lokasi
- `GET /sessions/open` → sesi yang sedang terbuka (tanpa kode)
- `POST /sessions/claim` → `{token, device_id}` atau `{code, device_id}` (opsional `session_id`); balasan memuat tiket, masa berlaku, dan info sesi
- `POST /sessions/refresh` → tiket baru untuk sesi terbuka dan perangkat yang belum absen; batas 30 menit sejak penerbitan awal
- `POST /attendance` → `{session_id, student_id, ticket, lat, lng, accuracy, signature, device_id}`. `ticket` tidak diperlukan bila verifikasi sesi dimatikan.

Admin (butuh login)
- `POST /admin/login`, `POST /admin/logout`, `POST /admin/password` (ganti password sendiri)
- `GET /admin/csrf` → token CSRF untuk header `X-CSRF-Token` di setiap permintaan perubahan, termasuk login/logout
- `GET /admin/sessions/suggest` → rekomendasi mata kuliah yang jadwalnya cocok dan pertemuan berikutnya
- `POST /admin/sessions`, `POST /admin/sessions/{id}/close`, `GET /admin/sessions`
- `GET /admin/sessions/{id}/qr` dan `/status` (khusus peran admin sesi)
- `GET /admin/rekap?course_id=`
- `PATCH /admin/attendance/{id}` (ubah status: izin/sakit/alpa/hadir) dan `POST /admin/attendance` (input manual)
- `GET /admin/attendance/{id}/signature`
- `GET /admin/export.csv?course_id=`
- CRUD `/admin/courses`, `/admin/students`, `/admin/location`
- `GET/PATCH /admin/settings` untuk pengaturan semester, termasuk verifikasi sesi wajib
- `POST /admin/term/rollover` → salin mata kuliah, kosongkan absensi, arsipkan semester lama

Cookie sesi admin ber-HttpOnly dan SameSite=Lax. Flag Secure aktif saat request HTTPS, termasuk di belakang satu proxy tepercaya. `komti` dan `superadmin` memiliki akses penuh; `dosen` hanya dapat mengelola sesi dan membaca rekap. Login dibatasi lima kegagalan per IP setiap 15 menit. Akun dibuat melalui CLI interaktif; reset password memakai `python manage.py reset-password --username <nama>`, meminta password dua kali, dan mencatat audit tanpa password/hash. Perubahan password menaikkan `password_version`; cookie sesi menyimpan versinya dan seluruh sesi dengan versi lama ditolak. Admin dapat mengganti password sendiri melalui `POST /admin/password` (CSRF, rate limit, dan password lama wajib). Password tidak ditaruh di `.env`. `SECRET_KEY` wajib diisi dengan nilai acak minimal 32 karakter; aplikasi menolak startup jika kosong atau terlalu pendek.

Format error seragam: `{"error": "kode", "message": "teks Indonesia"}` dengan kode HTTP yang tepat.
Semua timestamp respons API adalah UTC ISO 8601 dengan akhiran `Z`. Frontend mengubahnya ke zona WIB (`Asia/Jakarta`) hanya untuk tampilan.

## 6. Keamanan dan anti-curang
- Validasi semua di server; browser hanya untuk kenyamanan.
- Kode sesi disimpan ter-hash, unik di antara sesi terbuka, dan percobaan klaim kode dibatasi per perangkat serta total lintas perangkat selama 10 menit. Penghitung rate limit serta pengunci pembukaan sesi berada di memori satu proses; aplikasi wajib satu proses sampai Fase 5 memindahkan penghitung ke penyimpanan bersama.
- QR memakai HMAC-SHA256 dengan `SECRET_KEY` dan `sessions.qr_secret`; rahasia sesi dibuat ulang setiap kali sesi dibuka. QR bukan pengganti geofence: **GPS tetap bisa dipalsukan**. Tiket bertanda tangan terikat pada hash perangkat, diperbarui otomatis, dan dibatasi 30 menit dari terbit awal. Nilai tiket dan kode tidak ditulis ke log.
- Pengiriman ulang absensi bersifat idempoten hanya untuk kombinasi sesi, mahasiswa, dan hash perangkat yang sudah tersimpan. Perangkat tidak dapat mengabsen mahasiswa lain pada sesi yang sama.
- HTML, CSS, JS, dan konfigurasi disajikan dari origin sendiri, memiliki ETag serta `Cache-Control` singkat. CSP membatasi skrip dan aset ke origin sendiri, style/font juga mengizinkan Google Fonts, serta melarang object, framing, dan inline script/style. Header lain: `nosniff`, `no-referrer`, dan `Permissions-Policy: geolocation=(self)`. Layer hosting/proxy dapat mengompres respons.
- Geofence + batas akurasi GPS. Tambahan: flag jika satu `device_hash` dipakai banyak nama dalam satu sesi.
- Admin: password di-hash, cookie HttpOnly + Secure + SameSite, sesi diinvalidasi dengan `password_version`, rate limit login/perubahan password.
- CORS hanya menambahkan header untuk origin yang terdaftar di `ALLOWED_ORIGINS`; same-origin adalah default. Semua query lewat ORM. Teks dari pengguna dibuat sebagai text nodes saat dirender.
- Tanda tangan hanya bisa dilihat admin. Daftar nama publik hanya berisi nama, tanpa NIM.
- Privasi: tampilkan pemberitahuan singkat di halaman absen bahwa lokasi hanya dipakai saat absen. Sebaiknya dapat persetujuan dosen/prodi karena ada data mahasiswa.
- Backup harian (dump database) dan uji pemulihan.

## 7. Deployment
1. Panduan pilot untuk Windows/Quick Tunnel dan domain stabil ada di `docs/DEPLOY.md`. Windows memakai Waitress, Linux Gunicorn `--workers 1`; aplikasi dan penghitung rate limit harus tetap satu proses sampai Fase 5.
2. Di balik tunnel, set `TRUST_PROXY=true` dan `SESSION_COOKIE_SECURE=true` agar Flask mengenali HTTPS dan cookie admin berflag Secure. Backend harus tetap hanya terikat ke loopback.
3. Untuk QR yang dipindai dari HP, buka halaman admin melalui URL tunnel/domain yang dapat dijangkau HP. `PUBLIC_BASE_URL` dapat menetapkan basis URL QR secara eksplisit; jika kosong, server memakai origin permintaan admin. Origin localhost/127.0.0.1 menampilkan peringatan di Mode proyektor dan hanya dapat dibuka di komputer itu sendiri.
4. **Domain permanen:** buat tunnel bernama, arahkan subdomain ke service Waitress/Gunicorn, dan pasang layanan otomatis serta backup sesuai `docs/DEPLOY.md`.
5. **Database produksi:** atur `DATABASE_URL` ke MySQL/PostgreSQL dan gunakan akun database khusus dengan hak minimal.
6. Same-origin tetap dipertahankan, sehingga frontend tidak perlu di-host terpisah atau mengganti `API_BASE`.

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
