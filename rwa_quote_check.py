"""Check whether two recorded CMC quotes can be compared on the same basis."""
import argparse
import json
import math
import re
from decimal import MAX_EMAX, MIN_EMIN, Decimal, DecimalException, DefaultContext, localcontext
from pathlib import Path

from cmc_rwa_probe import utc

EVIDENCE_PATH = Path(__file__).with_name("quote_evidence.json")
MAX_AGE_SECONDS = 300
MAX_SKEW_SECONDS = 60
NORMALIZED_UNIT = "USD per fine troy ounce"


class EvidenceError(ValueError):
    def __init__(self, problem):
        super().__init__(f"Invalid quote evidence (quote_evidence.json): {problem}")


def positive_decimal(value):
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value):
            return None
    elif type(value) not in (int, float) and not isinstance(value, Decimal):
        return None
    try:
        number = Decimal(value)
        if number.is_finite() and number > 0:
            return number
    except DecimalException:
        return None
    return None


def require(obj, key, kind, context=""):
    value = obj.get(key)
    if type(value) is not kind or (kind is str and not value.strip()):
        expected = {dict: "an object", list: "a list", str: "a nonempty string", int: "an integer"}
        raise EvidenceError(f"{context}{key!r} must be {expected[kind]}")
    return value


def validate_mass(obj, key):
    mass = positive_decimal(obj.get(key))
    if mass is None:
        raise EvidenceError(f"{key} must be a finite positive mass in grams")
    return mass


def validate_evidence(evidence):
    if not isinstance(evidence, dict):
        raise EvidenceError("expected a top-level JSON object")
    if require(evidence, "schema_version", int) != 1:
        raise EvidenceError("unsupported schema_version (expected 1)")
    require(evidence, "mass_standard_url", str)
    validate_mass(evidence, "fine_troy_ounce_grams")
    units = require(evidence, "gold_units", dict)
    for token in units:
        unit = require(units, token, dict, "gold_units entry ")
        validate_mass(unit, "fine_grams_per_token")
        for field in ("label", "label_zh", "url"):
            require(unit, field, str, f"gold_units[{token!r}] ")

    snapshots = require(evidence, "snapshots", dict)
    required = ("official-rwa", "keyless-gold")
    for key in required:
        if key not in snapshots:
            raise EvidenceError(f"missing snapshot {key}")
    for key in snapshots:
        snapshot = require(snapshots, key, dict, "snapshot ")
        for field in ("label", "endpoint", "response_sha256", "captured_at"):
            require(snapshot, field, str, f"{key!r} ")
        try:
            utc(snapshot["captured_at"])
        except (ValueError, OverflowError):
            raise EvidenceError(f"invalid captured_at in {key!r}") from None
        quotes = require(snapshot, "quotes", list)
        if key in required and not quotes:
            raise EvidenceError(f"{key!r} quotes must be a nonempty list")
        for index, row in enumerate(quotes):
            location = f"{key!r} quotes[{index}] "
            if not isinstance(row, dict):
                raise EvidenceError(location + "must be an object")
            require(row, "symbol", str, location)
            require(row, "name", str, location)
            require(row, "cmc_id", int, location)
            require(row, "rwa_id", int, location)
            if row.get("issuer") is not None and not isinstance(row["issuer"], str):
                raise EvidenceError(location + "issuer must be a string or null")
            if "quote_time" not in row:
                raise EvidenceError(location + "missing quote_time")
            price = row.setdefault("price_usd", None)
            number = positive_decimal(price)
            if number is not None and not in_price_range(number):
                row["price_usd"] = None
            elif price is OVERSIZED_INT or (isinstance(price, float) and not math.isfinite(price)):
                row["price_usd"] = None


OVERSIZED_INT = object()


def json_integer(token):
    try:
        return int(token)
    except ValueError:
        # Defer the interpreter's digit-limit error until we know the field.
        return OVERSIZED_INT


def load_evidence():
    try:
        evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8-sig"), parse_int=json_integer)
        validate_evidence(evidence)
        # Reject non-finite numbers outside prices and escaped lone surrogates.
        json.dumps(evidence, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except EvidenceError:
        raise
    except OSError as exc:
        raise EvidenceError(f"cannot read file ({exc.strerror})") from None
    except UnicodeError:
        raise EvidenceError("invalid UTF-8 text") from None
    except json.JSONDecodeError as exc:
        raise EvidenceError(f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from None
    except RecursionError:
        raise EvidenceError("JSON nesting too deep") from None
    except (TypeError, ValueError):
        raise EvidenceError("non-finite or oversized JSON number") from None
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


def money(value):
    return str(value.quantize(Decimal("0.01"))) if value is not None else None


def in_price_range(number):
    # Fixed-point rendering expands positive exponents. Bound the raw value
    # before formatting, without requiring it to fit a cent-precision result.
    return abs(number.adjusted()) <= -DefaultContext.Etiny()


def positive_price(row):
    price = positive_decimal(row.get("price_usd"))
    return price if price is not None and in_price_range(price) else None


def normalize(price, ounce, grams):
    try:
        return price * ounce / grams
    except DecimalException:
        # Keep the original rounding (including subnormal results) whenever
        # possible. Only the intermediate product may need more range.
        with localcontext() as context:
            context.Emax = MAX_EMAX
            context.Emin = MIN_EMIN
            product = price * ounce
        return product / grams


def comparison_quote(row, unit, grams_per_ounce):
    price = positive_price(row)
    normalized = displayed = None
    if price and unit:
        grams = validate_mass(unit, "fine_grams_per_token")
        try:
            normalized = normalize(price, grams_per_ounce, grams)
            displayed = money(normalized)
        except DecimalException:
            # Attribute overflow to the larger multiplier. A standalone
            # conversion factor need not itself be a displayable amount.
            try:
                factor = grams_per_ounce / grams
            except DecimalException:
                raise EvidenceError("gold_units conversion is out of range") from None
            if factor > price:
                raise EvidenceError("gold_units conversion is out of range") from None
            price = normalized = None
    return {
        **row,
        "unit_evidence": unit,
        "normalized_price_usd": displayed,
    }, price, normalized


def comparable_time(snapshot, row):
    if row["quote_time"] in (None, ""):
        return "missing_token_quote_time", None
    try:
        quote_time = utc(row["quote_time"])
        age = (utc(snapshot["captured_at"]) - quote_time).total_seconds()
    except (ValueError, OverflowError):
        return "invalid_token_quote_time", None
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
    ounce = validate_mass(evidence, "fine_troy_ounce_grams")
    pairs = [
        comparison_quote(row, units.get(str(row["cmc_id"])), ounce)
        for row in (left, right)
    ]
    raw = [price for _, price, _ in pairs]
    if same_underlying and ids[0] != ids[1] and all(raw):
        try:
            result["nominal_price_ratio"] = money(max(raw) / min(raw))
        except DecimalException:
            # Ratio precision is independent of either quote's usability.
            pass

    normalized_prices = []
    times = []
    for quote, price, normalized in pairs:
        cmc_id = quote["cmc_id"]
        result["quotes"].append(quote)
        normalized_prices.append(normalized)
        if price is None:
            conditions.append({"code": "missing_token_price", "cmc_ids": [cmc_id]})
        if same_underlying and quote["unit_evidence"] is None:
            conditions.append({"code": "unverified_token_unit", "cmc_ids": [cmc_id]})
        time_error, quote_time = comparable_time(snapshot, quote)
        if time_error:
            conditions.append({"code": time_error, "cmc_ids": [cmc_id]})
        times.append(quote_time)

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
        if not (a or b):
            raise EvidenceError("gold_units conversion is out of range")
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
    try:
        main()
    except EvidenceError as exc:
        raise SystemExit(str(exc))
    except RecursionError:
        raise SystemExit(str(EvidenceError("JSON nesting too deep"))) from None
