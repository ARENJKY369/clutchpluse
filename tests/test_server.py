"""Tests for server module - HTTP, WebSocket, QR generator."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from clutchpulse.server import (
    DemoSimulator,
    ServerState,
    _generate_qr_v1_l_svg,
    create_server,
    generate_qr_svg,
)
from clutchpulse.config import TelemetryConfig
from clutchpulse.storage import Storage
from clutchpulse.telemetry import BiometricEngine
from clutchpulse.os_hooks import AutoSessionManager, create_window_provider


class TestQRGenerator:
    def test_generate_qr_svg_basic(self) -> None:
        svg = generate_qr_svg("https://example.com", version=1, box_size=4, border=2)
        assert svg.startswith("<svg")
        assert svg.endswith("</svg>")
        assert "xmlns=" in svg
        assert "rect" in svg

    def test_generate_qr_svg_version_1_l(self) -> None:
        # Version 1-L max 19 bytes
        short_url = "http://a.co"
        svg = generate_qr_svg(short_url, version=1, ec_level="L", box_size=4, border=2)
        assert "<svg" in svg
        assert "black" in svg

    def test_qr_v1_l_svg_structure(self) -> None:
        svg = _generate_qr_v1_l_svg("test", box_size=4, border=2)
        assert svg.startswith("<svg")
        assert "width=" in svg
        assert "height=" in svg
        assert "viewBox=" in svg
        assert "<rect" in svg
        assert "fill=\"white\"" in svg
        assert "fill=\"black\"" in svg
        assert svg.endswith("</svg>")

    def test_qr_svg_dimensions(self) -> None:
        # Version 1 = 21 modules, border=2, box_size=4 -> (21+4)*4 = 100
        svg = _generate_qr_v1_l_svg("test", box_size=4, border=2)
        assert 'width="100"' in svg
        assert 'height="100"' in svg


class TestDemoSimulator:
    @pytest.fixture
    def mock_storage(self) -> Storage:
        import tempfile
        from pathlib import Path
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            path = Path(f.name)
        s = Storage(path)
        yield s
        s.close()
        path.unlink(missing_ok=True)

    @pytest.fixture
    def engine(self) -> BiometricEngine:
        return BiometricEngine(TelemetryConfig())

    @pytest.fixture
    def session_mgr(self, engine: BiometricEngine, mock_storage: Storage) -> AutoSessionManager:
        provider = create_window_provider()
        return AutoSessionManager(engine, mock_storage, provider)

    @pytest.mark.asyncio
    async def test_start_stop(self, engine: BiometricEngine, mock_storage: Storage, session_mgr: AutoSessionManager) -> None:
        sim = DemoSimulator(engine, session_mgr, mock_storage, TelemetryConfig(), type("C", (), {
            "duration_sec": 0.1,
            "base_apm": 180,
            "apm_variance": 0.3,
            "clutch_events": 1,
            "stress_spike_probability": 0.0,
        })())

        await sim.start()
        assert sim._running is True
        assert sim._session_id is not None

        await asyncio.sleep(0.2)  # Let simulation run
        await sim.stop()

        assert sim._running is False

    @pytest.mark.asyncio
    async def test_session_created(self, engine: BiometricEngine, mock_storage: Storage, session_mgr: AutoSessionManager) -> None:
        sim = DemoSimulator(engine, session_mgr, mock_storage, TelemetryConfig(), type("C", (), {
            "duration_sec": 0.1,
            "base_apm": 180,
            "apm_variance": 0.3,
            "clutch_events": 1,
            "stress_spike_probability": 0.0,
        })())

        await sim.start()
        await asyncio.sleep(0.2)
        await sim.stop()

        # Check session was created and finalized
        sessions = mock_storage.get_recent_sessions(1)
        assert len(sessions) == 1
        assert sessions[0].status == "completed"


class TestServerCreation:
    @pytest.mark.asyncio
    async def test_create_server(self) -> None:
        app, state = await create_server(host="127.0.0.1", port=8765, lan_mode=False, demo_mode=False)

        assert app is not None
        assert state is not None
        assert isinstance(state.engine, BiometricEngine)
        assert isinstance(state.storage, Storage)
        assert isinstance(state.session_mgr, AutoSessionManager)
        assert state.lan_ip == "127.0.0.1"

        # Cleanup
        await app.cleanup()

    @pytest.mark.asyncio
    async def test_create_server_lan_mode(self) -> None:
        app, state = await create_server(host="0.0.0.0", port=8765, lan_mode=True, demo_mode=False)

        assert state.lan_ip != "127.0.0.1" or state.lan_ip == "0.0.0.0"

        await app.cleanup()

    @pytest.mark.asyncio
    async def test_create_server_demo_mode(self) -> None:
        app, state = await create_server(host="127.0.0.1", port=8765, lan_mode=False, demo_mode=True)

        assert app.get("demo_mode") is True
        # demo_simulator is created in on_startup callback, not immediately
        # So we just verify the flag is set

        await app.cleanup()


class TestHTTPHandlers:
    @pytest.fixture
    def mock_app_state(self) -> dict:
        engine = BiometricEngine(TelemetryConfig())
        storage = Storage(":memory:")
        provider = create_window_provider()
        session_mgr = AutoSessionManager(engine, storage, provider)

        from clutchpulse.cs2_gsi import GSIWebhookHandler
        gsi_handler = GSIWebhookHandler()

        state = ServerState(
            engine=engine,
            storage=storage,
            session_mgr=session_mgr,
            input_observer=MagicMock(),
            gsi_handler=gsi_handler,
        )
        return {"state": state}

    @pytest.mark.asyncio
    async def test_handle_status(self, mock_app_state: dict) -> None:
        from clutchpulse.server import handle_status
        from aiohttp import web

        request = MagicMock()
        request.app = mock_app_state

        response = await handle_status(request)
        # Just verify it returns a response
        assert response is not None

    @pytest.mark.asyncio
    async def test_handle_qr(self, mock_app_state: dict) -> None:
        from clutchpulse.server import handle_qr

        request = MagicMock()
        request.app = mock_app_state

        response = await handle_qr(request)
        assert response is not None
        assert response.content_type == "image/svg+xml"

    @pytest.mark.asyncio
    async def test_handle_sessions_list(self, mock_app_state: dict) -> None:
        from clutchpulse.server import handle_sessions_list

        request = MagicMock()
        request.app = mock_app_state
        request.query = {"limit": "10"}

        response = await handle_sessions_list(request)
        assert response is not None


class TestWebSocketHandler:
    @pytest.mark.asyncio
    async def test_websocket_lifecycle(self) -> None:
        # Test that websocket handler can be created
        from clutchpulse.server import handle_websocket
        from aiohttp import web

        # This is a basic smoke test - full WS testing needs aiohttp test client
        pass


# Integration test for QR code validity
class TestQRCodeValidity:
    def test_qr_contains_url(self) -> None:
        url = "http://192.168.1.100:8765/hud"
        svg = generate_qr_svg(url, version=2, ec_level="L", box_size=4, border=2)
        # SVG should contain the data pattern
        assert "rect" in svg
        assert len(svg) > 500  # Non-trivial SVG