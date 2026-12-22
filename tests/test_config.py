"""Tests for config module."""

import pytest

from clutchpulse.config import (
    DEFAULT_GAME_PROFILES,
    GAME_PROFILES,
    GameProfile,
    TelemetryConfig,
    get_game_profile,
    match_game_profile,
)


class TestGameProfiles:
    def test_default_profiles_exist(self) -> None:
        assert len(DEFAULT_GAME_PROFILES) == 5
        names = {p.name for p in DEFAULT_GAME_PROFILES}
        assert names == {
            "VALORANT",
            "Counter-Strike 2",
            "PUBG: BATTLEGROUNDS",
            "Fortnite",
            "Apex Legends",
        }

    def test_game_profiles_dict_populated(self) -> None:
        assert len(GAME_PROFILES) == 5
        assert all(isinstance(v, GameProfile) for v in GAME_PROFILES.values())

    def test_get_game_profile_case_insensitive(self) -> None:
        profile = get_game_profile("valorant")
        assert profile is not None
        assert profile.name == "VALORANT"

        profile = get_game_profile("COUNTER-STRIKE 2")
        assert profile is not None
        assert profile.name == "Counter-Strike 2"

    def test_get_game_profile_unknown_returns_none(self) -> None:
        assert get_game_profile("Unknown Game") is None

    def test_match_game_profile_by_process(self) -> None:
        profile = match_game_profile("VALORANT-Win64-Shipping.exe", None)
        assert profile is not None
        assert profile.name == "VALORANT"

        profile = match_game_profile("cs2.exe", None)
        assert profile is not None
        assert profile.name == "Counter-Strike 2"

    def test_match_game_profile_by_window_title(self) -> None:
        profile = match_game_profile(None, "VALORANT")
        assert profile is not None
        assert profile.name == "VALORANT"

        profile = match_game_profile(None, "Counter-Strike 2")
        assert profile is not None
        assert profile.name == "Counter-Strike 2"

    def test_match_game_profile_case_insensitive(self) -> None:
        profile = match_game_profile("valorant-win64-shipping.exe", None)
        assert profile is not None
        assert profile.name == "VALORANT"

        profile = match_game_profile(None, "valorant")
        assert profile is not None
        assert profile.name == "VALORANT"

    def test_match_game_profile_none_returns_none(self) -> None:
        assert match_game_profile(None, None) is None

    def test_match_game_profile_unknown_returns_none(self) -> None:
        assert match_game_profile("unknown.exe", "Unknown") is None

    def test_cs2_gsi_supported_flag(self) -> None:
        cs2 = get_game_profile("Counter-Strike 2")
        assert cs2 is not None
        assert cs2.gsi_supported is True

        valorant = get_game_profile("VALORANT")
        assert valorant is not None
        assert valorant.gsi_supported is False


class TestTelemetryConfig:
    def test_defaults(self) -> None:
        cfg = TelemetryConfig()
        assert cfg.live_frame_rate_hz == 10
        assert cfg.persist_frame_rate_hz == 1
        assert cfg.max_events_queue == 4096
        assert cfg.tremor_window_ms == 1500
        assert cfg.tremor_min_displacement_px == 1.0
        assert cfg.tremor_max_displacement_px == 24.0
        assert cfg.flick_threshold_px == 75.0
        assert cfg.extreme_jump_px == 1500.0
        assert cfg.auto_session_grace_ms == 5000.0
        assert cfg.auto_session_idle_ms == 60000.0
        assert cfg.welford_min_samples == 10
        assert cfg.stress_rise_alpha == 0.35
        assert cfg.stress_decay_alpha == 0.02
        assert cfg.panic_spike_threshold == 70.0
        assert cfg.tremor_surge_threshold == 65.0
        assert cfg.tilt_warning_threshold == 60.0
        assert cfg.composure_streak_threshold == 20.0
        assert cfg.event_cooldown_ms == 2000.0