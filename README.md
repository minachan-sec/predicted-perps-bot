# Harbor Perps — predicted-perps-week-01

[![make.fun bounty](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/minachan-sec/predicted-perps-bot/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/minachan-sec/predicted-perps-bot/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

Entry for the [make.fun](https://make.fun) bounty
[Race a live crypto perps bot on predicted.gg for a week](https://make.fun/bounty/predicted-perps-week-01):
seven days of live crypto perpetuals paper trading on predicted.gg,
ranked by annualized MPPM(gamma=10) over UTC-day splits.

## Strategy

Trend-led with a funding-carry tilt, sized for MPPM(gamma=10) rather
than raw return (see [NOTES.md](NOTES.md) for the candidate set and
Monte Carlo selection):

- Universe: BTC/ETH/SOL perpetuals (`<BASE>-PERP.HYPERLIQUID`).
- Per-asset target = clamp(48h trend × 6, ±0.25) + clamp(−funding × 1500, ±0.12)
  of equity; gross capped at 0.65x.
- −0.35% UTC-day stop flattens and sits out the day; positions flatten
  ahead of the deadline lock.
- Rebalance band 3% of equity, 15-minute minimum gap per asset.
- Every order tagged `mf1.<commit8>.<n>`.

## Layout

- `main.py` — sandbox entrypoint: copies `PREDICTED.json` to `/output/`.
- `python/bot.py` — the live bot (stdlib only). Env: `CT_API_KEY`,
  `RACE_COMMIT8`, optional `STATE_FILE`, `POLL_INTERVAL_SEC`, `ONCE`.
- `bind.py` — places the far-below-touch bind order, writes `PREDICTED.json`.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the
  fresh predicted.gg agent.

Prices and funding come from Hyperliquid's public info API;
predicted.gg serves no quotes. No keys are committed anywhere.
