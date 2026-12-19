(() => {
  "use strict";

  const API = `${window.API_BASE || ""}/api/v1`;
  const $ = (selector, root = document) => root.querySelector(selector);
  const state = {
    config: null,
    openSessions: [],
    position: null,
    deviceId: getDeviceId(),
    signed: false,
    sending: false,
    admin: null,
    csrf: "",
    adminSession: null,
    rekap: null,
    activeAdminTab: "sessions",
  };

  const messages = {
    kode_salah: "Kode sesi salah. Periksa kembali kode yang ditampilkan dosen.",
    terlalu_banyak_percobaan: "Terlalu banyak percobaan kode. Tunggu 10 menit, lalu coba lagi.",
    sesi_ditutup: "Sesi sudah ditutup atau kedaluwarsa. Minta dosen membuka sesi baru.",
    sesi_tidak_ditemukan: "Sesi tidak ditemukan. Muat ulang daftar sesi.",
    lokasi_belum_diatur: "Lokasi kelas belum diatur admin. Hubungi komti atau dosen.",
    akurasi_buruk: "Akurasi GPS belum cukup baik. Pindah ke area terbuka lalu coba lokasi lagi.",
    akurasi_tidak_valid: "Akurasi lokasi tidak valid. Coba ambil lokasi kembali.",
    lokasi_tidak_valid: "Lokasi tidak valid. Periksa izin lokasi dan coba lagi.",
    di_luar_radius: "Lokasi Anda di luar radius kelas. Pastikan berada di kampus lalu cek kembali.",
    mahasiswa_tidak_valid: "Nama mahasiswa tidak terdaftar atau sudah tidak aktif. Hubungi admin.",
    absen_ganda: "Absensi untuk sesi ini sudah tercatat. Anda tidak perlu mengirim ulang.",
    tanda_tangan_tidak_valid: "Tanda tangan tidak terbaca. Gambar ulang dengan jelas.",
    permintaan_terlalu_besar: "Data tanda tangan terlalu besar. Hapus lalu gambar tanda tangan yang lebih sederhana.",
    belum_login: "Sesi admin berakhir. Silakan login kembali.",
    csrf_tidak_valid: "Token keamanan kedaluwarsa. Muat ulang panel admin dan coba lagi.",
    akses_ditolak: "Akun Anda tidak memiliki izin untuk tindakan ini.",
    kredensial_salah: "Username atau password salah.",
  };

  function getDeviceId() {
    const key = "absensi-device-id";
    try {
      let id = localStorage.getItem(key);
      if (!id) {
        id = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        localStorage.setItem(key, id);
      }
      return id;
    } catch (_error) {
      return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    }
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const init = {
      method: options.method || "GET",
      credentials: "same-origin",
      headers,
    };
    if (options.body !== undefined) {
      headers.set("Content-Type", "application/json");
      init.body = JSON.stringify(options.body);
    }
    if (options.csrf) {
      headers.set("X-CSRF-Token", state.csrf);
    }
    let response;
    try {
      response = await fetch(API + path, init);
    } catch (_error) {
      throw { network: true, message: "Koneksi terputus. Periksa jaringan lalu coba lagi." };
    }
    const contentType = response.headers.get("Content-Type") || "";
    const data = contentType.includes("application/json") ? await response.json() : null;
    if (!response.ok) {
      if (response.status === 401 && state.admin) {
        state.csrf = "";
        setAdminState(null);
        message($("#admin-login-message"), messages.belum_login);
      }
      throw {
        status: response.status,
        code: data && data.error,
        message: data && data.message,
      };
    }
    if (options.responseType === "blob") return response.blob();
    return data;
  }

  function friendly(error) {
    if (error && error.network) return error.message;
    if (error && error.code && messages[error.code]) return messages[error.code];
    if (error && error.status === 401) return messages.belum_login;
    if (error && error.status === 403) return messages.akses_ditolak;
    if (error && error.message) return error.message;
    return "Terjadi kesalahan. Coba lagi atau hubungi admin.";
  }

  function message(element, text, type = "no") {
    element.className = `msg ${type}`;
    element.textContent = text;
    element.hidden = false;
  }

  function clearMessage(element) {
    element.className = "msg";
    element.textContent = "";
    element.hidden = true;
  }

  function setOptions(select, items, placeholder) {
    select.replaceChildren();
    if (placeholder) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = placeholder;
      select.append(option);
    }
    for (const item of items) {
      const option = document.createElement("option");
      option.value = String(item.id);
      option.textContent = item.label;
      select.append(option);
    }
  }

  function toWib(value) {
    if (!value) return "—";
    return new Intl.DateTimeFormat("id-ID", {
      timeZone: "Asia/Jakarta",
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  }

  function countdown(value) {
    const remaining = Math.max(0, Math.floor((new Date(value).getTime() - Date.now()) / 1000));
    const hours = String(Math.floor(remaining / 3600)).padStart(2, "0");
    const minutes = String(Math.floor((remaining % 3600) / 60)).padStart(2, "0");
    const seconds = String(remaining % 60).padStart(2, "0");
    return `${hours}:${minutes}:${seconds}`;
  }

  function showView(name) {
    document.querySelectorAll(".view").forEach((view) => {
      view.hidden = view.id !== `view-${name}`;
    });
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.classList.toggle("on", button.dataset.view === name);
    });
    if (name === "attend") sizeCanvas();
    if (name === "admin") openAdmin();
    window.scrollTo(0, 0);
  }

  function navigate(name) {
    if (location.hash === `#${name}`) showView(name);
    else location.hash = name;
  }

  function renderConfig() {
    const config = state.config;
    if (!config || !config.term) {
      $("#semester-label").textContent = "Semester belum disiapkan";
      $("#student-count").textContent = "0";
      $("#course-count").textContent = "0";
      return;
    }
    $("#semester-label").textContent = `${config.term.name} · Kelas ${config.term.class_name}`;
    $("#student-count").textContent = String(config.students.length);
    $("#course-count").textContent = String(config.courses.length);
    const courseOptions = config.courses.map((course) => ({
      id: course.id,
      label: `${course.name}${course.day ? ` · ${course.day}` : ""}`,
    }));
    setOptions($("#admin-course"), courseOptions, "Pilih mata kuliah");
    setOptions($("#rekap-course"), courseOptions, "Pilih mata kuliah");
    setOptions($("#student-name"), config.students.map((student) => ({
      id: student.id,
      label: student.name,
    })), "Pilih nama Anda");
    $("#session-code-field").hidden = !config.term.require_session_code;
    $("#student-empty").hidden = config.students.length > 0;
  }

  async function loadConfig() {
    try {
      state.config = await api("/config");
      renderConfig();
      await refreshOpenSessions();
    } catch (error) {
      message($("#public-message"), friendly(error));
    }
  }

  async function refreshOpenSessions() {
    try {
      const previous = $("#open-session").value;
      const result = await api("/sessions/open");
      state.openSessions = result.sessions;
      setOptions($("#open-session"), result.sessions.map((item) => ({
        id: item.id,
        label: `${item.course_name} · Pertemuan ${item.meeting_no} · tutup ${toWib(item.closes_at)} WIB`,
      })), result.sessions.length ? "Pilih sesi terbuka" : "Tidak ada sesi terbuka");
      if (result.sessions.some((item) => String(item.id) === previous)) {
        $("#open-session").value = previous;
      }
      updatePublicCountdown();
      updateSubmitState();
    } catch (error) {
      message($("#public-message"), friendly(error));
    }
  }

  function selectedPublicSession() {
    const id = Number($("#open-session").value);
    return state.openSessions.find((item) => item.id === id);
  }

  function updatePublicCountdown() {
    const selected = selectedPublicSession();
    const target = $("#public-countdown");
    if (!selected) {
      target.textContent = "Pilih sesi untuk melihat waktu penutupan.";
      return;
    }
    const remaining = new Date(selected.closes_at).getTime() - Date.now();
    if (remaining <= 0) {
      target.textContent = "Sesi berakhir. Memuat ulang daftar sesi…";
      refreshOpenSessions();
      return;
    }
    target.textContent = `Berakhir ${toWib(selected.closes_at)} WIB · sisa ${countdown(selected.closes_at)}`;
  }

  function updateSubmitState() {
    const session = selectedPublicSession();
    const hasCode = !state.config?.term?.require_session_code || /^\d{6}$/.test($("#session-code").value);
    $("#submit-attendance").disabled = state.sending || !session ||
      !$("#student-name").value || !hasCode || !state.position || !state.signed;
  }

  function locationDeniedText(error) {
    if (error.code === 1) {
      return "Izin lokasi ditolak. Android: izinkan Lokasi untuk Chrome di Setelan > Aplikasi > Chrome > Izin. iPhone: Setelan > Privasi & Keamanan > Layanan Lokasi, lalu izinkan Safari. Kembali ke halaman ini dan coba lagi.";
    }
    if (error.code === 2) return "Lokasi belum terbaca. Aktifkan GPS, pindah ke area terbuka, lalu coba lagi.";
    return "Pencarian lokasi terlalu lama. Periksa GPS dan jaringan, lalu coba lagi.";
  }

  function checkLocation() {
    const target = $("#location-status");
    state.position = null;
    updateSubmitState();
    target.className = "loc";
    target.textContent = "Mencari lokasi GPS…";
    if (!window.isSecureContext && location.hostname !== "localhost" && location.hostname !== "127.0.0.1") {
      target.className = "loc no";
      target.textContent = "Lokasi hanya berfungsi pada HTTPS. Buka situs lewat alamat HTTPS.";
      return;
    }
    if (!navigator.geolocation) {
      target.className = "loc no";
      target.textContent = "Perangkat ini tidak menyediakan layanan lokasi.";
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        state.position = {
          lat: position.coords.latitude,
          lng: position.coords.longitude,
          accuracy: position.coords.accuracy,
        };
        target.className = "loc ok";
        target.textContent = `Lokasi didapat (akurasi ±${Math.round(position.coords.accuracy)} m). Server akan memeriksa radius kelas.`;
        updateSubmitState();
      },
      (error) => {
        target.className = "loc no";
        target.textContent = locationDeniedText(error);
      },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    );
  }

  const canvas = $("#signature-pad");
  const context = canvas.getContext("2d");
  let drawing = false;

  function sizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(170 * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.fillStyle = "#fff";
    context.fillRect(0, 0, rect.width, 170);
    context.lineWidth = 2.4;
    context.lineCap = "round";
    context.lineJoin = "round";
    context.strokeStyle = "#0a0a12";
    state.signed = false;
    updateSubmitState();
  }

  function pointerPoint(event) {
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  canvas.addEventListener("pointerdown", (event) => {
    drawing = true;
    canvas.setPointerCapture(event.pointerId);
    const point = pointerPoint(event);
    context.beginPath();
    context.moveTo(point.x, point.y);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!drawing) return;
    const point = pointerPoint(event);
    context.lineTo(point.x, point.y);
    context.stroke();
    state.signed = true;
    updateSubmitState();
  });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach((eventName) => {
    canvas.addEventListener(eventName, () => { drawing = false; });
  });

  async function signatureDataUrl() {
    let scale = Math.min(1, 480 / canvas.width);
    for (let attempt = 0; attempt < 8; attempt += 1) {
      const exportCanvas = document.createElement("canvas");
      exportCanvas.width = Math.max(1, Math.round(canvas.width * scale));
      exportCanvas.height = Math.max(1, Math.round(canvas.height * scale));
      const exportContext = exportCanvas.getContext("2d");
      exportContext.fillStyle = "#fff";
      exportContext.fillRect(0, 0, exportCanvas.width, exportCanvas.height);
      exportContext.drawImage(canvas, 0, 0, exportCanvas.width, exportCanvas.height);
      const blob = await new Promise((resolve) => exportCanvas.toBlob(resolve, "image/png"));
      if (blob && blob.size <= 60 * 1024) {
        return new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => reject(new Error("Tanda tangan tidak dapat dibaca."));
          reader.readAsDataURL(blob);
        });
      }
      scale *= 0.75;
    }
    throw new Error("Ukuran tanda tangan melebihi 60 KB. Gambar ulang dengan lebih sederhana.");
  }

  $("#clear-signature").addEventListener("click", sizeCanvas);
  $("#check-location").addEventListener("click", checkLocation);
  $("#open-session").addEventListener("change", updateSubmitState);
  $("#student-name").addEventListener("change", updateSubmitState);
  $("#session-code").addEventListener("input", (event) => {
    event.target.value = event.target.value.replace(/\D/g, "").slice(0, 6);
    updateSubmitState();
  });
  $("#refresh-sessions").addEventListener("click", refreshOpenSessions);

  $("#attendance-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if ($("#submit-attendance").disabled) return;
    state.sending = true;
    $("#submit-attendance").textContent = "Mengirim…";
    updateSubmitState();
    clearMessage($("#public-message"));
    try {
      const signature = await signatureDataUrl();
      const payload = {
        session_id: Number($("#open-session").value),
        student_id: Number($("#student-name").value),
        code: $("#session-code").value,
        lat: state.position.lat,
        lng: state.position.lng,
        accuracy: state.position.accuracy,
        signature,
        device_id: state.deviceId,
      };
      const result = await api("/attendance", { method: "POST", body: payload });
      message($("#public-message"), `Absensi tercatat pukul ${toWib(result.created_at)} WIB. Terima kasih.`, "ok");
      state.position = null;
      sizeCanvas();
      $("#session-code").value = "";
      $("#location-status").className = "loc";
      $("#location-status").textContent = "Lokasi perlu dicek kembali untuk pengiriman berikutnya.";
      await refreshOpenSessions();
    } catch (error) {
      message($("#public-message"), friendly(error));
    } finally {
      state.sending = false;
      $("#submit-attendance").textContent = "Kirim absensi";
      updateSubmitState();
    }
  });

  function populateAdminCourseSelects() {
    if (!state.config) return;
    const options = state.config.courses.map((course) => ({ id: course.id, label: course.name }));
    setOptions($("#admin-course"), options, "Pilih mata kuliah");
    setOptions($("#rekap-course"), options, "Pilih mata kuliah");
  }

  function setAdminState(admin) {
    state.admin = admin;
    $("#admin-login").hidden = Boolean(admin);
    $("#admin-workspace").hidden = !admin;
    $("#admin-password-form").hidden = true;
    $("#admin-who").textContent = admin ? `${admin.username} · ${admin.role}` : "";
    $("#admin-manage-tab").hidden = !admin || !["komti", "superadmin"].includes(admin.role);
    if (admin) {
      populateAdminCourseSelects();
      selectAdminTab("sessions");
      loadAdminSessions();
    }
  }

  async function openAdmin() {
    try {
      const response = await api("/admin/me");
      setAdminState(response.admin);
      state.csrf = (await api("/admin/csrf")).csrf_token;
    } catch (error) {
      if (error.status === 401) {
        setAdminState(null);
        return;
      }
      message($("#admin-login-message"), friendly(error));
    }
  }

  $("#admin-login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    clearMessage($("#admin-login-message"));
    const button = $("#admin-login-submit");
    button.disabled = true;
    try {
      state.csrf = (await api("/admin/csrf")).csrf_token;
      const result = await api("/admin/login", {
        method: "POST",
        csrf: true,
        body: {
          username: $("#admin-username").value,
          password: $("#admin-password").value,
        },
      });
      $("#admin-password").value = "";
      state.csrf = (await api("/admin/csrf")).csrf_token;
      setAdminState(result.admin);
      message($("#admin-login-message"), "Login berhasil.", "ok");
    } catch (error) {
      message($("#admin-login-message"), friendly(error));
    } finally {
      button.disabled = false;
    }
  });

  $("#admin-logout").addEventListener("click", async () => {
    try {
      await api("/admin/logout", { method: "POST", csrf: true });
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
    state.csrf = "";
    setAdminState(null);
  });

  $("#admin-change-password-open").addEventListener("click", () => {
    $("#admin-password-form").hidden = false;
    $("#admin-current-password").focus();
  });
  $("#admin-change-password-cancel").addEventListener("click", () => {
    $("#admin-password-form").reset();
    $("#admin-password-form").hidden = true;
    clearMessage($("#admin-password-message"));
  });
  $("#admin-password-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const currentPassword = $("#admin-current-password").value;
    const newPassword = $("#admin-new-password").value;
    if (newPassword !== $("#admin-confirm-password").value) {
      message($("#admin-password-message"), "Konfirmasi password baru tidak cocok.");
      return;
    }
    const button = $("#admin-change-password-submit");
    button.disabled = true;
    clearMessage($("#admin-password-message"));
    try {
      const result = await api("/admin/password", {
        method: "POST",
        csrf: true,
        body: { current_password: currentPassword, new_password: newPassword },
      });
      $("#admin-password-form").reset();
      message($("#admin-password-message"), result.message, "ok");
    } catch (error) {
      message($("#admin-password-message"), friendly(error));
    } finally {
      button.disabled = false;
    }
  });

  function selectAdminTab(name) {
    state.activeAdminTab = name;
    document.querySelectorAll("[data-admin-tab]").forEach((button) => {
      button.classList.toggle("on", button.dataset.adminTab === name);
    });
    document.querySelectorAll(".admin-panel").forEach((panel) => {
      panel.hidden = panel.id !== `admin-panel-${name}`;
    });
    if (name === "sessions") loadAdminSessions();
    if (name === "rekap") loadRekap();
    if (name === "manage") loadManagement();
  }

  document.querySelectorAll("[data-admin-tab]").forEach((button) => {
    button.addEventListener("click", () => selectAdminTab(button.dataset.adminTab));
  });

  async function loadAdminSessions() {
    if (!state.admin) return;
    try {
      const result = await api("/admin/sessions");
      const host = $("#admin-session-list");
      host.replaceChildren();
      if (!result.sessions.length) {
        host.textContent = "Belum ada sesi.";
        return;
      }
      for (const item of result.sessions) {
        const row = document.createElement("div");
        row.className = "session-row";
        const title = document.createElement("strong");
        title.textContent = `${item.course_name} · Pertemuan ${item.meeting_no}`;
        const details = document.createElement("span");
        details.textContent = `${item.status === "open" ? "Terbuka" : "Ditutup"} · ${toWib(item.opens_at)}–${toWib(item.closes_at)} WIB`;
        row.append(title, details);
        host.append(row);
      }
    } catch (error) {
      message($("#admin-message"), friendly(error));
      if (error.status === 401) setAdminState(null);
    }
  }

  function updateAdminCountdown() {
    const active = state.adminSession;
    if (!active) return;
    const remaining = new Date(active.closes_at).getTime() - Date.now();
    $("#admin-session-countdown").textContent = remaining > 0
      ? `Berakhir ${toWib(active.closes_at)} WIB · sisa ${countdown(active.closes_at)}`
      : "Sesi kedaluwarsa.";
    if (remaining <= 0) $("#close-admin-session").disabled = true;
  }

  $("#admin-session-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    clearMessage($("#admin-message"));
    $("#session-code-once").hidden = true;
    const button = $("#open-admin-session");
    button.disabled = true;
    try {
      const result = await api("/admin/sessions", {
        method: "POST",
        csrf: true,
        body: {
          course_id: Number($("#admin-course").value),
          meeting_no: Number($("#admin-meeting").value),
          duration_min: Number($("#admin-duration").value || 30),
        },
      });
      state.adminSession = result;
      $("#session-code-value").textContent = result.code;
      $("#session-code-once").hidden = false;
      $("#close-admin-session").disabled = false;
      updateAdminCountdown();
      await loadAdminSessions();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    } finally {
      button.disabled = false;
    }
  });

  $("#close-admin-session").addEventListener("click", async () => {
    if (!state.adminSession) return;
    try {
      await api(`/admin/sessions/${state.adminSession.id}/close`, { method: "POST", csrf: true });
      state.adminSession = null;
      $("#session-code-once").hidden = true;
      $("#admin-session-countdown").textContent = "Sesi ditutup.";
      $("#close-admin-session").disabled = true;
      await loadAdminSessions();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  function statusSelect(student, meeting, status) {
    const select = document.createElement("select");
    select.className = "status-select";
    select.setAttribute("aria-label", `${student.name}, pertemuan ${meeting}`);
    select.dataset.studentId = String(student.student_id);
    select.dataset.meeting = String(meeting);
    for (const [value, label] of [["", "—"], ["hadir", "Hadir"], ["izin", "Izin"], ["sakit", "Sakit"], ["alpa", "Alpa"]]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.append(option);
    }
    select.value = status || "";
    return select;
  }

  async function loadRekap() {
    if (!state.admin || !$("#rekap-course").value) {
      $("#admin-rekap-table").replaceChildren();
      return;
    }
    try {
      const result = await api(`/admin/rekap?course_id=${encodeURIComponent($("#rekap-course").value)}`);
      state.rekap = result;
      renderRekap(result);
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  }

  function renderRekap(result) {
    const table = $("#admin-rekap-table");
    table.replaceChildren();
    const head = document.createElement("tr");
    for (const label of ["Mahasiswa", ...result.meetings.map((meeting) => `P${meeting}`), "Hadir", "%"]) {
      const cell = document.createElement("th");
      cell.textContent = label;
      head.append(cell);
    }
    table.append(head);
    for (const student of result.students) {
      const row = document.createElement("tr");
      const name = document.createElement("td");
      name.textContent = student.name;
      row.append(name);
      for (const meeting of result.meetings) {
        const cell = document.createElement("td");
        const meetingKey = String(meeting);
        cell.append(statusSelect(student, meeting, student.attendance[meetingKey]));
        if (student.attendance_ids[meetingKey] && student.signature_available[meetingKey]) {
          const signatureButton = document.createElement("button");
          signatureButton.type = "button";
          signatureButton.className = "signature-link";
          signatureButton.textContent = "TTD";
          signatureButton.dataset.attendanceId = String(student.attendance_ids[meetingKey]);
          signatureButton.setAttribute("aria-label", `Lihat tanda tangan ${student.name} pertemuan ${meeting}`);
          cell.append(signatureButton);
        }
        row.append(cell);
      }
      const present = document.createElement("td");
      present.textContent = String(student.total_hadir);
      const percent = document.createElement("td");
      percent.textContent = `${student.percentage}%`;
      row.append(present, percent);
      table.append(row);
    }
  }

  $("#rekap-course").addEventListener("change", loadRekap);
  $("#admin-rekap-table").addEventListener("change", async (event) => {
    const select = event.target.closest(".status-select");
    if (!select || !select.value || !state.rekap) return;
    const student = state.rekap.students.find((item) => item.student_id === Number(select.dataset.studentId));
    const meeting = select.dataset.meeting;
    const attendanceId = student.attendance_ids[meeting];
    const sessionId = student.session_ids[meeting];
    try {
      if (attendanceId) {
        await api(`/admin/attendance/${attendanceId}`, {
          method: "PATCH",
          csrf: true,
          body: { status: select.value },
        });
      } else if (sessionId) {
        await api("/admin/attendance", {
          method: "POST",
          csrf: true,
          body: { session_id: sessionId, student_id: student.student_id, status: select.value },
        });
      } else {
        message($("#admin-message"), "Buka sesi pertemuan ini sebelum memasukkan status manual.");
        await loadRekap();
        return;
      }
      await loadRekap();
    } catch (error) {
      message($("#admin-message"), friendly(error));
      await loadRekap();
    }
  });

  $("#admin-rekap-table").addEventListener("click", async (event) => {
    const button = event.target.closest(".signature-link");
    if (!button) return;
    try {
      const blob = await api(`/admin/attendance/${button.dataset.attendanceId}/signature`, { responseType: "blob" });
      const url = URL.createObjectURL(blob);
      $("#signature-image").src = url;
      $("#signature-dialog").showModal();
      $("#signature-dialog").dataset.objectUrl = url;
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  $("#close-signature").addEventListener("click", () => $("#signature-dialog").close());
  $("#signature-dialog").addEventListener("close", () => {
    const url = $("#signature-dialog").dataset.objectUrl;
    if (url) URL.revokeObjectURL(url);
    $("#signature-image").removeAttribute("src");
  });

  $("#download-csv").addEventListener("click", async () => {
    const courseId = $("#rekap-course").value;
    if (!courseId) return;
    try {
      const blob = await api(`/admin/export.csv?course_id=${encodeURIComponent(courseId)}`, { responseType: "blob" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `rekap-${courseId}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  async function loadManagement() {
    if (!state.admin || !["komti", "superadmin"].includes(state.admin.role)) return;
    try {
      const [courseResult, studentResult, locationResult, settings] = await Promise.all([
        api("/admin/courses"),
        api("/admin/students"),
        api("/admin/location"),
        api("/admin/settings"),
      ]);
      renderCourses(courseResult.courses);
      renderStudents(studentResult.students);
      fillLocation(locationResult.location);
      $("#setting-require-code").checked = settings.require_session_code;
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  }

  function renderCourses(courses) {
    const host = $("#course-list");
    host.replaceChildren();
    for (const course of courses) {
      const row = document.createElement("div");
      row.className = "manage-row";
      const title = document.createElement("span");
      title.textContent = `${course.name}${course.code ? ` (${course.code})` : ""}`;
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "button secondary small";
      edit.textContent = "Ubah";
      edit.addEventListener("click", () => {
        $("#course-id").value = course.id;
        $("#course-code").value = course.code || "";
        $("#course-name").value = course.name;
        $("#course-sks").value = course.sks || "";
        $("#course-lecturer").value = course.lecturer || "";
        $("#course-day").value = course.day || "";
        $("#course-time").value = course.time || "";
        $("#course-room").value = course.room || "";
        $("#course-save").textContent = "Simpan perubahan";
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "button danger small";
      remove.textContent = "Hapus";
      remove.addEventListener("click", async () => {
        if (!confirm(`Hapus mata kuliah “${course.name}”?`)) return;
        try {
          await api(`/admin/courses/${course.id}`, { method: "DELETE", csrf: true });
          await loadManagement();
          await loadConfig();
        } catch (error) {
          message($("#admin-message"), friendly(error));
        }
      });
      row.append(title, edit, remove);
      host.append(row);
    }
  }

  $("#course-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = $("#course-id").value;
    const body = {
      code: $("#course-code").value.trim() || null,
      name: $("#course-name").value.trim(),
      sks: $("#course-sks").value ? Number($("#course-sks").value) : null,
      lecturer: $("#course-lecturer").value.trim() || null,
      day: $("#course-day").value.trim() || null,
      time: $("#course-time").value.trim() || null,
      room: $("#course-room").value.trim() || null,
    };
    try {
      await api(id ? `/admin/courses/${id}` : "/admin/courses", {
        method: id ? "PATCH" : "POST",
        csrf: true,
        body,
      });
      resetCourseForm();
      await loadManagement();
      await loadConfig();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  function resetCourseForm() {
    $("#course-form").reset();
    $("#course-id").value = "";
    $("#course-save").textContent = "Tambah mata kuliah";
  }
  $("#course-cancel").addEventListener("click", resetCourseForm);

  function renderStudents(students) {
    const host = $("#student-list");
    host.replaceChildren();
    for (const student of students) {
      const row = document.createElement("div");
      row.className = "manage-row";
      const title = document.createElement("span");
      title.textContent = `${student.name}${student.nim ? ` · ${student.nim}` : ""} · ${student.is_active ? "Aktif" : "Nonaktif"}`;
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "button secondary small";
      toggle.textContent = student.is_active ? "Nonaktifkan" : "Aktifkan";
      toggle.addEventListener("click", async () => {
        try {
          await api(`/admin/students/${student.id}`, {
            method: "PATCH",
            csrf: true,
            body: { is_active: !student.is_active },
          });
          await loadManagement();
          await loadConfig();
        } catch (error) {
          message($("#admin-message"), friendly(error));
        }
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "button danger small";
      remove.textContent = "Hapus";
      remove.addEventListener("click", async () => {
        if (!confirm(`Hapus mahasiswa “${student.name}”?`)) return;
        try {
          await api(`/admin/students/${student.id}`, { method: "DELETE", csrf: true });
          await loadManagement();
          await loadConfig();
        } catch (error) {
          message($("#admin-message"), friendly(error));
        }
      });
      row.append(title, toggle, remove);
      host.append(row);
    }
  }

  $("#student-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("/admin/students", {
        method: "POST",
        csrf: true,
        body: {
          name: $("#new-student-name").value.trim(),
          nim: $("#new-student-nim").value.trim() || null,
        },
      });
      $("#student-form").reset();
      await loadManagement();
      await loadConfig();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  $("#bulk-students").addEventListener("submit", async (event) => {
    event.preventDefault();
    const names = $("#student-lines").value.split(/\r?\n/).map((name) => name.trim()).filter(Boolean);
    if (!names.length) return;
    let added = 0;
    let skipped = 0;
    for (const name of names) {
      try {
        await api("/admin/students", { method: "POST", csrf: true, body: { name } });
        added += 1;
      } catch (error) {
        if (error.code === "mahasiswa_duplikat") skipped += 1;
        else {
          message($("#admin-message"), friendly(error));
          return;
        }
      }
    }
    $("#student-lines").value = "";
    message($("#admin-message"), `Daftar diproses: ${added} ditambahkan, ${skipped} duplikat dilewati.`, "ok");
    await loadManagement();
    await loadConfig();
  });

  function fillLocation(locationData) {
    $("#location-id").value = locationData ? locationData.id : "";
    $("#location-name").value = locationData ? locationData.name : "Ruang kelas FH UMPR";
    $("#location-lat").value = locationData && locationData.lat !== null ? locationData.lat : "";
    $("#location-lng").value = locationData && locationData.lng !== null ? locationData.lng : "";
    $("#location-radius").value = locationData ? locationData.radius_m : 200;
  }

  $("#use-current-location").addEventListener("click", () => {
    if (!navigator.geolocation) {
      message($("#admin-message"), "Perangkat ini tidak menyediakan lokasi.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        $("#location-lat").value = position.coords.latitude.toFixed(7);
        $("#location-lng").value = position.coords.longitude.toFixed(7);
      },
      (error) => message($("#admin-message"), locationDeniedText(error)),
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    );
  });

  $("#location-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = $("#location-id").value;
    const body = {
      name: $("#location-name").value.trim(),
      lat: $("#location-lat").value ? Number($("#location-lat").value) : null,
      lng: $("#location-lng").value ? Number($("#location-lng").value) : null,
      radius_m: Number($("#location-radius").value || 200),
    };
    try {
      await api(id ? `/admin/location/${id}` : "/admin/location", {
        method: id ? "PATCH" : "POST",
        csrf: true,
        body,
      });
      message($("#admin-message"), "Lokasi tersimpan.", "ok");
      await loadConfig();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  $("#setting-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("/admin/settings", {
        method: "PATCH",
        csrf: true,
        body: { require_session_code: $("#setting-require-code").checked },
      });
      if (state.config && state.config.term) {
        state.config.term.require_session_code = $("#setting-require-code").checked;
        $("#session-code-field").hidden = !$("#setting-require-code").checked;
      }
      message($("#admin-message"), "Pengaturan tersimpan.", "ok");
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  });

  $("#theme-toggle").addEventListener("click", () => {
    const root = document.documentElement;
    const dark = root.dataset.theme === "dark" ||
      (!root.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
    root.dataset.theme = dark ? "light" : "dark";
  });
  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", () => navigate(button.dataset.view));
  });
  document.querySelectorAll("[data-go]").forEach((button) => {
    button.addEventListener("click", () => navigate(button.dataset.go));
  });
  $("#admin-link").addEventListener("click", (event) => {
    event.preventDefault();
    navigate("admin");
  });
  window.addEventListener("hashchange", () => showView(location.hash.slice(1) || "home"));
  window.addEventListener("resize", () => {
    if (!state.signed && !$("#view-attend").hidden) sizeCanvas();
  });

  setInterval(updatePublicCountdown, 1000);
  setInterval(updateAdminCountdown, 1000);
  setInterval(() => {
    if (location.hash === "#attend") refreshOpenSessions();
  }, 30000);
  loadConfig();
  showView(location.hash.slice(1) || "home");
})();
