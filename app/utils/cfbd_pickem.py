"""Build the CSV that CFBD Model Pick'em accepts in its Current Picks dialog."""

import numpy as np
import pandas as pd

from utils.forecast_defaults import DEFAULT_GAME_MODEL


CSV_COLUMNS = ["id", "home", "away", "predicted"]


def cfbd_pickem_export(schedule: pd.DataFrame, *, now: pd.Timestamp) -> pd.DataFrame:
    """Export upcoming FBS matchups from the season's joined schedule and forecasts."""
    required = {"game_id", "hometeam", "awayteam", "startdate", "completed",
                "model_version", "predicted_home_margin"}
    if not required.issubset(schedule.columns):
        return pd.DataFrame(columns=CSV_COLUMNS)

    kickoff = pd.to_datetime(schedule["startdate"], errors="coerce", utc=True)
    margin = pd.to_numeric(schedule["predicted_home_margin"], errors="coerce")
    game_ids = schedule["game_id"].astype("string")
    eligible = (
        kickoff.gt(now)
        & ~schedule["completed"].eq(True).fillna(False)
        & schedule["model_version"].eq(DEFAULT_GAME_MODEL)
        & np.isfinite(margin)
        & game_ids.str.fullmatch(r"[1-9][0-9]*", na=False)
    )
    if "starttimetbd" in schedule:
        eligible &= ~schedule["starttimetbd"].eq(True).fillna(False)
    if "notes" in schedule:
        eligible &= ~schedule["notes"].astype("string").str.strip().str.match(
            r"^(game )?cancel(l)?ed([ .:-]|$)", case=False, na=False
        )
    if "forecast_run_type" in schedule:
        eligible &= schedule["forecast_run_type"].isin(["manual", "nightly"])

    # CFBD expects a negative spread for a home favorite.
    spread = -margin
    picks = pd.DataFrame({
        "id": game_ids,
        "home": schedule["hometeam"].str.replace(",", "", regex=False),
        "away": schedule["awayteam"].str.replace(",", "", regex=False),
        "predicted": spread.mask(spread.eq(0), 0.0),
        "kickoff": kickoff,
    })
    return picks.loc[eligible].sort_values(["kickoff", "id"]).drop_duplicates("id")[CSV_COLUMNS]
