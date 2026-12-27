"""Bind-by-receipt helper: places the resting BTC-USD bind order and
writes PREDICTED.json {handle, order, receipt} at the repo root.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE, COMPETITION_SLUG (default
predicted-predictions-week-01), PREDICTED_API_URL.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main() -> int:
    slug = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    api_key = os.environ["CT_API_KEY"]
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
    payload = {
        "client_order_id": bind_nonce(slug, account_id, agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = Request(base + "/v1/orders", data=json.dumps(payload).encode(), method="POST",
                  headers={"Content-Type": "application/json", "Accept": "application/json",
                           "User-Agent": "northstar-prediction-desk",
                           "Authorization": f"Bearer {api_key}"})
    with urlopen(req, timeout=30) as resp:
        doc = json.loads(resp.read().decode())
    out = {"handle": handle, "order": doc.get("order", {}), "receipt": doc.get("receipt", {})}
    target = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    target.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {target} for {handle}, order status {out['order'].get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
