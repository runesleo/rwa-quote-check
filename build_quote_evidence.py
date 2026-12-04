"""Extract the demo's quote fields from the two recorded CMC responses."""
import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from cmc_rwa_probe import ENDPOINT, RWA_ENDPOINT, normalize, utc

RWA_SHA = "b1871a8d19a889933ef5bbb09acfc8de46df5f0fa32a2af7a857a23d32d4d238"
KEYLESS_SHA = "45c996f05fb205b496cd3ae385c250bec571d8ee051815b61bd3fc12bfab5f43"
RWA_IDS = {20245, 4705, 5176, 38153, 40685, 36992, 38093}
GRAMS_PER_TROY_OUNCE = "31.1034768"
GOLD_UNITS = {
    "20245": {
        "fine_grams_per_token": "0.9999",
        "label": "1 gram of gold at 999.9 fineness",
        "label_zh": "每枚 1 克黄金，纯度 999.9‰",
        "source": "ComTech Gold whitepaper, §4.2",
        "url": "https://www.comtechgold.com/assets/pdf/cgo_whitepaper_v1.pdf#page=5",
    },
    "4705": {
        "fine_grams_per_token": GRAMS_PER_TROY_OUNCE,
        "label": "1 fine troy ounce of gold",
        "label_zh": "每枚 1 金衡盎司纯金",
        "source": "Paxos PAX Gold terms, §4.2",
        "url": "https://www.paxos.com/terms-and-conditions/pax-gold-terms-conditions",
    },
    "5176": {
        "fine_grams_per_token": GRAMS_PER_TROY_OUNCE,
        "label": "1 fine troy ounce of gold",
        "label_zh": "每枚 1 金衡盎司纯金",
        "source": "Tether Gold Relevant Information Document, page 5",
        "url": (
            "https://gold.tether.to/Relevant%20Information%20Document%20-"
            "%20TG%20Commodities%2C%20S.A.%20de%20C.V.%20%28ENG%29.pdf#page=5"
        ),
    },
}


def load_capture(path, expected_sha):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError(f"unexpected source bytes for {path.name}")
    data = json.loads(raw, parse_float=Decimal)
    if str(data["status"]["error_code"]) != "0":
        raise ValueError(f"{path.name} is not a successful CMC capture")
    utc(data["status"]["timestamp"])
    return data


def quote_row(asset, token):
    return {
        "cmc_id": token["crypto_id"],
        "symbol": token["symbol"],
        "name": token["name"],
        "issuer": token.get("issuer_name"),
        "rwa_id": asset["rwa_id"],
        "underlying": asset["symbol"],
        "price_usd": str(token["price"]) if token["price"] is not None else None,
        "quote_time": token.get("last_updated"),
    }


def build(rwa_data, keyless_data):
    assets = rwa_data["data"]["rwa_assets"]
    tokens = [t for a in assets for t in a["tokens"]]
    rwa_rows = [
        quote_row(asset, token)
        for asset in assets
        for token in asset["tokens"]
        if token["crypto_id"] in RWA_IDS
    ]
    by_id = {row["cmc_id"]: row for row in rwa_rows}
    if set(by_id) != RWA_IDS or len(rwa_rows) != len(RWA_IDS):
        raise ValueError("the expected unique token IDs are missing")
    keyless = normalize(keyless_data, KEYLESS_SHA)
    keyless_rows = []
    for quote in keyless["rows"]:
        if quote["id"] in (4705, 5176):
            # Keep the market data in its own snapshot. Only identity is reused.
            identity = by_id[quote["id"]]
            if quote["symbol"].casefold() != identity["symbol"].casefold():
                raise ValueError("Keyless and RWA token identities differ")
            keyless_rows.append({
                **identity,
                "price_usd": str(quote["price"]),
                "quote_time": quote["last_updated"],
            })
    if sorted(row["cmc_id"] for row in keyless_rows) != [4705, 5176]:
        raise ValueError("the recorded Keyless gold pair is missing")
    return {
        "schema_version": 1,
        "fine_troy_ounce_grams": GRAMS_PER_TROY_OUNCE,
        "mass_standard_url": (
            "https://www.nist.gov/system/files/documents/2025/12/23/"
            "2026_NIST_HB133_AppendixE-20251222.pdf?v=8#page=19"
        ),
        "gold_units": GOLD_UNITS,
        "snapshots": {
            "official-rwa": {
                "label": "CMC RWA v5 replay",
                "endpoint": RWA_ENDPOINT + "?rwa_id=2,1&convert=USD",
                "docs_url": "https://coinmarketcap.com/api/documentation/pro-api-reference/real-world-assets/",
                "captured_at": rwa_data["status"]["timestamp"],
                "response_sha256": RWA_SHA,
                "returned_token_count": len(tokens),
                "returned_priced_token_count": sum(t.get("price") is not None for t in tokens),
                "quotes": rwa_rows,
            },
            "keyless-gold": {
                "label": "CMC Keyless gold replay",
                "endpoint": ENDPOINT + "?id=36992%2C38093%2C4705%2C5176&convert=USD",
                "docs_url": "https://coinmarketcap.com/api/keyless/",
                "captured_at": keyless["api_timestamp"],
                "response_sha256": KEYLESS_SHA,
                "identity_response_sha256": RWA_SHA,
                "quotes": keyless_rows,
            },
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rwa_response", type=Path)
    parser.add_argument("keyless_response", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("quote_evidence.json"))
    args = parser.parse_args()
    evidence = build(
        load_capture(args.rwa_response, RWA_SHA),
        load_capture(args.keyless_response, KEYLESS_SHA),
    )
    args.out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
