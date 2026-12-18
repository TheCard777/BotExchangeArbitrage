"""Tests for the live API key check (bot/key_check.py) and its use at startup."""
import asyncio

import ccxt
import pytest

import main
from bot.diagnostics import AUTH, NETWORK
from bot.key_check import balance_summary, check_client_keys, check_keys


class _Exchange:
    def __init__(self, markets=True):
        self.markets = {"BTC/USDT": {}} if markets else {}


class _Client:
    def __init__(self, eid, balance=None, error=None):
        self.id = eid
        self.exchange = _Exchange()
        self._balance = balance
        self._error = error
        self.closed = False

    async def load_markets(self):
        return self.exchange.markets

    async def fetch_balance(self):
        if self._error:
            raise self._error
        return self._balance

    async def close(self):
        self.closed = True


def test_balance_summary_lists_biggest_holdings():
    text = balance_summary({"total": {"USDT": 59.4, "SHIB": 1000000, "BTC": 0, "X": None}})
    assert text == "solde : 1e+06 SHIB, 59.4 USDT"


def test_balance_summary_empty_account():
    assert "compte vide" in balance_summary({"total": {"USDT": 0}})


def test_check_ok_reports_balance():
    result = asyncio.run(check_client_keys(_Client("kraken", {"total": {"USDT": 10}})))
    assert result.ok and "10 USDT" in result.message


def test_check_refused_key_is_auth():
    error = ccxt.AuthenticationError('kucoin {"code":"400004","msg":"Invalid KC-API-PASSPHRASE"}')
    result = asyncio.run(check_client_keys(_Client("kucoin", error=error)))
    assert not result.ok and result.category == AUTH and result.keys_refused
    assert "reponse de l'exchange : Invalid KC-API-PASSPHRASE" in result.message


def test_exchange_reply_formats():
    from bot.key_check import exchange_reply

    assert exchange_reply(Exception('kraken {"error":["EAPI:Invalid key"]}')) == "EAPI:Invalid key"
    assert exchange_reply(Exception('bybit {"retCode":10003,"retMsg":"API key is invalid."}')) == "API key is invalid."
    assert exchange_reply(Exception("connection reset")) is None


def test_check_network_error_is_not_a_refusal():
    result = asyncio.run(check_client_keys(_Client("kraken", error=ccxt.NetworkError("connection reset"))))
    assert not result.ok and not result.keys_refused


def test_check_keys_missing_passphrase_is_refused_without_network():
    result = asyncio.run(check_keys("kucoin", "k", "s", ""))
    assert result.keys_refused and "passphrase" in result.message


class _Scanner:
    def __init__(self, clients):
        self.clients = clients


def test_startup_drops_exchange_with_refused_keys():
    refused = _Client("kucoin", error=ccxt.AuthenticationError("Invalid API key"))
    scanner = _Scanner({
        "kucoin": refused,
        "kraken": _Client("kraken", {"total": {"USDT": 5}}),
        "bybit": _Client("bybit", {"total": {"USDT": 5}}),
    })
    asyncio.run(main.verify_api_keys(scanner))
    assert list(scanner.clients) == ["kraken", "bybit"]
    assert refused.closed


def test_startup_stops_clearly_when_too_few_exchanges_accept_the_keys():
    scanner = _Scanner({
        "kucoin": _Client("kucoin", error=ccxt.AuthenticationError("Invalid API key")),
        "kraken": _Client("kraken", {"total": {"USDT": 5}}),
    })
    with pytest.raises(main.KeysRefused, match="kucoin"):
        asyncio.run(main.verify_api_keys(scanner))


def test_startup_keeps_exchange_on_network_hiccup():
    scanner = _Scanner({
        "kucoin": _Client("kucoin", error=ccxt.NetworkError("connection reset")),
        "kraken": _Client("kraken", {"total": {"USDT": 5}}),
    })
    asyncio.run(main.verify_api_keys(scanner))
    assert list(scanner.clients) == ["kucoin", "kraken"]


def test_keys_refused_is_reported_as_a_configuration_problem():
    assert issubclass(main.KeysRefused, ValueError)
