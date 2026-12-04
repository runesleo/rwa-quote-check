import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from rwa_quote_check import compare, load_evidence, lookup


class QuoteCheckTests(unittest.TestCase):
    def setUp(self):
        self.data = load_evidence()

    def test_official_gold_normalizes_units_and_withholds_dispersion(self):
        out = compare(self.data, "official-rwa", "CGO", "PAXG")
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["nominal_price_ratio"], "31.05")
        self.assertEqual([q["normalized_price_usd"] for q in out["quotes"]], ["3625.76", "3619.13"])
        self.assertEqual([q["quote_time"] for q in out["quotes"]], [None, None])
        self.assertEqual({c["code"] for c in out["conditions"]}, {"missing_token_quote_time"})
        self.assertIsNone(out["dispersion_bp"])
        self.assertEqual(out["source"]["returned_token_count"], 16)
        self.assertEqual(out["source"]["returned_priced_token_count"], 15)
        self.assertEqual(len(out["source"]["response_sha256"]), 64)

    def test_duplicate_ticker_requires_identity_selection(self):
        out = lookup(self.data, "official-rwa", " nvda ")
        self.assertEqual(out["state"], "ambiguous")
        self.assertEqual([r["cmc_id"] for r in out["matches"]], [38153, 40685])
        pair = compare(self.data, "official-rwa", "NVDA", "NVDAX")
        self.assertEqual(pair["status"], "selection_required")
        self.assertIsNone(pair["dispersion_bp"])
        selected = lookup(self.data, "official-rwa", "40685")
        self.assertEqual(selected["state"], "matched")
        self.assertIn("Robinhood", selected["matches"][0]["name"])

    def test_archived_timed_quotes_are_comparable(self):
        out = compare(self.data, "keyless-gold", "PAXG", "XAUt")
        self.assertEqual(out["status"], "comparable")
        self.assertEqual(out["dispersion_bp"], "5.46")
        self.assertEqual(out["timestamp_skew_seconds"], 0)
        self.assertEqual(out["source"]["captured_at"], "2026-12-03T17:06:07.112Z")
        self.assertNotEqual(out["source"]["response_sha256"], out["source"]["identity_response_sha256"])
        self.assertEqual([q["quote_time"] for q in out["quotes"]], ["2026-12-03T17:05:02.000Z"] * 2)

    def test_same_token_and_different_underlyings_do_not_produce_spreads(self):
        for snap, first, second, reason in [
            ("keyless-gold", "PAXG", "4705", "same_token"),
            ("official-rwa", "CGO", "40685", "different_underlyings"),
            ("official-rwa", "36992", "38093", "unverified_token_unit"),
        ]:
            with self.subTest(first=first, second=second):
                r = compare(self.data, snap, first, second)
                self.assertIn(reason, {c["code"] for c in r["conditions"]})
                self.assertIsNone(r["dispersion_bp"])

    def test_unavailable_token_does_not_search_another_snapshot(self):
        r = compare(self.data, "keyless-gold", "CGO", "PAXG")
        self.assertEqual(r["status"], "selection_required")
        self.assertEqual(r["resolutions"][0]["state"], "not_found")

    def test_quote_time_validation_has_distinct_reasons(self):
        for replacement, code in [
            ("2026-12-03T17:04:01Z", "quote_time_skew_too_large"),
            ("2026-12-03T16:00:01Z", "quote_outside_snapshot_age_window"),
            ("2026-12-03T17:06:08Z", "quote_outside_snapshot_age_window"),
            ("2026-12-03T17:05:02", "invalid_token_quote_time"),
        ]:
            with self.subTest(code=code):
                data = copy.deepcopy(self.data)
                data["snapshots"]["keyless-gold"]["quotes"][0]["quote_time"] = replacement
                r = compare(data, "keyless-gold", "PAXG", "XAUt")
                self.assertIn(code, {c["code"] for c in r["conditions"]})
                self.assertIsNone(r["dispersion_bp"])

    def test_missing_price_is_distinct_from_zero_spread(self):
        self.data["snapshots"]["keyless-gold"]["quotes"][0]["price_usd"] = None
        r = compare(self.data, "keyless-gold", "PAXG", "XAUt")
        self.assertEqual(r["status"], "not_comparable")
        self.assertIn("missing_token_price", {condition["code"] for condition in r["conditions"]})
        self.assertIsNone(r["dispersion_bp"])

    def test_cli_returns_the_same_check(self):
        tool = Path(__file__).with_name("rwa_quote_check.py")
        run = subprocess.run(
            [sys.executable, str(tool), "compare", "CGO", "PAXG"],
            text=True, check=True, capture_output=True,
        )
        self.assertEqual(json.loads(run.stdout), compare(self.data, "official-rwa", "CGO", "PAXG"))
