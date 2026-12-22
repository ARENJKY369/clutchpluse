"""Tests for CLI module."""

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from clutchpulse.cli import (
    cmd_cs2_config,
    cmd_export,
    cmd_sessions,
    cmd_status,
    create_parser,
    main,
)
from clutchpulse.storage import Storage
from clutchpulse.cs2_gsi import generate_cs2_gsi_cfg


class TestCLIParser:
    def test_parser_creation(self) -> None:
        parser = create_parser()
        assert parser is not None

    def test_start_command_parsing(self) -> None:
        parser = create_parser()
        args = parser.parse_args(["start", "--port", "9999", "--lan", "--demo"])
        assert args.command == "start"
        assert args.port == 9999
        assert args.lan is True
        assert args.demo is True

    def test_export_command_parsing(self) -> None:
        parser = create_parser()
        args = parser.parse_args(["export", "42", "--format", "csv", "--output", "out.csv"])
        assert args.command == "export"
        assert args.session_id == 42
        assert args.format == "csv"
        assert args.output == "out.csv"

    def test_cs2_config_command_parsing(self) -> None:
        parser = create_parser()
        args = parser.parse_args(["cs2-config", "--port", "9000", "--output", "cfg.cfg"])
        assert args.command == "cs2-config"
        assert args.port == 9000
        assert args.output == "cfg.cfg"

    def test_sessions_command_parsing(self) -> None:
        parser = create_parser()
        args = parser.parse_args(["sessions", "--limit", "5"])
        assert args.command == "sessions"
        assert args.limit == 5


class TestCLICommands:
    @pytest.fixture
    def mock_storage_with_sessions(self) -> Storage:
        import tempfile
        from pathlib import Path
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            path = Path(f.name)
        s = Storage(path)
        # Add some test sessions
        for i in range(3):
            sid = s.create_session(f"Test Game {i}")
            s.end_session(sid, 30.0 + i * 10, 80.0, 15.0, 10.0, 70.0)
        yield s
        s.close()
        path.unlink(missing_ok=True)

    def test_cmd_sessions(self, mock_storage_with_sessions: Storage) -> None:
        import sys
        from io import StringIO

        # Capture stdout
        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            with patch("clutchpulse.cli.Storage", return_value=mock_storage_with_sessions):
                result = cmd_sessions(type("Args", (), {"limit": 10})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout

        assert result == 0
        assert "Test Game" in output

    def test_cmd_sessions_empty(self) -> None:
        import sys
        from io import StringIO

        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            with patch("clutchpulse.cli.Storage") as mock_storage_class:
                mock_storage = MagicMock()
                mock_storage.get_recent_sessions.return_value = []
                mock_storage_class.return_value = mock_storage
                result = cmd_sessions(type("Args", (), {"limit": 10})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout

        assert result == 0
        assert "No sessions found" in output

    def test_cmd_status(self) -> None:
        import sys
        from io import StringIO

        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            result = cmd_status(type("Args", (), {})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout

        assert result == 0
        assert "ClutchPulse status" in output

    def test_cmd_export_json(self) -> None:
        import sys
        from io import StringIO

        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            path = Path(f.name)
        s = Storage(path)
        sid = s.create_session("Export Test")
        s.end_session(sid, 45.0, 85.0, 20.0, 15.0, 75.0)
        s.close()

        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            with patch("clutchpulse.cli.Storage", return_value=Storage(path)):
                result = cmd_export(type("Args", (), {"session_id": sid, "format": "json", "output": None})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout
            path.unlink(missing_ok=True)

        assert result == 0
        data = json.loads(output)
        assert data["session"]["game_name"] == "Export Test"

    def test_cmd_export_csv(self) -> None:
        import sys
        from io import StringIO

        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            path = Path(f.name)
        s = Storage(path)
        sid = s.create_session("CSV Test")
        # Add some telemetry samples
        from clutchpulse.telemetry import TelemetryFrame
        s.insert_samples(sid, [TelemetryFrame(1.0, 40.0, 18.0, 12.0, 10.0, 180)])
        s.end_session(sid, 40.0, 80.0, 18.0, 12.0, 78.0)
        s.close()

        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            with patch("clutchpulse.cli.Storage", return_value=Storage(path)):
                result = cmd_export(type("Args", (), {"session_id": sid, "format": "csv", "output": None})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout
            path.unlink(missing_ok=True)

        assert result == 0
        lines = output.strip().split("\n")
        assert lines[0] == "elapsed_sec,stress,tremor,click_panic,tilt,apm"
        assert "1.000" in lines[1]

    def test_cmd_export_not_found(self) -> None:
        import sys
        from io import StringIO

        old_stderr = sys.stderr
        sys.stderr = StringIO()

        try:
            with patch("clutchpulse.cli.Storage") as mock_storage_class:
                mock_storage = MagicMock()
                mock_storage.get_session_detail.return_value = None
                mock_storage_class.return_value = mock_storage
                result = cmd_export(type("Args", (), {"session_id": 999, "format": "json", "output": None})())
            error_output = sys.stderr.getvalue()
        finally:
            sys.stderr = old_stderr

        assert result == 1
        assert "not found" in error_output

    def test_cmd_cs2_config_stdout(self) -> None:
        import sys
        from io import StringIO

        old_stdout = sys.stdout
        sys.stdout = StringIO()

        try:
            result = cmd_cs2_config(type("Args", (), {"port": 8765, "output": None})())
            output = sys.stdout.getvalue()
        finally:
            sys.stdout = old_stdout

        assert result == 0
        assert "GamestateIntegration" in output
        assert "8765" in output

    def test_cmd_cs2_config_file(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".cfg", delete=False) as f:
            path = Path(f.name)

        try:
            result = cmd_cs2_config(type("Args", (), {"port": 9999, "output": str(path)})())
            content = path.read_text()
        finally:
            path.unlink(missing_ok=True)

        assert result == 0
        assert "9999" in content


class TestMainEntryPoint:
    def test_main_start_command(self) -> None:
        with patch("clutchpulse.cli.cmd_start", new_callable=AsyncMock) as mock_start:
            mock_start.return_value = 0
            with patch("sys.argv", ["clutchpulse", "start", "--demo"]):
                result = main()
        assert result == 0

    def test_main_unknown_command(self) -> None:
        import sys
        from io import StringIO

        old_stderr = sys.stderr
        sys.stderr = StringIO()

        try:
            with patch("sys.argv", ["clutchpulse", "unknown"]):
                try:
                    result = main()
                except SystemExit as e:
                    result = e.code
            error_output = sys.stderr.getvalue()
        finally:
            sys.stderr = old_stderr

        # argparse exits with 2 for unknown command
        assert result == 2