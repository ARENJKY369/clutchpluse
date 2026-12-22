"""ClutchPulse Biometric Engine - Pure, deterministic, side-effect-free telemetry processing."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Final


class EventType(Enum):
    """Biometric event marker types."""

    PANIC_SPIKE = "panic_spike"
    AIM_TREMOR_SURGE = "aim_tremor_surge"
    TILT_WARNING = "tilt_warning"
    PEAK_COMPOSURE_STREAK = "peak_composure_streak"
    GSI_EVENT = "gsi_event"


class MouseButton(Enum):
    LEFT = 1
    RIGHT = 2
    MIDDLE = 3
    X1 = 4
    X2 = 5


class KeyCode(Enum):
    """Relevant movement/action keys."""

    W = "w"
    A = "a"
    S = "s"
    D = "d"
    SPACE = "space"
    SHIFT = "shift"
    CTRL = "ctrl"

    @classmethod
    def from_pynput(cls, key) -> KeyCode | None:
        """Convert pynput key to KeyCode."""
        if hasattr(key, "char") and key.char:
            ch = key.char.lower()
            if ch in ("w", "a", "s", "d"):
                return cls(ch)
        if hasattr(key, "name"):
            name = key.name.lower()
            if name == "space":
                return cls.SPACE
            if name in ("shift", "shift_l", "shift_r"):
                return cls.SHIFT
            if name in ("ctrl", "ctrl_l", "ctrl_r"):
                return cls.CTRL
        return None

    @property
    def is_movement(self) -> bool:
        return self in (KeyCode.W, KeyCode.A, KeyCode.S, KeyCode.D)


@dataclass(frozen=True, slots=True)
class RawMouseEvent:
    timestamp_ms: float
    dx: int
    dy: int
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class RawKeyEvent:
    timestamp_ms: float
    key: KeyCode
    pressed: bool
    is_repeat: bool


@dataclass(frozen=True, slots=True)
class RawClickEvent:
    timestamp_ms: float
    button: MouseButton
    pressed: bool
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class EventMarker:
    """Emitted when biometric thresholds are crossed."""

    timestamp_ms: float
    event_type: EventType
    severity: float  # 0-100
    label: str
    metadata: dict = field(default_factory=dict)


@dataclass(slots=True)
class WelfordState:
    """Welford's online algorithm state for adaptive baselines."""

    count: int = 0
    mean: float = 0.0
    m2: float = 0.0

    def update(self, value: float) -> None:
        self.count += 1
        delta = value - self.mean
        self.mean += delta / self.count
        delta2 = value - self.mean
        self.m2 += delta * delta2

    @property
    def variance(self) -> float:
        if self.count < 2:
            return 0.0
        return self.m2 / (self.count - 1)

    @property
    def std_dev(self) -> float:
        return math.sqrt(self.variance) if self.variance > 0 else 0.0

    def z_score(self, value: float) -> float:
        sd = self.std_dev
        return (value - self.mean) / sd if sd > 0 else 0.0


@dataclass(slots=True)
class KeyState:
    """Tracks per-key press/release timing."""

    last_keydown_ms: float | None = None
    last_keyup_ms: float | None = None
    dwell_times: deque = field(default_factory=lambda: deque(maxlen=128))
    flight_times: deque = field(default_factory=lambda: deque(maxlen=128))
    is_held: bool = False


@dataclass(slots=True)
class ClickState:
    """Tracks mouse button press/release timing."""

    last_press_ms: float | None = None
    hold_durations: deque = field(default_factory=lambda: deque(maxlen=64))
    inter_click_intervals: deque = field(default_factory=lambda: deque(maxlen=64))
    last_release_ms: float | None = None


@dataclass(frozen=True, slots=True)
class TelemetryFrame:
    """Single telemetry output frame."""

    elapsed_sec: float
    stress: float
    tremor: float
    click_panic: float
    tilt: float
    apm: int


class BiometricEngine:
    """
    Deterministic biometric processing engine.

    Accepts explicit monotonic timestamps (now_ms) for full testability.
    Zero side effects, zero OS dependencies.
    """

    def __init__(self, config: TelemetryConfig | None = None) -> None:
        self.cfg = config or TelemetryConfig()

        # Mouse tremor tracking
        self._mouse_vectors: deque[tuple[float, float, float]] = deque(
            maxlen=int(self.cfg.tremor_window_ms / 1000 * self.cfg.live_frame_rate_hz * 2)
        )
        self._last_mouse_pos: tuple[int, int] | None = None
        self._post_flick_oscillation: float = 0.0
        _last_flick_ms: float | None = None

        # Click panic tracking
        self._click_states: dict[MouseButton, ClickState] = {
            btn: ClickState() for btn in MouseButton
        }

        # WASD tilt tracking
        self._key_states: dict[KeyCode, KeyState] = {
            kc: KeyState() for kc in KeyCode
        }
        self._dwell_baseline = WelfordState()
        self._flight_baseline = WelfordState()

        # Stress integrator
        self._stress: float = 0.0
        self._last_stress_update_ms: float | None = None

        # Event emission cooldowns
        self._last_event_ms: dict[EventType, float] = {}

        # APM tracking
        self._action_timestamps: deque[float] = deque(maxlen=2048)

        # Session timing
        self._session_start_ms: float | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start_session(self, now_ms: float) -> None:
        """Initialize session timing."""
        self._session_start_ms = now_ms
        self._last_stress_update_ms = now_ms

    def process_mouse_move(self, event: RawMouseEvent) -> None:
        """Process a raw mouse movement event."""
        if self._last_mouse_pos is not None:
            dx = event.x - self._last_mouse_pos[0]
            dy = event.y - self._last_mouse_pos[1]

            # Guard against extreme multi-monitor jumps
            dist = math.hypot(dx, dy)
            if dist > self.cfg.extreme_jump_px:
                self._last_mouse_pos = (event.x, event.y)
                return

            if dist >= self.cfg.tremor_min_displacement_px:
                self._mouse_vectors.append((event.timestamp_ms, dx, dy))
                self._track_flick_oscillation(dist, event.timestamp_ms)

            self._action_timestamps.append(event.timestamp_ms)

        self._last_mouse_pos = (event.x, event.y)

    def process_key(self, event: RawKeyEvent) -> None:
        """Process a raw keyboard event."""
        if event.is_repeat:
            return

        state = self._key_states[event.key]
        now = event.timestamp_ms

        if event.pressed:
            if not state.is_held:
                # Flight time since last release of ANY movement key
                if state.last_keyup_ms is not None:
                    flight = now - state.last_keyup_ms
                    if 0 < flight < 2000:  # Sanity bound
                        state.flight_times.append(flight)
                        self._flight_baseline.update(flight)

                state.last_keydown_ms = now
                state.is_held = True
        else:
            if state.is_held and state.last_keydown_ms is not None:
                dwell = now - state.last_keydown_ms
                if 0 < dwell < 5000:  # Sanity bound
                    state.dwell_times.append(dwell)
                    self._dwell_baseline.update(dwell)

                state.last_keyup_ms = now
                state.is_held = False

        if event.key.is_movement:
            self._action_timestamps.append(now)

    def process_click(self, event: RawClickEvent) -> None:
        """Process a raw mouse click event."""
        state = self._click_states[event.button]
        now = event.timestamp_ms

        if event.pressed:
            if state.last_release_ms is not None:
                ici = now - state.last_release_ms
                if 0 < ici < 3000:
                    state.inter_click_intervals.append(ici)

            state.last_press_ms = now
        else:
            if state.last_press_ms is not None:
                hold = now - state.last_press_ms
                if 0 < hold < 5000:
                    state.hold_durations.append(hold)

            state.last_release_ms = now

        if event.button in (MouseButton.LEFT, MouseButton.RIGHT):
            self._action_timestamps.append(now)

    def clear_held_keys(self) -> None:
        """Clear all held key states (call on focus loss)."""
        for state in self._key_states.values():
            state.is_held = False
            state.last_keydown_ms = None

    def compute_frame(self, now_ms: float) -> tuple[TelemetryFrame, list[EventMarker]]:
        """
        Compute a complete telemetry frame and any new event markers.

        Must be called at regular intervals (e.g., 10 Hz).
        """
        if self._session_start_ms is None:
            self.start_session(now_ms)

        elapsed = (now_ms - self._session_start_ms) / 1000.0

        # Compute sub-indices
        tremor = self._compute_tremor(now_ms)
        click_panic = self._compute_click_panic()
        tilt = self._compute_tilt()
        apm = self._compute_apm(now_ms)

        # Composite stress integrator
        stress = self._integrate_stress(tremor, click_panic, tilt, now_ms)

        # Check for event threshold crossings
        events = self._check_events(stress, tremor, tilt, now_ms)

        frame = TelemetryFrame(
            elapsed_sec=elapsed,
            stress=clamp(stress, 0.0, 100.0),
            tremor=clamp(tremor, 0.0, 100.0),
            click_panic=clamp(click_panic, 0.0, 100.0),
            tilt=clamp(tilt, 0.0, 100.0),
            apm=apm,
        )

        return frame, events

    def get_baselines(self) -> dict:
        """Return current adaptive baselines for debugging/export."""
        return {
            "dwell": {
                "count": self._dwell_baseline.count,
                "mean": self._dwell_baseline.mean,
                "std": self._dwell_baseline.std_dev,
            },
            "flight": {
                "count": self._flight_baseline.count,
                "mean": self._flight_baseline.mean,
                "std": self._flight_baseline.std_dev,
            },
        }

    # ------------------------------------------------------------------
    # Internal computation
    # ------------------------------------------------------------------

    def _compute_tremor(self, now_ms: float) -> float:
        """Compute aim micro-tremor index [0, 100]."""
        # Prune old vectors outside window
        cutoff = now_ms - self.cfg.tremor_window_ms
        while self._mouse_vectors and self._mouse_vectors[0][0] < cutoff:
            self._mouse_vectors.popleft()

        if len(self._mouse_vectors) < 3:
            return 0.0

        vectors = [(dx, dy) for _, dx, dy in self._mouse_vectors]

        # 1. Directional reversal rate (dot product sign flips)
        reversals = 0
        for i in range(1, len(vectors)):
            dot = vectors[i - 1][0] * vectors[i][0] + vectors[i - 1][1] * vectors[i][1]
            if dot < 0:
                reversals += 1

        reversal_rate = reversals / max(1, len(vectors) - 1)

        # 2. Velocity jerk variance
        velocities = [math.hypot(dx, dy) for dx, dy in vectors]
        if len(velocities) >= 2:
            jerks = [velocities[i] - velocities[i - 1] for i in range(1, len(velocities))]
            jerk_variance = (
                sum(j * j for j in jerks) / len(jerks)
                if jerks
                else 0.0
            )
        else:
            jerk_variance = 0.0

        # 3. Post-flick oscillation (already tracked incrementally)
        oscillation = self._post_flick_oscillation

        # Combine into tremor score
        # Reversal rate: 0-1, map to 0-60
        # Jerk variance: scale empirically, cap at 30
        # Oscillation: 0-1, map to 0-20
        tremor = (
            min(60.0, reversal_rate * 120.0)
            + min(30.0, jerk_variance * 0.5)
            + min(20.0, oscillation * 20.0)
        )

        return clamp(tremor, 0.0, 100.0)

    def _track_flick_oscillation(self, displacement: float, now_ms: float) -> None:
        """Track post-flick micro-oscillation after high-velocity flicks."""
        if displacement > self.cfg.flick_threshold_px:
            # Reset oscillation tracker on new flick
            self._post_flick_oscillation = 1.0
        elif self._post_flick_oscillation > 0:
            # Decay oscillation over ~500ms
            self._post_flick_oscillation *= 0.95

    def _compute_click_panic(self) -> float:
        """Compute panic click-burst & spray jitter index [0, 100]."""
        left = self._click_states[MouseButton.LEFT]
        right = self._click_states[MouseButton.RIGHT]

        if not left.hold_durations and not right.hold_durations:
            return 0.0

        # Hold duration variance (coefficient of variation)
        all_holds = list(left.hold_durations) + list(right.hold_durations)
        if len(all_holds) < 3:
            return 0.0

        hold_mean = sum(all_holds) / len(all_holds)
        hold_var = sum((h - hold_mean) ** 2 for h in all_holds) / len(all_holds)
        hold_cv = math.sqrt(hold_var) / hold_mean if hold_mean > 0 else 0.0

        # Inter-click interval variance
        all_ici = list(left.inter_click_intervals) + list(right.inter_click_intervals)
        ici_cv = 0.0
        if len(all_ici) >= 3:
            ici_mean = sum(all_ici) / len(all_ici)
            ici_var = sum((i - ici_mean) ** 2 for i in all_ici) / len(all_ici)
            ici_cv = math.sqrt(ici_var) / ici_mean if ici_mean > 0 else 0.0

        # Burst detection: rapid clicks with high variance = panic
        # Controlled tapping: low variance, regular intervals
        panic = min(100.0, (hold_cv * 80.0) + (ici_cv * 60.0))

        return clamp(panic, 0.0, 100.0)

    def _compute_tilt(self) -> float:
        """Compute WASD movement cadence & tilt drift index [0, 100]."""
        if self._dwell_baseline.count < self.cfg.welford_min_samples:
            return 0.0

        # Aggregate z-scores across all movement keys
        total_z = 0.0
        key_count = 0

        for key in (KeyCode.W, KeyCode.A, KeyCode.S, KeyCode.D):
            state = self._key_states[key]
            if not state.dwell_times:
                continue

            # Current session average dwell
            recent_dwells = list(state.dwell_times)[-32:]  # Last 32 presses
            if not recent_dwells:
                continue

            avg_dwell = sum(recent_dwells) / len(recent_dwells)
            z_dwell = abs(self._dwell_baseline.z_score(avg_dwell))

            # Flight time breakdown (hesitation)
            recent_flights = list(state.flight_times)[-32:]
            z_flight = 0.0
            if recent_flights:
                avg_flight = sum(recent_flights) / len(recent_flights)
                z_flight = abs(self._flight_baseline.z_score(avg_flight))

            # Tilt = dwell rhythm breakdown + counter-strafe hesitation
            total_z += z_dwell * 0.6 + z_flight * 0.4
            key_count += 1

        if key_count == 0:
            return 0.0

        avg_z = total_z / key_count

        # Map z-score to 0-100: z=1 -> ~20, z=2 -> ~50, z=3+ -> ~80+
        tilt = min(100.0, avg_z * 25.0)

        return clamp(tilt, 0.0, 100.0)

    def _integrate_stress(
        self, tremor: float, click_panic: float, tilt: float, now_ms: float
    ) -> float:
        """Asymmetric stress integrator: fast rise, slow decay."""
        # Acute stress from current frame
        acute = max(tremor, click_panic, tilt)

        if self._last_stress_update_ms is None:
            self._stress = acute
            self._last_stress_update_ms = now_ms
            return self._stress

        dt = (now_ms - self._last_stress_update_ms) / 1000.0
        self._last_stress_update_ms = now_ms

        if acute > self._stress:
            # Fast rise during spikes
            self._stress += (acute - self._stress) * self.cfg.stress_rise_alpha
        else:
            # Slow exponential decay during calm
            decay_factor = math.exp(-self.cfg.stress_decay_alpha * dt * 10.0)
            self._stress = self._stress * decay_factor + acute * (1.0 - decay_factor)

        return self._stress

    def _check_events(
        self, stress: float, tremor: float, tilt: float, now_ms: float
    ) -> list[EventMarker]:
        """Check thresholds and emit event markers with cooldown."""
        events = []

        def can_emit(etype: EventType) -> bool:
            last = self._last_event_ms.get(etype, 0.0)
            return (now_ms - last) >= self.cfg.event_cooldown_ms

        def emit(etype: EventType, severity: float, label: str, meta: dict | None = None):
            if can_emit(etype):
                self._last_event_ms[etype] = now_ms
                events.append(
                    EventMarker(
                        timestamp_ms=now_ms,
                        event_type=etype,
                        severity=clamp(severity, 0.0, 100.0),
                        label=label,
                        metadata=meta or {},
                    )
                )

        if stress >= self.cfg.panic_spike_threshold:
            emit(EventType.PANIC_SPIKE, stress, "Panic Spike", {"stress": stress})

        if tremor >= self.cfg.tremor_surge_threshold:
            emit(
                EventType.AIM_TREMOR_SURGE,
                tremor,
                "Aim Tremor Surge",
                {"tremor": tremor},
            )

        if tilt >= self.cfg.tilt_warning_threshold:
            emit(EventType.TILT_WARNING, tilt, "Tilt Warning", {"tilt": tilt})

        # Composure streak: stress stays low for extended period
        if stress <= self.cfg.composure_streak_threshold:
            # Track via metadata - simplified for now
            pass

        return events

    def _compute_apm(self, now_ms: float) -> int:
        """Compute actions per minute from recent input events."""
        cutoff = now_ms - 60000  # Last 60 seconds
        count = sum(1 for t in self._action_timestamps if t >= cutoff)
        return count

    def add_gsi_event(
        self, now_ms: float, event_type: str, data: dict
    ) -> EventMarker:
        """Add a CS2 GSI-correlated event marker."""
        return EventMarker(
            timestamp_ms=now_ms,
            event_type=EventType.GSI_EVENT,
            severity=data.get("severity", 50.0),
            label=f"CS2: {event_type}",
            metadata=data,
        )


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp value to [lo, hi]."""
    return max(lo, min(hi, value))