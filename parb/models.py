from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
import json


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def maybe_json_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [text]
        if isinstance(parsed, list):
            return parsed
        return [parsed]
    return [value]


@dataclass(frozen=True)
class OutcomeQuote:
    outcome: str
    token_id: str
    bid: Optional[float] = None
    ask: Optional[float] = None
    bid_size: Optional[float] = None
    ask_size: Optional[float] = None
    mid: Optional[float] = None
    spread: Optional[float] = None

    def with_book(
        self,
        *,
        bid: Optional[float],
        ask: Optional[float],
        bid_size: Optional[float] = None,
        ask_size: Optional[float] = None,
    ) -> "OutcomeQuote":
        mid = None
        spread = None
        if bid is not None and ask is not None:
            mid = (bid + ask) / 2.0
            spread = ask - bid
        return OutcomeQuote(
            outcome=self.outcome,
            token_id=self.token_id,
            bid=bid,
            ask=ask,
            bid_size=bid_size,
            ask_size=ask_size,
            mid=mid,
            spread=spread,
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OutcomeQuote":
        return cls(
            outcome=str(data.get("outcome") or ""),
            token_id=str(data.get("token_id") or data.get("tokenId") or ""),
            bid=to_float(data.get("bid")),
            ask=to_float(data.get("ask")),
            bid_size=to_float(data.get("bid_size")),
            ask_size=to_float(data.get("ask_size")),
            mid=to_float(data.get("mid")),
            spread=to_float(data.get("spread")),
        )


@dataclass(frozen=True)
class MarketSnapshot:
    market_id: str
    question: str
    venue: str = "international"
    slug: Optional[str] = None
    event_id: Optional[str] = None
    condition_id: Optional[str] = None
    active: bool = True
    closed: bool = False
    archived: bool = False
    accepting_orders: bool = False
    end_date: Optional[str] = None
    outcomes: List[OutcomeQuote] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)
    captured_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def from_gamma(cls, data: Dict[str, Any], venue: str = "international") -> "MarketSnapshot":
        outcomes = maybe_json_list(data.get("outcomes") or data.get("outcomeNames"))
        token_ids = maybe_json_list(
            data.get("clobTokenIds")
            or data.get("clob_token_ids")
            or data.get("tokenIds")
            or data.get("token_ids")
        )
        prices = maybe_json_list(data.get("outcomePrices") or data.get("outcome_prices"))

        token_rows = data.get("tokens")
        quotes: List[OutcomeQuote] = []
        if isinstance(token_rows, list) and token_rows:
            for row in token_rows:
                if not isinstance(row, dict):
                    continue
                token_id = row.get("token_id") or row.get("tokenId") or row.get("id")
                if not token_id:
                    continue
                outcome = row.get("outcome") or row.get("name") or row.get("symbol") or ""
                quotes.append(
                    OutcomeQuote(
                        outcome=str(outcome),
                        token_id=str(token_id),
                        mid=to_float(row.get("price") or row.get("mid")),
                    )
                )
        else:
            for idx, token_id in enumerate(token_ids):
                outcome = outcomes[idx] if idx < len(outcomes) else f"outcome_{idx + 1}"
                price = prices[idx] if idx < len(prices) else None
                quotes.append(OutcomeQuote(outcome=str(outcome), token_id=str(token_id), mid=to_float(price)))

        events = data.get("events")
        event_id = data.get("event_id") or data.get("eventId")
        if not event_id and isinstance(events, list) and events:
            first_event = events[0]
            if isinstance(first_event, dict):
                event_id = first_event.get("id") or first_event.get("event_id") or first_event.get("slug")

        return cls(
            market_id=str(data.get("id") or data.get("market_id") or data.get("conditionId") or data.get("slug") or ""),
            question=str(data.get("question") or data.get("title") or data.get("slug") or ""),
            venue=venue,
            slug=data.get("slug"),
            event_id=str(event_id) if event_id is not None else None,
            condition_id=data.get("condition_id") or data.get("conditionId"),
            active=to_bool(data.get("active"), default=True),
            closed=to_bool(data.get("closed"), default=False),
            archived=to_bool(data.get("archived"), default=False),
            accepting_orders=to_bool(data.get("acceptingOrders") or data.get("accepting_orders"), default=False),
            end_date=data.get("endDate") or data.get("end_date") or data.get("endDateIso"),
            outcomes=quotes,
            raw=data,
        )

    def is_tradeable_data(self) -> bool:
        return self.active and not self.closed and not self.archived and bool(self.outcomes)

    def quote_by_name(self, *names: str) -> Optional[OutcomeQuote]:
        wanted = {name.strip().lower() for name in names}
        for quote in self.outcomes:
            if quote.outcome.strip().lower() in wanted:
                return quote
        return None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["outcomes"] = [quote.to_dict() for quote in self.outcomes]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MarketSnapshot":
        return cls(
            market_id=str(data.get("market_id") or data.get("id") or ""),
            question=str(data.get("question") or ""),
            venue=str(data.get("venue") or "international"),
            slug=data.get("slug"),
            event_id=data.get("event_id"),
            condition_id=data.get("condition_id"),
            active=to_bool(data.get("active"), default=True),
            closed=to_bool(data.get("closed"), default=False),
            archived=to_bool(data.get("archived"), default=False),
            accepting_orders=to_bool(data.get("accepting_orders"), default=False),
            end_date=data.get("end_date"),
            outcomes=[OutcomeQuote.from_dict(row) for row in data.get("outcomes", [])],
            raw=data.get("raw") or {},
            captured_at=data.get("captured_at") or utc_now_iso(),
        )


@dataclass(frozen=True)
class OpportunityLeg:
    market_id: str
    question: str
    outcome: str
    token_id: str
    side: str
    price: float
    size: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ArbitrageOpportunity:
    kind: str
    venue: str
    cost: float
    payout: float
    edge: float
    edge_bps: float
    legs: List[OpportunityLeg]
    market_id: Optional[str] = None
    group_key: Optional[str] = None
    max_size: Optional[float] = None
    risk_notes: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["legs"] = [leg.to_dict() for leg in self.legs]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ArbitrageOpportunity":
        return cls(
            kind=str(data.get("kind") or ""),
            venue=str(data.get("venue") or "international"),
            cost=float(data.get("cost") or 0.0),
            payout=float(data.get("payout") or 0.0),
            edge=float(data.get("edge") or 0.0),
            edge_bps=float(data.get("edge_bps") or 0.0),
            legs=[
                OpportunityLeg(
                    market_id=str(row.get("market_id") or ""),
                    question=str(row.get("question") or ""),
                    outcome=str(row.get("outcome") or ""),
                    token_id=str(row.get("token_id") or ""),
                    side=str(row.get("side") or "buy"),
                    price=float(row.get("price") or 0.0),
                    size=to_float(row.get("size")),
                )
                for row in data.get("legs", [])
            ],
            market_id=data.get("market_id"),
            group_key=data.get("group_key"),
            max_size=to_float(data.get("max_size")),
            risk_notes=[str(note) for note in data.get("risk_notes", [])],
            created_at=data.get("created_at") or utc_now_iso(),
        )


@dataclass(frozen=True)
class PaperRecord:
    opportunity_id: int
    status: str
    notional: float
    estimated_profit: float
    notes: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def market_list_from_json(value: Any) -> List[MarketSnapshot]:
    if isinstance(value, dict):
        rows: Iterable[Any] = value.get("markets") or value.get("data") or [value]
    else:
        rows = value
    return [MarketSnapshot.from_dict(row) for row in rows if isinstance(row, dict)]
