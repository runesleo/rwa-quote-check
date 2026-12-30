"""Build the portable replay page from the same check used by the CLI and MCP."""
import argparse
import html
import json
from datetime import timedelta, timezone
from decimal import Decimal
from itertools import product
from pathlib import Path

from cmc_rwa_probe import utc
from rwa_quote_check import EvidenceError, compare, in_price_range, load_evidence, lookup, snapshot_reference

HERE = Path(__file__).resolve().parent
SHANGHAI = timezone(timedelta(hours=8))


def usd(value):
    if value is None:
        return "—"
    number = Decimal(value)
    return f"${number:,.2f}" if in_price_range(number) else "—"


def shanghai(value):
    try:
        return utc(value).astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M:%S UTC+8")
    except (ValueError, OverflowError):
        raise EvidenceError("timestamp cannot be displayed in UTC+8") from None


def display_check(evidence, key, first, second):
    result = compare(evidence, key, first, second)
    # Keep browser formatters from coercing invalid prices or dates.
    fields = {"missing_token_price": "price_usd", "invalid_token_quote_time": "quote_time"}
    for condition in result["conditions"]:
        field = fields.get(condition["code"])
        if field:
            for quote in result["quotes"]:
                if quote["cmc_id"] in condition["cmc_ids"]:
                    quote[field] = None
    return result


def boot_payload(evidence):
    snapshots = {}
    for key, snapshot in evidence["snapshots"].items():
        ids = [str(row["cmc_id"]) for row in snapshot["quotes"]]
        symbols = {row["symbol"].casefold() for row in snapshot["quotes"]}
        references = {
            value: lookup(evidence, key, value)
            for value in sorted(set(ids) | symbols)
        }
        checks = {}
        for ai, bi in product(ids, repeat=2):
            result = display_check(evidence, key, ai, bi)
            checks[f"{ai}:{bi}"] = {
                field: result[field] for field in (
                    "status", "conditions", "quotes", "nominal_price_ratio",
                    "normalization_unit", "timestamp_skew_seconds", "dispersion_bp",
                )
            }
        snapshots[key] = {
            "source": snapshot_reference(snapshot),
            "choices": [
                {field: row[field] for field in ("cmc_id", "symbol", "name")}
                for row in snapshot["quotes"]
            ],
            "checks": checks,
            "lookups": {q: r["matches"] for q, r in references.items()},
        }
    return {"snapshots": snapshots, "mass_standard_url": evidence["mass_standard_url"]}


def fallback_cards(evidence):
    first = display_check(evidence, "official-rwa", "CGO", "PAXG")
    items = []
    for row in first["quotes"]:
        unit = row["unit_evidence"]
        link = (
            f'<p class="unit-source"><a href="{html.escape(unit["url"], quote=True)}">'
            f'{html.escape(unit["label"])} ↗</a></p>'
        ) if unit else ""
        items.append(
            f'<article class="quote"><div class="identity"><strong>{html.escape(row["symbol"])}</strong>'
            f'<span>{html.escape(row.get("issuer") or row["name"])}</span></div>'
            f'<dl><div><dt>USD / token</dt><dd>{usd(row["price_usd"])}</dd></div>'
            '<div><dt>USD / fine troy oz</dt>'
            f'<dd data-field="normalized">{usd(row["normalized_price_usd"])}</dd></div>'
            f'<div><dt>Quote time</dt><dd>Unavailable</dd></div></dl>'
            f'{link}</article>'
        )
    if first["nominal_price_ratio"] is None:
        return '<p>Comparison unavailable.</p><div class="quote-grid">' + "".join(items) + "</div>"
    return (
        '<div class="verdict blocked" id="verdict" data-status="not_comparable">'
        '<div><strong>Quote times needed</strong><p>CGO and PAXG can be shown in the same unit.'
        ' The original response has neither token’s quote time.</p></div>'
        f'<div class="measure" data-field="nominal-ratio">{first["nominal_price_ratio"]}×'
        '<span>raw per-token price ratio</span></div></div>'
        '<div class="quote-grid">' + "".join(items) + "</div>"
    )


def render():
    evidence = load_evidence()
    code = json.dumps(boot_payload(evidence), ensure_ascii=False, separators=(",", ":"))
    code = code.replace("<", "\\u003c").replace("&", "\\u0026")
    first = evidence["snapshots"]["official-rwa"]
    timed = compare(evidence, "keyless-gold", "PAXG", "XAUt")
    nvda = lookup(evidence, "official-rwa", "NVDA")
    names = "".join(f"<li>{html.escape(row['name'])} · {row['cmc_id']}</li>" for row in nvda["matches"])
    fallback = (
        '<details><summary>NVDA resolves to two CMC IDs</summary><ul>' + names + '</ul></details>'
    )
    if timed["status"] == "comparable":
        fallback += (
            '<details><summary>Timed gold replay · ' + timed["dispersion_bp"] + ' bp</summary>'
            '<p>PAXG and XAUt share the token quote timestamp ' +
            shanghai(timed["quotes"][0]["quote_time"]) + '.</p></details>'
        )
    receipt = (
        '<div class="source-body"><p>' + html.escape(first["label"]) + ' · ' +
        shanghai(first["captured_at"]) + '</p><p>GET <code>' +
        html.escape(first["endpoint"]) + '</code></p><p>Response SHA-256 <code>' +
        html.escape(first["response_sha256"]) + '</code></p><p>CMC returned 16 token entries. '
        'This replay includes seven selected entries.</p></div>'
    )
    template = (HERE / "quote_check.template.html").read_text(encoding="utf-8")
    return (
        template.replace("__INITIAL_RESULT__", fallback_cards(evidence))
        .replace("__FALLBACK_CASES__", fallback)
        .replace("__INITIAL_RECEIPT__", receipt)
        .replace("__BOOT_DATA__", code)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "demo.html")
    args = parser.parse_args()
    try:
        args.out.write_text(render(), encoding="utf-8")
    except EvidenceError as exc:
        raise SystemExit(str(exc))
    except RecursionError:
        raise SystemExit(str(EvidenceError("JSON nesting too deep"))) from None
    except OSError as exc:
        raise SystemExit(f"Cannot render {str(args.out)!r}: {exc.strerror}") from None
