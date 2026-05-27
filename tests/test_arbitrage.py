import unittest

from parb.arbitrage import ScanConfig, scan_logic_constraints, scan_markets
from parb.models import MarketSnapshot, OutcomeQuote


class ArbitrageTestCase(unittest.TestCase):
    def test_binary_complement_detects_net_edge(self):
        market = MarketSnapshot(
            market_id="m1",
            question="Binary",
            outcomes=[
                OutcomeQuote("Yes", "yes", ask=0.45, ask_size=100),
                OutcomeQuote("No", "no", ask=0.50, ask_size=20),
            ],
        )

        opportunities = scan_markets([market], ScanConfig(slippage_bps=0, min_edge_bps=1))

        self.assertEqual(len(opportunities), 1)
        self.assertEqual(opportunities[0].kind, "binary_complement")
        self.assertAlmostEqual(opportunities[0].edge, 0.05)
        self.assertEqual(opportunities[0].max_size, 20)

    def test_cost_adjustments_can_remove_binary_edge(self):
        market = MarketSnapshot(
            market_id="m1",
            question="Binary",
            outcomes=[
                OutcomeQuote("Yes", "yes", ask=0.495),
                OutcomeQuote("No", "no", ask=0.500),
            ],
        )

        opportunities = scan_markets([market], ScanConfig(slippage_bps=100, min_edge_bps=1))

        self.assertEqual(opportunities, [])

    def test_multi_outcome_coverage_detects_all_outcomes_under_one(self):
        market = MarketSnapshot(
            market_id="m2",
            question="Multi",
            outcomes=[
                OutcomeQuote("A", "a", ask=0.30),
                OutcomeQuote("B", "b", ask=0.30),
                OutcomeQuote("C", "c", ask=0.35),
            ],
        )

        opportunities = scan_markets([market], ScanConfig(slippage_bps=0, min_edge_bps=1))

        self.assertEqual(len(opportunities), 1)
        self.assertEqual(opportunities[0].kind, "multi_outcome_coverage")
        self.assertAlmostEqual(opportunities[0].cost, 0.95)

    def test_negative_risk_group_uses_no_legs(self):
        markets = [
            MarketSnapshot(
                market_id="candidate-a",
                event_id="race",
                question="Will A win the race?",
                outcomes=[
                    OutcomeQuote("Yes", "a-yes", ask=0.60),
                    OutcomeQuote("No", "a-no", ask=0.40),
                ],
            ),
            MarketSnapshot(
                market_id="candidate-b",
                event_id="race",
                question="Will B win the race?",
                outcomes=[
                    OutcomeQuote("Yes", "b-yes", ask=0.55),
                    OutcomeQuote("No", "b-no", ask=0.45),
                ],
            ),
        ]

        opportunities = scan_markets(markets, ScanConfig(slippage_bps=0, min_edge_bps=1))
        negative = [item for item in opportunities if item.kind == "negative_risk_group"]

        self.assertEqual(len(negative), 1)
        self.assertAlmostEqual(negative[0].cost, 0.85)
        self.assertAlmostEqual(negative[0].payout, 1.0)

    def test_negative_risk_group_ignores_non_exclusive_theme_basket(self):
        markets = [
            MarketSnapshot(
                market_id="album",
                event_id="before-game",
                question="New Example Album before GTA VI?",
                outcomes=[
                    OutcomeQuote("Yes", "album-yes", ask=0.60),
                    OutcomeQuote("No", "album-no", ask=0.40),
                ],
            ),
            MarketSnapshot(
                market_id="bitcoin",
                event_id="before-game",
                question="Will bitcoin hit $1m before GTA VI?",
                outcomes=[
                    OutcomeQuote("Yes", "btc-yes", ask=0.55),
                    OutcomeQuote("No", "btc-no", ask=0.45),
                ],
            ),
        ]

        opportunities = scan_markets(markets, ScanConfig(slippage_bps=0, min_edge_bps=1))

        self.assertFalse([item for item in opportunities if item.kind == "negative_risk_group"])

    def test_logic_constraint_alert_detects_inverted_implication(self):
        a = MarketSnapshot(
            market_id="a",
            question="Specific event",
            outcomes=[OutcomeQuote("Yes", "a-yes", bid=0.70), OutcomeQuote("No", "a-no", ask=0.30)],
        )
        b = MarketSnapshot(
            market_id="b",
            question="Broader event",
            outcomes=[OutcomeQuote("Yes", "b-yes", ask=0.60), OutcomeQuote("No", "b-no", ask=0.40)],
        )

        opportunities = scan_logic_constraints(
            [a, b],
            [{"if_market_id": "a", "then_market_id": "b", "label": "a implies b"}],
            ScanConfig(slippage_bps=0, min_edge_bps=1),
        )

        self.assertEqual(len(opportunities), 1)
        self.assertEqual(opportunities[0].kind, "logic_constraint_alert")
        self.assertAlmostEqual(opportunities[0].edge, 0.10)


if __name__ == "__main__":
    unittest.main()
