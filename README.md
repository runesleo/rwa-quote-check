# RWA Quote Check

[简体中文](README.zh.md)

RWA Quote Check verifies whether two recorded USD quotes for a tokenized asset can be compared. It checks CoinMarketCap instrument IDs, fine gold weight and individual quote timestamps. The browser, command line and read-only MCP tool use the same calculation.

[Open the working demo](https://runesleo.github.io/rwa-quote-check/). The interactive replay runs in the browser with no setup.

## Try three recorded cases

Open [demo.html](demo.html) in a browser. The page runs offline and includes English and Chinese.

| Case | Result |
| --- | --- |
| Gold units | The USD prices per token for CGO and PAXG have a 31.05× ratio. In USD per fine troy ounce, they are $3,625.76 and $3,619.13. The individual quote timestamps are missing, so the tool withholds the comparison spread. |
| NVDA lookup | The same ticker matches CMC IDs 38153 and 40685 in the RWA capture. An exact CMC ID resolves one instrument. |
| Timed gold | The Keyless replay records PAXG and XAUt at the same time. Their historical quote dispersion is 5.46 basis points. |

Expand **Source and calculation** to see the capture time, endpoint, source hash and comparison policy. The older dashboard is available in [snapshot-demo.html](snapshot-demo.html). Its synthetic example and historical-data test are labeled there.

## Reproduce the checks

The core runs with Python 3.9 or later. The optional MCP tool requires Python 3.10 or later. This package was checked on Python 3.12.

```sh
python3 -B rwa_quote_check.py compare CGO PAXG
python3 -B rwa_quote_check.py lookup NVDA
python3 -B rwa_quote_check.py --snapshot keyless-gold compare PAXG XAUt
python3 -B -m unittest discover -v
python3 -B render_quote_check.py
```

The included [quote evidence](quote_evidence.json) contains the inputs used by the three entry points. The [official run note](proof/verified-run.md) records how to verify the capture hashes. The browser builder generates the complete page from the included evidence and Python rules.

If `quote_evidence.json` is unreadable or malformed, the CLI and page builder exit with a one-line error and MCP returns a tool error. Missing or unusable prices produce `missing_token_price` and no price ratio or dispersion.

## Connect an MCP client

Install the pinned SDK in an isolated Python environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
.venv/bin/python -m unittest -v test_quote_check_mcp
```

Start `quote_check_mcp.py` with that interpreter as a local stdio server in a compatible MCP client. Use absolute paths in the client configuration.

```json
{
  "mcpServers": {
    "cmc-rwa-quote-check": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["/absolute/path/to/quote_check_mcp.py"]
    }
  }
}
```

The tool is `check_rwa_quotes`. Pass `{"first":"NVDA"}` for an identity lookup or `{"first":"PAXG","second":"XAUt","snapshot":"keyless-gold"}` for the historical comparison. Quotes are checked against the packaged capture time. The output includes each reason, the result, and the source reference.

## CoinMarketCap integration

The authenticated capture used `GET /v5/real-world-assets/quotes/latest` with `rwa_id=2,1` and `convert=USD`. It returned HTTP 200, 16 entries and 15 prices. Seven entries are included in the v5 replay. The separate CoinMarketCap Keyless capture supplies the two timed quotes.

The replay needs no key. To reproduce the authenticated adapter request with your own eligible CMC key, set `CMC_PRO_API_KEY` in your environment and run the command below. Each invocation sends one request.

```sh
python3 cmc_rwa_probe.py --rwa-live --save-rwa-response rwa-live-response.json --html rwa-live.html
```

Market data and instrument metadata are provided by [CoinMarketCap](https://coinmarketcap.com/). The comparisons describe recorded quotes. They establish neither available fills nor execution costs.

## API feedback

The RWA quote endpoint links underlying asset IDs to individual instrument IDs in one response. The selected RWA records omit quote times at token level, so Quote Check withholds time-sensitive dispersion for that replay. The Keyless snapshot provides a separate example with matching individual quote times.
