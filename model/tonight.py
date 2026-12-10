"""Price every teammate pair on one day's slate for the dashboard's "Fair tonight" column.

For each game on the NHL schedule: project both lineups (Daily Faceoff, as in price.py), simulate,
and keep the calibrated chance that each pair of teammates both record a point (any strength).
Writes site/tonight.json; the dashboard shows it beside Goals/60 on its pair boards.

    python model/tonight.py [--date YYYY-MM-DD] [--sims 20000]
"""
import argparse
import json
from datetime import date, datetime, timezone
from itertools import combinations
from pathlib import Path

import pandas as pd
import requests

from data import Db
from lineups import NHL, project
from price import CORR_KEEP
from rates import Ratings
from sim import build_spec, simulate

OUT = Path(__file__).resolve().parent.parent / "site" / "tonight.json"


def schedule(day):
    weeks = requests.get(f"{NHL}/schedule/{day}", timeout=30).json()["gameWeek"]
    games = next((d["games"] for d in weeks if d["date"] == str(day)), [])
    return [(g["awayTeam"]["abbrev"], g["homeTeam"]["abbrev"]) for g in games if g.get("gameType") in (2, 3)]


def pair_prices(res):
    """[team, id1, id2, calibrated chance both get a point], ids sorted, for every teammate pair."""
    pts = res.points >= 1
    p = pts.mean(0)
    teams = [res.spec.home, res.spec.away]
    rows = []
    for i, j in combinations(range(len(res.spec.players)), 2):
        a, b = res.spec.players[i], res.spec.players[j]
        if a < 0 or b < 0 or res.spec.team_of[i] != res.spec.team_of[j]:
            continue
        indep = p[i] * p[j]
        if indep == 0:
            continue
        joint = (pts[:, i] & pts[:, j]).mean()
        cal = indep * (1 + CORR_KEEP * (joint / indep - 1))
        rows.append([teams[res.spec.team_of[i]], *sorted((int(a), int(b))), round(float(cal), 4)])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", default=str(date.today()))
    ap.add_argument("--sims", type=int, default=20000)
    args = ap.parse_args(argv)

    day = pd.Timestamp(args.date).date()
    games = schedule(day)
    if not games:
        print(f"No games on {day}")
    db = Db()
    ratings = Ratings(db, pd.Timestamp(day))
    out_games, pairs = [], []
    for away, home in games:
        try:
            lu = {"home": project(db, home, day), "away": project(db, away, day)}
            spec = build_spec(ratings, home, away, {s: lu[s].skaters for s in lu},
                              goalies={s: lu[s].goalie for s in lu}, lines={s: lu[s].lines for s in lu})
        except ValueError as e:
            print(f"  {away} @ {home}: skipped ({e})")
            continue
        res = simulate(spec, args.sims)
        pairs += pair_prices(res)
        out_games.append({"away": away, "home": home,
                          "goalies": {lu[s].team: [db.name(lu[s].goalie) if lu[s].goalie else None, lu[s].goalie_status]
                                      for s in ("away", "home")}})
        print(f"  {away} @ {home}: {res.away_goals.mean():.2f}-{res.home_goals.mean():.2f}, "
              f"goalies {lu['away'].goalie_status} / {lu['home'].goalie_status}")

    OUT.write_text(json.dumps({"date": str(day), "corrKeep": CORR_KEEP,
                               "generated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                               "games": out_games, "pairs": pairs}, separators=(",", ":")))
    print(f"{OUT.relative_to(OUT.parent.parent)}: {len(out_games)} games, {len(pairs)} pairs")


if __name__ == "__main__":
    main()
