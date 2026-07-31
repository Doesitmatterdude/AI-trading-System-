#!/usr/bin/env bash
# Run the task 8 database verification queries and fail loudly.
#
# Wraps scripts/verify_data_integrity.sql. That file ends with a machine-readable
# hard-check summary in which every row is PASS or FAIL, so this wrapper only has
# to look for FAIL and for a non-zero psql exit code. A pass or fail is therefore
# unambiguous rather than a judgement call.
#
# Usage:
#   scripts/verify_data_integrity.sh                        # uses the PG* variables
#   scripts/verify_data_integrity.sh 'postgresql://u:p@h:5432/db'
#
# Exit codes: 0 verified, 1 at least one hard check failed, 2 could not run.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SQL_FILE="${SCRIPT_DIR}/verify_data_integrity.sql"
OUT_FILE="$(mktemp)"
trap 'rm -f "${OUT_FILE}"' EXIT

die() { echo "FAILED: $*" >&2; exit 2; }

command -v psql >/dev/null 2>&1 || die "psql is not installed"
[ -f "${SQL_FILE}" ] || die "cannot find ${SQL_FILE}"

# A libpq URL may be given as $1; otherwise the standard PG* variables are used.
# Only these named inputs are read; the environment is never dumped.
CONN="${1:-}"

echo "== running database verification =="
set +e
if [ -n "${CONN}" ]; then
  psql "${CONN}" -v ON_ERROR_STOP=1 -f "${SQL_FILE}" 2>&1 | tee "${OUT_FILE}"
else
  psql -v ON_ERROR_STOP=1 -f "${SQL_FILE}" 2>&1 | tee "${OUT_FILE}"
fi
psql_status="${PIPESTATUS[0]}"
set -e

echo
echo "== verdict =="

if [ "${psql_status}" -ne 0 ]; then
  echo "FAIL: psql exited ${psql_status}. The queries did not all run, so the" >&2
  echo "      database has NOT been verified." >&2
  exit 1
fi

if ! grep -q 'OVERALL:' "${OUT_FILE}"; then
  die "the hard-check summary is missing from the output; verification incomplete"
fi

if grep -q 'FAIL' "${OUT_FILE}"; then
  echo "FAIL: at least one hard check failed:" >&2
  grep -E 'FAIL' "${OUT_FILE}" >&2
  echo >&2
  echo "RESULT: FAIL. See the detail sections above for the offending rows." >&2
  exit 1
fi

grep 'OVERALL:' "${OUT_FILE}"
echo "RESULT: PASS - 26 tables present, no orphaned foreign keys, no duplicates"
echo "        violating a unique constraint, no NULL or empty required values,"
echo "        no implausible timestamps."
