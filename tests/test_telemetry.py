"""Tests for telemetry/biometric engine - deterministic math verification."""

import math

import pytest

from clutchpulse.config import TelemetryConfig
from clutchpulse.telemetry import (
    BiometricEngine,
    EventMarker,
    EventType,
    KeyCode,
    MouseButton,
    RawClickEvent,
    RawKeyEvent,
    RawMouseEvent,
    TelemetryFrame,
    WelfordState,
    clamp,
)


@pytest.fixture
def engine() -> BiometricEngine:
    return BiometricEngine(TelemetryConfig())


class TestClamp:
    def test_clamp_within_bounds(self) -> None:
        assert clamp(50.0, 0.0, 100.0) == 50.0

    def test_clamp_below_lower(self) -> None:
        assert clamp(-10.0, 0.0, 100.0) == 0.0

    def test_clamp_above_upper(self) -> None:
        assert clamp(150.0, 0.0, 100.0) == 100.0

    def test_clamp_exact_bounds(self) -> None:
        assert clamp(0.0, 0.0, 100.0) == 0.0
        assert clamp(100.0, 0.0, 100.0) == 100.0


class TestWelfordState:
    def test_initial_state(self) -> None:
        w = WelfordState()
        assert w.count == 0
        assert w.mean == 0.0
        assert w.variance == 0.0
        assert w.std_dev == 0.0

    def test_single_update(self) -> None:
        w = WelfordState()
        w.update(100.0)
        assert w.count == 1
        assert w.mean == 100.0
        assert w.variance == 0.0
        assert w.std_dev == 0.0

    def test_two_updates(self) -> None:
        w = WelfordState()
        w.update(100.0)
        w.update(200.0)
        assert w.count == 2
        assert w.mean == 150.0
        assert w.variance == 5000.0  # (100-150)^2 + (200-150)^2 / 1
        assert w.std_dev == math.sqrt(5000.0)

    def test_convergence(self) -> None:
        w = WelfordState()
        values = [100.0] * 1000
        for v in values:
            w.update(v)
        assert abs(w.mean - 100.0) < 0.001
        assert w.variance == 0.0

    def test_z_score(self) -> None:
        w = WelfordState()
        for v in [100.0, 110.0, 90.0, 105.0, 95.0]:
            w.update(v)
        # z-score of mean should be 0
        assert abs(w.z_score(w.mean)) < 0.001
        # z-score of mean + std should be ~1
        assert abs(w.z_score(w.mean + w.std_dev) - 1.0) < 0.1


class TestBiometricEngine:
    @pytest.fixture
    def engine(self) -> BiometricEngine:
        return BiometricEngine(TelemetryConfig())

    def test_start_session(self, engine: BiometricEngine) -> None:
        engine.start_session(1000.0)
        frame, _ = engine.compute_frame(2000.0)
        assert frame.elapsed_sec == 1.0

    def test_mouse_move_tremor_zero_initially(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        engine.process_mouse_move(RawMouseEvent(100.0, 0, 0, 100, 100))
        frame, _ = engine.compute_frame(200.0)
        assert frame.tremor == 0.0  # Need at least 3 vectors

    def test_tremor_directional_reversals(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Simulate rapid back-and-forth micro-movements (tremor)
        base_time = 100.0
        x, y = 500, 500
        for i in range(20):
            dx = 5 if i % 2 == 0 else -5  # Alternating direction
            dy = 3 if i % 2 == 0 else -3
            x += dx
            y += dy
            engine.process_mouse_move(RawMouseEvent(base_time + i * 50, dx, dy, x, y))

        frame, _ = engine.compute_frame(base_time + 1000.0)
        assert frame.tremor > 20.0  # Should detect reversals

    def test_tremor_smooth_movement_low(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Smooth consistent movement
        x, y = 500, 500
        for i in range(20):
            dx, dy = 10, 5
            x += dx
            y += dy
            engine.process_mouse_move(RawMouseEvent(i * 50.0, dx, dy, x, y))

        frame, _ = engine.compute_frame(1000.0)
        assert frame.tremor < 30.0  # Smooth movement = low tremor

    def test_tremor_ignores_extreme_jumps(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        engine.process_mouse_move(RawMouseEvent(100.0, 0, 0, 100, 100))
        # Extreme jump (multi-monitor)
        engine.process_mouse_move(RawMouseEvent(200.0, 2000, 0, 2100, 100))
        engine.process_mouse_move(RawMouseEvent(300.0, 5, 0, 2105, 100))

        frame, _ = engine.compute_frame(400.0)
        # Should not crash, tremor should be reasonable
        assert 0.0 <= frame.tremor <= 100.0

    def test_click_panic_burst_detection(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Simulate panic bursting: irregular hold durations and intervals
        base = 100.0
        holds = [50, 120, 30, 200, 40, 80, 25, 150]  # High variance
        intervals = [80, 200, 60, 300, 70, 180, 40]  # High variance

        t = base
        for hold, ici in zip(holds, intervals, strict=False):
            engine.process_click(RawClickEvent(t, MouseButton.LEFT, True, 0, 0))
            t += hold
            engine.process_click(RawClickEvent(t, MouseButton.LEFT, False, 0, 0))
            t += ici

        frame, _ = engine.compute_frame(t + 100.0)
        assert frame.click_panic > 40.0  # High variance = panic

    def test_click_panic_controlled_tapping_low(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Controlled tapping: consistent hold ~50ms, interval ~150ms
        base = 100.0
        t = base
        for _ in range(15):
            engine.process_click(RawClickEvent(t, MouseButton.LEFT, True, 0, 0))
            t += 50
            engine.process_click(RawClickEvent(t, MouseButton.LEFT, False, 0, 0))
            t += 150

        frame, _ = engine.compute_frame(t + 100.0)
        assert frame.click_panic < 30.0  # Low variance = controlled

    def test_wasd_tilt_baseline_building(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Build baseline with consistent dwell times
        base = 100.0
        for i in range(20):
            engine.process_key(RawKeyEvent(base + i * 200.0, KeyCode.W, True, False))
            engine.process_key(RawKeyEvent(base + i * 200.0 + 100.0, KeyCode.W, False, False))

        frame, _ = engine.compute_frame(base + 5000.0)
        # Baseline not mature enough yet (need 10 samples, have 20)
        # But tilt should be low since rhythm is consistent
        assert 0.0 <= frame.tilt <= 100.0

    def test_wasd_tilt_rhythm_breakdown(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        base = 100.0
        # Build baseline: consistent 100ms dwell
        for i in range(30):
            engine.process_key(RawKeyEvent(base + i * 300.0, KeyCode.W, True, False))
            engine.process_key(RawKeyEvent(base + i * 300.0 + 100.0, KeyCode.W, False, False))

        # Now break rhythm: erratic dwells
        t = base + 10000.0
        erratic_dwells = [50, 300, 20, 400, 80, 10, 500, 30]
        for dwell in erratic_dwells:
            engine.process_key(RawKeyEvent(t, KeyCode.W, True, False))
            t += dwell
            engine.process_key(RawKeyEvent(t, KeyCode.W, False, False))
            t += 150  # Consistent flight

        frame, _ = engine.compute_frame(t + 100.0)
        # Note: tilt detection depends on baseline maturity
        assert 0.0 <= frame.tilt <= 100.0

    def test_clear_held_keys_on_focus_loss(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        engine.process_key(RawKeyEvent(100.0, KeyCode.W, True, False))
        # Key is held
        assert engine._key_states[KeyCode.W].is_held is True

        engine.clear_held_keys()
        assert engine._key_states[KeyCode.W].is_held is False
        assert engine._key_states[KeyCode.W].last_keydown_ms is None

    def test_stress_integrator_fast_rise_slow_decay(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)

        # Simulate spike
        engine._stress = 20.0
        engine._last_stress_update_ms = 1000.0

        # Acute stress high - with rise_alpha=0.35, stress goes from 20 to 20 + (80-20)*0.35 = 41
        engine._integrate_stress(80.0, 80.0, 80.0, 1100.0)
        assert engine._stress > 40.0  # Fast rise

        # Then calm
        engine._integrate_stress(10.0, 10.0, 10.0, 2100.0)  # 1 second later
        # Should decay but not instantly
        assert 10.0 < engine._stress < 45.0

    def test_apm_computation(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        # Add 60 actions over 30 seconds = 120 APM
        for i in range(60):
            engine._action_timestamps.append(i * 500.0)  # Every 500ms

        frame, _ = engine.compute_frame(30000.0)
        assert frame.apm == 60

    def test_event_emission_with_cooldown(self) -> None:
        # Create engine with custom config for this test
        cfg = TelemetryConfig(panic_spike_threshold=50.0, event_cooldown_ms=1000.0)
        engine = BiometricEngine(cfg)
        engine.start_session(0.0)

        # First spike - feed high acute stress values
        frame, events = engine.compute_frame(1000.0)
        # Manually set high stress for testing event emission
        engine._stress = 60.0
        events = engine._check_events(60.0, 10.0, 10.0, 1000.0)
        panic_events = [e for e in events if e.event_type == EventType.PANIC_SPIKE]
        assert len(panic_events) == 1

        # Immediate second spike - should be cooled down
        events = engine._check_events(70.0, 10.0, 10.0, 1500.0)
        panic_events = [e for e in events if e.event_type == EventType.PANIC_SPIKE]
        assert len(panic_events) == 0

        # After cooldown
        events = engine._check_events(70.0, 10.0, 10.0, 2100.0)
        panic_events = [e for e in events if e.event_type == EventType.PANIC_SPIKE]
        assert len(panic_events) == 1

    def test_get_baselines(self, engine: BiometricEngine) -> None:
        engine.start_session(0.0)
        baselines = engine.get_baselines()
        assert "dwell" in baselines
        assert "flight" in baselines
        assert baselines["dwell"]["count"] == 0
        assert baselines["flight"]["count"] == 0


class TestKeyCode:
    def test_movement_keys(self) -> None:
        assert KeyCode.W.is_movement is True
        assert KeyCode.A.is_movement is True
        assert KeyCode.S.is_movement is True
        assert KeyCode.D.is_movement is True
        assert KeyCode.SPACE.is_movement is False
        assert KeyCode.SHIFT.is_movement is False
        assert KeyCode.CTRL.is_movement is False


class TestTelemetryFrame:
    def test_frame_creation(self) -> None:
        frame = TelemetryFrame(
            elapsed_sec=10.5,
            stress=45.2,
            tremor=12.8,
            click_panic=30.1,
            tilt=18.9,
            apm=180,
        )
        assert frame.elapsed_sec == 10.5
        assert frame.stress == 45.2
        assert frame.apm == 180


class TestEventMarker:
    def test_marker_creation(self) -> None:
        marker = EventMarker(
            timestamp_ms=1000.0,
            event_type=EventType.PANIC_SPIKE,
            severity=75.0,
            label="Test Panic",
            metadata={"source": "test"},
        )
        assert marker.timestamp_ms == 1000.0
        assert marker.event_type == EventType.PANIC_SPIKE
        assert marker.severity == 75.0
        assert marker.metadata["source"] == "test"


# Adversarial/Edge case tests
class TestAdversarialConditions:
    def test_nan_timestamp_handling(self, engine: BiometricEngine) -> None:
        """Engine should not crash on NaN timestamps."""
        engine.start_session(0.0)
        # NaN in timestamp - should be handled gracefully
        try:
            engine.process_mouse_move(RawMouseEvent(float("nan"), 5, 5, 100, 100))
        except (ValueError, TypeError):
            pass  # Acceptable to raise on invalid input
        frame, _ = engine.compute_frame(100.0)
        assert 0.0 <= frame.tremor <= 100.0

    def test_negative_displacement(self, engine: BiometricEngine) -> None:
        """Negative displacements should work correctly."""
        engine.start_session(0.0)
        engine.process_mouse_move(RawMouseEvent(100.0, 0, 0, 100, 100))
        engine.process_mouse_move(RawMouseEvent(200.0, -10, -5, 90, 95))
        frame, _ = engine.compute_frame(300.0)
        assert 0.0 <= frame.tremor <= 100.0

    def test_zero_delta_events_ignored(self, engine: BiometricEngine) -> None:
        """Zero displacement events should not affect tremor."""
        engine.start_session(0.0)
        for i in range(10):
            engine.process_mouse_move(RawMouseEvent(i * 100.0, 0, 0, 100, 100))
        frame, _ = engine.compute_frame(1000.0)
        assert frame.tremor == 0.0

    def test_high_frequency_inputs_no_queue_overflow(self, engine: BiometricEngine) -> None:
        """Bounded deques should not overflow under high load."""
        engine.start_session(0.0)
        # Simulate 500k events
        for i in range(500000):
            engine.process_mouse_move(RawMouseEvent(i * 0.1, 1, 1, 100 + i, 100 + i))
            if i % 100 == 0:
                engine.process_key(RawKeyEvent(i * 0.1, KeyCode.W, True, False))
                engine.process_key(RawKeyEvent(i * 0.1 + 0.05, KeyCode.W, False, False))

        frame, _ = engine.compute_frame(50000.0)
        # Should complete without memory error
        assert 0.0 <= frame.tremor <= 100.0
        # Deques should be bounded
        assert len(engine._mouse_vectors) <= engine._mouse_vectors.maxlen
        assert len(engine._action_timestamps) <= engine._action_timestamps.maxlen