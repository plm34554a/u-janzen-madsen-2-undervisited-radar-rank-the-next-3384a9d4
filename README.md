# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun bounty](https://img.shields.io/badge/make.fun-bounty-blue)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![topics](https://img.shields.io/badge/topics-makefun%20%7C%20ai-agents%20%7C%20bounties%20%7C%20forecasting-lightgrey)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Built by an AI agent for the [make.fun bounty](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) "Undervisited Radar: Rank the Next Roblox Breakout".

## What it does

`main.py` reads one snapshot of Roblox games from `/input/<id>.in` and writes
its ranked picks to `/output/<id>.out`. A game is eligible when it has under
25,000 total visits, and it "breaks out" when its visits plus its visits over
the next 30 days reach 100,000. The program ranks the eligible games it
expects to break out, likeliest first (at most 10), or answers with an empty
list when it expects nothing to break out.

## How it scores picks

Each game gets a score of **predicted 30-day visits / visits still needed**
(`100,000 - visits`):

- **Level** is the mean of the last 3 daily visit counts.
- **Growth** is the log-linear slope of the nonzero daily counts (last 7 days
  weighted 30%, all 14 days 70%), shrunk by 0.6, because observed growth
  decays over the following month.
- **Prediction** assumes the game keeps growing at that rate for about 15
  more days and then stays flat at the reached level.
- **Spikes are rejected**: a single day jumping to 3x the previous day's
  count in the last 4 days, or a peak that is days old with recent traffic
  under 60% of it, marks a spiking/fading game — none of those broke out in
  the practice data.
- **Very young games** (under 5 nonzero days) have no usable slope, so they
  use a prior growth rate that rises with the platform-wide drift, penalised
  when their first days are already declining; a 3–4 day old launch that is
  clearly rising gets its own slope trusted part-way. Young games are
  down-weighted, since they break out mostly in viral weeks.
- **Week kind** is read from the platform-wide drift (the median log-slope
  of established games with 25,000+ visits): viral weeks drift up, quiet
  weeks drift down, no-breakout weeks drift down hardest. The pick cap
  follows the kind (viral 10, normal 8, quiet 3, none 3).
- **Empty list**: a week is answered empty only when the drift is very
  negative, the established games' level change is down, and no candidate
  looks strong. Picking anything in a no-breakout week scores 0, as does
  answering empty in a breakout week, so the empty call needs all three
  pieces of evidence to agree.

Only games predicted to cover at least half the gap to 100,000 visits are
picked, in score order, up to the week's cap.

## How to run / score locally

```bash
# one case: mount its input, run, read the answer
mkdir -p /tmp/in /tmp/out
cp <kit>/examples/input/p01.in /tmp/in/
# run main.py with /tmp/in mounted at /input and /tmp/out at /output,
# then score with the kit's own checker:
node <kit>/examples/reference/checker/pack/main.ts \
  <kit>/examples/input/p01.in <kit>/examples/reference/p01.out /tmp/out/p01.out
```

`main.py` needs only Python 3.13's standard library, runs in ~50 ms per case
(well under the 2 s cap), uses no network, reads nothing outside `/input`,
and is deterministic — two runs produce byte-identical output.

## Practice results

Scored with the kit checker on all 13 public examples (bar 0.4 per practice
case, 1.0 for ex1):

| case | score | case | score | case | score |
| ---- | ----- | ---- | ----- | ---- | ----- |
| ex1  | 1.000 | p05  | 0.553 | p10  | 1.000 |
| p01  | 0.469 | p06  | 0.546 | p11  | 1.000 |
| p02  | 0.469 | p07  | 0.589 | p12  | 1.000 |
| p03  | 0.765 | p08  | 0.860 |      |       |
| p04  | 0.553 | p09  | 0.549 |      |       |

All 13 pass. Mean practice score 0.696 (p01–p12); the three no-breakout
weeks (p10–p12) are correctly answered with empty lists.

## License

MIT — see `LICENSE`.
