#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games under 25k visits most likely to
pass 100k visits within 30 days.

Approach, fitted on the 12 public practice snapshots:
  * A game's future is projected from its recent daily visits: a robust
    (Theil-Sen) log-linear growth slope over the 14 days, blended with the
    slope over the last 7 days, shrunk toward zero for games with few
    nonzero days, then a 30-day geometric projection whose growth decays
    slowly (x0.99/day). The projection is divided by the visits still
    needed to reach 100k.
  * One-day spikes are dead ends: a day more than 4x the median of the
    previous three nonzero days marks a spike; unless the days after it
    recover and keep growing, the game scores almost nothing. Spikes
    fading within days never broke out in the practice data.
  * Staying power adjusts the score: a higher share of visits that became
    favorites and a longer average session both lift it a little.
  * Scores are capped (a projection many times the need is no more
    informative than one a few times the need), which stops two-day-old
    launches with a steep two-point slope from outranking steady growers.
  * The week's kind is read off the platform: total daily visits of all
    games in the last 7 days vs the first 7. In a dead week (flat platform
    and almost no strong growers) the answer is the empty list, which is
    the only passing answer when nothing breaks out. Otherwise the list
    length follows how many games look strong, so quiet weeks get short
    lists (extra wrong picks cost points) and viral weeks get ten.
  * Deterministic: no randomness, no wall-clock, no network. The same
    input always writes the same bytes.
"""

import json
import math
import os
import sys

CAP_SLOPE = 0.30        # fastest believable daily log-growth
DECAY = 0.99            # daily decay of the projected growth rate
SHRINK_K = 4.0          # slope shrinkage: nz / (nz + SHRINK_K)
SCORE_CAP = 3.0         # cap on the need-coverage score
Q_FAV = 0.2             # weight on favorites share
Q_SESS = 0.2            # weight on session length
SPIKE_JUMP = 4.0        # a day this many x its recent median is a spike
SPIKE_MIN = 100         # ignore tiny counts when hunting spikes


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    if n % 2:
        return float(xs[n // 2])
    return (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def theil_sen(days):
    """Median pairwise slope of log(daily + 1) over the nonzero days."""
    pts = [(i, math.log(x + 1.0)) for i, x in enumerate(days) if x > 0]
    if len(pts) < 2:
        return 0.0
    diffs = []
    for a in range(len(pts)):
        i1, y1 = pts[a]
        for b in range(a + 1, len(pts)):
            i2, y2 = pts[b]
            diffs.append((y2 - y1) / (i2 - i1))
    return median(diffs)


def project(base, slope, need):
    """30-day visit total from a starting daily level and a log-growth
    rate that decays by DECAY each day, divided by the visits needed."""
    total = 0.0
    cur = base
    grow = math.exp(slope) - 1.0
    for _ in range(30):
        cur *= 1.0 + grow
        total += cur
        grow *= DECAY
    return total / need if need > 0 else 0.0


def quality(game):
    visits = max(1, game["visits"])
    fav = game["favorites"] / visits
    sess = game["avg_session_min"]
    q = 1.0 + Q_FAV * (fav - 0.05) * 10.0 + Q_SESS * (sess - 12.0) / 20.0
    return max(0.6, min(1.8, q))

def find_spike(days):
    """Index of the first abrupt spike day, or -1.

    A spike is a day over SPIKE_MIN visits and more than SPIKE_JUMP times
    the median of the previous three nonzero days. A launch's first day
    has no previous days, so it is never a spike.
    """
    n = len(days)
    for k in range(n):
        if days[k] <= SPIKE_MIN:
            continue
        prev = [x for x in days[max(0, k - 3):k] if x > 0]
        if not prev:
            continue
        if days[k] > SPIKE_JUMP * median(prev):
            return k
    return -1


def game_score(game):
    """Score for one eligible game: capped projected need-coverage."""
    days = game["daily_visits"]
    visits = game["visits"]
    need = 100000 - visits
    nz = sum(1 for x in days if x > 0)
    q = quality(game)

    spike = find_spike(days)
    if spike >= 0:
        # A spike that fades is worth almost nothing. Only a recovery
        # that keeps growing after the spike earns a real score.
        post = days[spike + 1:]
        post_nz = [x for x in post if x > 0]
        if len(post_nz) >= 3:
            s_post = theil_sen(post)
            if s_post > 0.05:
                base = median(post[-3:])
                s = max(-0.05, min(CAP_SLOPE, s_post))
                return min(project(base, s, need) * q, SCORE_CAP)
        last = days[-1] if days else 0
        return (last * 3.0 / need) * q if last > 0 else 0.0

    slope_all = theil_sen(days)
    slope_recent = theil_sen(days[-7:])
    if nz <= 3:
        # Too little history to trust any slope; level alone decides.
        slope = 0.0
    else:
        slope = 0.6 * slope_recent + 0.4 * slope_all
        slope *= nz / (nz + SHRINK_K)
    slope = max(-0.05, min(CAP_SLOPE, slope))
    base = median(days[-3:]) if len(days) >= 3 else (days[-1] if days else 0)
    if base <= 0:
        base = median([x for x in days if x > 0])
    return min(project(base, slope, need) * q, SCORE_CAP)


def pick_ranked(games):
    """Rank the eligible games and choose the answer list."""
    eligible = [g for g in games if g["visits"] < 25000]
    if not eligible:
        return []

    # Platform drift: whole-platform daily visits, last 7 vs first 7 days.
    first7 = sum(sum(g["daily_visits"][:7]) for g in games)
    last7 = sum(sum(g["daily_visits"][-7:]) for g in games)
    drift = last7 / first7 if first7 > 0 else 1.0

    scored = sorted(
        ((game_score(g), g["id"]) for g in eligible),
        key=lambda t: (-t[0], t[1]),
    )
    strong = sum(1 for s, _ in scored if s > 0.8)
    small = len(games) < 20

    # Dead week: a flat platform with almost no strong growers means
    # nothing breaks out, and only an empty list passes such a week.
    if not small and (drift < 1.05 or (drift < 1.10 and strong <= 2)):
        return []

    # List length follows how many games look strong, capped by week kind.
    est = sum(1 for s, _ in scored if s > 1.0)
    if drift >= 1.28:
        kcap = 10
    elif drift >= 1.15:
        kcap = 8
    else:
        kcap = 5
    k = max(2, min(kcap, est))
    floor = 0.15 if small else 0.30
    return [gid for s, gid in scored if s > floor][:k]


def find_case():
    """Locate the mounted snapshot: argv, then /input, then stdin."""
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    args = sys.argv[1:]
    if args:
        # Either a case id or a path to the .in file.
        if args[0].endswith(".in") and os.path.isfile(args[0]):
            return args[0], out_dir, os.path.basename(args[0])[:-3]
        cand = os.path.join(in_dir, args[0] + ".in")
        if os.path.isfile(cand):
            return cand, out_dir, args[0]
    if os.path.isdir(in_dir):
        names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
        if names:
            return os.path.join(in_dir, names[0]), out_dir, names[0][:-3]
    return None, out_dir, None


def main():
    in_path, out_dir, case_id = find_case()
    ranked = []
    if in_path is not None:
        with open(in_path, "r", encoding="utf-8") as fh:
            snap = json.load(fh)
        ranked = pick_ranked(snap.get("games", []))
    elif not sys.stdin.isatty():
        try:
            snap = json.load(sys.stdin)
            ranked = pick_ranked(snap.get("games", []))
        except ValueError:
            ranked = []
    if case_id is None:
        case_id = "answer"
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, case_id + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}, separators=(",", ":")))
        fh.write("\n")


if __name__ == "__main__":
    main()
