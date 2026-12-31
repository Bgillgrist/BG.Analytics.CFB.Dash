"""Portable 4:5 Instagram artwork. All value formatting happens at the edge."""
from io import BytesIO
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont, ImageColor
import requests
from .data import game_label

ROOT = Path(__file__).resolve().parent
NAVY = "#101B28"
PANEL = "#EAF0F3"
MUTED = "#465B6C"
CYAN = "#23C6D9"
RULE = "#C7D1D7"
WHITE = "#ffffff"
GREEN = "#00734F"
RED = "#BA2939"
YELLOW = "#926000"
METRICS = ("PPA / Play", "Success Rate", "Explosiveness")


def color(t):
    try:
        return "#%02x%02x%02x" % ImageColor.getrgb(
            "#" + str(t.get("color")).lstrip("#")
        )
    except (ValueError, TypeError):
        return "#28496d"


def ink(c):
    lum = sum(
        w * ((x / 255 + 0.055) / 1.055) ** 2.4
        for w, x in zip((0.2126, 0.7152, 0.0722), ImageColor.getrgb(c))
    )
    return NAVY if lum > 0.20 else WHITE


def number(n):
    return "—" if n is None else f"#{n}"


def pct(v):
    return "—" if v is None else f"{v:.1%}"


def signed(v):
    return "—" if v is None else f"{v:+.1f}"


def tint(n):
    return MUTED if n is None else GREEN if n <= 35 else YELLOW if n <= 85 else RED


def movement(t):
    if not t.get("prior"):
        return "—"
    if t["prior"] > 25 >= t["rank"]:
        return "NEW"
    delta = t["prior"] - t["rank"]
    return ("▲" if delta > 0 else "▼") + str(abs(delta)) if delta else "–"


@lru_cache(180)
def font(sz, heavy):
    weight = "ExtraBold" if heavy else "SemiBold"
    return ImageFont.truetype(str(ROOT / "fonts" / f"BarlowCondensed-{weight}.ttf"), sz)


@lru_cache(180)
def image(url):
    if url == "brand":
        im = Image.open(ROOT.parent / "assets/logo_color.PNG")
    else:
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        parsed = urlparse(url)
        if parsed.scheme == "http":
            parsed = parsed._replace(scheme="https")
            url = parsed.geturl()
        if parsed.scheme != "https" or parsed.hostname not in {
            "a.espncdn.com",
            "a1.espncdn.com",
            "a2.espncdn.com",
            "a3.espncdn.com",
            "a4.espncdn.com",
            "a5.espncdn.com",
        }:
            return None
        try:
            r = requests.get(url, timeout=4, allow_redirects=False)
            r.raise_for_status()
            im = Image.open(BytesIO(r.content))
            if max(im.size) > 2500:
                return None
        except (requests.RequestException, OSError, ValueError):
            return None
    im = im.convert("RGBA")
    im = im.crop(im.getbbox())
    im.thumbnail((400, 400))
    return im


class Slide:
    def __init__(self, title, label):
        self.im = Image.new("RGB", (1080, 1350), WHITE)
        self.d = ImageDraw.Draw(self.im)
        self.box(0, 0, 1080, 116, NAVY)
        self.badge(None, 85, 57, 54)
        self.box(165, 28, 2, 60, MUTED)
        self.txt(196, 53, title.upper(), 65, WHITE, 618, "lm", True)
        self.txt(1040, 55, label.upper(), 34, WHITE, 211, "rm")
        self.box(0, 116, 1080, 6, CYAN)

    def txt(self, x, y, v, s=36, c=NAVY, w=990, anchor="mm", heavy=False):
        v = str(v)

        def face(sz):
            if any(ch in v for ch in "▲▼→"):
                return ImageFont.truetype(
                    str(ROOT / "fonts" / "DejaVuSans-Bold.ttf"), int(sz * 0.78)
                )
            return font(sz, heavy)

        while s > 10 and face(s).getlength(v) > w:
            s -= 1
        self.d.text((x, y), v, font=face(s), fill=c, anchor=anchor)

    def box(self, x, y, w, h, c=PANEL):
        if w > 0 and h > 0:
            self.d.rectangle((x, y, x + w - 1, y + h - 1), fill=c)

    def rule(self, y):
        self.box(44, y, 992, 2, RULE)

    def badge(self, t, x, y, r):
        src = (
            image("brand")
            if not t
            else (
                image(str(t.get("logo") or ""))
                or image(str(t.get("espn_logo") or ""))
                or image(str(t.get("alternate_logo") or ""))
            )
        )
        if src is None:
            self.txt(x, y, t["abbr"], r, NAVY, 1.8 * r)
            return False
        p = src.copy()
        size = int(r * (1.88 if t else 2))
        p.thumbnail((size, size))
        self.im.paste(p, (x - p.width // 2, y - p.height // 2), p)
        return True

    def footer(self, s):
        self.rule(1284)
        self.txt(44, 1313, "@BG.ANALYTICS", 29, NAVY, 310, "lm", True)
        self.txt(1036, 1313, s, 28, MUTED, 670, "rm")

    def png(self):
        buf = BytesIO()
        self.im.save(buf, "PNG")
        return buf.getvalue()


def matchup(data, gid, tv):
    g = data["games"][gid]
    teams = [data["teams"][g[k]] for k in ("away", "home")]
    if (
        g["final"]
        or g["prob"] is None
        or not 0 <= g["prob"] <= 1
        or g["spread"] is None
    ):
        raise ValueError("Choose an upcoming matchup with a complete forecast.")
    title = (
        "Palmetto Bowl"
        if {t["name"] for t in teams} == {"South Carolina", "Clemson"}
        else "Matchup Predictor"
    )
    label = game_label(g).upper()
    if data.get("historical_day"):
        label += f" · {edition(data)}"
    s = Slide(title, label)

    home = round(g["prob"] * 1000)
    cs = list(map(color, teams))
    for i, t in enumerate(teams):
        x = 284 + i * 512
        s.badge(t, x, 255, 107)
        s.txt(x, 397, t["name"].upper(), 60, NAVY, 476, "mm", True)
        s.txt(x, 455, f"{number(t['rank'])}    •    {t['actual']}", 35, MUTED)
        s.txt(x, 536, f"{[1000-home,home][i]/10:.1f}%", 113, NAVY, 465, "mm", True)
    s.txt(540, 253, "VS", 41, MUTED)
    s.txt(540, 525, "WIN", 28, MUTED)
    s.txt(540, 556, "CHANCE", 28, MUTED)
    split = round(992 * (1000 - home) / 1000)
    s.box(44, 613, split, 23, cs[0])
    s.box(44 + split, 613, 992 - split, 23, cs[1])
    if 0 < split < 992:
        s.box(41 + split, 610, 6, 30, WHITE)
    line = g["spread"]
    fav = (
        teams[int(line < 0)]["name"].upper() + " " + signed(-abs(line))
        if line
        else "EVEN"
    )
    s.txt(44, 691, "PROJECTED SPREAD", 34, MUTED, 350, "lm")
    s.txt(1036, 687, fav, 52, NAVY, 620, "rm", True)
    s.box(0, 742, 1080, 76, NAVY)
    s.txt(540, 777, "NATIONAL RANKS", 31, WHITE)
    for x, t in zip((215, 865), teams):
        s.txt(x, 777, f"{t['abbr']}   {t['statyear']}", 35, WHITE, 320, "mm", True)
        s.txt(x - 82, 856, "OFF", 30, MUTED)
        s.txt(x + 82, 856, "DEF", 30, MUTED)
    for k, label in enumerate(METRICS):
        y = 934 + 93 * k
        s.rule(y - 46)
        s.txt(540, y, label, 41)
        for x, t in zip((215, 865), teams):
            for dx, side in [(-82, "offense"), (82, "defense")]:
                n = t["stats"][side][k]
                s.txt(x + dx, y, number(n), 49, tint(n), 150, "mm", True)
    dt = datetime.fromisoformat(g["kickoff"]) if g["kickoff"] else None
    date = dt.strftime("%a, %b %d, %Y").upper() if dt else "DATE TBD"
    when = dt.strftime("%I:%M %p ET").lstrip("0") if dt and not g["tbd"] else "TIME TBD"
    loc = ", ".join(filter(None, [g["venue"], g["city"], g["state"]])) or "LOCATION TBD"
    s.box(0, 1183, 1080, 167, NAVY)
    s.txt(540, 1230, f"{date}     •     {when}     •     {tv or 'TV TBD'}", 43, WHITE)
    s.txt(540, 1301, ("Neutral site   •   " if g["neutral"] else "") + loc, 34, WHITE)
    return [s.png()]


def edition(data):
    return datetime.fromisoformat(str(data["edition"])).strftime("%b %d, %Y")


def rankings(data):
    pool = sorted(
        [t for t in data["teams"].values() if t["rank"]], key=lambda t: t["rank"]
    )
    if [t["rank"] for t in pool[:30]] != list(range(1, 31)):
        raise ValueError("Need complete ranks 1–30")
    label = edition(data)
    s = Slide("Power rankings", label)
    lead = pool[0]
    c = color(lead)
    s.box(0, 122, 1080, 147, c)
    s.txt(70, 187, "1", 112, ink(c), 90, "mm", True)
    s.box(135, 122, 149, 147, WHITE)
    s.badge(lead, 209, 195, 63)
    s.txt(308, 190, lead["name"].upper(), 66, ink(c), 410, "lm", True)
    for x, key, val in [
        (765, "W–L", lead["actual"]),
        (884, "PWR", signed(lead["power"])),
        (999, "MOVE", movement(lead)),
    ]:
        s.txt(x, 160, key, 25, ink(c))
        s.txt(x, 213, val, 39, ink(c), 108)
    for col in range(2):
        x = 18 + 529 * col
        for dx, head in [
            (25, "RK"),
            (159, "TEAM"),
            (320, "W–L"),
            (401, "PWR"),
            (476, "MOVE"),
        ]:
            s.txt(x + dx, 300, head, 25, MUTED)
        for j, t in enumerate(pool[1 + col * 12 : 13 + col * 12]):
            y = 329 + 78 * j
            c = color(t)
            fg = ink(c)
            s.box(x, y, 515, 76, c)
            s.box(x + 51, y, 62, 76, WHITE)
            s.badge(t, x + 82, y + 38, 29)
            s.txt(x + 25, y + 36, t["rank"], 35, fg, 47, "mm", True)
            s.txt(x + 121, y + 36, t["name"], 33, fg, 158, "lm", True)
            for dx, val in [
                (320, t["actual"]),
                (401, signed(t["power"])),
                (476, movement(t)),
            ]:
                s.txt(x + dx, y + 36, val, 31, fg, 72)
    s.footer("TOP 25     1 / 4")
    slides = [s.png()]
    prior = [t for t in pool if t.get("prior")]
    change = lambda t: t["prior"] - t["rank"]
    for page, title, groups in [
        (
            2,
            "Biggest moves",
            [
                (
                    "RISERS",
                    sorted(
                        [t for t in prior if change(t) > 0], key=change, reverse=True
                    )[:5],
                ),
                (
                    "FALLERS",
                    sorted([t for t in prior if change(t) < 0], key=change)[:5],
                ),
            ],
        ),
        (
            3,
            "Top 25 turnover",
            [
                ("IN", [t for t in prior if t["rank"] <= 25 < t["prior"]]),
                ("OUT", [t for t in prior if t["prior"] <= 25 < t["rank"]]),
            ],
        ),
        (4, "Next five up", [("RATING GAP TO #25", pool[25:30])]),
    ]:
        s = Slide(title, label)
        for gi, (head, items) in enumerate(groups):
            top = 183 + gi * 564
            s.txt(40, top, head, 48, NAVY, 990, "lm", True)
            comparison = data.get("comparison_day")
            before_label = datetime.fromisoformat(comparison).strftime("%b %d").upper() if comparison else "LAST WEEK"
            headings = ("RANK", "GAP") if page == 4 else (before_label, "NOW")
            for x, heading in zip((783, 953), headings):
                s.txt(x, top, heading, 31, MUTED)
            if not items:
                s.txt(
                    540,
                    top + 186,
                    "No changes" if prior else "Previous week unavailable",
                    36,
                )
            height = 184 if page == 4 else min(302, 465 // max(1, len(items)))
            for i, t in enumerate(items):
                y = top + 54 + i * height
                cy = y + height // 2
                c = color(t)
                s.box(40, y, 10, height - 4, c)
                s.rule(y + height - 3)
                s.badge(t, 116, cy, min(55, height // 2 - 4))
                size = min(height - 6, 60)
                s.txt(202, cy, t["name"], size, NAVY, 473, "lm")
                if page == 4:
                    before = number(t["rank"])
                    after = signed(t["power"] - pool[24]["power"])
                else:
                    before = number(t["prior"])
                    after = number(t["rank"])
                s.txt(783, cy, before, size, MUTED, 150)
                s.txt(953, cy, after, size, NAVY, 158, "mm", True)
        s.footer(f"POWER RANKINGS     {page} / 4")
        slides.append(s.png())
    return slides


def outlook(data, name):
    t = data["teams"][name]
    sim = t.get("sim")
    games = t["games"]
    if not sim or not games:
        raise ValueError("Complete season projection required for " + name)
    c = color(t)
    fg = ink(c)
    season = data["season"]
    label = edition(data)
    regular = sum(not g.get("postseason") for g in games)
    post = regular < len(games)
    s = Slide("Team outlook", label)
    s.box(0, 122, 1080, 163, c)
    s.txt(44, 195, name.upper(), 90, fg, 751, "lm", True)
    s.txt(1036, 201, t["actual"], 68, fg, 210, "rm", True)
    s.badge(t, 192, 432, 125)
    for x, key, val in [
        (511, "PROJECTED RECORD", sim["record"]),
        (
            879,
            "EXPECTED WINS",
            f"{sim['expected']:.1f}" if sim["expected"] is not None else "TBD",
        ),
    ]:
        s.txt(x, 358, key, 34, MUTED, 338)
        s.txt(x, 462, val, 132, NAVY, 327, "mm", True)
    if post:
        s.txt(695, 550, "Includes scheduled postseason games", 28, MUTED, 660)
    s.box(0, 580, 1080, 145, PANEL)
    for i, (head, val) in enumerate(
        [
            ("NATIONAL", t["rank"]),
            (t["conf"] or "CONFERENCE", t["cr"]),
            ("SCHEDULE STRENGTH", t["sos"]),
        ]
    ):
        x = 42 + i * 336
        if i:
            s.box(x, 605, 2, 94, RULE)
        s.txt(x + 162, 615, head.upper(), 30, NAVY, 301)
        s.txt(x + 162, 667, number(val), 59, NAVY)
    stats_label = str(t["statyear"]) + " NATIONAL RANKS"
    if data.get("historical_day") and t["statyear"] == season:
        stats_label = "HISTORICAL STAT RANKS UNAVAILABLE"
    s.txt(54, 778, stats_label, 33, MUTED, 465, "lm")
    for k, (side, x) in enumerate([("offense", 665), ("defense", 912)]):
        s.txt(x, 778, side.upper(), 31, MUTED)
        for i, metric in enumerate(METRICS):
            y = 851 + 72 * i
            if not k:
                s.rule(y - 35)
                s.txt(65, y, metric, 34, anchor="lm")
            n = t["stats"][side][i]
            s.txt(x, y, number(n), 39, tint(n))
    regular_done = all(g["final"] or g.get("postseason") for g in games)
    nxt = next((g for g in games if not g["final"]), None)
    if regular_done:
        s.box(42, 1060, 996, 158, c)
        if nxt:
            margin = nxt["margin"]
            spread = "TBD" if margin is None else signed(-margin) if margin else "EVEN"
            for x, width, head, value in [
                (250, 390, "NEXT OPPONENT", nxt["opp"].upper()),
                (
                    594,
                    240,
                    "WIN PROBABILITY",
                    pct(nxt["prob"]) if nxt["prob"] is not None else "TBD",
                ),
                (876, 288, "PROJECTED SPREAD", spread),
            ]:
                s.txt(x, 1098, head, 31, fg, width)
                s.txt(x, 1162, value, 60, fg, width, "mm", True)
        else:
            s.txt(540, 1100, "REGULAR SEASON COMPLETE", 31, fg)
            s.txt(540, 1162, "No upcoming game scheduled", 53, fg)
    else:
        for i, (head, v) in enumerate(
            [
                (f"{sim['target']}+ REGULAR-SEASON WINS", sim["probability"]),
                ((t["conf"] or "CONFERENCE").upper() + " CHAMPION", sim["title"]),
            ]
        ):
            x = 42 + 504 * i
            s.box(x, 1060, 504, 158, c)
            s.txt(x + 246, 1100, head, 31, fg, 455)
            s.txt(x + 246, 1165, pct(v), 61, fg)
    if any(n is None for a in t["stats"].values() for n in a):
        s.txt(540, 1262, "—   National ranking pending", 28)
    elif (
        not regular_done and sim["target"] == 8 and season >= 2027 and len(games) == 12
    ):
        s.txt(
            540,
            1262,
            "A fifth regular-season loss makes an at-large bid a long shot.",
            26,
        )
    s.footer(str(season) + " TEAM OUTLOOK     1 / 3")
    slides = [s.png()]

    def page(title):
        p = Slide(name, label)
        p.box(0, 120, 1080, 158, c)
        p.txt(540, 198, title, 68, fg, 986, heavy=True)
        return p

    s = page("MARGIN BY GAME")
    done = [g["margin"] for g in games if g["final"]]
    s.txt(264, 352, "FINAL MARGIN", 31)
    s.txt(794, 352, "PROJECTED MARGIN", 30, MUTED)
    s.box(92, 343, 42, 20, NAVY)
    s.d.rectangle((547, 343, 589, 363), outline=MUTED, width=3)
    lim = max([10] + [abs(g["margin"]) for g in games if g["margin"] is not None])
    s.d.line((40, 713, 1040, 713), NAVY, 3)
    step = 1000 / len(games)
    if post:
        # Reserve enough room for the heading even for a single bowl game.
        split = int(1040 - max(172, step * (len(games) - regular))) if regular else 40
        if regular:
            s.txt((40 + split) // 2, 395, "REGULAR SEASON", 26, MUTED, split - 40)
        s.txt((1040 + split) // 2, 395, "POSTSEASON", 26, NAVY, 1032 - split)
        if regular:
            for dash in range(382, 1130, 24):
                s.box(split - 2, dash, 4, 14, NAVY)
        step = (split - 40) / max(1, regular)
    for i, g in enumerate(games):
        if i >= regular:
            step = (1040 - split) / (len(games) - regular)
            x = int(split + (i - regular + 0.5) * step)
        else:
            x = int(40 + (i + 0.5) * step)
        m = g["margin"]
        width = min(30, int(step * 0.31))
        if m is not None:
            y = 713 - round((238 if post else 263) * m / lim)
            col = GREEN if m > 0 else RED if m < 0 else NAVY
            s.d.rectangle(
                (x - width, min(y, 713), x + width, max(y, 713)),
                fill=col if g["final"] else None,
                outline=col,
                width=5,
            )
            s.txt(x, y + (-30 if m >= 0 else 30), f"{m:+g}", 29, col, step - 3)
        else:
            s.txt(x, 666, "TBD", 20)
        opp = data["teams"][g["opp"]]
        if s.badge(opp, x, 1055, 29):
            s.txt(x, 1113, opp["abbr"], 24, w=step - 4)
    s.txt(540, 1173, "Above zero favors " + name + ".", 30)
    if done:
        s.txt(
            540,
            1234,
            "Average final margin   " + signed(sum(done) / len(done)) + " points",
            38,
            MUTED,
        )
    s.footer("FULL SCHEDULE     2 / 3" if post else "REGULAR SEASON     2 / 3")
    slides.append(s.png())
    if regular_done:
        s = page("POSTSEASON MATCHUP" if nxt else "SEASON RECAP")
        opponent = data["teams"][nxt["opp"]] if nxt else None
        if opponent:
            s.txt(621, 359, t["abbr"], 38, MUTED, 235)
            s.txt(892, 359, opponent["abbr"], 38, MUTED, 235)
            rows = [
                ("National rank", number(t["rank"]), number(opponent["rank"])),
                ("Record", t["actual"], opponent["actual"]),
                (
                    "Offensive PPA / play rank",
                    number(t["stats"]["offense"][0]),
                    number(opponent["stats"]["offense"][0]),
                ),
                (
                    "Defensive PPA / play rank",
                    number(t["stats"]["defense"][0]),
                    number(opponent["stats"]["defense"][0]),
                ),
            ]
        else:
            rows = [
                ("National rank", "", number(t["rank"])),
                ("Record", "", t["actual"]),
                ("Games played", "", len(done)),
                ("Average margin", "", signed(sum(done) / len(done))),
            ]
        for i, (title, left, right) in enumerate(rows):
            y = 466 + i * 126
            s.rule(y - 59)
            s.txt(70, y, title, 38, w=420, anchor="lm")
            s.txt(621, y, left, 45, w=232)
            s.txt(892, y, right, 45, w=232)
    else:
        s = page("WHAT CHANGED?" if done else "PROJECTED WINS")
    if not regular_done and done:
        prev = t.get("old", {})
        if post:
            # Previous season totals omit bowls. Avoid comparing different schedules.
            prev = {"title": prev.get("title")}
        s.txt(621, 359, "LAST WEEK", 28, MUTED)
        s.txt(892, 359, "NOW", 28, MUTED)
        for i, (title, key, fmt) in enumerate(
            [
                ("National rank", "rank", number),
                ("Expected wins", "expected", lambda v: f"{v:.1f}"),
                (f"{sim['target']}+ regular-season wins", "probability", pct),
                ("Conference title", "title", pct),
            ]
        ):
            before, after = (
                (t["prior"], t["rank"]) if i == 0 else (prev.get(key), sim[key])
            )
            y = 466 + i * 126
            s.rule(y - 59)
            s.txt(82, y, title, 38, w=410, anchor="lm")
            delta = (
                (after - before) * (1 if i else -1)
                if None not in (before, after) and fmt(before) != fmt(after)
                else 0
            )
            s.txt(621, y, fmt(before) if before is not None else "—", 45)
            s.txt(
                892,
                y,
                fmt(after) if after is not None else "—",
                47,
                GREEN if delta > 0 else RED if delta < 0 else NAVY,
            )
    elif not regular_done and sim["dist"]:
        s.txt(540, 369, "PROBABILITY BY FINAL WIN TOTAL", 34, MUTED)
        step = 990 / len(sim["dist"])
        for i, v in enumerate(sim["dist"]):
            x = int(45 + (i + 0.5) * step)
            h = round(v / max(sim["dist"]) * 370)
            if h:
                s.box(x - 23, 851 - h, 46, h, c)
            s.txt(x, 816 - h, f"{v:.0%}", 24, w=step - 2)
            s.txt(x, 892, i, 27)
    elif not regular_done:
        s.txt(540, 540, "Waiting for game forecasts", 42)
    s.box(48, 962, 984, 279, c)
    if nxt:
        s.txt(
            540,
            1020,
            ("POSTSEASON   /   " if nxt.get("postseason") else "NEXT GAME   /   ")
            + nxt["opp"].upper(),
            40,
            fg,
            914,
        )
        s.txt(540, 1120, pct(nxt["prob"]) + " WIN CHANCE", 65, fg, 910)
        s.txt(
            540,
            1198,
            "Projected spread   " + spread
            if regular_done
            else "Projected margin   " + signed(nxt["margin"]),
            34,
            fg,
        )
    else:
        s.txt(
            540,
            1098,
            "NO MORE SCHEDULED GAMES" if post else "REGULAR SEASON COMPLETE",
            51,
            fg,
        )
    s.footer("TEAM OUTLOOK     3 / 3")
    slides.append(s.png())
    return slides
