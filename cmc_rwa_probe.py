#!/usr/bin/env python3
"""Private CMC quote comparison. Offline by default, with opt-in API modes."""
import argparse
import hashlib
import html
import json
import math
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ENDPOINT = 'https://pro-api.coinmarketcap.com/public-api/v3/cryptocurrency/quotes/latest'
RWA_ENDPOINT = 'https://pro-api.coinmarketcap.com/v5/real-world-assets/quotes/latest'
RWA_ASSETS = {2: ('NVDA', (36992, 38093)), 1: ('GOLD', (4705, 5176))}
GROUPS = [('英伟达 · NVIDIA', 36992, 38093), ('黄金 · Gold', 4705, 5176)]
ASSETS = {36992: ('NVDAX', 'xStocks / Backed Assets'), 38093: ('NVDAon', 'Ondo'), 4705: ('PAXG', 'Paxos'), 5176: ('XAUt', 'Tether')}
SOURCE_DOC = 'https://coinmarketcap.com/api/documentation/pro-api-reference/real-world-assets/'


def utc(s):
    dt = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timestamp must include a timezone')
    return dt.astimezone(timezone.utc)


def finite(v, positive=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    return v > 0 if positive else v >= 0


def normalize(payload, digest):
    status = payload.get('status', {})
    if str(status.get('error_code')) != '0':
        raise ValueError('API status not successful')
    timestamp = status['timestamp']
    utc(timestamp)
    data = payload.get('data', {})
    items = list(data.items()) if isinstance(data, dict) else [(x.get('id'), x) for x in data if isinstance(x, dict)] if isinstance(data, list) else []
    rows = []
    for key, item in items:
        if isinstance(item, list):
            if len(item) != 1:
                raise ValueError('ambiguous asset record')
            item = item[0]
        if not isinstance(item, dict):
            continue
        ident = int(item.get('id', key))
        if ident not in ASSETS:
            continue
        quote = item.get('quote', item.get('quotes', {}))
        if isinstance(quote, dict):
            q = quote.get('USD')
        elif isinstance(quote, list):
            us = [x for x in quote if isinstance(x, dict) and (x.get('symbol') == 'USD' or str(x.get('id', x.get('crypto_id', x.get('convert_id', '')))) == '2781')]
            if len(us) != 1:
                raise ValueError('missing or ambiguous USD quote')
            q = us[0]
        else:
            q = None
        if not isinstance(q, dict):
            raise ValueError('missing USD quote')
        rows.append({'id': ident, 'symbol': item.get('symbol'), 'name': item.get('name'), 'price': q.get('price'), 'market_cap': q.get('market_cap'), 'volume_24h': q.get('volume_24h'), 'last_updated': q.get('last_updated', item.get('last_updated'))})
    return {'source': ENDPOINT, 'api_timestamp': timestamp, 'response_sha256': digest, 'credit_count': status.get('credit_count'), 'rows': rows}


def live():
    url = ENDPOINT + '?' + urllib.parse.urlencode({'id': ','.join(map(str, ASSETS)), 'convert': 'USD'})
    req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'RWA-private-demo/1.0'})
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read(1000001)
        if len(raw) > 1000000:
            raise ValueError('response exceeds bounded size')
        if resp.status != 200:
            raise ValueError('HTTP request failed')
    return normalize(json.loads(raw), hashlib.sha256(raw).hexdigest())


def normalize_rwa(raw, replay):
    payload = json.loads(raw)
    status = payload['status']
    if str(status.get('error_code')) != '0':
        raise ValueError('CMC RWA API returned a non-success status')
    utc(status['timestamp'])

    seen = set()
    rows = []
    for asset in payload['data']['rwa_assets']:
        rwa_id = asset['rwa_id']
        if rwa_id not in RWA_ASSETS or rwa_id in seen:
            raise ValueError('unexpected or duplicate RWA asset ID')
        symbol, token_ids = RWA_ASSETS[rwa_id]
        if asset['symbol'] != symbol:
            raise ValueError(f'RWA identity mismatch for {rwa_id}')
        seen.add(rwa_id)

        usd_quotes = [quote for quote in asset['quotes'] if quote.get('symbol') == 'USD']
        if len(usd_quotes) != 1:
            raise ValueError(f'missing or ambiguous RWA USD quote for {symbol}')
        usd = usd_quotes[0]
        for token in asset['tokens']:
            if token['crypto_id'] not in token_ids:
                continue
            rows.append({
                'id': token['crypto_id'], 'symbol': token['symbol'], 'name': token.get('name'),
                'price': token.get('price'), 'market_cap': token.get('market_cap'),
                'volume_24h': token.get('volume_24h'), 'last_updated': token.get('last_updated'),
                'rwa_id': rwa_id, 'aggregate_usd_price': usd.get('average_tokenized_price'),
            })
    if seen != set(RWA_ASSETS):
        raise ValueError('missing expected RWA asset')

    return {
        'source': RWA_ENDPOINT, 'api_timestamp': status['timestamp'],
        'response_sha256': hashlib.sha256(raw).hexdigest(),
        'credit_count': status.get('credit_count'), 'rows': rows, 'replay': replay,
        **({'synthetic': True} if payload.get('synthetic') is True else {}),
    }


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_rwa(api_key):
    query = urllib.parse.urlencode({'rwa_id': ','.join(map(str, RWA_ASSETS)), 'convert': 'USD'})
    request = urllib.request.Request(f'{RWA_ENDPOINT}?{query}', headers={
        'Accept': 'application/json', 'X-CMC_PRO_API_KEY': api_key,
    })
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            if response.status != 200:
                raise ValueError(f'CMC RWA request returned HTTP {response.status}')
            raw = response.read(1_000_001)
    except urllib.error.HTTPError as exc:
        raise ValueError(f'CMC RWA request returned HTTP {exc.code}') from None
    except (urllib.error.URLError, TimeoutError):
        raise ValueError('could not reach the CMC RWA endpoint') from None
    if len(raw) > 1_000_000:
        raise ValueError('CMC RWA response exceeds 1 MB')
    if api_key.encode('utf-8') in raw:
        raise ValueError('CMC RWA response unexpectedly contains the request credential')
    return raw


def analyze(snapshot):
    timestamp = utc(snapshot['api_timestamp'])
    rows = {}
    for r in snapshot['rows']:
        ident = int(r['id'])
        if ident not in ASSETS:
            continue
        if ident in rows:
            raise ValueError(f'duplicate asset id {ident}')
        if str(r['symbol']).lower() != ASSETS[ident][0].lower():
            raise ValueError(f'asset identity mismatch {ident}')
        if not finite(r.get('price'), positive=True):
            raise ValueError(f'invalid price {ident}')
        updated_at = r.get('last_updated')
        if snapshot['source'] == RWA_ENDPOINT and updated_at is None:
            age = None
        else:
            age = (timestamp - utc(updated_at)).total_seconds()
        rows[ident] = dict(r, age_seconds=age, fresh=None if age is None else -120 <= age <= 300)
    if set(rows) != set(ASSETS):
        raise ValueError('missing expected asset; do not substitute by ticker')
    groups = []
    for label, left, right in GROUPS:
        a, b = rows[left], rows[right]
        skew = None
        if a['last_updated'] is not None and b['last_updated'] is not None:
            skew = abs((utc(a['last_updated']) - utc(b['last_updated'])).total_seconds())
        comparable = bool(a['fresh'] and b['fresh'] and skew is not None and skew <= 60)
        p, q = a['price'], b['price']
        gap = abs(p-q) / ((p+q)/2) * 10000 if comparable else None
        volume_ratio = max(a['volume_24h'], b['volume_24h']) / min(a['volume_24h'], b['volume_24h']) if all(finite(x.get('volume_24h'), positive=True) for x in (a,b)) else None
        groups.append({'asset': label, 'tokens': [a,b], 'quote_dispersion_bps': gap, 'volume_ratio': volume_ratio, 'timestamp_skew_seconds': skew, 'comparable': comparable})
    return groups


def _quote_comparison_reason(group):
    if group['timestamp_skew_seconds'] is None:
        return '至少一个版本缺少报价时间，目前可查看单笔报价'
    if any(not token['fresh'] for token in group['tokens']):
        return '至少一个版本的报价时间不在这次快照的可比时段内'
    return '两笔报价的时间差超出比较条件'


def _render_snapshot(snapshot, groups):
    def esc(x): return html.escape(str(x), quote=True)
    def usd(n, d=2): return f'${n:,.{d}f}' if finite(n) else '未提供'
    def millions(n): return f'${n/1_000_000:,.2f}M' if finite(n) else '未提供'
    official_rwa = snapshot['source'] == RWA_ENDPOINT
    snapshot_label = '已获取的真实快照'
    if official_rwa:
        snapshot_label = 'CMC RWA 离线回放' if snapshot['replay'] else 'CMC RWA API 响应'
    synthetic = snapshot.get('synthetic') is True
    if synthetic:
        snapshot_label = '合成数据演示'
    digest_label = '样例数据 SHA256' if synthetic else '原始 HTTP 响应 SHA256'
    page_title = 'CMC RWA 版本对照 · 参赛样例' if synthetic else 'CMC RWA 版本对照 · 私有样件'
    eyebrow = 'CMC API HACKATHON · OFFLINE DEMO' if synthetic else 'CMC API HACKATHON · PRIVATE RESEARCH PROTOTYPE'
    sections = []
    for g in groups:
        tokens = g['tokens']; max_vol = max((t['volume_24h'] for t in tokens if finite(t.get('volume_24h'))), default=0)
        cells = []
        for r in tokens:
            vol = r.get('volume_24h'); width = (100*vol/max_vol) if finite(vol) and max_vol else 0
            updated_at = r['last_updated'] or '接口未提供代币报价时间'
            cells.append(f'''<div class="token"><div class="token-head"><b>{esc(r['symbol'])}</b><span>{esc(ASSETS[int(r['id'])][1])}</span></div><div class="price">{usd(r['price'],4)}</div><div class="metrics"><span>24h 成交额</span><strong>{millions(vol)}</strong></div><div class="bar"><i style="width:{width:.2f}%"></i></div><div class="metrics"><span>代币市值</span><strong>{millions(r.get('market_cap'))}</strong></div><div class="fine">CMC ID {r['id']} · {esc(updated_at)}</div></div>''')
        gap = g['quote_dispersion_bps']
        gaptext = f'报价离散度 {gap:.2f} bp' if gap is not None else '暂不可比'
        comparison_reason = (
            f'<p class="fine comparison-reason">{esc(_quote_comparison_reason(g))}。</p>'
            if gap is None else ''
        )
        ratio = f'{g["volume_ratio"]:.2f}×' if g['volume_ratio'] is not None else '未知'
        skew = g['timestamp_skew_seconds']
        timing = f'时间戳差 {skew:.0f}s' if skew is not None else '报价同步性未知'
        asset_summary = ''
        if official_rwa:
            asset = tokens[0]
            asset_summary = f'<p class="fine">RWA ID {asset["rwa_id"]} · CMC 代币化报价均值 {usd(asset["aggregate_usd_price"], 4)}</p>'
        sections.append(f'''<section><div class="section-head"><h2>{esc(g['asset'])}</h2><span class="tag">{esc(gaptext)}</span></div>{comparison_reason}{asset_summary}<div class="tokens">{''.join(cells)}</div><div class="foot">成交额较大版本 / 较小版本：<b>{ratio}</b> · {timing}</div></section>''')
    comparable_count = sum(group['comparable'] for group in groups)
    coverage = f'{comparable_count}/{len(groups)} 组满足报价比较条件'
    evidence_html = (
        f'<p>公开 API：<a href="{ENDPOINT}?id=36992%2C38093%2C4705%2C5176&amp;convert=USD">CMC Keyless Quotes Latest</a>'
        f' · <a href="{SOURCE_DOC}">RWA API 文档</a>。</p>'
    )
    scope_html = '<p>发行商映射来自官方 RWA 文档示例；完整资产级、链级映射与历史专用接口尚未实测。专用历史接口需要既有账户密钥。本样件不读密钥、不连接钱包、不发起交易。</p>'
    if official_rwa:
        evidence_html = f'<p>CMC RWA Quotes Latest · <code>/v5/real-world-assets/quotes/latest</code> · <a href="{SOURCE_DOC}">官方文档</a>。</p>'
        scope_html = '<p>每组关联 CMC 返回的原资产和代币 ID。若缺少各代币的报价时间，仍展示报价，但不计算离散度。</p>'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{page_title}</title><style>
:root{{color-scheme:light dark;--bg:#f5f6f8;--card:#fff;--text:#17212d;--muted:#596675;--line:#e0e4ea;--accent:#23628a;--bar:#4f86a5}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}main{{max-width:880px;margin:auto;padding:32px 20px 48px}}h1{{font-size:30px;letter-spacing:-.6px;margin:8px 0 10px;line-height:1.25}}h2{{font-size:18px;margin:0}}p{{margin:8px 0}}.eyebrow,.fine{{font-size:12px;color:var(--muted)}}.eyebrow{{letter-spacing:.08em;font-weight:650}}.lede{{color:var(--muted);max-width:650px}}.snapshot{{margin:20px 0 22px;padding:13px 16px;border:1px solid var(--line);border-radius:12px;background:var(--card)}}.snapshot b{{color:var(--accent)}}section{{border:1px solid var(--line);background:var(--card);border-radius:16px;padding:20px;margin-bottom:16px}}.section-head{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}}.tag{{font-size:13px;font-variant-numeric:tabular-nums;color:var(--accent);border:1px solid var(--line);padding:4px 10px;border-radius:999px}}.tokens{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.token{{border:1px solid var(--line);border-radius:10px;padding:14px;min-width:0}}.token-head,.metrics{{display:flex;justify-content:space-between;align-items:baseline;gap:10px}}.token-head span,.metrics span{{color:var(--muted);font-size:12px}}.price{{font-size:26px;letter-spacing:-.5px;font-weight:650;font-variant-numeric:tabular-nums;margin:9px 0 14px}}.metrics strong{{font-size:14px;font-variant-numeric:tabular-nums}}.bar{{height:7px;background:var(--line);border-radius:4px;margin:7px 0 12px;overflow:hidden}}.bar i{{display:block;height:100%;background:var(--bar)}}.fine{{overflow-wrap:anywhere;margin-top:12px}}.foot{{color:var(--muted);font-size:13px;margin-top:14px}}.evidence{{font-size:13px;color:var(--muted);overflow-wrap:anywhere}}a{{color:var(--accent)}}summary{{cursor:pointer;font-weight:600;color:var(--text)}}@media(max-width:550px){{main{{padding:24px 14px}}.tokens{{grid-template-columns:1fr}}h1{{font-size:26px}}section{{padding:15px}}.price{{font-size:24px}}}}@media(prefers-color-scheme:dark){{:root{{--bg:#15181d;--card:#20242b;--text:#e5e9ef;--muted:#a3afbd;--line:#363d48;--accent:#9bc6e2;--bar:#6398b9}}}}
.comparison-reason{{margin-top:-8px;margin-bottom:12px}}.snapshot p{{margin:6px 0}}
</style></head><body><main><div class="eyebrow">{eyebrow}</div><h1>同一现实资产，多个链上版本</h1><p class="lede">通过稳定的 CMC ID 对照代币版本的价格、市值与成交额。用于数据研究和来源核验，不提供买卖或套利建议。</p><div class="snapshot"><b>{snapshot_label}</b> · {esc(snapshot['api_timestamp'])}<p>{coverage} · <a href="#comparison-rules">查看报价比较条件</a></p><span class="fine">本页为保存快照，不会自动刷新。</span></div>{''.join(sections)}<section class="evidence"><details open><summary id="comparison-rules">报价比较条件与数据来源</summary><p>每组需要两笔落在快照可比时段、且时间接近的报价，才显示报价离散度。</p>{evidence_html}<p>报价离散度 = 两个代币报价的绝对差 / 两者均值 × 10,000（bp）。它不是相对传统资产的溢价，也不是可执行价差；24h 成交额不等于即时订单深度。</p>{scope_html}<p class="fine">{digest_label}：{esc(snapshot.get('response_sha256','unknown'))}</p></details></section></main></body></html>'''


def render(snapshot, groups):
    """Render the saved quote snapshot and independently recorded metadata/limit evidence."""
    page = _render_snapshot(snapshot, groups)
    identity_path = pathlib.Path(__file__).with_name('cmc_rwa_identity.json')
    if not identity_path.is_file():
        return page
    evidence = json.loads(identity_path.read_text(encoding='utf-8'))
    identities = evidence['rows']
    if len(identities) != len(ASSETS) or {int(x['id']) for x in identities} != set(ASSETS):
        raise ValueError('identity evidence incomplete or duplicate')
    def esc(v): return html.escape(str(v), quote=True)
    rows = []
    for x in identities:
        if str(x['symbol']).lower() != ASSETS[int(x['id'])][0].lower():
            raise ValueError('metadata symbol mismatch')
        rows.append(f'<tr><td><b>{esc(x["symbol"])}</b><br><span class="fine">CMC ID {int(x["id"])}</span></td><td>{esc(str(x["platform"]).title())}</td><td class="addr">{esc(x["address"])}</td></tr>')
    attempt = evidence['history_attempt']
    if attempt['returned_points'] != 0 or attempt['successful_series'] != 0:
        raise ValueError('new historical evidence requires explicit history renderer review')
    section = f'''<section><div class="section-head"><h2>链上身份与历史数据</h2><span class="tag">4/4 身份已核</span></div><p class="fine">CMC 官方元数据 · {esc(evidence['api_timestamp'])}。选取同链对照，不代表全部部署链或发行商官方独立审计。</p><div style="overflow-x:auto"><table class="identity"><thead><tr><th>代币</th><th>链</th><th>合约地址</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div><div class="history-status"><b>历史数据：尚不可用</b><p>7 个完整 UTC 日（11月25日至12月1日）· 4/4 匿名历史请求返回 429 / 1022 · 实际获得历史点数 0。</p><p>已准备资产级 RWA 历史响应适配器。该接口需要本人有效 API Key；未获得真实响应前不绘制曲线、不计算收益或覆盖率。</p><a href="{SOURCE_DOC}">官方 RWA API 文档</a></div></section>'''
    page = page.replace('完整资产级、链级映射与历史专用接口尚未实测。','本轮已核验四个代币的官方 CMC 合约映射；资产级历史专用接口尚未实测。')
    page = page.replace('</style>', '.identity{border-collapse:collapse;width:100%;font-size:13px;text-align:left}.identity th,.identity td{padding:10px 8px;border-bottom:1px solid var(--line);vertical-align:top}.identity th{color:var(--muted)}.addr{font-family:ui-monospace,monospace;font-size:11px;overflow-wrap:anywhere;word-break:break-all}.history-status{margin-top:18px;padding:12px 14px;border:1px solid var(--line);border-radius:10px;color:var(--muted);font-size:13px}.history-status b{color:var(--text)}</style>')
    return page.replace('<section class="evidence">', section + '<section class="evidence">')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group()
    src.add_argument('--live', action='store_true', help='one anonymous public GET')
    src.add_argument('--rwa-live', action='store_true', help='one official RWA GET using CMC_PRO_API_KEY')
    src.add_argument('--rwa-response', type=pathlib.Path, help='replay a saved official-format RWA response offline')
    src.add_argument('--snapshot', type=pathlib.Path, default=pathlib.Path(__file__).with_name('cmc_rwa_snapshot.json'))
    ap.add_argument('--html', type=pathlib.Path, help='optional local HTML output')
    ap.add_argument('--save-rwa-response', type=pathlib.Path, help='save the raw body from --rwa-live for replay')
    args = ap.parse_args()
    if args.save_rwa_response and not args.rwa_live:
        ap.error('--save-rwa-response requires --rwa-live')
    if args.save_rwa_response and args.html and args.html.resolve() == args.save_rwa_response.resolve():
        ap.error('HTML and raw response must have different output paths')
    if args.rwa_response and args.html and args.html.resolve() == args.rwa_response.resolve():
        ap.error('HTML output must not overwrite the replay input')

    try:
        if args.rwa_live:
            api_key = os.environ.get('CMC_PRO_API_KEY', '').strip()
            if not api_key:
                ap.error('set CMC_PRO_API_KEY locally to use --rwa-live')
            if not api_key.isascii() or not api_key.isprintable():
                ap.error('CMC_PRO_API_KEY contains invalid header characters')
            raw = fetch_rwa(api_key)
            snapshot = normalize_rwa(raw, replay=False)
        elif args.rwa_response:
            snapshot = normalize_rwa(args.rwa_response.read_bytes(), replay=True)
        elif args.live:
            snapshot = live()
        else:
            snapshot = json.loads(args.snapshot.read_text(encoding='utf-8'))
        groups = analyze(snapshot)
        if args.html:
            args.html.write_text(render(snapshot, groups), encoding='utf-8')
        if args.save_rwa_response:
            args.save_rwa_response.write_bytes(raw)
    except (KeyError, TypeError, json.JSONDecodeError):
        ap.exit(1, 'CMC response is missing fields or has an invalid shape\n')
    except (ValueError, OSError) as exc:
        ap.exit(1, f'{exc}\n')

    result = {k: snapshot.get(k) for k in ('source', 'api_timestamp', 'response_sha256')}
    if snapshot['source'] == RWA_ENDPOINT:
        result.update(credit_count=snapshot['credit_count'], replay=snapshot['replay'])
    if snapshot.get('synthetic') is True:
        result['synthetic'] = True
    result['groups'] = groups
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
