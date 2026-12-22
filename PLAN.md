# ClutchPulse Development Plan

## Wave 1: Core Engine & Persistence (Foundation)

### Deliverables
- [x] Git repository initialized on `main`
- [x] `pyproject.toml` with pytest config, CLI entrypoint, dependencies
- [x] `ARCHITECTURE.md`
- [ ] `PLAN.md` (this file)
- [ ] `src/clutchpulse/config.py` - Game profiles, thresholds, sampling rates
- [ ] `src/clutchpulse/telemetry.py` - BiometricEngine with:
  - Welford online baseline algorithm
  - Aim micro-tremor index (M_tremor)
  - Panic click-burst index (C_panic)
  - WASD tilt drift index (T_tilt)
  - Composite stress integrator (S)
  - Event marker emission
- [ ] `src/clutchpulse/storage.py` - Thread-safe SQLite WAL with:
  - 4 tables: sessions, telemetry_samples, event_markers, baselines
  - CRUD operations
  - 10-session trend aggregation
  - Custom game profile CRUD
  - JSON/CSV exporters
- [ ] `tests/test_config.py`
- [ ] `tests/test_telemetry.py` - Deterministic math tests
- [ ] `tests/test_storage.py`

### Verification (5-Pass Protocol)
- [ ] Pass 1: Static/Syntax/Typing/Contract audit
- [ ] Pass 2: pytest unit + biometric math suite
- [ ] Pass 3: Adversarial chaos (high APM, edge cases)
- [ ] Pass 4: Headless Linux/WSL2 compatibility
- [ ] Pass 5: End-to-end sanity check

---

## Wave 2: OS Observer & CS2 GSI Integration

### Deliverables
- [ ] `src/clutchpulse/os_hooks.py` - Passive OS observer with:
  - WindowsForegroundProvider (ctypes Win32 API)
  - MockWindowProvider (headless testing)
  - Non-blocking pynput listeners → bounded deque
  - Auto-session state machine (IDLE→ARMING→ACTIVE→PAUSED→FINALIZED)
- [ ] `src/clutchpulse/cs2_gsi.py` - Official CS2 GSI:
  - JSON payload parser (map, round, phase, bomb, health, kills)
  - GSI_EVENT marker correlation
  - `generate_cs2_gsi_cfg(port)` helper
- [ ] `tests/test_os_hooks.py` - Mocked window/input tests
- [ ] `tests/test_cs2_gsi.py` - GSI payload parsing tests

### Verification (5-Pass Protocol)
- [ ] Pass 1: Static/Syntax/Typing/Contract audit
- [ ] Pass 2: pytest unit + integration tests
- [ ] Pass 3: Adversarial chaos (Alt-Tab mid-keypress, focus loss, malformed GSI)
- [ ] Pass 4: Headless Linux/WSL2 + Windows mock compatibility
- [ ] Pass 5: End-to-end session lifecycle test

---

## Wave 3: Server, WebSocket & CLI

### Deliverables
- [ ] `src/clutchpulse/server.py` - Async HTTP + WebSocket server:
  - Endpoints: `/`, `/hud`, `/api/status`, `/api/qr`, `/api/sessions`, `/api/sessions/<id>`, `/api/games`, `/gsi/cs2`
  - WS `/ws/live` - 10Hz real-time broadcast
  - Pure Python inline SVG QR code generator (Byte-mode, zero deps)
- [ ] `src/clutchpulse/cli.py` - Commands:
  - `clutchpulse start [--port] [--lan] [--demo]`
  - `clutchpulse status`
  - `clutchpulse sessions [--limit]`
  - `clutchpulse export <id> --format json|csv`
  - `clutchpulse cs2-config [--output]`
- [ ] `tests/test_server.py` - Async server/WebSocket tests
- [ ] `tests/test_cli.py` - CLI command tests
- [ ] `tests/test_qr.py` - QR generation/structure tests

### Verification (5-Pass Protocol)
- [ ] Pass 1: Static/Syntax/Typing/Contract audit
- [ ] Pass 2: pytest async server + WebSocket tests
- [ ] Pass 3: Adversarial chaos (concurrent clients, abrupt disconnects, malformed requests)
- [ ] Pass 4: Headless Linux/WSL2 compatibility
- [ ] Pass 5: Live demo mode verification (HTTP endpoints, WS frames, QR decode)

---

## Wave 4: Web Dashboard & Mobile HUD

### Deliverables
- [ ] `web/index.html` - Desktop Clutch Autopsy Dashboard
- [ ] `web/hud.html` - Mobile/Second-Screen Live Radar HUD
- [ ] `web/styles.css` - Analog-Tactical design system
- [ ] `web/app.js` - Desktop dashboard logic:
  - HiDPI Canvas multi-series timeline (Stress, Tremor, Tilt, APM)
  - Clickable event markers (Panic, CS2 Clutch)
  - 10-match composure trend chart
  - Custom game profile manager
  - JSON/CSV export buttons
  - QR modal for mobile HUD
- [ ] `web/hud.js` - Mobile HUD logic:
  - Radial composure/panic gauge
  - Live tremor/tilt bars
  - WebSocket auto-reconnect with exponential backoff
  - Optional breathing-cue chime (Web Audio) at stress > 75

### Verification (5-Pass Protocol)
- [ ] Pass 1: Static audit (HTML/CSS/JS links, DOM IDs, asset paths)
- [ ] Pass 2: Unit tests for chart rendering logic (if extractable)
- [ ] Pass 3: Adversarial chaos (resize, HiDPI, rapid data updates, WS reconnect storms)
- [ ] Pass 4: Mobile viewport + desktop layout verification
- [ ] Pass 5: Zero console errors, live demo integration

---

## Wave 5: Stress Testing, Polish & Documentation

### Deliverables
- [ ] 4-hour simulated high-APM session (500k+ events) - memory/CPU profiling
- [ ] Adversarial chaos stress-testing suite
- [ ] `README.md` - Complete setup guide:
  - Windows native installation
  - WSL2 development setup
  - CS2 GSI configuration instructions
  - Mobile HUD QR usage
  - CLI command reference
- [ ] `REVIEW_LOG.md` - Audit findings log
- [ ] Final 5-pass sign-off on complete system

### Verification (5-Pass Protocol)
- [ ] Pass 1: Full codebase static audit
- [ ] Pass 2: Full pytest suite (all waves)
- [ ] Pass 3: 4hr stress test + chaos simulation results
- [ ] Pass 4: Cross-platform verification (WSL2 headless + Windows native)
- [ ] Pass 5: Live end-to-end demo with zero errors

---

## Success Criteria (Definition of Done)

- [ ] All 5 waves complete with 5-pass verification at each stage
- [ ] `pytest` passes 100% in headless Linux/WSL2 AND Windows
- [ ] `clutchpulse start --demo` runs cleanly, serves dashboard + mobile HUD
- [ ] Zero anti-cheat-unsafe code patterns anywhere
- [ ] Zero external CDN/font/analytics dependencies
- [ ] Pure Python QR code generates valid, scannable SVG
- [ ] SQLite WAL persistence survives crashes, concurrent access
- [ ] Memory < 100MB, CPU < 3% under 4hr simulated load
- [ ] README.md enables fresh user to run in < 5 minutes
- [ ] All commits on `main` with clean history