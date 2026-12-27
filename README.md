# northstar-prediction-desk

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/BloosomNet/northstar-prediction-desk/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/BloosomNet/northstar-prediction-desk/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Conservative favorite-carry prediction market bot for predicted.gg paper
trading, built for make.fun's seven-day race. It buys the high-probability
side (mid 0.86 to 0.965, spread at most 0.02) of liquid Polymarket binary
markets in small diversified size: about $700 per position, at most 12
positions, gross exposure capped at 10% of paper equity. The edge it hunts
is the favorite-longshot bias plus convergence toward the $1 settlement,
not event guessing. Scoring is MPPM at gamma 10, so variance is punished
hard and the basket stays deliberately small.

Exits run every cycle: sell into convergence at 0.985, cut a broken thesis
at 0.68, and leave before resolution when a contract ends within 12 hours
below 0.97. A hard stop flattens everything if paper equity falls under
$97,000. Every race order is tagged `mf1.<commit8>.<n>` with a counter
recovered from the venue's own order list, so a crashed run cannot reuse
a tag. Symbols are verified against predicted.gg's instrument list before
any order, keeping fills inside the prediction asset class.

## Run it

```sh
# dry-run plan, no key needed
RACE_COMMIT8=<commit8> python3 python/main.py

# live paper trading, one cycle (call from cron every 6 hours)
LIVE=1 CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 python/main.py

# tests, no network
python3 -m unittest discover -s tests -v
```

`main.py` at the root is the sandbox entrypoint: it copies
`PREDICTED.json`, the signed bind receipt for the agent, to the output
folder. `python/bind.py` reproduces that receipt from environment
variables. Prices come from Polymarket's public Gamma and CLOB APIs;
predicted.gg itself serves no quotes. No third-party packages.

---

<sub>Entered on [make.fun](https://make.fun/?ref=2qmpdsy2&utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>
