/* Swim Meet Pro — frontend. All rendering is signature-guarded: a view
   only repaints when its data actually changed (polling stays cheap). */
const $ = (id) => document.getElementById(id);
const els = {};
let state = { participants: [], rankings: [], standings: [], meet: {}, running: false, elapsed_ms: 0, serial_connected: false, serial_label: "Disconnected", net_connected: false, net_label: "Disconnected", tcp_connected: false, tcp_label: "Disconnected", logs: [], undo_depth: 0, redo_depth: 0 };
let selectedIdx = null, editingIdx = null, activeTab = "swimmers";
let lastClockFetchMs = 0, lastSyncPerf = performance.now(), lastClockText = "";
const sigs = {};
const changed = (key, val) => { const s = JSON.stringify(val); if (sigs[key] === s) return false; sigs[key] = s; return true; };

const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const pad = (n, l = 2) => String(n).padStart(l, "0");
function formatMs(ms) { if (ms == null || ms < 0) return "--:--.--"; ms = Math.floor(ms); return `${pad(Math.floor(ms / 60000))}:${pad(Math.floor(ms / 1000) % 60)}.${pad(Math.floor(ms / 10) % 100)}`; }
function formatMsPrecise(ms) { if (ms == null || ms < 0) ms = 0; ms = Math.floor(ms); return `${pad(Math.floor(ms / 60000))}:${pad(Math.floor(ms / 1000) % 60)}.${pad(ms % 1000, 3)}`; }

let toastTimer;
function showToast(msg) { const t = els.toast; t.textContent = msg; t.classList.add("show"); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 2600); }

/* ---------- demo adapter (browser preview only; real app uses pywebview) ---------- */
function makeDemoApi() {
  const demo = {
    running: false, accum: 0, startPerf: 0, serial: false, net: false, logs: ["[demo] Browser preview — open via run_app.bat for hardware."],
    parts: [
      ["101","Aarav Sharma","Dolphins SC","U14 Boys","50m Freestyle",1,1],["102","Rohan Verma","Aqua Stars","U14 Boys","50m Freestyle",1,2],
      ["103","Kabir Nair","Wave Riders","U14 Boys","50m Freestyle",1,3],["104","Vikram Joshi","Bluefins","U14 Boys","50m Freestyle",1,4],
      ["105","Ananya Iyer","Dolphins SC","U14 Girls","50m Freestyle",2,1],["106","Meera Menon","Aqua Stars","U14 Girls","50m Freestyle",2,2],
      ["107","Diya Patel","Wave Riders","U14 Girls","50m Freestyle",2,3],["108","Sanya Kapoor","Bluefins","U14 Girls","50m Freestyle",2,4],
      ["201","Arjun Rao","Dolphins SC","Open Men","100m Butterfly",1,1],["202","Siddharth Das","Wave Riders","Open Men","100m Butterfly",1,2],
      ["203","Karan Mehta","Bluefins","Open Men","100m Butterfly",1,3],["204","Neha Kulkarni","Aqua Stars","Open Women","100m Breaststroke",1,1],
      ["205","Pooja Reddy","Dolphins SC","Open Women","100m Breaststroke",1,2],
    ].map(([bib,name,team,age_group,event,heat,lane]) => ({bib,name,team,age_group,event,heat,lane,time_ms:null,status:"Pending",splits:[],checked_in:false})),
    undoStack: [], redoStack: [],
    meet: {name:"Demo Meet", date:"", pool_length_m:25, lane_count:8, require_checkin:false, lane_offsets_ms:{}, records:[]},
  };
  const snap = () => { demo.undoStack.push(JSON.stringify(demo.parts)); if (demo.undoStack.length > 30) demo.undoStack.shift(); demo.redoStack.length = 0; };
  const elapsed = () => demo.accum + (demo.running ? performance.now() - demo.startPerf : 0);
  const build = (lbEv = "All", lbAge = "All") => {
    const ranked = demo.parts.filter(p => (lbEv === "All" || p.event === lbEv) && (lbAge === "All" || p.age_group === lbAge))
      .slice().sort((a,b) => (a.time_ms ?? 1e12) - (b.time_ms ?? 1e12));
    const lead = ranked.find(p => p.time_ms != null)?.time_ms;
    let rank = 0, prev = null;
    const rankings = ranked.map(p => { let r = "—", gap = "—"; if (p.time_ms != null) { if (p.time_ms !== prev) rank++; prev = p.time_ms; r = String(rank); gap = p.time_ms === lead ? "Leader" : `+${((p.time_ms-lead)/1000).toFixed(2)}s`; }
      return {...p, rank: r, gap, formatted_time: formatMs(p.time_ms)}; });
    return { participants: demo.parts.map(p => ({...p, formatted_time: formatMs(p.time_ms), splits_formatted: (p.splits||[]).map(formatMs), splits: p.splits||[]})), rankings, running: demo.running,
      elapsed_ms: Math.floor(elapsed()), serial_connected: demo.serial, serial_label: demo.serial ? "COM3" : "Disconnected",
      net_connected: demo.net, net_label: demo.net ? "UDP :5005" : "Disconnected", tcp_connected: !!demo.tcp, tcp_label: demo.tcp ? "TCP :5006" : "Disconnected",
      meet: demo.meet, standings: [], undo_depth: demo.undoStack.length, redo_depth: demo.redoStack.length, logs: demo.logs };
  };
  const stamp = (p) => { p.time_ms = Math.floor(elapsed()); p.status = "Finished"; };
  return {
    get_state: async (e,a) => build(e,a),
    toggle_stopwatch: async () => { if (demo.running) { demo.accum = elapsed(); demo.running = false; } else { demo.startPerf = performance.now(); demo.running = true; } return build(); },
    reset_stopwatch: async () => { demo.running = false; demo.accum = 0; return build(); },
    stamp_participant: async (i) => elapsed() <= 0 ? {error:"Start the race clock first."} : (stamp(demo.parts[i]), {message:`Stamped ${formatMs(elapsed())} for ${demo.parts[i].name}.`, state:build()}),
    record_lane_touch: async (ev, heat, lane) => { const p = demo.parts.find(x => x.event === ev && x.heat === heat && x.lane === lane); if (!p) return {error:`No swimmer in Lane ${lane}.`}; if (elapsed() <= 0) return {error:"Start the race clock first."}; snap(); stamp(p); return {message:`Lane ${lane} (${p.name}): ${formatMs(p.time_ms)}`, state:build()}; },
    record_split: async (ev, heat, lane) => { const p = demo.parts.find(x => x.event === ev && x.heat === heat && x.lane === lane); if (!p) return {error:`No swimmer in Lane ${lane}.`}; if (elapsed() <= 0) return {error:"Start the race clock first."}; if (p.status === "Finished") return {error:`Lane ${lane} has already finished.`}; snap(); p.splits.push(Math.floor(elapsed())); return {message:`Lane ${lane} split ${formatMs(p.splits[p.splits.length-1])} (${p.name}).`, state:build()}; },
    reset_heat_times: async (ev, heat) => { snap(); demo.parts.forEach(p => { if (p.event === ev && p.heat === heat) { p.time_ms = null; p.status = "Pending"; p.splits = []; } }); return build(); },
    set_status: async (i, s, clear) => { snap(); demo.parts[i].status = s; if (clear) demo.parts[i].time_ms = null; return build(); },
    set_checked_in: async (i, v) => { snap(); demo.parts[i].checked_in = !!v; return build(); },
    delete_participant: async (i) => { snap(); demo.parts.splice(i,1); return build(); },
    save_participant: async (pl) => { if (!pl.bib || !pl.name) return {error:"Bib and name are required."};
      const prev = pl.index != null ? demo.parts[pl.index] : null;
      const p = {...pl, heat:+pl.heat||1, lane:+pl.lane||1, time_ms: parseDemoTime(pl.time_str), splits: prev?.splits||[], checked_in: prev?.checked_in||false};
      if (p.time_ms != null && p.status === "Pending") p.status = "Finished";
      snap();
      if (prev) demo.parts[pl.index] = p; else demo.parts.push(p);
      return {message:`Saved ${p.name}.`, state:build()}; },
    undo: async () => { if (demo.undoStack.length) { demo.redoStack.push(JSON.stringify(demo.parts)); demo.parts = JSON.parse(demo.undoStack.pop()); } return build(); },
    redo: async () => { if (demo.redoStack.length) { demo.undoStack.push(JSON.stringify(demo.parts)); demo.parts = JSON.parse(demo.redoStack.pop()); } return build(); },
    false_start: async () => { demo.running = false; demo.accum = 0; demo.logs.push("FALSE START / RECALL (demo)"); return build(); },
    save_meet: async (payload) => { demo.meet = {...demo.meet, ...payload}; demo.logs.push("Meet settings saved (demo)"); return build(); },
    import_csv_dialog: async () => ({error:"Preview mode — use the desktop app to import."}),
    export_csv_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    import_excel_dialog: async () => ({error:"Preview mode — use the desktop app to import."}),
    export_excel_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_ranked_csv_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_ranked_excel_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_heat_sheet_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_results_html_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_standings_csv_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    export_standings_excel_dialog: async () => ({message:"Preview mode — exports need the desktop app."}),
    list_ports: async () => [],
    toggle_serial: async () => { demo.serial = !demo.serial; demo.logs.push(demo.serial ? "Connected (demo)" : "Disconnected"); return {state:build()}; },
    toggle_udp: async () => { demo.net = !demo.net; demo.logs.push(demo.net ? "Listening UDP :5005 (demo)" : "UDP stopped"); return {state:build()}; },
    toggle_tcp: async () => { demo.tcp = !demo.tcp; demo.logs.push(demo.tcp ? "Listening TCP :5006 (demo)" : "TCP stopped"); return {state:build()}; },
    update_pad_settings: async () => {},
    simulate_signal: async (sig, ev, heat) => { demo.logs.push(`SIM ${sig}`);
      if (sig === "START" && !demo.running) { demo.accum = 0; demo.startPerf = performance.now(); demo.running = true; }
      const m = sig.match(/LANE:(\d)/); if (m) { const p = demo.parts.find(x => x.event === ev && x.heat === heat && x.lane === +m[1]); if (p && elapsed() > 0) stamp(p); }
      return build(); },
    poll_updates: async () => ({changed:false}),
  };
}
function parseDemoTime(s) { const m = String(s||"").trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d{1,3}))?$/); if (!m) return null; return ((+m[1]||0)*60 + +m[2]) * 1000 + (+(m[3]||"0").padEnd(3,"0")); }
let apiFn = null;
const api = () => apiFn;

/* ---------- state → views ---------- */
function applyState(res) {
  if (!res || !res.participants) return;
  state = res; lastClockFetchMs = res.elapsed_ms; lastSyncPerf = performance.now();
  updateHeader(); populateFilters(); renderStats(); renderSwimmers(); renderSelectedBar(); renderPool(); renderPodium(); renderLeaderboard(); renderStandings(); renderMeet(); renderLog();
  els.ledClock.classList.toggle("racing", !!state.running);
  els.startBtn.classList.toggle("paused-state", !state.running && state.elapsed_ms > 0);
}
function updateHeader() {
  const key = [state.running, state.elapsed_ms > 0, state.serial_connected, state.serial_label, state.net_connected, state.net_label, state.tcp_connected, state.tcp_label, state.undo_depth, state.redo_depth].join("|");
  if (!changed("header", key)) return;
  const b = els.raceBadge, btn = els.startBtn;
  if (state.running) { b.className = "pill racing"; b.innerHTML = '<span class="dot"></span>RACING'; btn.textContent = "Pause"; btn.className = "btn btn-danger"; }
  else if (state.elapsed_ms > 0) { b.className = "pill paused"; b.innerHTML = '<span class="dot"></span>PAUSED'; btn.textContent = "Resume"; btn.className = "btn btn-cyan"; }
  else { b.className = "pill"; b.innerHTML = '<span class="dot"></span>READY'; btn.textContent = "Start race"; btn.className = "btn btn-cyan"; }
  const parts = [];
  if (state.serial_connected) parts.push(`Serial ${state.serial_label}`);
  if (state.net_connected) parts.push(state.net_label);
  if (state.tcp_connected) parts.push(state.tcp_label);
  if (els.undoBtn) els.undoBtn.disabled = !state.undo_depth;
  if (els.redoBtn) els.redoBtn.disabled = !state.redo_depth;
  if (els.tcpBtn) { els.tcpBtn.textContent = state.tcp_connected ? `Stop ${state.tcp_label}` : "Start TCP listener"; els.tcpBtn.className = "btn " + (state.tcp_connected ? "btn-danger" : "btn-primary"); }
  const pb = els.padBadge;
  pb.className = "pill" + (parts.length ? " connected" : "");
  pb.innerHTML = `<span class="dot"></span>${parts.length ? esc(parts.join(" · ")) : "Touchpad offline"}`;
  els.serialBtn.textContent = state.serial_connected ? `Disconnect (${state.serial_label})` : "Connect serial";
  els.serialBtn.className = "btn " + (state.serial_connected ? "btn-danger" : "btn-primary");
  els.udpBtn.textContent = state.net_connected ? `Stop ${state.net_label}` : "Start UDP listener";
  els.udpBtn.className = "btn " + (state.net_connected ? "btn-danger" : "btn-primary");
}
function fillSelect(id, options) {
  const sel = els[id]; if (!changed("sel:" + id, options)) return;
  const prev = sel.value;
  sel.innerHTML = options.map(o => `<option value="${esc(o)}">${esc(o)}</option>`).join("");
  if (options.includes(prev)) sel.value = prev;
}
function populateFilters() {
  const events = [...new Set(state.participants.map(p => p.event).filter(Boolean))].sort();
  const ages = [...new Set(state.participants.map(p => p.age_group).filter(Boolean))].sort();
  fillSelect("filterEvent", ["All", ...events]); fillSelect("filterAge", ["All", ...ages]);
  fillSelect("lbEvent", ["All", ...events]); fillSelect("lbAge", ["All", ...ages]);
  fillSelect("heatEvent", events.length ? events : ["—"]);
  const ev = els.heatEvent.value;
  fillSelect("heatNum", [...new Set(state.participants.filter(p => p.event === ev).map(p => String(p.heat)))].sort((a,b) => a-b));
}
function renderStats() {
  const fin = state.participants.filter(p => p.status === "Finished").length;
  for (const [id, val] of [["statTotal", state.participants.length], ["statFinished", fin], ["statPending", state.participants.length - fin]]) {
    const el = els[id];
    if (el.textContent !== String(val)) { el.textContent = val; el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); }
  }
}
const badge = (s) => s === "Finished" ? '<span class="badge badge-finished">Finished</span>' : s === "DNF" ? '<span class="badge badge-warn">DNF</span>' : (s === "DNS" || s === "DQ") ? `<span class="badge badge-danger">${s}</span>` : '<span class="badge badge-pending">Pending</span>';

function renderSwimmers() {
  const q = els.searchInput.value.trim().toLowerCase(), evF = els.filterEvent.value || "All", ageF = els.filterAge.value || "All";
  const list = state.participants.map((p,i) => ({p,i})).filter(({p}) => (evF === "All" || p.event === evF) && (ageF === "All" || p.age_group === ageF) &&
    (!q || p.name.toLowerCase().includes(q) || p.bib.toLowerCase().includes(q) || (p.team||"").toLowerCase().includes(q)));
  if (!changed("swimmers", [list.map(x => x.i), q, evF, ageF, selectedIdx, state.participants.map(p => p.time_ms + p.status + (p.splits||[]).join(",") + p.checked_in)])) return;
  els.swimmersBody.innerHTML = list.length ? list.map(({p,i}) => `
    <tr data-idx="${i}" class="${i === selectedIdx ? "selected" : ""}">
      <td class="mono" style="font-weight:700">${esc(p.bib)}</td>
      <td style="font-weight:700">${p.checked_in ? '<span class="checkin-mark" title="Checked in">✓</span>' : ""}${esc(p.name)}</td>
      <td class="muted">${esc(p.team || "—")}</td><td>${esc(p.age_group)}</td><td>${esc(p.event)}</td>
      <td class="mono">${p.heat}</td><td class="mono">${p.lane}</td>
      <td class="mono" style="font-weight:800">${esc(p.formatted_time)}</td>
      <td class="mono muted">${esc((p.splits_formatted || (p.splits||[]).map(formatMs)).join(" · "))}</td><td>${badge(p.status)}</td></tr>`).join("")
    : `<tr class="empty"><td colspan="10">No swimmers match. <button class="btn btn-primary btn-sm" data-act="add" style="margin-left:8px">+ Add one</button></td></tr>`;
}
function renderSelectedBar() {
  const p = selectedIdx != null ? state.participants[selectedIdx] : null;
  if (!changed("selbar", p ? [selectedIdx, p.name, p.bib, p.lane, p.event, p.formatted_time] : null)) return;
  els.selectedBar.hidden = !p;
  if (p) { els.selectedName.textContent = `${p.name}`; els.selectedMeta.textContent = `#${p.bib} · ${p.event} · Lane ${p.lane} · ${p.formatted_time}`; }
}
function renderPool() {
  const ev = els.heatEvent.value, heat = Number(els.heatNum.value);
  const list = state.participants.filter(p => p.event === ev && p.heat === heat).sort((a,b) => a.lane - b.lane);
  if (!changed("pool", [ev, heat, state.running, state.meet?.require_checkin, list.map(p => p.lane + p.time_ms + p.status + (p.splits||[]).join(",") + p.checked_in)])) return;
  // Official lane-rope colours: 1/8 green · 2/7 blue · 3/6 yellow · 4/5 red
  const rope = {1:"#0a7a3d",8:"#0a7a3d",2:"#1457a8",7:"#1457a8",3:"#e3a008",6:"#e3a008",4:"#d8230f",5:"#d8230f"};
  els.poolDeck.innerHTML = list.length ? list.map((p) => {
    const fin = p.status === "Finished";
    return `<article class="lane-card ${fin ? "finished" : ""}" style="--lane:${rope[p.lane] || "#888"}">
      <div class="lane-top">
        <div><div class="lane-label">Lane</div><div class="lane-num">${p.lane}</div></div>
        <div><div class="lane-name">#${esc(p.bib)} ${esc(p.name)}</div><div class="lane-meta">${esc(p.team || "Independent")} · ${esc(p.age_group)}</div></div>
        <span class="spacer"></span>${fin ? '<span class="badge badge-finished">Finished</span>' : state.meet?.require_checkin && !p.checked_in ? '<span class="badge badge-warn">Not checked in</span>' : state.running ? '<span class="badge" style="border-color:var(--red);color:var(--red);background:#fff">Armed</span>' : '<span class="badge badge-pending">Standby</span>'}</div>
      ${(p.splits||[]).length ? `<div class="lane-splits">Splits: ${(p.splits_formatted || p.splits.map(formatMs)).map((s,j) => `<b>${s}</b>`).join(" · ")}</div>` : ""}
      <div class="lane-bottom"><div class="lane-time ${fin ? "" : "pending"}">${esc(p.formatted_time)}</div>
        ${fin ? "" : `<button class="btn" data-act="split" data-lane="${p.lane}" title="Record intermediate split (Shift+${p.lane})">Split</button>`}
        <button class="btn ${fin ? "" : "btn-primary"}" data-act="touch" data-lane="${p.lane}">${fin ? "Re-touch" : `Touch lane ${p.lane}`}</button></div>
    </article>`; }).join("")
    : '<div style="color:var(--muted);text-align:center;padding:34px;grid-column:1/-1">No swimmers in this heat yet.<br><button class="btn btn-primary btn-sm" data-act="add" style="margin-top:10px">Add swimmer</button></div>';
}
function renderPodium() { /* Results are a flat ranked table — no podium graphic. Kept as a no-op for call-site compatibility. */ }
function renderLeaderboard() {
  if (!changed("lb", state.rankings.map(r => r.rank + r.bib + r.formatted_time + r.status + r.gap))) return;
  els.leaderboardBody.innerHTML = state.rankings.length ? state.rankings.map((r,k) => {
    return `<tr class="rank-${r.rank}"><td class="mono" style="font-weight:700">${esc(r.rank)}${r.is_record ? ' <span class="badge badge-danger" title="New meet record">MR</span>' : ""}</td>
      <td>${esc(r.event)}</td><td>${esc(r.age_group)}</td><td class="mono">${esc(r.bib)}</td><td style="font-weight:700">${esc(r.name)}</td>
      <td class="muted">${esc(r.team || "—")}</td><td class="mono">H${r.heat}/L${r.lane}</td>
      <td class="mono" style="font-weight:800">${esc(r.formatted_time)}</td><td class="mono muted">${esc(r.gap)}</td><td>${badge(r.status)}</td></tr>`; }).join("")
    : '<tr class="empty"><td colspan="10">No results yet — stamp a time in the roster or tap a lane in Live.</td></tr>';
}
const POINTS = [9,7,6,5,4,3,2,1];
function computeStandingsFromRankings(rankings) {
  const fin = rankings.filter(r => /^\d+$/.test(r.rank));
  const teams = {};
  let i = 0;
  while (i < fin.length) {
    const r0 = fin[i]; let j = i; const tied = [];
    while (j < fin.length && fin[j].rank === r0.rank && fin[j].event === r0.event && fin[j].age_group === r0.age_group) { tied.push(fin[j]); j++; }
    const rankNum = Number(r0.rank);
    const span = POINTS.slice(rankNum - 1, rankNum - 1 + tied.length);
    const each = span.length ? span.reduce((a,b) => a+b, 0) / tied.length : 0;
    for (const t of tied) {
      const row = teams[t.team || "—"] ??= {team: t.team || "—", points: 0, gold: 0, silver: 0, bronze: 0};
      row.points += each;
      if (rankNum === 1) row.gold++; else if (rankNum === 2) row.silver++; else if (rankNum === 3) row.bronze++;
    }
    i = j;
  }
  return Object.values(teams).sort((a,b) => b.points - a.points || b.gold - a.gold || b.silver - a.silver || a.team.localeCompare(b.team));
}
function renderStandings() {
  const rows = (state.standings && state.standings.length) ? state.standings : computeStandingsFromRankings(state.rankings || []);
  if (!changed("standings", rows)) return;
  els.standingsBody.innerHTML = rows.length ? rows.map((r,k) => `
    <tr style="cursor:default"><td class="mono" style="font-weight:700">${k+1}</td>
    <td style="font-weight:700">${esc(r.team)}</td><td class="mono" style="font-weight:800">${Number(r.points).toFixed(1).replace(/\.0$/,"")}</td>
    <td class="mono">${r.gold}</td><td class="mono">${r.silver}</td><td class="mono">${r.bronze}</td></tr>`).join("")
    : '<tr class="empty"><td colspan="6">No finished swimmers yet — standings appear after the first finishes.</td></tr>';
}
function renderSimPads(count) {
  els.padGrid.innerHTML = Array.from({length: count}, (_,i) => `<button class="pad" data-act="sim" data-signal="LANE:${i+1}">Lane ${i+1}</button>`).join("");
}
function renderMeet() {
  const meet = state.meet || {};
  const label = els.meetLabel;
  if (label) {
    const bits = [meet.name, meet.date && `${meet.date}`, meet.pool_length_m && `${meet.pool_length_m}m`].filter(Boolean);
    label.hidden = !bits.length;
    label.textContent = bits.join(" · ");
  }
  if (!changed("meet", meet)) return;
  renderSimPads(Number(meet.lane_count || 8));
  const activeId = document.activeElement?.id || "";
  const editing = ["meetName","meetDate","meetPool","meetLanes","meetCheckin","recordsText"].includes(activeId) || document.activeElement?.classList?.contains("offset-input");
  if (editing) return;
  if (els.meetName) els.meetName.value = meet.name || "";
  if (els.meetDate) els.meetDate.value = meet.date || "";
  if (els.meetPool) els.meetPool.value = String(meet.pool_length_m || 25);
  if (els.meetLanes) els.meetLanes.value = String(meet.lane_count || 8);
  if (els.meetCheckin) els.meetCheckin.checked = !!meet.require_checkin;
  if (els.recordsText) els.recordsText.value = (meet.records || []).map(r => `${r.event} | ${r.category} | ${formatMs(r.time_ms)} | ${r.holder || ""}`).join("\n");
  if (els.laneOffsets) {
    const n = Number(meet.lane_count || 8), offs = meet.lane_offsets_ms || {};
    els.laneOffsets.innerHTML = Array.from({length: n}, (_,i) => `<label class="field-row" style="width:auto"><span style="width:auto">L${i+1}</span><input class="input offset-input" type="number" data-lane="${i+1}" value="${esc(offs[String(i+1)] ?? 0)}"></label>`).join("");
  }
}
function parseTimeMs(s) {
  const m = String(s || "").trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d{1,3}))?$/);
  if (!m || +m[2] >= 60) return null;
  return ((+m[1] || 0) * 60 + +m[2]) * 1000 + +(m[3] || "0").padEnd(3, "0");
}
function renderLog() {
  if (!changed("log", state.logs)) return;
  const el = els.hwLog;
  el.innerHTML = state.logs.map(l => `<div>${esc(l)}</div>`).join("") || '<div class="muted">No signals yet.</div>';
  el.scrollTop = el.scrollHeight;
}

/* ---------- tabs ---------- */
function movePill() {
  const btn = document.querySelector(`.tab-btn[data-tab="${activeTab}"]`);
  if (!btn) return;
  els.tabPill.style.width = btn.offsetWidth + "px";
  els.tabPill.style.transform = `translateX(${btn.offsetLeft - 4}px)`;
}
function switchTab(tab) {
  activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === `tab-${tab}`));
  movePill();
  if (tab === "pool") renderPool();
  if (tab === "podium") { renderPodium(); renderLeaderboard(); renderStandings(); }
}

/* ---------- actions ---------- */
async function call(fn, ...args) { try { return await apiFn[fn](...args); } catch (e) { showToast(String(e.message || e)); } }
async function bump(res) { if (!res) return; if (res.error) return showToast(res.error); applyState(res.state || res); if (res.message) showToast(res.message); }
const needSelection = () => { if (selectedIdx == null) showToast("Select a swimmer first."); return selectedIdx != null; };
function armConfirm(btn, label, fn) {
  if (btn.dataset.armed) { btn.dataset.armed = ""; btn.textContent = btn.dataset.orig || label; fn(); return; }
  btn.dataset.orig = btn.textContent; btn.dataset.armed = "1"; btn.textContent = label;
  setTimeout(() => { if (btn.dataset.armed) { btn.dataset.armed = ""; btn.textContent = btn.dataset.orig; } }, 3000);
}

const actions = {
  "tab": (el) => switchTab(el.dataset.tabName),
  "toggle-clock": async () => bump(await call("toggle_stopwatch")),
  "reset-clock": async () => bump(await call("reset_stopwatch")),
  "stamp-selected": async () => { if (needSelection()) bump(await call("stamp_participant", selectedIdx)); },
  "add": () => openModal(null),
  "edit-selected": () => { if (needSelection()) openModal(selectedIdx); },
  "status": async (el) => { if (needSelection()) bump(await call("set_status", selectedIdx, el.dataset.status, el.dataset.clear === "1")); },
  "delete-selected": (el) => armConfirm(el, "Tap again to delete", async () => { await call("delete_participant", selectedIdx); selectedIdx = null; refreshFromApi(); }),
  "reset-heat": (el) => armConfirm(el, "Tap again to clear", async () => { bump(await call("reset_heat_times", els.heatEvent.value, Number(els.heatNum.value || 1))); showToast("Heat times cleared."); }),
  "touch": async (el) => bump(await call("record_lane_touch", els.heatEvent.value, Number(els.heatNum.value || 1), Number(el.dataset.lane))),
  "import-csv": async () => bump(await call("import_csv_dialog")),
  "import-xlsx": async () => bump(await call("import_excel_dialog")),
  "export-csv": async () => { const r = await call("export_csv_dialog"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-xlsx": async () => { const r = await call("export_excel_dialog"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-ranked-csv": async () => { const r = await call("export_ranked_csv_dialog", els.lbEvent.value || "All", els.lbAge.value || "All"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-ranked-xlsx": async () => { const r = await call("export_ranked_excel_dialog", els.lbEvent.value || "All", els.lbAge.value || "All"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "scan": async () => { const ports = await call("list_ports"); fillSelect("comPort", ports?.length ? ports : ["No COM ports found"]); showToast(ports?.length ? `${ports.length} port(s) found.` : "No COM ports found."); },
  "toggle-serial": async () => bump(await call("toggle_serial", els.comPort.value, Number(els.baudRate.value || 9600))),
  "toggle-udp": async () => bump(await call("toggle_udp", Number(els.udpPort.value || 5005))),
  "toggle-tcp": async () => bump(await call("toggle_tcp", Number(els.tcpPort.value || 5006))),
  "undo": async () => bump(await call("undo")),
  "redo": async () => bump(await call("redo")),
  "false-start": (el) => armConfirm(el, "Tap again: recall heat", async () => { bump(await call("false_start")); showToast("Heat recalled — clock reset."); }),
  "split": async (el) => bump(await call("record_split", els.heatEvent.value, Number(els.heatNum.value || 1), Number(el.dataset.lane))),
  "checkin": async () => { if (!needSelection()) return; const p = state.participants[selectedIdx]; bump(await call("set_checked_in", selectedIdx, !p.checked_in)); showToast(p.checked_in ? `${p.name} unchecked.` : `${p.name} checked in.`); },
  "save-meet": async () => {
    const records = []; let bad = 0;
    for (const line of els.recordsText.value.split("\n")) {
      const t = line.trim(); if (!t) continue;
      const [event, category, time, holder] = t.split("|").map(s => (s || "").trim());
      const ms = parseTimeMs(time);
      if (!event || !category || ms == null) { bad++; continue; }
      records.push({event, category, time_ms: ms, holder: holder || ""});
    }
    if (bad) showToast(`${bad} record line(s) skipped — format: Event | Category | 28.45 | Holder`);
    const offsets = {};
    document.querySelectorAll(".offset-input").forEach(inp => { const v = Number(inp.value || 0); if (v) offsets[inp.dataset.lane] = Math.trunc(v); });
    bump(await call("save_meet", {name: els.meetName.value.trim(), date: els.meetDate.value, pool_length_m: Number(els.meetPool.value || 25),
      lane_count: Number(els.meetLanes.value || 8), require_checkin: els.meetCheckin.checked, lane_offsets_ms: offsets, records}));
    showToast("Meet settings saved.");
  },
  "export-heat-sheet": async () => { const r = await call("export_heat_sheet_dialog"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-results-html": async () => { const r = await call("export_results_html_dialog", els.lbEvent.value || "All", els.lbAge.value || "All"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-standings-csv": async () => { const r = await call("export_standings_csv_dialog"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "export-standings-xlsx": async () => { const r = await call("export_standings_excel_dialog"); if (r?.error) showToast(r.error); else if (r?.message) showToast(r.message); },
  "sim": async (el) => { el.classList.add("hit"); setTimeout(() => el.classList.remove("hit"), 450); bump(await call("simulate_signal", el.dataset.signal, els.heatEvent.value, Number(els.heatNum.value || 1))); },
  "close-modal": () => els.modalBackdrop.classList.remove("open"),
  "clear-time": () => clearModalTime(true),
  "stamp-modal": () => { const ms = state.running ? lastClockFetchMs + (performance.now() - lastSyncPerf) : state.elapsed_ms; if (ms <= 0) return showToast("Start the race clock first."); els.tQuick.value = formatMs(ms); syncFromQuick(); },
  "save-modal": async () => {
    const payload = { index: editingIdx, bib: els.fBib.value.trim(), name: els.fName.value.trim(), team: els.fTeam.value.trim(),
      age_group: els.fAge.value.trim() || "Open", event: els.fEvent.value.trim() || "50m Freestyle",
      heat: Number(els.fHeat.value || 1), lane: Number(els.fLane.value || 1), time_str: els.tQuick.value.trim(), status: els.fStatus.value };
    const res = await call("save_participant", payload);
    if (!res) return;
    if (res.error) return showToast(res.error);
    els.modalBackdrop.classList.remove("open"); applyState(res.state); if (res.message) showToast(res.message);
  },
};
async function refreshFromApi() { const lbE = els.lbEvent?.value || "All", lbA = els.lbAge?.value || "All"; const res = await call("get_state", lbE, lbA); if (res?.participants) { applyState(res); return true; } return false; }

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act]");
  if (el && actions[el.dataset.act]) {
    actions[el.dataset.act](el, e);
    return;
  }
  const tr = e.target.closest("#swimmersBody tr[data-idx]");
  if (tr) { selectedIdx = Number(tr.dataset.idx); renderSwimmers(); renderSelectedBar(); }
});
document.addEventListener("dblclick", (e) => { const tr = e.target.closest("#swimmersBody tr[data-idx]"); if (tr) openModal(Number(tr.dataset.idx)); });
els.modalBackdrop?.addEventListener?.("click", (e) => { if (e.target === els.modalBackdrop) actions["close-modal"](); });

/* ---------- modal ---------- */
function openModal(idx) {
  editingIdx = idx; const p = idx != null ? state.participants[idx] : null;
  els.modalTitle.textContent = p ? "Edit swimmer" : "Add swimmer";
  els.fBib.value = p ? p.bib : ""; els.fName.value = p ? p.name : ""; els.fTeam.value = p ? p.team : "";
  els.fAge.value = p ? p.age_group : "Open"; els.fEvent.value = p ? p.event : "50m Freestyle";
  els.fHeat.value = p ? p.heat : 1; els.fLane.value = p ? p.lane : 1; els.fStatus.value = p ? p.status : "Pending";
  if (p && p.time_ms != null) {
    els.tMin.value = pad(Math.floor(p.time_ms / 60000)); els.tSec.value = pad(Math.floor(p.time_ms / 1000) % 60); els.tCs.value = pad(Math.floor(p.time_ms / 10) % 100);
    els.tQuick.value = formatMs(p.time_ms);
  } else clearModalTime(false);
  els.modalBackdrop.classList.add("open");
  setTimeout(() => (p ? els.fName : els.fBib).focus(), 60);
}
function clearModalTime(resetStatus = true) { els.tMin.value = els.tSec.value = els.tCs.value = els.tQuick.value = ""; if (resetStatus) els.fStatus.value = "Pending"; }
function markFinished() { if (els.fStatus.value === "Pending") els.fStatus.value = "Finished"; }
function syncFromParts() {
  const m = els.tMin.value, s = els.tSec.value, c = els.tCs.value;
  if (!m && !s && !c) return;
  els.tQuick.value = `${pad(Math.min(99, Math.max(0, +m || 0)))}:${pad(Math.min(59, Math.max(0, +s || 0)))}.${pad(Math.min(99, Math.max(0, +c || 0)))}`; markFinished();
}
function syncFromQuick() {
  const m = els.tQuick.value.trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d{1,3}))?$/); if (!m) return;
  els.tMin.value = pad(+m[1] || 0); els.tSec.value = pad(+m[2]); els.tCs.value = (m[3] || "0").padEnd(2, "0").slice(0, 2); markFinished();
}

/* ---------- clock + polling (only repaint on visible change) ---------- */
function clockLoop() {
  const ms = state.running ? lastClockFetchMs + (performance.now() - lastSyncPerf) : state.elapsed_ms;
  const txt = formatMsPrecise(ms);
  if (txt !== lastClockText) { lastClockText = txt; els.ledClock.textContent = txt; }
  requestAnimationFrame(clockLoop);
}
setInterval(async () => {
  if (!apiFn || document.hidden || apiFn._demo) return;
  const upd = await apiFn.poll_updates(els.heatEvent.value, Number(els.heatNum.value || 1), els.lbEvent.value || "All", els.lbAge.value || "All").catch(() => null);
  if (upd?.changed && upd.state) applyState(upd.state);
}, 150);

/* ---------- keyboard ---------- */
document.addEventListener("keydown", (e) => {
  const tag = (e.target?.tagName || "");
  const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(tag);
  if (e.key === "Escape") { els.modalBackdrop.classList.remove("open"); return; }
  if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z") && !els.modalBackdrop.classList.contains("open")) {
    e.preventDefault(); actions[e.shiftKey ? "redo" : "undo"](); return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key === "y") { e.preventDefault(); actions["redo"](); return; }
  if (typing) { if (e.key === "Enter" && els.modalBackdrop.classList.contains("open")) actions["save-modal"](); return; }
  if (e.code === "Space" || e.key === " ") { e.preventDefault(); actions["toggle-clock"](); }
  else if (e.key === "r" || e.key === "R") actions["stamp-selected"]();
  else if (e.key === "/") { e.preventDefault(); switchTab("swimmers"); els.searchInput.focus(); }
  else if (activeTab === "pool" && e.shiftKey && /^Digit\d$/.test(e.code)) {
    const lane = e.code === "Digit0" ? 10 : Number(e.code.slice(5));
    document.querySelector(`[data-act="split"][data-lane="${lane}"]`)?.click();
  }
  else if (activeTab === "pool" && ((e.key >= "1" && e.key <= "9") || e.key === "0")) {
    const lane = e.key === "0" ? 10 : Number(e.key);
    document.querySelector(`[data-act="touch"][data-lane="${lane}"]`)?.click();
  }
});

/* ---------- init ---------- */
let initRunning = false, initDone = false, listenersDone = false, clockStarted = false;
async function init() {
  if (initRunning || initDone) return;
  initRunning = true;
  ["raceBadge","padBadge","ledClock","startBtn","toast","searchInput","filterEvent","filterAge","lbEvent","lbAge","heatEvent","heatNum",
   "swimmersBody","leaderboardBody","poolDeck","hwLog","selectedBar","selectedName","selectedMeta","serialBtn","udpBtn",
   "comPort","baudRate","udpPort","tcpPort","tcpBtn","lockoutMs","overwriteTouch","statTotal","statFinished","statPending","tabPill","padGrid",
   "meetLabel","undoBtn","redoBtn","standingsBody","meetName","meetDate","meetPool","meetLanes","meetCheckin","recordsText","laneOffsets",
   "modalBackdrop","modalTitle","fBib","fName","fTeam","fAge","fEvent","fHeat","fLane","fStatus","tMin","tSec","tCs","tQuick"].forEach(id => els[id] = $(id));

  renderSimPads(8);
  if (!listenersDone) { listenersDone = true;
  els.searchInput.addEventListener("input", renderSwimmers);
  els.filterEvent.addEventListener("change", renderSwimmers);
  els.filterAge.addEventListener("change", renderSwimmers);
  els.lbEvent.addEventListener("change", refreshFromApi);
  els.lbAge.addEventListener("change", refreshFromApi);
  els.heatEvent.addEventListener("change", renderPool);
  els.heatNum.addEventListener("change", renderPool);
  els.lockoutMs.addEventListener("change", async () => { await call("update_pad_settings", Number(els.lockoutMs.value || 2000), els.overwriteTouch.checked); showToast("Touchpad settings saved."); });
  els.overwriteTouch.addEventListener("change", async () => { await call("update_pad_settings", Number(els.lockoutMs.value || 2000), els.overwriteTouch.checked); });
  els.tMin.addEventListener("input", syncFromParts); els.tSec.addEventListener("input", syncFromParts); els.tCs.addEventListener("input", syncFromParts);
  els.tQuick.addEventListener("input", syncFromQuick);
  els.modalBackdrop.addEventListener("click", (e) => { if (e.target === els.modalBackdrop) els.modalBackdrop.classList.remove("open"); });
  window.addEventListener("resize", movePill);
  }

  // The pywebview bridge may appear after DOMContentLoaded (notably in the
  // frozen .exe). Wait briefly, but never cache a failed first load — the
  // pywebviewready listener re-runs init() until a state actually arrives.
  apiFn = window.pywebview?.api || (apiFn && apiFn._demo ? null : apiFn) || null;
  if (!apiFn) {
    await new Promise(r => setTimeout(r, 700));
    apiFn = window.pywebview?.api || null;
  }
  if (!apiFn) { apiFn = makeDemoApi(); apiFn._demo = true; }
  const ok = await refreshFromApi();
  if (!ok && !apiFn._demo) { initRunning = false; return; } // retry on pywebviewready
  if (!apiFn._demo) { const ports = await call("list_ports"); fillSelect("comPort", ports?.length ? ports : ["No COM ports found"]); }
  else fillSelect("comPort", ["No COM ports found"]);
  movePill();
  if (!clockStarted) { clockStarted = true; requestAnimationFrame(() => { movePill(); requestAnimationFrame(clockLoop); }); }
  initDone = true;
  initRunning = false;
}
window.addEventListener("pywebviewready", () => { if (apiFn && apiFn._demo) initDone = false; init(); });
document.addEventListener("DOMContentLoaded", init);
if (document.readyState !== "loading") init();
