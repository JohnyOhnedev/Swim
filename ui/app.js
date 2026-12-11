let state = {
  participants: [],
  rankings: [],
  running: false,
  elapsed_ms: 0,
  serial_connected: false,
  serial_label: "Disconnected",
  net_connected: false,
  net_label: "Disconnected",
  logs: [],
};

let selectedIdx = null;
let editingIdx = null;
let activeTab = "swimmers";
let lastClockFetchMs = 0;
let lastSyncPerf = performance.now();

function api() {
  return window.pywebview && window.pywebview.api;
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

function formatMs(ms) {
  if (ms == null || ms < 0) return "--:--.--";
  const totalCs = Math.floor(ms / 10);
  const cs = totalCs % 100;
  const totalSec = Math.floor(totalCs / 100);
  const sec = totalSec % 60;
  const mins = Math.floor(totalSec / 60);
  return `${String(mins).padStart(2, "0")}:${String(sec).padStart(2, "0")}.${String(cs).padStart(2, "0")}`;
}

function formatMsPrecise(ms) {
  if (ms == null || ms < 0) ms = 0;
  const milli = ms % 1000;
  const totalSec = Math.floor(ms / 1000);
  const sec = totalSec % 60;
  const mins = Math.floor(totalSec / 60);
  return `${String(mins).padStart(2, "0")}:${String(sec).padStart(2, "0")}.${String(milli).padStart(3, "0")}`;
}

async function refreshState() {
  if (!api()) return;
  const evFilter = document.getElementById("lbEvent").value || "All";
  const ageFilter = document.getElementById("lbAge").value || "All";
  const res = await api().get_state(evFilter, ageFilter);
  applyState(res);
}

function applyState(res) {
  state = res;
  lastClockFetchMs = res.elapsed_ms;
  lastSyncPerf = performance.now();

  updateHeaderBadges();
  populateFilterDropdowns();
  renderSwimmers();
  renderPoolLanes();
  renderLeaderboard();
  renderHwLog();
}

function updateHeaderBadges() {
  const raceBadge = document.getElementById("raceBadge");
  const startBtn = document.getElementById("startBtn");
  if (state.running) {
    raceBadge.className = "status-pill racing";
    raceBadge.innerHTML = '<span class="dot"></span> RACING';
    startBtn.textContent = "Pause Race";
    startBtn.className = "btn btn-destructive";
  } else if (state.elapsed_ms > 0) {
    raceBadge.className = "status-pill paused";
    raceBadge.innerHTML = '<span class="dot"></span> PAUSED';
    startBtn.textContent = "Resume Race";
    startBtn.className = "btn btn-cyan";
  } else {
    raceBadge.className = "status-pill";
    raceBadge.innerHTML = '<span class="dot"></span> READY';
    startBtn.textContent = "Start Race";
    startBtn.className = "btn btn-cyan";
  }

  const padBadge = document.getElementById("padBadge");
  const parts = [];
  if (state.serial_connected) parts.push(`SERIAL ${state.serial_label}`);
  if (state.net_connected) parts.push(state.net_label);
  if (parts.length > 0) {
    padBadge.className = "status-pill connected";
    padBadge.innerHTML = `<span class="dot"></span> TOUCHPAD: ${parts.join(" | ")}`;
  } else {
    padBadge.className = "status-pill";
    padBadge.innerHTML = '<span class="dot"></span> TOUCHPAD: OFFLINE';
  }

  const serialBtn = document.getElementById("serialBtn");
  serialBtn.textContent = state.serial_connected ? `Disconnect (${state.serial_label})` : "Connect Serial Touchpad";
  serialBtn.className = state.serial_connected ? "btn btn-destructive" : "btn btn-primary";

  const udpBtn = document.getElementById("udpBtn");
  udpBtn.textContent = state.net_connected ? `Stop ${state.net_label}` : "Start UDP Listener";
  udpBtn.className = state.net_connected ? "btn btn-destructive" : "btn btn-primary";
}

function populateFilterDropdowns() {
  const events = [...new Set(state.participants.map((p) => p.event).filter(Boolean))].sort();
  const ages = [...new Set(state.participants.map((p) => p.age_group).filter(Boolean))].sort();

  fillSelect("filterEvent", ["All", ...events]);
  fillSelect("filterAge", ["All", ...ages]);
  fillSelect("lbEvent", ["All", ...events]);
  fillSelect("lbAge", ["All", ...ages]);
  fillSelect("heatEvent", events);
  updateHeatNumbers();
}

function fillSelect(id, options) {
  const sel = document.getElementById(id);
  const prev = sel.value;
  sel.innerHTML = options.map((o) => `<option value="${escapeHtml(o)}">${escapeHtml(o)}</option>`).join("");
  if (options.includes(prev)) sel.value = prev;
  else if (options.length > 0) sel.value = options[0];
}

function updateHeatNumbers() {
  const ev = document.getElementById("heatEvent").value;
  const heats = [...new Set(state.participants.filter((p) => p.event === ev).map((p) => String(p.heat)))].sort(
    (a, b) => Number(a) - Number(b)
  );
  fillSelect("heatNum", heats);
}

function onHeatEventChange() {
  updateHeatNumbers();
  renderPoolLanes();
}

function statusBadge(status) {
  if (status === "Finished") return '<span class="badge badge-finished">Finished</span>';
  if (status === "DNF") return '<span class="badge badge-warn">DNF</span>';
  if (status === "DNS" || status === "DQ") return `<span class="badge badge-danger">${status}</span>`;
  return '<span class="badge badge-pending">Pending</span>';
}

function renderSwimmers() {
  const body = document.getElementById("swimmersBody");
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const evF = document.getElementById("filterEvent").value || "All";
  const ageF = document.getElementById("filterAge").value || "All";

  const rows = [];
  state.participants.forEach((p, idx) => {
    if (evF !== "All" && p.event !== evF) return;
    if (ageF !== "All" && p.age_group !== ageF) return;
    if (q && !(p.name.toLowerCase().includes(q) || p.bib.toLowerCase().includes(q) || p.team.toLowerCase().includes(q))) {
      return;
    }
    const selClass = idx === selectedIdx ? "selected" : "";
    rows.push(`
      <tr class="${selClass}" onclick="selectRow(${idx})" ondblclick="openModal(${idx})">
        <td class="mono" style="font-weight:600">${escapeHtml(p.bib)}</td>
        <td style="font-weight:600">${escapeHtml(p.name)}</td>
        <td style="color:var(--muted-foreground)">${escapeHtml(p.team || "—")}</td>
        <td>${escapeHtml(p.age_group)}</td>
        <td>${escapeHtml(p.event)}</td>
        <td class="mono">${p.heat}</td>
        <td class="mono">${p.lane}</td>
        <td class="mono" style="font-weight:700">${escapeHtml(p.formatted_time)}</td>
        <td>${statusBadge(p.status)}</td>
      </tr>
    `);
  });

  body.innerHTML = rows.length
    ? rows.join("")
    : '<tr><td colspan="9" style="text-align:center;color:var(--muted-foreground);padding:28px">No swimmers match the current filters.</td></tr>';
}

function selectRow(idx) {
  selectedIdx = idx;
  renderSwimmers();
}

function renderPoolLanes() {
  const deck = document.getElementById("poolDeck");
  const ev = document.getElementById("heatEvent").value;
  const heat = Number(document.getElementById("heatNum").value);
  const swimmers = state.participants
    .filter((p) => p.event === ev && p.heat === heat)
    .sort((a, b) => a.lane - b.lane);

  if (!swimmers.length) {
    deck.innerHTML = '<div style="color:#fff;text-align:center;padding:30px">No swimmers assigned to this heat.</div>';
    return;
  }

  deck.innerHTML = swimmers
    .map((p) => {
      const fin = p.status === "Finished";
      const padPill = fin
        ? '<span class="badge badge-finished">TOUCHED</span>'
        : state.running
        ? '<span class="badge" style="background:#e0f2fe;color:#0369a1">PAD ARMED</span>'
        : '<span class="badge badge-pending">STANDBY</span>';

      return `
        <div class="lane-card ${fin ? "finished" : ""}">
          <div class="lane-num mono">LANE ${p.lane}</div>
          <div class="lane-swimmer">
            <div class="lane-swimmer-name">#${escapeHtml(p.bib)} &nbsp;${escapeHtml(p.name)}</div>
            <div class="lane-swimmer-meta">${escapeHtml(p.team || "Independent")} &bull; ${escapeHtml(p.age_group)}</div>
          </div>
          ${padPill}
          <div class="lane-time mono ${fin ? "" : "pending"}">${escapeHtml(p.formatted_time)}</div>
          <button class="btn btn-primary btn-sm" onclick="recordLaneTouch(${p.lane})">
            ${p.lane >= 1 && p.lane <= 8 ? `Touch (Key ${p.lane})` : "Touch"}
          </button>
        </div>
      `;
    })
    .join("");
}

function renderLeaderboard() {
  const body = document.getElementById("leaderboardBody");
  if (!state.rankings.length) {
    body.innerHTML = '<tr><td colspan="10" style="text-align:center;color:var(--muted-foreground);padding:28px">No results yet.</td></tr>';
    return;
  }
  body.innerHTML = state.rankings
    .map((r) => {
      let rankDisp = r.rank;
      let cls = "";
      if (r.rank === "1") {
        rankDisp = "🥇 1st";
        cls = "rank-1";
      } else if (r.rank === "2") {
        rankDisp = "🥈 2nd";
        cls = "rank-2";
      } else if (r.rank === "3") {
        rankDisp = "🥉 3rd";
        cls = "rank-3";
      }
      return `
        <tr class="${cls}">
          <td style="font-weight:700">${rankDisp}</td>
          <td>${escapeHtml(r.event)}</td>
          <td>${escapeHtml(r.age_group)}</td>
          <td class="mono">${escapeHtml(r.bib)}</td>
          <td style="font-weight:600">${escapeHtml(r.name)}</td>
          <td style="color:var(--muted-foreground)">${escapeHtml(r.team || "—")}</td>
          <td class="mono">H${r.heat}/L${r.lane}</td>
          <td class="mono" style="font-weight:700">${escapeHtml(r.formatted_time)}</td>
          <td class="mono" style="color:var(--muted-foreground)">${escapeHtml(r.gap)}</td>
          <td>${statusBadge(r.status)}</td>
        </tr>
      `;
    })
    .join("");
}

function renderHwLog() {
  const logEl = document.getElementById("hwLog");
  logEl.innerHTML = state.logs.map((line) => `<div>${escapeHtml(line)}</div>`).join("");
  logEl.scrollTop = logEl.scrollHeight;
}

function switchTab(tab) {
  activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
}

// --- Clock & Actions ---
async function toggleStopwatch() {
  const res = await api().toggle_stopwatch();
  applyState(res);
}

async function resetStopwatch() {
  const res = await api().reset_stopwatch();
  applyState(res);
}

async function stampSelected() {
  if (selectedIdx === null) {
    showToast("Select a swimmer row first.");
    return;
  }
  const res = await api().stamp_participant(selectedIdx);
  if (res.error) showToast(res.error);
  else {
    applyState(res.state);
    showToast(res.message);
  }
}

async function recordLaneTouch(lane) {
  const ev = document.getElementById("heatEvent").value;
  const heat = Number(document.getElementById("heatNum").value);
  const res = await api().record_lane_touch(ev, heat, lane);
  if (res.error) showToast(res.error);
  else {
    applyState(res.state);
    showToast(res.message);
  }
}

async function resetHeatTimes() {
  const ev = document.getElementById("heatEvent").value;
  const heat = Number(document.getElementById("heatNum").value);
  const res = await api().reset_heat_times(ev, heat);
  applyState(res);
  showToast("Cleared times for current heat.");
}

async function setSelectedStatus(status, clearTime) {
  if (selectedIdx === null) {
    showToast("Select a swimmer row first.");
    return;
  }
  const res = await api().set_status(selectedIdx, status, clearTime);
  applyState(res);
}

async function deleteSelected() {
  if (selectedIdx === null) {
    showToast("Select a swimmer row first.");
    return;
  }
  const res = await api().delete_participant(selectedIdx);
  selectedIdx = null;
  applyState(res);
  showToast("Swimmer removed.");
}

// --- Modal ---
function openModal(idx) {
  editingIdx = idx;
  const p = idx !== null ? state.participants[idx] : null;
  document.getElementById("modalTitle").textContent = p ? "Enter / Edit Swimmer & Time" : "Add New Swimmer";
  document.getElementById("fBib").value = p ? p.bib : "";
  document.getElementById("fName").value = p ? p.name : "";
  document.getElementById("fTeam").value = p ? p.team : "";
  document.getElementById("fAge").value = p ? p.age_group : "Open";
  document.getElementById("fEvent").value = p ? p.event : "50m Freestyle";
  document.getElementById("fHeat").value = p ? p.heat : 1;
  document.getElementById("fLane").value = p ? p.lane : 1;
  document.getElementById("fStatus").value = p ? p.status : "Pending";

  if (p && p.time_ms !== null) {
    const cs = Math.floor(p.time_ms / 10) % 100;
    const sec = Math.floor(p.time_ms / 1000) % 60;
    const min = Math.floor(Math.floor(p.time_ms / 1000) / 60);
    document.getElementById("tMin").value = String(min).padStart(2, "0");
    document.getElementById("tSec").value = String(sec).padStart(2, "0");
    document.getElementById("tCs").value = String(cs).padStart(2, "0");
    document.getElementById("tQuick").value = formatMs(p.time_ms);
  } else {
    clearModalTime(false);
  }
  document.getElementById("modalBackdrop").classList.add("open");
}

function editSelected() {
  if (selectedIdx === null) {
    showToast("Select a swimmer row first.");
    return;
  }
  openModal(selectedIdx);
}

function closeModal() {
  document.getElementById("modalBackdrop").classList.remove("open");
}

function clearModalTime(resetStatus = true) {
  document.getElementById("tMin").value = "";
  document.getElementById("tSec").value = "";
  document.getElementById("tCs").value = "";
  document.getElementById("tQuick").value = "";
  if (resetStatus) document.getElementById("fStatus").value = "Pending";
}

function syncFromParts() {
  const m = document.getElementById("tMin").value;
  const s = document.getElementById("tSec").value;
  const c = document.getElementById("tCs").value;
  if (!m && !s && !c) return;
  const mm = String(Math.max(0, Number(m || 0))).padStart(2, "0");
  const ss = String(Math.min(59, Math.max(0, Number(s || 0)))).padStart(2, "0");
  const cc = String(Math.min(99, Math.max(0, Number(c || 0)))).padStart(2, "0");
  document.getElementById("tQuick").value = `${mm}:${ss}.${cc}`;
  if (document.getElementById("fStatus").value === "Pending") {
    document.getElementById("fStatus").value = "Finished";
  }
}

function syncFromQuick() {
  const raw = document.getElementById("tQuick").value.trim();
  const match = raw.match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d{1,3}))?$/);
  if (!match) return;
  const mins = Number(match[1] || 0);
  const secs = Number(match[2]);
  const frac = (match[3] || "0").padEnd(2, "0").slice(0, 2);
  document.getElementById("tMin").value = String(mins).padStart(2, "0");
  document.getElementById("tSec").value = String(secs).padStart(2, "0");
  document.getElementById("tCs").value = frac;
  if (document.getElementById("fStatus").value === "Pending") {
    document.getElementById("fStatus").value = "Finished";
  }
}

async function saveModal() {
  const payload = {
    index: editingIdx,
    bib: document.getElementById("fBib").value.trim(),
    name: document.getElementById("fName").value.trim(),
    team: document.getElementById("fTeam").value.trim(),
    age_group: document.getElementById("fAge").value.trim() || "Open",
    event: document.getElementById("fEvent").value.trim() || "50m Freestyle",
    heat: Number(document.getElementById("fHeat").value || 1),
    lane: Number(document.getElementById("fLane").value || 1),
    time_str: document.getElementById("tQuick").value.trim(),
    status: document.getElementById("fStatus").value,
  };
  const res = await api().save_participant(payload);
  if (res.error) {
    showToast(res.error);
    return;
  }
  closeModal();
  applyState(res.state);
  showToast(res.message);
}

// --- File I/O ---
async function importCsv() {
  const res = await api().import_csv_dialog();
  if (res.error) showToast(res.error);
  else if (res.state) {
    applyState(res.state);
    showToast(res.message);
  }
}

async function exportCsv() {
  const res = await api().export_csv_dialog();
  if (res.error) showToast(res.error);
  else if (res.message) showToast(res.message);
}

async function importExcel() {
  const res = await api().import_excel_dialog();
  if (res.error) showToast(res.error);
  else if (res.state) {
    applyState(res.state);
    showToast(res.message);
  }
}

async function exportExcel() {
  const res = await api().export_excel_dialog();
  if (res.error) showToast(res.error);
  else if (res.message) showToast(res.message);
}

async function exportRankedCsv() {
  const ev = document.getElementById("lbEvent").value || "All";
  const age = document.getElementById("lbAge").value || "All";
  const res = await api().export_ranked_csv_dialog(ev, age);
  if (res.error) showToast(res.error);
  else if (res.message) showToast(res.message);
}

async function exportRankedExcel() {
  const ev = document.getElementById("lbEvent").value || "All";
  const age = document.getElementById("lbAge").value || "All";
  const res = await api().export_ranked_excel_dialog(ev, age);
  if (res.error) showToast(res.error);
  else if (res.message) showToast(res.message);
}

// --- Hardware ---
async function scanPorts() {
  const ports = await api().list_ports();
  fillSelect("comPort", ports.length ? ports : ["No COM ports found"]);
}

async function toggleSerial() {
  const port = document.getElementById("comPort").value;
  const baud = Number(document.getElementById("baudRate").value || 9600);
  const res = await api().toggle_serial(port, baud);
  if (res.error) showToast(res.error);
  else applyState(res.state);
}

async function toggleUdp() {
  const port = Number(document.getElementById("udpPort").value || 5005);
  const res = await api().toggle_udp(port);
  if (res.error) showToast(res.error);
  else applyState(res.state);
}

async function updatePadSettings() {
  const lockout = Number(document.getElementById("lockoutMs").value || 2000);
  const overwrite = document.getElementById("overwriteTouch").checked;
  await api().update_pad_settings(lockout, overwrite);
}

async function simulateSignal(sig) {
  const ev = document.getElementById("heatEvent").value;
  const heat = Number(document.getElementById("heatNum").value || 1);
  const res = await api().simulate_signal(sig, ev, heat);
  applyState(res);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Smooth 60fps LED clock animation + hardware event polling
function clockLoop() {
  const clockEl = document.getElementById("ledClock");
  if (state.running) {
    const ms = lastClockFetchMs + Math.floor(performance.now() - lastSyncPerf);
    clockEl.textContent = formatMsPrecise(ms);
  } else {
    clockEl.textContent = formatMsPrecise(state.elapsed_ms);
  }
  requestAnimationFrame(clockLoop);
}

setInterval(async () => {
  if (!api()) return;
  const ev = document.getElementById("heatEvent").value;
  const heat = Number(document.getElementById("heatNum").value || 1);
  const lbEv = document.getElementById("lbEvent").value || "All";
  const lbAge = document.getElementById("lbAge").value || "All";
  const update = await api().poll_updates(ev, heat, lbEv, lbAge);
  if (update && update.changed) {
    applyState(update.state);
  }
}, 120);

// Keyboard shortcuts
document.addEventListener("keydown", (e) => {
  const tag = (e.target && e.target.tagName) || "";
  if (["INPUT", "SELECT", "TEXTAREA"].includes(tag)) return;
  if (e.code === "Space") {
    e.preventDefault();
    toggleStopwatch();
  } else if (e.key === "r" || e.key === "R") {
    stampSelected();
  } else if (activeTab === "pool" && e.key >= "1" && e.key <= "8") {
    recordLaneTouch(Number(e.key));
  }
});

window.addEventListener("pywebviewready", async () => {
  await refreshState();
  await scanPorts();
  requestAnimationFrame(clockLoop);
});
