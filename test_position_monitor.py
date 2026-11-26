import json
import os
import tempfile
import unittest
from unittest.mock import patch

from position_monitor import monitor_state


class PositionMonitorTests(unittest.TestCase):
    def test_exposes_pending_exit_and_entry_block_reasons(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "state.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"positions": []}, handle)
            with patch("position_monitor.fetch_position_quotes", return_value={
                "quotes": {}, "errors": [], "bulk_market_count": 0,
                "fallback_markets": [],
            }):
                result = monitor_state(path, now_ms=1_800_000_000_000)
        self.assertEqual(result["exit_markets"], [])
        self.assertEqual(result["entry_block_reasons"], [])
        self.assertTrue(result["entry_allowed"])


if __name__ == "__main__":
    unittest.main()
