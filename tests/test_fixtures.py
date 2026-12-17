"""Golden-fixture guard: committed fixtures must match the live engine output."""

import json
import unittest
from pathlib import Path

from src.engine.cascade import export_fixtures

FIXTURE_FILE = Path(__file__).resolve().parent / "fixtures" / "cascade_fixtures.json"


class TestGoldenFixtures(unittest.TestCase):
    def test_committed_fixtures_match_engine(self) -> None:
        self.assertTrue(FIXTURE_FILE.exists(), "missing tests/fixtures/cascade_fixtures.json")
        committed = json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))
        regenerated = export_fixtures()
        self.assertEqual(committed["engine"], regenerated["engine"])
        self.assertEqual(
            [c["input"] for c in committed["cases"]],
            [c["input"] for c in regenerated["cases"]],
        )
        for committed_case, fresh_case in zip(committed["cases"], regenerated["cases"]):
            self.assertEqual(
                committed_case["expected"],
                fresh_case["expected"],
                msg=f"fixture drift for input {committed_case['input']}: regenerate with "
                "'python scripts/make_fixtures.py' and refresh offlineEngine.js parity",
            )


if __name__ == "__main__":
    unittest.main()
