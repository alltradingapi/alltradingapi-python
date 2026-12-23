"""New APIs and the Pocket Option / Binolla access objects."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from alltradingapi import AsyncClient, MaintenanceError, ServerError
from alltradingapi import config as _config
from alltradingapi.brokers import BROKERS, products, route
from alltradingapi.client import Client
from alltradingapi.errors import AuthenticationError, ValidationError
from alltradingapi.models import Analysis, FutureSignals
from alltradingapi.params import ENDPOINT_PARAMS, allowed_params, validate_for, validate_params
from alltradingapi.transport import Transport

from .conftest import FakeTransport, load_fixture
from .fake_server import FakeServer

SIGNAL = {
    "success": True,
    "analysis": {
        "asset": "EURUSD_otc",
        "trend": {
            "trend": "up",
            "next_candle_prediction": {"direction": "UP", "confidence": 71.5, "reason": "momentum"},
        },
    },
}
ANALYZER = {
    "success": True,
    "analysis": {
        "asset_info": {"asset": "EURUSD_otc"},
        "next_candle_prediction": {"direction": "DOWN", "confidence": 64, "reason": "rejection"},
    },
}
TREND = {
    "success": True,
    "asset_info": {"asset": "EURUSD_otc"},
    "executive_summary": {
        "recommended_trade_direction": "NEUTRAL",
        "directional_conviction_score": 40.2,
        "headline_note": "range",
    },
}
FRAMES = {"base_period": 5, "timeframes": [{"label": "5s", "seconds": 5}]}
FUTURE = {"signals": [{"asset": "EURUSD_otc", "entry_time": "06:01", "main_direction": ""}]}


@pytest.fixture()
def full(fake_transport: FakeTransport) -> FakeTransport:
    for prefix in BROKERS.values():
        fake_transport.json_route(f"/{prefix}_assets", 200, load_fixture("assets.json"))
        fake_transport.json_route(f"/{prefix}_candles", 200, load_fixture("candles.json"))
        fake_transport.json_route(f"/{prefix}_history", 200, load_fixture("candles.json"))
        fake_transport.json_route(f"/{prefix}_saved", 200, load_fixture("saved.json"))
        fake_transport.json_route(f"/{prefix}_result", 200, load_fixture("result.json"))
        fake_transport.json_route(f"/{prefix}_timeframes", 200, FRAMES)
        fake_transport.json_route(f"/{prefix}_analyzer_v4", 200, ANALYZER)
        fake_transport.json_route(f"/{prefix}_market_trend", 200, TREND)
        fake_transport.routes[f"GET /{prefix}_ss_pro_v2"] = (
            200,
            b"\x89PNG",
            {"content-type": "image/png"},
        )
    for name in ("analyzer", "analyzer_v5", "analyzer_v6"):
        fake_transport.json_route(f"/qx_{name}", 200, ANALYZER)
    fake_transport.json_route("/qx_signal", 200, SIGNAL)
    fake_transport.json_route("/qx_future", 200, FUTURE)
    fake_transport.json_route(
        "/qx_check", 200, {"asset": "EURUSD_otc", "signal": SIGNAL}, method="POST"
    )
    return fake_transport


# ---------------------------------------------------------------------------
# Routes, products and keys
# ---------------------------------------------------------------------------
def test_every_product_is_listed() -> None:
    seen = set()
    for broker in BROKERS:
        for call in ENDPOINT_PARAMS:
            try:
                seen.add(products(broker, call)[0])
            except KeyError:
                assert broker != "quotex"
    assert seen == set(_config.PRODUCTS)


def test_quotex_only_calls_are_not_offered_elsewhere(client: Client) -> None:
    for name in ("signal", "future", "check"):
        assert hasattr(client, name)
        assert not hasattr(client.pocket, name)
        with pytest.raises(ValidationError):
            validate_for("pocket", name, {})
    with pytest.raises(KeyError):
        route("binolla", "analyzer_v6")


def test_each_broker_uses_its_own_key(full: FakeTransport, no_key_env: None) -> None:
    client = Client(
        keys={"pocket-quotes": "ap_po", "binolla-saved": "ap_bi"},
        transport=full,
        run_update_gate=False,
    )
    client.pocket.candles("EURUSD_otc")
    assert full.assert_authorized("/po_candles") == "Bearer ap_po"
    client.binolla.timeframes()  # included with the saved-candles key
    assert full.assert_authorized("/bi_timeframes") == "Bearer ap_bi"
    with pytest.raises(AuthenticationError, match="ATA_KEY_BINOLLA_QUOTES"):
        client.binolla.candles("EURUSD_otc")


def test_broker_key_from_environment(
    full: FakeTransport, no_key_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ATA_KEY_POCKET_ANALYZER_V4", "ap_env")
    client = Client(transport=full, run_update_gate=False)
    client.pocket.analyzer("EURUSD_otc")
    assert full.assert_authorized("/po_analyzer_v4") == "Bearer ap_env"


# ---------------------------------------------------------------------------
# Broker calls
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("name", "prefix"), [("pocket", "po"), ("binolla", "bi")])
def test_broker_surface(client: Client, full: FakeTransport, name: str, prefix: str) -> None:
    broker = getattr(client, name)
    assert broker.assets()[0].symbol
    assert broker.candles("EURUSD_otc", hours=2, timeframe="5m")
    assert broker.history("EURUSD_otc")
    assert len(broker.saved("EURUSD_otc", count=3))
    assert broker.timeframes()[0].seconds == 5
    assert broker.screenshot("EURUSD_otc", theme="3", ema=False).startswith(b"\x89PNG")
    assert broker.result("EURUSD_otc", time="20:00", direction="call", date="2026-12-01").success
    assert broker.analyzer("EURUSD_otc", check_open=False).side == "put"
    assert broker.market_trend("EURUSD_otc").side is None
    assert len(full.calls) == 9
    assert all(c["path"].startswith(f"/{prefix}_") for c in full.calls)
    assert full.calls_for(f"/{prefix}_result")[0]["params"]["date"] == "2026-12-01"


def test_asset_cache_is_kept_per_broker(client: Client, full: FakeTransport) -> None:
    client.assets()
    client.pocket.assets()
    client.pocket.assets(only_open=True)
    assert len(full.calls_for("/qx_assets")) == 1
    assert len(full.calls_for("/po_assets")) == 1
    client.pocket.assets(refresh=True)
    assert len(full.calls_for("/po_assets")) == 2


def test_symbol_rules_differ_per_broker() -> None:
    assert validate_for("pocket", "candles", {"asset": "#AAPL"}) == [("asset", "#AAPL")]
    assert validate_for("binolla", "saved", {"asset": "0700.HK_otc"}) == [("asset", "0700.HK_otc")]
    for broker, asset in (("quotex", "#AAPL"), ("binolla", "#AAPL"), ("pocket", "0700.HK_otc")):
        with pytest.raises(ValidationError):
            validate_for(broker, "candles", {"asset": asset})


def test_stock_symbol_is_url_encoded() -> None:
    url = Transport("http://127.0.0.1:1")._build_url("/po_candles", [("asset", "#AAPL")])
    assert url == "/po_candles?asset=%23AAPL"


def test_other_brokers_take_fewer_candle_params() -> None:
    assert set(allowed_params("candles", "pocket")) == {"asset", "hours", "timeframe", "timezone"}
    assert allowed_params("assets", "binolla") == ()
    with pytest.raises(ValidationError):
        validate_for("pocket", "candles", {"asset": "EURUSD_otc", "offset": 60})


# ---------------------------------------------------------------------------
# New Quotex calls
# ---------------------------------------------------------------------------
def test_signal(client: Client, full: FakeTransport) -> None:
    signal = client.signal("EURUSD_otc", timeframe="1m")
    assert (signal.asset, signal.direction, signal.side) == ("EURUSD_otc", "UP", "call")
    assert signal.confidence == 71.5
    assert signal.reason == "momentum"
    assert signal.analysis.trend.trend == "up"  # the rest stays reachable


def test_analyzer_versions(client: Client, full: FakeTransport) -> None:
    for version, path in (
        ("v3", "/qx_analyzer"),
        ("v4", "/qx_analyzer_v4"),
        ("v5", "/qx_analyzer_v5"),
        ("v6", "/qx_analyzer_v6"),
    ):
        assert client.analyzer("EURUSD_otc", version=version).side == "put"
        assert full.calls_for(path)
    with pytest.raises(ValidationError):
        client.analyzer("EURUSD_otc", version="v9")
    with pytest.raises(ValidationError):  # v3 has only the basic parameters
        client.analyzer("EURUSD_otc", version="v3", hours=2)


def test_switches_send_false(client: Client, full: FakeTransport) -> None:
    client.market_trend("EURUSD_otc", backtest=False, check_open=True, timeframes="1m, 5m")
    sent = full.calls_for("/qx_market_trend")[0]["params"]
    assert sent == {
        "asset": "EURUSD_otc",
        "timeframes": "1m,5m",
        "backtest": "false",
        "check_open": "true",
    }


def test_closed_asset_is_not_an_exception() -> None:
    closed = Analysis({"success": False, "message": "Asset is currently closed"})
    assert not closed.success
    assert closed.message == "Asset is currently closed"
    assert (closed.direction, closed.side, closed.confidence) == ("", None, 0.0)


def test_future(client: Client, full: FakeTransport) -> None:
    found = client.future(
        "06:00", "08:00", assets=["EURUSD_otc", "USDBDT_otc"], days=3, removeduplicate=False
    )
    assert found.success
    assert found.signals[0].entry_time == "06:01"
    sent = full.calls_for("/qx_future")[0]["params"]
    assert sent["asset"] == "EURUSD_otc,USDBDT_otc"
    assert sent["removeduplicate"] == "off"
    with pytest.raises(ValidationError):
        client.future("06:00", "08:00", assets=["EURUSD_otc"] * 21)
    with pytest.raises(ValidationError):
        client.future("06:00", "08:00", mode="fast")


def test_future_error_list() -> None:
    failed = FutureSignals.from_payload([{"error": "Start time cannot be after end time"}])
    assert not failed.success
    assert failed.error.startswith("Start time")
    assert failed.signals == []


def test_check_sends_the_image(client: Client, full: FakeTransport, tmp_path: Any) -> None:
    found = client.check(b"\x89PNG-data")
    assert found.asset == "EURUSD_otc"
    assert found.signal is not None and found.signal.side == "call"
    call = full.calls_for("/qx_check")[0]
    assert (call["method"], call["body"], call["timeout"]) == (
        "POST",
        b"\x89PNG-data",
        _config.CHECK_TIMEOUT,
    )
    path = tmp_path / "chart.png"
    path.write_bytes(b"from-disk")
    client.check(path)
    assert full.calls_for("/qx_check")[1]["body"] == b"from-disk"
    with pytest.raises(ValidationError):
        client.check(b"")
    with pytest.raises(ValidationError):
        client.check(b"0" * (_config.MAX_IMAGE_BYTES + 1))


def test_screenshot_options() -> None:
    sent = dict(
        validate_params(
            "screenshot",
            asset="EURUSD_otc",
            channel="mid",
            patterns="all",
            zigzag=True,
            zzf=0.05,
            zz_deviation=3,
        )
    )
    assert sent["channel"] == "mid"
    assert sent["patterns"] == "all"
    assert (sent["zigzag"], sent["zzf"], sent["zz_deviation"]) == ("true", "0.05", "3")
    for bad in ({"channel": "low"}, {"snr": "new"}, {"zzf": 0.5}, {"theme": "a b"}, {"ema": "no"}):
        with pytest.raises(ValidationError):
            validate_params("screenshot", asset="EURUSD_otc", **bad)


# ---------------------------------------------------------------------------
# Timeouts and maintenance
# ---------------------------------------------------------------------------
def test_client_timeout_is_used(full: FakeTransport) -> None:
    client = Client(api_key="ap_x", timeout=7, transport=full, run_update_gate=False)
    client.candles("EURUSD_otc")
    client.analyzer("EURUSD_otc")
    client.candles("EURUSD_otc", timeout=20)
    assert [c["timeout"] for c in full.calls] == [7.0, 7.0, 25.0]


def test_slow_calls_get_more_time_by_default(client: Client, full: FakeTransport) -> None:
    client.candles("EURUSD_otc")
    client.signal("EURUSD_otc")
    assert [c["timeout"] for c in full.calls] == [None, _config.ANALYSIS_TIMEOUT]


def test_maintenance_is_raised_without_retrying() -> None:
    with FakeServer() as srv:
        transport = Transport(srv.base_url, connect_timeout=5, max_retries=3)
        with pytest.raises(MaintenanceError) as excinfo:
            transport.request("GET", "/qx_maintenance")
    assert isinstance(excinfo.value, ServerError)
    assert excinfo.value.retry_after == 600.0
    assert excinfo.value.code == "maintenance"


def test_new_routes_send_a_browser_user_agent() -> None:
    import tests.fake_server as fake_server_module

    with FakeServer() as srv:
        client = Client(api_key="ap_x", base_url=srv.base_url, run_update_gate=False)
        for call in (
            lambda: client.pocket.candles("#AAPL"),
            lambda: client.check(b"png"),
        ):
            fake_server_module._Handler.last_user_agent = None
            call()
            agent = fake_server_module._Handler.last_user_agent
            assert agent is not None and agent.startswith("Mozilla/5.0")
        client.close()


# ---------------------------------------------------------------------------
# Async
# ---------------------------------------------------------------------------
def test_async_brokers_and_new_calls(full: FakeTransport) -> None:
    async def go() -> None:
        async with AsyncClient(api_key="ap_x", transport=full, run_update_gate=False) as ata:
            assert (await ata.signal("EURUSD_otc")).side == "call"
            assert (await ata.analyzer("EURUSD_otc", version="v5")).side == "put"
            assert (await ata.future("06:00", "07:00")).signals
            assert (await ata.check(b"png")).asset == "EURUSD_otc"
            assert (await ata.pocket.timeframes())[0].label == "5s"
            assert (await ata.binolla.market_trend("EURUSD_otc")).direction == "NEUTRAL"
            found = await ata.pocket.scan(["#AAPL", "bad symbol"], hours=1)
            assert found["#AAPL"]
            assert isinstance(found["bad symbol"], ValidationError)

    asyncio.run(go())
    assert (
        json.dumps(full.calls_for("/po_candles")[0]["params"]) == '{"asset": "#AAPL", "hours": "1"}'
    )
