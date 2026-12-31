"""Read-only public generator. Do not open studio storage or access owner settings."""
from datetime import date, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError
from studio.data import game_label, ET
from studio.service import GAME, TEAM, TOP, forecast_available, load, render
from utils.db import get_engine, read_df


@st.cache_data(ttl=300, max_entries=4, show_spinner=False)
def full_schedule_forecasts(season, day=None, compare_day=None, research=False):
    return load(get_engine(), int(season), live=False, day=day, compare_day=compare_day, research=research)


def main():
    st.title("Instagram Content Studio")
    st.caption(
        "Create a 1080 × 1350 graphic or carousel from BG Analytics forecasts. Downloads are for this session only."
    )
    kind = st.radio("Template", [TOP, TEAM, GAME], horizontal=True)
    historical = st.toggle("Historical date")
    today = datetime.now(ET).date()
    try:
        seasons = read_df(
            """
            SELECT DISTINCT season FROM public.game_prediction_runs
            WHERE status='success' AND
                  (:historical OR run_type IN ('manual','nightly'))
            ORDER BY season DESC
            """,
            {"historical": historical and kind == GAME},
        )["season"].tolist()
        if not seasons:
            st.info("No completed power ratings are available yet.")
            return
        season = st.selectbox("Season", seasons)
        day = compare_day = None
        research = False
        if historical:
            first = date(season, 1, 1)
            last = min(today, date(season + 1, 2, 28))
            day = st.date_input("Forecast date (Eastern)", last, min_value=first, max_value=last, key=f"public_date_{season}")
            if kind == TOP:
                compare_day = st.date_input(
                    "Compare with date", max(first, day - timedelta(days=7)),
                    min_value=first, max_value=last, key=f"public_comparison_{season}",
                )
            if kind == GAME:
                research = st.radio("Forecast source", ["Recorded forecasts", "Ridge research backfill"]) == "Ridge research backfill"
        with st.spinner("Loading model results…"):
            data = full_schedule_forecasts(season, day, compare_day, research)
    except (
        SQLAlchemyError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        import traceback

        frames = [
            f
            for f in traceback.extract_tb(exc.__traceback__)
            if f.filename.endswith(("data.py", "service.py", "studio_public.py"))
        ]
        code = (
            getattr(getattr(exc, "orig", None), "sqlstate", None) or type(exc).__name__
        )
        location = " / ".join(str(f.lineno) for f in frames[-3:])
        st.warning(
            f"Forecasts are unavailable. Please try again later. Reference {code} · {location}"
        )
        return

    key = "FBS"
    network = ""
    if historical and kind == TOP:
        if not data["has_ratings"] or not data["has_comparison"]:
            st.info("A saved power ranking is required on or before both selected dates.")
            return
        st.caption(f"Rank movement compares {day:%b %d, %Y} with {compare_day:%b %d, %Y}.")
    if kind == TEAM:
        if historical:
            st.caption("Results use the selected date. Season-to-date advanced-stat ranks are unavailable in the history.")
        names = sorted(
            name for name, t in data["teams"].items() if t.get("sim") and t["rank"]
        )
        if not names:
            st.info(
                "No team projections available for this season. Try another season."
            )
            return
        key = st.selectbox("Team", names)
    if kind == GAME:
        all_games = {
            gid: f"{game_label(g)} · {g['away']} vs {g['home']}"
            for gid, g in data["games"].items()
            if historical or forecast_available(data, g)
        }
        if not all_games:
            st.info(
                "No matchups are available for this selection."
            )
            return
        key = st.selectbox("Matchup", list(all_games), format_func=all_games.get, key=f"public_matchup_{season}_{historical}")
        game = data["games"][key]
        if historical:
            if not forecast_available(data, game):
                st.info("No pregame forecast for this matchup and source on the selected date. Choose a date on or before kickoff.")
                return
            forecast_at = game["forecast_at"].astimezone(ET)
            st.caption(f"{game['forecast_model']} · {'Reconstructed' if research else 'Recorded'} {forecast_at:%b %d, %Y}")
        network = st.text_input(
            "TV network (optional)", max_chars=32, placeholder="TV TBD"
        )
    selection = (kind, season, key, network, day, compare_day, research, data["as_of"])
    if st.button("Generate graphics", type="primary"):
        with st.spinner("Rendering slides…"):
            try:
                pics, caption, _ = render(data, kind, key, {"tv": {key: network}})
            except (ValueError, KeyError, TypeError, ArithmeticError):
                st.warning(
                    "The selected forecast is incomplete. Try another team, matchup or season."
                )
                return
            st.session_state.public_artwork = (selection, pics, caption)
    result = st.session_state.get("public_artwork")
    if not result or result[0] != selection:
        return
    _, pics, caption = result
    prefix = f"BG-{season}-{kind}-{key}".replace(" ", "-").replace("/", "-")
    if day:
        prefix += f"-{day}" + (f"-vs-{compare_day}" if compare_day else "")
    cols = st.columns(max(2, len(pics)))
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for i, pic in enumerate(pics):
            file = f"{prefix}-{i+1:02}.png"
            archive.writestr(file, pic)
            with cols[i]:
                st.image(pic, width="stretch")
                st.download_button(
                    f"Download slide {i+1}", pic, file, "image/png", on_click="ignore"
                )
    if len(pics) > 1:
        st.download_button(
            "Download all slides",
            buf.getvalue(),
            prefix + ".zip",
            "application/zip",
            on_click="ignore",
        )
    st.subheader("Suggested caption")
    st.code(caption, language=None)


main()
