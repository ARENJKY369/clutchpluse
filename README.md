# ClutchPulse

**Anti-cheat-safe real-time esports biometric & tilt telemetry companion**

ClutchPulse passively reads mouse micro-tremors and keystroke cadence to detect clutch panic, aim shake, and session tilt — streaming a live radar to a second screen or mobile phone via QR code, with a post-match Clutch Autopsy dashboard.

## Features

- **100% Anti-Cheat Safe**: Zero game memory access, no DLL injection, no graphics hooks, no input synthesis
- **Real-Time Biometrics**: Aim tremor, click panic, WASD tilt drift, composite stress index
- **Auto Session Lifecycle**: Detects game focus, starts/stops recording automatically
- **Mobile HUD**: Scan QR code to view live radar on phone/tablet
- **CS2 Game State Integration**: Official Valve GSI for round/bomb/clutch correlation
- **Clutch Autopsy Dashboard**: Post-match timeline with stress, tremor, tilt, events, exports
- **Cross-Platform**: Runs on Windows (native) and Linux/WSL2 (headless testing)

## Quick Start (Windows)

```powershell
# 1. Install Python 3.11+
# 2. Clone and install
git clone https://github.com/your-repo/clutchpulse
cd clutchpulse
pip install -e .

# 3. Run in demo mode (no game needed)
clutchpulse start --demo --lan

# 4. Open http://localhost:8765 in browser
# 5. Scan QR code with phone for mobile HUD
```

## Quick Start (WSL2 / Linux - Development)

```bash
# Install dependencies
sudo apt update && sudo apt install -y python3.11-venv python3.11-dev

# Create venv and install
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .

# Run tests
pytest tests/ -v

# Run demo (requires X11 for input observer)
# For headless testing, InputObserver tests are auto-skipped
clutchpulse start --demo
```

## CLI Commands

```bash
# Start server (with demo simulation)
clutchpulse start [--port 8765] [--lan] [--demo]

# Show server status
clutchpulse status

# List recent sessions
clutchpulse sessions [--limit 10]

# Export session data
clutchpulse export <session_id> --format json|csv [--output file]

# Generate CS2 GSI config
clutchpulse cs2-config [--port 8765] [--output gamestate_integration_clutchpulse.cfg]
```

## CS2 Game State Integration (Official Valve)

1. Generate config:
   ```bash
   clutchpulse cs2-config --output gamestate_integration_clutchpulse.cfg
   ```

2. Copy to CS2 cfg folder:
   ```
   <SteamLibrary>/steamapps/common/Counter-Strike 2/game/csgo/cfg/
   ```

3. Add to autoexec.cfg:
   ```
   exec gamestate_integration_clutchpulse
   ```

4. Restart CS2. ClutchPulse will now receive live round/bomb/player data.

## Supported Games (Auto-Detected)

| Game | Process | Window Title |
|------|---------|--------------|
| VALORANT | VALORANT-Win64-Shipping.exe | VALORANT |
| Counter-Strike 2 | cs2.exe | Counter-Strike 2 |
| PUBG: BATTLEGROUNDS | TslGame.exe | PUBG |
| Fortnite | FortniteClient-Win64-Shipping.exe | Fortnite |
| Apex Legends | r5apex.exe | Apex Legends |

Add custom games via the dashboard or `POST /api/games`.

## Web Dashboard

- **Desktop**: `http://localhost:8765/` — Clutch Autopsy Studio
- **Mobile HUD**: `http://<lan-ip>:8765/hud` — Scan QR from desktop
- **API**: `http://localhost:8765/api/status`, `/api/sessions`, `/api/qr`, `/ws/live`

## Architecture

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
                                                         ┌─────────┴─────────┐
                                                         │    Web HUD        │
                                                         │  (Canvas/Canvas)  │
                                                         └───────────────────┘
```

## Anti-Cheat Safety Guarantee

| Technique | Used? | Reason |
|-----------|-------|--------|
| ReadProcessMemory | ❌ | VAC/BattlEye/EAC trigger |
| DLL Injection | ❌ | VAC/BattlEye/EAC trigger |
| DirectX/Vulkan Hooks | ❌ | VAC/BattlEye/EAC trigger |
| Game Directory Mods | ⚠️ | Only official CS2 GSI cfg (Valve-supported) |
| Input Synthesis | ❌ | VAC/BattlEye/EAC trigger |
| Passive OS Input Observation | ✅ | Standard accessibility API |
| Foreground Window Polling | ✅ | Standard Win32 API |
| CS2 Game State Integration | ✅ | Official Valve feature |

## Development

```bash
# Run all tests (123 passing)
pytest tests/ -v

# Run specific test modules
pytest tests/test_telemetry.py tests/test_storage.py -v

# Code quality
ruff check src/
mypy src/
```

## Project Structure

```
clutchpulse/
├── src/clutchpulse/
│   ├── __init__.py
│   ├── config.py          # Game profiles, thresholds, sampling
│   ├── telemetry.py       # BiometricEngine (pure math)
│   ├── storage.py         # Thread-safe SQLite WAL
│   ├── os_hooks.py        # WindowProvider, InputObserver, SessionManager
│   ├── cs2_gsi.py         # GSI parser, correlator, config generator
│   ├── server.py          # Async HTTP/WS, QR generator, DemoSimulator
│   └── cli.py             # CLI entrypoints
├── web/
│   ├── index.html         # Desktop Clutch Autopsy dashboard
│   ├── hud.html           # Mobile/second-screen radar
│   ├── app.js             # Dashboard logic (Canvas charts, WS)
│   ├── hud.js             # Mobile HUD (radial gauge, bars)
│   └── styles.css         # Analog-Tactical design system
├── tests/                 # 123 tests (5 skipped on headless Linux)
├── ARCHITECTURE.md        # System architecture docs
├── PLAN.md                # Development roadmap
├── REVIEW_LOG.md          # Audit findings per wave
└── pyproject.toml         # Build config, pytest, ruff, mypy
```

## Performance Targets

- Input callback latency: < 50 μs
- Memory: < 50 MB baseline, < 100 MB under 4hr high-APM load
- CPU: < 1% idle, < 3% under load
- Telemetry frame rate: 10 Hz live, 1 Hz persistence
- Event queue: bounded deque (max 4096 events)

## License

MIT License — see LICENSE file for details.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Run `pytest tests/` and ensure all pass
4. Submit a pull request

---

**ClutchPulse** — Know your composure. Own the clutch.