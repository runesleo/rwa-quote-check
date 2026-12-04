import copy
import json
import pathlib
import unittest
from unittest.mock import MagicMock, patch

import cmc_rwa_probe as probe


FIXTURE = pathlib.Path(__file__).with_name('cmc_rwa_latest_example.json')


class RwaQuotesLatestTests(unittest.TestCase):
    def setUp(self):
        self.raw = FIXTURE.read_bytes()
        self.payload = json.loads(self.raw)

    def test_replay_preserves_identity_and_demonstrates_both_comparison_outcomes(self):
        snapshot = probe.normalize_rwa(self.raw, replay=True)
        groups = probe.analyze(snapshot)
        self.assertEqual([[x['id'] for x in g['tokens']] for g in groups], [[36992, 38093], [4705, 5176]])
        self.assertEqual(groups[0]['timestamp_skew_seconds'], 8)
        self.assertAlmostEqual(groups[0]['quote_dispersion_bps'], 6.61157, places=5)
        self.assertIsNone(groups[1]['timestamp_skew_seconds'])
        self.assertIsNone(groups[1]['quote_dispersion_bps'])
        page = probe.render(snapshot, groups)
        self.assertIn('合成数据演示', page)
        self.assertIn('1/2 组满足报价比较条件', page)
        self.assertIn('报价离散度 6.61 bp', page)
        self.assertIn('接口未提供代币报价时间', page)
        self.assertNotIn('已获取的真实快照', page)

    def test_missing_token_quote_time_suppresses_dispersion(self):
        self.payload['data']['rwa_assets'][0]['tokens'][0].pop('last_updated')
        snapshot = probe.normalize_rwa(json.dumps(self.payload).encode(), replay=True)
        self.assertIsNone(probe.analyze(snapshot)[0]['quote_dispersion_bps'])

    def test_cross_asset_mapping_fails_without_substitution(self):
        assets = self.payload['data']['rwa_assets']
        assets[0]['tokens'][0], assets[1]['tokens'][0] = assets[1]['tokens'][0], assets[0]['tokens'][0]
        snapshot = probe.normalize_rwa(json.dumps(self.payload).encode(), replay=True)
        with self.assertRaisesRegex(ValueError, 'missing expected asset'):
            probe.analyze(snapshot)

    def test_duplicate_asset_rejected(self):
        assets = self.payload['data']['rwa_assets']
        assets.append(copy.deepcopy(assets[0]))
        with self.assertRaisesRegex(ValueError, 'duplicate RWA asset ID'):
            probe.normalize_rwa(json.dumps(self.payload).encode(), replay=True)

    def test_ambiguous_currency_rejected(self):
        self.payload['data']['rwa_assets'][0]['quotes'].append({'symbol': 'USD'})
        with self.assertRaisesRegex(ValueError, 'ambiguous RWA USD quote'):
            probe.normalize_rwa(json.dumps(self.payload).encode(), replay=True)

    @patch('cmc_rwa_probe.urllib.request.build_opener')
    def test_keyed_fetch_sends_once_only_to_official_host(self, build_opener):
        response = MagicMock(status=200)
        response.read.return_value = self.raw
        open_request = build_opener.return_value.open
        open_request.return_value.__enter__.return_value = response
        key = 'dummy-test-key-9e32c311'
        self.assertEqual(probe.fetch_rwa(key), self.raw)
        open_request.assert_called_once()
        request = open_request.call_args.args[0]
        self.assertEqual(request.full_url, probe.RWA_ENDPOINT + '?rwa_id=2%2C1&convert=USD')
        self.assertNotIn(key, request.full_url)
        self.assertEqual(request.get_header('X-cmc_pro_api_key'), key)
        self.assertIsInstance(build_opener.call_args.args[0], probe.NoRedirect)

    @patch('cmc_rwa_probe.urllib.request.build_opener')
    def test_http_failure_hides_response_details(self, build_opener):
        secret_detail = 'must-not-be-printed'
        build_opener.return_value.open.side_effect = probe.urllib.error.HTTPError(
            probe.RWA_ENDPOINT, 401, secret_detail, {}, None,
        )
        with self.assertRaisesRegex(ValueError, '^CMC RWA request returned HTTP 401$'):
            probe.fetch_rwa('dummy-test-key-9e32c311')


class ReplayProvenanceTests(unittest.TestCase):
    def test_unmarked_payload_retains_recorded_replay_label(self):
        import cmc_rwa_probe as probe
        documented = json.loads(pathlib.Path(__file__).with_name('cmc_rwa_latest_example.json').read_bytes())
        documented.pop('synthetic')
        snapshot = probe.normalize_rwa(json.dumps(documented).encode(), replay=True)
        html = probe.render(snapshot, probe.analyze(snapshot))
        self.assertIn('CMC RWA 离线回放', html)
        self.assertIn('原始 HTTP 响应 SHA256', html)
