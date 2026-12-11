"""Dry-run the AI precheck on past human decisions and print the accuracy as JSON.

Reads decided demonstrations and suggestions, calls the model and writes nothing to
the database (spend is counted in memory and stops at ``--cap-usd``). Needs
``ANTHROPIC_API_KEY`` in the server config. Run it where the production database is
reachable, for example:

    python scripts/ai_precheck_backtest.py --limit 150 --city Helsinki --cap-usd 10
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100, help="decided items per source")
    parser.add_argument("--city", default="Helsinki")
    parser.add_argument("--cap-usd", type=float, default=10.0, help="stop when the dry run has spent this much")
    parser.add_argument("--kinds", default="new_demo,demo_edit_suggestion,organization_edit_suggestion")
    args = parser.parse_args()

    from mielenosoitukset_fi.database_manager import DatabaseManager
    from mielenosoitukset_fi.utils import demo_ai_precheck as precheck

    if not (precheck._setting("ANTHROPIC_API_KEY", "") or "").strip():
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    db = DatabaseManager().get_instance().get_db()
    result = precheck.backtest(db, limit=args.limit, city=args.city, kinds=tuple(args.kinds.split(",")), cap_usd=args.cap_usd)
    result["usd"] = round(result["usd"], 4)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
