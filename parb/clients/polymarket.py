from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional
import os
import time
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from parb.models import MarketSnapshot, OutcomeQuote, to_float


class DataClientError(RuntimeError):
    pass


@dataclass(frozen=True)
class VenueConfig:
    venue: str
    gamma_base_url: Optional[str]
    clob_base_url: Optional[str]


def venue_config(venue: str) -> VenueConfig:
    normalized = venue.strip().lower()
    if normalized == "international":
        return VenueConfig(
            venue="international",
            gamma_base_url=os.getenv("PARB_INTL_GAMMA_BASE_URL", "https://gamma-api.polymarket.com"),
            clob_base_url=os.getenv("PARB_INTL_CLOB_BASE_URL", "https://clob.polymarket.com"),
        )
    if normalized == "us":
        return VenueConfig(
            venue="us",
            gamma_base_url=os.getenv("PARB_US_GAMMA_BASE_URL"),
            clob_base_url=os.getenv("PARB_US_CLOB_BASE_URL"),
        )
    raise DataClientError(f"Unsupported venue: {venue}")


class PolymarketDataClient:
    """Public market data client.

    This client intentionally implements read-only endpoints only. It does not
    accept private keys and has no order creation methods.
    """

    def __init__(self, venue: str = "international", timeout: float = 15.0):
        self.config = venue_config(venue)
        self.timeout = timeout

    def list_markets(self, *, limit: int = 100, active: bool = True, closed: bool = False) -> List[MarketSnapshot]:
        if not self.config.gamma_base_url:
            raise DataClientError(
                "No public market discovery URL is configured for this venue. "
                "Set PARB_US_GAMMA_BASE_URL for venue=us."
            )
        params = {"limit": limit, "active": str(active).lower(), "closed": str(closed).lower()}
        payload = self._get_json(self.config.gamma_base_url.rstrip("/") + "/markets", params=params)
        rows = _extract_rows(payload)
        markets = [MarketSnapshot.from_gamma(row, venue=self.config.venue) for row in rows if isinstance(row, dict)]
        return [market for market in markets if market.market_id]

    def hydrate_order_books(
        self,
        markets: Iterable[MarketSnapshot],
        *,
        max_markets: Optional[int] = None,
        sleep_ms: int = 0,
    ) -> List[MarketSnapshot]:
        if not self.config.clob_base_url:
            raise DataClientError(
                "No public order-book URL is configured for this venue. "
                "Set PARB_US_CLOB_BASE_URL for venue=us."
            )
        hydrated: List[MarketSnapshot] = []
        for idx, market in enumerate(markets):
            if max_markets is not None and idx >= max_markets:
                break
            quotes: List[OutcomeQuote] = []
            for quote in market.outcomes:
                book = self.get_order_book(quote.token_id)
                quotes.append(
                    quote.with_book(
                        bid=book.get("bid"),
                        ask=book.get("ask"),
                        bid_size=book.get("bid_size"),
                        ask_size=book.get("ask_size"),
                    )
                )
                if sleep_ms > 0:
                    time.sleep(sleep_ms / 1000.0)
            hydrated.append(
                MarketSnapshot(
                    market_id=market.market_id,
                    question=market.question,
                    venue=market.venue,
                    slug=market.slug,
                    event_id=market.event_id,
                    condition_id=market.condition_id,
                    active=market.active,
                    closed=market.closed,
                    archived=market.archived,
                    accepting_orders=market.accepting_orders,
                    end_date=market.end_date,
                    outcomes=quotes,
                    raw=market.raw,
                    captured_at=market.captured_at,
                )
            )
        return hydrated

    def get_order_book(self, token_id: str) -> Dict[str, Optional[float]]:
        payload = self._get_json(self.config.clob_base_url.rstrip("/") + "/book", params={"token_id": token_id})
        bids = payload.get("bids") if isinstance(payload, dict) else []
        asks = payload.get("asks") if isinstance(payload, dict) else []
        best_bid, bid_size = _best_price_and_size(bids, best="max")
        best_ask, ask_size = _best_price_and_size(asks, best="min")
        return {"bid": best_bid, "ask": best_ask, "bid_size": bid_size, "ask_size": ask_size}

    def _get_json(self, url: str, *, params: Optional[Dict[str, Any]] = None) -> Any:
        full_url = url
        if params:
            full_url = f"{url}?{urlencode(params)}"
        request = Request(full_url, headers={"User-Agent": "polymarket-arb/0.1"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise DataClientError(f"HTTP {exc.code} from public data endpoint: {full_url}") from exc
        except URLError as exc:
            raise DataClientError(f"Could not reach public data endpoint: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise DataClientError(f"Public data endpoint did not return JSON: {full_url}") from exc


def _extract_rows(payload: Any) -> List[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "markets", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        return [payload]
    return []


def _best_price_and_size(rows: Any, *, best: str) -> tuple[Optional[float], Optional[float]]:
    if not isinstance(rows, list) or not rows:
        return None, None
    candidates: List[tuple[float, Optional[float]]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        price = to_float(row.get("price") or row.get("p"))
        size = to_float(row.get("size") or row.get("s"))
        if price is None:
            continue
        candidates.append((price, size))
    if not candidates:
        return None, None
    price, size = max(candidates, key=lambda item: item[0]) if best == "max" else min(candidates, key=lambda item: item[0])
    return price, size
