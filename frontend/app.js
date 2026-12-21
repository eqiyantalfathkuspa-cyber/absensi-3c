(() => {
  "use strict";

  const API = `${window.API_BASE || ""}/api/v1`;
  const $ = (selector, root = document) => root.querySelector(selector);
  const pageOpenedAt = performance.now();
  const debugTimer = window.DEBUG === true || new URLSearchParams(location.search).get("debug") === "1";
  let scannedToken = location.pathname.match(/^\/s\/([^/]+)$/)?.[1] || null;
  const scanFlow = Boolean(scannedToken);
  if (scannedToken) {
    document.body.classList.add("scan-flow");
    history.replaceState(null, "", `${location.origin}/#attend`);
  }
  const state = {
    config: null,
    openSessions: [],
    sessionId: null,
    sessionInfo: null,
    selectedStudentId: null,
    studentPickerOpen: false,
    position: null,
    locationWatchId: null,
    locationTimeout: null,
    refreshingOpenSessions: false,
    deviceId: getDeviceId(),
    signed: false,
    signatureLength: 0,
    canvasSized: false,
    sending: false,
    admin: null,
    csrf: "",
    adminSession: null,
    sessionSuggestion: null,
    editingSessionSuggestion: false,
    ticket: null,
    ticketExpiresAt: 0,
    nextTicketRefreshAt: 0,
    refreshingTicket: false,
    pendingAttendancePayload: null,
    projectorInterval: null,
    projectorObjectUrl: null,
    projectorRefreshAt: 0,
    projectorStatusAt: 0,
    projectorQrLoading: false,
    rekap: null,
    activeAdminTab: "sessions",
  };

  const messages = {
    kode_salah: "Kode sesi salah. Periksa kembali kode yang ditampilkan dosen.",
    terlalu_banyak_percobaan: "Terlalu banyak percobaan kode. Tunggu 10 menit, lalu coba lagi.",
    sesi_belum_dibuka: "Sesi belum dibuka admin. Tunggu sampai QR sesi ditampilkan.",
    sesi_ditutup: "Sesi sudah ditutup atau kedaluwarsa. Minta admin membuka sesi baru.",
    sesi_tidak_ditemukan: "Sesi tidak ditemukan. Muat ulang daftar sesi.",
    qr_kedaluwarsa: "QR kedaluwarsa. Pindai QR terbaru atau masukkan kode cadangan 6 digit.",
    qr_tidak_valid: "QR tidak valid. Pindai ulang QR sesi atau masukkan kode cadangan.",
    tiket_diperlukan: "Verifikasi sesi diperlukan. Pindai QR atau masukkan kode sesi terlebih dahulu.",
    tiket_kedaluwarsa: "Verifikasi sesi kedaluwarsa. Pindai QR atau masukkan kode lagi.",
    tiket_tidak_valid: "Verifikasi sesi tidak valid. Pindai QR atau masukkan kode lagi.",
    tiket_sesi_tidak_cocok: "Verifikasi ini untuk sesi yang berbeda. Verifikasi sesi yang dipilih.",
    tiket_perangkat_tidak_cocok: "Verifikasi ini dibuat di perangkat lain. Pindai QR kembali.",
    tiket_sudah_dipakai: "Absensi dari perangkat ini sudah tercatat. Hubungi admin jika perlu bantuan.",
    batas_perangkat: "Perangkat ini sudah digunakan untuk absen pada sesi ini. Hubungi admin untuk input manual.",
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
    if (name === "attend" && !state.sessionId && !scanFlow) {
      $("#session-code-field").hidden = false;
      $("#attendance-form").hidden = true;
    }
    if (name === "attend" && !state.canvasSized) sizeCanvas();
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
      $("#home-session-info").textContent = "Semester belum disiapkan.";
      return;
    }
    $("#semester-label").textContent = `${config.term.name} · Kelas ${config.term.class_name}`;
    $("#student-count").textContent = String(config.students.length);
    $("#course-count").textContent = String(config.courses.length);
    $("#course-first-meeting").max = String(config.term.meetings_per_course);
    $("#admin-meeting").max = String(config.term.meetings_per_course);
    const courseOptions = config.courses.map((course) => ({
      id: course.id,
      label: `${course.name}${course.day ? ` · ${course.day}` : ""}`,
    }));
    setOptions($("#admin-course"), courseOptions, "Pilih mata kuliah");
    setOptions($("#rekap-course"), courseOptions, "Pilih mata kuliah");
    configureMeetingRange();
    $("#student-empty").hidden = config.students.length > 0;
    try {
      const rememberedId = Number(localStorage.getItem("absensi-student-id"));
      if (config.students.some((student) => student.id === rememberedId)) {
        state.selectedStudentId = rememberedId;
      }
    } catch (_error) {
      state.selectedStudentId = null;
    }
    renderAttendanceStudents();
  }

  function configureMeetingRange() {
    const config = state.config;
    if (!config || !config.term) return;
    const selectedCourse = config.courses.find(
      (course) => course.id === Number($("#admin-course").value),
    );
    const minimum = selectedCourse ? selectedCourse.first_meeting_no : 1;
    const maximum = config.term.meetings_per_course;
    const input = $("#admin-meeting");
    input.min = String(minimum);
    input.max = String(maximum);
    const current = Number(input.value);
    if (current < minimum || current > maximum) input.value = String(minimum);
  }

  async function loadConfig() {
    try {
      state.config = await api("/config");
      renderConfig();
      await refreshOpenSessions();
      if (scannedToken) {
        showView("attend");
        const token = scannedToken;
        scannedToken = null;
        await claimSession(token);
      }
    } catch (error) {
      message(scanFlow ? $("#session-claim-message") : $("#home-code-message"), friendly(error));
    }
  }

  async function refreshOpenSessions() {
    if (state.refreshingOpenSessions) return;
    state.refreshingOpenSessions = true;
    try {
      const result = await api("/sessions/open");
      state.openSessions = result.sessions;
      updatePublicCountdown();
    } catch (error) {
      message($("#home-code-message"), friendly(error));
    } finally {
      state.refreshingOpenSessions = false;
    }
  }

  function updatePublicCountdown() {
    const target = $("#home-session-info");
    if (!target) return;
    if (state.openSessions.length === 1) {
      const [session] = state.openSessions;
      const remaining = new Date(session.closes_at).getTime() - Date.now();
      if (remaining <= 0) {
        target.textContent = "Sesi berakhir. Memuat ulang…";
        state.openSessions = [];
        refreshOpenSessions();
        return;
      }
      target.textContent =
        `${session.course_name} · Pertemuan ${session.meeting_no} · tutup ${toWib(session.closes_at)} WIB`;
      return;
    }
    target.textContent = state.openSessions.length
      ? `Ada ${state.openSessions.length} sesi terbuka. Masukkan kode yang ditampilkan admin.`
      : "Belum ada sesi terbuka. Masukkan kode setelah admin membuka sesi.";
  }

  function updateSubmitState() {
    const hasVerification = !state.config?.term?.require_session_code || Boolean(state.ticket);
    const maxAccuracy = state.config?.max_accuracy_m || 100;
    $("#submit-attendance").disabled = state.sending || !state.sessionId ||
      !state.selectedStudentId || !hasVerification || !state.position ||
      state.position.accuracy > maxAccuracy || !state.signed;
  }

  function locationDeniedText(error) {
    const embeddedBrowser = /FBAN|FBAV|Instagram|Line\/|Telegram|WhatsApp|Messenger/i.test(navigator.userAgent);
    const browserHint = embeddedBrowser
      ? " Jika dibuka dari aplikasi lain, salin tautan lalu buka di Chrome atau Safari."
      : "";
    if (error.code === 1) {
      return "Izin lokasi ditolak. Android: izinkan Lokasi untuk Chrome di Setelan > Aplikasi > Chrome > Izin. iPhone: Setelan > Privasi & Keamanan > Layanan Lokasi, lalu izinkan Safari. Kembali ke halaman ini dan coba lagi." + browserHint;
    }
    if (error.code === 2) return "Lokasi belum terbaca. Aktifkan GPS, pindah ke area terbuka, lalu coba lagi." + browserHint;
    return "Pencarian lokasi terlalu lama. Periksa GPS dan jaringan, lalu coba lagi." + browserHint;
  }

  const MAX_LOCATION_WAIT_MS = 15000;
  const MIN_SIGNATURE_STROKE_LENGTH = 40;

  function stopLocationWatch() {
    if (state.locationWatchId !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(state.locationWatchId);
    }
    if (state.locationTimeout) clearTimeout(state.locationTimeout);
    state.locationWatchId = null;
    state.locationTimeout = null;
  }

  function locationFailure(text) {
    stopLocationWatch();
    state.position = null;
    const target = $("#location-status");
    target.className = "loc no";
    target.textContent = text;
    $("#retry-location").hidden = false;
    updateSubmitState();
  }

  function checkLocation() {
    if (!state.sessionId || (!state.ticket && state.config?.term?.require_session_code)) return;
    stopLocationWatch();
    const target = $("#location-status");
    state.position = null;
    state.pendingAttendancePayload = null;
    $("#retry-location").hidden = true;
    updateSubmitState();
    target.className = "loc";
    target.textContent = "Mencari lokasi GPS…";
    if (!window.isSecureContext && location.hostname !== "localhost" && location.hostname !== "127.0.0.1") {
      locationFailure("Lokasi hanya berfungsi pada HTTPS. Buka situs lewat alamat HTTPS.");
      return;
    }
    if (!navigator.geolocation) {
      locationFailure("Perangkat ini tidak menyediakan layanan lokasi.");
      return;
    }
    let latestAccuracy = null;
    state.locationWatchId = navigator.geolocation.watchPosition(
      (position) => {
        state.position = {
          lat: position.coords.latitude,
          lng: position.coords.longitude,
          accuracy: position.coords.accuracy,
        };
        latestAccuracy = position.coords.accuracy;
        const maxAccuracy = state.config?.max_accuracy_m || 100;
        if (latestAccuracy <= maxAccuracy) {
          stopLocationWatch();
          target.className = "loc ok";
          target.textContent = `Lokasi siap · akurasi ±${Math.round(latestAccuracy)} m`;
          $("#retry-location").hidden = true;
          updateSubmitState();
        } else {
          target.className = "loc";
          target.textContent = `Mencari akurasi lebih baik · saat ini ±${Math.round(latestAccuracy)} m`;
          updateSubmitState();
        }
      },
      (error) => {
        locationFailure(locationDeniedText(error));
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: MAX_LOCATION_WAIT_MS },
    );
    state.locationTimeout = setTimeout(() => {
      const maxAccuracy = state.config?.max_accuracy_m || 100;
      const text = latestAccuracy !== null && latestAccuracy > maxAccuracy
        ? `Akurasi ±${Math.round(latestAccuracy)} m belum cukup. Coba lagi di area terbuka.`
        : "Pencarian lokasi memakan waktu terlalu lama. Coba lagi.";
      locationFailure(text);
    }, MAX_LOCATION_WAIT_MS);
  }

  const canvas = $("#signature-pad");
  const context = canvas.getContext("2d");
  let drawing = false;
  let lastPoint = null;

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
    state.signatureLength = 0;
    state.pendingAttendancePayload = null;
    state.canvasSized = true;
    updateSubmitState();
  }

  function pointerPoint(event) {
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  canvas.addEventListener("pointerdown", (event) => {
    drawing = true;
    canvas.setPointerCapture(event.pointerId);
    lastPoint = pointerPoint(event);
    context.beginPath();
    context.moveTo(lastPoint.x, lastPoint.y);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!drawing) return;
    const point = pointerPoint(event);
    context.lineTo(point.x, point.y);
    context.stroke();
    state.signatureLength += Math.hypot(point.x - lastPoint.x, point.y - lastPoint.y);
    lastPoint = point;
    state.signed = state.signatureLength >= MIN_SIGNATURE_STROKE_LENGTH;
    if (state.signed) state.pendingAttendancePayload = null;
    updateSubmitState();
  });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach((eventName) => {
    canvas.addEventListener(eventName, () => { drawing = false; lastPoint = null; });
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
  $("#retry-location").addEventListener("click", checkLocation);
  $("#home-session-code").addEventListener("input", (event) => {
    event.target.value = event.target.value.replace(/\D/g, "").slice(0, 6);
  });
  $("#session-code-fallback").addEventListener("input", (event) => {
    event.target.value = event.target.value.replace(/\D/g, "").slice(0, 6);
  });

  function renderAttendanceStudents() {
    const config = state.config;
    const host = $("#attendance-student-list");
    const search = $("#student-search");
    if (!host || !search || !config) return;
    const students = config.students || [];
    const selected = students.find((student) => student.id === state.selectedStudentId);
    const remembered = selected && (() => {
      try {
        return localStorage.getItem("absensi-student-id") === String(selected.id);
      } catch (_error) {
        return false;
      }
    })();
    const reminder = $("#remembered-student");
    reminder.replaceChildren();
    if (remembered && !state.studentPickerOpen) {
      reminder.append(document.createTextNode(`Halo, ${selected.name} · `));
      const change = document.createElement("button");
      change.type = "button";
      change.className = "button secondary small";
      change.textContent = "Bukan saya?";
      change.addEventListener("click", () => {
        state.selectedStudentId = null;
        state.studentPickerOpen = true;
        state.pendingAttendancePayload = null;
        renderAttendanceStudents();
        updateSubmitState();
      });
      reminder.append(change);
      reminder.hidden = false;
      search.hidden = true;
      host.hidden = true;
      return;
    }
    reminder.hidden = true;
    search.hidden = false;
    host.hidden = false;
    const query = search.value.trim().toLocaleLowerCase("id-ID");
    host.replaceChildren();
    const visibleStudents = students.filter((student) =>
      student.name.toLocaleLowerCase("id-ID").includes(query),
    );
    for (const student of visibleStudents) {
      const choice = document.createElement("button");
      choice.type = "button";
      choice.className = "student-choice";
      choice.textContent = student.name;
      choice.setAttribute("aria-pressed", String(student.id === state.selectedStudentId));
      choice.addEventListener("click", () => {
        state.selectedStudentId = student.id;
        state.studentPickerOpen = false;
        state.pendingAttendancePayload = null;
        renderAttendanceStudents();
        updateSubmitState();
      });
      host.append(choice);
    }
    $("#student-empty").hidden = visibleStudents.length > 0;
    $("#student-empty").textContent = students.length
      ? "Tidak ada nama yang cocok."
      : "Daftar mahasiswa belum tersedia. Hubungi admin kelas.";
  }

  $("#student-search").addEventListener("input", renderAttendanceStudents);

  async function claimSession(token = null, codeInput = null, button = null, errorTarget = null) {
    const input = codeInput || $("#home-session-code");
    const target = errorTarget || (token ? $("#session-claim-message") : $("#home-code-message"));
    if (button) button.disabled = true;
    clearMessage(target);
    try {
      const body = token
        ? { token, device_id: state.deviceId }
        : { code: input.value.trim(), device_id: state.deviceId };
      const result = await api("/sessions/claim", { method: "POST", body });
      state.ticket = result.ticket;
      state.ticketExpiresAt = Date.now() + result.ticket_expires_in * 1000;
      state.nextTicketRefreshAt = state.ticketExpiresAt - 60000;
      state.sessionId = result.session.id;
      state.sessionInfo = result.session;
      state.pendingAttendancePayload = null;
      $("#claimed-session-details").textContent =
        `${result.session.course_name} · Pertemuan ${result.session.meeting_no} · sesi tutup ${toWib(result.session.closes_at)} WIB`;
      $("#claimed-session-details").hidden = false;
      $("#session-code-field").hidden = true;
      $("#attendance-form").hidden = false;
      $("#session-code-fallback").value = "";
      clearMessage($("#session-claim-message"));
      if (!token) input.value = "";
      showView("attend");
      if (!state.canvasSized) sizeCanvas();
      renderAttendanceStudents();
      checkLocation();
      updateSubmitState();
    } catch (error) {
      state.ticket = null;
      state.ticketExpiresAt = 0;
      if (token) {
        $("#session-code-field").hidden = false;
        message($("#session-claim-message"), friendly(error));
      } else {
        message(target, friendly(error));
      }
      updateSubmitState();
    } finally {
      if (button) button.disabled = false;
    }
  }

  $("#home-code-form").addEventListener("submit", (event) => {
    event.preventDefault();
    claimSession(null, $("#home-session-code"), $("#home-claim-session"), $("#home-code-message"));
  });
  $("#claim-session").addEventListener("click", () => {
    claimSession(
      null,
      $("#session-code-fallback"),
      $("#claim-session"),
      $("#session-claim-message"),
    );
  });

  async function refreshTicket(showError = true) {
    if (!state.ticket || state.refreshingTicket) return false;
    state.refreshingTicket = true;
    state.nextTicketRefreshAt = Date.now() + 30000;
    try {
      const result = await api("/sessions/refresh", {
        method: "POST",
        body: { ticket: state.ticket, device_id: state.deviceId },
      });
      state.ticket = result.ticket;
      state.ticketExpiresAt = Date.now() + result.ticket_expires_in * 1000;
      state.nextTicketRefreshAt = state.ticketExpiresAt - 60000;
      if (state.pendingAttendancePayload) state.pendingAttendancePayload.ticket = result.ticket;
      return true;
    } catch (error) {
      if (showError) message($("#public-message"), friendly(error));
      return false;
    } finally {
      state.refreshingTicket = false;
    }
  }

  function maybeRefreshTicket() {
    if (
      state.ticket
      && !state.refreshingTicket
      && Date.now() >= state.ticketExpiresAt - 60000
      && Date.now() >= state.nextTicketRefreshAt
    ) {
      refreshTicket(false);
    }
  }

  $("#attendance-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if ($("#submit-attendance").disabled) return;
    state.sending = true;
    $("#submit-attendance").textContent = "Mengirim…";
    updateSubmitState();
    clearMessage($("#public-message"));
    try {
      if (!state.pendingAttendancePayload) {
        const payload = {
          session_id: state.sessionId,
          student_id: state.selectedStudentId,
          lat: state.position.lat,
          lng: state.position.lng,
          accuracy: state.position.accuracy,
          signature: await signatureDataUrl(),
          device_id: state.deviceId,
        };
        if (state.ticket) payload.ticket = state.ticket;
        state.pendingAttendancePayload = payload;
      }
      const result = await api("/attendance", {
        method: "POST",
        body: state.pendingAttendancePayload,
      });
      try {
        localStorage.setItem("absensi-student-id", String(state.selectedStudentId));
      } catch (_error) {
        // Remembering the student is optional when storage is unavailable.
      }
      stopLocationWatch();
      state.position = null;
      state.ticket = null;
      state.pendingAttendancePayload = null;
      $("#success-details").textContent =
        `${state.sessionInfo.course_name} · Pertemuan ${state.sessionInfo.meeting_no}`;
      $("#success-time").textContent = `Tercatat ${toWib(result.created_at)} WIB`;
      $("#debug-success-time").hidden = !debugTimer;
      $("#debug-success-time").textContent =
        `Waktu alur: ${((performance.now() - pageOpenedAt) / 1000).toFixed(1)} detik`;
      showView("success");
      await refreshOpenSessions();
    } catch (error) {
      if (error.code === "tiket_kedaluwarsa" && state.ticket) {
        const refreshed = await refreshTicket(false);
        if (refreshed && state.pendingAttendancePayload) {
          message($("#public-message"), "Verifikasi sesi diperbarui. Kirim ulang absensi.", "ok");
        } else {
          message($("#public-message"), friendly(error));
        }
      } else {
        message($("#public-message"), friendly(error));
      }
      if (error.network || error.status >= 500) {
        $("#submit-attendance").textContent = "Coba kirim lagi";
      }
      if (error.code === "di_luar_radius" || error.code === "akurasi_buruk") {
        locationFailure(friendly(error));
      }
    } finally {
      state.sending = false;
      if ($("#submit-attendance").textContent === "Mengirim…") {
        $("#submit-attendance").textContent = "Kirim absensi";
      }
      updateSubmitState();
    }
  });

  $("#finish-attendance").addEventListener("click", () => {
    if (scanFlow) {
      window.location.assign("/");
      return;
    }
    state.sessionId = null;
    state.sessionInfo = null;
    state.selectedStudentId = null;
    state.studentPickerOpen = false;
    state.position = null;
    state.ticket = null;
    $("#claimed-session-details").hidden = true;
    $("#location-status").className = "loc";
    $("#location-status").textContent = "Lokasi dimulai setelah sesi diverifikasi.";
    navigate("home");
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
      } else {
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
      }
      await loadSessionSuggestion();
    } catch (error) {
      message($("#admin-message"), friendly(error));
      if (error.status === 401) setAdminState(null);
    }
  }

  async function loadSessionSuggestion() {
    try {
      const result = await api("/admin/sessions/suggest");
      state.sessionSuggestion = result.suggestion;
      state.editingSessionSuggestion = false;
      const suggestion = state.sessionSuggestion;
      if (suggestion) {
        $("#session-suggestion-label").textContent =
          `Jadwal saat ini cocok dengan ${suggestion.course_name} · Pertemuan ${suggestion.meeting_no}.`;
        $("#quick-open-session").textContent =
          `Buka sesi ${suggestion.course_name} · Pertemuan ${suggestion.meeting_no}`;
        $("#quick-open-session").hidden = false;
        $("#change-session-form").hidden = false;
        $("#change-session-form").textContent = "Ganti";
        $("#admin-session-form").hidden = true;
      } else {
        $("#session-suggestion-label").textContent =
          "Tidak ada jadwal yang cocok sekarang. Buka sesi secara manual.";
        $("#quick-open-session").hidden = true;
        $("#change-session-form").hidden = true;
        $("#admin-session-form").hidden = false;
      }
    } catch (error) {
      $("#session-suggestion-label").textContent =
        "Saran jadwal tidak tersedia. Buka sesi secara manual.";
      $("#quick-open-session").hidden = true;
      $("#change-session-form").hidden = true;
      $("#admin-session-form").hidden = false;
      message($("#admin-message"), friendly(error));
    }
  }

  $("#change-session-form").addEventListener("click", () => {
    const suggestion = state.sessionSuggestion;
    state.editingSessionSuggestion = !state.editingSessionSuggestion;
    const editing = state.editingSessionSuggestion;
    $("#admin-session-form").hidden = !editing;
    $("#quick-open-session").hidden = editing;
    $("#change-session-form").textContent = editing ? "Kembali" : "Ganti";
    if (editing && suggestion) {
      $("#admin-course").value = String(suggestion.course_id);
      $("#admin-meeting").value = String(suggestion.meeting_no);
    }
  });

  $("#quick-open-session").addEventListener("click", () => {
    const suggestion = state.sessionSuggestion;
    if (suggestion) {
      createAdminSession(
        suggestion.course_id,
        suggestion.meeting_no,
        $("#quick-open-session"),
        true,
      );
    }
  });

  function updateAdminCountdown() {
    const active = state.adminSession;
    if (!active) return;
    const remaining = new Date(active.closes_at).getTime() - Date.now();
    $("#admin-session-countdown").textContent = remaining > 0
      ? `Berakhir ${toWib(active.closes_at)} WIB · sisa ${countdown(active.closes_at)}`
      : "Sesi kedaluwarsa.";
    if (remaining <= 0) $("#close-admin-session").disabled = true;
  }

  function releaseProjectorQr() {
    if (state.projectorObjectUrl) URL.revokeObjectURL(state.projectorObjectUrl);
    state.projectorObjectUrl = null;
    $("#projector-qr").removeAttribute("src");
  }

  async function loadProjectorQr() {
    if (!state.adminSession || state.projectorQrLoading) return;
    state.projectorQrLoading = true;
    try {
      const qr = await api(`/admin/sessions/${state.adminSession.id}/qr`);
      releaseProjectorQr();
      state.projectorObjectUrl = URL.createObjectURL(
        new Blob([qr.svg], { type: "image/svg+xml" }),
      );
      $("#projector-qr").src = state.projectorObjectUrl;
      state.projectorRefreshAt = qr.rotate_seconds === 0
        ? Number.POSITIVE_INFINITY
        : Date.now() + qr.expires_in * 1000;
      const hostname = new URL(qr.url).hostname.toLowerCase();
      const localOrigin = hostname === "localhost" || hostname === "127.0.0.1";
      $("#projector-warning").hidden = !localOrigin;
      $("#projector-warning").textContent = localOrigin
        ? "QR ini hanya bisa dibuka di komputer ini; buka halaman admin lewat alamat publik/tunnel."
        : "";
    } catch (error) {
      $("#projector-status").textContent = friendly(error);
      state.projectorRefreshAt = Date.now() + 5000;
    } finally {
      state.projectorQrLoading = false;
    }
  }

  async function pollProjectorStatus() {
    if (!state.adminSession) return;
    try {
      const result = await api(`/admin/sessions/${state.adminSession.id}/status`);
      $("#projector-attendance-count").textContent =
        `Hadir ${result.attendance_count} dari ${result.total_students}`;
      $("#projector-last-attendance").textContent = result.last_student_name
        ? `Terakhir hadir: ${result.last_student_name}`
        : "Belum ada yang hadir.";
      if (result.status !== "open") {
        $("#projector-status").textContent = "Sesi sudah ditutup atau kedaluwarsa.";
        $("#close-projector-session").disabled = true;
      } else {
        $("#projector-status").textContent = "Sesi terbuka. Pindai QR atau gunakan kode cadangan.";
        $("#close-projector-session").disabled = false;
      }
    } catch (error) {
      $("#projector-status").textContent = friendly(error);
    }
  }

  function updateProjector() {
    if ($("#projector-screen").hidden || !state.adminSession) return;
    const now = Date.now();
    const remaining = Math.max(0, Math.floor((state.projectorRefreshAt - now) / 1000));
    $("#projector-rotation").textContent = state.projectorRefreshAt === Number.POSITIVE_INFINITY
      ? "QR tetap · tidak berputar"
      : `QR berganti dalam ${String(Math.floor(remaining / 60)).padStart(2, "0")}:${String(remaining % 60).padStart(2, "0")}`;
    $("#projector-close-countdown").textContent = `Sesi ditutup dalam ${countdown(state.adminSession.closes_at)}`;
    if (state.projectorRefreshAt !== Number.POSITIVE_INFINITY && now >= state.projectorRefreshAt) {
      state.projectorRefreshAt = Number.POSITIVE_INFINITY;
      loadProjectorQr();
    }
    if (now >= state.projectorStatusAt) {
      state.projectorStatusAt = now + 5000;
      pollProjectorStatus();
    }
  }

  async function enterProjector() {
    if (!state.adminSession) return;
    $("#projector-title").textContent =
      `${state.adminSession.course_name} · Pertemuan ${state.adminSession.meeting_no}`;
    $("#projector-code").textContent = state.adminSession.code;
    $("#projector-screen").hidden = false;
    state.projectorRefreshAt = 0;
    state.projectorStatusAt = 0;
    let fullscreenRequest = null;
    if (document.documentElement.requestFullscreen) {
      try {
        fullscreenRequest = document.documentElement.requestFullscreen();
      } catch (_error) {
        $("#projector-status").textContent = "Mode proyektor aktif. Layar penuh tidak diizinkan browser.";
      }
    }
    await loadProjectorQr();
    await pollProjectorStatus();
    state.projectorStatusAt = Date.now() + 5000;
    updateProjector();
    state.projectorInterval = setInterval(updateProjector, 1000);
    if (fullscreenRequest) {
      try {
        await fullscreenRequest;
      } catch (_error) {
        $("#projector-status").textContent = "Mode proyektor aktif. Layar penuh tidak diizinkan browser.";
      }
    }
  }

  async function exitProjector() {
    $("#projector-screen").hidden = true;
    if (state.projectorInterval) clearInterval(state.projectorInterval);
    state.projectorInterval = null;
    state.projectorRefreshAt = 0;
    releaseProjectorQr();
    if (document.fullscreenElement && document.exitFullscreen) {
      try {
        await document.exitFullscreen();
      } catch (_error) {
        message($("#admin-message"), "Browser tidak dapat keluar dari mode layar penuh.");
      }
    }
  }

  $("#open-projector").addEventListener("click", enterProjector);
  $("#exit-projector").addEventListener("click", exitProjector);
  $("#toggle-projector-code").addEventListener("click", (event) => {
    const hidden = $("#projector-code-container").hidden;
    $("#projector-code-container").hidden = !hidden;
    event.currentTarget.textContent = hidden ? "Sembunyikan kode" : "Tampilkan kode";
  });

  async function createAdminSession(courseId, meetingNo, button, openProjector = false) {
    clearMessage($("#admin-message"));
    $("#session-code-once").hidden = true;
    state.adminSession = null;
    button.disabled = true;
    try {
      const result = await api("/admin/sessions", {
        method: "POST",
        csrf: true,
        body: {
          course_id: Number(courseId),
          meeting_no: Number(meetingNo),
          duration_min: Number($("#admin-duration").value || 30),
        },
      });
      state.adminSession = result;
      $("#session-code-value").textContent = result.code;
      $("#session-code-once").hidden = false;
      $("#close-admin-session").disabled = false;
      updateAdminCountdown();
      await loadAdminSessions();
      if (openProjector) await enterProjector();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    } finally {
      button.disabled = false;
    }
  }

  $("#admin-session-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await createAdminSession(
      Number($("#admin-course").value),
      Number($("#admin-meeting").value),
      $("#open-admin-session"),
    );
  });

  async function closeAdminSession() {
    if (!state.adminSession) return;
    try {
      await api(`/admin/sessions/${state.adminSession.id}/close`, { method: "POST", csrf: true });
      state.adminSession = null;
      $("#session-code-once").hidden = true;
      $("#admin-session-countdown").textContent = "Sesi ditutup.";
      $("#close-admin-session").disabled = true;
      await exitProjector();
      await loadAdminSessions();
    } catch (error) {
      message($("#admin-message"), friendly(error));
    }
  }

  $("#close-admin-session").addEventListener("click", closeAdminSession);
  $("#close-projector-session").addEventListener("click", closeAdminSession);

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
        $("#course-first-meeting").value = course.first_meeting_no || 1;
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
      first_meeting_no: Number($("#course-first-meeting").value),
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
  $("#admin-course").addEventListener("change", configureMeetingRange);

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
        $("#session-code-field").hidden =
          !$("#setting-require-code").checked || Boolean(state.ticket);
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

  $("#debug-elapsed").hidden = !debugTimer;
  if (debugTimer) {
    setInterval(() => {
      if (!$("#view-attend").hidden) {
        $("#debug-elapsed").textContent =
          `Waktu sejak halaman dibuka: ${((performance.now() - pageOpenedAt) / 1000).toFixed(1)} detik`;
      }
    }, 250);
  }
  setInterval(updatePublicCountdown, 1000);
  setInterval(updateAdminCountdown, 1000);
  setInterval(maybeRefreshTicket, 10000);
  setInterval(() => {
    if (!location.hash || location.hash === "#home") refreshOpenSessions();
  }, 30000);
  loadConfig();
  showView(location.hash.slice(1) || "home");
})();
