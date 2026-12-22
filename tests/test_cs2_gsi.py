"""Tests for cs2_gsi module - GSI parser, correlator, config generator."""

import json
import tempfile
from pathlib import Path

import pytest

from clutchpulse.cs2_gsi import (
    GSIEventCorrelator,
    GSIState,
    GSIWebhookHandler,
    GSIBomb,
    GSIMap,
    GSIPlayer,
    generate_cs2_gsi_cfg,
    parse_gsi_payload,
    save_cs2_gsi_cfg,
)
from clutchpulse.telemetry import EventType


class TestParseGSIPayload:
    def test_parse_minimal_payload(self) -> None:
        payload = {
            "provider": {"name": "Counter-Strike 2", "version": 1},
            "map": {"name": "de_dust2", "phase": "live", "round": 5},
            "player": {
                "steamid": "76561198000000000",
                "name": "TestPlayer",
                "team": "CT",
                "state": {"health": 100, "armor": 100, "helmet": True, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 5000, "round_kills": 2, "round_killhs": 1},
                "match_stats": {"kills": 15, "assists": 5, "deaths": 8, "mvps": 2, "score": 120},
                "weapons": {}
            }
        }

        state = parse_gsi_payload(payload)

        assert isinstance(state, GSIState)
        assert state.map.name == "de_dust2"
        assert state.map.phase == "live"
        assert state.map.round == 5
        assert state.player.name == "TestPlayer"
        assert state.player.health == 100
        assert state.player.team == "CT"

    def test_parse_with_bomb(self) -> None:
        payload = {
            "provider": {"name": "Counter-Strike 2"},
            "map": {"name": "de_inferno", "phase": "live", "round": 10},
            "player": {
                "steamid": "76561198000000001",
                "name": "Player2",
                "team": "T",
                "state": {"health": 45, "armor": 50, "helmet": False, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 2000, "round_kills": 1, "round_killhs": 0},
                "match_stats": {"kills": 10, "assists": 3, "deaths": 12, "mvps": 1, "score": 80},
                "weapons": {}
            },
            "bomb": {"state": "planted", "player": "Player2", "site": "A", "countdown": 35.5}
        }

        state = parse_gsi_payload(payload)

        assert state.bomb is not None
        assert state.bomb.state == "planted"
        assert state.bomb.site == "A"
        assert state.bomb.player == "Player2"
        assert state.bomb.countdown == 35.5

    def test_parse_with_weapons(self) -> None:
        payload = {
            "provider": {"name": "Counter-Strike 2"},
            "map": {"name": "de_mirage", "phase": "freezetime", "round": 1},
            "player": {
                "steamid": "76561198000000002",
                "name": "Player3",
                "team": "CT",
                "state": {"health": 100, "armor": 100, "helmet": True, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 800, "round_kills": 0, "round_killhs": 0},
                "match_stats": {"kills": 0, "assists": 0, "deaths": 0, "mvps": 0, "score": 0},
                "weapons": {
                    "slot0": {"name": "weapon_ak47", "ammo_clip": 30, "ammo_clip_max": 30, "ammo_reserve": 90, "type": "Rifle", "state": "active"},
                    "slot1": {"name": "weapon_glock", "ammo_clip": 20, "ammo_clip_max": 20, "ammo_reserve": 120, "type": "Pistol", "state": "holstered"}
                }
            }
        }

        state = parse_gsi_payload(payload)

        assert len(state.player.weapons) == 2
        assert state.player.weapons["slot0"]["name"] == "weapon_ak47"
        assert state.player.weapons["slot0"]["ammo_clip"] == 30
        assert state.player.weapons["slot1"]["type"] == "Pistol"


class TestGSIEventCorrelator:
    @pytest.fixture
    def correlator(self) -> GSIEventCorrelator:
        return GSIEventCorrelator()

    def _make_state(self, map_name="de_dust2", phase="live", round_num=1, health=100, bomb_state=None) -> GSIState:
        return GSIState(
            map=GSIMap(name=map_name, phase=phase, round=round_num),
            player=GSIPlayer(
                steamid="76561198000000000",
                name="Test",
                team="CT",
                health=health,
                armor=100,
                helmet=True,
                flashed=0.0,
                smoked=0.0,
                burning=0.0,
                money=5000,
                round_kills=0,
                round_killhs=0,
                match_kills=0,
                match_assists=0,
                match_deaths=0,
                match_mvps=0,
                score=0,
            ),
            bomb=GSIBomb(state=bomb_state) if bomb_state else None,
        )

    def test_phase_change_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(phase="freezetime")
        events = correlator.process(now, state)

        # Both phase change and round start events are emitted
        assert len(events) == 2
        phase_events = [e for e in events if "Phase:" in e.label]
        round_events = [e for e in events if "Round 1 Start" in e.label]
        assert len(phase_events) == 1
        assert len(round_events) == 1
        assert "freezetime" in phase_events[0].label

    def test_round_start_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        # Create state with phase that won't trigger phase change (empty string or "live")
        state = self._make_state(round_num=1, phase="live")
        # Pre-set last_phase to "live" so no phase change event
        correlator._last_phase = "live"
        events = correlator.process(now, state)

        # Only round start event should be emitted
        assert len(events) == 1
        assert "Round 1 Start" in events[0].label

    def test_bomb_planted_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(bomb_state="planted")
        state.bomb.site = "A"
        events = correlator.process(now, state)

        bomb_events = [e for e in events if "Bomb" in e.label]
        assert len(bomb_events) == 1
        assert "Planted" in bomb_events[0].label
        assert bomb_events[0].metadata["site"] == "A"

    def test_bomb_defused_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(bomb_state="defused")
        events = correlator.process(now, state)

        bomb_events = [e for e in events if "Defused" in e.label]
        assert len(bomb_events) == 1
        assert bomb_events[0].severity == 60.0

    def test_bomb_exploded_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(bomb_state="exploded")
        events = correlator.process(now, state)

        bomb_events = [e for e in events if "Exploded" in e.label]
        assert len(bomb_events) == 1
        assert bomb_events[0].severity == 80.0

    def test_damage_taken_event(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(health=100)
        correlator.process(now, state)  # Initial

        now = 2000.0
        state = self._make_state(health=73)  # 27 damage
        events = correlator.process(now, state)

        dmg_events = [e for e in events if "Damage" in e.label]
        assert len(dmg_events) == 1
        assert dmg_events[0].metadata["damage"] == 27
        assert dmg_events[0].metadata["health"] == 73

    def test_no_duplicate_bomb_events(self, correlator: GSIEventCorrelator) -> None:
        now = 1000.0
        state = self._make_state(bomb_state="planted")
        state.bomb.site = "B"

        events1 = correlator.process(now, state)
        events2 = correlator.process(now + 100, state)

        bomb_events1 = [e for e in events1 if "Bomb" in e.label]
        bomb_events2 = [e for e in events2 if "Bomb" in e.label]

        assert len(bomb_events1) == 1
        assert len(bomb_events2) == 0  # No duplicate


class TestGenerateCS2GSIConfig:
    def test_generate_config(self) -> None:
        cfg = generate_cs2_gsi_cfg(8765)

        assert "8765" in cfg
        assert "GamestateIntegration" in cfg
        assert "uri" in cfg
        assert "http://127.0.0.1:8765" in cfg
        assert "map" in cfg
        assert "round" in cfg
        assert "player" in cfg
        assert "bomb" in cfg
        assert "allplayers" in cfg

    def test_save_config(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".cfg", delete=False) as f:
            path = Path(f.name)

        try:
            save_cs2_gsi_cfg(str(path), 9999)
            content = path.read_text()
            assert "9999" in content
            assert "http://127.0.0.1:9999" in content
        finally:
            path.unlink(missing_ok=True)


class TestGSIWebhookHandler:
    @pytest.fixture
    def handler(self) -> GSIWebhookHandler:
        return GSIWebhookHandler()

    def test_handle_valid_request(self, handler: GSIWebhookHandler) -> None:
        payload = {
            "provider": {"name": "Counter-Strike 2"},
            "map": {"name": "de_dust2", "phase": "live", "round": 3},
            "player": {
                "steamid": "76561198000000000",
                "name": "Test",
                "team": "CT",
                "state": {"health": 100, "armor": 100, "helmet": True, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 5000, "round_kills": 0, "round_killhs": 0},
                "match_stats": {"kills": 0, "assists": 0, "deaths": 0, "mvps": 0, "score": 0},
                "weapons": {}
            }
        }

        body = json.dumps(payload).encode("utf-8")
        headers = {"content-type": "application/json"}

        status, response = handler.handle_request(body, headers)

        assert status == 200
        assert response["status"] == "ok"
        assert response["map"] == "de_dust2"
        assert response["round"] == 3

    def test_handle_invalid_json(self, handler: GSIWebhookHandler) -> None:
        body = b"not valid json"
        headers = {"content-type": "application/json"}

        status, response = handler.handle_request(body, headers)

        assert status == 400
        assert "error" in response

    def test_handle_wrong_content_type(self, handler: GSIWebhookHandler) -> None:
        payload = {"provider": {}, "map": {}}
        body = json.dumps(payload).encode("utf-8")
        headers = {"content-type": "text/plain"}

        status, response = handler.handle_request(body, headers)

        assert status == 400
        assert "error" in response

    def test_handle_missing_fields(self, handler: GSIWebhookHandler) -> None:
        payload = {"provider": {}}
        body = json.dumps(payload).encode("utf-8")
        headers = {"content-type": "application/json"}

        status, response = handler.handle_request(body, headers)

        assert status == 400
        assert "error" in response

    def test_get_events_after_request(self, handler: GSIWebhookHandler) -> None:
        payload = {
            "provider": {"name": "Counter-Strike 2"},
            "map": {"name": "de_dust2", "phase": "live", "round": 1},
            "player": {
                "steamid": "76561198000000000",
                "name": "Test",
                "team": "CT",
                "state": {"health": 100, "armor": 100, "helmet": True, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 5000, "round_kills": 0, "round_killhs": 0},
                "match_stats": {"kills": 0, "assists": 0, "deaths": 0, "mvps": 0, "score": 0},
                "weapons": {}
            }
        }

        body = json.dumps(payload).encode("utf-8")
        headers = {"content-type": "application/json"}

        handler.handle_request(body, headers)
        events = handler.get_events(1000.0)

        assert len(events) >= 1
        assert all(e.event_type == EventType.GSI_EVENT for e in events)

    def test_last_payload_property(self, handler: GSIWebhookHandler) -> None:
        assert handler.last_payload is None

        payload = {"provider": {"name": "CS2"}, "map": {"name": "de_dust2", "phase": "live", "round": 1}, "player": {"steamid": "1", "name": "T", "team": "CT", "state": {"health": 100, "armor": 100, "helmet": True, "flashed": 0.0, "smoked": 0.0, "burning": 0.0, "money": 5000, "round_kills": 0, "round_killhs": 0}, "match_stats": {"kills": 0, "assists": 0, "deaths": 0, "mvps": 0, "score": 0}, "weapons": {}}}
        body = json.dumps(payload).encode("utf-8")
        headers = {"content-type": "application/json"}

        handler.handle_request(body, headers)
        assert handler.last_payload == payload
        assert handler.last_received > 0