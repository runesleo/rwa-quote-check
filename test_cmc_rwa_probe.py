import unittest, json, copy
from pathlib import Path
from cmc_rwa_probe import analyze, normalize, render

S = json.loads(Path(__file__).with_name('cmc_rwa_snapshot.json').read_text())

class TestRWA(unittest.TestCase):
    def test_synthetic_fixture_dispersion(self):
        a,b=analyze(S)
        self.assertAlmostEqual(a['quote_dispersion_bps'],200.0,places=9)
        self.assertAlmostEqual(b['quote_dispersion_bps'],100.0,places=9)
    def test_order_independent(self):
        d=copy.deepcopy(S);d['rows'].reverse()
        self.assertEqual(analyze(d),analyze(S))
    def test_missing_id(self):
        d=copy.deepcopy(S);d['rows'].pop()
        with self.assertRaises(ValueError):analyze(d)
    def test_duplicate_id(self):
        d=copy.deepcopy(S);d['rows'].append(d['rows'][0])
        with self.assertRaises(ValueError):analyze(d)
    def test_wrong_identity(self):
        d=copy.deepcopy(S);d['rows'][0]['symbol']='WRONG'
        with self.assertRaises(ValueError):analyze(d)
    def test_bad_price(self):
        d=copy.deepcopy(S);d['rows'][0]['price']=0
        with self.assertRaises(ValueError):analyze(d)
    def test_stale(self):
        d=copy.deepcopy(S);d['rows'][0]['last_updated']='2026-12-02T11:00:00Z'
        self.assertIsNone(analyze(d)[1]['quote_dispersion_bps'])
    def test_missing_volume(self):
        d=copy.deepcopy(S);d['rows'][0]['volume_24h']=None
        self.assertIsNone(analyze(d)[1]['volume_ratio'])
    def test_observed_quote_list_shape(self):
        # Reconstructed contract fixture from observed normalized rows;
        # not the original raw response.
        rows=[]
        for x in S['rows']:
            rows.append({k:x[k] for k in ('id','name','symbol')} | {'quote':[{'id':2781,'symbol':'USD',**{k:x[k] for k in ('price','market_cap','volume_24h','last_updated')}}]})
        p={'data':rows,'status':{'error_code':'0','timestamp':S['api_timestamp']}}
        self.assertEqual(analyze(normalize(p,'fixture')),analyze(S))
    def test_identity_and_history_boundary(self):
        h=render(S,analyze(S));self.assertEqual(h.count('class="addr"'),4);self.assertIn('实际获得历史点数 0',h);self.assertIn('429 / 1022',h)
    def test_html_label(self):
        h=render(S,analyze(S));self.assertIn('合成数据演示',h);self.assertIn('不会自动刷新',h);self.assertIn('200.00 bp',h)

if __name__=='__main__': unittest.main()
