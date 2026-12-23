"""Models for signals, analyzers, market trend, future signals and image checks."""

from __future__ import annotations

from typing import Any

from .base import APIObject

__all__ = ["Analysis", "FutureSignal", "FutureSignals", "ImageCheck", "Timeframe"]

_SIDES = {"UP": "call", "DOWN": "put"}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


class Analysis(APIObject):
    """A market read from the signal, analyzer and market-trend APIs.

    The common answers are properties; everything else the API returned is
    still there as attributes, ``.get()`` or ``.to_dict()``.
    """

    __slots__ = ()

    @property
    def success(self) -> bool:
        """False when the API could not read the market (e.g. asset closed)."""
        return bool(self._data.get("success", False))

    @property
    def message(self) -> str:
        """Why there is no read; empty on success."""
        return str(self._data.get("message") or self._data.get("error") or "")

    @property
    def _prediction(self) -> dict[str, Any]:
        analysis = _dict(self._data.get("analysis"))
        found = analysis.get("next_candle_prediction")
        if not isinstance(found, dict):
            found = _dict(analysis.get("trend")).get("next_candle_prediction")
        return _dict(found)

    @property
    def _summary(self) -> dict[str, Any]:
        return _dict(self._data.get("executive_summary"))

    @property
    def asset(self) -> str:
        analysis = _dict(self._data.get("analysis"))
        for holder in (
            _dict(self._data.get("asset_info")),
            _dict(analysis.get("asset_info")),
            analysis,
            self._data,
        ):
            if isinstance(holder.get("asset"), str):
                return str(holder["asset"])
        return ""

    @property
    def direction(self) -> str:
        """``UP``, ``DOWN``, ``NEUTRAL``, ``UNKNOWN`` or empty."""
        value = self._prediction.get("direction")
        if value is None:
            value = self._summary.get("recommended_trade_direction")
        return str(value or "")

    @property
    def side(self) -> str | None:
        """``"call"``, ``"put"``, or ``None`` when there is no clear side."""
        return _SIDES.get(self.direction.upper())

    @property
    def confidence(self) -> float:
        """Confidence of the read, 0..100."""
        value = self._prediction.get("confidence")
        if value is None:
            value = self._summary.get("directional_conviction_score")
        return _float(value)

    @property
    def reason(self) -> str:
        """Short explanation of the read."""
        return str(self._prediction.get("reason") or self._summary.get("headline_note") or "")


class FutureSignal(APIObject):
    """One upcoming entry from ``/qx_future``."""

    __slots__ = ()

    @property
    def asset(self) -> str:
        return str(self._data.get("asset", "") or "")

    @property
    def entry_time(self) -> str:
        return str(self._data.get("entry_time", "") or "")

    @property
    def main_direction(self) -> str:
        """Direction as the API sent it; empty when the mode gives none."""
        return str(self._data.get("main_direction", "") or "")


class FutureSignals(APIObject):
    """The answer of ``/qx_future``."""

    __slots__ = ()

    @property
    def success(self) -> bool:
        return not self.error

    @property
    def error(self) -> str:
        """Why no signals were made; empty on success."""
        return str(self._data.get("error", "") or "")

    @property
    def signals(self) -> list[FutureSignal]:
        rows = self._data.get("signals")
        if not isinstance(rows, list):
            return []
        return [FutureSignal(row) for row in rows if isinstance(row, dict)]

    @classmethod
    def from_payload(cls, payload: Any) -> FutureSignals:
        """Accept the object envelope or the API's ``[{"error": ...}]`` list."""
        if isinstance(payload, list):
            payload = next((row for row in payload if isinstance(row, dict)), {})
        return cls(_dict(payload))


class ImageCheck(APIObject):
    """The answer of ``/qx_check``: the asset seen in a chart image."""

    __slots__ = ()

    @property
    def asset(self) -> str:
        """Symbol found in the image; empty when none was recognised."""
        return str(self._data.get("asset", "") or "")

    @property
    def signal(self) -> Analysis | None:
        """Signal for that asset, when the API attached one."""
        value = self._data.get("signal")
        return Analysis(value) if isinstance(value, dict) else None


class Timeframe(APIObject):
    """One timeframe the saved-candles API can build."""

    __slots__ = ()

    @property
    def label(self) -> str:
        return str(self._data.get("label", "") or "")

    @property
    def seconds(self) -> int:
        return int(_float(self._data.get("seconds")))
