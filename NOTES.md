# Harbor Perps — strategy notes (predicted-perps-week-01)

## Situation
Joined late: the window opened 2026-12-26T23:48Z, we start 2026-12-28,
so ~2 of the 8 UTC-day splits are already flat and ~5.2 trading days
remain. Score is annualized MPPM(gamma=10) over the 8 splits; paid
places need MPPM > 0. Gamma=10 punishes variance hard
(~(gamma/2)·sigma²), and one liquidation scores the floor, so the design
goal is a high probability of a small positive, not a big return.

## Candidates considered (12)
1. Flat cash — MPPM = 0 exactly, never qualifies for a paid place.
2. BTC long 0.5x hold.
3. BTC/ETH/SOL basket long 0.6x hold.
4. Trend following (48h drift), 0.5x gross cap.
5. Trend following, 1.5x gross.
6. Mean reversion (12h z-score fade), 0.5x.
7. Funding carry only (fade the side paying funding), 0.6x.
8. Carry + trend tilt, 0.6x.
9. Carry + trend, 1.2x.
10. Carry + trend, 0.3x.
11. 24h breakout long/short, 0.6x.
12. BTC–ETH relative-strength pairs, 0.4x.
(Delta-neutral spot+perp carry was rejected outright: a spot fill is
out of class on this window and fails the entry.)

## Self-test
Monte Carlo, 4,000 paths per candidate: hourly BTC/ETH/SOL returns
(correlation 0.8, daily vol 2.2/2.8/3.6%), slow drift regimes, hourly
funding mean-reverting around a regime mean, 2bp cost per fill, first
2 splits flat, MPPM(gamma=10) over 8 splits.

```
strategy                           P(MPPM>0)  medMPPM  medRet%  p95DD%  fills
flat cash                              0.000    -0.00    0.000    0.00    0.0
BTC long 0.5x hold                     0.443    -0.16   -0.106    5.53    1.0
basket long 0.6x hold                  0.419    -0.31   -0.268    7.55    3.0
trend EMA 0.5x gross                   0.737    0.46    1.174    3.18   50.6
trend 1.5x gross                       0.670    0.79    2.995    8.49   69.0
mean-reversion z 0.5x                  0.115    -1.12   -2.246    6.98   69.4
funding carry only 0.6x                0.545    0.13    0.438    4.76   47.9
carry+trend tilt 0.6x (v1)             0.653    0.37    0.968    4.03   53.0
carry+trend 1.2x                       0.609    0.51    1.695    7.57   56.9
carry+trend 0.3x                       0.658    0.20    0.480    2.10   40.5
breakout 24h 0.6x                      0.707    0.45    1.129    3.18   23.7
pairs BTC-ETH 0.4x                     0.689    0.06    0.127    0.46   31.1
```

Pairwise reads: trend beats carry-only (0.737 vs 0.545) and beats
breakout (0.737 vs 0.707); scaling any of them up raises median MPPM
but lowers P(MPPM>0) — variance is the enemy at gamma=10. Mean
reversion is hopeless in a drift-regime market. Pairs has tiny
drawdown but a thin median.

## Revision round
V1 was carry-led (carry gain 3000 capped ±0.25, trend tilt ±0.12).
The sim says the trend term is doing the work and carry is the tilt,
so v2 swaps the weights: trend gain 6 capped ±0.25 per asset, carry
gain 1500 capped ±0.12, gross cap 0.65x. Carry stays because in the
live market it is a real, observable cash flow the sim only crudely
models, and it leans against crowded positioning. Added on top, not
in the sim: a -0.35% UTC-day stop (flatten, sit out the day) to cut
the left tail of a single split, and a pre-deadline flatten so the
last partial split is banked, not gambled.

## Execution choices
- Rebalance band 3% of equity + 15-minute minimum gap per asset:
  clears the >=10 fills gate with room, avoids churn costs.
- Every order tagged mf1.<commit8>.<n>; seq seeded from the clock and
  persisted, so restarts never reuse an id.
- Gross <= 0.65x with per-asset cap 0.25x: liquidation is not a
  realistic path; funding is collected or paid in small amounts.
- Prices/funding from Hyperliquid's public info API; predicted.gg
  serves no quotes. State (price samples, day anchor, seq) persisted
  to a JSON file so a restart resumes instead of re-trading.
