"""Verify the CFBD CSV columns, signs, and upcoming-game eligibility."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from utils.cfbd_pickem import cfbd_pickem_export
from utils.forecast_defaults import DEFAULT_GAME_MODEL


NOW = pd.Timestamp("2026-12-13T16:00:00Z")


def game(game_id, **changes):
    return {
        "game_id": game_id,
        "hometeam": "Clemson",
        "awayteam": "South Carolina",
        "startdate": "2026-12-20T16:00:00Z",
        "starttimetbd": False,
        "completed": False,
        "notes": None,
        "model_version": DEFAULT_GAME_MODEL,
        "forecast_run_type": "nightly",
        "predicted_home_margin": 6.125,
        **changes,
    }


def test_csv_matches_cfbd_import_order_and_spread_sign():
    schedule = pd.DataFrame([
        game("400000003", predicted_home_margin=0.0),
        game("400000002", predicted_home_margin=-3.25, forecast_run_type="manual"),
        game("400000001"),
    ])
    picks = cfbd_pickem_export(schedule, now=NOW)

    assert picks.to_csv(index=False, lineterminator="\n") == (
        "id,home,away,predicted\n"
        "400000001,Clemson,South Carolina,-6.125\n"
        "400000002,Clemson,South Carolina,3.25\n"
        "400000003,Clemson,South Carolina,0.0\n"
    )


def test_export_omits_unavailable_or_unusable_picks():
    schedule = pd.DataFrame([
        game("1", startdate="2026-12-13T16:00:00Z"),
        game("2", completed=True),
        game("3", starttimetbd=True),
        game("4", notes=" Game canceled: weather"),
        game("5", startdate=None),
        game("6", predicted_home_margin=None),
        game("7", predicted_home_margin=float("inf")),
        game("8", model_version="legacy"),
        game("9", forecast_run_type="backfill"),
        game("invalid"),
        game("10"),
        game("10"),
    ])

    assert cfbd_pickem_export(schedule, now=NOW)["id"].tolist() == ["10"]
    assert cfbd_pickem_export(pd.DataFrame(), now=NOW).empty
