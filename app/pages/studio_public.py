"""Read-only public generator. Do not open studio storage or access owner settings."""
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError
from studio.data import game_label, ET
from studio.service import GAME, TEAM, TOP, load, render, started
from utils.db import get_engine, read_df


@st.cache_data(ttl=300, max_entries=4, show_spinner=False)
def full_schedule_forecasts(season):
    return load(get_engine(), int(season), live=False)


def main():
    st.title("Instagram Content Studio")
    st.caption(
        "Create a 1080 × 1350 graphic or carousel from BG Analytics forecasts. Downloads are for this session only."
    )
    kind = st.radio("Template", [TOP, TEAM, GAME], horizontal=True)
    try:
        seasons = read_df(
            """
            SELECT DISTINCT season FROM public.team_rating_runs
            WHERE status='success' AND run_type IN ('manual','nightly')
            ORDER BY season DESC
        """
        )["season"].tolist()
        if not seasons:
            st.info("No completed power ratings are available yet.")
            return
        season = st.selectbox("Season", seasons)
        with st.spinner("Loading model results…"):
            data = full_schedule_forecasts(season)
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
    if kind == TEAM:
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
        now = datetime.now(ET)
        games = {
            gid: f"{game_label(g)} · {g['away']} vs {g['home']}"
            for gid, g in data["games"].items()
            if not g["final"]
            and not started(g, now)
            and g["prob"] is not None
            and g["spread"] is not None
        }
        if not games:
            st.info(
                "No upcoming matchups with a completed forecast. Try another season."
            )
            return
        key = st.selectbox("Matchup", list(games), format_func=games.get)
        network = st.text_input(
            "TV network (optional)", max_chars=32, placeholder="TV TBD"
        )
    selection = (kind, season, key, network, data["as_of"])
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
