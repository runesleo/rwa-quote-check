import asyncio
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from rwa_quote_check import EvidenceError, compare, load_evidence, lookup

HERE = Path(__file__).resolve().parent
OFFICIAL = ("compare", "CGO", "PAXG")
TIMED = ("--snapshot", "keyless-gold", "compare", "PAXG", "XAUt")
CLI = "rwa_quote_check.py"
RENDER = ("render_quote_check.py", "--out", "page.html")


class EvidenceCopy:
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in (CLI, RENDER[0], "quote_check_mcp.py", "cmc_rwa_probe.py",
                     "quote_check.template.html", "quote_evidence.json"):
            shutil.copyfile(HERE / name, self.root / name)
        self.path = self.root / "quote_evidence.json"
        self.original = self.path.read_bytes()

    def save(self, evidence):
        self.path.write_text(json.dumps(evidence), encoding="utf-8")


class EvidenceTests(EvidenceCopy, unittest.TestCase):
    def invoke(self, *args):
        result = subprocess.run([sys.executable, "-B", *args], cwd=self.root,
                                capture_output=True, timeout=10)
        self.assertNotIn(b"Traceback", result.stderr)
        return result

    def success(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        return result.stdout

    def check_error(self, problem):
        for command in ((CLI, *OFFICIAL), RENDER):
            with self.subTest(command=command):
                result = self.invoke(*command)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                message = result.stderr.decode()
                self.assertEqual(len(message.splitlines()), 1)
                self.assertIn("quote_evidence.json", message)
                self.assertIn(problem, message)

    def test_file_errors(self):
        self.path.unlink()
        self.check_error("cannot read")
        for data, problem in [(b"", "JSON"), (b"{", "JSON"), (b"\xff", "UTF-8"),
                              (b"[]", "top-level"), (b"null", "top-level"), (b'"x"', "top-level")]:
            with self.subTest(data=data):
                self.path.write_bytes(data)
                self.check_error(problem)

    def test_invalid_structure(self):
        snapshot = "snapshots.official-rwa"
        row = snapshot + ".quotes.0"
        unit = "gold_units.4705"
        missing = object()
        cases = [
            ("schema_version", missing), ("schema_version", 2), ("snapshots", []),
            ("snapshots", missing), (snapshot, missing), (snapshot, None),
            (snapshot + ".quotes", missing), (snapshot + ".quotes", {}), (row, []),
            (row + ".symbol", 7), ("gold_units", missing), (unit, []),
            (unit + ".label", missing), ("fine_troy_ounce_grams", missing),
            ("fine_troy_ounce_grams", "abc"), ("snapshots.keyless-gold.captured_at", "bad"),
        ]
        cases.extend((row + "." + field, missing)
                     for field in ("symbol", "cmc_id", "rwa_id", "quote_time"))
        cases.extend((unit + ".fine_grams_per_token", value) for value in (missing, "0", "abc", True))
        for path, value in cases:
            with self.subTest(path=path, value=value):
                data = json.loads(self.original)
                target = data
                *keys, field = path.split(".")
                for key in keys:
                    target = target[int(key) if isinstance(target, list) else key]
                if value is missing:
                    del target[field]
                else:
                    target[int(field) if isinstance(target, list) else field] = value
                self.save(data)
                self.check_error("quotes" if path == row else field)

    def test_documented_commands_and_bom(self):
        # Captured stdout from HEAD, independent of the current library.
        cases = (OFFICIAL, ("lookup", "NVDA"), TIMED)
        for prefix in (b"", b"\xef\xbb\xbf"):
            self.path.write_bytes(prefix + self.original)
            for command in cases:
                fixture = HERE / "test_fixtures" / ("_".join(command) + ".json")
                self.assertEqual(self.success(CLI, *command), fixture.read_bytes())
            self.success(*RENDER)
            self.assertEqual((self.root / "page.html").read_bytes(), (HERE / "demo.html").read_bytes())

    def test_decimal_and_padded_prices(self):
        data = load_evidence()
        row = data["snapshots"]["keyless-gold"]["quotes"][0]
        for price in (Decimal("3723.18"), " 3723.18 "):
            row["price_usd"] = price
            result = compare(data, "keyless-gold", "PAXG", "XAUt")
            self.assertEqual(result["status"], "comparable")
            self.assertEqual(result["nominal_price_ratio"], "1.00")
            self.assertEqual(result["dispersion_bp"], "5.44")
        for value in ("NaN", "Infinity", "-Infinity", "0", "-1"):
            row["price_usd"] = Decimal(value)
            result = compare(data, "keyless-gold", "PAXG", "XAUt")
            self.assertEqual(result["conditions"], [{"code": "missing_token_price", "cmc_ids": [4705]}])

    def test_empty_required_snapshots(self):
        for key in ("official-rwa", "keyless-gold"):
            data = json.loads(self.original)
            self.assertTrue(data["snapshots"][key]["quotes"])
            data["snapshots"][key]["quotes"] = []
            self.save(data)
            self.check_error("quotes must be a nonempty list")

    def test_extreme_price_without_unit(self):
        from render_quote_check import display_check, usd

        data = load_evidence()
        del data["gold_units"]["20245"]
        row = next(q for q in data["snapshots"]["official-rwa"]["quotes"] if q["symbol"] == "CGO")
        for price in ("1e999999999999999999", "1e999999999"):
            row["price_usd"] = price
            self.save(data)
            result = json.loads(self.success(CLI, *OFFICIAL))
            self.assertIn({"code": "missing_token_price", "cmc_ids": [20245]}, result["conditions"])
            self.assertIsNone(result["nominal_price_ratio"])
            self.assertIsNone(json.loads(self.success(CLI, "lookup", "CGO"))["matches"][0]["price_usd"])
            page = display_check(data, "official-rwa", "CGO", "PAXG")
            self.assertIsNone(page["quotes"][0]["price_usd"])
            self.assertEqual(usd(price), "—")
            self.success(*RENDER)
            self.assertNotIn(price, (self.root / "page.html").read_text(encoding="utf-8"))

    def test_large_equal_prices_without_units(self):
        data = load_evidence()
        for row in data["snapshots"]["official-rwa"]["quotes"]:
            if row["symbol"] in ("NVDAX", "NVDAon"):
                row["price_usd"] = "1e999"
        self.save(data)
        result = json.loads(self.success(CLI, "compare", "NVDAX", "NVDAon"))
        self.assertEqual(result["nominal_price_ratio"], "1.00")
        self.assertNotIn("missing_token_price", [c["code"] for c in result["conditions"]])

    def test_conversion_overflow_with_valid_price(self):
        data = load_evidence()
        for grams in ("1e-24", "1e-25"):
            data["gold_units"]["4705"]["fine_grams_per_token"] = grams
            self.save(data)
            self.check_error("gold_units conversion is out of range")
            result = self.invoke(CLI, *TIMED)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr.decode().splitlines(),
                             [str(EvidenceError("gold_units conversion is out of range"))])

    def test_subnormal_product_preserves_rounding(self):
        data = load_evidence()
        data["fine_troy_ounce_grams"] = "1e-999999"
        for unit in data["gold_units"].values():
            unit["fine_grams_per_token"] = "1e-999999"
        data["snapshots"]["keyless-gold"]["quotes"][0]["price_usd"] = "0.0050000000000000000000000001"
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["quotes"][0]["normalized_price_usd"], "0.00")

    def test_zero_product_preserves_successful_dispersion(self):
        data = load_evidence()
        data["fine_troy_ounce_grams"] = "1e-999999"
        for row, price in zip(data["snapshots"]["keyless-gold"]["quotes"], ("1e-28", "1e-27")):
            row["price_usd"] = price
            data["gold_units"][str(row["cmc_id"])]["fine_grams_per_token"] = "1e-1000026"
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["quotes"][0]["normalized_price_usd"], "0.00")
        self.assertEqual(result["dispersion_bp"], "20000.00")

    def test_subnormal_conversion_factor(self):
        data = load_evidence()
        data["fine_troy_ounce_grams"] = "0.1"
        for token in ("4705", "5176"):
            data["gold_units"][token]["fine_grams_per_token"] = "1e999999"
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["dispersion_bp"], "5.46")

    def test_large_raw_prices(self):
        data = load_evidence()
        for row, price in zip(data["snapshots"]["keyless-gold"]["quotes"], ("1e26", "1e25")):
            row["price_usd"] = price
            data["gold_units"][str(row["cmc_id"])]["fine_grams_per_token"] = "311.034768"
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["nominal_price_ratio"], "10.00")
        self.assertEqual(result["dispersion_bp"], "16363.64")

    def test_extra_integer_and_nonfinite_fields(self):
        data = load_evidence()
        row = data["snapshots"]["keyless-gold"]["quotes"][0]
        row["extra"] = 10**700
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["quotes"][0]["extra"], 10**700)
        for field in ("issuer", "extra"):
            for value in (float("nan"), float("inf"), float("-inf")):
                row[field] = value
                self.save(data)
                self.check_error("issuer" if field == "issuer" else "non-finite")
            del row[field]

    def test_extreme_equal_masses(self):
        data = load_evidence()
        data["fine_troy_ounce_grams"] = "1e999999"
        for token in ("4705", "5176"):
            data["gold_units"][token]["fine_grams_per_token"] = "1e999999"
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["dispersion_bp"], "5.46")
        data["gold_units"]["4705"]["fine_grams_per_token"] = "1e-999999"
        self.save(data)
        self.check_error("conversion")
        with self.assertRaisesRegex(EvidenceError, "conversion"):
            compare(data, "keyless-gold", "PAXG", "XAUt")

    def test_unrepresentable_ratio_keeps_quotes(self):
        data = load_evidence()
        left, right = data["snapshots"]["keyless-gold"]["quotes"]
        right["price_usd"] = "1e25"
        for price, displayed in (("0.01", "0.01"), ("1e-30", "0.00")):
            left["price_usd"] = price
            self.save(data)
            result = json.loads(self.success(CLI, *TIMED))
            self.assertEqual(result["status"], "comparable")
            self.assertEqual(result["conditions"], [])
            self.assertIsNone(result["nominal_price_ratio"])
            self.assertEqual([q["normalized_price_usd"] for q in result["quotes"]],
                             [displayed, "10000000000000000000000000.00"])

    def test_deep_output(self):
        data = load_evidence()
        data["gold_units"]["4705"]["extra"] = "placeholder"
        for depth in (987, 1100):
            nested = "[" * depth + "0" + "]" * depth
            self.path.write_text(json.dumps(data).replace('"placeholder"', nested), encoding="utf-8")
            for command in ((CLI, *TIMED), RENDER):
                result = self.invoke(*command)
                if result.returncode:
                    self.assertEqual(result.stdout, b"")
                    self.assertEqual(len(result.stderr.splitlines()), 1)
                    self.assertIn(b"nesting too deep", result.stderr)
                else:
                    self.assertEqual(result.stderr, b"")

    def test_bad_output_destination(self):
        destinations = [self.root, self.root / "missing" / "page.html"]
        if Path("/dev/full").exists():
            destinations.append(Path("/dev/full"))
        for destination in destinations:
            result = self.invoke(RENDER[0], "--out", str(destination))
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(len(result.stderr.splitlines()), 1)
            self.assertIn(str(destination).encode(), result.stderr)

    def test_unusable_prices(self):
        missing = object()
        for value in (missing, None, True, False, "1_000", "abc", "  ", [], {}, "0", "-5",
                      "NaN", "Infinity", float("nan"), float("inf"), float("-inf"), "1e999", "1e-999999999",
                      "9" * 5000, "1e99999999999999999999999"):
            with self.subTest(value=str(value)[:32]):
                data = json.loads(self.original)
                for snapshot in data["snapshots"].values():
                    row = next(q for q in snapshot["quotes"] if q["symbol"] == "PAXG")
                    if value is missing:
                        del row["price_usd"]
                    else:
                        row["price_usd"] = value
                self.save(data)
                result = json.loads(self.success(CLI, *TIMED))
                self.assertEqual(result["conditions"], [{"code": "missing_token_price", "cmc_ids": [4705]}])
                self.assertIsNone(result["quotes"][0]["normalized_price_usd"])
                self.assertIsNone(result["nominal_price_ratio"])
                self.assertIsNone(result["dispersion_bp"])
                self.success(*RENDER)

    def test_oversized_json_numbers_and_normalization_overflow(self):
        data = json.loads(self.original)
        row = next(q for q in data["snapshots"]["official-rwa"]["quotes"] if q["symbol"] == "CGO")
        row["price_usd"] = "placeholder"
        # 1e25 fits at cent precision until CGO is converted from grams to ounces.
        for token in ("1e25", "1e999", "9" * 5000):
            self.path.write_text(json.dumps(data).replace('"placeholder"', token), encoding="utf-8")
            result = json.loads(self.success(CLI, *OFFICIAL))
            self.assertIn({"code": "missing_token_price", "cmc_ids": [20245]}, result["conditions"])
            self.assertIsNone(result["quotes"][0]["normalized_price_usd"])
            self.assertIsNone(result["nominal_price_ratio"])
            self.success(*RENDER)

    def test_numeric_price_and_wrong_time_type(self):
        data = json.loads(self.original)
        row = data["snapshots"]["keyless-gold"]["quotes"][0]
        row.update(price_usd=116.5, quote_time=42)
        self.save(data)
        result = json.loads(self.success(CLI, *TIMED))
        self.assertEqual(result["quotes"][0]["price_usd"], 116.5)
        self.assertEqual(result["quotes"][0]["normalized_price_usd"], "116.50")
        self.assertEqual(result["conditions"][0]["code"], "invalid_token_quote_time")
        self.success(*RENDER)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK is not installed")
class EvidenceMcpTests(EvidenceCopy, unittest.IsolatedAsyncioTestCase):
    async def test_extreme_price_without_unit(self):
        from unittest.mock import patch
        from quote_check_mcp import check_rwa_quotes

        data = load_evidence()
        del data["gold_units"]["20245"]
        row = next(q for q in data["snapshots"]["official-rwa"]["quotes"] if q["symbol"] == "CGO")
        row["price_usd"] = "1e999999999999999999"
        self.save(data)
        with patch("rwa_quote_check.EVIDENCE_PATH", self.path):
            self.assertIsNone(check_rwa_quotes("CGO")["matches"][0]["price_usd"])
            result = check_rwa_quotes("CGO", "PAXG")
            self.assertIn({"code": "missing_token_price", "cmc_ids": [20245]}, result["conditions"])

    async def test_stdio_recovers_after_repair(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=sys.executable, args=["-B", str(self.root / "quote_check_mcp.py")])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), 10)

                async def call():
                    return await asyncio.wait_for(session.call_tool("check_rwa_quotes", {"first": "NVDA"}), 10)

                for damage in (b"{", b'{"schema_version":1}'):
                    self.path.write_bytes(damage)
                    result = await call()
                    self.assertTrue(result.isError)
                    message = result.content[0].text
                    self.assertIn("Invalid quote evidence", message)
                    self.assertIn("quote_evidence.json", message)
                    self.assertNotIn("Traceback", message)
                self.path.write_bytes(self.original)
                result = await call()
                self.assertFalse(result.isError)
                self.assertEqual(result.structuredContent, lookup(load_evidence(), "official-rwa", "NVDA"))
