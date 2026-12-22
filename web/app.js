/**
 * ClutchPulse Desktop Dashboard — Clutch Autopsy Studio
 * Real-time telemetry visualization with Canvas charts
 */

// ─── Constants ──────────────────────────────────────────────
const WS_URL = `ws://${location.host}/ws/live`;
const API_BASE = '/api';
const CHART_COLORS = {
  stress: '#EF4444',
  tremor: '#10B981',
  panic: '#F59E0B',
  tilt: '#06B6D4',
  grid: '#232B35',
  text: '#9CA3AF',
  bg: '#0B0E11'
};
const STATE_COLORS = {
  calm: '#10B981',
  caution: '#F59E0B',
  panic: '#EF4444'
};
const EVENT_COLORS = {
  panic_spike: '#EF4444',
  aim_tremor_surge: '#F59E0B',
  tilt_warning: '#F59E0B',
  peak_composure_streak: '#10B981',
  gsi_event: '#06B6D4'
};

// ─── State ──────────────────────────────────────────────────
let ws = null;
let reconnectAttempts = 0;
const MAX_RECONNECT_ATTEMPTS = 10;
const RECONNECT_BASE_DELAY = 1000;

let liveChart = null;
let trendChart = null;
let autopsyChart = null;
let gaugeChart = null;

let telemetryHistory = {
  stress: [],
  tremor: [],
  panic: [],
  tilt: [],
  apm: [],
  timestamps: []
};
const MAX_HISTORY = 300; // 30 seconds at 10Hz

let currentSessionId = null;
let currentSessionData = null;
let wsClients = 0;

// ─── Utility Functions ──────────────────────────────────────
function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }
function lerp(a, b, t) { return a + (b - a) * t; }
function getStateColor(value) {
  if (value >= 70) return STATE_COLORS.panic;
  if (value >= 40) return STATE_COLORS.caution;
  return STATE_COLORS.calm;
}
function formatDuration(sec) {
  if (!sec) return '—';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}
function formatTime(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString();
}
function debounce(fn, ms) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

// ─── WebSocket Connection ───────────────────────────────────
function connectWS() {
  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    reconnectAttempts = 0;
    updateConnectionStatus(true);
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      handleWSMessage(msg);
    } catch (e) {
      console.error('WS parse error:', e);
    }
  };

  ws.onclose = () => {
    updateConnectionStatus(false);
    scheduleReconnect();
  };

  ws.onerror = (err) => {
    console.error('WS error:', err);
  };
}

function scheduleReconnect() {
  if (reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
    console.log('Max reconnect attempts reached');
    return;
  }
  const delay = RECONNECT_BASE_DELAY * Math.pow(1.5, reconnectAttempts);
  reconnectAttempts++;
  setTimeout(connectWS, delay);
}

function updateConnectionStatus(connected) {
  const indicator = document.getElementById('liveIndicator');
  if (indicator) {
    indicator.classList.toggle('active', connected);
  }
  const hudStatus = document.getElementById('hudConnectionStatus');
  const hudText = document.getElementById('hudConnectionText');
  if (hudStatus && hudText) {
    hudStatus.classList.toggle('active', connected);
    hudText.textContent = connected ? 'Live' : 'Reconnecting...';
  }
}

// ─── WebSocket Message Handler ──────────────────────────────
function handleWSMessage(msg) {
  switch (msg.type) {
    case 'telemetry':
      handleTelemetry(msg.frame, msg.events, msg.session);
      break;
  }
}

function handleTelemetry(frame, events, session) {
  // Update live telemetry cards
  updateLiveCards(frame);

  // Update session info
  if (session) {
    updateSessionInfo(session);
  }

  // Add to history
  addToHistory(frame);

  // Update live chart
  updateLiveChart();

  // Handle events
  if (events && events.length) {
    events.forEach(e => addLiveEvent(e));
  }
}

function updateLiveCards(frame) {
  const cards = {
    liveStress: { val: frame.stress, unit: '/100' },
    liveTremor: { val: frame.tremor, unit: '/100' },
    livePanic: { val: frame.click_panic, unit: '/100' },
    liveTilt: { val: frame.tilt, unit: '/100' }
  };

  Object.entries(cards).forEach(([id, data]) => {
    const el = document.getElementById(id);
    if (el) {
      el.textContent = `${data.val.toFixed(1)}${data.unit ? `<span class="telemetry-unit">${data.unit}</span>` : ''}`;
      el.className = 'telemetry-value ' + (data.val >= 70 ? 'panic' : data.val >= 40 ? 'caution' : 'calm');
    }
  });

  // Update footer WS clients
  const footer = document.getElementById('footerVersion');
  if (footer) footer.textContent = `WS: ${wsClients} clients`;
}

function updateSessionInfo(session) {
  const elements = {
    engineStatus: session.state?.toUpperCase() || 'IDLE',
    currentGame: session.game || 'None',
    sessionId: session.id || '—'
  };
  Object.entries(elements).forEach(([id, text]) => {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  });

  const indicator = document.getElementById('statusIndicator');
  if (indicator) {
    indicator.className = 'status-indicator';
    if (session.state === 'active') indicator.classList.add('active');
    else if (session.state === 'paused') indicator.classList.add('paused');
  }
}

function addToHistory(frame) {
  const t = frame.elapsed_sec;
  telemetryHistory.timestamps.push(t);
  telemetryHistory.stress.push(frame.stress);
  telemetryHistory.tremor.push(frame.tremor);
  telemetryHistory.panic.push(frame.click_panic);
  telemetryHistory.tilt.push(frame.tilt);
  telemetryHistory.apm.push(frame.apm);

  // Trim
  while (telemetryHistory.timestamps.length > MAX_HISTORY) {
    telemetryHistory.timestamps.shift();
    telemetryHistory.stress.shift();
    telemetryHistory.tremor.shift();
    telemetryHistory.panic.shift();
    telemetryHistory.tilt.shift();
    telemetryHistory.apm.shift();
  }
}

function addLiveEvent(event) {
  const container = document.getElementById('liveEvents');
  if (!container) return;

  const badge = document.createElement('span');
  badge.className = `event-marker ${event.type}`;
  badge.textContent = `${event.label} (${event.severity.toFixed(0)})`;
  badge.title = `${event.label} at ${(event.timestamp_ms / 1000).toFixed(1)}s`;

  container.insertBefore(badge, container.firstChild);

  // Limit badges
  while (container.children.length > 10) {
    container.removeChild(container.lastChild);
  }

  // Auto-remove after 10s
  setTimeout(() => badge.remove(), 10000);
}

// ─── Live Chart (Canvas) ────────────────────────────────────
function initLiveChart() {
  const canvas = document.getElementById('liveChart');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    canvas.style.width = rect.width + 'px';
    canvas.style.height = rect.height + 'px';
    ctx.scale(dpr, dpr);
  }

  function draw() {
    const w = canvas.width / dpr;
    const h = canvas.height / dpr;
    const pad = 40;
    const chartW = w - pad * 2;
    const chartH = h - pad * 2;

    ctx.clearRect(0, 0, w, h);

    // Background
    ctx.fillStyle = CHART_COLORS.bg;
    ctx.fillRect(0, 0, w, h);

    // Grid
    ctx.strokeStyle = CHART_COLORS.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0; i <= 4; i++) {
      const y = pad + (chartH / 4) * i;
      ctx.moveTo(pad, y);
      ctx.lineTo(w - pad, y);
    }
    for (let i = 0; i <= 10; i++) {
      const x = pad + (chartW / 10) * i;
      ctx.moveTo(x, pad);
      ctx.lineTo(x, h - pad);
    }
    ctx.stroke();

    // Y-axis labels
    ctx.fillStyle = CHART_COLORS.text;
    ctx.font = '10px monospace';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (let i = 0; i <= 4; i++) {
      const val = 100 - i * 25;
      ctx.fillText(val, pad - 8, pad + (chartH / 4) * i);
    }

    // X-axis labels (time)
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const timestamps = telemetryHistory.timestamps;
    if (timestamps.length > 1) {
      const maxT = timestamps[timestamps.length - 1];
      for (let i = 0; i <= 5; i++) {
        const t = (maxT / 5) * i;
        const x = pad + (chartW / 5) * i;
        ctx.fillText(`${t.toFixed(0)}s`, x, h - pad + 4);
      }
    }

    // Draw series
    const series = [
      { data: telemetryHistory.stress, color: CHART_COLORS.stress, name: 'Stress' },
      { data: telemetryHistory.tremor, color: CHART_COLORS.tremor, name: 'Tremor' },
      { data: telemetryHistory.panic, color: CHART_COLORS.panic, name: 'Panic' },
      { data: telemetryHistory.tilt, color: CHART_COLORS.tilt, name: 'Tilt' }
    ];

    series.forEach(s => {
      if (s.data.length < 2) return;
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 2;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      s.data.forEach((val, i) => {
        const x = pad + (chartW / (MAX_HISTORY - 1)) * i;
        const y = h - pad - (val / 100) * chartH;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    });

    // Legend
    ctx.font = '11px monospace';
    ctx.textAlign = 'left';
    let lx = pad + 10, ly = pad + 15;
    series.forEach(s => {
      ctx.fillStyle = s.color;
      ctx.fillRect(lx, ly - 6, 16, 4);
      ctx.fillStyle = CHART_COLORS.text;
      ctx.fillText(s.name, lx + 20, ly);
      ly += 18;
    });
  }

  resize();
  draw();

  // Redraw on data update
  window.addEventListener('resize', debounce(() => {
    resize();
    draw();
  }, 100));

  // Animation loop
  function animate() {
    draw();
    requestAnimationFrame(animate);
  }
  animate();

  liveChart = { canvas, ctx, draw };
}

function updateLiveChart() {
  if (liveChart) liveChart.draw();
}

// ─── Trend Chart ────────────────────────────────────────────
async function loadTrendChart() {
  try {
    const res = await fetch(`${API_BASE}/status`);
    // Trend data would come from a dedicated endpoint
    // For now, draw placeholder
    initTrendChart();
  } catch (e) {
    console.error('Trend load failed:', e);
  }
}

function initTrendChart() {
  const canvas = document.getElementById('trendChart');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    canvas.style.width = rect.width + 'px';
    canvas.style.height = rect.height + 'px';
    ctx.scale(dpr, dpr);
  }

  function draw() {
    const w = canvas.width / dpr;
    const h = canvas.height / dpr;
    const pad = 40;
    const chartW = w - pad * 2;
    const chartH = h - pad * 2;

    ctx.clearRect(0, 0, w, h);

    // Placeholder trend data
    const sessions = 10;
    const data = Array.from({ length: sessions }, (_, i) => 50 + Math.sin(i * 0.8) * 25 + Math.random() * 10);

    ctx.fillStyle = CHART_COLORS.bg;
    ctx.fillRect(0, 0, w, h);

    // Grid
    ctx.strokeStyle = CHART_COLORS.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0; i <= 4; i++) {
      const y = pad + (chartH / 4) * i;
      ctx.moveTo(pad, y);
      ctx.lineTo(w - pad, y);
    }
    for (let i = 0; i <= sessions - 1; i++) {
      const x = pad + (chartW / (sessions - 1)) * i;
      ctx.moveTo(x, pad);
      ctx.lineTo(x, h - pad);
    }
    ctx.stroke();

    // Y labels
    ctx.fillStyle = CHART_COLORS.text;
    ctx.font = '10px monospace';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (let i = 0; i <= 4; i++) {
      const val = 100 - i * 25;
      ctx.fillText(val, pad - 8, pad + (chartH / 4) * i);
    }

    // Draw trend line
    ctx.strokeStyle = CHART_COLORS.calm;
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    data.forEach((val, i) => {
      const x = pad + (chartW / (sessions - 1)) * i;
      const y = h - pad - (val / 100) * chartH;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();

    // Points
    ctx.fillStyle = CHART_COLORS.calm;
    data.forEach((val, i) => {
      const x = pad + (chartW / (sessions - 1)) * i;
      const y = h - pad - (val / 100) * chartH;
      ctx.beginPath();
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fill();
    });

    // X labels
    ctx.fillStyle = CHART_COLORS.text;
    ctx.font = '10px monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (let i = 0; i < sessions; i++) {
      const x = pad + (chartW / (sessions - 1)) * i;
      ctx.fillText(`${sessions - i}`, x, h - pad + 4);
    }

    // Legend
    ctx.fillStyle = CHART_COLORS.calm;
    ctx.fillRect(pad + 10, pad + 10, 16, 4);
    ctx.fillStyle = CHART_COLORS.text;
    ctx.font = '11px monospace';
    ctx.fillText('Avg Composure', pad + 30, pad + 14);
  }

  resize();
  draw();

  window.addEventListener('resize', debounce(() => {
    resize();
    draw();
  }, 100));
}

// ─── Session List ───────────────────────────────────────────
async function loadSessions() {
  try {
    const res = await fetch(`${API_BASE}/sessions?limit=10`);
    const data = await res.json();
    renderSessions(data.sessions || []);
  } catch (e) {
    console.error('Sessions load failed:', e);
  }
}

function renderSessions(sessions) {
  const container = document.getElementById('sessionList');
  if (!container) return;

  if (!sessions.length) {
    container.innerHTML = `
      <div class="session-item">
        <div class="session-info">
          <span class="session-name">No sessions yet</span>
          <span class="session-meta">Start a game to begin tracking</span>
        </div>
      </div>
    `;
    return;
  }

  container.innerHTML = sessions.map(s => `
    <div class="session-item" data-session-id="${s.id}" style="cursor: pointer;">
      <div class="session-info">
        <span class="session-name">${escapeHtml(s.game_name)}</span>
        <span class="session-meta mono">
          ${formatTime(s.started_at)} · ${formatDuration(s.duration_sec)}
        </span>
      </div>
      <div class="session-stats">
        <span class="session-status ${s.status}">${s.status}</span>
        <span class="mono">Ø${s.avg_stress?.toFixed(1) || '—'} ⚡${s.peak_stress?.toFixed(1) || '—'} ☯${s.composure_score?.toFixed(1) || '—'}</span>
      </div>
    </div>
  `).join('');

  // Add click handlers
  container.querySelectorAll('.session-item').forEach(item => {
    item.addEventListener('click', () => openAutopsy(item.dataset.sessionId));
  });
}

function escapeHtml(str) {
  return str.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

// ─── Autopsy Modal ──────────────────────────────────────────
async function openAutopsy(sessionId) {
  try {
    const res = await fetch(`${API_BASE}/sessions/${sessionId}`);
    const data = await res.json();
    currentSessionData = data;
    currentSessionId = sessionId;
    renderAutopsy(data);
    document.getElementById('autopsyModal').classList.add('open');
  } catch (e) {
    console.error('Autopsy load failed:', e);
  }
}

function renderAutopsy(data) {
  const title = document.getElementById('autopsyModalTitle');
  title.textContent = `Clutch Autopsy — ${data.session.game_name} · ${formatTime(data.session.started_at)}`;

  // Render chart
  renderAutopsyChart(data);

  // Render events
  const container = document.getElementById('autopsyEvents');
  container.innerHTML = (data.events || []).map(e => `
    <span class="event-marker ${e.type}" title="${e.label} @ ${e.elapsed_sec.toFixed(1)}s">
      ${e.label} (${e.severity.toFixed(0)})
    </span>
  `).join('') || '<span class="event-marker" style="color: var(--text-muted);">No events</span>';
}

function renderAutopsyChart(data) {
  const canvas = document.getElementById('autopsyChart');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    canvas.style.width = rect.width + 'px';
    canvas.style.height = rect.height + 'px';
    ctx.scale(dpr, dpr);
  }

  function draw() {
    const w = canvas.width / dpr;
    const h = canvas.height / dpr;
    const pad = 50;
    const chartW = w - pad * 2;
    const chartH = h - pad * 2;

    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = CHART_COLORS.bg;
    ctx.fillRect(0, 0, w, h);

    const telemetry = data.telemetry || [];
    if (!telemetry.length) return;

    const maxT = Math.max(...telemetry.map(t => t.elapsed_sec));
    const series = [
      { key: 'stress', color: CHART_COLORS.stress, label: 'Stress' },
      { key: 'tremor', color: CHART_COLORS.tremor, label: 'Tremor' },
      { key: 'click_panic', color: CHART_COLORS.panic, label: 'Panic' },
      { key: 'tilt', color: CHART_COLORS.tilt, label: 'Tilt' }
    ];

    // Grid
    ctx.strokeStyle = CHART_COLORS.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0; i <= 5; i++) {
      const y = pad + (chartH / 5) * i;
      ctx.moveTo(pad, y);
      ctx.lineTo(w - pad, y);
    }
    for (let i = 0; i <= 10; i++) {
      const x = pad + (chartW / 10) * i;
      ctx.moveTo(x, pad);
      ctx.lineTo(x, h - pad);
    }
    ctx.stroke();

    // Y labels
    ctx.fillStyle = CHART_COLORS.text;
    ctx.font = '10px monospace';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (let i = 0; i <= 5; i++) {
      ctx.fillText(100 - i * 20, pad - 8, pad + (chartH / 5) * i);
    }

    // X labels
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (let i = 0; i <= 10; i++) {
      const t = (maxT / 10) * i;
      const x = pad + (chartW / 10) * i;
      ctx.fillText(`${t.toFixed(1)}s`, x, h - pad + 4);
    }

    // Draw series
    series.forEach(s => {
      const values = telemetry.map(t => t[s.key]);
      if (!values.length) return;

      ctx.strokeStyle = s.color;
      ctx.lineWidth = 2;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      values.forEach((val, i) => {
        const x = pad + (chartW / (telemetry.length - 1)) * i;
        const y = h - pad - (val / 100) * chartH;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    });

    // Event markers on chart
    const events = data.events || [];
    events.forEach(e => {
      const x = pad + (e.elapsed_sec / maxT) * chartW;
      const color = EVENT_COLORS[e.type] || CHART_COLORS.text;
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(x, pad);
      ctx.lineTo(x, h - pad);
      ctx.stroke();

      // Label
      ctx.fillStyle = color;
      ctx.font = '9px monospace';
      ctx.textAlign = 'center';
      ctx.fillText(e.label, x, pad - 4);
    });

    // Legend
    let ly = pad + 15;
    series.forEach(s => {
      ctx.fillStyle = s.color;
      ctx.fillRect(pad + 10, ly - 6, 16, 4);
      ctx.fillStyle = CHART_COLORS.text;
      ctx.font = '11px monospace';
      ctx.textAlign = 'left';
      ctx.fillText(s.label, pad + 30, ly);
      ly += 18;
    });
  }

  resize();
  draw();

  window.addEventListener('resize', debounce(() => {
    resize();
    draw();
  }, 100));
}

// ─── Export Functions ───────────────────────────────────────
function exportSession(format) {
  if (!currentSessionId) return;
  window.open(`${API_BASE}/sessions/${currentSessionId}?format=${format}`, '_blank');
}

// ─── QR Modal ───────────────────────────────────────────────
async function openQRModal() {
  try {
    const res = await fetch(`${API_BASE}/qr`);
    const svg = await res.text();
    document.getElementById('qrImage').innerHTML = svg;

    const statusRes = await fetch(`${API_BASE}/status`);
    const status = await statusRes.json();
    document.getElementById('qrUrl').textContent = status.lan_url || 'http://localhost:8765/hud';

    document.getElementById('qrModal').classList.add('open');
  } catch (e) {
    console.error('QR load failed:', e);
  }
}

function closeModal(modalId) {
  document.getElementById(modalId).classList.remove('open');
}

// ─── Custom Games ───────────────────────────────────────────
async function loadCustomGames() {
  try {
    const res = await fetch(`${API_BASE}/sessions`); // Would need dedicated endpoint
    // For now, skip
  } catch (e) {
    console.error('Custom games load failed:', e);
  }
}

function handleCustomGameSubmit(e) {
  e.preventDefault();
  const form = e.target;
  const data = {
    name: form.name.value,
    process_names: form.processNames.value.split(',').map(s => s.trim()),
    window_titles: form.windowTitles.value.split(',').map(s => s.trim()),
    gsi_supported: form.gsiSupported.checked
  };

  fetch(`${API_BASE}/games`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  }).then(res => res.json())
    .then(result => {
      alert(`Game "${result.name}" added!`);
      form.reset();
      loadCustomGames();
    })
    .catch(err => {
      console.error('Add game failed:', err);
      alert('Failed to add game');
    });
}

// ─── Initialization ─────────────────────────────────────────
async function init() {
  // Initialize charts
  initLiveChart();
  initTrendChart();

  // Load initial data
  await loadSessions();

  // Connect WebSocket
  connectWS();

  // Event listeners
  document.getElementById('btnScanQR')?.addEventListener('click', openQRModal);
  document.getElementById('qrModalClose')?.addEventListener('click', () => closeModal('qrModal'));
  document.getElementById('autopsyModalClose')?.addEventListener('click', () => closeModal('autopsyModal'));
  document.getElementById('autopsyModalClose2')?.addEventListener('click', () => closeModal('autopsyModal'));
  document.getElementById('btnExportJSON')?.addEventListener('click', () => exportSession('json'));
  document.getElementById('btnExportCSV')?.addEventListener('click', () => exportSession('csv'));
  document.getElementById('btnRefreshSessions')?.addEventListener('click', loadSessions);
  document.getElementById('customGameForm')?.addEventListener('submit', handleCustomGameSubmit);

  // Close modal on overlay click
  document.querySelectorAll('.modal-overlay').forEach(overlay => {
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) overlay.classList.remove('open');
    });
  });

  // Close on Escape
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal-overlay.open').forEach(m => m.classList.remove('open'));
    }
  });

  // Periodic session list refresh
  setInterval(loadSessions, 30000);

  console.log('ClutchPulse Dashboard initialized');
}

// Start when DOM ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}