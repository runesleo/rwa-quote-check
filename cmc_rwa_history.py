#!/usr/bin/env python3
"""CMC asset-level RWA historical quote adapter. Offline only by default.
The response file must come from an authorized CMC Pro API request.
No credential reading, network calls, or account actions in this module.
"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cmc_rwa_probe import utc, finite

ENDPOINT = 'https://pro-api.coinmarketcap.com/v5/real-world-assets/quotes/historical'
PARAMS = {'rwa_slug':'nvidia,gold','interval':'daily','count':7,'convert':'USD',
          'time_end':'2026-12-01T23:59:59Z'}
EXPECTED = {'nvidia': (2,'NVDA'), 'gold': (1,'GOLD')}
# The daily observations may use a non-midnight UTC time; compare dates,
# but only pair observations with identical timestamps when doing comparisons.
START = '2026-11-25'
END = '2026-12-01'
DAYS = [(datetime.fromisoformat(START)+timedelta(days=i)).date().isoformat() for i in range(7)]


def normalize_history(payload, response_sha256, evidence='UNVERIFIED_LOCAL_RESPONSE'):
    if not isinstance(payload,dict): raise ValueError('invalid envelope')
    status = payload.get('status')
    if not isinstance(status,dict) or str(status.get('error_code'))!='0':
        raise ValueError('API error; never use partial error payload as data')
    timestamp = utc(status['timestamp'])
    data = payload.get('data')
    if not isinstance(data,dict) or not isinstance(data.get('rwa_assets'),list):
        raise ValueError('unexpected RWA history envelope')
    assets = {}
    for asset in data['rwa_assets']:
        if not isinstance(asset,dict): raise ValueError('invalid asset record')
        slug = asset.get('slug')
        if slug not in EXPECTED: raise ValueError('unexpected asset slug')
        if slug in assets: raise ValueError('duplicate asset')
        rid,symbol = EXPECTED[slug]
        if str(asset.get('rwa_id'))!=str(rid) or asset.get('symbol')!=symbol:
            raise ValueError('asset identity mismatch')
        if type(asset.get('has_tokens')) is not bool or not isinstance(asset.get('quotes'),list):
            raise ValueError('missing asset coverage metadata')
        if not asset['has_tokens'] and asset['quotes']: raise ValueError('inconsistent no-token history')
        by_day = {}
        for q in asset['quotes']:
            if not isinstance(q,dict): raise ValueError('invalid history point')
            if str(q.get('convert_id'))!='2781' or q.get('convert_symbol')!='USD':
                raise ValueError('unexpected conversion currency')
            dt=utc(q['timestamp']); day=dt.date().isoformat()
            if day not in DAYS or dt > timestamp: raise ValueError('timestamp outside frozen completed-day window')
            if day in by_day: raise ValueError('duplicate daily point')
            fields={'price':q.get('average_tokenized_price'),'market_cap':q.get('tokenized_market_cap'),'volume_24h':q.get('tokenized_volume_24h')}
            if fields['price'] is not None and not finite(fields['price'],positive=True): raise ValueError('invalid aggregate price')
            for key in ('market_cap','volume_24h'):
                if fields[key] is not None and not finite(fields[key]): raise ValueError('invalid aggregate field')
            by_day[day]={'day':day,'timestamp':dt.isoformat(),**fields}
        points=[by_day[d] for d in DAYS if d in by_day]
        priced=[p for p in points if p['price'] is not None]
        missing=[day for day in DAYS if day not in by_day or by_day[day]['price'] is None]
        full=not missing and asset['has_tokens']
        assets[slug]={'rwa_id':rid,'symbol':symbol,'has_tokens':asset['has_tokens'],'points':points,
            'price_coverage':len(priced),'expected':len(DAYS),'missing_price_days':missing,
            'complete_price_coverage':full,
            'window_return_pct':((by_day[END]['price']/by_day[START]['price']-1)*100) if full else None}
    for slug,(rid,symbol) in EXPECTED.items():
        if slug not in assets:
            assets[slug]={'rwa_id':rid,'symbol':symbol,'has_tokens':None,'points':[],
                'price_coverage':0,'expected':len(DAYS),'missing_price_days':DAYS[:],
                'complete_price_coverage':False,'window_return_pct':None}
    return {'source':ENDPOINT,'parameters':PARAMS,'evidence':evidence,'response_sha256':response_sha256,
        'api_timestamp':timestamp.isoformat(),'credit_count':status.get('credit_count'),
        'scope':'asset-level aggregated tokenized quotes, NOT individual token/pool prices or underlying spot reference',
        'price_coverage_complete':all(x['complete_price_coverage'] for x in assets.values()),'assets':assets}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--response',type=Path,help='local JSON from an authorized RWA historical request')
    p.add_argument('--request',action='store_true',help='show exact request spec without any key')
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.request:
        if a.response: p.error('choose one mode')
        result={'method':'GET','endpoint':ENDPOINT,'parameters':PARAMS,'maximum_expected_data_points':14,'documented_credit_count_if_14_returned':1,'requires_own_authorized_key':True,'network_called':False}
    elif a.response:
        raw=a.response.read_bytes()
        if len(raw)>1000000: raise ValueError('response exceeds 1 MB limit')
        result=normalize_history(json.loads(raw),hashlib.sha256(raw).hexdigest())
    else:p.error('specify --request or --response')
    output=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:a.output.write_text(output+'\n',encoding='utf-8')
    print(output)

if __name__=='__main__':main()
