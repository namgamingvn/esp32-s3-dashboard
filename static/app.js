const state = {
  ws: null,
  autoSimTimer: null,
  chart: null,
  maxChartPoints: 25,
  activeTab: "sensor-history",
};

const el = (id) => document.getElementById(id);

function showToast(message) {
  const toast = el("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.remove("show"), 2600);
}

function formatTime(isoStr) {
  if (!isoStr) return "--";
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
  if (!isoStr) return "--";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleTimeString("vi-VN", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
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
  const diff = predVal - currentVal;
  const sign = diff > 0 ? "+" : "";
  target.className = "delta " + (diff > 0.15 ? "up" : diff < -0.15 ? "down" : "neutral");
  const trendText = diff > 0.15 ? "Tăng" : diff < -0.15 ? "Giảm" : "Ổn định";
  target.textContent = `Chênh lệch: ${sign}${diff.toFixed(2)}${unit} (${trendText})`;
}

function renderLatestReading(reading) {
  if (!reading) return;
  el("valTemp").textContent = Number(reading.temperature).toFixed(1);
  el("valHum").textContent = Number(reading.humidity).toFixed(1);
  el("valPredTemp").textContent = Number(reading.pred_temp_15m).toFixed(1);
  el("valPredHum").textContent = Number(reading.pred_humidity_15m).toFixed(1);
  el("valAiLabel").textContent = reading.ai_label || "Ổn định";
  el("valLastUpdated").textContent = `${formatTime(reading.created_at)} (${reading.device_id})`;

  updateDelta("deltaTemp", reading.temperature, reading.pred_temp_15m, "°C");
  updateDelta("deltaHum", reading.humidity, reading.pred_humidity_15m, "%");
}

function renderStats(stats) {
  if (!stats) return;
  el("statTotalRecords").textContent = stats.total_records ?? 0;
  el("statTotalLogs").textContent = stats.total_device_logs ?? 0;
  el("statAvgTemp").textContent = stats.avg_temp != null ? stats.avg_temp : "--";
  el("statMinMaxTemp").textContent =
    stats.min_temp != null ? `${stats.min_temp}° / ${stats.max_temp}°` : "--";
  el("statAvgHum").textContent = stats.avg_humidity != null ? stats.avg_humidity : "--";
  el("statMinMaxHum").textContent =
    stats.min_humidity != null ? `${stats.min_humidity}% / ${stats.max_humidity}%` : "--";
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

function pushChartPoint(reading) {
  if (!state.chart || !reading) return;
  const chart = state.chart;
  chart.data.labels.push(formatShortTime(reading.created_at));
  chart.data.datasets[0].data.push(reading.temperature);
  chart.data.datasets[1].data.push(reading.pred_temp_15m);
  chart.data.datasets[2].data.push(reading.humidity);
  chart.data.datasets[3].data.push(reading.pred_humidity_15m);

  while (chart.data.labels.length > state.maxChartPoints) {
    chart.data.labels.shift();
    chart.data.datasets.forEach((ds) => ds.data.shift());
  }
  chart.update("none");
}

function setChartFromHistory(items) {
  if (!state.chart) return;
  const ordered = [...items].reverse().slice(-state.maxChartPoints);
  const chart = state.chart;
  chart.data.labels = ordered.map((r) => formatShortTime(r.created_at));
  chart.data.datasets[0].data = ordered.map((r) => r.temperature);
  chart.data.datasets[1].data = ordered.map((r) => r.pred_temp_15m);
  chart.data.datasets[2].data = ordered.map((r) => r.humidity);
  chart.data.datasets[3].data = ordered.map((r) => r.pred_humidity_15m);
  chart.update();
}

function ledBadge(label, isOn) {
  return `<span class="pill ${isOn ? "pill-on" : "pill-off"}">${label}: ${isOn ? "ON" : "OFF"}</span>`;
}

function renderSensorHistoryTable(items) {
  const tbody = el("sensorHistoryBody");
  if (!items || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">Chưa có dữ liệu lịch sử.</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (r) => `
      <tr>
        <td>#${r.id}</td>
        <td>${formatTime(r.created_at)}</td>
        <td>${r.device_id}</td>
        <td><strong>${Number(r.temperature).toFixed(1)}°C</strong></td>
        <td><strong>${Number(r.humidity).toFixed(1)}%</strong></td>
        <td>${Number(r.pred_temp_15m).toFixed(1)}°C</td>
        <td>${Number(r.pred_humidity_15m).toFixed(1)}%</td>
        <td>${r.ai_label || ""}</td>
        <td>${ledBadge("FAN", r.fan_state)}${ledBadge("AC", r.ac_state)}${ledBadge("LAMP", r.lamp_state)}</td>
      </tr>
    `
    )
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
        <td>#${log.id}</td>
        <td>${formatTime(log.created_at)}</td>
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

  if (latest.reading) renderLatestReading(latest.reading);
  if (latest.devices?.states) renderDevices(latest.devices.states);
  if (latest.stats) renderStats(latest.stats);

  renderSensorHistoryTable(hist.items);
  setChartFromHistory(hist.items);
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

async function simulateOnce() {
  const res = await fetch("/api/simulate", { method: "POST" });
  if (!res.ok) {
    showToast("Không thể gửi dữ liệu giả lập");
  }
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
      if (msg.reading) renderLatestReading(msg.reading);
      if (msg.devices) renderDevices(msg.devices);
      if (msg.stats) renderStats(msg.stats);
    } else if (msg.type === "sensor_update") {
      renderLatestReading(msg.reading);
      renderDevices(msg.devices);
      renderStats(msg.stats);
      pushChartPoint(msg.reading);
      // Refresh history table silently
      const limit = Number(el("historyLimit").value || 50);
      const histRes = await fetch(`/api/history?limit=${limit}`);
      const hist = await histRes.json();
      renderSensorHistoryTable(hist.items);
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

  // Simulation controls
  el("btnSimOnce").addEventListener("click", simulateOnce);

  el("btnAutoSim").addEventListener("click", () => {
    const btn = el("btnAutoSim");
    const icon = el("iconAutoSim");
    const label = el("textAutoSim");
    if (state.autoSimTimer) {
      clearInterval(state.autoSimTimer);
      state.autoSimTimer = null;
      btn.classList.remove("active");
      btn.setAttribute("aria-pressed", "false");
      if (label) label.textContent = "Chạy giả lập (3s)";
      if (icon) icon.innerHTML = `<polygon points="6 4 20 12 6 20 6 4" />`;
      showToast("Đã dừng giả lập tự động");
    } else {
      simulateOnce();
      state.autoSimTimer = setInterval(simulateOnce, 3000);
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      if (label) label.textContent = "Dừng giả lập";
      if (icon) icon.innerHTML = `<rect x="6" y="6" width="12" height="12" rx="1.5" />`;
      showToast("Đang chạy giả lập dữ liệu ESP32-S3 mỗi 3 giây");
    }
  });

  // Tabs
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

  // Modal Nạp dữ liệu (Nhập tay & CSV)
  const modal = el("ingestModal");
  const openModal = () => {
    modal.classList.remove("hidden");
    el("inTemp")?.focus();
  };
  const closeModal = () => modal.classList.add("hidden");

  el("btnOpenIngest").addEventListener("click", openModal);
  el("btnCloseIngest").addEventListener("click", closeModal);
  el("btnCancelManual").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      closeModal();
    }
  });

  document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mtab = btn.dataset.mtab;
      document.querySelectorAll(".modal-tab-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
      });
      el("manualForm").classList.toggle("active", mtab === "manual");
      el("csvPanel").classList.toggle("active", mtab === "csv");
    });
  });

  el("manualForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      device_id: el("inDeviceId").value.trim() || "esp32-s3-web",
      temperature: Number(el("inTemp").value),
      humidity: Number(el("inHum").value),
      pred_temp_15m: Number(el("inPredTemp").value),
      pred_humidity_15m: Number(el("inPredHum").value),
      ai_label: el("inAiLabel").value.trim() || null,
    };

    const res = await fetch("/api/sensor-data", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || "Lỗi khi nạp dữ liệu!");
      return;
    }

    showToast("Đã nạp dữ liệu thành công và lưu vào CSDL!");
    closeModal();
  });

  el("btnDownloadSampleCsv").addEventListener("click", () => {
    const sample = [
      "device_id,temperature,humidity,pred_temp_15m,pred_humidity_15m,ai_label",
      "esp32-s3-01,27.5,66.0,28.1,64.5,Môi trường dự báo ổn định",
      "esp32-s3-01,28.4,64.2,29.3,62.8,Nhiệt độ có xu hướng tăng - Nên bật FAN",
      "esp32-s3-01,30.2,61.5,31.4,60.0,Dự báo nóng - Nên bật AC / FAN",
    ].join("\n");
    const blob = new Blob(["\uFEFF" + sample], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "mau_du_lieu_esp32s3.csv";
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
}

window.addEventListener("DOMContentLoaded", async () => {
  initChart();
  bindEvents();
  await fetchLatestAndHistory();
  connectWebSocket();
});
