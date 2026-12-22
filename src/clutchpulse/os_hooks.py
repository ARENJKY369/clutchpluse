"""ClutchPulse OS Hooks - Passive input observation & auto-session lifecycle."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import platform
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from typing import Final, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from pynput import keyboard, mouse

from .config import GameProfile, TelemetryConfig, match_game_profile
from .telemetry import (
    BiometricEngine,
    EventMarker,
    EventType,
    KeyCode,
    MouseButton,
    RawClickEvent,
    RawKeyEvent,
    RawMouseEvent,
)


# ------------------------------------------------------------------
# Window Provider Protocol
# ------------------------------------------------------------------


class WindowProvider(ABC):
    """Abstract provider for foreground window detection."""

    @abstractmethod
    def get_foreground_info(self) -> tuple[Optional[str], Optional[str]]:
        """Return (process_name, window_title) or (None, None) on failure."""
        ...

    @abstractmethod
    def is_game_focused(self, profile: GameProfile) -> bool:
        """Check if a game profile matches the current foreground window."""
        ...


class MockWindowProvider(WindowProvider):
    """Mock provider for headless testing."""

    def __init__(self) -> None:
        self._process_name: Optional[str] = None
        self._window_title: Optional[str] = None

    def set_game(self, process_name: str, window_title: str) -> None:
        self._process_name = process_name
        self._window_title = window_title

    def clear(self) -> None:
        self._process_name = None
        self._window_title = None

    def get_foreground_info(self) -> tuple[Optional[str], Optional[str]]:
        return (self._process_name, self._window_title)

    def is_game_focused(self, profile: GameProfile) -> bool:
        if self._process_name is None and self._window_title is None:
            return False
        return match_game_profile(self._process_name, self._window_title) is not None


class WindowsForegroundProvider(WindowProvider):
    """Windows implementation using Win32 API."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32
        self._psapi = ctypes.windll.psapi
        self._kernel32 = ctypes.windll.kernel32

        # Constants
        self._MAX_PATH: Final[int] = 260

    def get_foreground_info(self) -> tuple[Optional[str], Optional[str]]:
        try:
            hwnd = self._user32.GetForegroundWindow()
            if not hwnd:
                return (None, None)

            # Get window title
            title_buffer = ctypes.create_unicode_buffer(512)
            self._user32.GetWindowTextW(hwnd, title_buffer, 512)
            window_title = title_buffer.value if title_buffer.value else None

            # Get process ID
            pid = ctypes.wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

            # Get process name
            process_name = None
            if pid.value:
                h_process = self._kernel32.OpenProcess(
                    0x0400 | 0x0010,  # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
                    False,
                    pid.value,
                )
                if h_process:
                    try:
                        exe_buffer = ctypes.create_unicode_buffer(self._MAX_PATH)
                        size = ctypes.wintypes.DWORD(self._MAX_PATH)
                        if self._psapi.GetModuleFileNameExW(
                            h_process, None, exe_buffer, size
                        ):
                            import os

                            process_name = os.path.basename(exe_buffer.value)
                    finally:
                        self._kernel32.CloseHandle(h_process)

            return (process_name, window_title)
        except Exception:
            return (None, None)

    def is_game_focused(self, profile: GameProfile) -> bool:
        process_name, window_title = self.get_foreground_info()
        return match_game_profile(process_name, window_title) is not None


# ------------------------------------------------------------------
# Input Observer
# ------------------------------------------------------------------


@dataclass(slots=True)
class InputEvent:
    """Unified input event for the bounded queue."""

    timestamp_ms: float
    event_type: str  # "mouse_move", "mouse_click", "key"
    code: int  # dx/dy for move, button for click, key for key
    value: int  # x/y for move, 1/0 for click press/release, 1/0 for key press/release
    extra: int = 0  # is_repeat for keys, x/y for clicks


class InputObserver:
    """
    Non-blocking input listener using pynput.

    Pushes compact immutable events into a thread-safe bounded deque.
    Callbacks return in < 50 microseconds to avoid game frame pacing impact.
    """

    def __init__(
        self,
        max_events: int = 4096,
        on_mouse_move=None,
        on_mouse_click=None,
        on_key=None,
    ) -> None:
        self._queue: deque[InputEvent] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self._mouse_listener: Optional[object] = None
        self._keyboard_listener: Optional[object] = None
        self._running = False

        # Callbacks for direct engine feeding (bypass queue for lower latency)
        self._on_mouse_move = on_mouse_move
        self._on_mouse_click = on_mouse_click
        self._on_key = on_key

        # Track mouse position for relative moves
        self._last_mouse_pos: tuple[int, int] = (0, 0)
        self._mouse_pos_initialized = False

    def _get_pynput(self):
        """Lazy-load pynput modules."""
        from pynput import keyboard, mouse
        return keyboard, mouse

    def start(self) -> None:
        """Start the input listeners."""
        if self._running:
            return

        keyboard, mouse = self._get_pynput()

        self._mouse_listener = mouse.Listener(
            on_move=self._on_move,
            on_click=self._on_click,
            on_scroll=lambda *args: None,  # Ignore scroll
        )
        self._keyboard_listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )

        self._mouse_listener.start()
        self._keyboard_listener.start()
        self._running = True

    def stop(self) -> None:
        """Stop the input listeners."""
        if not self._running:
            return

        if self._mouse_listener:
            self._mouse_listener.stop()
            self._mouse_listener = None
        if self._keyboard_listener:
            self._keyboard_listener.stop()
            self._keyboard_listener = None
        self._running = False

    def get_events(self) -> list[InputEvent]:
        """Drain and return all queued events."""
        with self._lock:
            events = list(self._queue)
            self._queue.clear()
        return events

    def clear(self) -> None:
        """Clear the event queue."""
        with self._lock:
            self._queue.clear()

    # ------------------------------------------------------------------
    # pynput callbacks (must be fast!)
    # ------------------------------------------------------------------

    def _on_move(self, x: int, y: int) -> None:
        now = time.monotonic() * 1000

        if not self._mouse_pos_initialized:
            self._last_mouse_pos = (x, y)
            self._mouse_pos_initialized = True
            return

        dx = x - self._last_mouse_pos[0]
        dy = y - self._last_mouse_pos[1]
        self._last_mouse_pos = (x, y)

        # Direct callback for lowest latency
        if self._on_mouse_move:
            self._on_mouse_move(now, dx, dy, x, y)

        # Also queue for debugging/replay
        with self._lock:
            self._queue.append(
                InputEvent(now, "mouse_move", dx, dy, x, y)
            )

    def _on_click(self, x: int, y: int, button: object, pressed: bool) -> None:
        now = time.monotonic() * 1000

        # Use string comparison to avoid importing pynput at module level
        button_name = getattr(button, "name", str(button)).lower()
        btn_map = {
            "left": MouseButton.LEFT,
            "right": MouseButton.RIGHT,
            "middle": MouseButton.MIDDLE,
            "x1": MouseButton.X1,
            "x2": MouseButton.X2,
        }
        btn = btn_map.get(button_name, MouseButton.LEFT)

        if self._on_mouse_click:
            self._on_mouse_click(now, btn, pressed, x, y)

        with self._lock:
            self._queue.append(
                InputEvent(now, "mouse_click", btn.value, 1 if pressed else 0, x, y)
            )

    def _on_press(self, key) -> None:
        now = time.monotonic() * 1000
        kc = KeyCode.from_pynput(key)
        if kc is None:
            return

        # Check for auto-repeat (pynput doesn't expose this directly on all platforms)
        # We detect by checking if key is already held
        is_repeat = False  # Simplified - would need platform-specific handling

        if self._on_key:
            self._on_key(now, kc, True, is_repeat)

        with self._lock:
            # Use hash of keycode for queue storage
            self._queue.append(
                InputEvent(now, "key", hash(kc), 1, 0, 1 if is_repeat else 0)
            )

    def _on_release(self, key) -> None:
        now = time.monotonic() * 1000
        kc = KeyCode.from_pynput(key)
        if kc is None:
            return

        if self._on_key:
            self._on_key(now, kc, False, False)

        with self._lock:
            self._queue.append(
                InputEvent(now, "key", hash(kc), 0, 0, 0)
            )


# ------------------------------------------------------------------
# Session State Machine
# ------------------------------------------------------------------


class SessionState:
    IDLE = "idle"
    ARMING = "arming"
    ACTIVE = "active"
    PAUSED_ALT_TAB = "paused_alt_tab"
    FINALIZED = "finalized"


@dataclass(slots=True)
class SessionContext:
    """Current session tracking context."""

    state: str = SessionState.IDLE
    game_profile: Optional[GameProfile] = None
    session_id: Optional[int] = None
    armed_at: float = 0.0
    last_focus_ms: float = 0.0
    grace_period_ms: float = 5000.0
    idle_timeout_ms: float = 60000.0


class AutoSessionManager:
    """
    Manages automatic session lifecycle based on game focus.

    IDLE -> ARMING (game focused) -> ACTIVE (grace period elapsed)
    ACTIVE -> PAUSED_ALT_TAB (focus lost) -> ACTIVE (focus regained)
    PAUSED_ALT_TAB -> FINALIZED (idle timeout exceeded)
    """

    def __init__(
        self,
        engine: BiometricEngine,
        storage,
        window_provider: WindowProvider,
        grace_period_ms: float = 5000.0,
        idle_timeout_ms: float = 60000.0,
    ) -> None:
        self._engine = engine
        self._storage = storage
        self._window_provider = window_provider
        self._ctx = SessionContext(
            grace_period_ms=grace_period_ms,
            idle_timeout_ms=idle_timeout_ms,
        )
        self._lock = threading.Lock()
        self._last_known_game: Optional[GameProfile] = None

    def tick(self, now_ms: float) -> Optional[EventMarker]:
        """
        Called periodically (e.g., 10 Hz) to update session state.
        Returns an event marker if state changed significantly.
        """
        with self._lock:
            return self._tick_internal(now_ms)

    def _tick_internal(self, now_ms: float) -> Optional[EventMarker]:
        process_name, window_title = self._window_provider.get_foreground_info()
        current_game = match_game_profile(process_name, window_title)

        # No game focused
        if current_game is None:
            if self._ctx.state in (SessionState.ACTIVE, SessionState.PAUSED_ALT_TAB):
                return self._handle_focus_lost(now_ms)
            elif self._ctx.state == SessionState.ARMING:
                self._ctx.state = SessionState.IDLE
                self._ctx.game_profile = None
                self._ctx.armed_at = 0.0
            return None

        # Game focused
        if self._ctx.state == SessionState.IDLE:
            return self._start_arming(current_game, now_ms)
        elif self._ctx.state == SessionState.ARMING:
            return self._check_arming(current_game, now_ms)
        elif self._ctx.state == SessionState.PAUSED_ALT_TAB:
            return self._handle_focus_regained(current_game, now_ms)
        elif self._ctx.state == SessionState.ACTIVE:
            if current_game != self._ctx.game_profile:
                # Switched games mid-session - finalize old, start new
                self._finalize_session(now_ms)
                return self._start_arming(current_game, now_ms)
            self._ctx.last_focus_ms = now_ms
            return None

        return None

    def _start_arming(self, game: GameProfile, now_ms: float) -> Optional[EventMarker]:
        self._ctx.state = SessionState.ARMING
        self._ctx.game_profile = game
        self._ctx.armed_at = now_ms
        self._ctx.last_focus_ms = now_ms
        self._last_known_game = game
        return EventMarker(
            timestamp_ms=now_ms,
            event_type=EventType.GSI_EVENT,
            severity=10.0,
            label=f"Session Arming: {game.name}",
            metadata={"game": game.name, "phase": "arming"},
        )

    def _check_arming(self, game: GameProfile, now_ms: float) -> Optional[EventMarker]:
        if game != self._ctx.game_profile:
            # Different game - restart arming
            return self._start_arming(game, now_ms)

        if (now_ms - self._ctx.armed_at) >= self._ctx.grace_period_ms:
            # Grace period elapsed - start session
            self._ctx.state = SessionState.ACTIVE
            self._ctx.session_id = self._storage.create_session(game.name)
            self._engine.start_session(now_ms)
            self._ctx.last_focus_ms = now_ms
            return EventMarker(
                timestamp_ms=now_ms,
                event_type=EventType.GSI_EVENT,
                severity=20.0,
                label=f"Session Started: {game.name}",
                metadata={"game": game.name, "session_id": self._ctx.session_id, "phase": "active"},
            )
        return None

    def _handle_focus_lost(self, now_ms: float) -> Optional[EventMarker]:
        if self._ctx.state == SessionState.ACTIVE:
            self._ctx.state = SessionState.PAUSED_ALT_TAB
            self._engine.clear_held_keys()
            if self._ctx.session_id:
                self._storage.pause_session(self._ctx.session_id)
            return EventMarker(
                timestamp_ms=now_ms,
                event_type=EventType.GSI_EVENT,
                severity=15.0,
                label="Session Paused (Alt-Tab)",
                metadata={"phase": "paused", "session_id": self._ctx.session_id},
            )
        elif self._ctx.state == SessionState.ARMING:
            self._ctx.state = SessionState.IDLE
            self._ctx.game_profile = None
            self._ctx.armed_at = 0.0
        return None

    def _handle_focus_regained(self, game: GameProfile, now_ms: float) -> Optional[EventMarker]:
        if game == self._ctx.game_profile:
            self._ctx.state = SessionState.ACTIVE
            self._ctx.last_focus_ms = now_ms
            if self._ctx.session_id:
                self._storage.resume_session(self._ctx.session_id)
            return EventMarker(
                timestamp_ms=now_ms,
                event_type=EventType.GSI_EVENT,
                severity=15.0,
                label="Session Resumed",
                metadata={"phase": "active", "session_id": self._ctx.session_id},
            )
        else:
            # Different game - finalize old, start new arming
            self._finalize_session(now_ms)
            return self._start_arming(game, now_ms)

    def _finalize_session(self, now_ms: float) -> Optional[EventMarker]:
        if self._ctx.session_id and self._ctx.state in (
            SessionState.ACTIVE,
            SessionState.PAUSED_ALT_TAB,
        ):
            # Compute final stats from storage
            samples = self._storage.get_samples(self._ctx.session_id)
            if samples:
                avg_stress = sum(s.stress for s in samples) / len(samples)
                peak_stress = max(s.stress for s in samples)
                avg_tremor = sum(s.tremor for s in samples) / len(samples)
                avg_tilt = sum(s.tilt for s in samples) / len(samples)
                # Composure = inverse of stress variance
                stress_var = sum((s.stress - avg_stress) ** 2 for s in samples) / len(samples)
                composure = max(0.0, 100.0 - stress_var * 0.5)
            else:
                avg_stress = peak_stress = avg_tremor = avg_tilt = composure = 0.0

            self._storage.end_session(
                self._ctx.session_id,
                avg_stress,
                peak_stress,
                avg_tremor,
                avg_tilt,
                composure,
            )

            event = EventMarker(
                timestamp_ms=now_ms,
                event_type=EventType.GSI_EVENT,
                severity=30.0,
                label=f"Session Ended: {self._ctx.game_profile.name if self._ctx.game_profile else 'Unknown'}",
                metadata={
                    "phase": "finalized",
                    "session_id": self._ctx.session_id,
                    "avg_stress": avg_stress,
                    "peak_stress": peak_stress,
                },
            )

            self._ctx.state = SessionState.FINALIZED
            self._ctx.session_id = None
            self._ctx.game_profile = None
            return event

        self._ctx.state = SessionState.IDLE
        self._ctx.session_id = None
        self._ctx.game_profile = None
        return None

    def check_idle_timeout(self, now_ms: float) -> Optional[EventMarker]:
        """Check if paused session has exceeded idle timeout."""
        with self._lock:
            if self._ctx.state == SessionState.PAUSED_ALT_TAB:
                if (now_ms - self._ctx.last_focus_ms) >= self._ctx.idle_timeout_ms:
                    return self._finalize_session(now_ms)
        return None

    def force_finalize(self, now_ms: float) -> Optional[EventMarker]:
        """Force finalize current session (e.g., on shutdown)."""
        with self._lock:
            return self._finalize_session(now_ms)

    @property
    def is_active(self) -> bool:
        return self._ctx.state == SessionState.ACTIVE

    @property
    def current_game(self) -> Optional[GameProfile]:
        return self._ctx.game_profile

    @property
    def session_id(self) -> Optional[int]:
        return self._ctx.session_id

    @property
    def state(self) -> str:
        return self._ctx.state


# ------------------------------------------------------------------
# Platform Factory
# ------------------------------------------------------------------


def create_window_provider() -> WindowProvider:
    """Create appropriate window provider for current platform."""
    if platform.system() == "Windows":
        try:
            return WindowsForegroundProvider()
        except Exception:
            return MockWindowProvider()
    return MockWindowProvider()


def create_input_observer(
    engine: BiometricEngine,
    max_events: int = 4096,
) -> InputObserver:
    """Create input observer wired to biometric engine."""

    def on_mouse_move(ts: float, dx: int, dy: int, x: int, y: int) -> None:
        engine.process_mouse_move(RawMouseEvent(ts, dx, dy, x, y))

    def on_mouse_click(ts: float, btn: MouseButton, pressed: bool, x: int, y: int) -> None:
        engine.process_click(RawClickEvent(ts, btn, pressed, x, y))

    def on_key(ts: float, kc: KeyCode, pressed: bool, is_repeat: bool) -> None:
        engine.process_key(RawKeyEvent(ts, kc, pressed, is_repeat))

    return InputObserver(
        max_events=max_events,
        on_mouse_move=on_mouse_move,
        on_mouse_click=on_mouse_click,
        on_key=on_key,
    )