#!/usr/bin/env python3
"""Bounded Binance connectivity smoke check for the exchange collector.

Proves that ``ListingCollector`` can reach a real exchange and parse a real
response. Deliberately minimal:

* public endpoints only -- no API key is read and no authenticated call is made
* two HTTP requests total (``fetchTime`` then ``fetchMarkets``), with CCXT's own
  rate limiter enabled
* a hard wall-clock timeout on the whole run
* only the first :data:`SAMPLE_SIZE` yielded events are inspected

It separates "our code is broken" from "the network flaked", because a CI job
must not go red because Binance had a bad minute:

======  ===========================================================
exit    meaning
======  ===========================================================
0       PASS -- reached Binance and parsed a real response
1       FAIL -- reached the network but our parsing or the response
        shape is wrong. A real defect; fail the build.
75      SKIP -- transient network or exchange-side problem (DNS,
        timeout, 429, 5xx, maintenance, geo-block). Not our bug;
        do not fail the build. 75 is EX_TEMPFAIL.
2       could not run at all (missing dependency, bad arguments)
======  ===========================================================

Usage:

    python3 scripts/smoke_binance.py [--timeout SECONDS] [--exchange NAME]
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime

REPO_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if os.path.isdir(REPO_SRC):
    sys.path.insert(0, os.path.abspath(REPO_SRC))

#: Number of yielded events to inspect. Keeps the check bounded and fast.
SAMPLE_SIZE = 25

#: Exit code meaning "transient, not our fault" (EX_TEMPFAIL).
EXIT_TRANSIENT = 75


class BrokenResponseError(Exception):
    """Raised when the response shape proves our code or expectations are wrong."""


def _transient_error_types() -> tuple[type[BaseException], ...]:
    """CCXT and stdlib exception types that mean 'the network flaked'."""
    import ccxt

    types: list[type[BaseException]] = [
        ccxt.NetworkError,  # covers RequestTimeout, DDoSProtection, ExchangeNotAvailable
        ccxt.RateLimitExceeded,
        asyncio.TimeoutError,
        TimeoutError,
        ConnectionError,
        OSError,  # includes socket.gaierror for DNS failures
    ]
    for optional in ("OnMaintenance", "ExchangeNotAvailable", "DDoSProtection"):
        candidate = getattr(ccxt, optional, None)
        if isinstance(candidate, type) and issubclass(candidate, BaseException):
            types.append(candidate)
    return tuple(types)


async def _check(exchange_id: str) -> None:
    """Reach the exchange and validate what ListingCollector produces from it."""
    import ccxt.async_support as ccxt

    from hermes.plugins.research_engine.collectors.listing_collector import (
        SUPPORTED_EXCHANGES,
        ListingCollector,
    )
    from hermes.plugins.research_engine.models import EventCategory

    if exchange_id not in SUPPORTED_EXCHANGES:
        raise BrokenResponseError(f"{exchange_id} is not in ListingCollector.supported_exchanges")

    # Request 1: server time. Cheapest possible proof of reachability.
    probe = getattr(ccxt, exchange_id)({"enableRateLimit": True})
    try:
        server_time_ms = await probe.fetch_time()
    finally:
        await probe.close()

    if not isinstance(server_time_ms, int) or server_time_ms <= 0:
        raise BrokenResponseError(
            f"fetch_time() returned {server_time_ms!r}, expected a positive int"
        )
    server_time = datetime.fromtimestamp(server_time_ms / 1000, tz=UTC)
    skew = abs((datetime.now(UTC) - server_time).total_seconds())
    print(f"  {exchange_id} server time: {server_time.isoformat()} (clock skew {skew:.1f}s)")
    if skew > 300:
        raise BrokenResponseError(
            f"clock skew against {exchange_id} is {skew:.0f}s, over the 300s ceiling"
        )

    # Request 2: the collector's own path, through fetch_markets().
    collector = ListingCollector()
    events = []
    async for event in collector.collect(
        exchange_id,
        datetime(2017, 1, 1, tzinfo=UTC),
        datetime.now(UTC),
    ):
        events.append(event)
        if len(events) >= SAMPLE_SIZE:
            break

    if not events:
        raise BrokenResponseError(
            f"ListingCollector yielded no events from {exchange_id}; "
            "fetch_markets() returned nothing usable"
        )
    print(f"  inspected {len(events)} of the events ListingCollector produced")

    provenance: dict[str, int] = {}
    for event in events:
        if event.event_type not in (EventCategory.LISTING, EventCategory.DELISTING):
            raise BrokenResponseError(f"unexpected event_type {event.event_type!r}")
        if not event.token_symbol:
            raise BrokenResponseError(f"event has an empty token_symbol: {event!r}")
        if event.source != f"ccxt:{exchange_id}":
            raise BrokenResponseError(
                f"event.source is {event.source!r}, expected 'ccxt:{exchange_id}'"
            )
        if event.event_date is None or event.event_date.tzinfo is None:
            raise BrokenResponseError(f"event_date {event.event_date!r} is missing or naive")
        raw = event.raw_data or {}
        if raw.get("exchange") != exchange_id:
            raise BrokenResponseError(f"raw_data.exchange is {raw.get('exchange')!r}")
        if not raw.get("symbol"):
            raise BrokenResponseError("raw_data.symbol is empty")
        source = raw.get("listing_date_source")
        if source not in ("exchange", "fallback_now"):
            raise BrokenResponseError(f"listing_date_source is {source!r}")
        provenance[source] = provenance.get(source, 0) + 1

    symbols = sorted({event.token_symbol for event in events})
    print(f"  sample tokens: {', '.join(symbols[:8])}{' ...' if len(symbols) > 8 else ''}")
    print(f"  listing_date_source breakdown: {provenance}")
    # Informational, not asserted: whether a real listing date is available is a
    # property of the exchange payload, not of our code. See TECH_DEBT.md TD-05.
    if provenance.get("exchange", 0) == 0:
        print(
            f"  NOTE: {exchange_id} supplied no listing dates in this sample; "
            "all dates are now() placeholders and are correctly flagged as such"
        )


def main(argv: list[str]) -> int:
    """Parse arguments, run the bounded check, classify the outcome."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exchange", default="binance", help="exchange id (default: binance)")
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="hard wall-clock timeout in seconds (default: 60)",
    )
    args = parser.parse_args(argv[1:])

    try:
        transient = _transient_error_types()
    except ImportError as exc:
        print(f"FAILED: cannot run the smoke check: {exc}", file=sys.stderr)
        return 2

    print(f"Binance connectivity smoke check: {args.exchange}, timeout {args.timeout}s")
    try:
        asyncio.run(asyncio.wait_for(_check(args.exchange), timeout=args.timeout))
    except BrokenResponseError as exc:
        print(f"\nFAIL: our code or expectations are wrong: {exc}", file=sys.stderr)
        return 1
    except transient as exc:
        print(
            f"\nSKIP: transient network or exchange problem, not a code defect: "
            f"{type(exc).__name__}: {str(exc)[:200]}",
            file=sys.stderr,
        )
        return EXIT_TRANSIENT
    except Exception as exc:  # noqa: BLE001 - anything else is a real defect
        print(
            f"\nFAIL: unexpected error in our code path: {type(exc).__name__}: "
            f"{str(exc)[:300]}",
            file=sys.stderr,
        )
        return 1

    print(f"\nPASS: reached {args.exchange} and parsed a real response")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
