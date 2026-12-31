const state = {
  activePage: "overview",
  timeRange: "6h",
  evalModelVersion: "nlinear_v1",
  historyItems: [],
  chartSensorItems: [],
  chartPredItems: [],
  settings: null,
  deviceDetails: null,
  connection: { esp32_online: false, last_seen_at: null },
  charts: { temp: null, hum: null, light: null },
  ws: null,
};

const el = (id) => document.getElementById(id);

function showToast(msg) {
  const t = el("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => t.classList.remove("show"), 3200);
}

function fmtNum(v, d = 1, suffix = "") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "N/A";
  return `${Number(v).toFixed(d)}${suffix}`;
}

function fmtBytesAndKib(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) return "N/A";
  const b = Number(bytes);
  return `${b.toLocaleString("vi-VN")} B (${(b / 1024).toFixed(2)} KiB)`;
}

function fmtLatencyPair(us, ms) {
  if (us == null && ms == null) return "N/A";
  const u = us != null ? Number(us) : Number(ms) * 1000;
  const m = ms != null ? Number(ms) : Number(us) / 1000;
  return `${u.toFixed(1)} µs (${m.toFixed(3)} ms)`;
}

function fmtUptime(sec) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "N/A";
  const s = Math.max(0, Math.floor(Number(sec)));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${h}g ${m}p ${rem}s`;
}

function formatTime(isoStr) {
  if (!isoStr) return "N/A";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleString("vi-VN", {
    hour12: false,
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatShortTime(ms, includeDate = false) {
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "";
  return includeDate
    ? d.toLocaleString("vi-VN", { hour12: false, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })
    : d.toLocaleTimeString("vi-VN", { hour12: false, hour: "2-digit", minute: "2-digit" });
}

function applyTheme(theme) {
  const chosen = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", chosen);
  localStorage.setItem("aiot_theme", chosen);
  el("themeIconSun").classList.toggle("hidden", chosen === "light");
  el("themeIconMoon").classList.toggle("hidden", chosen === "dark");
  if (el("cfgTheme")) el("cfgTheme").value = chosen;
  Object.values(state.charts).forEach((ch) => ch && ch.update("none"));
}

function setActivePage(page) {
  state.activePage = page;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === page);
  });
  document.querySelectorAll(".dash-section").forEach((sec) => {
    const allowed = (sec.dataset.sections || "").split(" ");
    sec.classList.toggle("section-hidden", !allowed.includes(page));
  });
  // On pure AI Forecast page, focus comparison charts on T & RH while keeping Light visible on Overview & Monitor
  const lightCard = el("lightChartCard");
  if (lightCard) {
    lightCard.classList.toggle("hidden", page === "ai");
  }
  el("sidebar").classList.remove("open");
  el("sidebarOverlay").classList.add("hidden");
}

function updateClockAndConnection() {
  el("headerClock").textContent = new Date().toLocaleTimeString("vi-VN", { hour12: false });

  const pill = el("esp32Status");
  const txt = el("esp32StatusText");
  const seen = state.connection.last_seen_at;
  if (!seen) {
    pill.className = "status-badge offline";
    txt.textContent = "ESP32-S3: Chờ dữ liệu";
    return;
  }
  const ageSec = Math.max(0, (Date.now() - Date.parse(seen)) / 1000);
  if (!Number.isNaN(ageSec) && ageSec <= 25) {
    pill.className = "status-badge online";
    txt.textContent = `ESP32-S3: Online (${Math.round(ageSec)}s)`;
  } else {
    pill.className = "status-badge offline";
    txt.textContent = Number.isNaN(ageSec) ? "ESP32-S3: Offline" : `ESP32-S3: Mất kết nối (${Math.round(ageSec)}s)`;
  }
}

function renderSparkline(containerId, values, color) {
  const box = el(containerId);
  const nums = values.filter((v) => v !== null && v !== undefined && !Number.isNaN(Number(v))).map(Number);
  if (nums.length < 2) {
    box.innerHTML = `<span class="muted">Chưa đủ dữ liệu xu hướng</span>`;
    return;
  }
  const min = Math.min(...nums);
  const max = Math.max(...nums);
  const span = max - min || 1;
  const pts = nums
    .map((v, i) => {
      const x = (i / (nums.length - 1)) * 200;
      const y = 36 - ((v - min) / span) * 30;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  box.innerHTML = `<svg viewBox="0 0 200 40" preserveAspectRatio="none"><polyline fill="none" stroke="${color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/></svg>`;
}

function updateTrend(badgeId, deltaId, currentVal, predVal, unit) {
  const badge = el(badgeId);
  const deltaEl = el(deltaId);
  if (currentVal == null || predVal == null) {
    badge.className = "trend-badge neutral";
    badge.textContent = "Chưa có dự báo";
    deltaEl.textContent = "Chênh lệch: N/A";
    return;
  }
  const diff = Number(predVal) - Number(currentVal);
  const sign = diff > 0 ? "+" : "";
  if (diff > 0.15) {
    badge.className = "trend-badge up";
    badge.textContent = "▲ Xu hướng tăng";
  } else if (diff < -0.15) {
    badge.className = "trend-badge down";
    badge.textContent = "▼ Xu hướng giảm";
  } else {
    badge.className = "trend-badge neutral";
    badge.textContent = "• Ổn định";
  }
  deltaEl.textContent = `Chênh lệch: ${sign}${diff.toFixed(2)}${unit}`;
}

function renderLatestReading(r) {
  const alertBox = el("sensorAlertBanner");
  const alertText = el("sensorAlertText");

  if (!r) {
    el("valTemp").textContent = "N/A";
    el("valHum").textContent = "N/A";
    el("valLux").textContent = "N/A";
    el("valPredTemp").textContent = "N/A";
    el("valPredHum").textContent = "N/A";
    el("headerLastUpdate").textContent = "N/A";
    el("valAiStatus").textContent = "Chờ dữ liệu";
    el("valAiStatus").className = "ai-pill initializing";
    alertBox.classList.add("hidden");
    return;
  }

  state.connection.last_seen_at = r.created_at;
  el("headerLastUpdate").textContent = formatTime(r.created_at);

  const shtOk = r.sensor_sht30_ok !== false && r.temperature != null && r.humidity != null;
  const bhOk = r.sensor_bh1750_ok !== false && (r.light_lux ?? r.lux) != null;

  el("valTemp").textContent = shtOk ? fmtNum(r.temperature, 1) : "N/A";
  el("valHum").textContent = shtOk ? fmtNum(r.humidity, 1) : "N/A";
  el("valLux").textContent = bhOk ? fmtNum(r.light_lux ?? r.lux, 0) : "N/A";

  el("badgeSht30Temp").className = `sensor-chip ${shtOk ? "ok" : "err"}`;
  el("badgeSht30Temp").textContent = shtOk ? "SHT31 OK" : "Lỗi SHT31";
  el("badgeSht30Hum").className = `sensor-chip ${shtOk ? "ok" : "err"}`;
  el("badgeSht30Hum").textContent = shtOk ? "SHT31 OK" : "Lỗi SHT31";
  el("badgeBh1750").className = `sensor-chip ${bhOk ? "ok" : "err"}`;
  el("badgeBh1750").textContent = bhOk ? "BH1750 OK" : "Lỗi BH1750";

  const alerts = [];
  if (!shtOk) alerts.push("Cảm biến SHT31 (0x44) tạm gián đoạn — giữ nguyên trạng thái Quạt/Điều hòa an toàn.");
  if (!bhOk) alerts.push("Cảm biến ánh sáng BH1750 (0x23) không phản hồi — dự báo nhiệt độ & độ ẩm vẫn hoạt động độc lập.");
  if (r.ai_status === "error") alerts.push(`Lỗi suy luận AI: ${r.ai_error_message || "Không xác định"}`);
  if (r.time_synced === false) alerts.push("ESP32-S3 chưa đồng bộ giờ UTC (NTP) — tạm không đưa dự báo vào thống kê sai số t+15p.");
  if (alerts.length) {
    alertText.textContent = alerts.join(" ");
    alertBox.classList.remove("hidden");
  } else {
    alertBox.classList.add("hidden");
  }

  const aiReady = r.ai_status === "success" && (r.pred_temp_15m != null || r.pred_humidity_15m != null);
  el("valPredTemp").textContent = aiReady ? fmtNum(r.pred_temp_15m, 1) : "N/A";
  el("valPredHum").textContent = aiReady ? fmtNum(r.pred_humidity_15m, 1) : "N/A";
  updateTrend("trendTemp", "deltaTemp", shtOk ? r.temperature : null, aiReady ? r.pred_temp_15m : null, "°C");
  updateTrend("trendHum", "deltaHum", shtOk ? r.humidity : null, aiReady ? r.pred_humidity_15m : null, "%");

  const targetStr = aiReady && r.forecast_target_at ? `Đích: ${formatTime(r.forecast_target_at)}` : "Đích: N/A";
  el("valPredTargetTemp").textContent = targetStr;
  el("valPredTargetHum").textContent = targetStr;

  const samples = r.ai_samples != null ? Number(r.ai_samples) : (aiReady ? 30 : 0);
  const pct = Math.max(0, Math.min(100, Math.round((samples / 30) * 100)));
  el("aiProgressBar").style.width = `${pct}%`;
  el("valAiProgressText").textContent = `Tiến độ khởi tạo AI: ${samples}/30 mẫu`;
  el("valAiDetailText").textContent = r.ai_label || (aiReady ? "Đang dự báo mỗi 60 giây" : "Đang thu thập cửa sổ 30 phút");

  const aiPill = el("valAiStatus");
  if (r.ai_status === "error") {
    aiPill.className = "ai-pill error";
    aiPill.textContent = "Lỗi AI";
  } else if (aiReady) {
    aiPill.className = "ai-pill success";
    aiPill.textContent = "Sẵn sàng (t+15p)";
  } else {
    aiPill.className = "ai-pill initializing";
    aiPill.textContent = `Khởi tạo (${samples}/30)`;
  }

  const ver = r.model_version || "nlinear_v1";
  const dispName = ver.toLowerCase().includes("mlp") ? `Lịch sử (${ver})` : `${r.model_name || "NLinear"} (${ver})`;
  el("valModelName").textContent = dispName;
  el("valModelType").textContent = r.model_type || "INT8";
  el("valInferenceMs").textContent = fmtLatencyPair(r.invoke_us, r.inference_time_ms);
  el("valInferenceUid").textContent =
    r.boot_id && r.inference_id != null ? `${r.boot_id} #${r.inference_id}` : (r.inference_id != null ? `#${r.inference_id}` : "N/A");
  el("valLastInferenceAt").textContent = aiReady ? formatTime(r.inference_timestamp || r.created_at) : "N/A";

  updateClockAndConnection();
}

function renderDailyStats(stats) {
  const dm = stats?.daily_minmax;
  if (!dm) return;
  el("dailyTempRange").textContent = dm.temp_min != null ? `${dm.temp_min.toFixed(1)} / ${dm.temp_max.toFixed(1)} °C` : "N/A";
  el("dailyHumRange").textContent = dm.hum_min != null ? `${dm.hum_min.toFixed(1)} / ${dm.hum_max.toFixed(1)} %RH` : "N/A";
  el("dailyLuxRange").textContent = dm.lux_min != null ? `${dm.lux_min.toFixed(0)} / ${dm.lux_max.toFixed(0)} lux` : "N/A";
}

function renderSettings(settings) {
  if (!settings) return;
  state.settings = settings;
  const isAuto = settings.operating_mode === "auto";
  el("btnModeAuto").classList.toggle("active", isAuto);
  el("btnModeManual").classList.toggle("active", !isAuto);

  el("deviceModeBanner").textContent = isAuto
    ? "Chế độ Tự động: ESP32-S3 tự quyết định cục bộ theo dự báo NLinear & ánh sáng BH1750 (tạm khóa nút thủ công)."
    : "Chế độ Thủ công: Bật/tắt từ Web và đồng bộ trực tiếp về GPIO 4, 5, 6 trên ESP32-S3.";

  ["fan", "ac", "lamp"].forEach((dev) => {
    const toggle = el(`toggle-${dev}`);
    if (toggle) toggle.disabled = isAuto;
    const mb = el(`modeBadge-${dev}`);
    if (mb) mb.textContent = isAuto ? "Tự động" : "Thủ công";
    const nm = el(`name-${dev}`);
    if (nm && settings.device_names?.[dev]) nm.textContent = settings.device_names[dev];
  });

  el("cfgFanTempOn").value = settings.fan_temp_on;
  el("cfgFanTempOff").value = settings.fan_temp_off;
  el("cfgFanHumOn").value = settings.fan_hum_on;
  el("cfgFanHumOff").value = settings.fan_hum_off;
  el("cfgAcTempOn").value = settings.ac_temp_on;
  el("cfgAcTempOff").value = settings.ac_temp_off;
  el("cfgLampLuxOn").value = settings.lamp_lux_on;
  el("cfgLampLuxOff").value = settings.lamp_lux_off;
  el("cfgEvalTolSec").value = settings.eval_match_tolerance_sec ?? 5;
  el("cfgNameFan").value = settings.device_names?.fan || "Quạt";
  el("cfgNameAc").value = settings.device_names?.ac || "Điều hòa";
  el("cfgNameLamp").value = settings.device_names?.lamp || "Đèn";
  el("cfgMode").value = settings.operating_mode;
  el("cfgVersionInfo").textContent = `Config v${settings.config_version}`;
  el("evalTolLabel").textContent = `±${settings.eval_match_tolerance_sec ?? 5}s`;

  if (!localStorage.getItem("aiot_theme") && settings.theme) {
    applyTheme(settings.theme);
  }
}

function renderDevices(details, fallbackStates) {
  state.deviceDetails = details || state.deviceDetails;
  ["fan", "ac", "lamp"].forEach((dev) => {
    const d = details?.[dev];
    const req = d ? Boolean(d.requested_state) : Boolean(fallbackStates?.[dev]);
    const act = d ? d.actual_state : null;
    const eff = act !== null && act !== undefined ? Boolean(act) : req;
    const pending = Boolean(d?.pending);

    el(`toggle-${dev}`).checked = req;
    el(`card-${dev}`).classList.toggle("is-on", eff);
    el(`iconBox-${dev}`).classList.toggle(`${dev}-on`, eff);

    el(`req-${dev}`).textContent = req ? "ON" : "OFF";
    el(`act-${dev}`).textContent = act === null || act === undefined ? "Chưa báo cáo" : (act ? "ON" : "OFF");

    const sb = el(`syncBadge-${dev}`);
    if (pending) {
      sb.className = "mini-pill pending";
      sb.textContent = "Đang chờ ESP32";
    } else {
      sb.className = "mini-pill ok";
      sb.textContent = "Đã đồng bộ";
    }
    el(`reason-${dev}`).textContent = d?.last_reason || "Chưa có lý do chuyển mạch.";
    el(`time-${dev}`).textContent = formatTime(d?.last_switched_at || d?.updated_at);
  });
}

function renderAnalytics(analytics) {
  const ev = analytics?.evaluation;
  if (!ev) return;

  if (Array.isArray(ev.available_model_versions)) {
    const sel = el("evalModelFilter");
    const current = state.evalModelVersion || ev.model_version || "nlinear_v1";
    sel.innerHTML = ev.available_model_versions
      .map((v) => {
        const label = v === "nlinear_v1" ? "nlinear_v1 (NLinear chính thức)" : `${v} (lịch sử)`;
        return `<option value="${v}" ${v === current ? "selected" : ""}>${label}</option>`;
      })
      .join("");
  }

  el("evalTolLabel").textContent = `±${ev.matching_tolerance_sec ?? 5}s`;
  el("evalTotalUnique").textContent = ev.total_unique_predictions ?? 0;
  el("evalCount").textContent = ev.evaluated_predictions ?? 0;
  el("evalPending").textContent = ev.pending_predictions ?? 0;
  el("evalInvalid").textContent = ev.invalid_or_unmatched_predictions ?? 0;

  el("perfMaeT").textContent = fmtNum(ev.mae_temp, 3, " °C");
  el("perfMseT").textContent = fmtNum(ev.mse_temp, 4);
  el("perfRmseT").textContent = fmtNum(ev.rmse_temp, 3, " °C");
  el("perfR2T").textContent = fmtNum(ev.r2_temp, 3);

  el("perfMaeH").textContent = fmtNum(ev.mae_humidity, 3, " %");
  el("perfMseH").textContent = fmtNum(ev.mse_humidity, 4);
  el("perfRmseH").textContent = fmtNum(ev.rmse_humidity, 3, " %");
  el("perfR2H").textContent = fmtNum(ev.r2_humidity, 3);

  el("perfTolT").textContent = fmtNum(ev.temp_within_tol_pct, 1, "%");
  el("perfTolH").textContent = fmtNum(ev.hum_within_tol_pct, 1, "%");
  el("perfTolBoth").textContent = fmtNum(ev.both_within_tol_pct, 1, "%");
}

function renderEdgePerformance(ep) {
  if (!ep) return;
  const mi = ep.model_info || {};
  const rt = ep.runtime || {};
  const mem = ep.memory || {};
  const hw = ep.esp32 || {};

  el("epModelName").textContent = mi.model_name || "NLinear";
  el("epModelVersion").textContent = mi.model_version || "nlinear_v1";
  el("epQuant").textContent = mi.quantization || "Full Integer INT8";
  el("epParams").textContent = mi.parameter_count ?? 62;
  el("epModelSize").textContent = mi.model_size_bytes == null ? "Không dùng tệp TFLite" : fmtBytesAndKib(mi.model_size_bytes);
  el("epShapes").textContent = `${mi.input_shape || "(1, 30, 2)"} → ${mi.output_shape || "(1, 2)"}`;

  el("epLatLatest").textContent = fmtLatencyPair(rt.latest_invoke_us, rt.latest_invoke_ms);
  el("epLatAvg").textContent = fmtLatencyPair(rt.avg_invoke_us, rt.avg_invoke_ms);
  el("epLatMin").textContent = fmtLatencyPair(rt.min_invoke_us, rt.min_invoke_ms);
  el("epLatMed").textContent = fmtLatencyPair(rt.median_invoke_us, rt.median_invoke_ms);
  el("epLatP95").textContent = fmtLatencyPair(rt.p95_invoke_us, rt.p95_invoke_ms);
  el("epLatMax").textContent = fmtLatencyPair(rt.max_invoke_us, rt.max_invoke_ms);
  el("epInfCounts").textContent = `${rt.successful_inferences ?? 0} / ${rt.failed_inferences ?? "N/A"}`;

  el("epArenaAlloc").textContent = fmtBytesAndKib(mem.arena_allocated_bytes);
  el("epArenaUsed").textContent = fmtBytesAndKib(mem.arena_used_bytes);
  el("epArenaPct").textContent = mem.arena_utilization_pct != null ? `${mem.arena_utilization_pct.toFixed(2)}%` : "N/A";
  el("epFreeHeap").textContent = fmtBytesAndKib(mem.free_heap_bytes);
  el("epMinHeap").textContent = fmtBytesAndKib(mem.min_free_heap_bytes);
  el("epFlashSketch").textContent = fmtBytesAndKib(mem.flash_sketch_bytes);
  el("epFlashFree").textContent = fmtBytesAndKib(mem.flash_free_bytes);

  el("epBootId").textContent = hw.boot_id || "N/A";
  el("epTimeSync").textContent = hw.time_synced === true ? "Đã đồng bộ UTC (NTP)" : (hw.time_synced === false ? "Chưa đồng bộ NTP" : "N/A");
  el("epCpuFreq").textContent = hw.cpu_freq_mhz != null ? `${hw.cpu_freq_mhz} MHz` : "N/A";
  el("epRssi").textContent = hw.wifi_rssi_dbm != null ? `${hw.wifi_rssi_dbm} dBm` : "N/A";
  el("epUptime").textContent = fmtUptime(hw.uptime_sec);
  el("epLastInf").textContent = formatTime(hw.last_successful_inference_at);
  el("epLastComm").textContent = formatTime(hw.last_communication_at);

  renderBenchmarksTable(ep.benchmarks || []);
}

const ENV_LABELS = {
  localhost: "Localhost (Loopback 127.0.0.1)",
  lan: "Mạng nội bộ (LAN)",
  cloud: "Cloud Server",
  esp32_hardware: "Phần cứng ESP32-S3",
};

function renderBenchmarksTable(items) {
  const tbody = el("benchmarkTableBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">Chưa nhập dữ liệu benchmark so sánh.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map((b) => {
      const envName = ENV_LABELS[b.env_type] || b.env_type;
      const noteText =
        b.note ||
        (b.env_type === "localhost"
          ? "Loopback nội bộ trên máy tính — KHÔNG phải độ trễ mạng từ ESP32-S3"
          : "");
      return `
      <tr>
        <td><strong>${b.label}</strong></td>
        <td><span class="env-badge ${b.env_type}">${envName}</span></td>
        <td class="mono">${b.sample_count}</td>
        <td class="mono">${fmtNum(b.invoke_mean_ms, 4)} / ${fmtNum(b.invoke_p95_ms, 4)} ms</td>
        <td class="mono">${fmtNum(b.prepost_mean_ms, 4, " ms")}</td>
        <td class="mono">${fmtNum(b.pipeline_mean_ms, 4, " ms")}</td>
        <td class="mono">${fmtNum(b.http_mean_ms, 3)} / ${fmtNum(b.http_p95_ms, 3)} ms</td>
        <td class="mono">${fmtNum(b.transport_overhead_mean_ms, 3, " ms")}</td>
        <td>${noteText}</td>
      </tr>`;
    })
    .join("");
}

function makeTimeChart(canvasId, datasets, yTitle) {
  if (typeof Chart === "undefined") return null;
  const ctx = el(canvasId).getContext("2d");
  const useDate = state.timeRange === "7d" || state.timeRange === "24h";
  return new Chart(ctx, {
    type: "line",
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      parsing: false,
      interaction: { mode: "nearest", axis: "x", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title: (items) => (items.length ? formatTime(new Date(items[0].parsed.x).toISOString()) : ""),
          },
        },
        zoom: {
          pan: { enabled: true, mode: "x" },
          zoom: { wheel: { enabled: true }, pinch: { enabled: true }, mode: "x" },
        },
      },
      scales: {
        x: {
          type: "linear",
          ticks: {
            maxTicksLimit: 7,
            callback: (val) => formatShortTime(val, useDate),
          },
          grid: { color: "rgba(148, 163, 184, 0.14)" },
        },
        y: {
          title: { display: true, text: yTitle },
          grid: { color: "rgba(148, 163, 184, 0.14)" },
        },
      },
    },
  });
}

function initCharts() {
  state.charts.temp = makeTimeChart(
    "tempChart",
    [
      { label: "Nhiệt độ thực tế (°C)", data: [], borderColor: "#F97316", backgroundColor: "rgba(249,115,22,0.12)", borderWidth: 2.2, pointRadius: 2, tension: 0.25 },
      { label: "Dự báo duy nhất t+15p (°C)", data: [], borderColor: "#8B5CF6", borderDash: [6, 4], borderWidth: 2, pointRadius: 3, tension: 0.25 },
    ],
    "Nhiệt độ (°C)"
  );
  state.charts.hum = makeTimeChart(
    "humChart",
    [
      { label: "Độ ẩm thực tế (%RH)", data: [], borderColor: "#0EA5E9", backgroundColor: "rgba(14,165,233,0.12)", borderWidth: 2.2, pointRadius: 2, tension: 0.25 },
      { label: "Dự báo duy nhất t+15p (%RH)", data: [], borderColor: "#8B5CF6", borderDash: [6, 4], borderWidth: 2, pointRadius: 3, tension: 0.25 },
    ],
    "Độ ẩm (%RH)"
  );
  state.charts.light = makeTimeChart(
    "lightChart",
    [
      { label: "Ánh sáng BH1750 (lux)", data: [], borderColor: "#EAB308", backgroundColor: "rgba(234,179,8,0.14)", borderWidth: 2.2, pointRadius: 2, tension: 0.25, fill: true },
    ],
    "Ánh sáng (lux)"
  );
}

function updateCharts(sensorItems, uniquePreds) {
  const chrono = [...sensorItems].reverse();
  const actualTemp = [];
  const actualHum = [];
  const actualLux = [];

  for (const r of chrono) {
    const tMs = Date.parse(r.created_at);
    if (!Number.isNaN(tMs)) {
      if (r.temperature != null) actualTemp.push({ x: tMs, y: r.temperature });
      if (r.humidity != null) actualHum.push({ x: tMs, y: r.humidity });
      const lx = r.light_lux ?? r.lux;
      if (lx != null) actualLux.push({ x: tMs, y: lx });
    }
  }

  const predTemp = [];
  const predHum = [];
  for (const p of [...uniquePreds].reverse()) {
    if (p.ai_status !== "success" || !p.forecast_target_at) continue;
    const targetMs = Date.parse(p.forecast_target_at);
    if (!Number.isNaN(targetMs)) {
      if (p.pred_temp_15m != null) predTemp.push({ x: targetMs, y: p.pred_temp_15m });
      if (p.pred_humidity_15m != null) predHum.push({ x: targetMs, y: p.pred_humidity_15m });
    }
  }

  predTemp.sort((a, b) => a.x - b.x);
  predHum.sort((a, b) => a.x - b.x);

  const useDate = state.timeRange === "7d" || state.timeRange === "24h";
  if (state.charts.temp) {
    state.charts.temp.data.datasets[0].data = actualTemp;
    state.charts.temp.data.datasets[1].data = predTemp;
    state.charts.temp.options.scales.x.ticks.callback = (v) => formatShortTime(v, useDate);
    state.charts.temp.update("none");
  }
  if (state.charts.hum) {
    state.charts.hum.data.datasets[0].data = actualHum;
    state.charts.hum.data.datasets[1].data = predHum;
    state.charts.hum.options.scales.x.ticks.callback = (v) => formatShortTime(v, useDate);
    state.charts.hum.update("none");
  }
  if (state.charts.light) {
    state.charts.light.data.datasets[0].data = actualLux;
    state.charts.light.options.scales.x.ticks.callback = (v) => formatShortTime(v, useDate);
    state.charts.light.update("none");
  }

  const recent20 = chrono.slice(-20);
  renderSparkline("sparkTemp", recent20.map((x) => x.temperature), "#F97316");
  renderSparkline("sparkHum", recent20.map((x) => x.humidity), "#0EA5E9");
  renderSparkline("sparkLux", recent20.map((x) => x.light_lux ?? x.lux), "#EAB308");
}

function stateBadgeHtml(on) {
  return `<span class="state-pill ${on ? "on" : "off"}">${on ? "ON" : "OFF"}</span>`;
}

function renderHistoryTable(items) {
  const tbody = el("historyBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="12" class="empty-cell">Chưa có bản ghi lịch sử.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (r) => `
      <tr>
        <td class="mono">${formatTime(r.created_at)}</td>
        <td class="mono">${r.inference_id != null ? `#${r.inference_id}` : "N/A"}</td>
        <td class="mono">${fmtNum(r.temperature, 2, "°C")}</td>
        <td class="mono">${fmtNum(r.humidity, 2, "%")}</td>
        <td class="mono">${fmtNum(r.light_lux ?? r.lux, 1, " lx")}</td>
        <td class="mono">${fmtNum(r.pred_temp_15m, 2, "°C")}</td>
        <td class="mono">${fmtNum(r.pred_humidity_15m, 2, "%")}</td>
        <td class="mono">${formatTime(r.forecast_target_at)}</td>
        <td>${stateBadgeHtml(r.fan_state)}</td>
        <td>${stateBadgeHtml(r.ac_state)}</td>
        <td>${stateBadgeHtml(r.lamp_state)}</td>
        <td>${r.operating_mode === "auto" ? "Tự động" : "Thủ công"}</td>
      </tr>`
    )
    .join("");
}

function renderDeviceLogs(items) {
  const tbody = el("deviceLogsBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Chưa có nhật ký thiết bị.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (log) => `
      <tr>
        <td class="mono">${formatTime(log.created_at)}</td>
        <td><strong>${log.device_name.toUpperCase()}</strong></td>
        <td>${stateBadgeHtml(log.state)}</td>
        <td>${log.operating_mode === "auto" ? "Tự động" : "Thủ công"}</td>
        <td>${log.source}</td>
        <td>${log.reason || log.note || ""}</td>
      </tr>`
    )
    .join("");
}

async function fetchChartSeries() {
  const tr = encodeURIComponent(state.timeRange);
  const mv = encodeURIComponent(state.evalModelVersion || "nlinear_v1");
  const [histRes, predRes] = await Promise.all([
    fetch(`/api/history?time_range=${tr}&limit=1500`),
    fetch(`/api/predictions?time_range=${tr}&model_version=${mv}&limit=500`),
  ]);
  const hist = await histRes.json();
  const preds = await predRes.json();
  state.chartSensorItems = hist.items || [];
  state.chartPredItems = preds.items || [];
  updateCharts(state.chartSensorItems, state.chartPredItems);
  el("btnExportChartsCsv").href = `/api/history/export?time_range=${tr}&limit=5000`;
}

async function fetchFilteredAnalytics() {
  const mv = encodeURIComponent(el("evalModelFilter").value || "nlinear_v1");
  state.evalModelVersion = el("evalModelFilter").value || "nlinear_v1";
  const df = el("evalDateFrom").value ? `&date_from=${encodeURIComponent(new Date(el("evalDateFrom").value).toISOString())}` : "";
  const dt = el("evalDateTo").value ? `&date_to=${encodeURIComponent(new Date(el("evalDateTo").value).toISOString())}` : "";
  const res = await fetch(`/api/ai/analytics?model_version=${mv}${df}${dt}`);
  const data = await res.json();
  renderAnalytics(data);
}

async function fetchEdgePerformance() {
  const res = await fetch("/api/edge-ai/performance?model_version=nlinear_v1");
  const data = await res.json();
  renderEdgePerformance(data);
}

async function fetchHistoryAndLogs() {
  const limit = Number(el("historyLimit").value || 150);
  const tr = el("historyRange").value || "";
  const devFilter = el("deviceFilter").value || "";
  const trQ = tr ? `&time_range=${encodeURIComponent(tr)}` : "";

  const [histRes, logsRes] = await Promise.all([
    fetch(`/api/history?limit=${limit}${trQ}`),
    fetch(`/api/devices/logs?limit=${limit}${devFilter ? `&device=${devFilter}` : ""}`),
  ]);
  const hist = await histRes.json();
  const logs = await logsRes.json();
  state.historyItems = hist.items || [];
  renderHistoryTable(state.historyItems);
  renderDeviceLogs(logs.items || []);
  el("btnExportHistoryCsv").href = `/api/history/export?limit=${limit}${trQ}`;
}

async function fetchAll() {
  const latestRes = await fetch("/api/latest");
  const latest = await latestRes.json();
  if (latest.settings) renderSettings(latest.settings);
  if (latest.connection) state.connection = latest.connection;
  renderLatestReading(latest.reading);
  renderDevices(latest.device_details || latest.devices?.details, latest.devices?.states);
  renderDailyStats(latest.stats);
  renderAnalytics(latest.analytics);
  if (latest.edge_performance) renderEdgePerformance(latest.edge_performance);

  await Promise.all([fetchChartSeries(), fetchHistoryAndLogs()]);
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  state.ws = ws;

  ws.onopen = () => {
    el("wsStatus").className = "status-badge online";
    el("wsStatusText").textContent = "Server: Online";
  };

  ws.onclose = () => {
    el("wsStatus").className = "status-badge offline";
    el("wsStatusText").textContent = "Server: Đang kết nối lại...";
    setTimeout(connectWebSocket, 2500);
  };

  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data);
    if (msg.settings) renderSettings(msg.settings);
    if (msg.connection) state.connection = msg.connection;
    if (msg.edge_performance) renderEdgePerformance(msg.edge_performance);
    if (msg.type === "snapshot" || msg.type === "sensor_update") {
      renderLatestReading(msg.reading);
      renderDevices(msg.device_details, msg.devices);
      renderDailyStats(msg.stats);
      if (state.evalModelVersion === "nlinear_v1" && !el("evalDateFrom").value && !el("evalDateTo").value) {
        renderAnalytics(msg.analytics);
      }
      if (msg.type === "sensor_update") {
        await Promise.all([fetchChartSeries(), fetchHistoryAndLogs()]);
      }
    } else if (msg.type === "device_update") {
      renderDevices(msg.device_details, msg.devices);
      await fetchHistoryAndLogs();
    } else if (msg.type === "settings_update") {
      renderDevices(msg.device_details, null);
    } else if (msg.type === "edge_performance_update") {
      renderEdgePerformance(msg.edge_performance);
    }
  };
}

async function setMode(mode) {
  const res = await fetch("/api/mode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ operating_mode: mode }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    showToast(data.detail || "Không đổi được chế độ.");
    return;
  }
  renderSettings(data.settings);
  showToast(mode === "auto" ? "Đã chuyển sang chế độ Tự động" : "Đã chuyển sang chế độ Thủ công");
}

async function sendControl(dev, newState) {
  const res = await fetch("/api/devices/control", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device: dev, state: newState, source: "web" }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    el(`toggle-${dev}`).checked = !newState;
    showToast(data.detail || "Không điều khiển được thiết bị.");
    return;
  }
  renderDevices(data.device_details, data.devices);
  showToast(`Đã gửi lệnh ${dev.toUpperCase()} -> ${newState ? "ON" : "OFF"} (chờ ESP32 xác nhận)`);
}

function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => setActivePage(btn.dataset.page));
  });

  el("btnMobileMenu").addEventListener("click", () => {
    el("sidebar").classList.add("open");
    el("sidebarOverlay").classList.remove("hidden");
  });
  el("sidebarOverlay").addEventListener("click", () => {
    el("sidebar").classList.remove("open");
    el("sidebarOverlay").classList.add("hidden");
  });

  el("btnThemeToggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  el("btnModeAuto").addEventListener("click", () => setMode("auto"));
  el("btnModeManual").addEventListener("click", () => setMode("manual"));

  ["fan", "ac", "lamp"].forEach((dev) => {
    el(`toggle-${dev}`).addEventListener("change", (e) => sendControl(dev, e.target.checked));
  });

  document.querySelectorAll(".range-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.timeRange = btn.dataset.range;
      document.querySelectorAll(".range-btn").forEach((b) => b.classList.toggle("active", b === btn));
      await fetchChartSeries();
    });
  });

  document.querySelectorAll(".dataset-toggles input[type='checkbox']").forEach((cb) => {
    cb.addEventListener("change", () => {
      const ch = state.charts[cb.dataset.chart];
      if (!ch) return;
      ch.setDatasetVisibility(Number(cb.dataset.ds), cb.checked);
      ch.update();
    });
  });

  el("btnResetZoom").addEventListener("click", () => {
    Object.values(state.charts).forEach((ch) => ch && ch.resetZoom && ch.resetZoom());
  });

  el("btnApplyEvalFilter").addEventListener("click", async () => {
    await fetchFilteredAnalytics();
    await fetchChartSeries();
  });
  el("evalModelFilter").addEventListener("change", async () => {
    await fetchFilteredAnalytics();
    await fetchChartSeries();
  });

  el("btnRefreshEdgePerf").addEventListener("click", fetchEdgePerformance);

  el("btnLoadLocalBenchmark").addEventListener("click", async () => {
    const res = await fetch("/api/benchmarks/import-local-artifact", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(data.detail || "Không nạp được CSV benchmark mẫu.");
      return;
    }
    renderBenchmarksTable(data.benchmarks || []);
    showToast("Đã nạp kết quả Localhost HTTP Benchmark (loopback 127.0.0.1).");
  });

  el("benchmarkImportForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = el("benchCsvFile").files?.[0];
    if (!file) {
      showToast("Vui lòng chọn file CSV benchmark.");
      return;
    }
    const csvText = await file.text();
    const res = await fetch("/api/benchmarks/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        csv_text: csvText,
        env_type: el("benchEnvType").value,
        label: el("benchLabel").value.trim() || file.name,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(data.detail || "Lỗi nhập CSV benchmark.");
      return;
    }
    el("benchCsvFile").value = "";
    renderBenchmarksTable(data.benchmarks || []);
    showToast("Đã lưu kết quả benchmark để so sánh!");
  });

  el("historyRange").addEventListener("change", fetchHistoryAndLogs);
  el("historyLimit").addEventListener("change", fetchHistoryAndLogs);
  el("deviceFilter").addEventListener("change", fetchHistoryAndLogs);
  el("btnRefreshHistory").addEventListener("click", fetchHistoryAndLogs);

  el("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      operating_mode: el("cfgMode").value,
      fan_temp_on: Number(el("cfgFanTempOn").value),
      fan_temp_off: Number(el("cfgFanTempOff").value),
      fan_hum_on: Number(el("cfgFanHumOn").value),
      fan_hum_off: Number(el("cfgFanHumOff").value),
      ac_temp_on: Number(el("cfgAcTempOn").value),
      ac_temp_off: Number(el("cfgAcTempOff").value),
      lamp_lux_on: Number(el("cfgLampLuxOn").value),
      lamp_lux_off: Number(el("cfgLampLuxOff").value),
      eval_match_tolerance_sec: Number(el("cfgEvalTolSec").value),
      device_names: {
        fan: el("cfgNameFan").value.trim(),
        ac: el("cfgNameAc").value.trim(),
        lamp: el("cfgNameLamp").value.trim(),
      },
      theme: el("cfgTheme").value,
    };
    const res = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(data.detail || "Cài đặt không hợp lệ.");
      return;
    }
    applyTheme(data.settings.theme);
    renderSettings(data.settings);
    await fetchFilteredAnalytics();
    showToast("Đã lưu cài đặt vào SQLite và sẵn sàng đồng bộ xuống NVS ESP32-S3!");
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  applyTheme(localStorage.getItem("aiot_theme") || "light");
  setActivePage("overview");
  initCharts();
  bindEvents();
  setInterval(updateClockAndConnection, 1000);
  await fetchAll();
  connectWebSocket();
});
