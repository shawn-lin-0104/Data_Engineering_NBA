"""Test double for The Odds API: returns responses shaped like the real historical
endpoints, with realistic messiness injected so every quality rule gets exercised.
Test-only - the real pipeline never uses this."""
import datetime as dt
import random
import re

TEAMS = ["Boston Celtics", "Denver Nuggets", "Dallas Mavericks", "Los Angeles Lakers",
         "Golden State Warriors", "Oklahoma City Thunder", "Memphis Grizzlies",
         "Toronto Raptors", "Portland Trail Blazers", "Sacramento Kings"]
PLAYERS = ["Nikola Jokić", "Luka Dončić", "Jusuf Nurkić", "Jonas Valančiūnas",
           "Bogdan Bogdanović", "Dennis Schröder", "Jaren Jackson Jr.", "Gary Trent Jr.",
           "Shai Gilgeous-Alexander", "Royce O'Neale", "Kristaps Porziņģis", "Jayson Tatum",
           "LeBron James", "Stephen Curry", "Domantas Sabonis", "Anfernee Simons",
           "De'Aaron Fox", "Scottie Barnes", "Desmond Bane", "Jalen Williams"]
BOOKS = ["draftkings", "fanduel", "betmgm", "caesars", "bovada", "betrivers"]
BASE = {"player_points": (8, 30), "player_rebounds": (2, 12), "player_assists": (1, 9)}


def ascii_name(n):
    return (n.replace("ć", "c").replace("č", "c").replace("ū", "u").replace("ö", "o")
             .replace("ņ", "n").replace("ģ", "g").replace(".", ""))


class Resp:
    def __init__(self, status, body, cost):
        self.status_code, self._body = status, body
        self.text = str(body)[:500]
        self.headers = {"x-requests-last": str(cost), "x-requests-remaining": "99000",
                        "x-requests-used": "1000"}

    def json(self):
        return self._body


class FakeOddsAPI:
    def __init__(self, seed=7, american=False):
        self.rng = random.Random(seed)
        self.american = american
        self.events = {}            # id -> event
        self.calls = 0

    def _price(self):
        p = round(self.rng.uniform(1.75, 2.10), 2)
        if self.american:
            return int(-100 / (p - 1)) if p < 2 else int((p - 1) * 100)
        return p

    def _events_for_day(self, day):
        r = random.Random(day.toordinal())
        evs = []
        teams = TEAMS[:]
        r.shuffle(teams)
        for i in range(3):
            eid = f"ev{day.strftime('%m%d')}{i}"
            tip = dt.datetime.combine(day, dt.time(23, 30), dt.timezone.utc) + dt.timedelta(hours=i)
            evs.append({"id": eid, "sport_key": "basketball_nba", "sport_title": "NBA",
                        "commence_time": tip.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "home_team": teams[2 * i], "away_team": teams[2 * i + 1]})
        if day.day == 3:   # postponed game: listed today, moved to the 5th
            evs.append({"id": "evPOSTPONED", "sport_key": "basketball_nba", "sport_title": "NBA",
                        "commence_time": f"{day}T23:00:00Z", "home_team": "Boston Celtics",
                        "away_team": "Denver Nuggets"})
        if day.day == 5:
            evs.append({"id": "evPOSTPONED", "sport_key": "basketball_nba", "sport_title": "NBA",
                        "commence_time": f"{day}T23:00:00Z", "home_team": "Boston Celtics",
                        "away_team": "Denver Nuggets"})
        if day.day == 6:   # All-Star style exhibition
            evs.append({"id": "evALLSTAR", "sport_key": "basketball_nba", "sport_title": "NBA",
                        "commence_time": f"{day}T23:00:00Z", "home_team": "Team LeBron",
                        "away_team": "Team Giannis"})
        if day.day == 4:   # trailing space in a team name
            evs[0]["home_team"] += " "
        for e in evs:
            self.events[e["id"]] = e
        return evs

    def _odds(self, eid, snap):
        ev = self.events[eid]
        r = self.rng
        if eid == "ev11022":
            return 422, {"message": "Invalid date"}
        snap_dt = dt.datetime.fromisoformat(snap.replace("Z", "+00:00"))
        books = []
        empty = eid.startswith("ev1107") and eid.endswith("1")
        players = r.sample(PLAYERS, 10)
        for bk in ([] if empty else BOOKS):
            markets = []
            for mk, (lo, hi) in BASE.items():
                stale = r.random() < 0.03
                upd = snap_dt - dt.timedelta(days=2 if stale else 0, minutes=r.randint(1, 50))
                outs = []
                for pl in players:
                    name = pl
                    if bk in ("bovada", "betrivers"):
                        name = ascii_name(pl)
                    if r.random() < 0.02:
                        name = name + " "
                    base = round(r.uniform(lo, hi)) + 0.5
                    lines = [base]
                    if bk == "fanduel" and mk == "player_points" and r.random() < 0.4:
                        lines += [base - 2, base + 2]            # alternate lines
                    for ln in lines:
                        point = ln
                        if r.random() < 0.002:
                            point = None
                        if r.random() < 0.001:
                            point = 85.5                         # implausible
                        over = {"name": "Over", "description": name, "price": self._price(),
                                "point": point}
                        under = {"name": "Under", "description": name, "price": self._price(),
                                 "point": point}
                        if ln != base:      # alt lines priced lopsided
                            over["price"] = 1.45 if ln < base else 2.75
                            under["price"] = 2.70 if ln < base else 1.48
                        x = r.random()
                        if x < 0.002:
                            over["price"] = "N/A"
                        elif x < 0.004:
                            over["price"] = None
                        elif x < 0.005:
                            over["link"] = "https://sportsbook.example/bet"   # schema drift
                        outs.append(over)
                        if r.random() > 0.02:                     # one-sided ~2%
                            outs.append(under)
                        if r.random() < 0.01:
                            outs.append(dict(over))               # exact duplicate
                        if r.random() < 0.003:
                            outs.append({**under, "price": 1.30})  # conflicting duplicate
                markets.append({"key": mk, "last_update": upd.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "outcomes": outs})
            books.append({"key": bk, "title": bk.title(),
                          "last_update": snap_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "markets": markets})
        data = {**ev, "bookmakers": books}
        return 200, {"timestamp": snap, "previous_timestamp": snap,
                     "next_timestamp": snap, "data": data}

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        m = re.search(r"/events/([^/]+)/odds$", url)
        if m:
            status, body = self._odds(m.group(1), params["date"])
            return Resp(status, body, 30 if status == 200 else 0)
        day = dt.date.fromisoformat(params["date"][:10])
        return Resp(200, {"timestamp": params["date"], "previous_timestamp": None,
                          "next_timestamp": None, "data": self._events_for_day(day)}, 1)
