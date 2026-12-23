<p align="center">
  <img src="https://cdn.jsdelivr.net/gh/alltradingapi/alltradingapi-python@v1.0.2/assets/hero.svg" alt="All Trading API" width="100%">
</p>

# alltradingapi

Python client for the [All Trading API](https://alltradingapi.com) — candles,
assets, saved candles, candle history, chart images, trade result checks,
signals and market analysis for Quotex, Pocket Option and Binolla.

- Zero dependencies, standard library only
- Sync and async clients
- Typed, ships `py.typed`
- Automatic retries on rate limits and server errors
- Python 3.10+

| | |
|---|---|
| [![PyPI](https://img.shields.io/pypi/v/alltradingapi.svg?v=1.0.3)](https://pypi.org/project/alltradingapi/) | [![Python](https://img.shields.io/pypi/pyversions/alltradingapi.svg?v=1.0.3)](https://pypi.org/project/alltradingapi/) |
| [![License](https://img.shields.io/badge/license-MIT-green)](LICENSE) | |

## Install

```
pip install alltradingapi
```

Get an API key from [alltradingapi.com](https://alltradingapi.com). Each
endpoint type has its own key. The simplest setup is one default key:

```
export ATA_API_KEY=ap_yourkey
```

You can also pass keys per product, or per call — see
[authentication](#authentication).

## Quickstart

```python
from alltradingapi import Client

with Client() as ata:  # uses ATA_API_KEY
    assets = ata.assets(only_open=True)
    print("open assets:", len(assets))

    candles = ata.candles("EURUSD_otc", hours=2, timeframe="1m")
    print("last close:", candles[-1].close)
```

## Endpoints

| method | endpoint | returns |
|---|---|---|
| `ata.assets()` | `/qx_assets` | list of assets with open state and payouts |
| `ata.candles(asset)` | `/qx_candles` | current candles (OHLC) |
| `ata.history(asset)` | `/qx_history` | candle history |
| `ata.saved(asset)` | `/qx_saved` | saved candles from the archive |
| `ata.screenshot(asset)` | `/qx_ss_pro_v2` | chart image as PNG bytes |
| `ata.result(asset, time, direction)` | `/qx_result` | trade result check |
| `ata.timeframes()` | `/qx_timeframes` | timeframes the saved candles come in |
| `ata.signal(asset)` | `/qx_signal` | next-candle direction |
| `ata.analyzer(asset)` | `/qx_analyzer_v4` | market read; `version="v3"`, `"v5"` or `"v6"` for the others |
| `ata.market_trend(asset)` | `/qx_market_trend` | trend, support/resistance, safety |
| `ata.future(start_time, end_time)` | `/qx_future` | upcoming entries in a time window |
| `ata.check(image)` | `/qx_check` | the asset shown in a chart image |

Common options: `timeframe` (`5s`…`4h`), `timezone` (`"-3"`, `"UTC"`,
`"Asia/Dhaka"`, …), `hours` (1–24), `count` (1–1000 for saved candles).
Invalid values raise `ValidationError` before any request is sent.

## Pocket Option and Binolla

The same calls work for two more brokers, through `ata.pocket` (`/po_*`) and
`ata.binolla` (`/bi_*`):

```python
ata.pocket.candles("#AAPL", hours=1)          # Pocket Option stocks start with #
ata.binolla.saved("EURUSD_otc", count=200)
ata.pocket.analyzer("EURUSD_otc").side        # "call", "put" or None
```

They have `assets`, `candles`, `history`, `saved`, `timeframes`, `screenshot`,
`result`, `analyzer` (v4) and `market_trend`. `signal`, `future`, `check` and
the other analyzer versions are for Quotex only.

## Signals and analysis

```python
signal = ata.signal("EURUSD_otc", timeframe="1m")
if signal.success:
    print(signal.direction, signal.confidence, signal.reason)
else:
    print(signal.message)                     # e.g. the asset is closed

trend = ata.market_trend("EURUSD_otc", timeframes="1m,5m,15m")
print(trend.side, trend.to_dict())            # the full analysis is all there

window = ata.future("06:00", "08:00", assets=["EURUSD_otc", "USDBDT_otc"])
for entry in window.signals:
    print(entry.asset, entry.entry_time, entry.main_direction)

found = ata.check("screenshot.png")           # image bytes work too
print(found.asset)
```

A signal is a reading of past prices, not a promise about the next candle.

## Saving a chart image

```python
png = ata.screenshot("EURUSD_otc", timeframe="1m")
with open("chart.png", "wb") as f:
    f.write(png)   # real PNG, 1200x680, returned by the API
```

Drawing options: `theme` (`"1"`–`"6"`), `ema`, `ema_period`, `channel`, `snr`,
`patterns`, `pattern`, `ptarget`, `zigzag` and its `zz_*` settings.

## Result check

```python
outcome = ata.result("EURUSD_otc", time="20:00", direction="call", mtg=1)
print(outcome.result)        # TradeOutcome.WIN / LOSE / REFUND / PENDING / ...

# an older day, looked up in the saved candles
ata.result("EURUSD_otc", date="2026-12-01", time="20:00", direction="call")
```

## Async

```python
import asyncio
from alltradingapi import AsyncClient

async def main():
    async with AsyncClient() as ata:
        assets = await ata.assets(only_open=True)
        symbols = [a.symbol for a in assets if a.is_otc][:10]

        # candles for many assets at once; failures stay per-asset
        results = await ata.scan(symbols, hours=1)
        for symbol, candles in results.items():
            if not isinstance(candles, Exception):
                print(symbol, len(candles), "candles")

asyncio.run(main())
```

## Authentication

Keys are sent as a bearer header by default. Resolution order:

1. per-call `api_key=...`
2. `Client(keys={"quotex-quotes": "ap_..."})`
3. `Client(keys={"default": "ap_..."})`
4. `Client(api_key="ap_...")`
5. `ATA_API_KEY` environment variable
6. per-product `ATA_KEY_QUOTEX_QUOTES`, `ATA_KEY_POCKET_SAVED`, etc.

Product ids are the broker name plus the API: `quotex-`, `pocket-` or
`binolla-` followed by `assets`, `quotes` (candles), `realtime` (history),
`saved`, `timeframes`, `screenshots`, `results`, `analyzer-v4` or
`market-trend`. Quotex also has `signals`, `future`, `check`, `analyzer` (v3),
`analyzer-v5` and `analyzer-v6`. The timeframe list also works with the
saved-candles key.

Use `auth_mode="query"` if you prefer `?key=` in the URL instead.

## User-Agent

Every request sends a `User-Agent` header. By default it is a real browser
string, picked at random for each request. To send your own fixed one:

```python
ata = Client(user_agent="my-app/1.0")
```

## Errors and retries

429 and 5xx responses are retried automatically with backoff, honouring
`Retry-After`. After the retries are exhausted you get a specific exception:

```python
from alltradingapi.errors import (
    ALLError, AuthenticationError, PermissionDeniedError,
    RateLimitError, ValidationError, UpstreamError,
)

try:
    candles = ata.candles("EURUSD_otc")
except RateLimitError as e:
    print("slow down, retry after", e.retry_after, "s")
except ValidationError as e:
    print("bad parameter:", e.message)
except UpstreamError:
    print("feed is down, try again later")
```

Every error carries `.status`, `.message`, `.payload` and a redacted `.url`.

While the API is switched off for maintenance (503) you get `MaintenanceError` at
once, without retries; `.retry_after` says how many seconds to wait.

Requests time out after 30 seconds; analyzers get 60 and the image check 190.
`Client(timeout=...)` sets one limit for everything.

## Staying up to date

The client checks PyPI once per process and refuses to run if a newer
version exists, unless you opt out:

```python
ata = Client(update_policy="warn")     # strict (default) | ask | warn | off
```

Escape hatches: `ATA_UPDATE_POLICY=off`, `ATA_SKIP_UPDATE=1`,
`Client(allow_outdated=True)`. Check without gating:
`ata.check_updates(force=True)`.

## More examples

See the [examples/](examples/) folder: quickstart, candle history with a
sparkline, chart images with async scanning, and signals for three brokers.

## License & disclaimer

MIT — see [LICENSE](LICENSE). © 2026 All Trading API.

Independent, unofficial API. Not affiliated with, endorsed by, or connected
to Quotex, Pocket Option or Binolla. Trading involves substantial risk. This
SDK provides market data and analysis only — it cannot place trades and is not
financial advice.
