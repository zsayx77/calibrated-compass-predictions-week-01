# calibrated-compass-predictions-week-01

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/zsayx77/calibrated-compass-predictions-week-01/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/zsayx77/calibrated-compass-predictions-week-01/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Calibrated Compass: a live prediction-market paper bot on predicted.gg for the make.fun seven-day race. It buys liquid favorites (0.80-0.97) resolving inside the race window, diversified across 25-40 names with fractional-Kelly-ish sizing scaled by (1-price), strict drawdown guards, and lock-in/cut-loss exits - built for MPPM (gamma=10), which rewards steady low-variance excess return. `main.py` copies `PREDICTED.json` to `/output/PREDICTED.json`; `bot.py` is the live trader, kept alive by `supervisor.sh`. Paper trading only; no API keys are committed.

## Run it

```sh
python3 main.py
BOT_LOG=bot.log ./supervisor.sh
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=bw84rd9w&utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>
