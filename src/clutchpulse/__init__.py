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
from .cs2_gsi import (
    GSIEventCorrelator,
    GSIState,
    GSIWebhookHandler,
    generate_cs2_gsi_cfg,
    parse_gsi_payload,
    save_cs2_gsi_cfg,
)
from .os_hooks import (
    AutoSessionManager,
    InputObserver,
    MockWindowProvider,
    SessionState,
    WindowsForegroundProvider,
    create_input_observer,
    create_window_provider,
)
from .server import create_server, run_server
from .storage import SessionDetail, SessionSummary, Storage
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
    # OS Hooks
    "AutoSessionManager",
    "InputObserver",
    "MockWindowProvider",
    "SessionState",
    "WindowsForegroundProvider",
    "create_input_observer",
    "create_window_provider",
    # CS2 GSI
    "GSIEventCorrelator",
    "GSIState",
    "GSIWebhookHandler",
    "generate_cs2_gsi_cfg",
    "parse_gsi_payload",
    "save_cs2_gsi_cfg",
    # Server
    "create_server",
    "run_server",
]