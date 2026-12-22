"""
ClutchPulse Server - Async HTTP + WebSocket + pure Python SVG QR generator.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.web import Request, Response, WebSocketResponse

from .config import SERVER, TELEMETRY, GameProfile, TelemetryConfig
from .cs2_gsi import GSIWebhookHandler
from .os_hooks import AutoSessionManager, create_input_observer, create_window_provider
from .storage import Storage
from .telemetry import (
    BiometricEngine,
    KeyCode,
    MouseButton,
    RawClickEvent,
    RawKeyEvent,
    RawMouseEvent,
)

# ------------------------------------------------------------------
# Pure Python QR Code Generator (Byte Mode, Version 1-L and 2-L)
# ------------------------------------------------------------------

# QR Code constants
_QR_VERSION_SIZES = [21 + 4 * i for i in range(40)]  # Version 1-40


def _qr_gf256_mul(a: int, b: int) -> int:
    """Multiply in GF(256) with polynomial 0x11d."""
    result = 0
    while b:
        if b & 1:
            result ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11d
        b >>= 1
    return result


def _qr_reed_solomon_encode(data: list[int], ecc_bytes: int) -> list[int]:
    """Encode data with Reed-Solomon error correction (simplified)."""
    # Generator polynomial for GF(256) with primitive 0x11d
    gen = [1]
    for i in range(ecc_bytes):
        new_gen = [0] * (len(gen) + 1)
        for j, coeff in enumerate(gen):
            new_gen[j] ^= _qr_gf256_mul(coeff, 1)
            new_gen[j + 1] ^= coeff
        gen = new_gen

    msg = data + [0] * ecc_bytes
    for i in range(len(data)):
        coef = msg[i]
        if coef != 0:
            for j in range(ecc_bytes):
                msg[i + j + 1] ^= _qr_gf256_mul(gen[j + 1], coef)
    return msg[-ecc_bytes:]


def generate_qr_svg(data: str, version: int = 1, ec_level: str = "L", box_size: int = 4, border: int = 4) -> str:
    """
    Generate QR code as inline SVG string.

    Pure Python implementation, zero dependencies.
    Uses Version 1-L (21x21 modules, max 19 bytes) which covers most URLs.
    For longer URLs, uses Version 2-L (25x25 modules, max 34 bytes).
    """
    data_bytes = data.encode("utf-8")
    
    # Determine minimum version needed
    # Version 1-L: 19 bytes, Version 2-L: 34 bytes, Version 3-L: 55 bytes
    if len(data_bytes) <= 19:
        return _generate_qr_v1_l_svg(data[:19], box_size, border)
    if len(data_bytes) <= 34:
        return _generate_qr_v2_l_svg(data[:34], box_size, border)
    # Fallback to V1-L with truncation for very long URLs
    return _generate_qr_v1_l_svg(data[:19], box_size, border)


def _generate_qr_v1_l_svg(data: str, box_size: int = 4, border: int = 4) -> str:
    """Generate Version 1-L QR code SVG (max 19 bytes)."""
    data_bytes = data.encode("utf-8")[:19]

    # Build bit stream: mode(4) + count(8) + data + terminator(4) + pad
    bits = []
    bits.extend([0, 1, 0, 0])  # Byte mode
    count = len(data_bytes)
    for i in range(7, -1, -1):
        bits.append((count >> i) & 1)
    for byte in data_bytes:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    # Terminator
    bits.extend([0, 0, 0, 0])

    # Pad to 152 bits (19 bytes * 8)
    while len(bits) < 152:
        bits.append(0)

    # Add pad bytes (0xEC, 0x11 alternating)
    pad_bytes = [0xEC, 0x11]
    pad_idx = 0
    while len(bits) < 152:
        byte = pad_bytes[pad_idx % 2]
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
        pad_idx += 1

    # Convert to codewords
    data_codewords = [int("".join(str(b) for b in bits[i:i+8]), 2) for i in range(0, 152, 8)]

    # Reed-Solomon encoding (7 EC bytes for V1-L)
    ec_codewords = _qr_reed_solomon_encode(data_codewords, 7)
    all_codewords = data_codewords + ec_codewords

    # Convert to bits
    final_bits = []
    for cw in all_codewords:
        for i in range(7, -1, -1):
            final_bits.append((cw >> i) & 1)

    # Place in 21x21 matrix (Version 1)
    size = 21
    matrix = [[-1] * size for _ in range(size)]

    # Function patterns (reserved areas)
    def reserve(y: int, x: int):
        if 0 <= y < size and 0 <= x < size:
            matrix[y][x] = -2

    # Finder patterns
    for fy, fx in [(0, 0), (0, 14), (14, 0)]:
        for dy in range(7):
            for dx in range(7):
                reserve(fy + dy, fx + dx)

    # Separators
    for i in range(8):
        reserve(i, 7)
        reserve(7, i)
        reserve(i, 13)
        reserve(7, 13)
        reserve(13, i)
        reserve(14, i)

    # Timing patterns
    for i in range(8, 14):
        reserve(6, i)
        reserve(i, 6)

    # Dark module
    reserve(17, 8)

    # Data placement (zigzag from bottom right)
    bit_idx = 0
    direction = -1  # Up
    x = 20
    while x > 0:
        if x == 6:
            x -= 1
        for y in range(20, -1, -1) if direction == -1 else range(21):
            if matrix[y][x] == -1 and bit_idx < len(final_bits):
                matrix[y][x] = final_bits[bit_idx]
                bit_idx += 1
            if x > 0 and matrix[y][x - 1] == -1 and bit_idx < len(final_bits):
                matrix[y][x - 1] = final_bits[bit_idx]
                bit_idx += 1
        direction *= -1
        x -= 2

    # Apply mask pattern 0 (default)
    for y in range(size):
        for x in range(size):
            if matrix[y][x] >= 0:
                # Mask 0: (y + x) % 2 == 0
                if (y + x) % 2 == 0:
                    matrix[y][x] ^= 1

    # Build SVG
    svg_size = (size + 2 * border) * box_size
    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_size}" height="{svg_size}" viewBox="0 0 {svg_size} {svg_size}">',
        f'<rect width="{svg_size}" height="{svg_size}" fill="white"/>',
    ]

    for y in range(size):
        for x in range(size):
            if matrix[y][x] == 1:
                px = (x + border) * box_size
                py = (y + border) * box_size
                svg_parts.append(f'<rect x="{px}" y="{py}" width="{box_size}" height="{box_size}" fill="black"/>')

    svg_parts.append("</svg>")
    return "".join(svg_parts)


def _generate_qr_v2_l_svg(data: str, box_size: int = 4, border: int = 4) -> str:
    """Generate Version 2-L QR code SVG (max 34 bytes)."""
    data_bytes = data.encode("utf-8")[:34]

    # Build bit stream: mode(4) + count(8) + data + terminator(4) + pad
    bits = []
    bits.extend([0, 1, 0, 0])  # Byte mode
    count = len(data_bytes)
    for i in range(7, -1, -1):
        bits.append((count >> i) & 1)
    for byte in data_bytes:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    # Terminator
    bits.extend([0, 0, 0, 0])

    # Pad to 272 bits (34 bytes * 8)
    while len(bits) < 272:
        bits.append(0)

    # Add pad bytes (0xEC, 0x11 alternating)
    pad_bytes = [0xEC, 0x11]
    pad_idx = 0
    while len(bits) < 272:
        byte = pad_bytes[pad_idx % 2]
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
        pad_idx += 1

    # Convert to codewords
    data_codewords = [int("".join(str(b) for b in bits[i:i+8]), 2) for i in range(0, 272, 8)]

    # Reed-Solomon encoding (10 EC bytes for V2-L)
    ec_codewords = _qr_reed_solomon_encode(data_codewords, 10)
    all_codewords = data_codewords + ec_codewords

    # Convert to bits
    final_bits = []
    for cw in all_codewords:
        for i in range(7, -1, -1):
            final_bits.append((cw >> i) & 1)

    # Place in 25x25 matrix (Version 2)
    size = 25
    matrix = [[-1] * size for _ in range(size)]

    # Function patterns (reserved areas)
    def reserve(y: int, x: int):
        if 0 <= y < size and 0 <= x < size:
            matrix[y][x] = -2

    # Finder patterns
    for fy, fx in [(0, 0), (0, 18), (18, 0)]:
        for dy in range(7):
            for dx in range(7):
                reserve(fy + dy, fx + dx)

    # Separators
    for i in range(8):
        reserve(i, 7)
        reserve(7, i)
        reserve(i, 17)
        reserve(7, 17)
        reserve(17, i)
        reserve(18, i)

    # Timing patterns
    for i in range(8, 17):
        reserve(6, i)
        reserve(i, 6)

    # Alignment pattern (Version 2 has one at 18,18)
    for dy in range(5):
        for dx in range(5):
            reserve(18 + dy - 2, 18 + dx - 2)

    # Dark module
    reserve(20, 8)

    # Data placement (zigzag from bottom right)
    bit_idx = 0
    direction = -1  # Up
    x = 24
    while x > 0:
        if x == 6:
            x -= 1
        for y in range(24, -1, -1) if direction == -1 else range(25):
            if matrix[y][x] == -1 and bit_idx < len(final_bits):
                matrix[y][x] = final_bits[bit_idx]
                bit_idx += 1
            if x > 0 and matrix[y][x - 1] == -1 and bit_idx < len(final_bits):
                matrix[y][x - 1] = final_bits[bit_idx]
                bit_idx += 1
        direction *= -1
        x -= 2

    # Apply mask pattern 0 (default)
    for y in range(size):
        for x in range(size):
            if matrix[y][x] >= 0:
                # Mask 0: (y + x) % 2 == 0
                if (y + x) % 2 == 0:
                    matrix[y][x] ^= 1

    # Build SVG
    svg_size = (size + 2 * border) * box_size
    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_size}" height="{svg_size}" viewBox="0 0 {svg_size} {svg_size}">',
        f'<rect width="{svg_size}" height="{svg_size}" fill="white"/>',
    ]

    for y in range(size):
        for x in range(size):
            if matrix[y][x] == 1:
                px = (x + border) * box_size
                py = (y + border) * box_size
                svg_parts.append(f'<rect x="{px}" y="{py}" width="{box_size}" height="{box_size}" fill="black"/>')

    svg_parts.append("</svg>")
    return "".join(svg_parts)


# ------------------------------------------------------------------
# Demo Mode Simulator
# ------------------------------------------------------------------


class DemoSimulator:
    """Simulates a realistic live match for testing without a game."""

    def __init__(
        self,
        engine: BiometricEngine,
        session_mgr: AutoSessionManager,
        storage: Storage,
        config: TelemetryConfig,
        demo_config,
    ) -> None:
        self._engine = engine
        self._session_mgr = session_mgr
        self._storage = storage
        self._config = config
        self._demo_config = demo_config
        self._running = False
        self._task: asyncio.Task | None = None
        self._session_id: int | None = None
        self._start_time: float = 0

    async def start(self) -> None:
        if self._running:
            return
        self._running = True

        # Create a mock session
        self._session_id = self._storage.create_session("Demo Match (Simulated)")
        self._engine.start_session(0)
        self._start_time = time.monotonic()

        self._task = asyncio.create_task(self._run_simulation())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

        # Finalize session
        if self._session_id:
            samples = self._storage.get_samples(self._session_id)
            if samples:
                avg_stress = sum(s.stress for s in samples) / len(samples)
                peak_stress = max(s.stress for s in samples)
                avg_tremor = sum(s.tremor for s in samples) / len(samples)
                avg_tilt = sum(s.tilt for s in samples) / len(samples)
                stress_var = sum((s.stress - avg_stress) ** 2 for s in samples) / len(samples)
                composure = max(0.0, 100.0 - stress_var * 0.5)
            else:
                avg_stress = peak_stress = avg_tremor = avg_tilt = composure = 0.0

            self._storage.end_session(
                self._session_id, avg_stress, peak_stress, avg_tremor, avg_tilt, composure
            )

    async def _run_simulation(self) -> None:
        duration = self._demo_config.duration_sec
        frame_interval = 1.0 / self._config.live_frame_rate_hz
        persist_interval = 1.0 / self._config.persist_frame_rate_hz

        last_persist = 0.0
        frame_buffer: list = []

        import random

        while self._running:
            elapsed = time.monotonic() - self._start_time
            if elapsed >= duration:
                break

            now_ms = elapsed * 1000

            # Simulate biometric data
            base_apm = self._demo_config.base_apm
            apm_variance = self._demo_config.apm_variance
            current_apm = int(base_apm * (1 + random.uniform(-apm_variance, apm_variance)))

            # Stress events
            stress_spike = random.random() < self._demo_config.stress_spike_probability

            # Generate mouse movements
            if random.random() < 0.3:  # 30% chance of mouse move per frame
                dx = random.randint(-20, 20)
                dy = random.randint(-20, 20)
                if stress_spike:
                    dx += random.randint(-15, 15)  # Extra jitter
                    dy += random.randint(-15, 15)
                self._engine.process_mouse_move(
                    RawMouseEvent(now_ms, dx, dy, 960 + dx, 540 + dy)
                )

            # Generate key presses
            if random.random() < 0.1:
                key_str = random.choice(["w", "a", "s", "d", "space", "shift", "ctrl"])
                key_map = {
                    "w": KeyCode.W, "a": KeyCode.A, "s": KeyCode.S, "d": KeyCode.D,
                    "space": KeyCode.SPACE, "shift": KeyCode.SHIFT, "ctrl": KeyCode.CTRL
                }
                key = key_map[key_str]
                self._engine.process_key(
                    RawKeyEvent(now_ms, key, True, False)
                )

            # Generate clicks
            if random.random() < 0.05:
                self._engine.process_click(
                    RawClickEvent(now_ms, MouseButton.LEFT, True, 960, 540)
                )

            # Compute frame
            frame, events = self._engine.compute_frame(now_ms)

            # Override with simulated values for demo
            if stress_spike:
                frame = type("Frame", (), {
                    "elapsed_sec": frame.elapsed_sec,
                    "stress": min(100, frame.stress + random.uniform(20, 40)),
                    "tremor": min(100, frame.tremor + random.uniform(15, 30)),
                    "click_panic": min(100, frame.click_panic + random.uniform(10, 25)),
                    "tilt": min(100, frame.tilt + random.uniform(5, 15)),
                    "apm": current_apm,
                })()

            frame_buffer.append(frame)

            # Persist to storage
            if elapsed - last_persist >= persist_interval:
                self._storage.insert_samples(self._session_id, frame_buffer)
                frame_buffer.clear()
                last_persist = elapsed

            await asyncio.sleep(frame_interval)

        # Flush remaining
        if frame_buffer:
            self._storage.insert_samples(self._session_id, frame_buffer)


# ------------------------------------------------------------------
# HTTP Server
# ------------------------------------------------------------------


@dataclass
class ServerState:
    engine: BiometricEngine
    storage: Storage
    session_mgr: AutoSessionManager
    input_observer: Any
    gsi_handler: GSIWebhookHandler
    ws_clients: set = field(default_factory=set)
    demo_simulator: DemoSimulator | None = None
    start_time: float = field(default_factory=time.monotonic)
    lan_ip: str = "127.0.0.1"


async def create_server(
    host: str = SERVER.default_host,
    port: int = SERVER.default_port,
    lan_mode: bool = False,
    demo_mode: bool = False,
) -> tuple[web.Application, ServerState]:
    """Create and configure the aiohttp web application."""

    # Initialize components
    storage = Storage()
    engine = BiometricEngine(TelemetryConfig())
    window_provider = create_window_provider()
    session_mgr = AutoSessionManager(
        engine,
        storage,
        window_provider,
        grace_period_ms=5000.0,
        idle_timeout_ms=60000.0,
    )
    input_observer = create_input_observer(engine, max_events=4096)
    gsi_handler = GSIWebhookHandler()

    # Detect LAN IP
    lan_ip = "127.0.0.1"
    if lan_mode:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                lan_ip = s.getsockname()[0]
        except Exception:
            lan_ip = "0.0.0.0"

    state = ServerState(
        engine=engine,
        storage=storage,
        session_mgr=session_mgr,
        input_observer=input_observer,
        gsi_handler=gsi_handler,
        lan_ip=lan_ip,
    )

    app = web.Application()
    app["state"] = state

    # Routes
    app.router.add_get("/", handle_index)
    app.router.add_get("/hud", handle_hud)
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/api/qr", handle_qr)
    app.router.add_get("/api/sessions", handle_sessions_list)
    app.router.add_get("/api/sessions/{session_id}", handle_session_detail)
    app.router.add_post("/api/games", handle_add_game)
    app.router.add_post("/gsi/cs2", handle_gsi_cs2)
    app.router.add_get("/ws/live", handle_websocket)
    # Static files - use project root (where pyproject.toml is)
    project_root = Path(__file__).resolve().parent.parent.parent
    web_dir = project_root / "web"
    if web_dir.exists() and any(web_dir.iterdir()):
        app.router.add_static("/web", web_dir)

    # Startup/cleanup
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    if demo_mode:
        app["demo_mode"] = True

    return app, state


async def on_startup(app: web.Application) -> None:
    state: ServerState = app["state"]
    
    # Only start input observer in non-demo mode (demo generates its own events)
    if not app.get("demo_mode"):
        state.input_observer.start()
    # Start background tasks
    asyncio.create_task(telemetry_broadcaster(app))
    asyncio.create_task(session_ticker(app))

    if app.get("demo_mode"):
        state.demo_simulator = DemoSimulator(
            state.engine,
            state.session_mgr,
            state.storage,
            TelemetryConfig(),
            type("DemoConfig", (), {
                "duration_sec": 120.0,
                "base_apm": 180,
                "apm_variance": 0.3,
                "clutch_events": 4,
                "stress_spike_probability": 0.15,
            })()
        )
        await state.demo_simulator.start()


async def on_cleanup(app: web.Application) -> None:
    state: ServerState = app["state"]
    
    # Only stop input observer if it was started
    if not app.get("demo_mode"):
        state.input_observer.stop()
    if state.demo_simulator:
        await state.demo_simulator.stop()

    # Finalize any active session
    if state.session_mgr.is_active:
        state.session_mgr.force_finalize(time.monotonic() * 1000)


async def telemetry_broadcaster(app: web.Application) -> None:
    """Broadcast telemetry frames to all WebSocket clients at 10 Hz."""
    state: ServerState = app["state"]
    interval = 1.0 / TELEMETRY.live_frame_rate_hz

    while True:
        await asyncio.sleep(interval)

        if not state.ws_clients:
            continue

        now_ms = (time.monotonic() - state.start_time) * 1000

        # Process queued input events
        for event in state.input_observer.get_events():
            pass  # Events already fed to engine via callbacks

        # Update session state
        state.session_mgr.tick(now_ms)
        state.session_mgr.check_idle_timeout(now_ms)

        # Process GSI events
        for event in state.gsi_handler.get_events(now_ms):
            state.storage.insert_events(state.session_mgr.session_id or 0, [event])

        # Compute telemetry frame
        frame, events = state.engine.compute_frame(now_ms)

        # Store events
        if events and state.session_mgr.session_id:
            state.storage.insert_events(state.session_mgr.session_id, events)

        # Broadcast to WebSocket clients
        message = json.dumps({
            "type": "telemetry",
            "frame": {
                "elapsed_sec": frame.elapsed_sec,
                "stress": frame.stress,
                "tremor": frame.tremor,
                "click_panic": frame.click_panic,
                "tilt": frame.tilt,
                "apm": frame.apm,
            },
            "events": [
                {
                    "type": e.event_type.value,
                    "severity": e.severity,
                    "label": e.label,
                    "metadata": e.metadata,
                }
                for e in events
            ],
            "session": {
                "id": state.session_mgr.session_id,
                "game": state.session_mgr.current_game.name if state.session_mgr.current_game else None,
                "state": state.session_mgr.state,
            },
        })

        dead_clients = set()
        for ws in state.ws_clients:
            try:
                await ws.send_str(message)
            except Exception:
                dead_clients.add(ws)

        state.ws_clients -= dead_clients


async def session_ticker(app: web.Application) -> None:
    """Periodic session state updates at 1 Hz."""
    state: ServerState = app["state"]

    while True:
        await asyncio.sleep(1.0)

        if not state.session_mgr.is_active:
            continue

        (time.monotonic() - state.start_time) * 1000

        # Persist telemetry samples
        # (In a real implementation, we'd buffer frames and persist here)
        pass


# ------------------------------------------------------------------
# HTTP Handlers
# ------------------------------------------------------------------


async def handle_index(request: Request) -> Response:
    """Serve the desktop Clutch Autopsy dashboard."""
    project_root = Path(__file__).resolve().parent.parent.parent
    index_path = project_root / "web" / "index.html"
    if index_path.exists():
        return web.FileResponse(index_path)
    return web.Response(text="Dashboard not found", status=404)


async def handle_hud(request: Request) -> Response:
    """Serve the mobile/second-screen live radar HUD."""
    project_root = Path(__file__).resolve().parent.parent.parent
    hud_path = project_root / "web" / "hud.html"
    if hud_path.exists():
        return web.FileResponse(hud_path)
    return web.Response(text="HUD not found", status=404)


async def handle_status(request: Request) -> Response:
    """Return live engine status."""
    state: ServerState = request.app["state"]

    return web.json_response({
        "engine": {
            "stress": state.engine._stress,
            "baselines": state.engine.get_baselines(),
        },
        "session": {
            "id": state.session_mgr.session_id,
            "game": state.session_mgr.current_game.name if state.session_mgr.current_game else None,
            "state": state.session_mgr.state,
        },
        "lan_url": f"http://{state.lan_ip}:{SERVER.default_port}/hud",
        "ws_clients": len(state.ws_clients),
        "uptime_sec": time.monotonic() - state.start_time,
    })


async def handle_qr(request: Request) -> Response:
    """Generate and return QR code as inline SVG."""
    state: ServerState = request.app["state"]
    url = f"http://{state.lan_ip}:{SERVER.default_port}/hud"
    svg = generate_qr_svg(url, box_size=6, border=2)
    return web.Response(text=svg, content_type="image/svg+xml")


async def handle_sessions_list(request: Request) -> Response:
    """List recent sessions."""
    state: ServerState = request.app["state"]
    limit = int(request.query.get("limit", "10"))
    sessions = state.storage.get_recent_sessions(limit)
    return web.json_response({
        "sessions": [
            {
                "id": s.id,
                "game_name": s.game_name,
                "started_at": s.started_at,
                "ended_at": s.ended_at,
                "duration_sec": s.duration_sec,
                "avg_stress": s.avg_stress,
                "peak_stress": s.peak_stress,
                "composure_score": s.composure_score,
                "status": s.status,
            }
            for s in sessions
        ]
    })


async def handle_session_detail(request: Request) -> Response:
    """Get full session detail with telemetry and events."""
    state: ServerState = request.app["state"]
    session_id = int(request.match_info["session_id"])

    detail = state.storage.get_session_detail(session_id)
    if not detail:
        return web.json_response({"error": "Session not found"}, status=404)

    return web.json_response({
        "session": {
            "id": detail.summary.id,
            "game_name": detail.summary.game_name,
            "started_at": detail.summary.started_at,
            "ended_at": detail.summary.ended_at,
            "duration_sec": detail.summary.duration_sec,
            "avg_stress": detail.summary.avg_stress,
            "peak_stress": detail.summary.peak_stress,
            "avg_tremor": detail.summary.avg_tremor,
            "avg_tilt": detail.summary.avg_tilt,
            "composure_score": detail.summary.composure_score,
            "status": detail.summary.status,
        },
        "telemetry": [
            {
                "elapsed_sec": f.elapsed_sec,
                "stress": f.stress,
                "tremor": f.tremor,
                "click_panic": f.click_panic,
                "tilt": f.tilt,
                "apm": f.apm,
            }
            for f in detail.samples
        ],
        "events": [
            {
                "elapsed_sec": (e.timestamp_ms - state.storage._get_session_start_ms(session_id)) / 1000.0,
                "type": e.event_type.value,
                "severity": e.severity,
                "label": e.label,
                "metadata": e.metadata,
            }
            for e in detail.events
        ],
    })


async def handle_add_game(request: Request) -> Response:
    """Add a custom game profile."""
    state: ServerState = request.app["state"]
    try:
        data = await request.json()
        profile = GameProfile(
            name=data["name"],
            process_names=tuple(data["process_names"]),
            window_titles=tuple(data["window_titles"]),
            gsi_supported=data.get("gsi_supported", False),
        )
        game_id = state.storage.add_custom_game(profile)
        return web.json_response({"id": game_id, "name": profile.name})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=400)


async def handle_gsi_cs2(request: Request) -> Response:
    """Handle CS2 GSI webhook."""
    state: ServerState = request.app["state"]

    try:
        body = await request.read()
        headers = dict(request.headers)
        status, response = state.gsi_handler.handle_request(body, headers)
        return web.json_response(response, status=status)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def handle_websocket(request: Request) -> Response:
    """WebSocket endpoint for live telemetry."""
    state: ServerState = request.app["state"]

    ws = WebSocketResponse(heartbeat=SERVER.websocket_ping_interval)
    await ws.prepare(request)

    state.ws_clients.add(ws)

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                # Handle client messages if needed
                pass
            elif msg.type == web.WSMsgType.ERROR:
                break
    finally:
        state.ws_clients.discard(ws)

    return ws


# ------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------


async def run_server(
    host: str = SERVER.default_host,
    port: int = SERVER.default_port,
    lan_mode: bool = False,
    demo_mode: bool = False,
) -> None:
    """Run the server."""
    app, state = await create_server(host, port, lan_mode, demo_mode)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, host, port)
    await site.start()

    if lan_mode:
        pass

    try:
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        await runner.cleanup()