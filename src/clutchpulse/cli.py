"""ClutchPulse CLI - Command line interface."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

from .config import GameProfile
from .server import run_server
from .storage import Storage


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clutchpulse",
        description="ClutchPulse - Anti-cheat-safe esports biometric telemetry companion",
    )
    parser.add_argument(
        "--version", action="version", version="ClutchPulse 0.1.0"
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # start command
    start_parser = subparsers.add_parser("start", help="Start the ClutchPulse server")
    start_parser.add_argument(
        "--port", type=int, default=8765, help="Server port (default: 8765)"
    )
    start_parser.add_argument(
        "--host", type=str, default="127.0.0.1", help="Server host (default: 127.0.0.1)"
    )
    start_parser.add_argument(
        "--lan", action="store_true", help="Bind to 0.0.0.0 for LAN/mobile access"
    )
    start_parser.add_argument(
        "--demo", action="store_true", help="Run in demo mode with simulated match"
    )

    # status command
    subparsers.add_parser("status", help="Show server status")

    # sessions command
    sessions_parser = subparsers.add_parser("sessions", help="List recent sessions")
    sessions_parser.add_argument(
        "--limit", type=int, default=10, help="Number of sessions to show (default: 10)"
    )

    # export command
    export_parser = subparsers.add_parser("export", help="Export session data")
    export_parser.add_argument("session_id", type=int, help="Session ID to export")
    export_parser.add_argument(
        "--format", choices=["json", "csv"], default="json", help="Export format (default: json)"
    )
    export_parser.add_argument(
        "--output", type=str, help="Output file path (default: stdout)"
    )

    # cs2-config command
    cs2_parser = subparsers.add_parser("cs2-config", help="Generate CS2 GSI config")
    cs2_parser.add_argument(
        "--output", type=str, help="Output file path (default: stdout)"
    )
    cs2_parser.add_argument(
        "--port", type=int, default=8765, help="Server port for GSI endpoint (default: 8765)"
    )

    return parser


async def cmd_start(args: argparse.Namespace) -> int:
    """Start the server."""
    host = "0.0.0.0" if args.lan else args.host
    try:
        await run_server(host, args.port, args.lan, args.demo)
        return 0
    except KeyboardInterrupt:
        print("\nShutting down...")
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_status(args: argparse.Namespace) -> int:
    """Show server status."""
    print("ClutchPulse status command - connect to running server via HTTP API")
    print("  GET http://127.0.0.1:8765/api/status")
    return 0


def cmd_sessions(args: argparse.Namespace) -> int:
    """List recent sessions."""
    storage = Storage()
    try:
        sessions = storage.get_recent_sessions(args.limit)
        if not sessions:
            print("No sessions found")
            return 0

        print(f"{'ID':>4}  {'Game':<20} {'Started':<20} {'Duration':>8} {'Avg Stress':>10} {'Peak':>6} {'Composure':>10} {'Status'}")
        print("-" * 100)
        for s in sessions:
            duration = f"{s.duration_sec:.0f}s" if s.duration_sec else "N/A"
            avg_stress = f"{s.avg_stress:.1f}" if s.avg_stress else "N/A"
            peak = f"{s.peak_stress:.1f}" if s.peak_stress else "N/A"
            composure = f"{s.composure_score:.1f}" if s.composure_score else "N/A"
            started = s.started_at.replace("T", " ").replace("Z", "") if s.started_at else "N/A"
            print(f"{s.id:>4}  {s.game_name:<20} {started:<20} {duration:>8} {avg_stress:>10} {peak:>6} {composure:>10} {s.status}")
        return 0
    finally:
        storage.close()


def cmd_export(args: argparse.Namespace) -> int:
    """Export session data."""
    storage = Storage()
    try:
        detail = storage.get_session_detail(args.session_id)
        if not detail:
            print(f"Session {args.session_id} not found", file=sys.stderr)
            return 1

        if args.format == "json":
            output = storage.export_session_json(args.session_id)
        else:
            output = storage.export_session_csv(args.session_id)

        if args.output:
            Path(args.output).write_text(output)
            print(f"Exported to {args.output}")
        else:
            print(output)
        return 0
    finally:
        storage.close()


def cmd_cs2_config(args: argparse.Namespace) -> int:
    """Generate CS2 GSI config."""
    from .cs2_gsi import generate_cs2_gsi_cfg

    cfg = generate_cs2_gsi_cfg(args.port)

    if args.output:
        Path(args.output).write_text(cfg)
        print(f"Config written to {args.output}")
    else:
        print(cfg)
    return 0


def main() -> int:
    parser = create_parser()
    args = parser.parse_args()

    if args.command == "start":
        return asyncio.run(cmd_start(args))
    elif args.command == "status":
        return cmd_status(args)
    elif args.command == "sessions":
        return cmd_sessions(args)
    elif args.command == "export":
        return cmd_export(args)
    elif args.command == "cs2-config":
        return cmd_cs2_config(args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())