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
NAVY = "#081525"
PANEL = "#192b40"
MINT = "#5df2cb"
WHITE = "#ffffff"
GREEN = "#69f3bb"
RED = "#ff8585"
YELLOW = "#ffda70"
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
    return WHITE if n is None else GREEN if n <= 35 else YELLOW if n <= 85 else RED


def movement(t):
    if not t.get("prior"):
        return "—"
    if t["prior"] > 25 >= t["rank"]:
        return "NEW"
    delta = t["prior"] - t["rank"]
    return ("▲" if delta > 0 else "▼") + str(abs(delta)) if delta else "–"


@lru_cache(180)
def font(sz, tilt):
    return ImageFont.truetype(
        str(
            ROOT
            / "fonts"
            / ("DejaVuSans-BoldOblique.ttf" if tilt else "DejaVuSans-Bold.ttf")
        ),
        sz,
    )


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
        self.im = Image.new("RGB", (1080, 1350), NAVY)
        self.d = ImageDraw.Draw(self.im)
        self.badge(None, 78, 59, 46)
        self.txt(152, 59, title.upper(), 48, w=657, anchor="lm", tilt=True)
        self.txt(1038, 59, label, 27, MINT, 212, "rm")

    def txt(self, x, y, v, s=36, c=WHITE, w=990, anchor="mm", tilt=False):
        v = str(v)
        while s > 10 and font(s, tilt).getlength(v) > w:
            s -= 1
        self.d.text((x, y), v, font=font(s, tilt), fill=c, anchor=anchor)

    def box(self, x, y, w, h, c=PANEL, r=12):
        self.d.rounded_rectangle((x, y, x + w - 1, y + h - 1), r, fill=c)

    def badge(self, t, x, y, r):
        if t:
            self.d.ellipse((x - r, y - r, x + r, y + r), WHITE)
        src = image("brand") if not t else (
            image(str(t.get("logo") or ""))
            or image(str(t.get("espn_logo") or ""))
            or image(str(t.get("alternate_logo") or ""))
        )
        if src is None:
            self.txt(x, y, t["abbr"], r, NAVY, 1.8 * r)
            return
        p = src.copy()
        size = int(r * (1.64 if t else 2))
        p.thumbnail((size, size))
        self.im.paste(p, (x - p.width // 2, y - p.height // 2), p)

    def footer(self, s):
        self.txt(540, 1314, "@BG.ANALYTICS    /    " + s, 26, MINT)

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
    s = Slide(title, game_label(g).upper())

    home = round(g["prob"] * 1000)
    cs = list(map(color, teams))
    if cs[0] == cs[1]:
        cs[1] = "#486381"
    s.box(0, 119, 1080, 9, cs[1], 0)
    ring = (357, 165, 723, 531)
    s.d.ellipse(ring, outline=cs[1], width=45)
    s.d.arc(ring, -90 - (1000 - home) * 0.36, -90, fill=cs[0], width=45)
    s.txt(540, 322, "WIN", 55)
    s.txt(540, 383, "CHANCE", 38, MINT)
    for i, t in enumerate(teams):
        x = [171, 909][i]
        s.badge(t, x, 283, 113)
        s.txt(x, 468, f"{[1000-home,home][i]/10:.1f}%", 66, w=306)
        x = [280, 800][i]
        c = cs[i]
        s.box(x - 244, 565, 488, 138, c)
        s.txt(x, 610, t["name"].upper(), 45, ink(c), 455, tilt=True)
        s.txt(x, 671, number(t["rank"]) + "   /   " + t["actual"], 31, ink(c))
        s.txt([171, 909][i], 528, f"{t['statyear']} STAT RANKS", 20, MINT, 300)
    line = g["spread"]
    fav = (
        teams[int(line < 0)]["name"].upper() + " " + signed(-abs(line))
        if line
        else "EVEN"
    )
    s.txt(540, 749, "BG PROJECTED SPREAD   /   " + fav, 37)
    for j in range(2):
        y = 813 + 238 * j
        sides = ("defense", "offense") if j else ("offense", "defense")
        s.txt(
            540,
            y,
            "   vs   ".join(
                t["name"].upper() + " " + side.upper() for t, side in zip(teams, sides)
            ),
            30,
            MINT,
        )
        for k, label in enumerate(METRICS):
            yy = y + 57 + 59 * k
            s.box(48, yy - 27, 984, 54)
            s.txt(540, yy, label, 31)
            for x, t, side in zip((180, 900), teams, sides):
                n = t["stats"][side][k]
                s.txt(x, yy, number(n), 38, tint(n))
    dt = datetime.fromisoformat(g["kickoff"]) if g["kickoff"] else None
    date = dt.strftime("%a, %b %d, %Y").upper() if dt else "DATE TBD"
    when = dt.strftime("%I:%M %p ET").lstrip("0") if dt and not g["tbd"] else "TIME TBD"
    loc = ", ".join(filter(None, [g["venue"], g["city"], g["state"]])) or "LOCATION TBD"
    s.box(0, 1258, 1080, 92, PANEL, 0)
    s.txt(540, 1283, f"{date}   /   {when}   /   {tv or 'TV TBD'}", 31)
    s.txt(
        540,
        1325,
        ("NEUTRAL SITE   /   " if g["neutral"] else "") + loc.upper(),
        26,
        MINT,
    )
    return [s.png()]


def rankings(data):
    pool = sorted(
        [t for t in data["teams"].values() if t["rank"]], key=lambda t: t["rank"]
    )
    if [t["rank"] for t in pool[:30]] != list(range(1, 31)):
        raise ValueError("Need complete ranks 1–30")
    label = data["edition"]
    s = Slide("The Top 25", label)
    for i, t in enumerate(pool[:25]):
        x, y, w, h = (
            (0, 174, 1080, 105)
            if not i
            else (12 + 536 * ((i - 1) // 12), 323 + (i - 1) % 12 * 81, 520, 79)
        )
        if i in (0, 1, 13):
            for u, v in zip(
                [32, 149, 313, 395, 475] if i else [60, 250, 660, 835, 989],
                ["RK", "TEAM", "W–L", "PWR", "MOVE"],
            ):
                s.txt(x + u, y - 26, v, 17 if i else 21, MINT)
        c = color(t)
        s.box(x, y, w, h, c, 0)
        cy = y + h // 2
        s.badge(t, x + (82 if i else 150), cy, 22 if i else 41)
        for k, (pos, value) in enumerate(
            zip(
                [31, 188, 313, 395, 475] if i else [60, 409, 660, 835, 989],
                [i + 1, t["name"], t["actual"], signed(t["power"]), movement(t)],
            )
        ):
            s.txt(
                x + pos,
                cy,
                value,
                26 if i else 42,
                ink(c),
                [50, 154, 75, 82, 78][k] if i else [94, 400, 150, 160, 145][k],
            )
    s.footer("WEEKLY MOVERS   /   01")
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
            top = 195 + gi * 555
            s.txt(540, top, head, 41, MINT)
            if not items:
                s.txt(
                    540,
                    top + 186,
                    "No changes" if prior else "Previous week unavailable",
                    36,
                )
            height = 184 if page == 4 else min(97, 480 // max(1, len(items)))
            for i, t in enumerate(items):
                y = top + 54 + i * height
                cy = y + height // 2
                c = color(t)
                fg = ink(c)
                s.box(40, y, 1000, height - 4, c)
                s.badge(t, 116, cy, min(55, height // 2 - 4))
                s.txt(210, cy, t["name"], min(height - 7, 46), fg, 438, "lm")
                detail = (
                    f"#{t['prior']} → #{t['rank']}"
                    if page != 4
                    else f"#{t['rank']}   {signed(t['power']-pool[24]['power'])}"
                )
                s.txt(995, cy, detail, min(height - 7, 42), fg, 318, "rm")
        s.footer(f"POWER RANKINGS   /   0{page}")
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
    label = str(data["edition"])
    s = Slide("Team outlook", label)
    s.box(0, 120, 1080, 528, c, 0)
    s.badge(t, 241, 342, 176)
    s.txt(737, 203, name.upper(), 66, fg, 582, tilt=True)
    s.txt(737, 282, t["actual"] + " NOW   /   PROJECTED FINISH", 26, fg, 570)
    s.txt(737, 381, sim["record"], 151, fg, 570)
    s.txt(737, 501, f"{sim['expected']:.1f} EXPECTED WINS", 34, fg, 570)
    for i, (head, val) in enumerate(
        [
            ("NATIONAL", t["rank"]),
            (t["conf"] or "CONFERENCE", t["cr"]),
            ("SCHEDULE STRENGTH", t["sos"]),
        ]
    ):
        x = 42 + i * 336
        s.box(x, 565, 324, 154, WHITE)
        s.txt(x + 162, 605, head.upper(), 25, NAVY, 301)
        s.txt(x + 162, 666, number(val), 59, NAVY)
    s.txt(54, 778, str(t["statyear"]) + " NATIONAL RANKS", 31, WHITE, 465, "lm")
    for k, (side, x) in enumerate([("offense", 665), ("defense", 912)]):
        s.txt(x, 778, side.upper(), 27, MINT)
        for i, metric in enumerate(METRICS):
            y = 851 + 72 * i
            if not k:
                s.box(43, y - 33, 994, 66)
                s.txt(65, y, metric, 34, anchor="lm")
            n = t["stats"][side][i]
            s.txt(x, y, number(n), 39, tint(n))
    for i, (head, v) in enumerate(
        [
            (f"{sim['target']}+ REGULAR-SEASON WINS", sim["probability"]),
            ((t["conf"] or "CONFERENCE").upper() + " CHAMPION", sim["title"]),
        ]
    ):
        x = 42 + 504 * i
        s.box(x, 1060, 492, 158, c)
        s.txt(x + 246, 1100, head, 27, fg, 455)
        s.txt(x + 246, 1165, pct(v), 61, fg)
    if any(n is None for a in t["stats"].values() for n in a):
        s.txt(540, 1262, "—   National ranking pending", 28)
    elif sim["target"] == 8 and season >= 2027 and len(games) == 12:
        s.txt(
            540,
            1262,
            "BG outlook: A fifth regular-season loss makes an at-large bid a long shot.",
            26,
        )
    s.footer(str(season) + " TEAM OUTLOOK   /   01")
    slides = [s.png()]

    def page(title):
        p = Slide(name, label)
        p.box(0, 120, 1080, 158, c, 0)
        p.txt(540, 198, title, 68, fg, 986, tilt=True)
        return p

    s = page("MARGIN BY GAME")
    done = [g["margin"] for g in games if g["final"]]
    s.txt(264, 352, "SOLID  /  FINAL", 31)
    s.txt(794, 352, "OUTLINE  /  PROJECTED", 30, MINT)
    lim = max([10] + [abs(g["margin"]) for g in games if g["margin"] is not None])
    s.d.line((40, 713, 1040, 713), WHITE, 3)
    step = 1000 / len(games)
    for i, g in enumerate(games):
        x = int(40 + (i + 0.5) * step)
        m = g["margin"]
        width = int(step * 0.31)
        if m is not None:
            y = 713 - round(263 * m / lim)
            col = GREEN if m > 0 else RED if m < 0 else WHITE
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
        s.badge(opp, x, 1055, 29)
        s.txt(x, 1113, opp["abbr"], 24, w=step - 4)
    s.txt(540, 1173, "Positive = points ahead   /   Negative = points behind", 30)
    if done:
        s.txt(
            540,
            1234,
            "Average final margin   " + signed(sum(done) / len(done)) + " points",
            38,
            MINT,
        )
    s.footer("REGULAR SEASON   /   02")
    slides.append(s.png())
    s = page("WHAT CHANGED?" if done else "PROJECTED WINS")
    if done:
        prev = t.get("old", {})
        s.txt(621, 359, "LAST WEEK", 28, MINT)
        s.txt(892, 359, "NOW", 28, MINT)
        for i, (title, key, fmt) in enumerate(
            [
                ("National rank", "rank", number),
                ("Expected wins", "expected", lambda v: f"{v:.1f}"),
                (f"{sim['target']}+ wins", "probability", pct),
                ("Conference title", "title", pct),
            ]
        ):
            before, after = (
                (t["prior"], t["rank"]) if i == 0 else (prev.get(key), sim[key])
            )
            y = 466 + i * 126
            s.box(48, y - 57, 984, 114)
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
                GREEN if delta > 0 else RED if delta < 0 else WHITE,
            )
    else:
        s.txt(540, 369, "PROBABILITY BY FINAL WIN TOTAL", 34, MINT)
        step = 990 / len(sim["dist"])
        for i, v in enumerate(sim["dist"]):
            x = int(45 + (i + 0.5) * step)
            h = round(v / max(sim["dist"]) * 370)
            if h:
                s.box(x - 23, 851 - h, 46, h, MINT, 4)
            s.txt(x, 816 - h, f"{v:.0%}", 24, w=step - 2)
            s.txt(x, 892, i, 27)
    nxt = next((g for g in games if not g["final"]), None)
    s.box(48, 962, 984, 279, c)
    if nxt:
        s.txt(540, 1020, "NEXT GAME   /   " + nxt["opp"].upper(), 40, fg, 914)
        s.txt(540, 1120, pct(nxt["prob"]) + " WIN CHANCE", 65, fg, 910)
        s.txt(540, 1198, "Projected margin   " + signed(nxt["margin"]), 34, fg)
    else:
        s.txt(540, 1098, "REGULAR SEASON COMPLETE", 51, fg)
    s.footer("TEAM OUTLOOK   /   03")
    slides.append(s.png())
    return slides
