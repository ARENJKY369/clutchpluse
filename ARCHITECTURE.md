# ClutchPulse Architecture Document

## System Overview

ClutchPulse is a lightweight, anti-cheat-safe background companion for Windows PC gamers that passively reads real-time mouse micro-tremors and keystroke cadence to detect clutch panic, aim shake, and session tilt. It streams live telemetry to a second-screen/mobile QR HUD and generates a post-match Clutch Autopsy Dashboard.

## Core Design Principles

1. **100% Anti-Cheat Safe**: Zero game process memory access, no DLL injection, no graphics hooks, no input synthesis. Only passive OS-level input observation and foreground window polling.
2. **Cross-Platform Testable**: Core biometric math, state machines, SQLite storage, CS2 GSI parsing, and WebSocket broadcasting decoupled from OS-specific APIs behind dependency-injected interfaces.
3. **Zero External Dependencies**: Pure HTML5 Canvas, vanilla ES modules, inline SVG QR code generation. No CDNs, external fonts, or analytics.
4. **Local-First**: All data stored locally in SQLite WAL mode. Local HTTP/WebSocket server for HUD access.

## Module Architecture

```
src/clutchpulse/
├── config.py          # Single source of truth: game profiles, thresholds, sampling rates
├── telemetry.py       # Pure biometric engine: tremor, panic, tilt, stress integrator
├── os_hooks.py        # Passive OS observer: window detection, input listeners, session FSM
├── cs2_gsi.py         # Official Valve CS2 Game State Integration parser + cfg generator
├── storage.py         # Thread-safe SQLite WAL persistence + exports
├── server.py          # Async HTTP + WebSocket server + pure Python SVG QR generator
├── cli.py             # CLI entrypoints: start, status, sessions, export, cs2-config
└── __init__.py
```

## Data Flow

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Windows   │────▶│  os_hooks   │────▶│  telemetry  │────▶│  storage    │
│  OS Inputs  │     │  (observer) │     │  (engine)   │     │  (SQLite)   │
└─────────────┘     └─────────────┘     └─────────────┘     └─────────────┘
                           │                   │                   │
                           ▼                   ▼                   ▼
                    ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
                    │  Session    │     │  Event      │     │  WebSocket  │
                    │  State FSM  │     │  Markers    │     │  Broadcast  │
                    └─────────────┘     └─────────────┘     └─────────────┘
                                                                    │
                           ┌─────────────┐                         │
                           │   CS2 GSI   │─────────────────────────┘
                           │  (webhook)  │
                           └─────────────┘
                                                                    │
                           ┌────────────────────────────────────────┘
                           ▼
                    ┌─────────────┐
                    │  Web HUD    │
                    │  (Canvas)   │
                    └─────────────┘
```

## Biometric Engine Details

### Aim Micro-Tremor Index (M_tremor ∈ [0, 100])
- Rolling 1.5s window of relative mouse displacement vectors
- High-frequency directional reversals (dot-product sign flips)
- Velocity jerk variance
- Post-flick oscillation detection (>75px flicks)

### Panic Click-Burst & Spray Jitter (C_panic ∈ [0, 100])
- Left/right mouse button hold duration variance
- Inter-click interval (ICI) analysis
- Erratic burst vs controlled tap-fire discrimination

### WASD Movement Cadence & Tilt Drift (T_tilt ∈ [0, 100])
- Key dwell time (keyup - keydown) and flight time (keydown[i] - keyup[i-1])
- Ignore OS auto-repeat events
- Clear stuck keys on focus loss
- Welford's Online Algorithm for adaptive per-game baselines

### Composite Stress Index (S ∈ [0, 100])
- Asymmetric integrator: fast rise on spikes, slow exponential decay
- Event markers: PANIC_SPIKE, AIM_TREMOR_SURGE, TILT_WARNING, PEAK_COMPOSURE_STREAK

## Session State Machine

```
IDLE → ARMING (5s game focus) → ACTIVE → PAUSED_ALT_TAB → FINALIZED (60s unfocused)
                      ↑                                    │
                      └────────────────────────────────────┘
```

## Technology Stack

- **Python 3.11+**: Core engine, server, CLI
- **websockets**: WebSocket server for live telemetry
- **pynput**: Cross-platform input observation
- **SQLite WAL**: Local persistence
- **HTML5 Canvas + Vanilla ES Modules**: Web dashboard
- **Pure Python QR**: Byte-mode QR matrix encoder (no deps)

## Anti-Cheat Safety Guarantees

| Technique | Used? | Reason |
|-----------|-------|--------|
| ReadProcessMemory | ❌ | Trigger for VAC/BattlEye/EAC |
| DLL Injection | ❌ | Trigger for VAC/BattlEye/EAC |
| DirectX/Vulkan Hooks | ❌ | Trigger for VAC/BattlEye/EAC |
| Game Directory Mods | ⚠️ | Only official CS2 GSI cfg (Valve-supported) |
| Input Synthesis | ❌ | Trigger for VAC/BattlEye/EAC |
| Passive OS Input Observation | ✅ | Standard accessibility API |
| Foreground Window Polling | ✅ | Standard Win32 API |
| CS2 Game State Integration | ✅ | Official Valve feature |

## Cross-Platform Testing Strategy

- **Headless Linux/WSL2**: MockWindowProvider, MockInputProvider for full pytest coverage
- **Native Windows**: WindowsForegroundProvider using ctypes, pynput listeners
- **Dependency Injection**: All OS-specific code behind Provider protocols
- **CI/CD**: GitHub Actions with Ubuntu (headless) + Windows runners

## Performance Targets

- Input callback latency: < 50 μs
- Memory: < 50 MB baseline, < 100 MB under 4hr high-APM load
- CPU: < 1% idle, < 3% under load
- Telemetry frame rate: 10 Hz live, 1 Hz persistence
- Event queue: bounded deque (max 4096 events)
- SQLite: WAL mode, NORMAL synchronous, parameterized queries