import sys, time
from datetime import datetime, timedelta
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import pytest
from sqlalchemy import create_engine
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from studio import data, service, store, art, access
from studio.service import GAME, TOP, TEAM

now = datetime(2027, 11, 21, 10, tzinfo=data.ET)


def sample():
    names = [
        "South Carolina",
        "Clemson",
        "Florida State",
        "Utah",
        "Ohio State",
        "Oklahoma State",
        "Texas A&M",
        "Mississippi State",
        "Northern Illinois",
        "Appalachian State",
        "South Alabama",
        "New Mexico State",
        "Middle Tennessee",
        "Notre Dame",
        "Oregon",
        "Louisville",
        "Minnesota",
        "Washington",
        "Iowa State",
        "Tennessee",
        "North Carolina",
        "Duke",
        "Boise State",
        "Auburn",
        "Michigan",
        "Indiana",
        "LSU",
        "Texas",
        "Miami",
        "Penn State",
    ]
    assets = {
        i: dict(Color=["73000A", "F56600", "782F40", "CC0000", "172D58"][int(i) % 5])
        for i in map(str, range(30))
    }
    ratings = [
        dict(team=n, rank=i + 1, power_rating=32 - i) for i, n in enumerate(names)
    ]
    sim = [
        dict(
            team=n,
            conference="SEC",
            projected_wins=7.2,
            projected_losses=4.8,
            conference_champion_prob=0.1,
            strength_of_schedule=i,
            **{
                f"probability_{j}_wins": (0.8 if j == 7 else 0.2 if j == 8 else 0)
                for j in range(14)
            },
        )
        for i, n in enumerate(names)
    ]
    stats = [
        dict(
            team=n,
            season=year,
            **{
                side + "_" + key: i + 1
                for side in ("offense", "defense")
                for key in (*data.METRICS, "plays")
            },
        )
        for year in (2026, 2027)
        for i, n in enumerate(names)
    ]
    games = []
    p = []
    for i in range(1, 30):
        gid = str(i)
        games.append(
            dict(
                id=gid,
                startdate=now + timedelta(days=1 if i == 1 else i - 12),
                week=i,
                hometeam=names[i],
                awayteam=names[0 if i <= 12 else 12],
                homeid=i,
                awayid=0 if i <= 12 else 12,
                completed=2 <= i <= 11,
                homepoints=20,
                awaypoints=27 if i % 2 else 17,
            )
        )
        p.append(dict(gameid=gid, homewinprob=0.577, homespread=-3.5))
    prev = [dict(x, rank=(x["rank"] + 4) % 30 + 1) for x in ratings]
    return data.assemble(
        2027,
        dict(team_rating=ratings, game_prediction=p, season_prediction=sim),
        dict(team_rating=prev, season_prediction=sim),
        games,
        assets,
        stats,
        now.date(),
    )


def test_access():
    user = dict(email="Test@example.org", email_verified=True, exp=time.time() + 90)
    assert access.allowed(user, "test@example.org")
    assert not access.allowed(user, "")
    assert not access.allowed(user, "someone@example.org")
    for bad in ({}, dict(user, exp=1), dict(user, email_verified=False)):
        assert not access.allowed(bad, "test@example.org")


def test_week_and_signs():
    d = sample()
    sc = d["teams"]["South Carolina"]
    cu = d["teams"]["Clemson"]
    assert sc["games"][0]["margin"] == -3.5 and cu["games"][0]["margin"] == 3.5
    assert sc["stats"]["defense"] == [1] * 3 and sc["stats"]["offense"] == [30] * 3
    assert cu["statyear"] == 2026 and sc["statyear"] == 2027
    assert sc["sim"]["expected"] == pytest.approx(7.2) and sc["sim"]["record"] == "7–5"
    assert sc["sim"]["probability"] == 0.2
    assert len(art.outlook(d, "Clemson")) == 3
    with pytest.raises(ValueError):
        data.summarize({})
    with pytest.raises(ValueError):
        art.matchup(d, "2", "")
    d["games"]["1"].update(tbd=True, neutral=True, kickoff="", spread=0)
    assert art.matchup(d, "1", "")
    assert data.ranks([dict(team="A", v=2), dict(team="B", v=2)], "v") == {
        "A": 1,
        "B": 1,
    }


def test_rules():
    d = sample()
    cfg = dict(
        rules={"Both ranked": 2, "Rivalries": True, "Partner matchups": True},
        rivals=[["Clemson", "South Carolina"]],
        partners={"South Carolina": "@sc"},
        games=["1"],
    )
    assert service.options(d, cfg, now).count((GAME, "1")) == 1
    assert not service.options(d, {}, now)
    assert service.options(d, {"rules": {"National Top 25": True}}, now) == [
        (TOP, "FBS")
    ]


def test_lifecycle(tmp_path, monkeypatch):
    e = store.init(create_engine("sqlite:///" + str(tmp_path / "studio.db")))
    d = sample()
    items = [(TOP, "FBS"), (TEAM, "South Carolina"), (GAME, "1")]
    assert not service.run(e, now)
    assert set(service.generate(e, d, {}, items).values()) == {"New draft"}
    rows = store.history(e)
    assert len(rows) == 3
    for r, n in zip(rows, [1, 3, 4]):
        z = ZipFile(BytesIO(store.fetch(e, r["id"])["archive"]))
        assert len(z.namelist()) == n
        for name in z.namelist():
            assert Image.open(z.open(name)).size == (1080, 1350)
    id = rows[0]["id"]
    store.revise(e, id, status="Approved", caption="edited")
    monkeypatch.setattr(service, "load", lambda *args: d)
    cfg = {
        "enabled": True,
        "calendar": [{"day": "Sunday", "hour": 10, "template": GAME}],
        "games": ["1"],
        "season": 2027,
    }
    store.put(e, "config", cfg)
    assert set(service.run(e, now).values()) == {"Unchanged"}
    assert service.run(e, now) == {}
    d["games"]["1"]["spread"] = 4
    cfg["refresh"] = True
    store.put(e, "config", cfg)
    assert set(service.run(e, now).values()) == {"New draft"}
    assert (
        store.fetch(e, id)["caption"] == "edited"
        and store.fetch(e, id)["status"] == "Approved"
    )


def test_admin_views(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    path = Path(__file__).resolve().parents[1] / "app/pages/studio_admin.py"
    monkeypatch.setattr(access, "authorized", lambda: False)
    denied = AppTest.from_file(str(path)).run()
    assert not denied.exception and not denied.title and not denied.button
    monkeypatch.setattr(access, "authorized", lambda: True)
    monkeypatch.setattr(service, "load", lambda *_: sample())
    app = AppTest.from_file(str(path), default_timeout=10)
    app.secrets["studio"] = {"database_url": "sqlite:///" + str(tmp_path / "ui.db")}
    app.run()
    assert not app.error and not app.exception
    app.button[1].click().run()
    assert not app.error and not app.exception
    app.radio[0].set_value("Review queue").run()
    app.selectbox[-1].set_value("Published").run()
    app.button[-1].click().run()
    assert not app.error and not app.exception
    for view in app.radio[0].options:
        app.radio[0].set_value(view).run()
        assert not app.error and not app.exception, view


def test_media_and_eligibility(monkeypatch):
    from unittest.mock import Mock

    response = Mock()
    response.json.return_value = [
        dict(id=11, mediaType="tv", outlet="ABC"),
        dict(id=11, mediaType="radio", outlet="Other"),
    ]
    monkeypatch.setattr(data.requests, "get", lambda *a, **kw: response)
    assert data.media(2027, "example") == {"11": "ABC"}
    assert data.media(2027, None) == {}
    d = sample()
    d["games"]["1"].update(kickoff=(now - timedelta(hours=2)).isoformat(), tbd=False)
    assert not service.options(d, {"games": ["1"]}, now)
    d["as_of"] = now.isoformat()
    with pytest.raises(ValueError):
        service.render(d, GAME, "1", {})
    d["games"]["1"]["tbd"] = True
    assert service.options(d, {"games": ["1"]}, now) == [(GAME, "1")]


def test_partial_worker_waits(tmp_path):
    engine = store.init(create_engine("sqlite:///" + str(tmp_path / "worker.db")))
    d = sample()
    d["as_of"] = now.isoformat()
    result = service.generate(engine, d, {}, [(TOP, "FBS")], "Calendar")
    assert "Skipped" in next(iter(result.values()))
    assert not store.history(engine)


def test_public_generator(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from utils import db
    import pandas as pd

    monkeypatch.setattr(db, "get_engine", lambda: None)
    monkeypatch.setattr(db, "read_df", lambda *_: pd.DataFrame({"season": [2027]}))
    d = sample()
    d["as_of"] = now.isoformat()
    d["games"]["1"]["kickoff"] = "2099-01-01T00:00:00-05:00"
    monkeypatch.setattr(service, "load", lambda *_, **kwargs: d)
    monkeypatch.setattr(
        store, "init", lambda *_: pytest.fail("public page opened owner storage")
    )
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "app/pages/studio_public.py"),
        default_timeout=10,
    ).run()
    for template in (TOP, TEAM, GAME):
        app.radio[0].set_value(template).run()
        app.button[0].click().run()
        assert app.code and not app.exception and not app.warning
        assert not app.text_area


def test_public_navigation(monkeypatch):
    monkeypatch.setattr(access, "configured", lambda: "")
    monkeypatch.setattr(access.st, "Page", lambda page, **kwargs: (page, kwargs))
    pages = {"General": []}
    access.register(pages)
    assert pages["General"][0][0] == "pages/studio_public.py"
    assert pages["General"][0][1]["url_path"] == "studio"


def test_mapped_logo_and_https(monkeypatch):
    link = "http://a.espncdn.com/i/teamlogos/ncaa/500/87.png"
    assets = data.team_assets([dict(Id=87, School="Notre Dame", Logo=link)])
    assert assets["notre dame"] is assets["87"]
    calls = []
    png = BytesIO()
    Image.new("RGBA", (20, 20), "red").save(png, "PNG")

    class Response:
        content = png.getvalue()

        def raise_for_status(self):
            pass

    def get(url, **kwargs):
        calls.append(url)
        return Response()

    monkeypatch.setattr(art.requests, "get", get)
    art.image.cache_clear()
    assert art.image(assets["87"]["Logo"]).size == (20, 20)
    assert art.image("http://example.org/logo.png") is None
    assert calls == [link.replace("http:", "https:")]
    art.image.cache_clear()


def test_game_labels_and_win_targets():
    assert data.game_label(dict(week=1, postseason=True)) == "Postseason"
    assert data.game_label(dict(week=1, postseason=False)) == "Week 1"
    row = dict(projected_wins=9, projected_losses=3)
    row.update({f"probability_{i}_wins": 0.25 if 8 <= i <= 11 else 0 for i in range(14)})
    for conf in ("Big Ten", "Big 12", "SEC", "ACC"):
        assert data.summarize(row, data.win_target("Team", conf))["probability"] == 1
    for team, conf in (("Notre Dame", "ACC"), ("Air Force", "Mountain West")):
        assert data.summarize(row, data.win_target(team, conf))["probability"] == 0.5


def test_postseason_schedule(tmp_path):
    fixtures = [dict(id=i, hometeam="Home", awayteam="Away", week=1,
                     seasontype="postseason" if i > 12 else "regular",
                     completed=i != 14, homepoints=30, awaypoints=17 if i <= 12 else 35)
                for i in range(1, 15)]
    fixtures[12].update(seasontype="regular", notes="SEC Championship",
                        homeclassification="fbs", awayclassification="fbs",
                        homeconference="SEC", awayconference="SEC")
    row = dict(team="Home", conference="SEC", projected_wins=12, projected_losses=1,
               **{f"probability_{i}_wins": int(i==12) for i in range(14)})
    current = dict(team_rating=[dict(team="Home", rank=1, power_rating=20)],
                   season_prediction=[row],
                   game_prediction=[dict(gameid=14, homewinprob=.75, homespread=-6)])
    def build():
        return data.assemble(2026, current, {}, fixtures+[fixtures[-1]], {}, [], now.date())
    d = build()
    t = d["teams"]["Home"]
    assert t["actual"] == "12–1"
    assert t["sim"]["record"] == "13–1"
    assert t["sim"]["expected"] == 12.75
    assert t["sim"]["probability"] == 1
    assert [g["margin"] for g in t["games"] if g["postseason"]] == [-5, 6]
    assert d["teams"]["Away"]["games"][-1]["margin"] == -6
    png = art.outlook(d, "Home")[1]
    chart = Image.open(BytesIO(png))
    assert chart.getpixel((868, 385)) != chart.getpixel((868, 400))
    current["game_prediction"] = []
    assert build()["teams"]["Home"]["sim"]["expected"] is None
    fixtures[-1]["completed"] = True
    assert build()["teams"]["Home"]["sim"]["record"] == "12–2"


def test_postseason_outlook_switch(monkeypatch):
    d = sample()
    team = d["teams"]["South Carolina"]
    games = team["games"]
    games.append(dict(opp="Utah", final=False, postseason=True, prob=.73, margin=6.5))
    labels = []
    original = art.Slide.txt

    def capture(self, x, y, v, *args, **kwargs):
        labels.append(str(v))
        original(self, x, y, v, *args, **kwargs)

    monkeypatch.setattr(art.Slide, "txt", capture)

    def render():
        labels.clear()
        assert len(art.outlook(d, team["name"])) == 3

    render()
    assert "8+ REGULAR-SEASON WINS" in labels
    for g in games[:-1]:
        g.update(final=True, margin=7)
    render()
    assert {"NEXT OPPONENT", "UTAH", "73.0%", "-6.5"} <= set(labels)
    assert not any("CHAMPION" in v or "regular-season wins" in v.lower() for v in labels)
    games[-1].update(margin=-4)
    render()
    assert "+4.0" in labels
    games[-1].update(margin=None, prob=None)
    render()
    assert "TBD" in labels
    games[-1].update(final=True, margin=3)
    render()
    assert "No upcoming game scheduled" in labels


def test_historical_matchup_uses_pregame_forecast_on_kickoff_date():
    kickoff = datetime(2027, 11, 20, 16, tzinfo=data.ET)
    game = dict(
        kickoff=kickoff.isoformat(), final=True, tbd=False, prob=.7, spread=-6,
        forecast_at=kickoff - timedelta(days=7),
    )
    assert data.date_cutoff(kickoff.date(), now) == datetime(
        2027, 11, 21, tzinfo=data.ET
    )
    assert data.date_cutoff(now.date(), now) == now
    assert service.forecast_available({"historical_day": "2027-11-20"}, game)
    assert not service.forecast_available({"historical_day": "2027-11-21"}, game)


def test_historical_team_record_does_not_use_future_final_score():
    kickoff = datetime(2027, 11, 20, 16, tzinfo=data.ET)
    game = dict(
        id=1, hometeam="Home", awayteam="Away", week=12, startdate=kickoff,
        completed=True, homepoints=35, awaypoints=14, result_visible=False,
    )
    current = {
        "team_rating": [],
        "game_prediction": [{"gameid": "1", "homespread": -6, "homewinprob": .7}],
    }
    earlier = data.assemble(2027, current, {}, [game], {}, [], kickoff.date(), historical=True)
    assert earlier["teams"]["Home"]["actual"] == "0–0"
    assert earlier["teams"]["Home"]["games"][0]["margin"] == 6
    game["result_visible"] = True
    later = data.assemble(2027, current, {}, [game], {}, [], kickoff.date(), historical=True)
    assert later["teams"]["Home"]["actual"] == "1–0"
    assert later["teams"]["Home"]["games"][0]["margin"] == 21
