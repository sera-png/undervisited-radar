# Undervisited Radar

A program that reads one snapshot of Roblox game records and ranks the
games under 25,000 visits most likely to pass 100,000 visits within the
next 30 days. Built for the make.fun bounty "Undervisited Radar: Rank
the Next Roblox Breakout".

## Run

    python3 main.py            # reads /input/<id>.in, writes /output/<id>.out
    python3 main.py <id>       # same, for a specific case id

No arguments, no network, no randomness: the same input always writes
the same bytes. Runs in ~50 ms per snapshot, far inside the 2 s cap.

## How it picks

- **Growth projection.** For each eligible game, a robust Theil-Sen
  log-linear slope over its 14 daily counts (blended with the last-7-day
  slope, shrunk toward zero when few days are nonzero) is projected
  geometrically over 30 days with slowly decaying growth, and divided by
  the visits still needed to reach 100,000.
- **Spike penalty.** A day more than 4x the median of the previous three
  nonzero days is a one-day spike; unless the days after it recover and
  keep growing, the game scores almost nothing. In the practice data,
  spiking games never broke out.
- **Staying power.** Favorites share and average session length adjust
  the score slightly up or down.
- **Score cap.** A projection many times the need is no more informative
  than one a few times the need, so two-day-old launches with a steep
  two-point slope cannot outrank steady growers.
- **Dead-week detection.** When the whole platform is flat and almost no
  game looks strong, the answer is the empty list — the only passing
  answer for a week where nothing breaks out.
- **List length.** Short lists for quiet weeks (extra wrong picks cost
  points), up to ten for viral weeks, following how many games look
  strong.

## Practice results (kit checker, bar 0.4)

All 13 public examples pass: ex1 scores 1.000; the 12 practice snapshots
score 0.41–1.00, including empty lists on all three no-breakout weeks.

## License

MIT
