"""The synchronous :class:`Client` — typed access to every API of the service.

Quotex calls live on the client itself:

* ``assets()``      -> ``/qx_assets``      (asset data)
* ``candles()``     -> ``/qx_candles``     (current candles)
* ``history()``     -> ``/qx_history``     (candle history)
* ``saved()``       -> ``/qx_saved``       (saved candles)
* ``screenshot()``  -> ``/qx_ss_pro_v2``   (chart image, PNG bytes)
* ``result()``      -> ``/qx_result``      (trade result check)
* ``timeframes()``  -> ``/qx_timeframes``  (timeframes of the saved candles)
* ``signal()``      -> ``/qx_signal``      (next-candle direction)
* ``future()``      -> ``/qx_future``      (upcoming entries for a time window)
* ``check()``       -> ``/qx_check``       (find the asset in a chart image)
* ``analyzer()``    -> ``/qx_analyzer_v4`` (market read; also v3, v5 and v6)
* ``market_trend()`` -> ``/qx_market_trend`` (trend, support/resistance, safety)

``client.pocket`` (Pocket Option, ``/po_*``) and ``client.binolla`` (Binolla,
``/bi_*``) offer the calls those brokers have.

Key resolution order (first hit wins):

1. explicit per-call ``api_key``
2. ``keys[product]`` (product id such as ``"quotex-quotes"``)
3. ``keys["default"]``
4. constructor ``api_key``
5. environment ``ATA_API_KEY``
6. environment ``ATA_KEY_<PRODUCT_UPPER_SNAKE>`` (e.g. ``ATA_KEY_QUOTEX_QUOTES``)

If nothing resolves, calls raise :class:`AuthenticationError` with an
actionable message — never a bare ``KeyError``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping, Sequence
from typing import (
    Any,
    Union,
)

from . import config as _config
from . import update as _update
from ._version import __version__
from .brokers import Broker, products, route
from .cache import TTLCache
from .errors import ALLError, AuthenticationError, ConfigurationError, ValidationError
from .logging_ import logger
from .models import (
    Analysis,
    Asset,
    Candle,
    FutureSignals,
    ImageCheck,
    SavedCandles,
    Timeframe,
    TradeResult,
)
from .params import validate_for
from .transport import Response, Transport
from .utils import redact_url

__all__ = ["Client", "ApiKey"]

# Public alias: an API key is just a string (``ap_`` + 32 hex chars).
ApiKey = str

ImageLike = Union[bytes, str, "os.PathLike[str]"]


class Client:
    """Synchronous SDK client for the All Trading API.

    Example::

        from alltradingapi import Client

        with Client(api_key="ap_...") as ata:
            candles = ata.candles("EURUSD_otc")
            print(candles[-1].close)
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        keys: Mapping[str, str] | None = None,
        base_url: str = _config.BASE_URL,
        timeout: float | None = None,
        connect_timeout: float = _config.DEFAULT_CONNECT_TIMEOUT,
        max_retries: int = _config.DEFAULT_MAX_RETRIES,
        backoff_factor: float = _config.DEFAULT_BACKOFF_FACTOR,
        retry_statuses: Sequence[int] = _config.DEFAULT_RETRY_STATUSES,
        user_agent: str | None = None,
        auth_mode: str = _config.DEFAULT_AUTH_MODE,
        cache_ttl: float = _config.DEFAULT_CACHE_TTL,
        update_policy: Any | None = None,
        allow_outdated: bool = False,
        interactive: bool | None = None,
        verify: bool = True,
        logger: logging.Logger | None = None,  # noqa: A002 - spec parity
        transport: Transport | None = None,
        run_update_gate: bool = True,
    ) -> None:
        if auth_mode not in ("bearer", "query"):
            raise ConfigurationError(
                "auth_mode must be 'bearer' (recommended: keeps keys out of "
                "URLs and logs) or 'query'."
            )
        self._keys: dict[str, str] = {}
        if keys:
            for product, key in keys.items():
                if not key:
                    continue
                self._keys[str(product)] = str(key)
        if api_key:
            self._keys["__constructor__"] = api_key
        self._auth_mode = auth_mode
        # None -> 30 s, and longer for the calls that are known to take longer
        self._timeout = None if timeout is None else float(timeout)
        self._cache_ttl = float(cache_ttl)
        self._cache = TTLCache(ttl=self._cache_ttl)
        self._update_policy = update_policy
        self._allow_outdated = allow_outdated
        self._interactive = interactive
        self._logger = logger or logging.getLogger("alltradingapi")
        self._update_hooks: list[Callable[[Any], None]] = []
        self._closed = False
        self.pocket = Broker(self, "pocket")
        self.binolla = Broker(self, "binolla")

        self._transport = transport or Transport(
            base_url=base_url,
            connect_timeout=connect_timeout,
            max_retries=max_retries,
            backoff_factor=backoff_factor,
            retry_statuses=retry_statuses,
            verify=verify,
            user_agent=user_agent,
        )

        if run_update_gate:
            self._run_update_gate()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    @classmethod
    def from_env(cls, **kwargs: Any) -> Client:
        """Build a client from environment configuration (ATA_* variables)."""
        kwargs.setdefault("api_key", os.environ.get(_config.ENV_API_KEY) or None)
        return cls(**kwargs)

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        """Release pooled connections. Safe to call multiple times."""
        if not self._closed:
            self._transport.close()
            self._closed = True

    # ------------------------------------------------------------------
    # Update gate & info
    # ------------------------------------------------------------------
    def _run_update_gate(self) -> None:
        try:
            info = _update.ensure_usable(
                self.version,
                policy=self._update_policy,
                allow_outdated=self._allow_outdated,
                interactive=self._interactive,
                installer=None,
            )
        except ALLError:
            raise
        except Exception as exc:  # fail-open: the gate must never crash the SDK
            logger.debug("update gate skipped: %s", exc)
            return
        if info is not None and info.is_outdated:
            for hook in self._update_hooks:
                try:
                    hook(info)
                except Exception:  # pragma: no cover - user callback errors
                    logger.debug("update hook raised", exc_info=True)

    def on_update_available(self, callback: Callable[[Any], None]) -> None:
        """Register a callback receiving :class:`~alltradingapi.update.UpdateInfo`."""
        self._update_hooks.append(callback)

    def check_updates(self, force: bool = False) -> Any:
        """Return :class:`~alltradingapi.update.UpdateInfo`; never raises for network issues."""
        try:
            return _update.check_for_update(force=force, installed=self.version)
        except ALLError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("update check failed: %s", exc)
            return _update.UpdateInfo(
                installed=self.version,
                latest=None,
                is_outdated=False,
                checked_at=0.0,
                source="error",
                known=False,
            )

    @property
    def version(self) -> str:
        """Installed SDK version string."""
        return __version__

    # ------------------------------------------------------------------
    # Key resolution
    # ------------------------------------------------------------------
    def _resolve_key(self, broker: str, call: str, api_key: str | None) -> str:
        if api_key:
            return api_key
        wanted = products(broker, call)
        for product in (*wanted, "default", "__constructor__"):
            if product in self._keys:
                return self._keys[product]
        env_names = [_config.ENV_KEY_PREFIX + p.upper().replace("-", "_") for p in wanted]
        for name in (_config.ENV_API_KEY, *env_names):
            value = os.environ.get(name)
            if value:
                return value
        raise AuthenticationError(
            f"No API key available for '{call}'. Pass api_key=..., build the client "
            f"with keys={{'{wanted[0]}': 'ap_...'}}, or set the environment variable "
            f"ATA_API_KEY (or {env_names[0]}). Each product needs its own key "
            "from https://alltradingapi.com."
        )

    def _call(
        self,
        broker: str,
        call: str,
        params: dict[str, Any],
        *,
        api_key: str | None = None,
        timeout: float | None = None,
        slow: float | None = None,
        body: bytes | None = None,
    ) -> Response:
        """Validate *params* and send one request.

        *timeout* always applies; *slow* only when the client has no timeout
        of its own.
        """
        query = validate_for(broker, call, params)
        key = self._resolve_key(broker, call, api_key)
        headers: dict[str, str] = {}
        if self._auth_mode == "bearer":
            headers["Authorization"] = "Bearer " + key
        else:
            query.append(("key", key))
        if timeout is None:
            timeout = self._timeout if self._timeout is not None else slow
        return self._transport.request(
            "GET" if body is None else "POST",
            route(broker, call),
            params=query,
            body=body,
            headers=headers,
            timeout=timeout,
        )

    def _get_assets(
        self,
        broker: str,
        params: dict[str, Any],
        *,
        only_open: bool,
        refresh: bool,
        api_key: str | None,
    ) -> list[Asset]:
        cache_key = (broker, "assets", tuple(sorted(params.items())), self._auth_mode)
        rows = None if refresh else self._cache.get(cache_key)
        if rows is None:
            rows = self._call(broker, "assets", params, api_key=api_key).json()
            self._cache.put(cache_key, rows)
        assets = Asset.from_rows(rows if isinstance(rows, list) else [])
        return [a for a in assets if a.is_open] if only_open else assets

    def _get_candles(
        self,
        broker: str,
        call: str,
        params: dict[str, Any],
        *,
        api_key: str | None,
        timeout: float | None = None,
    ) -> list[Candle]:
        rows = self._call(broker, call, params, api_key=api_key, timeout=timeout).json()
        return Candle.from_rows(rows if isinstance(rows, list) else [])

    def _get_timeframes(self, broker: str, *, api_key: str | None) -> list[Timeframe]:
        payload = self._call(broker, "timeframes", {}, api_key=api_key).json()
        rows = payload.get("timeframes") if isinstance(payload, dict) else None
        return [Timeframe(r) for r in rows or [] if isinstance(r, dict)]

    def _get_image(self, broker: str, params: dict[str, Any], *, api_key: str | None) -> bytes:
        response = self._call(broker, "screenshot", params, api_key=api_key)
        if not response.content_type.startswith("image/"):
            raise ALLError(
                f"Expected an image from {route(broker, 'screenshot')} but got Content-Type "
                f"'{response.content_type}' (status {response.status}). The server may have returned an error; "
                "check the asset/time parameter values.",
                status=response.status,
                url=redact_url(response.url),
            )
        return response.content

    def _get_analysis(
        self, broker: str, call: str, params: dict[str, Any], *, api_key: str | None
    ) -> Analysis:
        response = self._call(broker, call, params, api_key=api_key, slow=_config.ANALYSIS_TIMEOUT)
        payload = response.json()
        return Analysis(payload if isinstance(payload, dict) else {})

    def clear_cache(self) -> None:
        """Drop all client-side cached responses."""
        self._cache.clear()

    # ------------------------------------------------------------------
    # Asset data
    # ------------------------------------------------------------------
    def assets(
        self,
        *,
        only_open: bool = False,
        refresh: bool = False,
        account: int | None = None,
        api_key: str | None = None,
    ) -> list[Asset]:
        """List every tradable asset with open/closed state and payouts.

        Args:
            only_open: Return only assets currently open for trading.
            refresh: Bypass the client-side TTL cache.
            account: Optional account selector (server-defined values).
        """
        return self._get_assets(
            "quotex",
            {"account": account},
            only_open=only_open,
            refresh=refresh,
            api_key=api_key,
        )

    # ------------------------------------------------------------------
    # Candles
    # ------------------------------------------------------------------
    def candles(
        self,
        asset: str,
        *,
        hours: int | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,  # noqa: A002 - server parameter name
        offset: int | None = None,
        timestamp: int | None = None,
        period: int | None = None,
        account: int | None = None,
        timeout: int | None = None,
        verbose_logging: bool | None = None,
        api_key: str | None = None,
    ) -> list[Candle]:
        """Fetch recent candles for *asset* (default ~2h of 1m bars).

        Args:
            asset: Symbol such as ``EURUSD_otc``.
            hours: 1..24 hours of history (server default 2).
            timeframe: One of 5s..4h (server default 1m).
            timezone: e.g. ``-3``, ``UTC``, ``Asia/Dhaka``.
        """
        return self._candles(
            "candles",
            asset,
            hours=hours,
            timeframe=timeframe,
            timezone=timezone,
            offset=offset,
            timestamp=timestamp,
            period=period,
            account=account,
            timeout=timeout,
            verbose_logging=verbose_logging,
            api_key=api_key,
        )

    def history(
        self,
        asset: str,
        *,
        hours: int | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,  # noqa: A002
        offset: int | None = None,
        timestamp: int | None = None,
        period: int | None = None,
        account: int | None = None,
        timeout: int | None = None,
        verbose_logging: bool | None = None,
        api_key: str | None = None,
    ) -> list[Candle]:
        """Fetch candle history for *asset* (same parameters as candles)."""
        return self._candles(
            "history",
            asset,
            hours=hours,
            timeframe=timeframe,
            timezone=timezone,
            offset=offset,
            timestamp=timestamp,
            period=period,
            account=account,
            timeout=timeout,
            verbose_logging=verbose_logging,
            api_key=api_key,
        )

    def _candles(self, call: str, asset: str, **kw: Any) -> list[Candle]:
        api_key = kw.pop("api_key", None)
        return self._get_candles(
            "quotex",
            call,
            {"asset": asset, **kw},
            api_key=api_key,
            timeout=_effective_timeout(kw.get("timeout")),
        )

    def saved(
        self,
        asset: str,
        *,
        timeframe: str | None = None,
        count: int | None = None,
        timezone: str | None = None,  # noqa: A002
        raw: bool | None = None,
        nocache: bool = False,
        api_key: str | None = None,
    ) -> SavedCandles:
        """Fetch server-side saved candles (scanned from the 5s archive)."""
        params = {
            "asset": asset,
            "timeframe": timeframe,
            "timezone": timezone,
            "count": count,
            "raw": raw,
            "nocache": nocache,
        }
        response = self._call("quotex", "saved", params, api_key=api_key)
        return SavedCandles.from_payload(response.json())

    def timeframes(self, *, api_key: str | None = None) -> list[Timeframe]:
        """List the timeframes the saved-candles API can build."""
        return self._get_timeframes("quotex", api_key=api_key)

    def screenshot(
        self,
        asset: str,
        *,
        timeframe: str | None = None,
        timezone: str | None = None,  # noqa: A002
        time: str | None = None,  # noqa: A002
        result: str | None = None,
        names: str | None = None,
        theme: str | None = None,
        ema: bool | None = None,
        ema_period: int | None = None,
        channel: bool | str | None = None,
        snr: str | None = None,
        patterns: bool | str | None = None,
        pattern: str | None = None,
        ptarget: bool | None = None,
        zigzag: bool | None = None,
        zz_depth: int | None = None,
        zz_deviation: float | None = None,
        zz_backstep: int | None = None,
        zzf: float | None = None,
        api_key: str | None = None,
    ) -> bytes:
        """Download a chart screenshot (PNG bytes) for *asset*.

        Returns raw PNG bytes; save with ``open(path, "wb")``.

        Args:
            time: Candle (``HH:MM``) that carries the *result* badge.
            result: Badge text such as ``win``, ``win1``, ``refund`` or ``lose``.
            theme: Chart theme, ``"1"`` to ``"6"``.
            ema: ``False`` hides the EMA line; *ema_period* is 2..200.
            channel: ``False`` hides the trend channel, ``"mid"`` keeps its centre line.
            snr: ``"all"`` draws every support/resistance level, ``"old"`` the older ones.
            patterns: ``True`` draws the best chart pattern, ``"all"`` every one.
            pattern: Only this pattern, e.g. ``DOUBLE_TOP``.
            ptarget: ``False`` hides the pattern's target line.
            zigzag: ``True`` draws the zigzag; tune it with the ``zz*`` options.
        """
        params = {
            "asset": asset,
            "timeframe": timeframe,
            "timezone": timezone,
            "time": time,
            "result": result,
            "names": names,
            "theme": theme,
            "ema": ema,
            "ema_period": ema_period,
            "channel": channel,
            "snr": snr,
            "patterns": patterns,
            "pattern": pattern,
            "ptarget": ptarget,
            "zigzag": zigzag,
            "zz_depth": zz_depth,
            "zz_deviation": zz_deviation,
            "zz_backstep": zz_backstep,
            "zzf": zzf,
        }
        return self._get_image("quotex", params, api_key=api_key)

    def result(
        self,
        asset: str,
        *,
        time: str,  # noqa: A002 - server parameter name
        direction: str,
        date: str | None = None,
        timeframe: str | None = None,
        timezone: str | None = None,  # noqa: A002
        mtg: int | None = None,
        api_key: str | None = None,
    ) -> TradeResult:
        """Check a past trade entry (call/put at HH:MM) and its outcome(s).

        *date* (``YYYY-MM-DD``) looks up an older day in the saved candles.
        """
        params = {
            "asset": asset,
            "date": date,
            "time": time,
            "direction": direction,
            "timeframe": timeframe,
            "timezone": timezone,
            "mtg": mtg,
        }
        response = self._call("quotex", "result", params, api_key=api_key)
        return TradeResult(response.json())

    # ------------------------------------------------------------------
    # Signals and analysis
    # ------------------------------------------------------------------
    def signal(
        self,
        asset: str,
        *,
        timeframe: str | None = None,
        timezone: str | None = None,
        api_key: str | None = None,
    ) -> Analysis:
        """Next-candle direction for *asset*."""
        params = {"asset": asset, "timeframe": timeframe, "timezone": timezone}
        return self._get_analysis("quotex", "signal", params, api_key=api_key)

    def analyzer(
        self,
        asset: str,
        *,
        version: str = "v4",
        timeframe: str | None = None,
        timezone: str | None = None,
        timeframes: str | None = None,
        market_type: str | None = None,
        hours: int | None = None,
        count: int | None = None,
        backtest: bool | None = None,
        backtest_bars: int | None = None,
        all_strategies: bool | None = None,
        check_open: bool | None = None,
        api_key: str | None = None,
    ) -> Analysis:
        """Market read for *asset*: direction, confidence and the full analysis.

        Args:
            version: ``v3``, ``v4`` (default), ``v5`` or ``v6``. Each has its
                own key. v3 takes only *timeframe* and *timezone*; v6 covers
                a limited set of assets and names them in its error.
            timeframes: Timeframes to combine, e.g. ``"1m,5m,15m"``.
            market_type: ``auto``, ``otc`` or ``real``.
            hours: 1..24 hours of candles; *count* is 50..2000 candles.
            backtest: ``False`` skips the backtest (*backtest_bars* 20..500).
            check_open: ``False`` analyses the asset even while it is closed.
        """
        if version not in ("v3", "v4", "v5", "v6"):
            raise ValidationError(f"Invalid version {version!r}. Valid values: v3, v4, v5, v6.")
        params = {
            "asset": asset,
            "timeframe": timeframe,
            "timezone": timezone,
            "timeframes": timeframes,
            "market_type": market_type,
            "hours": hours,
            "count": count,
            "backtest": backtest,
            "backtest_bars": backtest_bars,
            "all_strategies": all_strategies,
            "check_open": check_open,
        }
        return self._get_analysis("quotex", "analyzer_" + version, params, api_key=api_key)

    def market_trend(
        self,
        asset: str,
        *,
        timeframe: str | None = None,
        timezone: str | None = None,
        timeframes: str | None = None,
        market_type: str | None = None,
        hours: int | None = None,
        count: int | None = None,
        backtest: bool | None = None,
        backtest_bars: int | None = None,
        all_strategies: bool | None = None,
        check_open: bool | None = None,
        api_key: str | None = None,
    ) -> Analysis:
        """Trend, support/resistance zones, movement and a safety read.

        Same options as :meth:`analyzer`; *count* is 60..1500 candles.
        """
        params = {
            "asset": asset,
            "timeframe": timeframe,
            "timezone": timezone,
            "timeframes": timeframes,
            "market_type": market_type,
            "hours": hours,
            "count": count,
            "backtest": backtest,
            "backtest_bars": backtest_bars,
            "all_strategies": all_strategies,
            "check_open": check_open,
        }
        return self._get_analysis("quotex", "market_trend", params, api_key=api_key)

    def future(
        self,
        start_time: str,
        end_time: str,
        *,
        assets: str | Sequence[str] | None = None,
        timezone: str | None = None,
        timeframe: str | None = None,
        days: int | None = None,
        mode: str | None = None,
        min_percentage: float | None = None,
        filter: int | None = None,  # noqa: A002 - server parameter name
        separate: int | None = None,
        data_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        adb_percentage: float | None = None,
        advancebacktest: bool | None = None,
        removeduplicate: bool | None = None,
        api_key: str | None = None,
    ) -> FutureSignals:
        """Upcoming entries between *start_time* and *end_time* (24-hour ``HH:MM``).

        Args:
            assets: One symbol, a list, or a comma-separated string (up to 20).
            days: Days of history to learn from (default 3).
            mode: ``blackout`` (default), ``flow`` or ``normal``.
            min_percentage: Lowest hit rate to accept (default 50).
            data_type: Use only ``today``, ``preday`` or ``preday2``.
            advancebacktest: Backtest over *start_date*..*end_date*
                (``normal`` mode only).
            removeduplicate: Needs *adb_percentage*.
        """
        params = {
            "start_time": start_time,
            "end_time": end_time,
            "asset": assets if assets is None or isinstance(assets, str) else ",".join(assets),
            "timezone": timezone,
            "timeframe": timeframe,
            "days": days,
            "mode": mode,
            "min_percentage": min_percentage,
            "filter": filter,
            "separate": separate,
            "data_type": data_type,
            "start_date": start_date,
            "end_date": end_date,
            "adb_percentage": adb_percentage,
            "advancebacktest": advancebacktest,
            "removeduplicate": removeduplicate,
        }
        response = self._call(
            "quotex", "future", params, api_key=api_key, slow=_config.ANALYSIS_TIMEOUT
        )
        return FutureSignals.from_payload(response.json())

    def check(self, image: ImageLike, *, api_key: str | None = None) -> ImageCheck:
        """Find the asset shown in a chart image.

        *image* is the image as bytes, or the path of an image file (20 MiB at
        most). This can take a minute or more.
        """
        if isinstance(image, (bytes, bytearray)):
            data = bytes(image)
        else:
            with open(image, "rb") as fh:
                data = fh.read(_config.MAX_IMAGE_BYTES + 1)
        if not data:
            raise ValidationError("The image is empty.")
        if len(data) > _config.MAX_IMAGE_BYTES:
            raise ValidationError("The image is larger than 20 MiB.")
        response = self._call(
            "quotex", "check", {}, api_key=api_key, slow=_config.CHECK_TIMEOUT, body=data
        )
        payload = response.json()
        return ImageCheck(payload if isinstance(payload, dict) else {})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _effective_timeout(param_timeout: int | None) -> float | None:
    """The server-side 'timeout' param hints at feed latency; pad for transport."""
    if param_timeout is None:
        return None
    return float(param_timeout) + 5.0


__all__ += ["ImageLike"]
