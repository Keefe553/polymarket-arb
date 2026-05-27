import unittest

from parb.analysis import analyze_opportunities


class AnalysisTestCase(unittest.TestCase):
    def test_analyze_deduplicates_repeated_observations_and_estimates_profit(self):
        payload_a = {
            "kind": "negative_risk_group",
            "group_key": "cup",
            "cost": 1.99,
            "payout": 2.0,
            "edge": 0.01,
            "edge_bps": 50.0,
            "max_size": 10,
            "legs": [
                {"market_id": "a", "question": "Will A win the Cup?", "outcome": "No", "side": "buy", "price": 0.5, "size": 10},
                {"market_id": "b", "question": "Will B win the Cup?", "outcome": "No", "side": "buy", "price": 0.5, "size": 10},
            ],
        }
        payload_b = dict(payload_a, edge=0.02, edge_bps=100.0, max_size=5)
        rows = [
            {
                "id": 1,
                "created_at": "2026-05-27T00:00:00+00:00",
                "kind": "negative_risk_group",
                "group_key": "cup",
                "cost": 1.99,
                "payout": 2.0,
                "edge": 0.01,
                "edge_bps": 50.0,
                "max_size": 10,
                "payload": payload_a,
            },
            {
                "id": 2,
                "created_at": "2026-05-27T00:10:00+00:00",
                "kind": "negative_risk_group",
                "group_key": "cup",
                "cost": 1.98,
                "payout": 2.0,
                "edge": 0.02,
                "edge_bps": 100.0,
                "max_size": 5,
                "payload": payload_b,
            },
        ]

        result = analyze_opportunities(rows)
        group = result["groups"][0]

        self.assertEqual(result["raw_observations"], 2)
        self.assertEqual(result["unique_opportunities"], 1)
        self.assertEqual(group["observations"], 2)
        self.assertEqual(group["duration_seconds"], 600.0)
        self.assertEqual(group["best_observation_id"], 2)
        self.assertAlmostEqual(group["best_theoretical_profit"], 0.1)


if __name__ == "__main__":
    unittest.main()
