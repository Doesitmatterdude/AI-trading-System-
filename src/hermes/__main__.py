"""CLI entry point for the Hermes platform.

Usage:
    python -m hermes run-monitor
"""

import argparse
import asyncio
import logging
import signal
import sys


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


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="hermes",
        description="Hermes Crypto Intelligence Platform",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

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

    args = parser.parse_args()

    if args.command == "run-monitor":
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
