#!/usr/bin/env bash
# MILESTONE 1 phases 2-7: the whole reality check, end to end, unattended.
#
# Runs on YOUR machine, where Docker, PyPI and the exchanges are reachable. It
# cannot run in the development sandbox (no Docker registry, no PyPI, no route
# to api.binance.com), which is why it exists as a script rather than as a
# recorded result.
#
# It drives the shipped composition root, `python -m hermes run`, not a bespoke
# harness. Phases:
#
#   startup      docker stack up, migrations to head, schema and Redis verified,
#                and one clean start/stop of `python -m hermes run`
#   run          the specified 24-hour live Binance collection, with RSS and
#                row-count sampling throughout
#   db           scripts/verify_data_integrity.sh plus explicit duplicate and
#                growth assertions
#   recovery     SIGKILL mid-flight then restart; PostgreSQL restarted
#                underneath a live process; checkpoint continuity verified
#   chaos        scripts/chaos_test.sh: PostgreSQL, Redis, timeout, 429, 500,
#                DNS, network disconnect
#   performance  scripts/benchmark.py plus 24-hour memory-growth analysis
#
# Every phase has its own exit code, so an unattended run tells you exactly
# which phase failed without reading the log:
#
#   0   every selected phase passed
#   2   preconditions not met, nothing was run
#   10  startup failed
#   20  the 24-hour run failed
#   30  database verification failed
#   40  recovery failed
#   50  chaos failed
#   60  performance failed
#
# Usage:
#   scripts/reality_check.sh                        # all phases, 24 hours
#   scripts/reality_check.sh --hours 24             # explicit, same thing
#   scripts/reality_check.sh startup db             # only those phases
#   scripts/reality_check.sh --dry-run              # print the plan, run nothing
#
# --hours accepts a shorter value for a smoke rehearsal, but the specification
# requires 24. Anything less is recorded in the summary as a SHORTENED run and
# does not satisfy the milestone.
#
# Artefacts land in ./reality-check-<timestamp>/ : one log per phase, the
# sampled metrics as CSV, and SUMMARY.txt.

set -uo pipefail

HOURS=24
DRY_RUN=0
EXCHANGE=binance
INTERVAL=300
SAMPLE_SECONDS=60
STATE_PATH="var/hermes/exchange_monitor_state.json"
PHASES=()

EXIT_PRECONDITION=2
EXIT_STARTUP=10
EXIT_RUN=20
EXIT_DB=30
EXIT_RECOVERY=40
EXIT_CHAOS=50
EXIT_PERFORMANCE=60

ALL_PHASES=(startup run db recovery chaos performance)

while [ $# -gt 0 ]; do
  case "$1" in
    --hours) HOURS="$2"; shift 2 ;;
    --exchange) EXCHANGE="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --sample-seconds) SAMPLE_SECONDS="$2"; shift 2 ;;
    --state-path) STATE_PATH="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,48p' "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit "${EXIT_PRECONDITION}" ;;
    *) PHASES+=("$1"); shift ;;
  esac
done

if [ ${#PHASES[@]} -eq 0 ]; then
  PHASES=("${ALL_PHASES[@]}")
fi

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="reality-check-${RUN_ID}"
SUMMARY=""
FAILED_PHASE=""
FAILED_CODE=0

die() { echo "FAILED: $*" >&2; exit "${EXIT_PRECONDITION}"; }

# In --dry-run a missing precondition is reported, not fatal, so the plan can be
# reviewed on a machine that is not yet set up.
require() {
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "  MISSING PRECONDITION: $*" >&2
  else
    die "$*"
  fi
}

banner() {
  echo
  echo "======================================================================"
  echo "$*"
  echo "======================================================================"
}

note()  { echo "  $*"; }
ok()    { echo "  PASS: $*"; SUMMARY="${SUMMARY}  PASS  $*"$'\n'; }
bad()   { echo "  FAIL: $*" >&2; SUMMARY="${SUMMARY}  FAIL  $*"$'\n'; }

wants() {
  local want="$1"
  for phase in "${PHASES[@]}"; do
    [ "${phase}" = "${want}" ] && return 0
  done
  return 1
}

# --- preconditions ---------------------------------------------------------
[ -f docker-compose.yml ] || die "run this from the repository root"
command -v docker >/dev/null 2>&1 || require "docker is not installed"
docker compose version >/dev/null 2>&1 || require "'docker compose' is not available"
command -v python3 >/dev/null 2>&1 || require "python3 is not installed"
command -v psql >/dev/null 2>&1 || require "psql is not installed (postgresql-client)"

for phase in "${PHASES[@]}"; do
  case " ${ALL_PHASES[*]} " in
    *" ${phase} "*) ;;
    *) die "unknown phase '${phase}'; expected one of: ${ALL_PHASES[*]}" ;;
  esac
done

case "${HOURS}" in
  ''|*[!0-9.]*) die "--hours must be a number, got '${HOURS}'" ;;
esac

: "${HERMES_DATABASE_URL:=postgresql+asyncpg://hermes:hermes@localhost:5432/hermes}"
: "${HERMES_REDIS_URL:=redis://localhost:6379/0}"
: "${PGHOST:=localhost}"
: "${PGPORT:=5432}"
: "${PGUSER:=hermes}"
: "${PGPASSWORD:=hermes}"
: "${PGDATABASE:=hermes}"
export HERMES_DATABASE_URL HERMES_REDIS_URL PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE

RUN_SECONDS="$(python3 -c "print(int(float('${HOURS}') * 3600))")"
SHORTENED=0
if [ "${RUN_SECONDS}" -lt 86400 ]; then SHORTENED=1; fi

banner "HERMES REALITY CHECK ${RUN_ID}"
note "phases:        ${PHASES[*]}"
note "duration:      ${HOURS}h (${RUN_SECONDS}s)$([ "${SHORTENED}" -eq 1 ] && echo '  *** SHORTENED: the specification requires 24h ***')"
note "exchange:      ${EXCHANGE}"
note "interval:      ${INTERVAL}s"
note "state file:    ${STATE_PATH}"
note "database:      ${HERMES_DATABASE_URL##*@}"
note "redis:         ${HERMES_REDIS_URL}"
note "artefacts:     ${OUT_DIR}/"

if [ "${DRY_RUN}" -eq 1 ]; then
  echo
  echo "DRY RUN: nothing was executed."
  exit 0
fi

mkdir -p "${OUT_DIR}" || die "cannot create ${OUT_DIR}"

count_events() { psql -tAc "SELECT count(*) FROM events;" 2>/dev/null | tr -d '[:space:]'; }
count_tokens() { psql -tAc "SELECT count(*) FROM tokens;" 2>/dev/null | tr -d '[:space:]'; }
count_listings() { psql -tAc "SELECT count(*) FROM exchange_listings;" 2>/dev/null | tr -d '[:space:]'; }

count_duplicate_events() {
  psql -tAc "SELECT coalesce(sum(extra), 0) FROM (
               SELECT count(*) - 1 AS extra FROM events
               GROUP BY event_type, source, title, description
               HAVING count(*) > 1) d;" 2>/dev/null | tr -d '[:space:]'
}

rss_kb() {
  # rss_kb <pid> -> resident set size in KiB, empty if the process is gone
  awk '/^VmRSS:/ {print $2}' "/proc/$1/status" 2>/dev/null
}

start_hermes() {
  # start_hermes <logfile> -> echoes the pid
  local log="$1"
  python3 -m hermes run \
    --exchanges "${EXCHANGE}" \
    --interval "${INTERVAL}" \
    --state-path "${STATE_PATH}" \
    >"${log}" 2>&1 &
  echo $!
}

# ===========================================================================
# PHASE: startup
# ===========================================================================
if wants startup; then
  banner "PHASE startup"
  LOG="${OUT_DIR}/startup.log"
  {
    docker compose up -d postgres redis
    for _ in $(seq 1 30); do
      docker compose ps postgres | grep -q 'healthy' && break
      sleep 2
    done
    docker compose ps
  } >"${LOG}" 2>&1

  if docker compose ps postgres 2>/dev/null | grep -q 'healthy'; then
    ok "PostgreSQL container healthy"
  else
    bad "PostgreSQL container did not become healthy (see ${LOG})"
  fi
  if docker compose ps redis 2>/dev/null | grep -q 'healthy'; then
    ok "Redis container healthy"
  else
    bad "Redis container did not become healthy (see ${LOG})"
  fi

  if alembic upgrade head >>"${LOG}" 2>&1; then
    ok "alembic upgrade head succeeded"
  else
    bad "alembic upgrade head failed (see ${LOG})"
  fi

  TABLES="$(psql -tAc "SELECT count(*) FROM information_schema.tables
                       WHERE table_schema='public' AND table_name <> 'alembic_version';" \
            2>/dev/null | tr -d '[:space:]')"
  if [ "${TABLES}" = "26" ]; then
    ok "26 application tables present"
  else
    bad "expected 26 application tables, found '${TABLES}'"
  fi

  if python3 scripts/verify_schema.py >>"${LOG}" 2>&1; then
    ok "scripts/verify_schema.py: live schema matches the ORM"
  else
    bad "scripts/verify_schema.py failed (see ${LOG})"
  fi

  if python3 scripts/verify_redis.py >>"${LOG}" 2>&1; then
    ok "scripts/verify_redis.py: RedisStreamsBus verified"
  else
    bad "scripts/verify_redis.py failed (see ${LOG})"
  fi

  if python3 scripts/smoke_binance.py --exchange "${EXCHANGE}" --timeout 60 >>"${LOG}" 2>&1; then
    ok "${EXCHANGE} reachable and its response parses"
  else
    bad "${EXCHANGE} smoke check failed (exit $?); see ${LOG}"
  fi

  # One clean start and stop of the shipped entry point.
  START_LOG="${OUT_DIR}/startup-hermes.log"
  PID="$(start_hermes "${START_LOG}")"
  sleep 30
  if kill -0 "${PID}" 2>/dev/null; then
    ok "python -m hermes run stayed up for 30s"
  else
    bad "python -m hermes run exited within 30s (see ${START_LOG})"
  fi
  kill -TERM "${PID}" 2>/dev/null
  DEADLINE=$((SECONDS + 30))
  while kill -0 "${PID}" 2>/dev/null && [ "${SECONDS}" -lt "${DEADLINE}" ]; do sleep 1; done
  if kill -0 "${PID}" 2>/dev/null; then
    bad "SIGTERM did not stop the process within 30s"
    kill -9 "${PID}" 2>/dev/null
  else
    ok "SIGTERM shut the process down within 30s"
  fi
  wait "${PID}" 2>/dev/null
  if grep -q 'hermes stopped' "${START_LOG}"; then
    ok "shutdown ran to completion ('hermes stopped' logged)"
  else
    bad "no 'hermes stopped' line: shutdown did not complete (see ${START_LOG})"
  fi
  if [ -f "${STATE_PATH}" ]; then
    ok "detector checkpoint written to ${STATE_PATH}"
  else
    bad "no detector checkpoint at ${STATE_PATH}"
  fi

  if echo "${SUMMARY}" | grep -q '^  FAIL'; then
    FAILED_PHASE=startup; FAILED_CODE="${EXIT_STARTUP}"
  fi
fi

# ===========================================================================
# PHASE: run  (the 24-hour live collection)
# ===========================================================================
if wants run && [ -z "${FAILED_PHASE}" ]; then
  banner "PHASE run - ${HOURS}h live ${EXCHANGE} collection"
  LOG="${OUT_DIR}/run-hermes.log"
  CSV="${OUT_DIR}/run-samples.csv"
  echo "elapsed_s,rss_kb,tokens,exchange_listings,events,duplicate_events" >"${CSV}"

  EVENTS_BEFORE="$(count_events)"
  note "events before: ${EVENTS_BEFORE:-unknown}"

  PID="$(start_hermes "${LOG}")"
  note "started pid ${PID}; sampling every ${SAMPLE_SECONDS}s"
  trap 'kill -TERM "${PID}" 2>/dev/null' INT TERM

  ELAPSED=0
  while [ "${ELAPSED}" -lt "${RUN_SECONDS}" ]; do
    sleep "${SAMPLE_SECONDS}"
    ELAPSED=$((ELAPSED + SAMPLE_SECONDS))
    if ! kill -0 "${PID}" 2>/dev/null; then
      bad "the process died after ${ELAPSED}s (see ${LOG})"
      break
    fi
    echo "${ELAPSED},$(rss_kb "${PID}"),$(count_tokens),$(count_listings),$(count_events),$(count_duplicate_events)" >>"${CSV}"
  done
  trap - INT TERM

  if kill -0 "${PID}" 2>/dev/null; then
    ok "survived the full ${HOURS}h window without dying"
    kill -TERM "${PID}" 2>/dev/null
    DEADLINE=$((SECONDS + 60))
    while kill -0 "${PID}" 2>/dev/null && [ "${SECONDS}" -lt "${DEADLINE}" ]; do sleep 1; done
    if kill -0 "${PID}" 2>/dev/null; then
      bad "SIGTERM did not stop the process within 60s"
      kill -9 "${PID}" 2>/dev/null
    else
      ok "graceful shutdown after the window"
    fi
  fi
  wait "${PID}" 2>/dev/null

  EVENTS_AFTER="$(count_events)"
  note "events after: ${EVENTS_AFTER:-unknown}"
  if [ -n "${EVENTS_AFTER}" ] && [ -n "${EVENTS_BEFORE}" ] && [ "${EVENTS_AFTER}" -ge "${EVENTS_BEFORE}" ]; then
    ok "event count never went backwards (${EVENTS_BEFORE} -> ${EVENTS_AFTER})"
  else
    bad "event count went backwards or could not be read (${EVENTS_BEFORE:-?} -> ${EVENTS_AFTER:-?})"
  fi
  if grep -qiE 'Traceback \(most recent call last\)' "${LOG}"; then
    bad "unhandled traceback in the run log (see ${LOG})"
  else
    ok "no unhandled traceback during the window"
  fi
  if [ "${SHORTENED}" -eq 1 ]; then
    bad "run was ${HOURS}h, not the specified 24h: this phase does NOT satisfy the milestone"
  fi

  if echo "${SUMMARY}" | grep -q '^  FAIL'; then
    [ -z "${FAILED_PHASE}" ] && { FAILED_PHASE=run; FAILED_CODE="${EXIT_RUN}"; }
  fi
fi

# ===========================================================================
# PHASE: db
# ===========================================================================
if wants db && [ -z "${FAILED_PHASE}" ]; then
  banner "PHASE db - database verification"
  LOG="${OUT_DIR}/db.log"
  if scripts/verify_data_integrity.sh >"${LOG}" 2>&1; then
    ok "scripts/verify_data_integrity.sh passed"
  else
    bad "scripts/verify_data_integrity.sh exited $? (see ${LOG})"
  fi

  DUPES="$(count_duplicate_events)"
  if [ "${DUPES}" = "0" ]; then
    ok "0 duplicate event rows (identity: event_type, source, title, description)"
  else
    bad "${DUPES} duplicate event row(s): duplicate suppression did not hold"
  fi

  ORPHANS="$(psql -tAc "SELECT count(*) FROM events e
                        LEFT JOIN tokens t ON t.id = e.token_id
                        WHERE e.token_id IS NOT NULL AND t.id IS NULL;" 2>/dev/null | tr -d '[:space:]')"
  if [ "${ORPHANS}" = "0" ]; then
    ok "0 orphaned events.token_id references"
  else
    bad "${ORPHANS} orphaned events.token_id reference(s)"
  fi

  ROWS="$(count_events)"
  if [ -n "${ROWS}" ] && [ "${ROWS}" -gt 0 ]; then
    ok "events table is non-empty (${ROWS} rows): the collector reached PostgreSQL"
  else
    bad "events table is empty: nothing was persisted"
  fi

  psql -c "SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC;" \
    >>"${LOG}" 2>&1
  psql -c "SELECT pg_size_pretty(pg_database_size(current_database())) AS db_size;" \
    >>"${LOG}" 2>&1

  if echo "${SUMMARY}" | grep -q '^  FAIL'; then
    [ -z "${FAILED_PHASE}" ] && { FAILED_PHASE=db; FAILED_CODE="${EXIT_DB}"; }
  fi
fi

# ===========================================================================
# PHASE: recovery
# ===========================================================================
if wants recovery && [ -z "${FAILED_PHASE}" ]; then
  banner "PHASE recovery - hard kill, restart, and a database outage"
  LOG="${OUT_DIR}/recovery.log"

  BEFORE="$(count_events)"
  PID="$(start_hermes "${OUT_DIR}/recovery-kill.log")"
  sleep 120
  kill -9 "${PID}" 2>/dev/null
  wait "${PID}" 2>/dev/null
  note "SIGKILLed pid ${PID} after 120s"

  if [ -f "${STATE_PATH}" ] && python3 -c "import json,sys; json.load(open(sys.argv[1]))" "${STATE_PATH}" \
      >>"${LOG}" 2>&1; then
    ok "checkpoint file is still valid JSON after SIGKILL (atomic write held)"
  else
    bad "checkpoint file is missing or truncated after SIGKILL"
  fi

  AFTER_KILL="$(count_events)"
  if [ -n "${AFTER_KILL}" ] && [ -n "${BEFORE}" ] && [ "${AFTER_KILL}" -ge "${BEFORE}" ]; then
    ok "no committed rows lost to the SIGKILL (${BEFORE} -> ${AFTER_KILL})"
  else
    bad "rows lost to the SIGKILL (${BEFORE:-?} -> ${AFTER_KILL:-?})"
  fi
  HANGING="$(psql -tAc "SELECT count(*) FROM pg_prepared_xacts;" 2>/dev/null | tr -d '[:space:]')"
  if [ "${HANGING}" = "0" ]; then
    ok "no prepared transactions left hanging"
  else
    bad "${HANGING} prepared transaction(s) left hanging"
  fi

  # Restart: must resume from the checkpoint, not re-baseline.
  PID="$(start_hermes "${OUT_DIR}/recovery-restart.log")"
  sleep 120
  if kill -0 "${PID}" 2>/dev/null; then
    ok "restarted cleanly after the hard kill"
  else
    bad "could not restart after the hard kill (see ${OUT_DIR}/recovery-restart.log)"
  fi
  if grep -q 'Loaded detector state' "${OUT_DIR}/recovery-restart.log"; then
    ok "restart resumed from the checkpoint ('Loaded detector state' logged)"
  else
    bad "restart did not load the checkpoint: it re-baselined instead of resuming"
  fi

  # PostgreSQL restarted underneath the live process.
  docker compose restart postgres >>"${LOG}" 2>&1
  sleep 60
  if kill -0 "${PID}" 2>/dev/null; then
    ok "survived a PostgreSQL restart without dying"
  else
    bad "died when PostgreSQL restarted"
  fi

  # Redis restarted underneath the live process.
  docker compose restart redis >>"${LOG}" 2>&1
  sleep 30
  if kill -0 "${PID}" 2>/dev/null; then
    ok "survived a Redis restart without dying"
  else
    bad "died when Redis restarted"
  fi

  kill -TERM "${PID}" 2>/dev/null
  wait "${PID}" 2>/dev/null

  AFTER_DUPES="$(count_duplicate_events)"
  if [ "${AFTER_DUPES}" = "0" ]; then
    ok "still 0 duplicate event rows after kill, restart and two outages"
  else
    bad "${AFTER_DUPES} duplicate event row(s) after the recovery sequence"
  fi
  if scripts/verify_data_integrity.sh >>"${LOG}" 2>&1; then
    ok "data integrity intact after the recovery sequence"
  else
    bad "data integrity check failed after the recovery sequence (see ${LOG})"
  fi

  if echo "${SUMMARY}" | grep -q '^  FAIL'; then
    [ -z "${FAILED_PHASE}" ] && { FAILED_PHASE=recovery; FAILED_CODE="${EXIT_RECOVERY}"; }
  fi
fi

# ===========================================================================
# PHASE: chaos
# ===========================================================================
if wants chaos && [ -z "${FAILED_PHASE}" ]; then
  banner "PHASE chaos"
  LOG="${OUT_DIR}/chaos.log"
  if scripts/chaos_test.sh >"${LOG}" 2>&1; then
    ok "scripts/chaos_test.sh: all 7 scenarios passed"
  else
    bad "scripts/chaos_test.sh exited $? (see ${LOG})"
    FAILED_PHASE=chaos; FAILED_CODE="${EXIT_CHAOS}"
  fi
fi

# ===========================================================================
# PHASE: performance
# ===========================================================================
if wants performance && [ -z "${FAILED_PHASE}" ]; then
  banner "PHASE performance"
  LOG="${OUT_DIR}/performance.log"
  if python3 scripts/benchmark.py \
       --exchange "${EXCHANGE}" \
       --throughput-window-hours "${HOURS}" >"${LOG}" 2>&1; then
    ok "scripts/benchmark.py: every threshold met"
  else
    bad "scripts/benchmark.py exited $? (see ${LOG})"
  fi

  CSV="${OUT_DIR}/run-samples.csv"
  if [ -s "${CSV}" ]; then
    python3 - "${CSV}" "${OUT_DIR}/memory-growth.txt" <<'PY' && ok "memory growth over the window analysed" || bad "memory growth analysis failed"
import csv
import sys

path, out = sys.argv[1], sys.argv[2]
rows = [r for r in csv.DictReader(open(path)) if r.get("rss_kb")]
if len(rows) < 3:
    print("too few samples to judge memory growth", file=sys.stderr)
    sys.exit(1)

rss = [int(r["rss_kb"]) for r in rows]
elapsed = [int(r["elapsed_s"]) for r in rows]
first_mb, last_mb, peak_mb = rss[0] / 1024, rss[-1] / 1024, max(rss) / 1024
hours = max((elapsed[-1] - elapsed[0]) / 3600, 1e-9)
growth_mb_per_h = (last_mb - first_mb) / hours

events = [int(r["events"]) for r in rows if r.get("events", "").isdigit()]
throughput = (events[-1] - events[0]) / hours if len(events) >= 2 else 0.0
dupes = [int(r["duplicate_events"]) for r in rows if r.get("duplicate_events", "").isdigit()]

report = [
    f"samples:              {len(rows)}",
    f"window:               {hours:.2f} h",
    f"rss first:            {first_mb:.1f} MB",
    f"rss last:             {last_mb:.1f} MB",
    f"rss peak:             {peak_mb:.1f} MB",
    f"rss growth:           {growth_mb_per_h:+.2f} MB/h",
    f"event throughput:     {throughput:.1f} rows/h",
    f"duplicate rows (max): {max(dupes) if dupes else 'unknown'}",
]
print("\n".join(report))
open(out, "w").write("\n".join(report) + "\n")

failures = []
# 5 MB/h sustained over 24h is 120 MB: a leak, not noise.
if growth_mb_per_h > 5.0:
    failures.append(f"RSS grew {growth_mb_per_h:.2f} MB/h (threshold 5.00 MB/h)")
if peak_mb > 1024.0:
    failures.append(f"peak RSS {peak_mb:.1f} MB (threshold 1024 MB)")
if dupes and max(dupes) > 0:
    failures.append(f"{max(dupes)} duplicate event row(s) observed during the window")
if failures:
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    sys.exit(1)
print("OK: memory growth, peak RSS and duplicate rate all within threshold")
PY
    cat "${OUT_DIR}/memory-growth.txt" 2>/dev/null | sed 's/^/  /'
  else
    bad "no samples from the run phase, so memory growth over the window is unmeasured"
  fi

  if echo "${SUMMARY}" | grep -q '^  FAIL'; then
    [ -z "${FAILED_PHASE}" ] && { FAILED_PHASE=performance; FAILED_CODE="${EXIT_PERFORMANCE}"; }
  fi
fi

# ===========================================================================
# summary
# ===========================================================================
banner "SUMMARY ${RUN_ID}"
printf '%s' "${SUMMARY}" | tee "${OUT_DIR}/SUMMARY.txt"
PASS_COUNT="$(printf '%s' "${SUMMARY}" | grep -c '^  PASS' || true)"
FAIL_COUNT="$(printf '%s' "${SUMMARY}" | grep -c '^  FAIL' || true)"
echo
echo "passed: ${PASS_COUNT}   failed: ${FAIL_COUNT}"
echo "artefacts: ${OUT_DIR}/"
{
  echo
  echo "passed: ${PASS_COUNT}   failed: ${FAIL_COUNT}"
  echo "duration: ${HOURS}h$([ "${SHORTENED}" -eq 1 ] && echo ' (SHORTENED - does not satisfy the 24h specification)')"
} >>"${OUT_DIR}/SUMMARY.txt"

if [ "${FAIL_COUNT}" -gt 0 ]; then
  CODE="${FAILED_CODE}"
  [ "${CODE}" -eq 0 ] && CODE=1
  echo
  echo "RESULT: FAIL in phase '${FAILED_PHASE:-unknown}' (exit ${CODE})" >&2
  exit "${CODE}"
fi

echo
echo "RESULT: PASS - every check in phases '${PHASES[*]}' passed."
exit 0
