#!/usr/bin/env python3
"""Verify RedisStreamsBus against a real Redis server.

The sandbox suite exercises ``InMemoryBus`` and a mocked ``RedisStreamsBus``, so
nothing has ever proven that the Redis Streams transport works against a real
server. This does, end to end:

1. Redis is reachable and answers PING
2. ``RedisStreamsBus.start()`` connects and ``health_check()`` returns True
3. ``publish()`` writes a real stream entry (verified with XLEN)
4. ``subscribe()`` creates the consumer group and a subscriber receives the
   payload byte-for-byte
5. two handlers on one channel both receive the message
6. ``stop()`` cancels consumers and closes the connection, after which
   ``health_check()`` returns False and ``publish()`` refuses

Usage:

    HERMES_REDIS_URL=redis://localhost:6379/0 python3 scripts/verify_redis.py

Exit codes: 0 verified, 1 a check failed, 2 could not run.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

REPO_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if os.path.isdir(REPO_SRC):
    sys.path.insert(0, os.path.abspath(REPO_SRC))

#: Hard ceiling on how long we wait for a message to arrive, in seconds.
DELIVERY_TIMEOUT = 15.0


def _redis_url() -> str:
    """Resolve the Redis URL from the environment or application settings.

    Only ``HERMES_REDIS_URL`` is read, by name. The environment is never
    enumerated or dumped.
    """
    url = os.environ.get("HERMES_REDIS_URL")
    if url:
        return url
    from hermes.core.config import get_settings

    return get_settings().redis_url


class Report:
    """Accumulates pass/fail lines so one run reports every problem at once."""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.checks = 0

    def check(self, ok: bool, description: str) -> bool:
        """Record the outcome of a single assertion."""
        self.checks += 1
        print(f"  {'ok  ' if ok else 'FAIL'}  {description}")
        if not ok:
            self.problems.append(description)
        return ok

    def dump(self) -> int:
        """Print the summary and return the process exit code."""
        print(f"\nchecks run: {self.checks}")
        if self.problems:
            print(f"FAILED: {len(self.problems)} Redis problem(s):", file=sys.stderr)
            for problem in self.problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        print("OK: RedisStreamsBus verified against a real Redis server")
        return 0


async def _amain() -> int:
    """Connect, verify, report."""
    report = Report()
    url = _redis_url()
    # Print only the host portion; never credentials.
    print(f"verifying Redis at {url.rsplit('@', 1)[-1]}")

    import redis.asyncio as aioredis

    from hermes.core.bus import RedisStreamsBus

    # 1. raw connectivity
    client = aioredis.from_url(url, decode_responses=True)
    try:
        report.check(bool(await client.ping()), "Redis answers PING")
        info = await client.info("server")
        print(f"  redis_version={info.get('redis_version')}")
    finally:
        await client.aclose()

    channel = f"hermes-verify-{uuid.uuid4().hex[:8]}"
    payload = {"event": "verify", "n": 42, "nested": {"ok": True}, "unicode": "ürsprung"}
    received: list[dict] = []
    second: list[dict] = []
    delivered = asyncio.Event()

    async def handler(message: dict) -> None:
        received.append(message)
        delivered.set()

    async def other_handler(message: dict) -> None:
        second.append(message)

    bus = RedisStreamsBus(url, consumer_group=f"verify-{uuid.uuid4().hex[:6]}")
    try:
        # 2. start and health check
        await bus.start()
        report.check(await bus.health_check(), "health_check() is True once started")

        # 4. subscribe, then publish, then wait for delivery
        await bus.subscribe(channel, handler)
        await bus.subscribe(channel, other_handler)
        # Give the consumer task a moment to create the group and block on XREADGROUP.
        await asyncio.sleep(1.0)
        await bus.publish(channel, payload)

        try:
            await asyncio.wait_for(delivered.wait(), timeout=DELIVERY_TIMEOUT)
        except TimeoutError:
            report.check(False, f"message delivered within {DELIVERY_TIMEOUT}s")
        else:
            report.check(True, f"message delivered within {DELIVERY_TIMEOUT}s")

        report.check(received == [payload], f"payload round-trips intact (got {received!r})")
        # The second handler runs in the same dispatch loop, so it is populated too.
        report.check(second == [payload], "both handlers on the channel received the message")

        # 3. the stream really exists in Redis
        client = aioredis.from_url(url, decode_responses=True)
        try:
            length = await client.xlen(channel)
            report.check(length == 1, f"XLEN {channel} == 1 (got {length})")
            groups = await client.xinfo_groups(channel)
            report.check(len(groups) >= 1, f"consumer group created (got {len(groups)})")
        finally:
            await client.aclose()
    finally:
        # 6. clean shutdown
        await bus.stop()

    report.check(not await bus.health_check(), "health_check() is False after stop()")
    try:
        await bus.publish(channel, payload)
    except RuntimeError:
        report.check(True, "publish() after stop() raises RuntimeError")
    else:
        report.check(False, "publish() after stop() raises RuntimeError")

    # Tidy up the test stream so repeated runs stay clean.
    client = aioredis.from_url(url, decode_responses=True)
    try:
        await client.delete(channel)
    finally:
        await client.aclose()

    return report.dump()


def main() -> int:
    """Entry point with loud failure on setup problems."""
    try:
        return asyncio.run(_amain())
    except Exception as exc:  # noqa: BLE001 - the script must fail loudly
        print(
            f"FAILED: Redis verification could not run: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
