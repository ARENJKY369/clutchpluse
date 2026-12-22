/**
 * ClutchPulse Mobile HUD — Live Radar
 * Second-screen real-time telemetry with radial gauge
 */

// ─── Constants ──────────────────────────────────────────────
const WS_URL = `ws://${location.host}/ws/live`;
const API_BASE = '/api';
const GAUGE_COLORS = {
  calm: '#10B981',
  caution: '#F59E0B',
  panic: '#EF4444',
  bg: '#0B0E11',
  track: '#1A212A',
  text: '#E8EBEF',
  muted: '#6B7280'
};

// ─── State ──────────────────────────────────────────────────
let ws = null;
let reconnectAttempts = 0;
const MAX_RECONNECT_ATTEMPTS = 10;
const RECONNECT_BASE_DELAY = 1000;

let gaugeCtx = null;
let gaugeCanvas = null;
let animationId = null;

// Audio context for breathing cue
let audioCtx = null;
let breathingCuePlayed = false;
let lastBreathingCueTime = 0;
const BREATHING_CUE_COOLDOWN = 30000; // 30 seconds

// ─── Utility ────────────────────────────────────────────────
function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }
function lerp(a, b, t) { return a + (b - a) * t; }
function getGaugeColor(value) {
  if (value >= 75) return GAUGE_COLORS.panic;
  if (value >= 50) return GAUGE_COLORS.caution;
  return GAUGE_COLORS.calm;
}

// ─── Audio: Breathing Cue ───────────────────────────────────
function initAudio() {
  if (!audioCtx) {
    try {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    } catch (e) {
      console.warn('Web Audio not supported:', e);
    }
  }
}

function playBreathingCue() {
  if (!audioCtx) return;
  const now = Date.now();
  if (now - lastBreathingCueTime < BREATHING_CUE_COOLDOWN) return;
  lastBreathingCueTime = now;

  // Resume audio context if suspended
  if (audioCtx.state === 'suspended') {
    audioCtx.resume();
  }

  // Create a soft chime: two sine waves with exponential decay
  const oscillator1 = audioCtx.createOscillator();
  const oscillator2 = audioCtx.createOscillator();
  const gainNode = audioCtx.createGain();

  oscillator1.type = 'sine';
  oscillator1.frequency.value = 523.25; // C5
  oscillator2.type = 'sine';
  oscillator2.frequency.value = 659.25; // E5

  gainNode.gain.setValueAtTime(0.08, audioCtx.currentTime);
  gainNode.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 1.5);

  oscillator1.connect(gainNode);
  oscillator2.connect(gainNode);
  gainNode.connect(audioCtx.destination);

  oscillator1.start();
  oscillator2.start();
  oscillator1.stop(audioCtx.currentTime + 1.5);
  oscillator2.stop(audioCtx.currentTime + 1.5);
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
  const indicator = document.getElementById('hudConnectionStatus');
  const text = document.getElementById('hudConnectionText');
  if (indicator) indicator.classList.toggle('active', connected);
  if (text) text.textContent = connected ? 'Live' : 'Reconnecting...';
}

// ─── WebSocket Message Handler ──────────────────────────────
function handleWSMessage(msg) {
  if (msg.type === 'telemetry') {
    updateHUD(msg.frame, msg.session);
  }
}

function updateHUD(frame, session) {
  // Update game badge
  if (session?.game) {
    document.getElementById('hudGame').textContent = session.game;
  }

  // Update gauge
  drawGauge(frame.stress);

  // Update bars
  updateBar('hudTremor', frame.tremor);
  updateBar('hudTilt', frame.tilt);
  updateBar('hudStress', frame.stress);
  updateBar('hudApm', Math.min(100, frame.apm / 3)); // Normalize APM to 0-100

  // Check for breathing cue
  if (frame.stress >= 75) {
    playBreathingCue();
  }
}

function updateBar(prefix, value) {
  const valEl = document.getElementById(`${prefix}Val`);
  const barEl = document.getElementById(`${prefix}Bar`);
  const color = getGaugeColor(value);

  if (valEl) valEl.textContent = value.toFixed(1);
  if (barEl) {
    barEl.style.width = `${clamp(value, 0, 100)}%`;
    barEl.style.background = `linear-gradient(90deg, ${GAUGE_COLORS.calm}, ${GAUGE_COLORS.caution}, ${GAUGE_COLORS.panic})`;
  }
}

function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }

// ─── Radial Gauge ───────────────────────────────────────────
function initGauge() {
  gaugeCanvas = document.getElementById('hudGauge');
  if (!gaugeCanvas) return;

  gaugeCtx = gaugeCanvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;

  function resize() {
    const rect = gaugeCanvas.parentElement.getBoundingClientRect();
    const size = Math.min(rect.width, rect.height);
    gaugeCanvas.width = size * dpr;
    gaugeCanvas.height = size * dpr;
    gaugeCanvas.style.width = size + 'px';
    gaugeCanvas.style.height = size + 'px';
    gaugeCtx.scale(dpr, dpr);
  }

  let currentStress = 0;
  let targetStress = 0;

  function animate() {
    // Smooth interpolation
    currentStress = lerp(currentStress, targetStress, 0.15);

    const size = gaugeCanvas.width / dpr;
    const center = size / 2;
    const radius = center - 20;
    const lineWidth = 14;

    gaugeCtx.clearRect(0, 0, size, size);

    // Background track
    gaugeCtx.beginPath();
    gaugeCtx.arc(center, center, radius, -Math.PI / 2, Math.PI * 1.5);
    gaugeCtx.strokeStyle = GAUGE_COLORS.track;
    gaugeCtx.lineWidth = lineWidth;
    gaugeCtx.lineCap = 'round';
    gaugeCtx.stroke();

    // Progress arc
    const progress = clamp(currentStress / 100, 0, 1);
    const endAngle = -Math.PI / 2 + progress * Math.PI * 2;
    const color = getGaugeColor(currentStress);

    gaugeCtx.beginPath();
    gaugeCtx.arc(center, center, radius, -Math.PI / 2, endAngle);
    gaugeCtx.strokeStyle = color;
    gaugeCtx.lineWidth = lineWidth;
    gaugeCtx.lineCap = 'round';
    gaugeCtx.stroke();

    // Center text
    gaugeCtx.fillStyle = GAUGE_COLORS.text;
    gaugeCtx.font = `bold ${radius * 0.35}px monospace`;
    gaugeCtx.textAlign = 'center';
    gaugeCtx.textBaseline = 'middle';
    gaugeCtx.fillText(`${Math.round(currentStress)}`, center, center - 8);

    gaugeCtx.font = `${radius * 0.12}px monospace`;
    gaugeCtx.fillStyle = GAUGE_COLORS.muted;
    gaugeCtx.fillText('STRESS', center, center + radius * 0.25);

    // Composure indicator
    const composure = 100 - currentStress;
    gaugeCtx.fillStyle = composure > 50 ? GAUGE_COLORS.calm : composure > 25 ? GAUGE_COLORS.caution : GAUGE_COLORS.panic;
    gaugeCtx.font = `${radius * 0.1}px monospace`;
    gaugeCtx.fillText(`${Math.round(composure)}% COMPOSURE`, center, center + radius * 0.4);

    requestAnimationFrame(animate);
  }

  function lerp(a, b, t) { return a + (b - a) * t; }

  resize();
  animate();

  window.addEventListener('resize', debounce(resize, 100));

  // Store for external updates
  gaugeCanvas.updateStress = (val) => { targetStress = clamp(val, 0, 100); };
}

function drawGauge(stress) {
  if (gaugeCanvas && gaugeCanvas.updateStress) {
    gaugeCanvas.updateStress(stress);
  }
}

function debounce(fn, ms) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

function lerp(a, b, t) { return a + (b - a) * t; }

// ─── Initialization ─────────────────────────────────────────
async function init() {
  // Initialize audio on first user interaction
  document.body.addEventListener('click', () => initAudio(), { once: true });
  document.body.addEventListener('touchstart', () => initAudio(), { once: true });

  // Initialize gauge
  initGauge();

  // Connect WebSocket
  connectWS();

  // Initial status fetch
  try {
    const res = await fetch(`${API_BASE}/status`);
    const data = await res.json();
    if (data.session?.game) {
      document.getElementById('hudGame').textContent = data.session.game;
    }
  } catch (e) {
    console.error('Status fetch failed:', e);
  }

  console.log('ClutchPulse HUD initialized');
}

// Start
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}