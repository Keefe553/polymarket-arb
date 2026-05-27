import tempfile
import unittest
from pathlib import Path
import os

from parb.arbitrage import ScanConfig, scan_markets
from parb.models import MarketSnapshot, OutcomeQuote
from parb.storage import Storage


class ModelsAndStorageTestCase(unittest.TestCase):
    def test_gamma_parser_handles_json_encoded_outcomes_and_tokens(self):
        market = MarketSnapshot.from_gamma(
            {
                "id": "123",
                "question": "Will it happen?",
                "active": True,
                "closed": False,
                "outcomes": '["Yes", "No"]',
                "clobTokenIds": '["yes-token", "no-token"]',
                "outcomePrices": '["0.51", "0.49"]',
                "events": [{"id": "event-123"}],
            }
        )

        self.assertEqual(market.market_id, "123")
        self.assertEqual(market.event_id, "event-123")
        self.assertEqual([quote.outcome for quote in market.outcomes], ["Yes", "No"])
        self.assertEqual(market.outcomes[0].token_id, "yes-token")

    def test_storage_saves_opportunities_and_creates_paper_records(self):
        fd, tmp_name = tempfile.mkstemp(prefix="parb-test-", suffix=".sqlite")
        os.close(fd)
        db_path = Path(tmp_name)
        try:
            storage = Storage(db_path)
            market = MarketSnapshot(
                market_id="m",
                question="Binary",
                outcomes=[
                    OutcomeQuote("Yes", "yes", ask=0.45),
                    OutcomeQuote("No", "no", ask=0.50),
                ],
            )
            opportunities = scan_markets([market], ScanConfig(slippage_bps=0, min_edge_bps=1))

            self.assertEqual(storage.save_markets([market]), 1)
            self.assertEqual(storage.save_opportunities(opportunities), 1)
            self.assertEqual(storage.create_paper_records(limit=5, notional=100, min_edge_bps=1), 1)

            summary = storage.summary()
            self.assertEqual(summary["opportunity_total"], 1)
            self.assertEqual(summary["paper_total"], 1)
            self.assertEqual(summary["by_kind"][0]["kind"], "binary_complement")
        finally:
            if db_path.exists():
                db_path.unlink()


if __name__ == "__main__":
    unittest.main()
