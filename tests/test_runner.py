import tempfile
import unittest
from pathlib import Path
import os

from parb.runner import RunConfig, run_scanner


class RunnerTestCase(unittest.TestCase):
    def test_run_scanner_with_fixture_writes_analysis(self):
        fd, tmp_name = tempfile.mkstemp(prefix="parb-run-", suffix=".sqlite")
        os.close(fd)
        db_path = Path(tmp_name)
        output_path = db_path.with_suffix(".analysis.json")
        fixture = Path(__file__).resolve().parent.parent / "examples" / "sample_markets.json"
        try:
            stats = run_scanner(
                RunConfig(
                    db=str(db_path),
                    interval_seconds=0,
                    duration_seconds=0.1,
                    analysis_output=str(output_path),
                    fixture=str(fixture),
                    min_edge_bps=1,
                    slippage_bps=0,
                )
            )

            self.assertGreaterEqual(stats.attempted_scans, 1)
            self.assertEqual(stats.failed_scans, 0)
            self.assertGreater(stats.opportunities_saved, 0)
            self.assertTrue(output_path.exists())
            self.assertIn("unique_opportunities", output_path.read_text(encoding="utf-8"))
        finally:
            if db_path.exists():
                db_path.unlink()
            if output_path.exists():
                output_path.unlink()


if __name__ == "__main__":
    unittest.main()
