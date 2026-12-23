"""Broker routes and the :class:`Broker` access object.

The same calls work for three brokers. Quotex lives directly on the client
(``ata.candles(...)``); Pocket Option and Binolla are reached through
``ata.pocket`` and ``ata.binolla``::

    ata.pocket.candles("#AAPL", timeframe="5m")
    ata.binolla.analyzer("EURUSD_otc")

Every broker has its own product keys (``pocket-quotes``, ``binolla-saved``...).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .models import Analysis, Asset, Candle, SavedCandles, Timeframe, TradeResult

if TYPE_CHECKING:
    from .client import Client

__all__ = ["BROKERS", "Broker", "route", "products"]

# Broker name -> route prefix. The name is also the product-id prefix.
BROKERS: dict[str, str] = {"quotex": "qx", "pocket": "po", "binolla": "bi"}

# call -> (route suffix, product suffix), available for every broker
_SHARED: dict[str, tuple[str, str]] = {
    "assets": ("assets", "assets"),
    "candles": ("candles", "quotes"),
    "history": ("history", "realtime"),
    "saved": ("saved", "saved"),
    "timeframes": ("timeframes", "timeframes"),
    "screenshot": ("ss_pro_v2", "screenshots"),
    "result": ("result", "results"),
    "analyzer_v4": ("analyzer_v4", "analyzer-v4"),
    "market_trend": ("market_trend", "market-trend"),
}

# Quotex only
_QUOTEX_ONLY: dict[str, tuple[str, str]] = {
    "signal": ("signal", "signals"),
    "future": ("future", "future"),
    "check": ("check", "check"),
    "analyzer_v3": ("analyzer", "analyzer"),
    "analyzer_v5": ("analyzer_v5", "analyzer-v5"),
    "analyzer_v6": ("analyzer_v6", "analyzer-v6"),
}


def _entry(broker: str, call: str) -> tuple[str, str]:
    if call in _SHARED:
        return _SHARED[call]
    if broker == "quotex" and call in _QUOTEX_ONLY:
        return _QUOTEX_ONLY[call]
    raise KeyError(call)


def route(broker: str, call: str) -> str:
    """Return the public route of *call*, e.g. ``/po_candles``."""
    return f"/{BROKERS[broker]}_{_entry(broker, call)[0]}"


def products(broker: str, call: str) -> tuple[str, ...]:
    """Product ids whose key works for *call*, best match first."""
    main = f"{broker}-{_entry(broker, call)[1]}"
    if call == "timeframes":  # included with the saved-candles key
        return (main, f"{broker}-saved")
    return (main,)


class Broker:
    """The API calls of one broker, sharing the client's keys and connection."""

    def __init__(self, client: Client, name: str) -> None:
        self._client = client
        self.name = name

    def __repr__(self) -> str:
        return f"<Broker {self.name}>"

    def assets(
        self, *, only_open: bool = False, refresh: bool = False, api_key: str | None = None
    ) -> list[Asset]:
        """List every asset of this broker with open state and payout."""
        return self._client._get_assets(
            self.name, {}, only_open=only_open, refresh=refresh, api_key=api_key
        )

    def candles(
        self,
        asset: str,
        *,
        hours: int | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,
        api_key: str | None = None,
    ) -> list[Candle]:
        """Fetch recent candles for *asset*."""
        params = {"asset": asset, "hours": hours, "timeframe": timeframe, "timezone": timezone}
        return self._client._get_candles(self.name, "candles", params, api_key=api_key)

    def history(
        self,
        asset: str,
        *,
        hours: int | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,
        api_key: str | None = None,
    ) -> list[Candle]:
        """Fetch candle history for *asset* (same parameters as candles)."""
        params = {"asset": asset, "hours": hours, "timeframe": timeframe, "timezone": timezone}
        return self._client._get_candles(self.name, "history", params, api_key=api_key)

    def saved(
        self,
        asset: str,
        *,
        timeframe: str | None = None,
        count: int | None = None,
        timezone: str | None = None,
        api_key: str | None = None,
    ) -> SavedCandles:
        """Fetch saved candles from the archive."""
        params = {"asset": asset, "timeframe": timeframe, "timezone": timezone, "count": count}
        response = self._client._call(self.name, "saved", params, api_key=api_key)
        return SavedCandles.from_payload(response.json())

    def timeframes(self, *, api_key: str | None = None) -> list[Timeframe]:
        """List the timeframes the saved-candles API can build."""
        return self._client._get_timeframes(self.name, api_key=api_key)

    def screenshot(self, asset: str, *, api_key: str | None = None, **options: Any) -> bytes:
        """Download a chart image (PNG bytes).

        Takes the same options as :meth:`Client.screenshot`.
        """
        return self._client._get_image(self.name, {"asset": asset, **options}, api_key=api_key)

    def result(
        self,
        asset: str,
        *,
        time: str,
        direction: str,
        date: str | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,
        mtg: int | None = None,
        api_key: str | None = None,
    ) -> TradeResult:
        """Check a past trade entry; *date* (``YYYY-MM-DD``) looks up an older day."""
        params = {
            "asset": asset,
            "date": date,
            "time": time,
            "direction": direction,
            "timeframe": timeframe,
            "timezone": timezone,
            "mtg": mtg,
        }
        response = self._client._call(self.name, "result", params, api_key=api_key)
        return TradeResult(response.json())

    def analyzer(self, asset: str, *, api_key: str | None = None, **options: Any) -> Analysis:
        """Multi-timeframe market read (v4).

        Takes the same options as :meth:`Client.analyzer`, except ``version``.
        """
        return self._client._get_analysis(
            self.name, "analyzer_v4", {"asset": asset, **options}, api_key=api_key
        )

    def market_trend(self, asset: str, *, api_key: str | None = None, **options: Any) -> Analysis:
        """Trend, support/resistance and safety read.

        Takes the same options as :meth:`Client.market_trend`.
        """
        return self._client._get_analysis(
            self.name, "market_trend", {"asset": asset, **options}, api_key=api_key
        )
