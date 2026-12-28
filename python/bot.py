"""Harbor Perps — live crypto perpetuals bot for predicted-perps-week-01.

Strategy (see NOTES.md for the selection evidence): funding-carry with a
trend tilt, sized for MPPM(gamma=10), not for raw return.

- Universe: BTC/ETH/SOL perpetuals on predicted.gg (paper, $100k equity).
- Signal per asset: target fraction of equity =
    clamp(trend_48h_daily * 6,    -0.25, +0.25)           # follow the prevailing drift
  + clamp(-funding_hourly * 1500, -0.12, +0.12)           # carry tilt: fade the side paying funding
  capped at +/-0.25 per asset, gross capped at 0.65 of equity.
  Funding and mark prices come from Hyperliquid's public info API
  (metaAndAssetCtxs); predicted.gg itself serves no quotes.
- Risk: a UTC-day stop flattens everything at -0.35% day equity and sits
  out until the next UTC day; positions are flattened ahead of the
  deadline lock. Gross <= 0.65x keeps liquidation effectively impossible.
- Execution: rebalance only when a position is >3% of equity away from
  target and at least 15 minutes since that asset last traded, so fills
  clear the >=10 gate without churn. Every order is tagged
  mf1.<commit8>.<n>.

Environment: CT_API_KEY, RACE_COMMIT8 required; PREDICTED_API_URL /
CT_API_URL, STATE_FILE, POLL_INTERVAL_SEC, ONCE optional. Stdlib only.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

USER_AGENT = "harbor-perps-bot/1.0"
ASSETS = ["BTC", "ETH", "SOL"]
QTY_INCREMENT = {"BTC": 0.00001, "ETH": 0.0001, "SOL": 0.01}  # venue qty steps
DEADLINE_FLATTEN_TS = datetime(2027, 1, 2, 23, 30, tzinfo=timezone.utc).timestamp()
CARRY_GAIN = 1500.0
CARRY_CAP = 0.12
TREND_GAIN = 6.0
TREND_CAP = 0.25
ASSET_CAP = 0.25
GROSS_CAP = 0.65
REBALANCE_BAND = 0.03       # fraction of equity
MIN_TRADE_GAP_SEC = 15 * 60
DAILY_STOP = -0.0035


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def http_json(url: str, payload: Any = None, api_key: str | None = None) -> Any:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = Request(url, data=data, method="GET" if payload is None else "POST", headers=headers)
    try:
        with urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} {url}: {exc.read().decode(errors='replace')[:300]}") from exc


class Bot:
    def __init__(self) -> None:
        self.base = (os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL")
                     or "https://api.predicted.gg").rstrip("/")
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        if not re.fullmatch(r"[0-9a-f]{8}", self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars")
        self.state_path = Path(os.environ.get("STATE_FILE", "harbor-perps-state.json"))
        self.state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text())
        except Exception:
            return {"seq": int(time.time()), "day": "", "day_start_equity": 0.0,
                    "stopped_day": "", "last_trade": {}, "prices": {}}

    def _save_state(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def market_data(self) -> dict[str, dict[str, float]]:
        """Mark price, hourly funding, 24h change per asset from Hyperliquid."""
        meta, ctxs = http_json("https://api.hyperliquid.xyz/info",
                               {"type": "metaAndAssetCtxs"})
        out: dict[str, dict[str, float]] = {}
        for asset, ctx in zip(meta["universe"], ctxs):
            name = asset["name"]
            if name in ASSETS:
                mark = float(ctx["markPx"]); prev = float(ctx["prevDayPx"])
                out[name] = {"mark": mark, "funding": float(ctx["funding"]),
                             "day_change": mark / prev - 1.0 if prev > 0 else 0.0}
        return out

    def trend_daily(self, asset: str, mark: float, day_change: float) -> float:
        """48h drift estimate per day from our own sampled marks.

        Until 12h of samples exist, fall back to the venue's 24h change.
        """
        hist = self.state["prices"].setdefault(asset, [])
        now = time.time()
        hist.append([now, mark])
        cutoff = now - 48 * 3600
        hist[:] = [p for p in hist if p[0] >= cutoff][-3000:]
        if len(hist) >= 720 and hist[-1][0] - hist[0][0] > 12 * 3600:
            span_days = (hist[-1][0] - hist[0][0]) / 86400.0
            return (mark / hist[0][1] - 1.0) / span_days
        return day_change

    def targets(self, md: dict[str, dict[str, float]]) -> dict[str, float]:
        tgt = {}
        for asset in ASSETS:
            d = md[asset]
            carry = clamp(-d["funding"] * CARRY_GAIN, -CARRY_CAP, CARRY_CAP)
            tilt = clamp(self.trend_daily(asset, d["mark"], d["day_change"]) * TREND_GAIN,
                         -TREND_CAP, TREND_CAP)
            tgt[asset] = clamp(carry + tilt, -ASSET_CAP, ASSET_CAP)
        gross = sum(abs(v) for v in tgt.values())
        if gross > GROSS_CAP:
            tgt = {k: v * GROSS_CAP / gross for k, v in tgt.items()}
        return tgt

    def order(self, asset: str, delta_notional: float, mark: float) -> bool:
        inc = QTY_INCREMENT[asset]
        qty = math.floor(abs(delta_notional) / mark / inc) * inc
        if qty <= 0:
            return False
        self.state["seq"] += 1
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        body = {"client_order_id": cid, "symbol": f"{asset}-PERP.HYPERLIQUID",
                "asset_class": "crypto", "side": "buy" if delta_notional > 0 else "sell",
                "type": "market", "qty": f"{qty:.6f}", "time_in_force": "gtc"}
        try:
            acc = http_json(f"{self.base}/v1/orders", body, self.key)
        except Exception as exc:
            log(f"{asset} order refused ({cid}): {exc}")
            return False
        order = acc.get("order", {}) if isinstance(acc, dict) else {}
        log(f"{body['side']} {qty:.6f} {asset}-PERP (${abs(delta_notional):,.0f}) "
            f"id={cid} status={order.get('status', 'accepted')}")
        self.state["last_trade"][asset] = time.time()
        return True

    def step(self) -> None:
        account = http_json(f"{self.base}/v1/account", api_key=self.key)
        equity = float(account.get("equity") or 0.0)
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        pos_doc = http_json(f"{self.base}/v1/positions", api_key=self.key)
        positions = {str(p["symbol"]): float(p.get("qty") or 0.0)
                     for p in pos_doc.get("items", [])}
        md = self.market_data()
        if len(md) < len(ASSETS):
            log(f"market data incomplete ({sorted(md)}), cycle skipped")
            return

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.state["day"] != today:
            self.state["day"] = today
            self.state["day_start_equity"] = equity
        day_ret = equity / self.state["day_start_equity"] - 1.0 if self.state["day_start_equity"] else 0.0
        flatten = time.time() >= DEADLINE_FLATTEN_TS
        if day_ret <= DAILY_STOP and self.state["stopped_day"] != today:
            self.state["stopped_day"] = today
            log(f"daily stop hit ({day_ret:.3%}), flattening for {today}")
        stopped = self.state["stopped_day"] == today

        tgt = {a: 0.0 for a in ASSETS} if (flatten or stopped) else self.targets(md)
        for asset in ASSETS:
            mark = md[asset]["mark"]
            current = positions.get(f"{asset}-PERP.HYPERLIQUID", 0.0) * mark
            delta = tgt[asset] * equity - current
            urgent = flatten or stopped
            if abs(delta) < REBALANCE_BAND * equity and not (urgent and abs(current) > 0.005 * equity):
                continue
            if not urgent and time.time() - self.state["last_trade"].get(asset, 0) < MIN_TRADE_GAP_SEC:
                continue
            # one order may open/add at most 25% of equity
            delta = clamp(delta, -0.24 * equity, 0.24 * equity)
            self.order(asset, delta, mark)
        self._save_state()
        log(f"equity ${equity:,.2f} day {day_ret:+.3%} targets "
            + " ".join(f"{a}:{tgt[a]:+.2f}" for a in ASSETS)
            + " funding " + " ".join(f"{a}:{md[a]['funding']*100:+.4f}%/h" for a in ASSETS))


def main() -> int:
    bot = Bot()
    poll = max(20, int(os.environ.get("POLL_INTERVAL_SEC", "60")))
    log(f"Harbor Perps up: commit8={bot.commit8} gross_cap={GROSS_CAP} daily_stop={DAILY_STOP}")
    while True:
        try:
            bot.step()
        except Exception as exc:
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
