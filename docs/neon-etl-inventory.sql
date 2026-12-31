-- Run in the College Football PostgreSQL database, and separately for Studio
-- when it uses a different connection. Each result set is read-only.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

-- Relation inventory. Row counts are estimates and scan counts are advisory.
SELECT n.nspname AS schema_name,
       c.relname AS relation_name,
       CASE c.relkind
           WHEN 'r' THEN 'table'
           WHEN 'p' THEN 'partitioned table'
           WHEN 'v' THEN 'view'
           WHEN 'm' THEN 'materialized view'
           WHEN 'f' THEN 'foreign table'
       END AS relation_type,
       c.relispartition AS is_partition,
       pg_total_relation_size(c.oid) AS total_bytes,
       s.n_live_tup AS estimated_rows,
       s.seq_scan,
       s.idx_scan,
       s.last_analyze,
       s.last_autoanalyze,
       d.stats_reset AS database_stats_reset
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
LEFT JOIN pg_stat_database d ON d.datname = current_database()
WHERE n.nspname NOT IN ('information_schema', 'pg_catalog')
  AND n.nspname !~ '^pg_'
  AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
ORDER BY n.nspname, c.relname;

-- View dependencies, including materialized views, and inbound foreign keys.
SELECT DISTINCT format('%I.%I', src_ns.nspname, src.relname) AS referenced_relation,
       format('%I.%I', dst_ns.nspname, dst.relname) AS dependent_relation,
       'view' AS relationship
FROM pg_depend dep
JOIN pg_class src ON src.oid = dep.refobjid
JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace
JOIN pg_rewrite rw ON rw.oid = dep.objid
JOIN pg_class dst ON dst.oid = rw.ev_class
JOIN pg_namespace dst_ns ON dst_ns.oid = dst.relnamespace
WHERE dep.refclassid = 'pg_class'::regclass
  AND dep.classid = 'pg_rewrite'::regclass
  AND src_ns.nspname NOT IN ('information_schema', 'pg_catalog')
  AND src_ns.nspname !~ '^pg_'
  AND src.oid <> dst.oid
  AND dst.relkind IN ('v', 'm')
UNION
SELECT format('%I.%I', src_ns.nspname, src.relname),
       format('%I.%I', dst_ns.nspname, dst.relname),
       format('foreign key %I', con.conname)
FROM pg_constraint con
JOIN pg_class src ON src.oid = con.confrelid
JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace
JOIN pg_class dst ON dst.oid = con.conrelid
JOIN pg_namespace dst_ns ON dst_ns.oid = dst.relnamespace
WHERE con.contype = 'f'
  AND src_ns.nspname NOT IN ('information_schema', 'pg_catalog')
  AND src_ns.nspname !~ '^pg_'
ORDER BY 1, 2, 3;

-- User triggers and their functions. Inspect function SQL and any scheduled
-- database jobs separately for references assembled dynamically.
SELECT n.nspname AS schema_name,
       c.relname AS relation_name,
       t.tgname AS trigger_name,
       t.tgenabled AS enabled_code,
       t.tgfoid::regprocedure AS trigger_function
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE NOT t.tgisinternal
  AND n.nspname NOT IN ('information_schema', 'pg_catalog')
  AND n.nspname !~ '^pg_'
ORDER BY 1, 2, 3;

COMMIT;

-- Forecast checks below assume the forecast tables exist. Run separately
-- from the inventory if inspecting a database dedicated to Studio.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

SELECT season, model_version, run_type, status,
       count(*) AS run_count,
       max(completed_at) AS most_recent_completion,
       sum(inserted_row_count) AS recorded_rows_inserted
FROM public.game_prediction_runs
GROUP BY season, model_version, run_type, status
ORDER BY season DESC, model_version, run_type, status;

-- Existing Ridge coverage by provenance and classification. Counts distinguish
-- distinct games from repeated historical snapshots.
SELECT r.season, r.run_type, p.prediction_type,
       count(DISTINCT p.gameid) AS distinct_games,
       count(*) AS snapshot_rows,
       min(r.run_date) AS earliest_run_date,
       max(r.run_date) AS latest_run_date,
       count(*) FILTER (
           WHERE p.homespread IS NULL OR p.homewinprob IS NULL
       ) AS rows_missing_a_forecast
FROM public.game_prediction_runs r
JOIN public.game_predictions_full p
  ON p.game_prediction_run_id = r.game_prediction_run_id
 AND p.season = r.season
WHERE r.status = 'success'
  AND (p.model_version = 'BG.2027.Ridge'
       OR (r.model_version = 'BG.2027.Ridge' AND LOWER(p.prediction_type) = 'fcs'))
GROUP BY r.season, r.run_type, p.prediction_type
ORDER BY r.season DESC, r.run_type, p.prediction_type;

-- Discover upcoming eligible games missing a usable saved Ridge run.
-- FCS rows can carry a legacy detail version inside the Ridge run.
SELECT g.season, g.week, g.id, g.startdate, g.hometeam, g.awayteam
FROM public.game_data g
WHERE g.completed IS NOT TRUE
  AND g.startdate > current_timestamp
  AND LOWER(TRIM(g.homeclassification)) IN ('fbs', 'fcs')
  AND LOWER(TRIM(g.awayclassification)) IN ('fbs', 'fcs')
  AND 'fbs' IN (LOWER(TRIM(g.homeclassification)), LOWER(TRIM(g.awayclassification)))
  AND NOT EXISTS (
      SELECT 1
      FROM public.game_predictions_full p
      JOIN public.game_prediction_runs r
        ON r.game_prediction_run_id = p.game_prediction_run_id
       AND r.season = p.season
      WHERE p.season = g.season
        AND p.gameid = g.id::text
        AND r.status = 'success'
        AND r.run_type IN ('nightly', 'manual')
        AND GREATEST(r.completed_at, r.created_at, p.created_at) < g.startdate
        AND (p.model_version = 'BG.2027.Ridge'
             OR (r.model_version = 'BG.2027.Ridge' AND LOWER(p.prediction_type) = 'fcs'))
        AND p.homespread IS NOT NULL
        AND p.homewinprob IS NOT NULL
  )
ORDER BY g.startdate, g.id;

COMMIT;
