"""Owner-only workspace. Never import this page from the public dashboard."""
from datetime import date, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile
import streamlit as st
from studio.access import authorized

if not authorized():
    st.stop()

import pandas as pd
import requests
from sqlalchemy import create_engine, select
from studio import store
from studio.data import game_label, ET, media
from studio.service import forecast_available, load, options, generate, TOP, TEAM, GAME, RULES, FLAGS


@st.cache_resource
def studio_engine():
    from utils.db import _get_db_url

    url = st.secrets["studio"].get("database_url") or _get_db_url()
    return store.init(create_engine(url, pool_pre_ping=True))


def metadata_table(rows, columns, key):
    return (
        st.data_editor(
            pd.DataFrame(rows, columns=columns),
            num_rows="dynamic",
            hide_index=True,
            key=key,
            width="stretch",
        )
        .fillna("")
        .to_dict("records")
    )


def workspace(engine):
    now = datetime.now(ET)
    config = store.get(engine, "config", {})
    history = store.history(engine)
    latest = {}
    for row in history:
        latest.setdefault(row["slot"], row["id"])
    st.title("Instagram Content Studio")
    st.caption(
        "Private drafts • Publishing and collaborator invitations stay in Instagram."
    )
    a, b, c = st.columns(3)
    for col, state in zip([a, b, c], ["Draft", "Approved", "Published"]):
        col.metric(
            state,
            sum(
                x["status"] == state
                and (state == "Published" or latest[x["slot"]] == x["id"])
                for x in history
            ),
        )
    view = st.radio(
        "Workspace",
        [
            "Generate",
            "Review queue",
            "Calendar & rules",
            "Partners & TV",
            "Performance",
            "Run history",
        ],
        horizontal=True,
    )
    if view == "Review queue":
        archived = st.toggle("Include older versions and published posts")
        choices = {
            x["id"]: x
            for x in history
            if archived or (x["status"] != "Published" and latest[x["slot"]] == x["id"])
        }
        if not choices:
            st.info(
                "No drafts in this view. Generate a post or include older versions."
            )
            return
        id = st.selectbox(
            "Post",
            list(choices),
            format_func=lambda i: f"{choices[i]['status']} · {choices[i]['slot']} · v{i}",
        )
        row = store.fetch(engine, id)
        if latest[row["slot"]] != id:
            st.warning(
                "Newer version available. Check the latest forecast before posting."
            )
        st.caption(f"Created {row['created']} • {row['status']}")
        with st.expander("Model versions and timestamps"):
            st.json(row["source"])
        with ZipFile(BytesIO(row["archive"])) as z:
            cols = st.columns(max(2, len(z.namelist())))
            for col, file in zip(cols, z.namelist()):
                with col:
                    pic = z.read(file)
                    st.image(pic, width="stretch")
                    st.download_button(file, pic, file, "image/png")
        st.download_button(
            "Download slide pack", row["archive"], f"BG-{id}.zip", "application/zip"
        )
        with st.form(f"edit-{id}"):
            caption = st.text_area("Caption", row["caption"], height=130)
            partners = st.text_input("Suggested collaborators", row["partners"])
            status = st.selectbox(
                "Review status",
                ["Draft", "Approved", "Published"],
                index=["Draft", "Approved", "Published"].index(row["status"]),
            )
            st.caption("Mark Published only after you publish manually.")
            if st.form_submit_button("Save changes"):
                store.revise(
                    engine, id, caption=caption, partners=partners, status=status
                )
                st.rerun()
        st.code(row["caption"], language=None)
        return
    if view == "Partners & TV":
        st.subheader("Fan page partners")
        pairs = metadata_table(
            list(config.get("partners", {}).items()),
            ["Dashboard team name", "Instagram handle"],
            "partners",
        )
        st.subheader("Rivalries")
        rivals = metadata_table(
            config.get("rivals", []), ["Team A", "Team B"], "rivals"
        )
        st.subheader("TV overrides")
        tv = metadata_table(
            list(config.get("tv", {}).items()), ["Game ID", "Network"], "networks"
        )
        if st.button("Save partners, rivalries and networks"):

            def clean(items):
                return [
                    [str(v).strip() for v in x.values()]
                    for x in items
                    if all(str(v).strip() for v in x.values())
                ]

            config.update(
                partners=dict(clean(pairs)), rivals=clean(rivals), tv=dict(clean(tv))
            )
            store.put(engine, "config", config)
            st.success("Saved")
        return
    if view == "Run history":
        with engine.connect() as conn:
            for r in conn.execute(
                select(store.jobs).order_by(store.jobs.c.id.desc()).limit(30)
            ).mappings():
                with st.expander(f"{r['created']} • {r['trigger']}"):
                    st.json(r["report"])
        return
    if view == "Performance":
        counts = store.get(engine, "followers", {})
        with st.form("followers"):
            day = st.date_input("Instagram snapshot date", now.date())
            total = st.number_input("Followers", min_value=0, value=None, step=1)
            if st.form_submit_button("Record follower count") and total is not None:
                counts[str(day)] = total
                store.put(engine, "followers", counts)
        if counts:
            latest_day = max(counts)
            st.metric(
                "Followers on " + latest_day,
                counts[latest_day],
                counts[latest_day] - 4168,
            )
            st.progress(
                min(1.0, counts[latest_day] / 10000), text="Goal · 10,000 followers"
            )
            if len(counts) > 1:
                st.line_chart(pd.Series(counts, name="Followers").sort_index())

        posts = {r["id"]: r for r in history if r["status"] == "Published"}
        if not posts:
            st.info("Mark posts published to record their seven-day results.")
            return
        id = st.selectbox(
            "Published post",
            list(posts),
            format_func=lambda i: posts[i]["slot"] + f" · v{i}",
        )
        m = posts[id]["metrics"]
        with st.form(f"metrics-{id}"):
            new = {
                k: st.number_input(k, 0, value=m.get(k), step=1)
                for k in [
                    "Views",
                    "Viewers",
                    "Follows",
                    "Shares",
                    "Saves",
                    "Minutes spent",
                ]
            }
            new["Partner accepted"] = st.checkbox(
                "Partner accepted", m.get("Partner accepted", False)
            )
            new["Notes"] = st.text_input(
                "Publish date, invitation timing and notes", m.get("Notes", "")
            )
            if st.form_submit_button("Save seven-day results"):
                store.revise(engine, id, metrics=new)
                st.rerun()
        frame = pd.DataFrame(
            [
                {"Post": r["slot"], "Partners": r["partners"], **r["metrics"]}
                for r in posts.values()
                if r["metrics"]
            ]
        )
        if len(frame):
            frame["Follows per 10K views"] = (
                10000
                * pd.to_numeric(frame.Follows)
                / pd.to_numeric(frame.Views).replace(0, float("nan"))
            )
            st.dataframe(frame, hide_index=True)
            st.dataframe(
                frame.groupby("Partners")[
                    ["Viewers", "Follows", "Follows per 10K views"]
                ].median(numeric_only=True)
            )
            st.download_button(
                "Export results", frame.to_csv(index=False), "performance.csv"
            )
        return

    if (
        view == "Calendar & rules"
        and config.get("enabled")
        and st.button("Pause all automated generation")
    ):
        config["enabled"] = False
        store.put(engine, "config", config)
        st.rerun()
    season = st.number_input(
        "Season", 2000, 2100, int(config.get("season", now.year)), step=1
    )
    day = compare_day = None
    research = False
    if view == "Generate" and st.toggle("Historical date"):
        first = date(season, 1, 1)
        last = min(now.date(), date(season + 1, 2, 28))
        if last < first:
            st.info("Choose a season that has already started.")
            return
        day = st.date_input("Forecast date (Eastern)", last, min_value=first, max_value=last, key=f"admin_date_{season}")
        if st.checkbox("Compare power rankings with another date", value=True):
            compare_day = st.date_input(
                "Compare with date", max(first, day - timedelta(days=7)),
                min_value=first, max_value=last, key=f"admin_comparison_{season}",
            )
        research = st.checkbox("Use Ridge research backfill for matchup forecasts")
    source_key = (season, day, compare_day, research)
    historical_options = dict(day=day, compare_day=compare_day, research=research) if day else {}
    if st.button("Refresh source data"):
        st.session_state.pop("studio_source_key", None)
    if st.session_state.get("studio_source_key") != source_key:
        with st.spinner("Reading completed model runs…"):
            st.session_state.studio_data = load(engine, season, **historical_options)
            st.session_state.studio_source_key = source_key
    data = st.session_state.studio_data
    with st.expander("Loaded snapshots"):
        st.json(data["sources"])
    teams = sorted(n for n, t in data["teams"].items() if t["rank"])
    games = {
        k: f"{g['away']} vs {g['home']} · {game_label(g)} · ID {k}"
        for k, g in data["games"].items()
        if (day and forecast_available(data, g)) or (not day and not g["final"])
    }
    if view == "Calendar & rules":
        st.caption(
            "Automatic selections combine all matching rules. Manual requests bypass these filters."
        )
        rules = {}
        old = config.get("rules", {})
        a, b = st.columns(2)
        with a:
            for flag in FLAGS:
                if st.checkbox(flag, bool(old.get(flag))):
                    rules[flag] = True
            config["days"] = st.slider(
                "Look ahead (days)", 1, 60, config.get("days", 7)
            )
            config["teams"] = st.multiselect(
                "Always prepare outlooks",
                teams,
                [t for t in config.get("teams", []) if t in teams],
            )
            config["games"] = st.multiselect(
                "Always prepare games",
                list(games),
                [i for i in config.get("games", []) if i in games],
                format_func=games.get,
            )
        with b:
            for name, default in RULES.items():
                if st.checkbox(name, name in old):
                    rules[name] = st.number_input(
                        "Threshold for " + name,
                        1,
                        50 if "%" in name else 150,
                        old.get(name, default),
                    )
        config.update(season=season, rules=rules)
        st.subheader("Recurring calendar • Eastern time")
        st.caption(
            "The worker checks hourly. Scheduled runs use the first available check after the requested hour."
        )
        calendar = st.data_editor(
            pd.DataFrame(
                config.get("calendar", []), columns=["day", "hour", "template"]
            ),
            num_rows="dynamic",
            hide_index=True,
            column_config={
                "day": st.column_config.SelectboxColumn(
                    options="Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
                    required=True,
                ),
                "hour": st.column_config.NumberColumn(
                    min_value=0, max_value=23, step=1, required=True
                ),
                "template": st.column_config.SelectboxColumn(
                    options=[TOP, TEAM, GAME], required=True
                ),
            },
            key="calendar",
        )
        config["calendar"] = [
            dict(day=r.day, hour=int(r.hour), template=r.template)
            for r in calendar.dropna().itertuples()
        ]
        config["refresh"] = st.checkbox(
            "Generate when successful model versions change",
            config.get("refresh", True),
        )
        config["enabled"] = st.checkbox(
            "Enable automated drafts (requires configured worker)",
            config.get("enabled", False),
        )
        st.dataframe(
            pd.DataFrame(
                options(data, config, now), columns=["Template", "Team / Game ID"]
            )
        )
        if st.button("Save rules and calendar"):
            store.put(engine, "config", config)
            st.success("Preferences saved")
        return

    kind = st.selectbox("Template", [TOP, TEAM, GAME, "All matching rules"])
    if kind == TOP:
        items = [(TOP, "FBS")] if not day or (data["has_ratings"] and (not compare_day or data["has_comparison"])) else []
        if not items:
            st.info("A saved power ranking is required on or before each selected date.")
    elif kind == TEAM:
        available = [n for n in teams if not day or data["teams"][n].get("sim")]
        items = [(TEAM, n) for n in st.multiselect("Teams", available)]
    elif kind == GAME:
        items = [
            (GAME, k)
            for k in st.multiselect("Games", list(games), format_func=games.get)
        ]
    else:
        items = options(data, config, datetime.fromisoformat(data["as_of"]))
    st.caption(f"{len(items)} posts selected • identical drafts are reused.")
    if items:
        st.dataframe(
            pd.DataFrame(items, columns=["Template", "Team / Game ID"]), hide_index=True
        )
    if st.button("Generate drafts", disabled=not items, type="primary"):
        with st.spinner("Preparing graphics…"):
            data = load(engine, season, **historical_options)
            st.session_state.studio_data = data
            key = st.secrets["studio"].get("cfbd_api_key")
            if not day and any(k == GAME for k, _ in items):
                try:
                    config["tv"] = {**media(season, key), **config.get("tv", {})}
                except (requests.RequestException, KeyError, TypeError, ValueError):
                    st.warning("TV lookup failed. Using overrides or TBD.")
            st.json(generate(engine, data, config, items))
            st.info("Open Review queue to inspect and download your slides.")


try:
    workspace(studio_engine())
except Exception as exc:
    st.error(
        f"Studio unavailable ({type(exc).__name__}). Check the database connection, schema, and completed runs. Public pages are unaffected."
    )
    if isinstance(exc, ValueError) and str(exc).startswith(
        ("No successful ratings", "Latest ")
    ):
        st.info(str(exc))
