"""Build plain, reproducible studio inputs from saved model runs."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import text
from utils.forecast_defaults import model_preference_sql
import requests

ET = ZoneInfo("America/New_York")
METRICS = ("ppa", "successrate", "explosiveness")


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


def snapshot(conn, season, start, end, live=False):
    # Use separate successful versions: unchanged ETL runs may be marked duplicate.
    out = {}
    for kind, table in [
        ("team_rating", "team_ratings"),
        ("season_prediction", "season_predictions_full"),
        ("game_prediction", "game_predictions_full"),
    ]:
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
        priority = model_preference_sql("model_version", derived=True)
        found = rows(
            conn,
            f"""SELECT {rid},model_version,completed_at FROM public.{kind}_runs
            WHERE season=:season AND status='success' AND run_type IN ('manual','nightly')
            AND completed_at < :end AND completed_at >= :start
            ORDER BY {priority},completed_at DESC LIMIT 1""",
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


def read_inputs(conn, season, now, *, live=True):
    today = now.date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    boundary = datetime.combine(sunday, datetime.min.time(), tzinfo=ET)
    current = snapshot(
        conn, season, datetime(season - 1, 1, 1, tzinfo=ET), now, live=live
    )
    previous = snapshot(conn, season, boundary - timedelta(days=7), boundary)
    if not current.get("team_rating"):
        raise ValueError("No successful ratings snapshot for this season.")
    games = rows(
        conn,
        """SELECT g.* FROM public.game_data g
      WHERE g.season=:s ORDER BY g.startdate,g.id""",
        s=season,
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
        "SELECT * FROM public.team_advanced_season_stats WHERE season IN (:s,:p)",
        s=season,
        p=season - 1,
    )
    result = assemble(season, current, previous, games, assets, stats, sunday)
    result["as_of"] = now.isoformat()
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


def assemble(season, current, previous, games, assets, stats, sunday):
    old = by_team(previous.get("team_rating", []))
    sims = by_team(current.get("season_prediction", []))
    prev = by_team(previous.get("season_prediction", []))
    ratings = by_team(current["team_rating"])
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
        final = bool(g["completed"])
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
