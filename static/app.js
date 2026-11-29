const state = {
  ws: null,
  chart: null,
  maxChartPoints: 25,
  activeTab: "sensor-history",
  chartMode: "live", // "live" | "compare"
  historyItems: [],
  analytics: null,
};

const el = (id) => document.getElementById(id);

const AI_STATUS_META = {
  initializing: { label: "Đang khởi tạo (< 30 phút)", cls: "initializing" },
  ready_30m: { label: "Đã đủ 30 phút dữ liệu", cls: "ready_30m" },
  success: { label: "Inference thành công", cls: "success" },
  error: { label: "Lỗi suy luận", cls: "error" },
};

function showToast(message) {
  const toast = el("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.remove("show"), 2800);
}

function fmtNum(val, digits = 1, suffix = "") {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
  return `${Number(val).toFixed(digits)}${suffix}`;
}

function fmtPair(a, b, digits = 2, sep = " / ") {
  const sa = a === null || a === undefined ? "N/A" : Number(a).toFixed(digits);
  const sb = b === null || b === undefined ? "N/A" : Number(b).toFixed(digits);
  if (sa === "N/A" && sb === "N/A") return "N/A";
  return `${sa}${sep}${sb}`;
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

function formatShortTime(isoStr) {
  if (!isoStr) return "N/A";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleTimeString("vi-VN", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function statusMeta(statusKey) {
  if (!statusKey || !AI_STATUS_META[statusKey]) {
    return { label: "N/A", cls: "na" };
  }
  return AI_STATUS_META[statusKey];
}

function initChart() {
  const ctx = el("envChart").getContext("2d");
  state.chart = new Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Nhiệt độ thực tế (°C)",
          data: [],
          borderColor: "#fb7185",
          backgroundColor: "rgba(251, 113, 133, 0.14)",
          tension: 0.3,
          borderWidth: 2.25,
          pointStyle: "circle",
          pointRadius: 3,
          pointHoverRadius: 5,
          spanGaps: false,
          yAxisID: "yTemp",
        },
        {
          label: "Dự báo Nhiệt độ +15p (°C)",
          data: [],
          borderColor: "#f59e0b",
          borderDash: [6, 4],
          tension: 0.3,
          borderWidth: 2,
          pointStyle: "triangle",
          pointRadius: 3.5,
          pointHoverRadius: 5.5,
          spanGaps: false,
          yAxisID: "yTemp",
        },
        {
          label: "Độ ẩm thực tế (%)",
          data: [],
          borderColor: "#38bdf8",
          backgroundColor: "rgba(56, 189, 248, 0.12)",
          tension: 0.3,
          borderWidth: 2.25,
          pointStyle: "rect",
          pointRadius: 3,
          pointHoverRadius: 5,
          spanGaps: false,
          yAxisID: "yHum",
        },
        {
          label: "Dự báo Độ ẩm +15p (%)",
          data: [],
          borderColor: "#a78bfa",
          borderDash: [6, 4],
          tension: 0.3,
          borderWidth: 2,
          pointStyle: "rectRot",
          pointRadius: 3.5,
          pointHoverRadius: 5.5,
          spanGaps: false,
          yAxisID: "yHum",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#0f172a",
          titleColor: "#f8fafc",
          bodyColor: "#cbd5e1",
          borderColor: "rgba(148, 163, 184, 0.32)",
          borderWidth: 1,
          padding: 10,
          usePointStyle: true,
        },
      },
      scales: {
        x: {
          ticks: { color: "#94a3b8", maxRotation: 0, autoSkipPadding: 14 },
          grid: { color: "rgba(148, 163, 184, 0.08)" },
        },
        yTemp: {
          type: "linear",
          position: "left",
          title: { display: true, text: "Nhiệt độ (°C)", color: "#fda4af" },
          ticks: { color: "#fda4af" },
          grid: { color: "rgba(148, 163, 184, 0.08)" },
        },
        yHum: {
          type: "linear",
          position: "right",
          min: 0,
          max: 100,
          title: { display: true, text: "Độ ẩm (%)", color: "#7dd3fc" },
          ticks: { color: "#7dd3fc" },
          grid: { drawOnChartArea: false },
        },
      },
    },
  });
}

function updateDelta(elementId, currentVal, predVal, unit) {
  const target = el(elementId);
  if (currentVal == null || predVal == null) {
    target.className = "delta neutral";
    target.textContent = "Chênh lệch: N/A";
    return;
  }
  const diff = Number(predVal) - Number(currentVal);
  const sign = diff > 0 ? "+" : "";
  target.className = "delta " + (diff > 0.15 ? "up" : diff < -0.15 ? "down" : "neutral");
  const trendText = diff > 0.15 ? "Tăng" : diff < -0.15 ? "Giảm" : "Ổn định";
  target.textContent = `Chênh lệch: ${sign}${diff.toFixed(2)}${unit} (${trendText})`;
}

function renderLatestReading(reading) {
  if (!reading) {
    el("valTemp").textContent = "N/A";
    el("valHum").textContent = "N/A";
    el("valPredTemp").textContent = "N/A";
    el("valPredHum").textContent = "N/A";
    el("valAiStatus").textContent = "N/A";
    el("valAiStatus").className = "ai-status-pill na";
    el("valAiLabel").textContent = "Chưa nhận dữ liệu từ ESP32-S3";
    el("valInferenceMs").textContent = "N/A";
    el("valModelType").textContent = "N/A";
    el("valModelVersion").textContent = "N/A";
    el("valModelSize").textContent = "N/A";
    el("valRamUsage").textContent = "N/A";
    el("valFreeRam").textContent = "N/A";
    el("valInfRam").textContent = "N/A";
    el("valLastUpdated").textContent = "N/A";
    updateDelta("deltaTemp", null, null, "°C");
    updateDelta("deltaHum", null, null, "%");
    return;
  }

  el("valTemp").textContent = fmtNum(reading.temperature, 1);
  el("valHum").textContent = fmtNum(reading.humidity, 1);
  el("valPredTemp").textContent = fmtNum(reading.pred_temp_15m, 1);
  el("valPredHum").textContent = fmtNum(reading.pred_humidity_15m, 1);
  el("valLastUpdated").textContent = `${formatTime(reading.created_at)} (${reading.device_id})`;

  updateDelta("deltaTemp", reading.temperature, reading.pred_temp_15m, "°C");
  updateDelta("deltaHum", reading.humidity, reading.pred_humidity_15m, "%");

  // AI Status
  const meta = statusMeta(reading.ai_status);
  const statusEl = el("valAiStatus");
  statusEl.textContent = meta.label;
  statusEl.className = `ai-status-pill ${meta.cls}`;

  if (reading.ai_status === "error" && reading.ai_error_message) {
    el("valAiLabel").textContent = `Lỗi: ${reading.ai_error_message}`;
  } else {
    el("valAiLabel").textContent = reading.ai_label || "N/A";
  }

  // Inference time
  el("valInferenceMs").textContent =
    reading.inference_time_ms != null ? `${Number(reading.inference_time_ms).toFixed(2)} ms` : "N/A";

  // Model info
  el("valModelType").textContent = reading.model_type || "N/A";
  el("valModelVersion").textContent = reading.model_version || "N/A";
  el("valModelSize").textContent =
    reading.model_size_kb != null ? `${Number(reading.model_size_kb).toFixed(1)} KB` : "N/A";

  // RAM info
  const freeRamStr = reading.free_ram_kb != null ? `${Number(reading.free_ram_kb).toFixed(1)} KB` : "N/A";
  const infRamStr = reading.inference_ram_kb != null ? `${Number(reading.inference_ram_kb).toFixed(1)} KB` : "N/A";
  el("valFreeRam").textContent = freeRamStr;
  el("valInfRam").textContent = infRamStr;
  el("valRamUsage").textContent =
    freeRamStr === "N/A" && infRamStr === "N/A" ? "N/A" : `${freeRamStr} / ${infRamStr}`;
}

function renderStats(stats) {
  if (!stats) return;
  el("statTotalRecords").textContent = stats.total_records ?? 0;
  el("statTotalLogs").textContent = stats.total_device_logs ?? 0;
  el("statAvgTemp").textContent = stats.avg_temp != null ? `${stats.avg_temp}°C` : "N/A";
  el("statMinMaxTemp").textContent =
    stats.min_temp != null ? `${stats.min_temp}° / ${stats.max_temp}°` : "N/A";
  el("statAvgHum").textContent = stats.avg_humidity != null ? `${stats.avg_humidity}%` : "N/A";
  el("statMinMaxHum").textContent =
    stats.min_humidity != null ? `${stats.min_humidity}% / ${stats.max_humidity}%` : "N/A";
}

function renderDevices(devices) {
  if (!devices) return;
  ["fan", "ac", "lamp"].forEach((dev) => {
    const isOn = Boolean(devices[dev]);
    const card = el(`card-${dev}`);
    const toggle = el(`toggle-${dev}`);
    const statusText = el(`status-${dev}`);
    const badge = el(`badge-${dev}`);

    toggle.checked = isOn;
    card.classList.toggle("is-on", isOn);
    statusText.textContent = isOn ? "Đang hoạt động (ON)" : "Đang ngắt (OFF)";
    if (badge) {
      badge.textContent = isOn ? "BẬT" : "TẮT";
      badge.className = `led-state-badge ${isOn ? "on" : "off"}`;
    }
  });
}

function renderAnalytics(analytics) {
  state.analytics = analytics || null;
  if (!analytics) return;

  const ev = analytics.evaluation || {};
  el("valMaeTemp").textContent = ev.mae_temp != null ? `${Number(ev.mae_temp).toFixed(3)} °C` : "N/A";
  el("valRmseTemp").textContent = ev.rmse_temp != null ? `${Number(ev.rmse_temp).toFixed(3)} °C` : "N/A";
  el("valMaeHum").textContent = ev.mae_humidity != null ? `${Number(ev.mae_humidity).toFixed(3)} %` : "N/A";
  el("valRmseHum").textContent = ev.rmse_humidity != null ? `${Number(ev.rmse_humidity).toFixed(3)} %` : "N/A";
  el("valMatchedPairs").textContent = ev.matched_pairs ?? 0;

  const badge = el("evalSourceBadge");
  if (ev.eval_source === "official_evaluation") {
    badge.textContent = `Đánh giá mô hình (${ev.active_model_type || "FP32/INT8"})`;
    badge.className = "badge badge-live";
  } else if (ev.eval_source === "online_15m_pairs") {
    badge.textContent = "Ghép cặp thực tế +15p";
    badge.className = "badge badge-ai";
  } else {
    badge.textContent = "Chưa có dữ liệu (N/A)";
    badge.className = "badge badge-neutral";
  }

  // Render FP32 vs INT8 table
  const cmp = analytics.comparison || {};
  ["fp32", "int8"].forEach((key) => {
    const m = cmp[key.toUpperCase()] || {};
    el(`cmp-${key}-version`).textContent = m.model_version || "N/A";
    el(`cmp-${key}-size`).textContent =
      m.model_size_kb != null ? `${Number(m.model_size_kb).toFixed(1)} KB` : "N/A";
    el(`cmp-${key}-ms`).textContent =
      m.avg_inference_ms != null ? `${Number(m.avg_inference_ms).toFixed(2)} ms` : "N/A";
    el(`cmp-${key}-ram`).textContent = fmtPair(m.inference_ram_kb, m.free_ram_kb, 1);
    el(`cmp-${key}-temp-err`).textContent = fmtPair(m.mae_temp, m.rmse_temp, 3);
    el(`cmp-${key}-hum-err`).textContent = fmtPair(m.mae_humidity, m.rmse_humidity, 3);
    el(`cmp-${key}-samples`).textContent = m.sample_count ? String(m.sample_count) : "N/A";
  });

  if (state.chartMode === "compare") {
    renderActiveChart();
  }
}

function renderActiveChart() {
  if (!state.chart) return;
  const chart = state.chart;
  const emptyBox = el("chartEmptyNotice");
  const emptyText = el("chartEmptyText");

  if (state.chartMode === "live") {
    el("chartTitle").textContent = "Biểu đồ cảm biến & Dự báo AI (+15 phút)";
    el("chartSubtitle").textContent =
      "Theo dõi Nhiệt độ / Độ ẩm thực tế và dự báo 15 phút nhận từ ESP32-S3";

    const ordered = [...state.historyItems].reverse().slice(-state.maxChartPoints);
    if (ordered.length === 0) {
      chart.data.labels = [];
      chart.data.datasets.forEach((ds) => (ds.data = []));
      chart.update();
      emptyText.textContent = "Chưa có dữ liệu cảm biến thực tế từ ESP32-S3.";
      emptyBox.classList.remove("hidden");
      return;
    }

    emptyBox.classList.add("hidden");
    chart.data.labels = ordered.map((r) => formatShortTime(r.created_at));
    chart.data.datasets[0].data = ordered.map((r) => r.temperature);
    chart.data.datasets[1].data = ordered.map((r) => r.pred_temp_15m);
    chart.data.datasets[2].data = ordered.map((r) => r.humidity);
    chart.data.datasets[3].data = ordered.map((r) => r.pred_humidity_15m);
    chart.update();
  } else {
    el("chartTitle").textContent = "So sánh Dự báo AI vs Thực tế sau 15 phút";
    el("chartSubtitle").textContent =
      "Ghép đúng cặp giá trị dự báo lúc t với giá trị cảm biến thực tế đo được lúc t + 15 phút";

    const pairs = (state.analytics?.forecast_vs_actual || []).slice(-state.maxChartPoints);
    if (pairs.length === 0) {
      chart.data.labels = [];
      chart.data.datasets.forEach((ds) => (ds.data = []));
      chart.update();
      emptyText.textContent =
        "Chưa đủ cặp dữ liệu cách nhau 15 phút (t và t+15p) để vẽ biểu đồ đối chiếu dự báo vs thực tế.";
      emptyBox.classList.remove("hidden");
      return;
    }

    emptyBox.classList.add("hidden");
    chart.data.labels = pairs.map((p) => formatShortTime(p.target_time));
    chart.data.datasets[0].data = pairs.map((p) => p.actual_temp);
    chart.data.datasets[1].data = pairs.map((p) => p.pred_temp_15m);
    chart.data.datasets[2].data = pairs.map((p) => p.actual_humidity);
    chart.data.datasets[3].data = pairs.map((p) => p.pred_humidity_15m);
    chart.update();
  }
}

function ledBadge(label, isOn) {
  return `<span class="pill ${isOn ? "pill-on" : "pill-off"}">${label}:${isOn ? "ON" : "OFF"}</span>`;
}

function renderSensorHistoryTable(items) {
  const tbody = el("sensorHistoryBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="12" class="empty-cell">Chưa có dữ liệu thực nghiệm trong CSDL.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map((r) => {
      const st = statusMeta(r.ai_status);
      const modelStr = r.model_type
        ? `${r.model_type}${r.model_version ? ` (${r.model_version})` : ""}`
        : "N/A";
      const ramStr = fmtPair(r.free_ram_kb, r.inference_ram_kb, 1);
      return `
      <tr>
        <td class="mono">#${r.id}</td>
        <td class="mono">${formatTime(r.created_at)}</td>
        <td>${r.device_id}</td>
        <td class="mono"><strong>${fmtNum(r.temperature, 1, "°C")}</strong></td>
        <td class="mono"><strong>${fmtNum(r.humidity, 1, "%")}</strong></td>
        <td class="mono">${fmtNum(r.pred_temp_15m, 1, "°C")}</td>
        <td class="mono">${fmtNum(r.pred_humidity_15m, 1, "%")}</td>
        <td><span class="ai-status-pill ${st.cls}">${st.label}</span></td>
        <td class="mono">${modelStr}</td>
        <td class="mono">${fmtNum(r.inference_time_ms, 2, " ms")}</td>
        <td class="mono">${ramStr === "N/A" ? "N/A" : `${ramStr} KB`}</td>
        <td>${ledBadge("F", r.fan_state)}${ledBadge("A", r.ac_state)}${ledBadge("L", r.lamp_state)}</td>
      </tr>
    `;
    })
    .join("");
}

function renderDeviceLogsTable(items) {
  const tbody = el("deviceLogsBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Chưa có lịch sử điều khiển thiết bị.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (log) => `
      <tr>
        <td class="mono">#${log.id}</td>
        <td class="mono">${formatTime(log.created_at)}</td>
        <td><strong>LED ${log.device_name.toUpperCase()}</strong></td>
        <td><span class="pill ${log.state ? "pill-on" : "pill-off"}">${log.state ? "BẬT (ON)" : "TẮT (OFF)"}</span></td>
        <td>${log.source}</td>
        <td>${log.note || ""}</td>
      </tr>
    `
    )
    .join("");
}

async function fetchLatestAndHistory() {
  const limit = Number(el("historyLimit").value || 50);
  const deviceFilter = el("deviceFilter").value || "";

  const [latestRes, histRes, logsRes] = await Promise.all([
    fetch("/api/latest"),
    fetch(`/api/history?limit=${limit}`),
    fetch(`/api/devices/logs?limit=${limit}${deviceFilter ? `&device=${deviceFilter}` : ""}`),
  ]);

  const latest = await latestRes.json();
  const hist = await histRes.json();
  const logs = await logsRes.json();

  renderLatestReading(latest.reading);
  if (latest.devices?.states) renderDevices(latest.devices.states);
  if (latest.stats) renderStats(latest.stats);
  if (latest.analytics) renderAnalytics(latest.analytics);

  state.historyItems = hist.items || [];
  renderSensorHistoryTable(state.historyItems);
  renderActiveChart();
  renderDeviceLogsTable(logs.items);
}

async function sendDeviceControl(device, newState) {
  const res = await fetch("/api/devices/control", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      device,
      state: newState,
      source: "web",
    }),
  });
  if (!res.ok) {
    showToast(`Lỗi điều khiển ${device.toUpperCase()}`);
    return;
  }
  const data = await res.json();
  renderDevices(data.devices);
  showToast(`LED ${device.toUpperCase()} đã ${newState ? "BẬT" : "TẮT"}`);
}

function connectWebSocket() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${protocol}://${location.host}/ws`);
  state.ws = ws;

  ws.onopen = () => {
    el("wsStatus").className = "status-pill online";
    el("wsStatusText").textContent = "Đang kết nối (Live)";
  };

  ws.onclose = () => {
    el("wsStatus").className = "status-pill offline";
    el("wsStatusText").textContent = "Mất kết nối - đang thử lại...";
    setTimeout(connectWebSocket, 2500);
  };

  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "snapshot") {
      renderLatestReading(msg.reading);
      if (msg.devices) renderDevices(msg.devices);
      if (msg.stats) renderStats(msg.stats);
      if (msg.analytics) renderAnalytics(msg.analytics);
    } else if (msg.type === "sensor_update") {
      renderLatestReading(msg.reading);
      renderDevices(msg.devices);
      renderStats(msg.stats);
      if (msg.analytics) renderAnalytics(msg.analytics);
      const limit = Number(el("historyLimit").value || 50);
      const histRes = await fetch(`/api/history?limit=${limit}`);
      const hist = await histRes.json();
      state.historyItems = hist.items || [];
      renderSensorHistoryTable(state.historyItems);
      renderActiveChart();
    } else if (msg.type === "analytics_update") {
      if (msg.analytics) renderAnalytics(msg.analytics);
    } else if (msg.type === "device_update") {
      renderDevices(msg.devices);
      renderStats(msg.stats);
      const limit = Number(el("historyLimit").value || 50);
      const deviceFilter = el("deviceFilter").value || "";
      const logsRes = await fetch(
        `/api/devices/logs?limit=${limit}${deviceFilter ? `&device=${deviceFilter}` : ""}`
      );
      const logs = await logsRes.json();
      renderDeviceLogsTable(logs.items);
    }
  };
}

function parseOptionalNumber(id) {
  const raw = el(id)?.value?.trim();
  if (!raw) return null;
  const num = Number(raw);
  return Number.isNaN(num) ? null : num;
}

function parseOptionalStr(id) {
  const raw = el(id)?.value?.trim();
  return raw ? raw : null;
}

function switchModalTab(mtab) {
  document.querySelectorAll(".modal-tab-btn").forEach((b) => {
    const active = b.dataset.mtab === mtab;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
  el("manualForm").classList.toggle("active", mtab === "manual");
  el("csvPanel").classList.toggle("active", mtab === "csv");
  el("evalForm").classList.toggle("active", mtab === "eval");
}

function bindEvents() {
  // LED toggles
  ["fan", "ac", "lamp"].forEach((dev) => {
    el(`toggle-${dev}`).addEventListener("change", (e) => {
      sendDeviceControl(dev, e.target.checked);
    });
  });

  el("btnAllOn").addEventListener("click", async () => {
    await Promise.all([
      sendDeviceControl("fan", true),
      sendDeviceControl("ac", true),
      sendDeviceControl("lamp", true),
    ]);
  });

  el("btnAllOff").addEventListener("click", async () => {
    await Promise.all([
      sendDeviceControl("fan", false),
      sendDeviceControl("ac", false),
      sendDeviceControl("lamp", false),
    ]);
  });

  // Chart mode switcher
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.chartMode = btn.dataset.chartMode;
      document.querySelectorAll(".mode-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
      });
      renderActiveChart();
    });
  });

  // History tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      state.activeTab = tab;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `tab-${tab}`);
      });
      el("deviceFilter").classList.toggle("hidden", tab !== "device-logs");
    });
  });

  el("historyLimit").addEventListener("change", fetchLatestAndHistory);
  el("deviceFilter").addEventListener("change", fetchLatestAndHistory);
  el("btnRefreshHistory").addEventListener("click", fetchLatestAndHistory);

  // Modal open/close
  const modal = el("ingestModal");
  const openModal = (tab = "manual") => {
    switchModalTab(tab);
    modal.classList.remove("hidden");
  };
  const closeModal = () => modal.classList.add("hidden");

  el("btnOpenIngest").addEventListener("click", () => openModal("manual"));
  el("btnOpenEvalTab").addEventListener("click", () => openModal("eval"));
  el("btnCloseIngest").addEventListener("click", closeModal);
  el("btnCancelManual").addEventListener("click", closeModal);
  el("btnCancelEval").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      closeModal();
    }
  });

  document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchModalTab(btn.dataset.mtab));
  });

  // Tab 1: Manual reading form
  el("manualForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      device_id: parseOptionalStr("inDeviceId") || "esp32-s3-01",
      temperature: Number(el("inTemp").value),
      humidity: Number(el("inHum").value),
      pred_temp_15m: parseOptionalNumber("inPredTemp"),
      pred_humidity_15m: parseOptionalNumber("inPredHum"),
      ai_status: parseOptionalStr("inAiStatus"),
      model_type: parseOptionalStr("inModelType"),
      model_version: parseOptionalStr("inModelVersion"),
      model_size_kb: parseOptionalNumber("inModelSizeKb"),
      inference_time_ms: parseOptionalNumber("inInferenceMs"),
      free_ram_kb: parseOptionalNumber("inFreeRamKb"),
      inference_ram_kb: parseOptionalNumber("inInfRamKb"),
    };

    const res = await fetch("/api/sensor-data", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || "Lỗi khi lưu dữ liệu!");
      return;
    }

    showToast("Đã lưu mẫu đo thực nghiệm vào CSDL!");
    el("manualForm").reset();
    el("inDeviceId").value = "esp32-s3-01";
    closeModal();
  });

  // Tab 2: CSV import
  el("btnDownloadSampleCsv").addEventListener("click", () => {
    const header =
      "created_at,device_id,temperature,humidity,pred_temp_15m,pred_humidity_15m,ai_status,inference_time_ms,model_type,model_version,model_size_kb,free_ram_kb,inference_ram_kb\n";
    const blob = new Blob(["\uFEFF" + header], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "khung_du_lieu_esp32s3.csv";
    a.click();
    URL.revokeObjectURL(url);
  });

  el("btnUploadCsv").addEventListener("click", async () => {
    const fileInput = el("csvFileInput");
    const file = fileInput.files?.[0];
    if (!file) {
      showToast("Vui lòng chọn file .csv trước!");
      return;
    }

    const csvText = await file.text();
    const res = await fetch("/api/history/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_text: csvText }),
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast(data.detail || "Lỗi nạp file CSV!");
      return;
    }

    showToast(`Đã nạp thành công ${data.imported} dòng dữ liệu từ CSV!`);
    fileInput.value = "";
    closeModal();
    await fetchLatestAndHistory();
  });

  // Tab 3: Official Model Evaluation (FP32 / INT8)
  el("evalForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      model_type: el("evModelType").value,
      model_version: parseOptionalStr("evModelVersion"),
      model_size_kb: parseOptionalNumber("evModelSizeKb"),
      avg_inference_ms: parseOptionalNumber("evAvgInfMs"),
      mae_temp: parseOptionalNumber("evMaeTemp"),
      rmse_temp: parseOptionalNumber("evRmseTemp"),
      mae_humidity: parseOptionalNumber("evMaeHum"),
      rmse_humidity: parseOptionalNumber("evRmseHum"),
      inference_ram_kb: parseOptionalNumber("evInfRamKb"),
      free_ram_kb: parseOptionalNumber("evFreeRamKb"),
      sample_count: parseOptionalNumber("evSampleCount"),
      note: el("evNote").value.trim(),
    };

    const res = await fetch("/api/ai/evaluation", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || "Lỗi khi lưu kết quả đánh giá!");
      return;
    }

    showToast(`Đã lưu kết quả đánh giá mô hình ${payload.model_type}!`);
    el("evalForm").reset();
    closeModal();
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  initChart();
  bindEvents();
  await fetchLatestAndHistory();
  connectWebSocket();
});
