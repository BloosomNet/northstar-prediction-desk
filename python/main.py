"""Northstar Prediction Desk: conservative favorite-carry bot for predicted.gg.

One cycle per run (cron every 6 hours). Buys the high-probability side of
liquid Polymarket binary markets in small diversified size, exits on
convergence, thesis break, or imminent resolution. Paper trading only;
the API key comes from the environment and is never logged or committed.

Env: CT_API_KEY (LIVE=1 only), RACE_COMMIT8, LIVE=1, STATE_PATH,
PREDICTED_API_URL (default https://api.predicted.gg).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER_AGENT = "northstar-prediction-desk"
GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB_BOOKS = "https://clob.polymarket.com/books"
MIN_PRICE, MAX_PRICE = 0.86, 0.985
MAX_SPREAD = 0.02
MIN_VOLUME24 = 20000.0
MIN_DAYS, MAX_DAYS = 1.0, 800.0
MAX_POSITIONS = 12
TARGET_USD = 700.0
GROSS_CAP_FRAC = 0.10
ORDER_CAP_FRAC = 0.02
TAKE_PROFIT = 0.995
CUT_LOSS = 0.68
HARD_STOP_EQUITY = 97000.0
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


def log_event(payload: dict[str, Any]) -> None:
    print(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), **payload}, sort_keys=True))


def http_json(url: str, payload: Any = None, headers: dict[str, str] | None = None,
              method: str | None = None, retries: int = 2) -> Any:
    body = json.dumps(payload).encode() if payload is not None else None
    hdrs = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    last: Exception | None = None
    for attempt in range(retries + 1):
        req = Request(url, data=body, method=method or ("POST" if body else "GET"), headers=hdrs)
        try:
            with urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            text = exc.read().decode(errors="replace")[:300]
            if exc.code >= 500 and attempt < retries:
                last = RuntimeError(f"HTTP {exc.code}: {text}")
                continue
            raise RuntimeError(f"HTTP {exc.code} {url}: {text}") from exc
        except (URLError, TimeoutError, OSError, HTTPException) as exc:
            last = exc
            if attempt < retries:
                continue
    raise RuntimeError(f"network error {url}: {last}") from last


class Venue:
    def __init__(self, base_url: str, api_key: str) -> None:
        self.base = base_url.rstrip("/")
        self.key = api_key

    def get(self, path: str) -> Any:
        return http_json(self.base + path, headers={"Authorization": f"Bearer {self.key}"})

    def order(self, payload: dict[str, Any]) -> dict[str, Any]:
        # One retry with the identical payload: client_order_id is the
        # idempotency key, so a replay cannot double-fill.
        try:
            return http_json(self.base + "/v1/orders", payload,
                             headers={"Authorization": f"Bearer {self.key}"}, retries=0)
        except RuntimeError as exc:
            if "HTTP 4" in str(exc):
                raise
            return http_json(self.base + "/v1/orders", payload,
                             headers={"Authorization": f"Bearer {self.key}"}, retries=0)


def symbol_for(slug: str, side: str, token: str = "") -> str:
    # Venue naming rule: symbols cap at 64 chars; a long slug is truncated
    # and disambiguated with the first 8 hex of sha256("<NAME>:<token>").
    import hashlib
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[:room - 9].rstrip('_')}_{digest}"
    return name + suffix


def parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            out = json.loads(raw)
            return out if isinstance(out, list) else []
        except json.JSONDecodeError:
            return []
    return []


@dataclass
class Candidate:
    symbol: str
    token_id: str
    gamma_price: float
    volume24: float
    ends_at: float
    mid: float = 0.0
    spread: float = 1.0

    @property
    def rank_score(self) -> float:
        return self.volume24 * max(0.0, 1.0 - self.spread * 10.0)


def fetch_gamma_markets(pages: int = 10) -> list[dict[str, Any]]:
    markets: list[dict[str, Any]] = []
    for page in range(pages):
        qs = urlencode({"active": "true", "closed": "false", "order": "volume24hr",
                        "ascending": "false", "limit": 100, "offset": page * 100})
        doc = http_json(f"{GAMMA}?{qs}")
        if isinstance(doc, list):
            markets.extend(m for m in doc if isinstance(m, dict))
    return markets


def candidates_from_markets(markets: list[dict[str, Any]], now: float) -> list[Candidate]:
    out: list[Candidate] = []
    for m in markets:
        outcomes = [str(o).lower() for o in parse_json_list(m.get("outcomes"))]
        if outcomes != ["yes", "no"]:
            continue
        slug = str(m.get("slug") or "")
        prices = parse_json_list(m.get("outcomePrices"))
        tokens = parse_json_list(m.get("clobTokenIds"))
        if not slug or len(prices) < 2 or len(tokens) < 2:
            continue
        try:
            yes_price = float(prices[0])
            volume = float(m.get("volume24hr") or 0.0)
            ends_at = datetime.fromisoformat(str(m["endDate"]).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError, KeyError):
            continue
        days = (ends_at - now) / 86400.0
        if volume < MIN_VOLUME24 or not (MIN_DAYS <= days <= MAX_DAYS):
            continue
        side, price, token = ("YES", yes_price, str(tokens[0])) if yes_price >= 0.5 \
            else ("NO", 1.0 - yes_price, str(tokens[1]))
        if MIN_PRICE <= price <= MAX_PRICE:
            out.append(Candidate(symbol_for(slug, side, token), token, price, volume, ends_at))
    return out


def attach_book_prices(cands: list[Candidate]) -> list[Candidate]:
    if not cands:
        return []
    books = http_json(CLOB_BOOKS, [{"token_id": c.token_id} for c in cands])
    by_token: dict[str, dict[str, Any]] = {}
    if isinstance(books, list):
        for b in books:
            if isinstance(b, dict) and b.get("asset_id"):
                by_token[str(b["asset_id"])] = b
    kept: list[Candidate] = []
    for c in cands:
        book = by_token.get(c.token_id)
        if not book:
            continue
        bids = [float(x["price"]) for x in book.get("bids") or [] if isinstance(x, dict)]
        asks = [float(x["price"]) for x in book.get("asks") or [] if isinstance(x, dict)]
        if not bids or not asks:
            continue
        c.mid = (max(bids) + min(asks)) / 2.0
        c.spread = min(asks) - max(bids)
        if MIN_PRICE <= c.mid <= MAX_PRICE and c.spread <= MAX_SPREAD:
            kept.append(c)
    kept.sort(key=lambda c: c.rank_score, reverse=True)
    return kept


def load_state(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text())
        return doc if isinstance(doc, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def max_tagged_counter(orders: list[dict[str, Any]], commit8: str) -> int:
    pattern = re.compile(rf"^mf1\.{re.escape(commit8)}\.(\d+)$")
    best = 0
    for item in orders:
        cid = item.get("client_order_id") if isinstance(item, dict) else None
        match = pattern.match(cid.strip()) if isinstance(cid, str) else None
        if match:
            best = max(best, int(match.group(1)))
    return best


def fetch_orders(venue: Venue) -> list[dict[str, Any]]:
    orders: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(10):
        path = "/v1/orders?limit=100" + (f"&cursor={cursor}" if cursor else "")
        doc = venue.get(path)
        items = doc.get("items") or doc.get("orders") or [] if isinstance(doc, dict) else []
        orders.extend(i for i in items if isinstance(i, dict))
        cursor = doc.get("next_cursor") if isinstance(doc, dict) else None
        if not cursor:
            break
    return orders


def verified_symbols(venue: Venue, wanted: list[str]) -> set[str]:
    # Per-symbol lookup: the full instrument list is a large response that
    # some egress proxies truncate mid-body.
    from urllib.parse import quote
    symbols: set[str] = set()
    for symbol in wanted:
        try:
            doc = venue.get(f"/v1/instruments/{quote(symbol, safe='')}")
        except RuntimeError:
            continue
        item = doc.get("instrument") or doc if isinstance(doc, dict) else {}
        if isinstance(item, dict) and item.get("tradable") and not item.get("close_only") \
                and item.get("asset_class") == "prediction":
            symbols.add(symbol)
    return symbols


def run_cycle(commit8: str, live: bool, state_path: Path, base_url: str, api_key: str) -> int:
    state = load_state(state_path)
    if state.get("halted"):
        log_event({"event": "halted_skip"})
        return 0
    venue = Venue(base_url, api_key)
    equity = 100000.0
    positions: dict[str, dict[str, Any]] = {}
    if live:
        account = venue.get("/v1/account")
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            log_event({"event": "cycle_aborted", "reason": "bad_equity"})
            return 0
        pos_doc = venue.get("/v1/positions")
        for item in (pos_doc.get("items") or []) if isinstance(pos_doc, dict) else []:
            if isinstance(item, dict) and float(item.get("qty") or 0) != 0:
                positions[str(item["symbol"])] = item
    counter = int(state.get("counter") or 0)
    if live:
        try:
            counter = max(counter, max_tagged_counter(fetch_orders(venue), commit8))
        except RuntimeError as exc:
            log_event({"event": "counter_recovery_failed", "reason": str(exc)[:200]})

    def place(symbol: str, side: str, qty: str, why: str, mid: float) -> bool:
        nonlocal counter
        counter += 1
        cid = f"mf1.{commit8}.{counter}"
        payload = {"client_order_id": cid, "symbol": symbol, "asset_class": "prediction",
                   "side": side, "type": "market", "qty": qty, "time_in_force": "gtc"}
        if not live:
            log_event({"event": "planned_order", "symbol": symbol, "side": side, "qty": qty,
                       "mid": mid, "why": why, "client_order_id": cid, "accepted": False})
            return True
        try:
            resp = venue.order(payload)
            order = resp.get("order") or {}
            log_event({"event": "order", "symbol": symbol, "side": side, "qty": qty, "mid": mid,
                       "why": why, "client_order_id": cid, "accepted": True,
                       "status": order.get("status"), "filled_qty": order.get("filled_qty")})
            state["counter"] = counter
            save_state(state_path, state)
            return True
        except RuntimeError as exc:
            log_event({"event": "order_failed", "symbol": symbol, "side": side, "qty": qty,
                       "why": why, "client_order_id": cid, "reason": str(exc)[:300]})
            state["counter"] = counter
            save_state(state_path, state)
            return False

    now = time.time()
    try:
        markets = fetch_gamma_markets()
        cands = attach_book_prices(candidates_from_markets(markets, now))
    except RuntimeError as exc:
        log_event({"event": "cycle_aborted", "reason": f"price_fetch_failed: {exc}"[:300]})
        return 0
    by_symbol = {c.symbol: c for c in cands}
    # Token lookup for held symbols not in today's candidate list: rebuild
    # from all Yes/No markets regardless of price filters.
    held_lookup: dict[str, Candidate] = {}
    for m in markets:
        outcomes = [str(o).lower() for o in parse_json_list(m.get("outcomes"))]
        if outcomes != ["yes", "no"]:
            continue
        slug = str(m.get("slug") or "")
        tokens = parse_json_list(m.get("clobTokenIds"))
        prices = parse_json_list(m.get("outcomePrices"))
        if not slug or len(tokens) < 2 or len(prices) < 2:
            continue
        try:
            ends_at = datetime.fromisoformat(str(m["endDate"]).replace("Z", "+00:00")).timestamp()
            volume = float(m.get("volume24hr") or 0.0)
        except (TypeError, ValueError, KeyError):
            continue
        for side, idx in (("YES", 0), ("NO", 1)):
            sym = symbol_for(slug, side, str(tokens[idx]))
            held_lookup[sym] = Candidate(
                sym, str(tokens[idx]), float(prices[idx]), volume, ends_at)
    held_priced = attach_book_prices([held_lookup[s] for s in positions if s in held_lookup]) \
        if positions else []
    held_mid = {c.symbol: c for c in held_priced}

    if live and equity < HARD_STOP_EQUITY:
        for symbol, item in positions.items():
            if symbol.endswith(".POLYMARKET"):
                place(symbol, "sell", str(abs(float(item["qty"]))), "hard_stop", 0.0)
        state["halted"] = True
        save_state(state_path, state)
        log_event({"event": "hard_stop", "equity": equity})
        return 0

    for symbol, item in list(positions.items()):
        if not symbol.endswith(".POLYMARKET"):
            continue
        cand = held_mid.get(symbol)
        if cand is None:
            continue
        qty = str(abs(float(item["qty"])))
        if cand.mid >= TAKE_PROFIT:
            place(symbol, "sell", qty, "take_profit", cand.mid)
            positions.pop(symbol, None)
        elif cand.mid <= CUT_LOSS:
            place(symbol, "sell", qty, "cut_loss", cand.mid)
            positions.pop(symbol, None)
        elif cand.ends_at - now < 12 * 3600 and cand.mid < 0.97:
            place(symbol, "sell", qty, "pre_resolution_exit", cand.mid)
            positions.pop(symbol, None)

    held_value = sum(abs(float(i["qty"])) * (held_mid[s].mid if s in held_mid else 0.9)
                     for s, i in positions.items() if s.endswith(".POLYMARKET"))
    slots = MAX_POSITIONS - len([s for s in positions if s.endswith(".POLYMARKET")])
    if slots <= 0:
        log_event({"event": "basket_full", "positions": len(positions)})
        return 0
    verified: set[str] | None = None
    if live:
        try:
            verified = verified_symbols(venue, [c.symbol for c in cands])
        except RuntimeError as exc:
            log_event({"event": "cycle_aborted", "reason": f"instruments_failed: {exc}"[:200]})
            return 0
    bought = 0
    # Correlation guard: one basket slot per story. Candidates sharing a
    # distinctive symbol token (CUBA, IRAN, FED...) with a held or newly
    # bought contract are skipped, so one headline cannot sink the basket.
    stop = {"WILL", "THE", "HAVE", "WITH", "THROUGH", "DECEMBER", "JANUARY",
            "2026", "2027", "YES", "NO", "POLYMARKET", "BEST", "AFTER", "BEFORE"}

    def story_tokens(symbol: str) -> set[str]:
        return {t for t in symbol.replace(".POLYMARKET", "").split("_")
                if len(t) > 3 and t not in stop and not t.isdigit()}

    taken_tokens: set[str] = set()
    for held_symbol in positions:
        taken_tokens |= story_tokens(held_symbol)
    for cand in cands:
        if bought >= slots:
            break
        if cand.symbol in positions:
            continue
        if story_tokens(cand.symbol) & taken_tokens:
            continue
        if verified is not None and cand.symbol not in verified:
            continue
        spend = min(TARGET_USD, equity * ORDER_CAP_FRAC)
        if held_value + spend > equity * GROSS_CAP_FRAC:
            break
        qty = int(spend / cand.mid)
        if qty < 5:
            continue
        if place(cand.symbol, "buy", str(qty), "favorite_carry", cand.mid):
            bought += 1
            held_value += qty * cand.mid
            taken_tokens |= story_tokens(cand.symbol)
    log_event({"event": "cycle_done", "live": live, "equity": equity,
               "candidates": len(cands), "bought": bought, "held": len(positions)})
    return 0


def main() -> int:
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not COMMIT8_RE.match(commit8):
        print("RACE_COMMIT8 must be 8 hex chars", file=sys.stderr)
        return 2
    live = os.environ.get("LIVE") == "1"
    api_key = os.environ.get("CT_API_KEY", "").strip()
    if live and not api_key:
        print("CT_API_KEY required when LIVE=1", file=sys.stderr)
        return 2
    state_path = Path(os.environ.get("STATE_PATH", "~/.northstar-prediction-state.json")).expanduser()
    base_url = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
    return run_cycle(commit8, live, state_path, base_url, api_key)


if __name__ == "__main__":
    raise SystemExit(main())
