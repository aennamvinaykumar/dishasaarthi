"""Regenerate tests/fixtures/cascade_fixtures.json from the Python engine."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.engine.cascade import export_fixtures

FIXTURE_FILE = ROOT / "tests" / "fixtures" / "cascade_fixtures.json"


def main() -> None:
    data = export_fixtures()
    FIXTURE_FILE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE_FILE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {FIXTURE_FILE} with {len(data['cases'])} cases")


if __name__ == "__main__":
    main()
