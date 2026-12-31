"""The admin page and unattended worker share the same rules and renderer."""
import hashlib, json, os
import requests
from io import BytesIO
from zipfile import ZipFile, ZIP_STORED
from datetime import datetime, timedelta
from sqlalchemy import create_engine
from . import art, store
from .data import ET, read_inputs, media

TOP = "Power Rankings"
TEAM = "Team Outlook"
GAME = "Matchup Predictor"
RULES = {
    "Ranked team outlooks": 25,
    "At least one ranked": 25,
    "Both ranked": 25,
    "New entrants": 25,
    "Biggest rises": 5,
    "Biggest drops": 5,
    "Close games (± points of 50%)": 5,
    "Upset chance (%)": 30,
}
FLAGS = ["National Top 25", "Partner outlooks", "Partner matchups", "Rivalries"]
VERSION = "1"


def started(game, now):
    if not game["kickoff"]:
        return False
    kickoff = datetime.fromisoformat(game["kickoff"])
    return kickoff.date() < now.date() if game["tbd"] else kickoff <= now


def options(data, config, now):
    rules = config.get("rules", {})
    partners = config.get("partners", {})
    teams = data["teams"]
    items = set()
    if rules.get("National Top 25"):
        items.add((TOP, "FBS"))
    for name, t in teams.items():
        rank = t["rank"]
        old = t["prior"]
        if not rank:
            continue
        if (
            name in config.get("teams", [])
            or (rules.get("Partner outlooks") and name in partners)
            or rank <= rules.get("Ranked team outlooks", 0)
            or old
            and (
                rank <= rules.get("New entrants", 0) < old
                or old - rank >= rules.get("Biggest rises", 999)
                or rank - old >= rules.get("Biggest drops", 999)
            )
        ):
            items.add((TEAM, name))
    for gid, g in data["games"].items():
        if g["final"] or started(g, now):
            continue
        if gid in config.get("games", []):
            items.add((GAME, gid))
            continue
        if not g["kickoff"]:
            continue
        dt = datetime.fromisoformat(g["kickoff"])
        if (
            not now.date()
            <= dt.date()
            <= now.date() + timedelta(days=config.get("days", 7))
        ):
            continue
        names = [g["away"], g["home"]]
        r = [teams[n]["rank"] or 999 for n in names]
        p = g["prob"]
        if (
            min(r) <= rules.get("At least one ranked", 0)
            or max(r) <= rules.get("Both ranked", 0)
            or rules.get("Partner matchups")
            and any(n in partners for n in names)
            or rules.get("Rivalries")
            and any(set(pair) == set(names) for pair in config.get("rivals", []))
            or p is not None
            and (
                abs(p * 100 - 50) <= rules.get("Close games (± points of 50%)", -1)
                or min(r) <= 25
                and r[0] != r[1]
                and (p if r[0] < r[1] else 1 - p) * 100
                >= rules.get("Upset chance (%)", 101)
            )
        ):
            items.add((GAME, gid))
    return sorted(items)


def load(engine, season, *, live=True, day=None, compare_day=None, research=False):
    with engine.connect() as conn:
        return read_inputs(
            conn.execution_options(isolation_level="REPEATABLE READ"),
            season,
            datetime.now(ET),
            live=live,
            day=day,
            compare_day=compare_day,
            research=research,
        )


def forecast_available(data, game):
    if game["prob"] is None or game["spread"] is None:
        return False
    if data.get("historical_day") and game.get("forecast_at") and game.get("kickoff"):
        kickoff_day = datetime.fromisoformat(game["kickoff"]).astimezone(ET).date()
        return data["historical_day"] <= kickoff_day.isoformat()
    return not game["final"] and not started(game, datetime.fromisoformat(data["as_of"]))


def render(data, kind, key, config):
    teams = data["teams"]
    partners = config.get("partners", {})
    tv = config.get("tv", {}).get(key, "")
    if kind == TOP:
        names = []
        pics = art.rankings(data)
        label = "As of" if data.get("historical_day") else "Week of"
        caption = f"BG Analytics Top 25 • {label} {data['edition']}. Who belongs higher?"
    elif kind == TEAM:
        names = [key]
        pics = art.outlook(data, key)
        t = teams[key]
        expected = t["sim"]["expected"]
        forecast = (
            f"{expected:.1f} expected wins"
            if expected is not None
            else "forecast pending"
        )
        caption = f"{key} season outlook • {t['actual']} now, {forecast}. Which game changes the season?"
        if all(g["final"] for g in t["games"]):
            caption = f"{key} • {t['actual']} through all scheduled games. Which game defined the season?"
    else:
        g = data["games"][key]
        names = [g["away"], g["home"]]
        if data.get("as_of") and not forecast_available(data, g):
            raise ValueError("No pregame forecast is available for this date")
        pics = art.matchup(data, key, tv)
        caption = f"{names[0]} vs {names[1]} • {names[1]} has a {g['prob']:.1%} chance to win. Who are you picking?"
    return (
        pics,
        caption + "\n\n#CollegeFootball #CFB #BGAnalytics",
        ", ".join(dict.fromkeys(partners[n] for n in names if partners.get(n))),
    )


def generate(engine, data, config, items, trigger="Manual"):
    report = {}
    season = data["season"]
    for kind, key in items:
        subject = key
        if kind == GAME and key in data["games"]:
            game = data["games"][key]
            subject = f"{game['away']} vs {game['home']} ({key})"
        slot = f"{season} · {data['edition']} · {kind} · {subject}"
        try:
            if trigger != "Manual" and data.get("as_of") and len(data["sources"]) < 3:
                raise ValueError("Waiting for completed forecast sources")
            pics, caption, partners = render(data, kind, key, config)
            revision = hashlib.sha256(
                (VERSION + slot + partners + caption).encode() + b"".join(pics)
            ).hexdigest()
            buf = BytesIO()
            with ZipFile(buf, "w", ZIP_STORED) as z:
                for n, p in enumerate(pics, 1):
                    z.writestr(f"{kind.replace(' ','-')}-{n:02}.png", p)
            created = store.save(
                engine,
                slot=slot,
                revision=revision,
                archive=buf.getvalue(),
                caption=caption,
                partners=partners,
                source=data["sources"],
            )
            report[slot] = "New draft" if created else "Unchanged"
        except (ValueError, KeyError, TypeError, ArithmeticError) as err:
            report[slot] = "Skipped: " + str(err)
    store.log(engine, trigger, report)
    return report


def due(config, now):
    return [
        e
        for e in config.get("calendar", [])
        if e["day"] == now.strftime("%A") and e["hour"] <= now.hour
    ]


def run(engine, now, key=None):
    config = store.get(engine, "config", {})
    if not config.get("enabled"):
        return {}
    events = due(config, now)
    if not config.get("refresh") and not events:
        return {}
    data = load(engine, config["season"])
    state = store.get(engine, "worker", {})
    token = json.dumps([data["sources"], data["edition"], config], sort_keys=True)
    refresh = config.get("refresh") and state.get("token") != token
    done = state.get("done", []) if state.get("date") == str(now.date()) else []
    events = [e for e in events if e not in done]
    if not refresh and not events:
        return {}
    items = options(data, config, now)
    if not refresh:
        items = [
            item for item in items if any(e["template"] == item[0] for e in events)
        ]
    try:
        config["tv"] = {**media(data["season"], key), **config.get("tv", {})}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        store.log(
            engine,
            "TV lookup",
            {"warning": "Network unavailable. Using overrides or TBD."},
        )
    result = generate(
        engine, data, config, items, "Model update" if refresh else "Calendar"
    )
    if not any(v.startswith("Skipped") for v in result.values()):
        store.put(
            engine,
            "worker",
            dict(token=token, date=str(now.date()), done=done + events),
        )
    return result


if __name__ == "__main__":
    engine = store.init(create_engine(os.environ["STUDIO_DATABASE_URL"]))
    try:
        print(run(engine, datetime.now(ET), os.getenv("CFBD_API_KEY")))
    except Exception as exc:
        store.log(engine, "Worker", {"error": type(exc).__name__})
        raise SystemExit("Studio run failed: " + type(exc).__name__) from None
