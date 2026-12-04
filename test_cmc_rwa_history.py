import copy,unittest
from cmc_rwa_history import normalize_history,DAYS

def fixture():
    # Synthetic, based solely on official schema. Not actual quotes.
    return {'status':{'error_code':0,'timestamp':'2026-12-02T12:00:00Z','credit_count':1},'data':{'rwa_assets':[
        {'rwa_id':i,'slug':slug,'symbol':symbol,'has_tokens':True,'quotes':[
            {'timestamp':d+'T05:00:00Z','convert_id':2781,'convert_symbol':'USD','average_tokenized_price':base+j,'tokenized_market_cap':10000,'tokenized_volume_24h':100}
            for j,d in enumerate(DAYS)]} for i,slug,symbol,base in [(2,'nvidia','NVDA',100),(1,'gold','GOLD',200)]]}}

def check(d):return normalize_history(d,'synthetic','SYNTHETIC_SCHEMA_FIXTURE')
class TestHistory(unittest.TestCase):
    def test_full_fixture(self):
        a=check(fixture());self.assertTrue(a['price_coverage_complete']);self.assertEqual(a['assets']['gold']['price_coverage'],7);self.assertAlmostEqual(a['assets']['nvidia']['window_return_pct'],6);self.assertEqual(a['evidence'],'SYNTHETIC_SCHEMA_FIXTURE')
    def test_missing_day(self):
        d=fixture();d['data']['rwa_assets'][0]['quotes'].pop(1);a=check(d);self.assertEqual(a['assets']['nvidia']['price_coverage'],6);self.assertIsNone(a['assets']['nvidia']['window_return_pct']);self.assertFalse(a['price_coverage_complete'])
    def test_missing_asset(self):
        d=fixture();d['data']['rwa_assets'].pop();a=check(d);self.assertEqual(a['assets']['gold']['price_coverage'],0);self.assertIsNone(a['assets']['gold']['has_tokens'])
    def test_wrong_id(self):
        d=fixture();d['data']['rwa_assets'][0]['rwa_id']=99
        with self.assertRaises(ValueError):check(d)
    def test_duplicate_day(self):
        d=fixture();q=d['data']['rwa_assets'][0]['quotes'];q.append(copy.deepcopy(q[0]))
        with self.assertRaises(ValueError):check(d)
    def test_out_of_range(self):
        d=fixture();d['data']['rwa_assets'][0]['quotes'][0]['timestamp']='2026-12-02T00:00:00Z'
        with self.assertRaises(ValueError):check(d)
    def test_wrong_currency(self):
        d=fixture();d['data']['rwa_assets'][0]['quotes'][0]['convert_symbol']='EUR'
        with self.assertRaises(ValueError):check(d)
    def test_api_error(self):
        d=fixture();d['status']['error_code']='1022'
        with self.assertRaises(ValueError):check(d)
    def test_null_price(self):
        d=fixture();d['data']['rwa_assets'][0]['quotes'][0]['average_tokenized_price']=None;a=check(d);self.assertEqual(a['assets']['nvidia']['price_coverage'],6);self.assertIsNone(a['assets']['nvidia']['window_return_pct'])
    def test_no_tokens(self):
        d=fixture();d['data']['rwa_assets'][1]['has_tokens']=False;d['data']['rwa_assets'][1]['quotes']=[];a=check(d);self.assertEqual(a['assets']['gold']['price_coverage'],0);self.assertIsNone(a['assets']['gold']['window_return_pct'])
    def test_invalid_price(self):
        d=fixture();d['data']['rwa_assets'][0]['quotes'][0]['average_tokenized_price']=-1
        with self.assertRaises(ValueError):check(d)
    def test_order(self):
        d=fixture();d['data']['rwa_assets'].reverse();d['data']['rwa_assets'][0]['quotes'].reverse();self.assertEqual(check(d),check(fixture()))
if __name__=='__main__':unittest.main()
