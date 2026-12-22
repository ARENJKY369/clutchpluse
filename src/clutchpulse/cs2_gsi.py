"""ClutchPulse CS2 GSI - Official Valve Game State Integration parser."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from .telemetry import EventMarker, EventType


# ------------------------------------------------------------------
# GSI Data Structures
# ------------------------------------------------------------------


@dataclass(slots=True)
class GSIBomb:
    state: str  # "planted", "defused", "exploded", "carried"
    player: str | None = None
    site: str | None = None
    countdown: float | None = None


@dataclass(slots=True)
class GSIMap:
    name: str
    phase: str  # "live", "freezetime", "over", "warmup"
    round: int
    round_wins: dict[str, int] = field(default_factory=dict)
    num_matches_to_win_series: int = 0
    current_spectators: int = 0
    souvenirs_total: int = 0


@dataclass(slots=True)
class GSIPlayer:
    steamid: str
    name: str
    team: str  # "T", "CT"
    health: int
    armor: int
    helmet: bool
    flashed: float
    smoked: float
    burning: float
    money: int
    round_kills: int
    round_killhs: int
    match_kills: int
    match_assists: int
    match_deaths: int
    match_mvps: int
    score: int
    weapons: dict[str, dict] = field(default_factory=dict)
    position: str | None = None
    forward: str | None = None


@dataclass(slots=True)
class GSIState:
    map: GSIMap
    player: GSIPlayer
    bomb: GSIBomb | None = None
    previously: dict[str, Any] = field(default_factory=dict)
    auth: dict[str, str] = field(default_factory=dict)
    provider: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------
# GSI Payload Parser
# ------------------------------------------------------------------


def parse_gsi_payload(data: dict) -> GSIState:
    """Parse raw CS2 GSI JSON payload into structured state."""
    # Map
    map_data = data.get("map", {})
    gsi_map = GSIMap(
        name=map_data.get("name", "unknown"),
        phase=map_data.get("phase", "unknown"),
        round=map_data.get("round", 0),
        round_wins=map_data.get("round_wins", {}),
        num_matches_to_win_series=map_data.get("num_matches_to_win_series", 0),
        current_spectators=map_data.get("current_spectators", 0),
        souvenirs_total=map_data.get("souvenirs_total", 0),
    )

    # Player (local player)
    player_data = data.get("player", {})
    weapons = {}
    for slot, wdata in player_data.get("weapons", {}).items():
        weapons[slot] = {
            "name": wdata.get("name", "unknown"),
            "ammo_clip": wdata.get("ammo_clip", 0),
            "ammo_clip_max": wdata.get("ammo_clip_max", 0),
            "ammo_reserve": wdata.get("ammo_reserve", 0),
            "type": wdata.get("type", "unknown"),
            "state": wdata.get("state", "holstered"),
        }

    gsi_player = GSIPlayer(
        steamid=player_data.get("steamid", "0"),
        name=player_data.get("name", "unknown"),
        team=player_data.get("team", "unknown"),
        health=player_data.get("state", {}).get("health", 0),
        armor=player_data.get("state", {}).get("armor", 0),
        helmet=player_data.get("state", {}).get("helmet", False),
        flashed=player_data.get("state", {}).get("flashed", 0.0),
        smoked=player_data.get("state", {}).get("smoked", 0.0),
        burning=player_data.get("state", {}).get("burning", 0.0),
        money=player_data.get("state", {}).get("money", 0),
        round_kills=player_data.get("state", {}).get("round_kills", 0),
        round_killhs=player_data.get("state", {}).get("round_killhs", 0),
        match_kills=player_data.get("match_stats", {}).get("kills", 0),
        match_assists=player_data.get("match_stats", {}).get("assists", 0),
        match_deaths=player_data.get("match_stats", {}).get("deaths", 0),
        match_mvps=player_data.get("match_stats", {}).get("mvps", 0),
        score=player_data.get("match_stats", {}).get("score", 0),
        weapons=weapons,
    )

    # Bomb
    bomb_data = data.get("bomb")
    gsi_bomb = None
    if bomb_data:
        gsi_bomb = GSIBomb(
            state=bomb_data.get("state", "unknown"),
            player=bomb_data.get("player"),
            site=bomb_data.get("site"),
            countdown=bomb_data.get("countdown"),
        )

    return GSIState(
        map=gsi_map,
        player=gsi_player,
        bomb=gsi_bomb,
        previously=data.get("previously", {}),
        auth=data.get("auth", {}),
        provider=data.get("provider", {}),
    )


# ------------------------------------------------------------------
# GSI Event Correlation
# ------------------------------------------------------------------


class GSIEventCorrelator:
    """
    Correlates CS2 GSI events with biometric timeline.

    Emits GSI_EVENT markers for significant game moments.
    """

    def __init__(self) -> None:
        self._last_round = -1
        self._last_phase = ""
        self._last_bomb_state = ""
        self._last_health = 100
        self._round_start_ms: float | None = None
        self._clutch_situation: dict | None = None

    def process(self, now_ms: float, state: GSIState) -> list[EventMarker]:
        """Process GSI state and return any new event markers."""
        events = []

        # Round phase changes
        if state.map.phase != self._last_phase:
            events.append(self._make_event(
                now_ms, f"round_phase_{state.map.phase}",
                30.0, f"Round Phase: {state.map.phase}",
                {"phase": state.map.phase, "round": state.map.round}
            ))
            if state.map.phase == "live":
                self._round_start_ms = now_ms
            self._last_phase = state.map.phase

        # Round number changes
        if state.map.round != self._last_round:
            events.append(self._make_event(
                now_ms, "round_start",
                40.0, f"Round {state.map.round} Start",
                {"round": state.map.round, "phase": state.map.phase}
            ))
            self._last_round = state.map.round
            self._clutch_situation = None

        # Bomb events
        if state.bomb and state.bomb.state != self._last_bomb_state:
            severity = 50.0
            label = f"Bomb: {state.bomb.state}"
            if state.bomb.state == "planted":
                severity = 70.0
                label = f"Bomb Planted at {state.bomb.site or 'Unknown'}"
            elif state.bomb.state == "defused":
                severity = 60.0
                label = "Bomb Defused"
            elif state.bomb.state == "exploded":
                severity = 80.0
                label = "Bomb Exploded"

            events.append(self._make_event(
                now_ms, f"bomb_{state.bomb.state}",
                severity, label,
                {"bomb_state": state.bomb.state, "site": state.bomb.site, "player": state.bomb.player}
            ))
            self._last_bomb_state = state.bomb.state

        # Player health changes (damage taken)
        if state.player.health < self._last_health:
            dmg = self._last_health - state.player.health
            if dmg > 0:
                events.append(self._make_event(
                    now_ms, "damage_taken",
                    min(80.0, 30.0 + dmg * 0.5),
                    f"Damage Taken: {dmg}",
                    {"damage": dmg, "health": state.player.health, "armor": state.player.armor}
                ))
        self._last_health = state.player.health

        # Clutch detection (1vX situations)
        if state.map.phase == "live" and self._round_start_ms:
            alive_teammates = self._count_alive_teammates(state)
            alive_enemies = self._count_alive_enemies(state)

            if alive_teammates == 0 and alive_enemies >= 1:
                # We're in a 1vX clutch
                if self._clutch_situation is None or self._clutch_situation.get("enemies") != alive_enemies:
                    self._clutch_situation = {"enemies": alive_enemies, "start_ms": now_ms}
                    events.append(self._make_event(
                        now_ms, f"clutch_1v{alive_enemies}",
                        85.0, f"CLUTCH: 1v{alive_enemies}",
                        {"type": "clutch", "format": f"1v{alive_enemies}", "enemies": alive_enemies}
                    ))

        return events

    def _count_alive_teammates(self, state: GSIState) -> int:
        # In real implementation, this would come from "allplayers" in GSI payload
        # For now, simplified - we only have local player
        return 0 if state.player.health <= 0 else 1

    def _count_alive_enemies(self, state: GSIState) -> int:
        # Would need "allplayers" data - placeholder
        return 1

    def _make_event(
        self, now_ms: float, etype: str, severity: float, label: str, meta: dict
    ) -> EventMarker:
        return EventMarker(
            timestamp_ms=now_ms,
            event_type=EventType.GSI_EVENT,
            severity=severity,
            label=f"CS2: {label}",
            metadata={**meta, "gsi_type": etype},
        )


# ------------------------------------------------------------------
# GSI Config Generator
# ------------------------------------------------------------------

GSI_CFG_TEMPLATE: Final[str] = """// ClutchPulse CS2 Game State Integration Config
// Save as: gamestate_integration_clutchpulse.cfg
// Place in: <CS2_INSTALL>/game/csgo/cfg/
// Then add to autoexec.cfg: exec gamestate_integration_clutchpulse

"GamestateIntegration"
{{
    "uri"             "http://127.0.0.1:{port}"
    "timeout"         "5.0"
    "buffer"          "0.1"
    "throttle"        "0.1"
    "heartbeat"       "1.0"
    "data"
    {{
        "provider"        "1"
        "map"             "1"
        "round"           "1"
        "player"          "1"
        "bomb"            "1"
        "allplayers"      "1"
    }}
}}
"""


def generate_cs2_gsi_cfg(port: int = 8765) -> str:
    """Generate a CS2 GSI config file content for the given port."""
    return GSI_CFG_TEMPLATE.format(port=port)


def save_cs2_gsi_cfg(output_path: str, port: int = 8765) -> None:
    """Save CS2 GSI config to file."""
    with open(output_path, "w") as f:
        f.write(generate_cs2_gsi_cfg(port))


# ------------------------------------------------------------------
# GSI Webhook Handler
# ------------------------------------------------------------------


class GSIWebhookHandler:
    """
    Handles incoming CS2 GSI HTTP POST requests.

    Designed to be used with the HTTP server in server.py
    """

    def __init__(self, correlator: GSIEventCorrelator | None = None) -> None:
        self._correlator = correlator or GSIEventCorrelator()
        self._last_payload: dict | None = None
        self._last_received: float = 0.0

    def handle_request(self, body: bytes, headers: dict) -> tuple[int, dict]:
        """
        Process GSI webhook request.
        Returns (status_code, response_dict).
        """
        # Verify content type
        content_type = headers.get("content-type", "").lower()
        if "json" not in content_type:
            return 400, {"error": "Content-Type must be application/json"}

        # Parse JSON
        try:
            payload = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as e:
            return 400, {"error": f"Invalid JSON: {e}"}

        # Verify required fields
        if "provider" not in payload or "map" not in payload:
            return 400, {"error": "Invalid GSI payload: missing required fields"}

        # Store for inspection
        self._last_payload = payload
        self._last_received = datetime.now().timestamp()

        # Parse and correlate
        try:
            state = parse_gsi_payload(payload)
        except Exception as e:
            return 500, {"error": f"Failed to parse GSI payload: {e}"}

        return 200, {"status": "ok", "map": state.map.name, "round": state.map.round}

    def get_events(self, now_ms: float) -> list[EventMarker]:
        """Get correlated events from last payload."""
        if self._last_payload is None:
            return []

        try:
            state = parse_gsi_payload(self._last_payload)
            return self._correlator.process(now_ms, state)
        except Exception:
            return []

    @property
    def last_payload(self) -> dict | None:
        return self._last_payload

    @property
    def last_received(self) -> float:
        return self._last_received