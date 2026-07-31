"""CLI entry point for the Hermes platform.

Usage:
    python -m hermes run              # full platform: collectors -> PostgreSQL
    python -m hermes run-monitor      # exchange monitor only, no persistence

``run`` is the composition root (see :mod:`hermes.app`): it builds the shared
engine, session factory and message bus, wires the collectors to the event
persistence pipeline and manages ordered startup and shutdown. ``run-monitor``
is kept unchanged for backwards compatibility; it detects and logs, and writes
nothing.
"""

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path


def setup_logging(level: str = "INFO") -> None:
    """Configure logging for the application.

    Args:
        level: Log level string (DEBUG, INFO, WARNING, ERROR).
    """
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


async def run_monitor(
    interval: int = 300,
    exchanges: list[str] | None = None,
    log_level: str = "INFO",
) -> None:
    """Run the exchange monitor.

    Args:
        interval: Check interval in seconds.
        exchanges: List of exchange IDs to monitor (None = all).
        log_level: Logging level.
    """
    setup_logging(log_level)
    logger = logging.getLogger(__name__)

    from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

    plugin = ExchangeMonitorPlugin(
        interval_seconds=interval,
        exchange_ids=exchanges,
    )

    # Handle shutdown signals
    shutdown_event = asyncio.Event()

    def handle_signal() -> None:
        logger.info("Shutdown signal received")
        shutdown_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, handle_signal)
        except NotImplementedError:
            # Windows does not support add_signal_handler
            pass

    logger.info("Starting Hermes Exchange Monitor...")
    await plugin.initialize()
    await plugin.start()

    logger.info("Exchange Monitor running. Press Ctrl+C to stop.")

    # Wait for shutdown
    await shutdown_event.wait()

    logger.info("Shutting down...")
    await plugin.stop()
    logger.info("Exchange Monitor stopped.")


async def run_app(
    interval: int | None = None,
    exchanges: list[str] | None = None,
    state_path: str | None = None,
    bus: str = "memory",
    log_level: str = "INFO",
) -> None:
    """Run the full platform through the composition root.

    Args:
        interval: Detection cycle interval in seconds. None uses settings.
        exchanges: Exchange IDs to monitor. None means Binance only.
        state_path: Detector checkpoint file. Empty string disables checkpoints.
        bus: Message bus backend, ``memory`` or ``redis``.
        log_level: Logging level.
    """
    setup_logging(log_level)

    from hermes.app import AppConfig, HermesApplication

    resolved_state_path: Path | None
    if state_path is None:
        from hermes.plugins.exchange_monitor import DEFAULT_STATE_PATH

        resolved_state_path = DEFAULT_STATE_PATH
    elif state_path == "":
        resolved_state_path = None
    else:
        resolved_state_path = Path(state_path)

    config = AppConfig.from_settings(
        exchange_ids=tuple(exchanges) if exchanges else None,
        interval_seconds=interval,
        state_path=resolved_state_path,
        bus_backend=bus,
    )
    await HermesApplication(config).run()


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser.

    Returns:
        The configured ``ArgumentParser`` for ``python -m hermes``.
    """
    parser = argparse.ArgumentParser(
        prog="hermes",
        description="Hermes Crypto Intelligence Platform",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # run command - the composition root
    run_parser = subparsers.add_parser(
        "run",
        help="Start the full platform: collectors wired to the database",
    )
    run_parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Detection cycle interval in seconds (default: from settings)",
    )
    run_parser.add_argument(
        "--exchanges",
        nargs="+",
        default=None,
        help="Exchange IDs to monitor (default: binance only)",
    )
    run_parser.add_argument(
        "--state-path",
        default=None,
        help=(
            "Detector checkpoint file (default: var/hermes/exchange_monitor_state.json; "
            "pass an empty string to keep state in memory only)"
        ),
    )
    run_parser.add_argument(
        "--bus",
        default="memory",
        choices=["memory", "redis"],
        help="Message bus backend (default: memory)",
    )
    run_parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )

    # run-monitor command
    monitor_parser = subparsers.add_parser(
        "run-monitor",
        help="Start the exchange monitor",
    )
    monitor_parser.add_argument(
        "--interval",
        type=int,
        default=300,
        help="Check interval in seconds (default: 300)",
    )
    monitor_parser.add_argument(
        "--exchanges",
        nargs="+",
        default=None,
        help="Exchange IDs to monitor (default: all supported)",
    )
    monitor_parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )

    return parser


def main(argv: list[str] | None = None) -> None:
    """CLI entry point.

    Args:
        argv: Argument list. Defaults to ``sys.argv[1:]``.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "run":
        asyncio.run(
            run_app(
                interval=args.interval,
                exchanges=args.exchanges,
                state_path=args.state_path,
                bus=args.bus,
                log_level=args.log_level,
            )
        )
    elif args.command == "run-monitor":
        asyncio.run(
            run_monitor(
                interval=args.interval,
                exchanges=args.exchanges,
                log_level=args.log_level,
            )
        )
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
