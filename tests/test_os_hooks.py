"""Tests for os_hooks module - window provider, input observer, session manager."""

import os
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

from clutchpulse.config import GameProfile, TelemetryConfig
from clutchpulse.os_hooks import (
    AutoSessionManager,
    InputObserver,
    MockWindowProvider,
    SessionState,
    WindowsForegroundProvider,
    create_window_provider,
)
from clutchpulse.storage import Storage
from clutchpulse.telemetry import BiometricEngine, EventType, KeyCode, MouseButton


# Check if we're in a headless environment
HEADLESS = sys.platform.startswith("linux") and "DISPLAY" not in os.environ


def _skip_if_headless():
    if HEADLESS:
        pytest.skip("Requires X11 display")


class TestMockWindowProvider:
    def test_initial_state_none(self) -> None:
        provider = MockWindowProvider()
        assert provider.get_foreground_info() == (None, None)
        assert provider.is_game_focused(GameProfile("Test", ("test.exe",), ("Test",))) is False

    def test_set_game(self) -> None:
        provider = MockWindowProvider()
        provider.set_game("cs2.exe", "Counter-Strike 2")
        assert provider.get_foreground_info() == ("cs2.exe", "Counter-Strike 2")

        profile = GameProfile("CS2", ("cs2.exe",), ("Counter-Strike 2",))
        assert provider.is_game_focused(profile) is True

    def test_clear(self) -> None:
        provider = MockWindowProvider()
        provider.set_game("test.exe", "Test")
        provider.clear()
        assert provider.get_foreground_info() == (None, None)


class TestInputObserver:
    @pytest.fixture
    def engine(self) -> BiometricEngine:
        return BiometricEngine(TelemetryConfig())

    def test_start_stop(self, engine: BiometricEngine) -> None:
        if sys.platform.startswith("linux"):
            pytest.skip("Requires X11 display on Linux")
        observer = InputObserver(on_mouse_move=lambda *a: None)
        observer.start()
        assert observer._running is True
        observer.stop()
        assert observer._running is False

    def test_mouse_move_callback(self, engine: BiometricEngine) -> None:
        if sys.platform.startswith("linux"):
            pytest.skip("Requires X11 display on Linux")
        moves = []

        def on_move(ts, dx, dy, x, y):
            moves.append((dx, dy, x, y))

        observer = InputObserver(on_mouse_move=on_move)
        observer.start()

        # Simulate pynput callback
        observer._on_move(100, 100)
        observer._on_move(110, 105)  # dx=10, dy=5

        observer.stop()

        assert len(moves) == 1
        assert moves[0] == (10, 5, 110, 105)

    def test_mouse_click_callback(self, engine: BiometricEngine) -> None:
        if sys.platform.startswith("linux"):
            pytest.skip("Requires X11 display on Linux")
        clicks = []

        def on_click(ts, btn, pressed, x, y):
            clicks.append((btn, pressed, x, y))

        observer = InputObserver(on_mouse_click=on_click)
        observer.start()

        # Simulate left click
        from pynput.mouse import Button
        observer._on_click(100, 100, Button.left, True)
        observer._on_click(100, 100, Button.left, False)

        observer.stop()

        assert len(clicks) == 2
        assert clicks[0][1] is True   # pressed
        assert clicks[1][1] is False  # released

    def test_key_callback(self, engine: BiometricEngine) -> None:
        if sys.platform.startswith("linux"):
            pytest.skip("Requires X11 display on Linux")
        keys = []

        def on_key(ts, kc, pressed, is_repeat):
            keys.append((kc, pressed, is_repeat))

        observer = InputObserver(on_key=on_key)
        observer.start()

        # Simulate key press/release using pynput
        from pynput.keyboard import Key
        observer._on_press(Key.space)
        observer._on_release(Key.space)

        observer.stop()

        assert len(keys) == 2
        assert keys[0][1] is True   # pressed
        assert keys[1][1] is False  # released

    def test_queue_bounded(self, engine: BiometricEngine) -> None:
        observer = InputObserver(max_events=10)
        # Don't call start() to avoid pynput import
        for i in range(20):
            observer._queue.append(MagicMock())

        events = observer.get_events()
        assert len(events) == 10  # Should be bounded

    def test_clear_queue(self, engine: BiometricEngine) -> None:
        observer = InputObserver(max_events=100)
        for i in range(50):
            observer._queue.append(MagicMock())
        observer.clear()
        events = observer.get_events()
        assert len(events) == 0


class TestAutoSessionManager:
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
    def provider(self) -> MockWindowProvider:
        return MockWindowProvider()

    def test_idle_to_arming(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=100.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        event = mgr.tick(now)

        assert event is not None
        assert event.label == "Session Arming: Counter-Strike 2"
        assert mgr.state == SessionState.ARMING

    def test_arming_to_active_after_grace(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=100.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        mgr.tick(now)  # ARMING

        # Before grace period
        event = mgr.tick(now + 50)
        assert event is None
        assert mgr.state == SessionState.ARMING

        # After grace period
        event = mgr.tick(now + 150)
        assert event is not None
        assert "Session Started" in event.label
        assert mgr.state == SessionState.ACTIVE
        assert mgr.session_id is not None

    def test_active_to_paused_on_focus_loss(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=10.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        mgr.tick(now)      # ARMING
        mgr.tick(now + 20) # ACTIVE

        provider.clear()  # Focus lost
        event = mgr.tick(now + 100)

        assert event is not None
        assert "Paused" in event.label
        assert mgr.state == SessionState.PAUSED_ALT_TAB

    def test_paused_to_active_on_focus_regain(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=10.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        mgr.tick(now)
        mgr.tick(now + 20)

        provider.clear()
        mgr.tick(now + 100)  # PAUSED

        provider.set_game("cs2.exe", "Counter-Strike 2")
        event = mgr.tick(now + 200)

        assert event is not None
        assert "Resumed" in event.label
        assert mgr.state == SessionState.ACTIVE

    def test_idle_timeout_finalizes(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=10.0, idle_timeout_ms=100.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        mgr.tick(now)
        mgr.tick(now + 20)  # ACTIVE

        provider.clear()
        mgr.tick(now + 100)  # PAUSED

        # Before idle timeout
        event = mgr.check_idle_timeout(now + 150)
        assert event is not None  # check_idle_timeout returns event when timeout exceeded
        assert "Session Ended" in event.label
        assert mgr.state == SessionState.FINALIZED

    def test_force_finalize(self, engine: BiometricEngine, mock_storage: Storage, provider: MockWindowProvider) -> None:
        mgr = AutoSessionManager(engine, mock_storage, provider, grace_period_ms=10.0)
        provider.set_game("cs2.exe", "Counter-Strike 2")

        now = time.monotonic() * 1000
        mgr.tick(now)
        mgr.tick(now + 20)  # ACTIVE

        event = mgr.force_finalize(now + 100)

        assert event is not None
        assert "Session Ended" in event.label
        assert mgr.state == SessionState.FINALIZED


class TestCreateWindowProvider:
    def test_returns_provider(self) -> None:
        provider = create_window_provider()
        assert provider is not None
        assert hasattr(provider, "get_foreground_info")
        assert hasattr(provider, "is_game_focused")


class TestWindowsForegroundProvider:
    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    @patch("ctypes.windll.user32.GetForegroundWindow")
    @patch("ctypes.windll.user32.GetWindowTextW")
    @patch("ctypes.windll.user32.GetWindowThreadProcessId")
    @patch("ctypes.windll.kernel32.OpenProcess")
    @patch("ctypes.windll.psapi.GetModuleFileNameExW")
    @patch("ctypes.windll.kernel32.CloseHandle")
    def test_get_foreground_info(
        self, mock_close, mock_get_module, mock_open, mock_get_pid, mock_get_title, mock_get_hwnd
    ) -> None:
        # Setup mocks
        mock_get_hwnd.return_value = 12345
        mock_get_title.return_value = 10  # length
        mock_get_pid.return_value = None  # pid set via byref

        provider = WindowsForegroundProvider()
        process, title = provider.get_foreground_info()

        # Should not crash
        assert isinstance(process, (str, type(None)))
        assert isinstance(title, (str, type(None)))