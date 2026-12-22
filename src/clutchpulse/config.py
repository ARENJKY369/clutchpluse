"""ClutchPulse configuration - Single source of truth for all settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final


@dataclass(frozen=True, slots=True)
class GameProfile:
    """Immutable game detection profile."""

    name: str
    process_names: tuple[str, ...]
    window_titles: tuple[str, ...]
    gsi_supported: bool = False


DEFAULT_GAME_PROFILES: Final[tuple[GameProfile, ...]] = (
    GameProfile(
        name="VALORANT",
        process_names=("VALORANT-Win64-Shipping.exe",),
        window_titles=("VALORANT",),
    ),
    GameProfile(
        name="Counter-Strike 2",
        process_names=("cs2.exe",),
        window_titles=("Counter-Strike 2",),
        gsi_supported=True,
    ),
    GameProfile(
        name="PUBG: BATTLEGROUNDS",
        process_names=("TslGame.exe",),
        window_titles=("PUBG",),
    ),
    GameProfile(
        name="Fortnite",
        process_names=("FortniteClient-Win64-Shipping.exe",),
        window_titles=("Fortnite",),
    ),
    GameProfile(
        name="Apex Legends",
        process_names=("r5apex.exe",),
        window_titles=("Apex Legends",),
    ),
)


@dataclass(frozen=True, slots=True)
class TelemetryConfig:
    """Telemetry sampling and processing parameters."""

    live_frame_rate_hz: int = 10
    persist_frame_rate_hz: int = 1
    max_events_queue: int = 4096
    tremor_window_ms: int = 1500
    tremor_min_displacement_px: float = 1.0
    tremor_max_displacement_px: float = 24.0
    flick_threshold_px: float = 75.0
    extreme_jump_px: float = 1500.0
    auto_session_grace_ms: float = 5000.0
    auto_session_idle_ms: float = 60000.0
    welford_min_samples: int = 10
    stress_rise_alpha: float = 0.35
    stress_decay_alpha: float = 0.02
    panic_spike_threshold: float = 70.0
    tremor_surge_threshold: float = 65.0
    tilt_warning_threshold: float = 60.0
    composure_streak_threshold: float = 20.0
    event_cooldown_ms: float = 2000.0


@dataclass(frozen=True, slots=True)
class ServerConfig:
    """HTTP/WebSocket server configuration."""

    default_host: str = "127.0.0.1"
    lan_host: str = "0.0.0.0"
    default_port: int = 8765
    websocket_ping_interval: float = 20.0
    websocket_ping_timeout: float = 10.0
    max_websocket_clients: int = 16
    request_timeout_s: float = 5.0


@dataclass(frozen=True, slots=True)
class StorageConfig:
    """SQLite storage configuration."""

    db_dir_name: str = ".clutchpulse"
    db_file_name: str = "clutchpulse.db"
    wal_mode: bool = True
    synchronous: str = "NORMAL"
    busy_timeout_ms: int = 5000


@dataclass(frozen=True, slots=True)
class DemoConfig:
    """Demo mode simulation parameters."""

    duration_sec: float = 120.0
    base_apm: int = 180
    apm_variance: float = 0.3
    clutch_events: int = 4
    stress_spike_probability: float = 0.15


TELEMETRY: Final[TelemetryConfig] = TelemetryConfig()
SERVER: Final[ServerConfig] = ServerConfig()
STORAGE: Final[StorageConfig] = StorageConfig()
DEMO: Final[DemoConfig] = DemoConfig()

GAME_PROFILES: Final[dict[str, GameProfile]] = {
    profile.name: profile for profile in DEFAULT_GAME_PROFILES
}


def get_game_profile(name: str) -> GameProfile | None:
    """Look up a game profile by name (case-insensitive)."""
    name_lower = name.lower()
    for key, profile in GAME_PROFILES.items():
        if key.lower() == name_lower:
            return profile
    return None


def match_game_profile(
    process_name: str | None, window_title: str | None
) -> GameProfile | None:
    """Match a game profile by process name or window title."""
    if not process_name and not window_title:
        return None

    process_lower = process_name.lower() if process_name else ""
    title_lower = window_title.lower() if window_title else ""

    for profile in GAME_PROFILES.values():
        for pname in profile.process_names:
            if pname.lower() in process_lower:
                return profile
        for wtitle in profile.window_titles:
            if wtitle.lower() in title_lower:
                return profile
    return None