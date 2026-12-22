"""ClutchPulse - Anti-cheat-safe esports biometric telemetry companion."""

from .config import (
    DEFAULT_GAME_PROFILES,
    GAME_PROFILES,
    DemoConfig,
    GameProfile,
    ServerConfig,
    StorageConfig,
    TelemetryConfig,
    get_game_profile,
    match_game_profile,
)
from .telemetry import (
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
)
from .storage import Storage, SessionDetail, SessionSummary

__version__ = "0.1.0"

__all__ = [
    # Config
    "DEFAULT_GAME_PROFILES",
    "GAME_PROFILES",
    "GameProfile",
    "TelemetryConfig",
    "ServerConfig",
    "StorageConfig",
    "DemoConfig",
    "get_game_profile",
    "match_game_profile",
    # Telemetry
    "BiometricEngine",
    "EventMarker",
    "EventType",
    "KeyCode",
    "MouseButton",
    "RawClickEvent",
    "RawKeyEvent",
    "RawMouseEvent",
    "TelemetryFrame",
    "WelfordState",
    # Storage
    "Storage",
    "SessionDetail",
    "SessionSummary",
]