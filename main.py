#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads a snapshot from /input/<id>.in and writes {"ranked": [...]} to
/output/<id>.out. Pure stdlib, deterministic, no network, no stdin/stdout.

Model (calibrated on the 12 public practice snapshots):
  * A game is eligible when visits < 25,000. It breaks out when visits plus
    its next-30-days visits reach 100,000, so each game is scored by the
    ratio predicted_30d_visits / (100,000 - visits).
  * Level L is the mean of the last 3 daily counts; growth r is a log-linear
    slope of the nonzero daily counts (recent 7 days weighted 30%, all 14
    days 70%), shrunk by 0.6 because observed growth decays.
  * Predicted 30-day visits assume the game keeps growing at r for ~15 more
    days and then stays flat at that level.
  * One-day spikes are rejected: a game with a single day jumping to 3x
    the previous day's count in the last 4 days, or a game whose peak is
    not in the last 3 days and whose recent mean is under 60% of that peak,
    is a spiking/fading game that never breaks out in the practice data.  * Very young games (<5 nonzero days) have no usable slope, so they use a
    prior growth rate that rises with the platform-wide drift, penalised
    when their first days are already declining -- except a 3-4 day old
    launch that is clearly rising, whose own slope is trusted part-way --
    and are down-weighted (they break out mostly in viral weeks).
  * The week kind is read from the platform-wide drift (median log-slope of
    established games, visits >= 25,000): viral weeks drift up, quiet weeks
    drift down, no-breakout weeks drift down hardest. The pick cap follows
    the kind (viral 10, normal 8, quiet 3, none 3), and a week is answered
    with an empty list when the drift is very negative, the established
    games' level ratio is down, and no candidate looks strong -- picking
    anything in a no-breakout week scores 0, as does answering empty in a
    breakout week, so the empty call is made only on that joint evidence.
"""
import json
import math
import os

ELIGIBLE_MAX = 25000
TARGET = 100000
GROW_DAYS = 15.0      # how long observed growth is assumed to persist
SHRINK = 0.6          # observed log-slope decays to ~60% over the next 30d
W7 = 0.3              # weight of the last-7-days slope vs the 14-day slope
MIN_RATIO = 0.5       # only games predicted to cover half the gap are picked
SPIKE_JUMP = 3.0      # one day's count vs the previous day's (spike test)
FADE_FRAC = 0.6       # recent mean vs peak, when the peak is not recent
YOUNG_MIN_NZ = 5      # fewer nonzero days -> prior growth rate, no slope
YOUNG_BASE = 0.02     # prior daily growth for a brand-new game
YOUNG_DRIFT = 2.0     # extra prior growth per unit of platform drift
YOUNG_BLEND = 0.5     # how far to trust a 3-4 day old launch's own slope
CAPS = {"viral": 10, "normal": 8, "quiet": 3, "none": 3}


def log_slope(days):
    """Log-linear slope of daily counts over the nonzero days (0 if <3)."""
    xs, ys = [], []
    for i, v in enumerate(days):
        if v > 0:
            xs.append(i)
            ys.append(math.log(v))
    if len(xs) < 3:
        return 0.0
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def predict_30d(level, rate):
    """Visits over the next 30 days: grow at `rate` for GROW_DAYS, then flat."""
    if level <= 0:
        return 0.0
    if abs(rate) < 1e-9:
        return 30.0 * level
    grown = level * math.exp(rate * GROW_DAYS)
    ramp = level * math.exp(rate) * (math.exp(rate * GROW_DAYS) - 1) / (math.exp(rate) - 1)
    return ramp + (30.0 - GROW_DAYS) * grown


def score_game(game, drift):
    """Predicted 30-day visits / visits still needed; None if unpickable."""
    days = game.get("daily_visits") or []
    visits = game.get("visits") or 0
    gap = TARGET - visits
    if gap <= 0 or not days:
        return None, False
    n = len(days)
    nz = sum(1 for v in days if v > 0)
    if nz == 0:
        return None, False
    peak = max(days)
    peak_at = days.index(peak)
    recent = sum(days[-3:]) / min(3, n)
    # Fading after a peak: the peak is days old and recent traffic is far below it.
    if peak_at < n - 3 and recent < FADE_FRAC * peak:
        return None, False
    # One-day spike: a single day jumping to 3x the previous day's count
    # within the last 4 days. Steady growers rise ~1.1-1.8x per day; spikes
    # jump 12-40x in one day and then fade. (In the practice data the
    # largest such jump among breakouts is 2.3x.)
    for i in range(max(1, n - 4), n):
        if days[i - 1] >= 30 and days[i] >= SPIKE_JUMP * days[i - 1]:
            return None, False
    # Current level: mean of the last 3 days (all nonzero once a game is live).
    if min(days[-3:]) > 0:
        level = sum(days[-3:]) / 3.0
    else:
        vals = [v for v in days if v > 0][-3:]
        level = sum(vals) / len(vals)
    if level <= 0:
        return None, False
    if nz >= YOUNG_MIN_NZ:
        rate = SHRINK * (W7 * log_slope(days[-7:]) + (1 - W7) * log_slope(days))
        young = False
    else:
        rate = YOUNG_BASE + YOUNG_DRIFT * max(0.0, drift)
        if nz >= 3:
            # A 3-4 day old launch already declining is fading, not growing;
            # one clearly rising is worth trusting its slope part-way.
            s = log_slope(days)
            rate = max(rate + min(0.0, s), YOUNG_BLEND * SHRINK * max(0.0, s))
        young = True
    return predict_30d(level, rate) / gap, young


def week_kind(drift):
    if drift > 0.015:
        return "viral"
    if drift > -0.008:
        return "normal"
    if drift > -0.018:
        return "quiet"
    return "none"


def rank(snapshot):
    games = snapshot.get("games") or []
    eligible = [g for g in games
                if isinstance(g, dict) and (g.get("visits") or 0) < ELIGIBLE_MAX]
    if not eligible:
        return []
    # Platform-wide drift from the established games (visits >= 25,000).
    slopes, ratios = [], []
    for g in games:
        if not isinstance(g, dict) or (g.get("visits") or 0) < ELIGIBLE_MAX:
            continue
        days = g.get("daily_visits") or []
        if not days:
            continue
        slopes.append(log_slope(days))
        first = sum(days[:7]) / min(7, len(days))
        last = sum(days[-7:]) / min(7, len(days))
        if first > 0:
            ratios.append(math.log(last / first))
    slopes.sort()
    ratios.sort()
    drift = slopes[len(slopes) // 2] if slopes else 0.0
    level_ratio = ratios[len(ratios) // 2] if ratios else 0.0
    kind = week_kind(drift)
    young_factor = {"viral": 0.7, "normal": 0.4, "quiet": 0.2, "none": 0.1}[kind]
    scored = []
    for g in eligible:
        ratio, young = score_game(g, drift)
        if ratio is None:
            continue
        if young:
            ratio *= young_factor
        scored.append((ratio, str(g.get("id"))))
    if not scored:
        return []
    scored.sort(key=lambda t: (-t[0], t[1]))
    # A no-breakout week scores 1 only with an empty list, so answer empty
    # only when the drift, the established games' level change, and the best
    # candidate all agree that nothing can reach the target.
    if drift <= -0.016 and level_ratio <= -0.12 and scored[0][0] < 1.0:
        return []
    return [gid for ratio, gid in scored if ratio >= MIN_RATIO][:CAPS[kind]]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
    except OSError:
        names = []
    for name in names:
        case = name[:-3]
        try:
            with open(os.path.join(in_dir, name), "r", encoding="utf-8") as fh:
                snapshot = json.load(fh)
            ranked = rank(snapshot if isinstance(snapshot, dict) else {})
        except Exception:
            ranked = []
        try:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, case + ".out"), "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"ranked": ranked}) + "\n")
        except OSError:
            pass


if __name__ == "__main__":
    main()
