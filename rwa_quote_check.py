"""Check whether two recorded CMC quotes can be compared on the same basis."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

from cmc_rwa_probe import utc

EVIDENCE_PATH = Path(__file__).with_name("quote_evidence.json")
MAX_AGE_SECONDS = 300
MAX_SKEW_SECONDS = 60
NORMALIZED_UNIT = "USD per fine troy ounce"


def load_evidence():
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    if evidence["schema_version"] != 1:
        raise ValueError("unsupported evidence schema")
    return evidence


def snapshot_reference(snapshot):
    return {key: value for key, value in snapshot.items() if key != "quotes"}


def resolve(snapshot, query):
    value = query.strip().casefold()
    matches = [
        row for row in snapshot["quotes"]
        if value and (row["symbol"].casefold() == value or str(row["cmc_id"]) == value)
    ]
    state = "not_found" if not matches else "matched" if len(matches) == 1 else "ambiguous"
    return {"query": query, "state": state, "matches": matches}


def lookup(evidence, snapshot_id, query):
    snapshot = evidence["snapshots"][snapshot_id]
    return {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "source": snapshot_reference(snapshot),
        **resolve(snapshot, query),
    }


def positive_price(row):
    if row["price_usd"] is None:
        return None
    price = Decimal(row["price_usd"])
    return price if price.is_finite() and price > 0 else None


def money(value):
    return str(value.quantize(Decimal("0.01"))) if value is not None else None


def comparison_quote(row, unit, grams_per_ounce):
    price = positive_price(row)
    normalized = price * grams_per_ounce / Decimal(unit["fine_grams_per_token"]) if price and unit else None
    return {
        **row,
        "unit_evidence": unit,
        "normalized_price_usd": money(normalized),
    }, normalized


def comparable_time(snapshot, row):
    if not row["quote_time"]:
        return "missing_token_quote_time", None
    try:
        quote_time = utc(row["quote_time"])
    except ValueError:
        return "invalid_token_quote_time", None
    age = (utc(snapshot["captured_at"]) - quote_time).total_seconds()
    if age < 0 or age > MAX_AGE_SECONDS:
        return "quote_outside_snapshot_age_window", quote_time
    return None, quote_time


def compare(evidence, snapshot_id, first, second):
    snapshot = evidence["snapshots"][snapshot_id]
    resolution = [resolve(snapshot, query) for query in (first, second)]
    result = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "source": snapshot_reference(snapshot),
        "status": "selection_required",
        "resolutions": resolution,
        "conditions": [],
        "quotes": [],
        "nominal_price_ratio": None,
        "normalization_unit": None,
        "normalization_standard_url": None,
        "timestamp_skew_seconds": None,
        "dispersion_bp": None,
        "time_policy": {"max_age_seconds": MAX_AGE_SECONDS, "max_skew_seconds": MAX_SKEW_SECONDS},
    }
    if any(item["state"] != "matched" for item in resolution):
        return result

    left, right = [item["matches"][0] for item in resolution]
    ids = [row["cmc_id"] for row in (left, right)]
    same_underlying = left["rwa_id"] == right["rwa_id"]
    conditions = result["conditions"]
    if not same_underlying:
        conditions.append({"code": "different_underlyings", "cmc_ids": ids})
    if ids[0] == ids[1]:
        conditions.append({"code": "same_token", "cmc_ids": ids[:1]})

    units = evidence["gold_units"] if same_underlying else {}
    ounce = Decimal(evidence["fine_troy_ounce_grams"])
    normalized_prices = []
    times = []
    for row in (left, right):
        cmc_id = row["cmc_id"]
        unit = units.get(str(cmc_id))
        quote, normalized = comparison_quote(row, unit, ounce)
        result["quotes"].append(quote)
        normalized_prices.append(normalized)
        if positive_price(row) is None:
            conditions.append({"code": "missing_token_price", "cmc_ids": [cmc_id]})
        if same_underlying and unit is None:
            conditions.append({"code": "unverified_token_unit", "cmc_ids": [cmc_id]})
        time_error, quote_time = comparable_time(snapshot, row)
        if time_error:
            conditions.append({"code": time_error, "cmc_ids": [cmc_id]})
        times.append(quote_time)

    raw = [positive_price(left), positive_price(right)]
    if same_underlying and ids[0] != ids[1] and all(p is not None for p in raw):
        result["nominal_price_ratio"] = money(max(raw) / min(raw))
    if any(value is not None for value in normalized_prices):
        result["normalization_unit"] = NORMALIZED_UNIT
        result["normalization_standard_url"] = evidence["mass_standard_url"]
    if all(times):
        skew = abs((times[0] - times[1]).total_seconds())
        result["timestamp_skew_seconds"] = skew
        if skew > MAX_SKEW_SECONDS:
            conditions.append({"code": "quote_time_skew_too_large", "cmc_ids": ids})

    result["status"] = "not_comparable"
    if not conditions and all(value is not None for value in normalized_prices):
        a, b = normalized_prices
        result["dispersion_bp"] = money(abs(a - b) * Decimal(20000) / (a + b))
        result["status"] = "comparable"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", choices=("official-rwa", "keyless-gold"), default="official-rwa")
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("lookup", help="resolve a ticker or an exact CMC ID")
    discover.add_argument("token")
    check = commands.add_parser("compare", help="check two USD token quotes in one replay")
    check.add_argument("first")
    check.add_argument("second")
    args = parser.parse_args()
    evidence = load_evidence()
    if args.command == "lookup":
        outcome = lookup(evidence, args.snapshot, args.token)
    else:
        outcome = compare(evidence, args.snapshot, args.first, args.second)
    print(json.dumps(outcome, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
