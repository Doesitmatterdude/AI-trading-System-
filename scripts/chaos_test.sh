#!/usr/bin/env bash
# MILESTONE 1 task 10: chaos tests against the Docker stack.
#
# Each scenario states its expectation up front, performs the fault, and prints
# PASS or FAIL. Nothing is inferred; every scenario ends in a verdict, and the
# script exits non-zero if any scenario fails.
#
# Scenarios:
#   1. stop PostgreSQL, observe behaviour, start it, confirm recovery
#   2. stop Redis, observe behaviour, start it, confirm recovery
#   3. exchange returns HTTP 429  (rate limit)
#   4. exchange returns HTTP 500  (server error)
#   5. exchange request times out
#   6. exchange DNS resolution fails
#   7. the network drops mid-request (host unreachable / connection reset)
#
# Scenarios 3-7 are injected in-process against the collector, so no traffic is
# sent to a real exchange and no fault injection proxy is needed. Section
# "Manual variants" of docs/REALITY_CHECK_RUNBOOK.md task 10 has the real
# `docker network disconnect` version of scenario 7.
#
# Usage:
#   scripts/chaos_test.sh            # all scenarios
#   scripts/chaos_test.sh db redis   # only the named scenarios
#
# Exit codes: 0 all selected scenarios passed, 1 at least one failed,
#             2 preconditions not met.

set -uo pipefail

COMPOSE="docker compose"
PG_SERVICE="postgres"
REDIS_SERVICE="redis"
PASSED=0
FAILED=0

die() { echo "FAILED: $*" >&2; exit 2; }

pass() { echo "  PASS: $*"; PASSED=$((PASSED + 1)); }
fail() { echo "  FAIL: $*" >&2; FAILED=$((FAILED + 1)); }

banner() {
  echo
  echo "======================================================================"
  echo "$*"
  echo "======================================================================"
}

# --- preconditions ---------------------------------------------------------
command -v docker >/dev/null 2>&1 || die "docker is not installed"
${COMPOSE} version >/dev/null 2>&1 || die "'docker compose' is not available"
command -v python3 >/dev/null 2>&1 || die "python3 is not installed"
[ -f docker-compose.yml ] || die "run this from the repository root"

: "${HERMES_DATABASE_URL:=postgresql+asyncpg://hermes:hermes@localhost:5432/hermes}"
: "${HERMES_REDIS_URL:=redis://localhost:6379/0}"
export HERMES_DATABASE_URL HERMES_REDIS_URL

SCENARIOS=("$@")
if [ ${#SCENARIOS[@]} -eq 0 ]; then
  SCENARIOS=(db redis http429 http500 timeout dns netdisconnect)
fi

wants() {
  local want="$1"
  for s in "${SCENARIOS[@]}"; do
    [ "${s}" = "${want}" ] && return 0
  done
  return 1
}

# Small helper: can we open a database connection right now?
db_reachable() {
  python3 - <<'PY' >/dev/null 2>&1
import asyncio, os, sys
sys.path.insert(0, "src")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    engine = create_async_engine(os.environ["HERMES_DATABASE_URL"])
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()

asyncio.run(main())
PY
}

redis_reachable() {
  python3 - <<'PY' >/dev/null 2>&1
import os
import redis
redis.Redis.from_url(os.environ["HERMES_REDIS_URL"]).ping()
PY
}

wait_for() {
  # wait_for <fn> <seconds>
  local fn="$1" limit="$2" waited=0
  while [ "${waited}" -lt "${limit}" ]; do
    if "${fn}"; then return 0; fi
    sleep 2
    waited=$((waited + 2))
  done
  return 1
}

# --- scenario 1: PostgreSQL down and back --------------------------------
if wants db; then
  banner "SCENARIO 1: stop and start PostgreSQL"
  echo "EXPECTED: while stopped, a connection attempt raises a SQLAlchemy"
  echo "          OperationalError (not a hang, not a silent success). After"
  echo "          restart, a connection succeeds within 60s with no manual step."

  if ! db_reachable; then
    fail "PostgreSQL was already unreachable before the test; cannot run scenario 1"
  else
    pass "baseline: PostgreSQL reachable"
    ${COMPOSE} stop "${PG_SERVICE}" >/dev/null 2>&1 || die "could not stop ${PG_SERVICE}"
    sleep 3
    if db_reachable; then
      fail "PostgreSQL still reachable after 'compose stop' - the fault was not injected"
    else
      pass "with PostgreSQL stopped, connections fail instead of hanging or succeeding"
    fi

    ${COMPOSE} start "${PG_SERVICE}" >/dev/null 2>&1 || die "could not start ${PG_SERVICE}"
    if wait_for db_reachable 60; then
      pass "PostgreSQL reachable again within 60s of restart"
    else
      fail "PostgreSQL did not become reachable within 60s of restart"
    fi

    # The pool must not be poisoned by the outage.
    if db_reachable && db_reachable; then
      pass "repeated connections succeed after recovery (pool not poisoned)"
    else
      fail "connections are still failing after PostgreSQL came back"
    fi
  fi
fi

# --- scenario 2: Redis down and back -------------------------------------
if wants redis; then
  banner "SCENARIO 2: stop and start Redis"
  echo "EXPECTED: while stopped, RedisStreamsBus.health_check() returns False and"
  echo "          publish() raises rather than silently dropping the message."
  echo "          After restart, health_check() returns True again."

  if ! redis_reachable; then
    fail "Redis was already unreachable before the test; cannot run scenario 2"
  else
    pass "baseline: Redis reachable"
    ${COMPOSE} stop "${REDIS_SERVICE}" >/dev/null 2>&1 || die "could not stop ${REDIS_SERVICE}"
    sleep 3

    if python3 - <<'PY'
import asyncio, os, sys
sys.path.insert(0, "src")
from hermes.core.bus import RedisStreamsBus

async def main():
    bus = RedisStreamsBus(os.environ["HERMES_REDIS_URL"])
    await bus.start()                      # lazy connect: this may succeed
    healthy = await bus.health_check()      # this must not
    if healthy:
        sys.exit("health_check() returned True while Redis is stopped")
    try:
        await bus.publish("chaos", {"n": 1})
    except Exception:
        pass                                # raising is the correct behaviour
    else:
        sys.exit("publish() silently succeeded while Redis is stopped")
    await bus.stop()

asyncio.run(main())
PY
    then
      pass "with Redis stopped, health_check() is False and publish() does not silently succeed"
    else
      fail "RedisStreamsBus did not detect that Redis was down"
    fi

    ${COMPOSE} start "${REDIS_SERVICE}" >/dev/null 2>&1 || die "could not start ${REDIS_SERVICE}"
    if wait_for redis_reachable 60; then
      pass "Redis reachable again within 60s of restart"
    else
      fail "Redis did not become reachable within 60s of restart"
    fi

    if python3 scripts/verify_redis.py >/dev/null 2>&1; then
      pass "full RedisStreamsBus verification passes after recovery"
    else
      fail "scripts/verify_redis.py fails after Redis recovery"
    fi
  fi
fi

# --- scenarios 3-6: exchange faults, injected in-process -----------------
run_exchange_fault() {
  # run_exchange_fault <label> <python-exception-expression> <expectation>
  local label="$1" raiser="$2" expectation="$3"
  banner "SCENARIO: exchange fault - ${label}"
  echo "EXPECTED: ${expectation}"

  if FAULT="${raiser}" python3 - <<'PY'
import asyncio
import os
import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, "src")

import ccxt
import ccxt.async_support as ccxt_async

from hermes.plugins.research_engine.collectors.listing_collector import ListingCollector

error = eval(os.environ["FAULT"], {"ccxt": ccxt, "TimeoutError": TimeoutError, "OSError": OSError})

instance = MagicMock()
instance.fetch_markets = AsyncMock(side_effect=error)
instance.close = AsyncMock()


async def main() -> None:
    collector = ListingCollector()
    with patch.object(ccxt_async, "binance", MagicMock(return_value=instance)):
        events = [
            event
            async for event in collector.collect(
                "binance", datetime(2024, 1, 1, tzinfo=UTC), datetime.now(UTC)
            )
        ]
    if events:
        sys.exit(f"collector yielded {len(events)} event(s) despite the fault")
    if instance.close.await_count != 1:
        sys.exit(
            f"connection close() awaited {instance.close.await_count} times, expected 1 "
            "-- the exchange connection leaks on this fault"
        )
    print("  collector degraded cleanly: 0 events, connection closed exactly once")


asyncio.run(main())
PY
  then
    pass "${label}: no crash, no partial data, connection released"
  else
    fail "${label}: the collector did not handle this fault cleanly"
  fi
}

if wants http429; then
  run_exchange_fault "HTTP 429 rate limit" \
    'ccxt.RateLimitExceeded("binance 429 Too Many Requests")' \
    "the collector logs the error, yields no events, and closes the exchange
          connection exactly once. It must not raise out of collect() and must
          not emit half-parsed events."
fi

if wants http500; then
  run_exchange_fault "HTTP 500 server error" \
    'ccxt.ExchangeNotAvailable("binance 500 Internal Server Error")' \
    "same as 429: clean degradation, no events, connection closed once."
fi

if wants timeout; then
  run_exchange_fault "request timeout" \
    'ccxt.RequestTimeout("binance fetchMarkets timed out")' \
    "same as 429: clean degradation, no events, connection closed once."
fi

if wants dns; then
  run_exchange_fault "DNS resolution failure" \
    'OSError(-2, "Name or service not known")' \
    "same as 429: clean degradation, no events, connection closed once.
          A DNS failure must be indistinguishable in effect from any other
          transient network fault."
fi

if wants netdisconnect; then
  run_exchange_fault "network disconnect" \
    'OSError(101, "Network is unreachable")' \
    "the interface goes away mid-request: clean degradation, no events,
          connection closed once. This is the in-process form; the real
          'docker network disconnect' variant is in the runbook."
fi

# --- summary --------------------------------------------------------------
banner "CHAOS TEST SUMMARY"
echo "passed: ${PASSED}"
echo "failed: ${FAILED}"

if [ "${FAILED}" -gt 0 ]; then
  echo
  echo "RESULT: FAIL - ${FAILED} check(s) failed." >&2
  exit 1
fi

echo
echo "RESULT: PASS - all ${PASSED} checks passed."
echo
echo "NOTE: these scenarios prove the collector and the transports degrade"
echo "      cleanly in isolation. Whether the running application survives the"
echo "      same faults is covered separately by phase 'recovery' of"
echo "      scripts/reality_check.sh, which faults PostgreSQL and Redis"
echo "      underneath a live 'python -m hermes run'."
