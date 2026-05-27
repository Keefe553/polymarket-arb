from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence
import re

from parb.models import ArbitrageOpportunity, MarketSnapshot, OpportunityLeg, OutcomeQuote


@dataclass(frozen=True)
class ScanConfig:
    min_edge_bps: float = 5.0
    fee_bps: float = 0.0
    slippage_bps: float = 10.0
    require_ask_size: bool = False

    @property
    def cost_multiplier(self) -> float:
        return 1.0 + (self.fee_bps + self.slippage_bps) / 10_000.0


def scan_markets(
    markets: Sequence[MarketSnapshot],
    config: Optional[ScanConfig] = None,
    logic_rules: Optional[Sequence[Dict[str, str]]] = None,
) -> List[ArbitrageOpportunity]:
    cfg = config or ScanConfig()
    opportunities: List[ArbitrageOpportunity] = []
    for market in markets:
        if not market.is_tradeable_data():
            continue
        binary = scan_binary_complement(market, cfg)
        if binary is not None:
            opportunities.append(binary)
        multi = scan_multi_outcome_coverage(market, cfg)
        if multi is not None:
            opportunities.append(multi)
    opportunities.extend(scan_negative_risk_groups(markets, cfg))
    if logic_rules:
        opportunities.extend(scan_logic_constraints(markets, logic_rules, cfg))
    return sorted(opportunities, key=lambda item: item.edge_bps, reverse=True)


def scan_binary_complement(market: MarketSnapshot, config: ScanConfig) -> Optional[ArbitrageOpportunity]:
    if len(market.outcomes) != 2:
        return None
    quotes = _binary_quotes(market)
    if quotes is None:
        return None
    if not _all_asks_available(quotes, config):
        return None
    legs = [_leg_from_quote(market, quote) for quote in quotes]
    return _coverage_opportunity(
        kind="binary_complement",
        market=market,
        group_key=market.market_id,
        legs=legs,
        payout=1.0,
        config=config,
        risk_notes=["Requires both YES and NO legs to fill before prices move."],
    )


def scan_multi_outcome_coverage(market: MarketSnapshot, config: ScanConfig) -> Optional[ArbitrageOpportunity]:
    if len(market.outcomes) <= 2:
        return None
    if not _all_asks_available(market.outcomes, config):
        return None
    legs = [_leg_from_quote(market, quote) for quote in market.outcomes]
    return _coverage_opportunity(
        kind="multi_outcome_coverage",
        market=market,
        group_key=market.market_id,
        legs=legs,
        payout=1.0,
        config=config,
        risk_notes=["Assumes outcomes are mutually exclusive and collectively exhaustive."],
    )


def scan_negative_risk_groups(
    markets: Sequence[MarketSnapshot],
    config: ScanConfig,
) -> List[ArbitrageOpportunity]:
    groups: Dict[str, List[MarketSnapshot]] = defaultdict(list)
    for market in markets:
        if market.event_id and market.is_tradeable_data() and len(market.outcomes) == 2:
            groups[market.event_id].append(market)

    opportunities: List[ArbitrageOpportunity] = []
    for event_id, grouped_markets in groups.items():
        if len(grouped_markets) < 2:
            continue
        if not _looks_like_mutually_exclusive_group(grouped_markets):
            continue
        no_quotes: List[tuple[MarketSnapshot, OutcomeQuote]] = []
        for market in grouped_markets:
            no_quote = market.quote_by_name("no", "false")
            if no_quote is None:
                continue
            no_quotes.append((market, no_quote))
        if len(no_quotes) < 2 or not _all_asks_available([quote for _, quote in no_quotes], config):
            continue
        legs = [_leg_from_quote(market, quote) for market, quote in no_quotes]
        min_payout = float(len(legs) - 1)
        opportunity = _coverage_opportunity(
            kind="negative_risk_group",
            market=None,
            group_key=event_id,
            legs=legs,
            payout=min_payout,
            config=config,
            venue=grouped_markets[0].venue,
            risk_notes=[
                "Requires grouped markets to be truly mutually exclusive.",
                "Settlement rule mismatch can invalidate the apparent guarantee.",
            ],
        )
        if opportunity is not None:
            opportunities.append(opportunity)
    return opportunities


def scan_logic_constraints(
    markets: Sequence[MarketSnapshot],
    rules: Sequence[Dict[str, str]],
    config: ScanConfig,
) -> List[ArbitrageOpportunity]:
    by_id = {market.market_id: market for market in markets}
    opportunities: List[ArbitrageOpportunity] = []
    for rule in rules:
        antecedent = by_id.get(str(rule.get("if_market_id") or ""))
        consequent = by_id.get(str(rule.get("then_market_id") or ""))
        if antecedent is None or consequent is None:
            continue
        a_yes = antecedent.quote_by_name("yes", "true")
        b_yes = consequent.quote_by_name("yes", "true")
        if a_yes is None or b_yes is None:
            continue
        rich_price = a_yes.bid if a_yes.bid is not None else a_yes.mid
        cheap_price = b_yes.ask if b_yes.ask is not None else b_yes.mid
        if rich_price is None or cheap_price is None:
            continue
        gap = rich_price - cheap_price * config.cost_multiplier
        edge_bps = gap * 10_000.0
        if edge_bps < config.min_edge_bps:
            continue
        opportunities.append(
            ArbitrageOpportunity(
                kind="logic_constraint_alert",
                venue=antecedent.venue,
                market_id=antecedent.market_id,
                group_key=str(rule.get("label") or f"{antecedent.market_id}->{consequent.market_id}"),
                cost=cheap_price * config.cost_multiplier,
                payout=rich_price,
                edge=gap,
                edge_bps=edge_bps,
                legs=[
                    _leg_from_quote(consequent, b_yes),
                    OpportunityLeg(
                        market_id=antecedent.market_id,
                        question=antecedent.question,
                        outcome=a_yes.outcome,
                        token_id=a_yes.token_id,
                        side="sell_or_reduce",
                        price=rich_price,
                        size=a_yes.bid_size,
                    ),
                ],
                max_size=_min_size([b_yes.ask_size, a_yes.bid_size]),
                risk_notes=[
                    "Logic alerts may require inventory or venue-supported selling; they are not executable long-only locks.",
                    "Rule correctness must be verified manually before trading.",
                ],
            )
        )
    return opportunities


def _binary_quotes(market: MarketSnapshot) -> Optional[List[OutcomeQuote]]:
    yes = market.quote_by_name("yes", "true")
    no = market.quote_by_name("no", "false")
    if yes is not None and no is not None:
        return [yes, no]
    return list(market.outcomes) if len(market.outcomes) == 2 else None


def _looks_like_mutually_exclusive_group(markets: Sequence[MarketSnapshot]) -> bool:
    questions = [market.question.strip().lower() for market in markets if market.question]
    if len(questions) < 2:
        return False

    patterns = (
        r"^will .+ win the .+\?$",
        r"^will .+ be the .+ winner\?$",
        r"^will .+ win .+\?$",
        r"^will .+ become .+ champion\?$",
        r"^will .+ be elected .+\?$",
        r"^will .+ be the nominee\?$",
    )
    matched = [any(re.match(pattern, question) for pattern in patterns) for question in questions]
    if not all(matched):
        return False

    common_suffixes = {_question_suffix(question) for question in questions}
    return len(common_suffixes) == 1


def _question_suffix(question: str) -> str:
    text = question.strip().lower().rstrip("?")
    for marker in (" win the ", " win ", " be elected ", " become ", " be the "):
        if marker in text:
            return text.split(marker, 1)[1]
    return text


def _all_asks_available(quotes: Iterable[OutcomeQuote], config: ScanConfig) -> bool:
    for quote in quotes:
        if quote.ask is None:
            return False
        if config.require_ask_size and (quote.ask_size is None or quote.ask_size <= 0):
            return False
    return True


def _leg_from_quote(market: MarketSnapshot, quote: OutcomeQuote) -> OpportunityLeg:
    return OpportunityLeg(
        market_id=market.market_id,
        question=market.question,
        outcome=quote.outcome,
        token_id=quote.token_id,
        side="buy",
        price=float(quote.ask if quote.ask is not None else quote.mid or 0.0),
        size=quote.ask_size,
    )


def _coverage_opportunity(
    *,
    kind: str,
    market: Optional[MarketSnapshot],
    group_key: str,
    legs: List[OpportunityLeg],
    payout: float,
    config: ScanConfig,
    risk_notes: List[str],
    venue: Optional[str] = None,
) -> Optional[ArbitrageOpportunity]:
    cost = sum(leg.price * config.cost_multiplier for leg in legs)
    edge = payout - cost
    edge_bps = (edge / payout) * 10_000.0 if payout > 0 else 0.0
    if edge_bps < config.min_edge_bps:
        return None
    max_size = _min_size([leg.size for leg in legs])
    resolved_venue = venue or (market.venue if market is not None else "international")
    market_id = market.market_id if market is not None else None
    return ArbitrageOpportunity(
        kind=kind,
        venue=resolved_venue,
        market_id=market_id,
        group_key=group_key,
        cost=cost,
        payout=payout,
        edge=edge,
        edge_bps=edge_bps,
        legs=legs,
        max_size=max_size,
        risk_notes=risk_notes,
    )


def _min_size(values: Iterable[Optional[float]]) -> Optional[float]:
    sizes = [float(value) for value in values if value is not None and value > 0]
    if not sizes:
        return None
    return min(sizes)
