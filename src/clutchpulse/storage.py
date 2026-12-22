"""ClutchPulse Storage - Thread-safe SQLite WAL persistence."""

from __future__ import annotations

import csv
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from .config import STORAGE, GameProfile
from .telemetry import EventMarker, EventType, TelemetryFrame


SCHEMA: Final[str] = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_sec REAL,
    avg_stress REAL,
    peak_stress REAL,
    avg_tremor REAL,
    avg_tilt REAL,
    composure_score REAL,
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS telemetry_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    elapsed_sec REAL NOT NULL,
    stress REAL NOT NULL,
    tremor REAL NOT NULL,
    click_panic REAL NOT NULL,
    tilt REAL NOT NULL,
    apm INTEGER NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_telemetry_session ON telemetry_samples(session_id);

CREATE TABLE IF NOT EXISTS event_markers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    elapsed_sec REAL NOT NULL,
    marker_type TEXT NOT NULL,
    severity REAL NOT NULL,
    label TEXT NOT NULL,
    metadata_json TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_session ON event_markers(session_id);

CREATE TABLE IF NOT EXISTS baselines (
    game_name TEXT PRIMARY KEY,
    sample_count INTEGER NOT NULL,
    mean_dwell REAL NOT NULL,
    m2_dwell REAL NOT NULL,
    mean_flight REAL NOT NULL,
    m2_flight REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    process_names TEXT NOT NULL,
    window_titles TEXT NOT NULL,
    gsi_supported INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


@dataclass(slots=True)
class SessionSummary:
    id: int
    game_name: str
    started_at: str
    ended_at: str | None
    duration_sec: float | None
    avg_stress: float | None
    peak_stress: float | None
    avg_tremor: float | None
    avg_tilt: float | None
    composure_score: float | None
    status: str


@dataclass(slots=True)
class SessionDetail:
    summary: SessionSummary
    samples: list[TelemetryFrame]
    events: list[EventMarker]


class Storage:
    """Thread-safe SQLite storage with WAL mode."""

    def __init__(self, db_path: Path | None = None) -> None:
        if db_path is None:
            home = Path.home()
            db_dir = home / STORAGE.db_dir_name
            db_dir.mkdir(parents=True, exist_ok=True)
            db_path = db_dir / STORAGE.db_file_name

        self._db_path = db_path
        self._local = threading.local()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """Get thread-local connection."""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(
                self._db_path,
                check_same_thread=False,
                timeout=STORAGE.busy_timeout_ms / 1000.0,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute(f"PRAGMA busy_timeout = {STORAGE.busy_timeout_ms}")
            self._local.conn = conn
        return self._local.conn

    @contextmanager
    def _transaction(self):
        """Context manager for transactions."""
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def _init_db(self) -> None:
        """Initialize database schema."""
        with self._transaction() as conn:
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------------
    # Session Management
    # ------------------------------------------------------------------

    def create_session(self, game_name: str) -> int:
        """Create a new session, return session ID."""
        now = datetime.utcnow().isoformat() + "Z"
        with self._transaction() as conn:
            cur = conn.execute(
                "INSERT INTO sessions (game_name, started_at, status) VALUES (?, ?, 'active')",
                (game_name, now),
            )
            return cur.lastrowid

    def end_session(
        self,
        session_id: int,
        avg_stress: float,
        peak_stress: float,
        avg_tremor: float,
        avg_tilt: float,
        composure_score: float,
    ) -> None:
        """Finalize a session with aggregate stats."""
        now = datetime.utcnow().isoformat() + "Z"
        with self._transaction() as conn:
            # Get start time to compute duration
            row = conn.execute(
                "SELECT started_at FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row:
                start = datetime.fromisoformat(row["started_at"].replace("Z", "+00:00"))
                end = datetime.fromisoformat(now.replace("Z", "+00:00"))
                duration = (end - start).total_seconds()
            else:
                duration = 0.0

            conn.execute(
                """
                UPDATE sessions SET
                    ended_at = ?,
                    duration_sec = ?,
                    avg_stress = ?,
                    peak_stress = ?,
                    avg_tremor = ?,
                    avg_tilt = ?,
                    composure_score = ?,
                    status = 'completed'
                WHERE id = ?
                """,
                (
                    now,
                    duration,
                    avg_stress,
                    peak_stress,
                    avg_tremor,
                    avg_tilt,
                    composure_score,
                    session_id,
                ),
            )

    def pause_session(self, session_id: int) -> None:
        """Mark session as paused (alt-tab)."""
        with self._transaction() as conn:
            conn.execute(
                "UPDATE sessions SET status = 'paused' WHERE id = ?", (session_id,)
            )

    def resume_session(self, session_id: int) -> None:
        """Mark session as active again."""
        with self._transaction() as conn:
            conn.execute(
                "UPDATE sessions SET status = 'active' WHERE id = ?", (session_id,)
            )

    def get_session(self, session_id: int) -> SessionSummary | None:
        """Get session summary by ID."""
        row = self._get_conn().execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_summary(row)

    def get_recent_sessions(self, limit: int = 10) -> list[SessionSummary]:
        """Get recent sessions ordered by start time descending."""
        rows = self._get_conn().execute(
            "SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self._row_to_summary(r) for r in rows]

    def _row_to_summary(self, row: sqlite3.Row) -> SessionSummary:
        return SessionSummary(
            id=row["id"],
            game_name=row["game_name"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            duration_sec=row["duration_sec"],
            avg_stress=row["avg_stress"],
            peak_stress=row["peak_stress"],
            avg_tremor=row["avg_tremor"],
            avg_tilt=row["avg_tilt"],
            composure_score=row["composure_score"],
            status=row["status"],
        )

    # ------------------------------------------------------------------
    # Telemetry Samples
    # ------------------------------------------------------------------

    def insert_samples(
        self, session_id: int, frames: list[TelemetryFrame]
    ) -> None:
        """Bulk insert telemetry frames."""
        if not frames:
            return
        with self._transaction() as conn:
            conn.executemany(
                """
                INSERT INTO telemetry_samples
                (session_id, elapsed_sec, stress, tremor, click_panic, tilt, apm)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        session_id,
                        f.elapsed_sec,
                        f.stress,
                        f.tremor,
                        f.click_panic,
                        f.tilt,
                        f.apm,
                    )
                    for f in frames
                ],
            )

    def get_samples(self, session_id: int) -> list[TelemetryFrame]:
        """Get all telemetry samples for a session."""
        rows = self._get_conn().execute(
            "SELECT * FROM telemetry_samples WHERE session_id = ? ORDER BY elapsed_sec",
            (session_id,),
        ).fetchall()
        return [
            TelemetryFrame(
                elapsed_sec=r["elapsed_sec"],
                stress=r["stress"],
                tremor=r["tremor"],
                click_panic=r["click_panic"],
                tilt=r["tilt"],
                apm=r["apm"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Event Markers
    # ------------------------------------------------------------------

    def insert_events(self, session_id: int, events: list[EventMarker]) -> None:
        """Bulk insert event markers."""
        if not events:
            return
        with self._transaction() as conn:
            conn.executemany(
                """
                INSERT INTO event_markers
                (session_id, elapsed_sec, marker_type, severity, label, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        session_id,
                        (e.timestamp_ms - self._get_session_start_ms(session_id)) / 1000.0,
                        e.event_type.value,
                        e.severity,
                        e.label,
                        json.dumps(e.metadata) if e.metadata else None,
                    )
                    for e in events
                ],
            )

    def get_events(self, session_id: int) -> list[EventMarker]:
        """Get all event markers for a session."""
        start_ms = self._get_session_start_ms(session_id)
        rows = self._get_conn().execute(
            "SELECT * FROM event_markers WHERE session_id = ? ORDER BY elapsed_sec",
            (session_id,),
        ).fetchall()
        return [
            EventMarker(
                timestamp_ms=start_ms + r["elapsed_sec"] * 1000.0,
                event_type=EventType(r["marker_type"]),
                severity=r["severity"],
                label=r["label"],
                metadata=json.loads(r["metadata_json"]) if r["metadata_json"] else {},
            )
            for r in rows
        ]

    def _get_session_start_ms(self, session_id: int) -> float:
        row = self._get_conn().execute(
            "SELECT started_at FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row:
            return datetime.fromisoformat(row["started_at"].replace("Z", "+00:00")).timestamp() * 1000
        return 0.0

    # ------------------------------------------------------------------
    # Baselines
    # ------------------------------------------------------------------

    def save_baseline(
        self,
        game_name: str,
        sample_count: int,
        mean_dwell: float,
        m2_dwell: float,
        mean_flight: float,
        m2_flight: float,
    ) -> None:
        """Save or update adaptive baseline for a game."""
        now = datetime.utcnow().isoformat() + "Z"
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO baselines (game_name, sample_count, mean_dwell, m2_dwell, mean_flight, m2_flight, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_name) DO UPDATE SET
                    sample_count = excluded.sample_count,
                    mean_dwell = excluded.mean_dwell,
                    m2_dwell = excluded.m2_dwell,
                    mean_flight = excluded.mean_flight,
                    m2_flight = excluded.m2_flight,
                    updated_at = excluded.updated_at
                """,
                (game_name, sample_count, mean_dwell, m2_dwell, mean_flight, m2_flight, now),
            )

    def load_baseline(self, game_name: str) -> dict | None:
        """Load adaptive baseline for a game."""
        row = self._get_conn().execute(
            "SELECT * FROM baselines WHERE game_name = ?", (game_name,)
        ).fetchone()
        if not row:
            return None
        return {
            "sample_count": row["sample_count"],
            "mean_dwell": row["mean_dwell"],
            "m2_dwell": row["m2_dwell"],
            "mean_flight": row["mean_flight"],
            "m2_flight": row["m2_flight"],
        }

    # ------------------------------------------------------------------
    # Custom Games
    # ------------------------------------------------------------------

    def add_custom_game(self, profile: GameProfile) -> int:
        """Add a custom game profile."""
        now = datetime.utcnow().isoformat() + "Z"
        with self._transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO custom_games (name, process_names, window_titles, gsi_supported, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    profile.name,
                    json.dumps(list(profile.process_names)),
                    json.dumps(list(profile.window_titles)),
                    1 if profile.gsi_supported else 0,
                    now,
                ),
            )
            return cur.lastrowid

    def get_custom_games(self) -> list[GameProfile]:
        """Get all custom game profiles."""
        rows = self._get_conn().execute("SELECT * FROM custom_games").fetchall()
        return [
            GameProfile(
                name=r["name"],
                process_names=tuple(json.loads(r["process_names"])),
                window_titles=tuple(json.loads(r["window_titles"])),
                gsi_supported=bool(r["gsi_supported"]),
            )
            for r in rows
        ]

    def delete_custom_game(self, name: str) -> bool:
        """Delete a custom game profile."""
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM custom_games WHERE name = ?", (name,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Trends & Exports
    # ------------------------------------------------------------------

    def get_trends(self, limit: int = 10) -> list[dict]:
        """Get aggregated trends for last N sessions."""
        rows = self._get_conn().execute(
            """
            SELECT
                game_name,
                COUNT(*) as session_count,
                AVG(avg_stress) as avg_stress,
                MAX(peak_stress) as max_peak_stress,
                AVG(avg_tremor) as avg_tremor,
                AVG(avg_tilt) as avg_tilt,
                AVG(composure_score) as avg_composure
            FROM sessions
            WHERE status = 'completed' AND avg_stress IS NOT NULL
            GROUP BY game_name
            ORDER BY MAX(started_at) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def export_session_json(self, session_id: int) -> str:
        """Export full session as JSON."""
        detail = self.get_session_detail(session_id)
        if not detail:
            return "{}"

        data = {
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
                    "elapsed_sec": (e.timestamp_ms - self._get_session_start_ms(session_id)) / 1000.0,
                    "type": e.event_type.value,
                    "severity": e.severity,
                    "label": e.label,
                    "metadata": e.metadata,
                }
                for e in detail.events
            ],
        }
        return json.dumps(data, indent=2)

    def export_session_csv(self, session_id: int) -> str:
        """Export telemetry samples as CSV."""
        samples = self.get_samples(session_id)
        if not samples:
            return ""

        lines = ["elapsed_sec,stress,tremor,click_panic,tilt,apm"]
        for f in samples:
            lines.append(
                f"{f.elapsed_sec:.3f},{f.stress:.2f},{f.tremor:.2f},{f.click_panic:.2f},{f.tilt:.2f},{f.apm}"
            )
        return "\n".join(lines)

    def get_session_detail(self, session_id: int) -> SessionDetail | None:
        """Get complete session with samples and events."""
        summary = self.get_session(session_id)
        if not summary:
            return None
        samples = self.get_samples(session_id)
        events = self.get_events(session_id)
        return SessionDetail(summary=summary, samples=samples, events=events)

    def close(self) -> None:
        """Close thread-local connection."""
        if hasattr(self._local, "conn") and self._local.conn:
            self._local.conn.close()
            self._local.conn = None

    def __enter__(self) -> Storage:
        return self

    def __exit__(self, *args) -> None:
        self.close()