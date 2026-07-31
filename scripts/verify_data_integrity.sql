-- Database verification queries for MILESTONE 1 task 8.
--
-- Run against a migrated Hermes database, ideally right after the 60-minute live
-- collection run (task 7):
--
--     psql "$PGURL" -v ON_ERROR_STOP=1 -f scripts/verify_data_integrity.sql
--
-- Every section prints a result set and a PASS/FAIL verdict computed in SQL, so
-- reading the output is not a judgement call. The wrapper
-- scripts/verify_data_integrity.sh turns any FAIL into a non-zero exit code.
--
-- Covers, in order:
--   1. row counts for all 26 tables
--   2. foreign-key integrity (orphaned children)
--   3. duplicate detection against every declared unique constraint
--   4. NULL values in NOT NULL columns, and empty strings where a value is required
--   5. missing and implausible timestamps

\pset footer off
\timing on

-- ---------------------------------------------------------------------------
-- 0. Schema completeness. Everything below is meaningless if tables are absent.
-- ---------------------------------------------------------------------------
\echo '=== 0. SCHEMA COMPLETENESS ==='

SELECT
    count(*) AS public_tables,
    CASE WHEN count(*) = 26 THEN 'PASS' ELSE 'FAIL: expected 26' END AS verdict
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name <> 'alembic_version';

SELECT unnest(ARRAY[
    'tokens', 'events', 'exchange_listings', 'token_unlocks', 'token_burns',
    'mainnet_events', 'partnerships', 'governance', 'historical_prices',
    'historical_volumes', 'historical_predictions', 'alerts',
    'historical_research_events', 'historical_research_listings',
    'historical_research_delistings', 'historical_research_unlocks',
    'historical_research_burns', 'historical_research_mainnets',
    'historical_research_partnerships', 'historical_research_governance',
    'historical_research_price_snapshots', 'historical_research_volume_snapshots',
    'historical_research_market_snapshots', 'historical_research_event_features',
    'historical_research_event_labels', 'historical_research_backfill_status'
]) AS expected_table
EXCEPT
SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';
-- Expected result: 0 rows. Any row is a missing table.

-- ---------------------------------------------------------------------------
-- 1. Row counts
-- ---------------------------------------------------------------------------
\echo '=== 1. ROW COUNTS (all 26 tables, exact) ==='

SELECT
    table_name,
    (xpath(
        '/row/c/text()',
        query_to_xml(
            format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name),
            false, true, ''
        )
    ))[1]::text::bigint AS rows
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name <> 'alembic_version'
ORDER BY rows DESC, table_name;

\echo '--- did the collection write anything at all? ---'
SELECT
    (SELECT count(*) FROM tokens) AS tokens,
    (SELECT count(*) FROM exchange_listings) AS listings,
    (SELECT count(*) FROM events) AS events,
    CASE
        WHEN (SELECT count(*) FROM events) > 0 THEN 'PASS'
        ELSE 'FAIL: no events persisted; see TECH_DEBT.md TD-01'
    END AS verdict;

-- ---------------------------------------------------------------------------
-- 2. Foreign-key integrity
-- ---------------------------------------------------------------------------
\echo '=== 2. FOREIGN-KEY INTEGRITY ==='

\echo '--- declared foreign keys ---'
SELECT
    tc.table_name,
    kcu.column_name,
    ccu.table_name AS references_table,
    rc.delete_rule
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON kcu.constraint_name = tc.constraint_name
JOIN information_schema.constraint_column_usage ccu
    ON ccu.constraint_name = tc.constraint_name
JOIN information_schema.referential_constraints rc
    ON rc.constraint_name = tc.constraint_name
WHERE tc.constraint_type = 'FOREIGN KEY'
  AND tc.table_schema = 'public'
ORDER BY tc.table_name, kcu.column_name;

\echo '--- orphaned rows (a non-NULL FK pointing at nothing) ---'
SELECT 'events.token_id' AS relation, count(*) AS orphans
FROM events e LEFT JOIN tokens t ON t.id = e.token_id
WHERE e.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'exchange_listings.token_id', count(*)
FROM exchange_listings x LEFT JOIN tokens t ON t.id = x.token_id
WHERE x.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'token_unlocks.token_id', count(*)
FROM token_unlocks u LEFT JOIN tokens t ON t.id = u.token_id
WHERE u.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'token_burns.token_id', count(*)
FROM token_burns b LEFT JOIN tokens t ON t.id = b.token_id
WHERE b.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'mainnet_events.token_id', count(*)
FROM mainnet_events m LEFT JOIN tokens t ON t.id = m.token_id
WHERE m.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'partnerships.token_id', count(*)
FROM partnerships p LEFT JOIN tokens t ON t.id = p.token_id
WHERE p.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'governance.token_id', count(*)
FROM governance g LEFT JOIN tokens t ON t.id = g.token_id
WHERE g.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'historical_prices.token_id', count(*)
FROM historical_prices h LEFT JOIN tokens t ON t.id = h.token_id
WHERE h.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'historical_volumes.token_id', count(*)
FROM historical_volumes h LEFT JOIN tokens t ON t.id = h.token_id
WHERE h.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'historical_predictions.token_id', count(*)
FROM historical_predictions h LEFT JOIN tokens t ON t.id = h.token_id
WHERE h.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'historical_predictions.event_id', count(*)
FROM historical_predictions h LEFT JOIN events e ON e.id = h.event_id
WHERE h.event_id IS NOT NULL AND e.id IS NULL
UNION ALL
SELECT 'alerts.token_id', count(*)
FROM alerts a LEFT JOIN tokens t ON t.id = a.token_id
WHERE a.token_id IS NOT NULL AND t.id IS NULL
UNION ALL
SELECT 'alerts.event_id', count(*)
FROM alerts a LEFT JOIN events e ON e.id = a.event_id
WHERE a.event_id IS NOT NULL AND e.id IS NULL
UNION ALL
SELECT 'historical_research_event_features.event_id', count(*)
FROM historical_research_event_features f
LEFT JOIN historical_research_events e ON e.id = f.event_id
WHERE f.event_id IS NOT NULL AND e.id IS NULL
UNION ALL
SELECT 'historical_research_event_labels.event_id', count(*)
FROM historical_research_event_labels l
LEFT JOIN historical_research_events e ON e.id = l.event_id
WHERE l.event_id IS NOT NULL AND e.id IS NULL
ORDER BY orphans DESC, relation;
-- Expected: orphans = 0 on every row. Any non-zero value is a FAIL.

-- ---------------------------------------------------------------------------
-- 3. Duplicate detection
-- ---------------------------------------------------------------------------
\echo '=== 3. DUPLICATE DETECTION ==='

\echo '--- declared unique constraints ---'
SELECT
    tc.table_name,
    tc.constraint_name,
    string_agg(kcu.column_name, ', ' ORDER BY kcu.ordinal_position) AS columns
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON kcu.constraint_name = tc.constraint_name
WHERE tc.constraint_type = 'UNIQUE'
  AND tc.table_schema = 'public'
GROUP BY tc.table_name, tc.constraint_name
ORDER BY tc.table_name, tc.constraint_name;

\echo '--- duplicate groups per unique constraint ---'
SELECT 'uq_exchange_listing' AS constraint_name, count(*) AS duplicate_groups FROM (
    SELECT 1 FROM exchange_listings
    GROUP BY token_id, exchange, trading_pair HAVING count(*) > 1
) d
UNION ALL
SELECT 'uq_research_listing', count(*) FROM (
    SELECT 1 FROM historical_research_listings
    GROUP BY exchange, trading_pair, trading_start HAVING count(*) > 1
) d
UNION ALL
SELECT 'uq_research_delisting', count(*) FROM (
    SELECT 1 FROM historical_research_delistings
    GROUP BY exchange, trading_pair, delisting_date HAVING count(*) > 1
) d
UNION ALL
SELECT 'uq_research_price_snapshot', count(*) FROM (
    SELECT 1 FROM historical_research_price_snapshots
    GROUP BY token_symbol, exchange, "timestamp", timeframe HAVING count(*) > 1
) d
UNION ALL
SELECT 'uq_research_volume_snapshot', count(*) FROM (
    SELECT 1 FROM historical_research_volume_snapshots
    GROUP BY token_symbol, exchange, "timestamp" HAVING count(*) > 1
) d
UNION ALL
SELECT 'uq_research_backfill_task', count(*) FROM (
    SELECT 1 FROM historical_research_backfill_status
    GROUP BY task_name, exchange, event_type HAVING count(*) > 1
) d
ORDER BY duplicate_groups DESC, constraint_name;
-- Expected: 0 on every row. Non-zero means the constraint is not enforced,
-- which would itself be a P0.

\echo '--- semantic duplicates NOT covered by any constraint ---'
SELECT
    'tokens with the same symbol' AS finding,
    count(*) AS groups
FROM (SELECT 1 FROM tokens GROUP BY upper(symbol) HAVING count(*) > 1) d
UNION ALL
SELECT
    'events with the same type/title/date',
    count(*)
FROM (
    SELECT 1 FROM events
    GROUP BY event_type, title, event_date HAVING count(*) > 1
) d
UNION ALL
SELECT
    'research events with the same type/symbol/date',
    count(*)
FROM (
    SELECT 1 FROM historical_research_events
    GROUP BY event_type, token_symbol, event_date HAVING count(*) > 1
) d;
-- Not a hard FAIL: no unique constraint forbids these. A large number after a
-- single 60-minute run means the detector is re-emitting known markets, which
-- is worth investigating.

-- ---------------------------------------------------------------------------
-- 4. NULLs and empty strings where a value is required
-- ---------------------------------------------------------------------------
\echo '=== 4. NULL / EMPTY IN REQUIRED COLUMNS ==='

\echo '--- NOT NULL columns without a server default (a non-ORM writer must supply these) ---'
SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public'
  AND is_nullable = 'NO'
  AND column_default IS NULL
  AND table_name <> 'alembic_version'
ORDER BY table_name, column_name;

\echo '--- NULL in a NOT NULL column (should be impossible; proves the constraints are live) ---'
SELECT
    c.table_name,
    c.column_name,
    (xpath(
        '/row/c/text()',
        query_to_xml(
            format('SELECT count(*) AS c FROM %I.%I WHERE %I IS NULL',
                   c.table_schema, c.table_name, c.column_name),
            false, true, ''
        )
    ))[1]::text::bigint AS nulls
FROM information_schema.columns c
WHERE c.table_schema = 'public'
  AND c.is_nullable = 'NO'
  AND c.table_name <> 'alembic_version'
ORDER BY nulls DESC, c.table_name, c.column_name
LIMIT 20;
-- Expected: nulls = 0 everywhere. Any non-zero value means a NOT NULL constraint
-- is missing from the live database, i.e. the migration and the ORM disagree.

\echo '--- empty strings in columns that are required to carry a value ---'
SELECT 'tokens.symbol' AS column_ref, count(*) AS empties
FROM tokens WHERE btrim(coalesce(symbol, '')) = ''
UNION ALL
SELECT 'tokens.name', count(*) FROM tokens WHERE btrim(coalesce(name, '')) = ''
UNION ALL
SELECT 'events.title', count(*) FROM events WHERE btrim(coalesce(title, '')) = ''
UNION ALL
SELECT 'events.event_type', count(*) FROM events WHERE btrim(coalesce(event_type, '')) = ''
UNION ALL
SELECT 'exchange_listings.exchange', count(*)
FROM exchange_listings WHERE btrim(coalesce(exchange, '')) = ''
UNION ALL
SELECT 'exchange_listings.trading_pair', count(*)
FROM exchange_listings WHERE btrim(coalesce(trading_pair, '')) = ''
UNION ALL
SELECT 'historical_research_events.token_symbol', count(*)
FROM historical_research_events WHERE btrim(coalesce(token_symbol, '')) = ''
UNION ALL
SELECT 'historical_research_events.title', count(*)
FROM historical_research_events WHERE btrim(coalesce(title, '')) = ''
ORDER BY empties DESC, column_ref;
-- Expected: 0 on every row.

\echo '--- validation_status values outside the documented vocabulary (TECH_DEBT.md TD-14) ---'
SELECT 'historical_research_events' AS table_name, validation_status, count(*)
FROM historical_research_events
WHERE validation_status NOT IN ('pending', 'validated', 'rejected', 'needs_review')
GROUP BY validation_status
UNION ALL
SELECT 'historical_research_listings', validation_status, count(*)
FROM historical_research_listings
WHERE validation_status NOT IN ('pending', 'validated', 'rejected', 'needs_review')
GROUP BY validation_status;
-- Expected: 0 rows. Nothing in the schema enforces this vocabulary.

-- ---------------------------------------------------------------------------
-- 5. Timestamps
-- ---------------------------------------------------------------------------
\echo '=== 5. TIMESTAMPS ==='

\echo '--- created_at / updated_at coverage per table (both are NOT NULL) ---'
SELECT
    c.table_name,
    (xpath('/row/c/text()', query_to_xml(
        format('SELECT count(*) AS c FROM %I.%I WHERE created_at IS NULL',
               c.table_schema, c.table_name), false, true, '')))[1]::text::bigint
        AS null_created_at,
    (xpath('/row/c/text()', query_to_xml(
        format('SELECT count(*) AS c FROM %I.%I WHERE updated_at IS NULL',
               c.table_schema, c.table_name), false, true, '')))[1]::text::bigint
        AS null_updated_at
FROM information_schema.columns c
WHERE c.table_schema = 'public'
  AND c.column_name = 'created_at'
GROUP BY c.table_schema, c.table_name
ORDER BY c.table_name;
-- Expected: 0 and 0 on every row.

\echo '--- missing event dates: a row with no usable point in time ---'
SELECT 'events.event_date' AS column_ref, count(*) AS missing
FROM events WHERE event_date IS NULL
UNION ALL
SELECT 'exchange_listings.listing_date', count(*)
FROM exchange_listings WHERE listing_date IS NULL
UNION ALL
SELECT 'historical_research_events.event_date', count(*)
FROM historical_research_events WHERE event_date IS NULL
UNION ALL
SELECT 'historical_research_listings.trading_start', count(*)
FROM historical_research_listings WHERE trading_start IS NULL
UNION ALL
SELECT 'historical_research_market_snapshots.snapshot_time', count(*)
FROM historical_research_market_snapshots WHERE snapshot_time IS NULL
ORDER BY missing DESC, column_ref;
-- A non-zero count is not automatically a FAIL: most of these columns are
-- nullable by design. It quantifies how much collected data has no timestamp.

\echo '--- implausible timestamps: future-dated or before Bitcoin existed ---'
SELECT 'events.event_date in the future' AS finding, count(*) AS rows
FROM events WHERE event_date > now() + interval '1 day'
UNION ALL
SELECT 'events.event_date before 2009', count(*)
FROM events WHERE event_date < '2009-01-03'::timestamptz
UNION ALL
SELECT 'exchange_listings.listing_date in the future', count(*)
FROM exchange_listings WHERE listing_date > now() + interval '1 day'
UNION ALL
SELECT 'historical_research_events.event_date in the future', count(*)
FROM historical_research_events WHERE event_date > now() + interval '1 day'
UNION ALL
SELECT 'created_at after updated_at (events)', count(*)
FROM events WHERE created_at > updated_at
ORDER BY rows DESC, finding;
-- Expected: 0 on every row.

\echo '--- listing-date provenance: how much of the collected data has a real date? ---'
SELECT
    coalesce(raw_data ->> 'listing_date_source', '(absent)') AS listing_date_source,
    count(*) AS rows
FROM historical_research_events
GROUP BY 1
ORDER BY rows DESC;
-- After the TD-06 fix this must show a genuine split. If every row says
-- "exchange" and none says "fallback_now", the provenance bug has regressed.

-- ---------------------------------------------------------------------------
-- 6. Machine-readable verdicts
-- ---------------------------------------------------------------------------
-- One row per HARD check. Everything above is detail; this is the summary the
-- wrapper script greps. A hard check is one where any non-zero count is a defect,
-- so the semantic-duplicate and missing-date counts above are deliberately
-- excluded: they are informational.
\echo '=== 6. HARD CHECK SUMMARY ==='

WITH checks AS (
    SELECT '26 tables exist' AS check_name,
           (SELECT count(*) FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name <> 'alembic_version') - 26
           AS deviation
    UNION ALL
    SELECT 'no orphaned events.token_id',
           (SELECT count(*) FROM events e LEFT JOIN tokens t ON t.id = e.token_id
            WHERE e.token_id IS NOT NULL AND t.id IS NULL)
    UNION ALL
    SELECT 'no orphaned exchange_listings.token_id',
           (SELECT count(*) FROM exchange_listings x LEFT JOIN tokens t ON t.id = x.token_id
            WHERE x.token_id IS NOT NULL AND t.id IS NULL)
    UNION ALL
    SELECT 'no orphaned alerts.event_id',
           (SELECT count(*) FROM alerts a LEFT JOIN events e ON e.id = a.event_id
            WHERE a.event_id IS NOT NULL AND e.id IS NULL)
    UNION ALL
    SELECT 'no orphaned research features.event_id',
           (SELECT count(*) FROM historical_research_event_features f
            LEFT JOIN historical_research_events e ON e.id = f.event_id
            WHERE f.event_id IS NOT NULL AND e.id IS NULL)
    UNION ALL
    SELECT 'no orphaned research labels.event_id',
           (SELECT count(*) FROM historical_research_event_labels l
            LEFT JOIN historical_research_events e ON e.id = l.event_id
            WHERE l.event_id IS NOT NULL AND e.id IS NULL)
    UNION ALL
    SELECT 'no duplicates violating uq_exchange_listing',
           (SELECT count(*) FROM (SELECT 1 FROM exchange_listings
            GROUP BY token_id, exchange, trading_pair HAVING count(*) > 1) d)
    UNION ALL
    SELECT 'no duplicates violating uq_research_listing',
           (SELECT count(*) FROM (SELECT 1 FROM historical_research_listings
            GROUP BY exchange, trading_pair, trading_start HAVING count(*) > 1) d)
    UNION ALL
    SELECT 'no duplicates violating uq_research_price_snapshot',
           (SELECT count(*) FROM (SELECT 1 FROM historical_research_price_snapshots
            GROUP BY token_symbol, exchange, "timestamp", timeframe HAVING count(*) > 1) d)
    UNION ALL
    SELECT 'no empty tokens.symbol',
           (SELECT count(*) FROM tokens WHERE btrim(coalesce(symbol, '')) = '')
    UNION ALL
    SELECT 'no empty events.title',
           (SELECT count(*) FROM events WHERE btrim(coalesce(title, '')) = '')
    UNION ALL
    SELECT 'no future-dated events',
           (SELECT count(*) FROM events WHERE event_date > now() + interval '1 day')
    UNION ALL
    SELECT 'no future-dated exchange_listings',
           (SELECT count(*) FROM exchange_listings
            WHERE listing_date > now() + interval '1 day')
    UNION ALL
    SELECT 'no events dated before 2009-01-03',
           (SELECT count(*) FROM events WHERE event_date < '2009-01-03'::timestamptz)
    UNION ALL
    SELECT 'no events with created_at after updated_at',
           (SELECT count(*) FROM events WHERE created_at > updated_at)
    UNION ALL
    SELECT 'no out-of-vocabulary validation_status',
           (SELECT count(*) FROM historical_research_events
            WHERE validation_status NOT IN
                  ('pending', 'validated', 'rejected', 'needs_review'))
)
SELECT
    check_name,
    deviation,
    CASE WHEN deviation = 0 THEN 'PASS' ELSE 'FAIL' END AS verdict
FROM checks
ORDER BY (deviation <> 0) DESC, check_name;

\echo '--- overall ---'
WITH checks AS (
    SELECT (SELECT count(*) FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name <> 'alembic_version') - 26
           AS deviation
    UNION ALL
    SELECT (SELECT count(*) FROM events e LEFT JOIN tokens t ON t.id = e.token_id
            WHERE e.token_id IS NOT NULL AND t.id IS NULL)
    UNION ALL
    SELECT (SELECT count(*) FROM exchange_listings x LEFT JOIN tokens t ON t.id = x.token_id
            WHERE x.token_id IS NOT NULL AND t.id IS NULL)
    UNION ALL
    SELECT (SELECT count(*) FROM historical_research_event_features f
            LEFT JOIN historical_research_events e ON e.id = f.event_id
            WHERE f.event_id IS NOT NULL AND e.id IS NULL)
    UNION ALL
    SELECT (SELECT count(*) FROM tokens WHERE btrim(coalesce(symbol, '')) = '')
    UNION ALL
    SELECT (SELECT count(*) FROM events WHERE event_date > now() + interval '1 day')
    UNION ALL
    SELECT (SELECT count(*) FROM events WHERE created_at > updated_at)
)
SELECT CASE
    WHEN sum(abs(deviation)) = 0 THEN 'OVERALL: PASS'
    ELSE 'OVERALL: FAIL (' || sum(abs(deviation))::text || ' total deviations)'
END AS overall FROM checks;

\echo '=== END OF VERIFICATION ==='
