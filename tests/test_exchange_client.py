"""Tests for ExchangeClient's automatic alternate-domain fallback."""
import types

import pytest

from bot import exchange_client
from bot.config import Config, LoggingConfig


def make_config():
    return Config(
        dry_run=True,
        scan_interval_seconds=10,
        exchanges=["bybit"],
        pairs=["BTC/USDT"],
        min_profit_threshold=0.005,
        max_trade_size_quote=100,
        max_balance_fraction_per_trade=1.0,
        max_slippage=0.002,
        logging=LoggingConfig(),
        api_keys={"bybit": {"apiKey": "", "secret": "", "password": ""}},
    )


def make_fake_exchange(fail_main, error_message):
    """Build a fake ccxt exchange class whose main host fails and whose
    alternate host (bytick) succeeds, tracking every instance created."""
    instances = []

    class _Fake:
        def __init__(self, params):
            self.params = params
            self.apiKey = params.get("apiKey", "")
            self.hostname = params.get("hostname", "bybit.com")
            self.has = {"watchTicker": True}
            # Shaped like ccxt's defaults: derivatives loaded alongside spot.
            self.options = {"fetchMarkets": {"types": ["spot", "swap", "future"]}}
            self.markets = {}
            self.closed = False
            self.loaded_markets = False
            self.swap_markets_called = False
            instances.append(self)

        async def fetch_swap_markets(self, params=None):
            self.swap_markets_called = True
            return [{"symbol": "BTC/USDT:USDT"}]

        async def load_markets(self):
            self.loaded_markets = True
            self.swap_result = await self.fetch_swap_markets()
            if "bytick" in self.hostname:
                self.markets = {"BTC/USDT": {}}
                return self.markets
            if fail_main:
                raise Exception(error_message)
            self.markets = {"BTC/USDT": {}}
            return self.markets

        def set_markets_from_exchange(self, source):
            self.markets = source.markets

        async def close(self, clean_instance_data=False):
            self.closed = True

    return _Fake, instances


async def test_falls_back_to_bytick_on_network_error(monkeypatch):
    fake_cls, instances = make_fake_exchange(
        fail_main=True, error_message="bybit Cannot connect to host api.bybit.com"
    )
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(bybit=fake_cls))
    client = exchange_client.ExchangeClient("bybit", make_config())

    markets = await client.load_markets()

    assert markets == {"BTC/USDT": {}}
    assert client._tried_alt is True
    assert client.exchange.hostname == "bytick.com"  # switched
    assert instances[0].closed is True  # old (main-domain) instance was closed


async def test_no_fallback_when_main_host_works(monkeypatch):
    fake_cls, instances = make_fake_exchange(fail_main=False, error_message="")
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(bybit=fake_cls))
    client = exchange_client.ExchangeClient("bybit", make_config())

    await client.load_markets()

    assert client._tried_alt is False
    assert client.exchange.hostname == "bybit.com"
    # One authenticated client, never rebuilt (+ the key-less twin that
    # loaded the markets and was then closed).
    trading_clients = [i for i in instances if not i.loaded_markets]
    assert trading_clients == [client.exchange]


async def test_auth_error_does_not_trigger_fallback(monkeypatch):
    # An auth problem isn't a reachability problem — don't switch domains.
    fake_cls, _ = make_fake_exchange(
        fail_main=True, error_message="bybit Invalid api-key or signature"
    )
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(bybit=fake_cls))
    client = exchange_client.ExchangeClient("bybit", make_config())

    with pytest.raises(Exception, match="Invalid api-key"):
        await client.load_markets()
    assert client._tried_alt is False


async def test_exchange_without_alternate_reraises(monkeypatch):
    fake_cls, _ = make_fake_exchange(
        fail_main=True, error_message="Cannot connect to host api.kraken.com"
    )
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(kraken=fake_cls))
    cfg = make_config()
    cfg.exchanges = ["kraken"]
    cfg.api_keys = {"kraken": {"apiKey": "", "secret": "", "password": ""}}
    client = exchange_client.ExchangeClient("kraken", cfg)

    with pytest.raises(Exception, match="Cannot connect"):
        await client.load_markets()
    assert client._alt_hostname is None


async def test_sets_browser_user_agent(monkeypatch):
    # KuCoin behind Cloudflare 403s non-browser User-Agents; the client must
    # present a real browser UA so a reachable network isn't misread as blocked.
    fake_cls, _ = make_fake_exchange(fail_main=False, error_message="")
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(kucoin=fake_cls))
    cfg = make_config()
    cfg.exchanges = ["kucoin"]
    cfg.api_keys = {"kucoin": {"apiKey": "", "secret": "", "password": ""}}
    client = exchange_client.ExchangeClient("kucoin", cfg)
    assert "Mozilla/5.0" in client._params["userAgent"]



def keyed_config(exchange_id):
    cfg = make_config()
    cfg.exchanges = [exchange_id]
    cfg.api_keys = {exchange_id: {"apiKey": "KEY", "secret": "SECRET", "password": "PASS"}}
    return cfg


async def test_markets_are_loaded_without_api_keys(monkeypatch):
    # With API keys, ccxt's load_markets also hits private endpoints (account
    # mode, margin...) that get 403 in many countries. Markets must be loaded by
    # a key-less twin, then handed to the authenticated client.
    fake_cls, instances = make_fake_exchange(fail_main=False, error_message="")
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(kucoin=fake_cls))
    client = exchange_client.ExchangeClient("kucoin", keyed_config("kucoin"))

    markets = await client.load_markets()

    loaders = [i for i in instances if i.loaded_markets]
    assert len(loaders) == 1 and loaders[0].apiKey == ""      # loaded WITHOUT keys
    assert "secret" not in loaders[0].params and "password" not in loaders[0].params
    assert loaders[0].closed is True                           # twin cleaned up
    assert client.exchange.apiKey == "KEY"                     # trading client keeps keys
    assert client.exchange.loaded_markets is False             # ...and never called the API
    assert markets == {"BTC/USDT": {}} and client.exchange.markets == markets


async def test_derivative_markets_are_skipped_when_loading(monkeypatch):
    fake_cls, instances = make_fake_exchange(fail_main=False, error_message="")
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(mexc=fake_cls))
    client = exchange_client.ExchangeClient("mexc", keyed_config("mexc"))

    await client.load_markets()

    twin = next(i for i in instances if i.loaded_markets)
    assert twin.swap_markets_called is False   # real loader never reached
    assert twin.swap_result == []


async def test_clients_are_restricted_to_spot(monkeypatch):
    fake_cls, _ = make_fake_exchange(fail_main=False, error_message="")
    monkeypatch.setattr(exchange_client, "ccxt", types.SimpleNamespace(kucoin=fake_cls))
    client = exchange_client.ExchangeClient("kucoin", keyed_config("kucoin"))
    assert client.exchange.options["fetchMarkets"]["types"] == ["spot"]
    assert client.exchange.options["defaultType"] == "spot"


@pytest.mark.parametrize("defaults, expected_types", [
    ({"fetchMarkets": {"types": ["spot", "swap", "future", "contract"], "x": 1}}, ["spot"]),
    ({"fetchMarkets": {"types": {"spot": True, "linear": True, "inverse": True}}},
     {"spot": True, "linear": False, "inverse": False}),
    ({"fetchMarkets": {"types": {"spot": True, "swap": {"linear": True, "inverse": False}}}},
     {"spot": True, "swap": {"linear": False, "inverse": False}}),
])
def test_spot_only_options_shapes(defaults, expected_types):
    out = exchange_client.spot_only_options(defaults)
    assert out["fetchMarkets"]["types"] == expected_types
    assert out["defaultType"] == "spot"


def test_spot_only_options_keeps_other_settings_and_handles_missing():
    out = exchange_client.spot_only_options({"fetchMarkets": {"types": ["spot", "swap"], "x": 1}})
    assert out["fetchMarkets"]["x"] == 1
    assert "fetchMarkets" not in exchange_client.spot_only_options({})        # kraken-like
    assert "fetchMarkets" not in exchange_client.spot_only_options({"fetchMarkets": "v3"})


def test_real_ccxt_kucoin_is_spot_only():
    # Against the real ccxt class (no network): the option ccxt reads to decide
    # whether to call api-futures.kucoin.com must now say spot only.
    import ccxt.pro as real_ccxt
    cfg = keyed_config("kucoin")
    client = exchange_client.ExchangeClient("kucoin", cfg)
    assert client.exchange.options["fetchMarkets"]["types"] == ["spot"]
    assert isinstance(client.exchange, real_ccxt.kucoin)


class _ModeExchange:
    """Minimal stand-in for ccxt kucoin's account-mode check."""

    def __init__(self, fail):
        self.fail = fail
        self.options = {}
        self.mode_checks = 0
        self.balance_calls = 0

    async def is_uta_enabled(self):
        self.mode_checks += 1
        if self.fail:
            raise Exception("kucoin GET https://api.kucoin.com/api/ua/v2/account/mode 403 Forbidden")
        self.options["uta"] = False
        return False

    async def fetch_balance(self):
        self.balance_calls += 1
        return {"USDT": {"free": 59.4}}


def _client_with(exchange):
    client = exchange_client.ExchangeClient.__new__(exchange_client.ExchangeClient)
    client.id = "kucoin"
    client._account_mode_checked = False
    client.exchange = exchange
    return client


async def test_refused_account_mode_check_falls_back_to_classic():
    # If KuCoin refuses the unified-account check (403), balances and orders
    # must still go through on the classic account instead of failing.
    ex = _ModeExchange(fail=True)
    client = _client_with(ex)
    balance = await client.fetch_balance()
    assert balance["USDT"]["free"] == 59.4
    assert ex.options["uta"] is False
    await client.fetch_balance()
    assert ex.mode_checks == 1          # checked once, not before every call


async def test_account_mode_check_untouched_when_it_works():
    ex = _ModeExchange(fail=False)
    client = _client_with(ex)
    await client.fetch_balance()
    assert ex.mode_checks == 1 and ex.balance_calls == 1
