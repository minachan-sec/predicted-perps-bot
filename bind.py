"""Bind-by-receipt helper: places the far-below-touch resting BTC-USD limit
order carrying the deterministic mf1: nonce and writes PREDICTED.json.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE.
Stdlib only. The $1 limit never fills, so it adds no fill to the record.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SLUG = "predicted-perps-week-01"


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    base = (os.environ.get("PREDICTED_API_URL") or "https://api.predicted.gg").rstrip("/")
    nonce = bind_nonce(os.environ["MAKEFUN_ACCOUNT_ID"], os.environ["PREDICTED_AGENT_ID"])
    body = {"client_order_id": nonce, "symbol": "BTC-USD", "asset_class": "crypto",
            "side": "buy", "type": "limit", "qty": "0.0001", "limit_price": "1",
            "time_in_force": "gtc"}
    req = Request(f"{base}/v1/orders", data=json.dumps(body).encode(), method="POST",
                  headers={"Authorization": f"Bearer {os.environ['CT_API_KEY']}",
                           "Content-Type": "application/json", "Accept": "application/json",
                           "User-Agent": "harbor-perps-bind/1.0"})
    try:
        with urlopen(req, timeout=45) as resp:
            accepted = json.loads(resp.read().decode())
    except HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}", file=sys.stderr)
        return 1
    out = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))
    out.write_text(json.dumps({"handle": os.environ["PREDICTED_AGENT_HANDLE"],
                               "order": accepted["order"], "receipt": accepted["receipt"]},
                              indent=2) + "\n")
    print(f"bind nonce {nonce} written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
