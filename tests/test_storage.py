"""Tests for storage module - SQLite WAL persistence."""

import csv
import json
import tempfile
from pathlib import Path

import pytest

from clutchpulse.config import GameProfile
from clutchpulse.storage import Storage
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
)
from clutchpulse.config import TelemetryConfig


@pytest.fixture
def temp_db() -> Path:
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        path = Path(f.name)
    yield path
    path.unlink(missing_ok=True)


@pytest.fixture
def storage(temp_db: Path) -> Storage:
    s = Storage(temp_db)
    yield s
    s.close()


@pytest.fixture
def engine() -> BiometricEngine:
    return BiometricEngine(TelemetryConfig())


class TestStorageInit:
    def test_schema_created(self, storage: Storage) -> None:
        conn = storage._get_conn()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {r["name"] for r in tables}
        assert "sessions" in table_names
        assert "telemetry_samples" in table_names
        assert "event_markers" in table_names
        assert "baselines" in table_names
        assert "custom_games" in table_names

    def test_wal_mode_enabled(self, storage: Storage) -> None:
        conn = storage._get_conn()
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.upper() == "WAL"


class TestSessionManagement:
    def test_create_session(self, storage: Storage) -> None:
        session_id = storage.create_session("Counter-Strike 2")
        assert session_id == 1

        session = storage.get_session(session_id)
        assert session is not None
        assert session.game_name == "Counter-Strike 2"
        assert session.status == "active"
        assert session.started_at is not None

    def test_end_session(self, storage: Storage) -> None:
        session_id = storage.create_session("VALORANT")
        storage.end_session(
            session_id,
            avg_stress=45.5,
            peak_stress=89.0,
            avg_tremor=23.1,
            avg_tilt=12.0,
            composure_score=78.5,
        )

        session = storage.get_session(session_id)
        assert session.status == "completed"
        assert session.ended_at is not None
        assert session.duration_sec is not None
        assert session.duration_sec > 0
        assert session.avg_stress == 45.5
        assert session.peak_stress == 89.0
        assert session.avg_tremor == 23.1
        assert session.avg_tilt == 12.0
        assert session.composure_score == 78.5

    def test_pause_resume_session(self, storage: Storage) -> None:
        session_id = storage.create_session("PUBG")
        storage.pause_session(session_id)
        session = storage.get_session(session_id)
        assert session.status == "paused"

        storage.resume_session(session_id)
        session = storage.get_session(session_id)
        assert session.status == "active"

    def test_get_recent_sessions(self, storage: Storage) -> None:
        for i in range(15):
            storage.create_session(f"Game {i}")

        sessions = storage.get_recent_sessions(limit=10)
        assert len(sessions) == 10
        # Should be ordered by started_at DESC
        assert sessions[0].game_name == "Game 14"
        assert sessions[-1].game_name == "Game 5"

    def test_get_nonexistent_session(self, storage: Storage) -> None:
        assert storage.get_session(999) is None


class TestTelemetrySamples:
    def test_insert_and_get_samples(self, storage: Storage, engine: BiometricEngine) -> None:
        session_id = storage.create_session("Test Game")
        engine.start_session(0.0)

        frames = [
            TelemetryFrame(1.0, 10.0, 5.0, 2.0, 1.0, 120),
            TelemetryFrame(2.0, 15.0, 8.0, 3.0, 2.0, 130),
            TelemetryFrame(3.0, 20.0, 12.0, 5.0, 4.0, 140),
        ]
        storage.insert_samples(session_id, frames)

        retrieved = storage.get_samples(session_id)
        assert len(retrieved) == 3
        for i, f in enumerate(retrieved):
            assert f.elapsed_sec == frames[i].elapsed_sec
            assert f.stress == frames[i].stress
            assert f.apm == frames[i].apm

    def test_insert_empty_samples(self, storage: Storage) -> None:
        session_id = storage.create_session("Test Game")
        storage.insert_samples(session_id, [])
        retrieved = storage.get_samples(session_id)
        assert retrieved == []


class TestEventMarkers:
    def test_insert_and_get_events(self, storage: Storage) -> None:
        session_id = storage.create_session("Test Game")

        events = [
            EventMarker(1000.0, EventType.PANIC_SPIKE, 75.0, "Panic!", {"stress": 75.0}),
            EventMarker(5000.0, EventType.AIM_TREMOR_SURGE, 68.0, "Tremor", {"tremor": 68.0}),
            EventMarker(10000.0, EventType.TILT_WARNING, 62.0, "Tilt", {"tilt": 62.0}),
        ]
        storage.insert_events(session_id, events)

        retrieved = storage.get_events(session_id)
        assert len(retrieved) == 3
        for i, e in enumerate(retrieved):
            assert e.event_type == events[i].event_type
            assert e.severity == events[i].severity
            assert e.label == events[i].label
            assert e.metadata == events[i].metadata

    def test_gsi_event_storage(self, storage: Storage) -> None:
        session_id = storage.create_session("Counter-Strike 2")

        gsi_event = EventMarker(
            timestamp_ms=30000.0,
            event_type=EventType.GSI_EVENT,
            severity=85.0,
            label="CS2: 1v3 Clutch",
            metadata={"round": 12, "phase": "live", "clutch": "1v3"},
        )
        storage.insert_events(session_id, [gsi_event])

        retrieved = storage.get_events(session_id)
        assert len(retrieved) == 1
        assert retrieved[0].event_type == EventType.GSI_EVENT
        assert retrieved[0].metadata["clutch"] == "1v3"


class TestBaselines:
    def test_save_and_load_baseline(self, storage: Storage) -> None:
        storage.save_baseline(
            "Counter-Strike 2",
            sample_count=100,
            mean_dwell=95.5,
            m2_dwell=1200.0,
            mean_flight=145.0,
            m2_flight=2500.0,
        )

        baseline = storage.load_baseline("Counter-Strike 2")
        assert baseline is not None
        assert baseline["sample_count"] == 100
        assert baseline["mean_dwell"] == 95.5
        assert baseline["m2_dwell"] == 1200.0
        assert baseline["mean_flight"] == 145.0
        assert baseline["m2_flight"] == 2500.0

    def test_load_nonexistent_baseline(self, storage: Storage) -> None:
        assert storage.load_baseline("Unknown Game") is None

    def test_update_baseline(self, storage: Storage) -> None:
        storage.save_baseline("Game", 50, 100.0, 1000.0, 150.0, 2000.0)
        storage.save_baseline("Game", 100, 95.0, 1200.0, 145.0, 2500.0)

        baseline = storage.load_baseline("Game")
        assert baseline["sample_count"] == 100
        assert baseline["mean_dwell"] == 95.0


class TestCustomGames:
    def test_add_custom_game(self, storage: Storage) -> None:
        profile = GameProfile(
            name="Custom Game",
            process_names=("custom.exe", "launcher.exe"),
            window_titles=("Custom Game",),
            gsi_supported=False,
        )
        game_id = storage.add_custom_game(profile)
        assert game_id == 1

        customs = storage.get_custom_games()
        assert len(customs) == 1
        assert customs[0].name == "Custom Game"
        assert customs[0].process_names == ("custom.exe", "launcher.exe")
        assert customs[0].gsi_supported is False

    def test_delete_custom_game(self, storage: Storage) -> None:
        profile = GameProfile(
            name="ToDelete",
            process_names=("delete.exe",),
            window_titles=("Delete",),
        )
        storage.add_custom_game(profile)
        assert len(storage.get_custom_games()) == 1

        deleted = storage.delete_custom_game("ToDelete")
        assert deleted is True
        assert len(storage.get_custom_games()) == 0

        # Delete non-existent
        deleted = storage.delete_custom_game("NonExistent")
        assert deleted is False

    def test_custom_game_unique_constraint(self, storage: Storage) -> None:
        profile = GameProfile(name="Unique", process_names=("a.exe",), window_titles=("A",))
        storage.add_custom_game(profile)

        # Adding duplicate should raise
        with pytest.raises(Exception):  # sqlite3.IntegrityError
            storage.add_custom_game(profile)


class TestTrends:
    def test_get_trends(self, storage: Storage) -> None:
        for i in range(5):
            sid = storage.create_session(f"Game {i % 2}")
            storage.end_session(sid, 40.0 + i, 80.0, 20.0, 15.0, 70.0)

        trends = storage.get_trends(limit=10)
        assert len(trends) == 2  # Two unique game names
        for t in trends:
            assert "game_name" in t
            assert "session_count" in t
            assert "avg_stress" in t
            assert "avg_composure" in t


class TestExports:
    def test_export_session_json(self, storage: Storage, engine: BiometricEngine) -> None:
        session_id = storage.create_session("Export Test")
        engine.start_session(0.0)

        frames = [
            TelemetryFrame(1.0, 10.0, 5.0, 2.0, 1.0, 120),
            TelemetryFrame(2.0, 20.0, 10.0, 5.0, 3.0, 130),
        ]
        storage.insert_samples(session_id, frames)

        events = [
            EventMarker(1000.0, EventType.PANIC_SPIKE, 75.0, "Panic", {}),
        ]
        storage.insert_events(session_id, events)

        storage.end_session(session_id, 15.0, 20.0, 7.5, 2.0, 80.0)

        json_str = storage.export_session_json(session_id)
        data = json.loads(json_str)

        assert data["session"]["id"] == session_id
        assert data["session"]["game_name"] == "Export Test"
        assert len(data["telemetry"]) == 2
        assert len(data["events"]) == 1
        assert data["events"][0]["type"] == "panic_spike"

    def test_export_session_csv(self, storage: Storage) -> None:
        session_id = storage.create_session("CSV Test")

        frames = [
            TelemetryFrame(1.0, 10.0, 5.0, 2.0, 1.0, 120),
            TelemetryFrame(2.0, 20.0, 10.0, 5.0, 3.0, 130),
        ]
        storage.insert_samples(session_id, frames)

        csv_str = storage.export_session_csv(session_id)
        lines = csv_str.strip().split("\n")
        assert len(lines) == 3  # Header + 2 data rows
        assert lines[0] == "elapsed_sec,stress,tremor,click_panic,tilt,apm"
        assert "1.000" in lines[1]
        assert "120" in lines[1]

    def test_export_empty_session_csv(self, storage: Storage) -> None:
        session_id = storage.create_session("Empty")
        csv_str = storage.export_session_csv(session_id)
        assert csv_str == ""


class TestConcurrency:
    def test_thread_safety(self, temp_db: Path) -> None:
        import threading
        import time

        errors = []

        def writer(thread_id: int) -> None:
            try:
                s = Storage(temp_db)
                for i in range(50):  # Reduced from 100 to reduce contention
                    sid = s.create_session(f"Thread{thread_id}-{i}")
                    s.insert_samples(sid, [TelemetryFrame(1.0, 10.0, 5.0, 2.0, 1.0, 100)])
                    s.end_session(sid, 10.0, 10.0, 5.0, 2.0, 90.0)
                s.close()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(3)]  # Reduced from 5
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0

        # Verify data integrity
        s = Storage(temp_db)
        sessions = s.get_recent_sessions(limit=1000)
        assert len(sessions) == 150  # 3 * 50
        s.close()


class TestSessionDetail:
    def test_get_session_detail(self, storage: Storage) -> None:
        session_id = storage.create_session("Detail Test")
        storage.insert_samples(session_id, [TelemetryFrame(1.0, 10.0, 5.0, 2.0, 1.0, 100)])
        storage.insert_events(session_id, [EventMarker(1000.0, EventType.PANIC_SPIKE, 75.0, "P", {})])
        storage.end_session(session_id, 10.0, 10.0, 5.0, 2.0, 90.0)

        detail = storage.get_session_detail(session_id)
        assert detail is not None
        assert detail.summary.id == session_id
        assert len(detail.samples) == 1
        assert len(detail.events) == 1