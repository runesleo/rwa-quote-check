# Verified official run

At 2026-12-04 08:14:22.834 UTC, the official CoinMarketCap RWA quote endpoint returned HTTP 200 and status error code zero.

| Observation | Result |
| --- | --- |
| Endpoint | GET /v5/real-world-assets/quotes/latest |
| Query | rwa_id=2,1 and convert=USD |
| Underlying groups | NVIDIA and Gold |
| Token entries in the full response | 16 total, 15 with a price |
| Quotes selected for the dashboard | NVDAX, NVDAon, PAXG and XAUt |
| API credits | 1 |
| Token-level quote times | Absent for the four selected quotes |
| Groups eligible for quote dispersion | 0 of 2 |

The original v3 adapter verified the authenticated response and an offline replay of the same bytes. The response SHA-256 is `b1871a8d19a889933ef5bbb09acfc8de46df5f0fa32a2af7a857a23d32d4d238`. Machine-readable run metadata is in [verified-run.json](verified-run.json). [CoinMarketCap RWA endpoint documentation](https://coinmarketcap.com/api/documentation/pro-api-reference/real-world-assets/#quotes-latest)

## Quote Check evidence

The current demo selects seven entries from the official response. It also selects two gold quotes from an earlier Keyless response whose source SHA-256 is `45c996f05fb205b496cd3ae385c250bec571d8ee051815b61bd3fc12bfab5f43`. CoinMarketCap recorded this Keyless response at 2026-12-03 17:06:07.112 UTC. Both selected gold quotes have an individual timestamp of 2026-12-03 17:05:02 UTC. The RWA response supplies their instrument IDs and shared underlying. The two captures retain separate clocks and hashes.

| Case | Source | Expected replay result |
| --- | --- | --- |
| CGO / PAXG | RWA v5 | $3,625.76 and $3,619.13 per fine troy ounce. Missing individual quote timestamps withhold dispersion. |
| NVDA ticker | RWA v5 | IDs 38153 and 40685 both match. |
| PAXG / XAUt | Keyless prices with RWA instrument IDs | Shared quote time and 5.46 basis points of dispersion. |

The [included evidence](../quote_evidence.json) is sufficient to rebuild the page and repeat all three checks. If you have both exact source captures, `python3 -B build_quote_evidence.py rwa-live-response.json keyless-response.json` checks both SHA-256 hashes and regenerates the evidence. The capture builder reads only local files.
