"""Shared preference and eligibility rules for the main game forecast."""

DEFAULT_GAME_MODEL = "BG.2027.Ridge"


def model_preference_sql(column: str, *, derived: bool = False) -> str:
    """Order a known SQL column by version before applying recency."""
    version_match = f"{column} = '{DEFAULT_GAME_MODEL}'"
    if derived:
        suffix = f"+{DEFAULT_GAME_MODEL}"
        version_match += f" OR RIGHT({column}, {len(suffix)}) = '{suffix}'"
    return f"CASE WHEN {version_match} THEN 0 ELSE 1 END"


def game_prediction_cte(table_sql, run_columns, prediction_columns, row_order=""):
    """Pick a complete forecast row per game, preserving saved/backfill provenance."""
    statuses = (
        "AND LOWER(COALESCE(r.status, 'success')) IN ('success', 'succeeded', 'complete', 'completed')"
        if "status" in run_columns else ""
    )
    timestamps = [
        f'r."{col}"' for col in ("completed_at", "created_at") if col in run_columns
    ]
    if "created_at" in prediction_columns:
        timestamps.append('p."created_at"')
    actual_time = "GREATEST(" + ", ".join(timestamps) + ")" if timestamps else "NULL"
    live_eligible = (
        f"(g.startdate IS NULL OR ({actual_time} IS NOT NULL AND {actual_time} < g.startdate))"
        if timestamps else "TRUE"
    )
    kind = "COALESCE(LOWER(r.run_type), 'nightly')" if "run_type" in run_columns else "'nightly'"
    research = (
        f"({kind} = 'backfill' AND g.completed IS TRUE AND "
        "(r.run_date::timestamp AT TIME ZONE 'America/New_York') < g.startdate)"
        if {"run_type", "run_date"}.issubset(run_columns) else "FALSE"
    )
    priority = []
    if "model_version" in prediction_columns:
        priority.append(f"p.model_version = '{DEFAULT_GAME_MODEL}'")
    if "model_version" in run_columns and "prediction_type" in prediction_columns:
        priority.append(
            f"(r.model_version = '{DEFAULT_GAME_MODEL}' AND LOWER(p.prediction_type) = 'fcs')"
        )
    model_order = (
        "CASE WHEN " + " OR ".join(priority) + " THEN 0 ELSE 1 END, " if priority else ""
    )
    return f"""
        WITH latest_predictions AS (
            SELECT DISTINCT ON (p.gameid)
                p.*, {kind} AS forecast_run_type
            FROM {table_sql} p
            JOIN public.game_prediction_runs r
              ON p.game_prediction_run_id = r.game_prediction_run_id AND p.season = r.season
            JOIN public.game_data g ON p.gameid = g.id::text AND g.season = r.season
            WHERE r.season = :season
              {statuses}
              AND (({kind} IN ('nightly', 'manual') AND {live_eligible}) OR {research})
            ORDER BY p.gameid, {model_order}
                     CASE WHEN {kind} = 'backfill' THEN 1 ELSE 0 END,
                     {actual_time if timestamps else 'r.game_prediction_run_id'} DESC NULLS LAST,
                     r.game_prediction_run_id DESC{row_order}
        )
    """
