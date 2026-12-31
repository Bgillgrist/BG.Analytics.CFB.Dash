"""Build plain, reproducible studio inputs from saved model runs."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import text
from utils.forecast_defaults import model_preference_sql
import requests

ET = ZoneInfo("America/New_York")
METRICS = ("ppa", "successrate", "explosiveness")


def date_cutoff(day, now):
    """Use the end of a past Eastern date and the current time for today."""
    return min(datetime.combine(day + timedelta(days=1), datetime.min.time(), ET), now)


def rows(conn, sql, **params):
    return [dict(row) for row in conn.execute(text(sql), params).mappings()]


def by_team(items):
    return {r["team"]: r for r in items}


def ranks(items, key, lower=False):
    ordered = sorted((r[key], r["team"]) for r in items if r.get(key) is not None)
    if not lower:
        ordered.reverse()
    result = {}
    for i, (value, team) in enumerate(ordered):
        if not i or value != ordered[i - 1][0]:
            rank = i + 1
        result[team] = rank
    return result


def game_label(game):
    return "Postseason" if game.get("postseason") else f"Week {game['week']}"


def win_target(team, conference):
    if team.strip().casefold() in {"notre dame", "notre dame fighting irish"}:
        return 10
    return (
        8
        if conference.strip().casefold()
        in {
            "sec",
            "acc",
            "big ten",
            "big 10",
            "big 12",
            "big twelve",
            "southeastern",
            "atlantic coast",
        }
        else 10
    )


def team_assets(records):
    assets = {}
    for row in records:
        fields = {k.lower().replace("_", ""): v for k, v in row.items()}
        team_id = fields.get("id") or fields.get("teamid")
        item = dict(
            ESPN=f"https://a.espncdn.com/i/teamlogos/ncaa/500/{team_id}.png"
            if str(team_id).isdigit()
            else None,
            Color=fields.get("color"),
            Logo=fields.get("logo") or fields.get("logourl"),
            Logo_Dark=fields.get("logodark") or fields.get("darklogo"),
            Abbreviation=fields.get("abbreviation"),
            Conference=fields.get("conference"),
        )
        if team_id is not None:
            assets[str(team_id)] = item
        for key in ("school", "cfbname", "team"):
            if fields.get(key):
                assets[fields[key].strip().casefold()] = item
    return assets


def summarize(row, target=8):
    dist = [row.get(f"probability_{i}_wins") for i in range(14)]
    if dist[1] is None:
        dist[1] = row.get("probability_1_win")
    if any(v is None or not 0 <= v <= 1 for v in dist) or abs(sum(dist) - 1) > 0.001:
        raise ValueError("Missing or incomplete season win distribution")
    n = round(row["projected_wins"] + row["projected_losses"])
    wins = dist.index(max(dist))
    if wins > n or not 1 <= n <= 13:
        raise ValueError("Invalid season length")
    return dict(
        record=f"{wins}–{n-wins}",
        expected=sum(i * v for i, v in enumerate(dist)),
        target=target,
        probability=sum(dist[target:]),
        title=row.get("conference_champion_prob")
        if row.get("conference") and "independent" not in row["conference"].lower()
        else None,
        dist=dist[: n + 1],
    )


def snapshot(conn, season, start, end, live=False, *, historical=False, ratings_only=False):
    # Use separate successful versions: unchanged ETL runs may be marked duplicate.
    out = {}
    for kind, table in [
        ("team_rating", "team_ratings"),
        ("season_prediction", "season_predictions_full"),
        ("game_prediction", "game_predictions_full"),
    ]:
        if (historical and kind == "game_prediction") or (ratings_only and kind != "team_rating"):
            continue
        rid = kind + "_run_id"
        if live:
            status = rows(
                conn,
                f"""SELECT status FROM public.{kind}_runs
                WHERE season=:season AND run_type IN ('manual','nightly')
                ORDER BY created_at DESC LIMIT 1""",
                season=season,
            )
            if status and status[0]["status"] not in ("success", "duplicate"):
                raise ValueError(
                    f"Latest {kind} job is incomplete. Retry after a successful update."
                )
        priority = "" if historical else model_preference_sql("model_version", derived=True) + ", "
        found = rows(
            conn,
            f"""SELECT {rid},model_version,completed_at FROM public.{kind}_runs
            WHERE season=:season AND status='success' AND run_type IN ('manual','nightly')
            AND completed_at < :end AND completed_at >= :start
            ORDER BY {priority}completed_at DESC, {rid} DESC LIMIT 1""",
            season=season,
            start=start,
            end=end,
        )
        if not found:
            continue
        run = found[0]
        out[kind] = rows(
            conn, f"SELECT * FROM public.{table} WHERE {rid}=:rid", rid=run[rid]
        )
        out[kind + "_source"] = (
            str(run["model_version"])
            + " / "
            + str(run["completed_at"])
            + " / "
            + str(run[rid])
        )
    return out


def historical_forecasts(conn, season, cutoff, research=False):
    return rows(
        conn,
        """WITH eligible AS (
            SELECT p.gameid, p.home_team, p.away_team, p.homewinprob,
                   p.homespread, p.model_version, r.run_type,
                   CASE WHEN r.run_type = 'backfill'
                        THEN r.run_date::timestamp AT TIME ZONE 'America/New_York'
                        ELSE r.completed_at END AS forecast_at,
                   r.game_prediction_run_id
            FROM public.game_predictions_full p
            JOIN public.game_prediction_runs r USING (game_prediction_run_id)
            JOIN public.game_data g ON g.id::text = p.gameid AND g.season = p.season
            WHERE r.season = :season AND p.season = :season AND r.status = 'success'
              AND g.startdate IS NOT NULL
              AND (CASE WHEN r.run_type = 'backfill'
                        THEN r.run_date::timestamp AT TIME ZONE 'America/New_York'
                        ELSE r.completed_at END) < LEAST(:cutoff, g.startdate)
              AND p.homewinprob IS NOT NULL AND p.homespread IS NOT NULL
              AND ((:research AND r.run_type = 'backfill' AND r.model_version = 'BG.2027.Ridge')
                   OR (NOT :research AND r.run_type IN ('manual', 'nightly')))
        ), changes AS (
            SELECT eligible.*,
                   LAG(ARRAY[homewinprob, homespread]) OVER (
                       PARTITION BY gameid ORDER BY forecast_at, game_prediction_run_id
                   ) AS prior_values
            FROM eligible
        )
        SELECT DISTINCT ON (gameid) *
        FROM changes
        WHERE ARRAY[homewinprob, homespread] IS DISTINCT FROM prior_values
        ORDER BY gameid, forecast_at DESC, game_prediction_run_id DESC""",
        season=season,
        cutoff=cutoff,
        research=research,
    )


def read_inputs(conn, season, now, *, live=True, day=None, compare_day=None, research=False):
    today = now.date()
    selected = day or today
    sunday = selected - timedelta(days=(selected.weekday() + 1) % 7)
    boundary = datetime.combine(sunday, datetime.min.time(), tzinfo=ET)
    start = datetime(season - 1, 1, 1, tzinfo=ET)
    cutoff = date_cutoff(selected, now) if day else now
    current = snapshot(
        conn, season, start, cutoff, live=live and day is None, historical=day is not None
    )
    previous = snapshot(
        conn, season, start if compare_day else boundary - timedelta(days=7),
        date_cutoff(compare_day, now) if compare_day else boundary,
        historical=day is not None, ratings_only=compare_day is not None,
    )
    if day:
        current["game_prediction"] = historical_forecasts(conn, season, cutoff, research)
    if day is None and not current.get("team_rating"):
        raise ValueError("No successful ratings snapshot for this season.")
    games = rows(
        conn,
        """SELECT g.*,
            (CASE WHEN g.starttimetbd IS TRUE
                  THEN ((g.startdate AT TIME ZONE 'America/New_York')::date + 1)::timestamp
                       AT TIME ZONE 'America/New_York'
                  ELSE g.startdate + interval '4 hours' END) <= :cutoff AS result_visible
            FROM public.game_data g
      WHERE g.season=:s ORDER BY g.startdate,g.id""",
        s=season,
        cutoff=cutoff,
    )
    venues = {
        str(x.get("Id", x.get("id"))): x
        for x in rows(conn, "SELECT * FROM public.venue_map")
    }
    for g in games:
        g["location"] = venues.get(str(g.get("venueid")))
    assets = team_assets(rows(conn, "SELECT * FROM public.team_map"))
    stats = rows(
        conn,
        """SELECT * FROM public.team_advanced_season_stats
           WHERE season = :p OR (NOT :historical AND season = :s)""",
        s=season,
        p=season - 1,
        historical=day is not None,
    )
    result = assemble(season, current, previous, games, assets, stats, day or sunday, historical=day is not None)
    result["as_of"] = now.isoformat() if day is None else cutoff.isoformat()
    if day:
        result["historical_day"] = day.isoformat()
        result["comparison_day"] = compare_day.isoformat() if compare_day else None
        result["has_ratings"] = bool(current.get("team_rating"))
        result["has_comparison"] = bool(previous.get("team_rating"))
    return result


def is_postseason(g):
    kind = (g.get("seasontype") or "regular").strip().lower()
    # Match the season model's treatment of conference title games.
    return kind == "postseason" or (
        kind == "regular"
        and "championship" in (g.get("notes") or "").lower()
        and g.get("homeconference") == g.get("awayconference")
        and all(
            (g.get(side + "classification") or "").lower() == "fbs"
            for side in ("home", "away")
        )
    )


def schedule_projection(games, sim):
    # Season simulations can already include a conference title game.
    # Use the scheduled games directly, with fixed outcomes for finals.
    dist = [1.0]
    regular = sum(not g["postseason"] for g in games)
    probability = None
    for i, game in enumerate(games):
        if i == regular:
            probability = sum(dist[sim["target"] :])
        p = int(game["margin"] > 0) if game["final"] else game["prob"]
        if p is None or not 0 <= p <= 1:
            return dict(
                sim, record="TBD", expected=None, probability=probability, dist=[]
            )
        p = float(p)
        dist = [loss * (1 - p) + win * p for loss, win in zip(dist + [0], [0] + dist)]
    wins = dist.index(max(dist))
    return dict(
        sim,
        record=f"{wins}–{len(games)-wins}",
        dist=dist,
        expected=sum(i * v for i, v in enumerate(dist)),
        probability=probability,
    )


def assemble(season, current, previous, games, assets, stats, sunday, *, historical=False):
    old = by_team(previous.get("team_rating", []))
    sims = by_team(current.get("season_prediction", []))
    prev = by_team(previous.get("season_prediction", []))
    ratings = by_team(current.get("team_rating", []))
    sos = ranks([r for t, r in sims.items() if t in ratings], "strength_of_schedule")
    advanced = {}
    for year in [season - 1, season]:
        pool = [r for r in stats if r["season"] == year and r["team"] in ratings]
        advanced[year] = {
            side: [
                ranks(
                    [r for r in pool if r.get(side + "_plays", 0)],
                    side + "_" + m,
                    side == "defense",
                )
                for m in METRICS
            ]
            for side in ("offense", "defense")
        }
    forecasts = {str(x["gameid"]): x for x in current.get("game_prediction", [])}
    teams = {}
    schedule = {}
    for g in games:
        if g.get("cancelled") or g.get("postponed"):
            continue
        gid = str(g["id"])
        if gid in schedule:
            continue
        p = forecasts.get(gid, {})
        h, a = g["hometeam"], g["awayteam"]
        if p and (p.get("home_team", h) != h or p.get("away_team", a) != a):
            p = {}
        if not h or not a:
            continue
        dt = g.get("startdate")
        if dt:
            if isinstance(dt, str):
                dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            dt = dt.astimezone(ET)
        loc = {str(k).lower(): v for k, v in (g.get("location") or {}).items()}
        final = bool(g["completed"] and (not historical or g.get("result_visible")))
        if final and None in (g.get("homepoints"), g.get("awaypoints")):
            continue
        game = dict(
            id=gid,
            home=h,
            away=a,
            week=g["week"],
            postseason=is_postseason(g),
            final=final,
            neutral=g.get("neutralsite"),
            kickoff=dt.isoformat() if dt else "",
            tbd=g.get("starttimetbd"),
            venue=g.get("venue") or loc.get("name"),
            city=loc.get("city"),
            state=loc.get("state"),
            prob=p.get("homewinprob"),
            spread=p.get("homespread"),
            forecast_at=p.get("forecast_at"),
            forecast_model=p.get("model_version"),
            forecast_type=p.get("run_type"),
        )
        schedule[gid] = game
        for side, name, other, sign in [("home", h, a, 1), ("away", a, h, -1)]:
            tm = assets.get(name.strip().casefold()) or assets.get(
                str(g.get(side + "id")), {}
            )
            t = teams.setdefault(
                name,
                dict(
                    name=name,
                    color=tm.get("Color"),
                    logo=tm.get("Logo"),
                    alternate_logo=tm.get("Logo_Dark"),
                    espn_logo=tm.get("ESPN"),
                    conf=tm.get("Conference") or g.get(side + "conference"),
                    abbr=tm.get("Abbreviation") or name[:4].upper(),
                    games=[],
                    wins=0,
                    losses=0,
                ),
            )
            if (g.get("seasontype") or "regular").strip().lower() not in (
                "regular",
                "postseason",
            ):
                continue
            if historical and game["postseason"] and not final and not p:
                continue
            margin = None
            if final:
                margin = sign * (g["homepoints"] - g["awaypoints"])
                t["wins"] += int(margin > 0)
                t["losses"] += int(margin < 0)
            elif game["spread"] is not None:
                margin = -sign * game["spread"]
            t["games"].append(
                dict(
                    id=gid,
                    opp=other,
                    postseason=game["postseason"],
                    final=final,
                    margin=margin,
                    prob=None
                    if game["prob"] is None
                    else game["prob"]
                    if sign == 1
                    else 1 - game["prob"],
                )
            )
    for name, t in teams.items():
        t["games"].sort(key=lambda g: g["postseason"])
        r = ratings.get(name, {})
        sim = sims.get(name, {})
        conf = sim.get("conference") or r.get("conference") or t["conf"] or ""
        target = win_target(name, conf)
        rank = r.get("rank")
        year = season if any(g["final"] for g in t["games"]) else season - 1
        t.update(
            rank=rank,
            power=r.get("power_rating")
            if r.get("power_rating") is not None
            else r.get("team_rating"),
            conf=conf,
            sos=sos.get(name),
            prior=old.get(name, {}).get("rank"),
            statyear=year,
            actual=f"{t['wins']}–{t['losses']}",
            cr=1
            + sum(
                1
                for n, v in ratings.items()
                if sims.get(n, {}).get("conference") == conf and v["rank"] < rank
            )
            if rank and conf and "independent" not in conf.lower()
            else None,
            stats={
                side: [m.get(name) for m in values]
                for side, values in advanced[year].items()
            },
        )
        if sim:
            try:
                t["sim"] = summarize(sim, target)
                if any(g["postseason"] for g in t["games"]):
                    t["sim"] = schedule_projection(t["games"], t["sim"])
            except (ValueError, TypeError, KeyError):
                pass
        if name in prev:
            try:
                t["old"] = summarize(prev[name], target)
            except (ValueError, TypeError, KeyError):
                pass
    if any(t["rank"] and t["power"] is None for t in teams.values()):
        raise ValueError("Incomplete power ratings")
    return dict(
        season=season,
        edition=str(sunday),
        teams=teams,
        games=schedule,
        sources={k: v for k, v in current.items() if k.endswith("_source")},
    )


def media(season, key):
    if not key:
        return {}
    resp = requests.get(
        "https://api.collegefootballdata.com/games/media",
        params={"year": season},
        headers={"Authorization": "Bearer " + key},
        timeout=12,
    )
    resp.raise_for_status()
    result = {}
    for item in resp.json():
        if str(item.get("mediaType", "")).lower() in (
            "tv",
            "web",
            "streaming",
        ) and item.get("outlet"):
            result.setdefault(str(item.get("id") or item.get("gameId")), []).append(
                item["outlet"]
            )
    return {k: " / ".join(dict.fromkeys(v)) for k, v in result.items()}
