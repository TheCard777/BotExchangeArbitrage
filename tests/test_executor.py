"""Tests for the trade executor's safety checks (bot/executor.py)."""
import pytest

from bot.config import Config, LoggingConfig
from bot.executor import TradeAborted, TradeExecutor
from bot.scanner import Opportunity
from tests.conftest import FakeClient


def make_config(
    dry_run=False,
    max_trade_size_quote=100.0,
    max_balance_fraction_per_trade=1.0,
    max_slippage=0.002,
):
    return Config(
        dry_run=dry_run,
        scan_interval_seconds=10,
        exchanges=["a", "b"],
        pairs=["BTC/USDT"],
        min_profit_threshold=0.005,
        max_trade_size_quote=max_trade_size_quote,
        max_balance_fraction_per_trade=max_balance_fraction_per_trade,
        max_slippage=max_slippage,
        logging=LoggingConfig(),
        api_keys={},
    )


def make_opportunity(buy="a", sell="b", buy_price=100.0, sell_price=105.0, profit=0.04):
    return Opportunity(
        pair="BTC/USDT",
        buy_exchange=buy,
        sell_exchange=sell,
        buy_price=buy_price,
        sell_price=sell_price,
        net_profit_fraction=profit,
    )


async def test_dry_run_places_no_orders():
    buy = FakeClient("a", prices={"BTC/USDT": 100.0})
    sell = FakeClient("b", prices={"BTC/USDT": 105.0})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(dry_run=True))
    await executor.execute(make_opportunity())
    assert buy.orders == []
    assert sell.orders == []


async def test_executes_both_legs_when_funded():
    buy = FakeClient(
        "a",
        prices={"BTC/USDT": 100.0},
        balance={"USDT": {"free": 1000.0}},
    )
    sell = FakeClient(
        "b",
        prices={"BTC/USDT": 105.0},
        balance={"BTC": {"free": 10.0}},
    )
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0))
    await executor.execute(make_opportunity())
    # 50 USDT cap / 100 price = 0.5 BTC on each leg.
    assert buy.orders == [("BTC/USDT", "buy", 0.5)]
    assert sell.orders == [("BTC/USDT", "sell", 0.5)]


async def test_trade_size_capped_by_balance_fraction():
    buy = FakeClient("a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 100.0}})
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}})
    config = make_config(max_trade_size_quote=1000.0, max_balance_fraction_per_trade=0.5)
    executor = TradeExecutor({"a": buy, "b": sell}, config)
    await executor.execute(make_opportunity())
    # min(100 USDT, 10*105 in quote) * 0.5 fraction = 50 quote / 100 price = 0.5 BTC
    assert buy.orders == [("BTC/USDT", "buy", 0.5)]


async def test_aborts_when_balance_is_zero():
    buy = FakeClient("a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 0.0}})
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 0.0}})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config())
    with pytest.raises(TradeAborted, match="Insufficient balance"):
        await executor.execute(make_opportunity())
    assert buy.orders == []


async def test_aborts_when_balance_keys_missing():
    # Exchange returns a balance dict without the relevant currencies.
    buy = FakeClient("a", prices={"BTC/USDT": 100.0}, balance={})
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config())
    with pytest.raises(TradeAborted):
        await executor.execute(make_opportunity())


async def test_aborts_when_slippage_too_high():
    # Price has moved so the fresh profit is far below what was scanned.
    buy = FakeClient("a", prices={"BTC/USDT": 104.0}, balance={"USDT": {"free": 1000.0}})
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_slippage=0.002))
    # Scanned profit claimed 4%, but fresh prices barely have a spread.
    with pytest.raises(TradeAborted, match="Slippage"):
        await executor.execute(make_opportunity(profit=0.04))
    assert buy.orders == []
    assert sell.orders == []


async def test_amount_is_rounded_to_exchange_precision():
    # buy exchange allows 3 decimals, sell allows 2 -> order amount uses 2.
    buy = FakeClient(
        "a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 1000.0}}, amount_precision=3
    )
    sell = FakeClient(
        "b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}}, amount_precision=2
    )
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=55.5))
    await executor.execute(make_opportunity())
    # 55.5 / 100 = 0.555 -> rounded to 2 decimals -> 0.55
    assert buy.orders == [("BTC/USDT", "buy", 0.55)]
    assert sell.orders == [("BTC/USDT", "sell", 0.55)]


async def test_aborts_when_below_min_amount():
    buy = FakeClient(
        "a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 1000.0}}, min_amount=1.0
    )
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0))
    # 50/100 = 0.5 BTC < min 1.0 -> abort, no order.
    with pytest.raises(TradeAborted, match="sous le minimum"):
        await executor.execute(make_opportunity())
    assert buy.orders == []


async def test_aborts_when_below_min_cost():
    buy = FakeClient(
        "a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 1000.0}}, min_cost=100.0
    )
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0))
    # 0.5 BTC * 100 = 50 quote < min cost 100 -> abort.
    with pytest.raises(TradeAborted, match="sous le minimum"):
        await executor.execute(make_opportunity())
    assert buy.orders == []


async def test_aborts_cleanly_when_fresh_price_missing():
    # Exchange returns a ticker with no usable 'last' price at slippage-check
    # time -> clean TradeAborted, never a raw crash, and no orders placed.
    class NoLastClient(FakeClient):
        async def fetch_ticker(self, symbol):
            return {"last": None}

    buy = NoLastClient("a", balance={"USDT": {"free": 1000.0}})
    sell = NoLastClient("b", balance={"BTC": {"free": 10.0}})
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0))
    with pytest.raises(TradeAborted, match="Prix frais indisponibles"):
        await executor.execute(make_opportunity())
    assert buy.orders == [] and sell.orders == []


async def test_sell_leg_failure_propagates_after_buy():
    buy = FakeClient("a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 1000.0}})
    sell = FakeClient(
        "b",
        prices={"BTC/USDT": 105.0},
        balance={"BTC": {"free": 10.0}},
        order_error=RuntimeError("exchange rejected order"),
    )
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0))
    with pytest.raises(TradeAborted, match="refusee apres l'achat"):
        await executor.execute(make_opportunity())
    # Buy leg did fill before the sell leg blew up — the warning path.
    assert buy.orders == [("BTC/USDT", "buy", 0.5)]


def _funded(order_error=None, buy_error=None):
    buy = FakeClient("a", prices={"BTC/USDT": 100.0}, balance={"USDT": {"free": 1000.0}},
                     order_error=buy_error)
    sell = FakeClient("b", prices={"BTC/USDT": 105.0}, balance={"BTC": {"free": 10.0}},
                      order_error=order_error)
    return buy, sell


async def test_mexc_order_limit_pauses_the_exchange_instead_of_hammering_it():
    clock = [0.0]
    error = RuntimeError('mexc {"msg":"You have triggered the order limit, please contact us","code":30035}')
    buy, sell = _funded(buy_error=error)
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0),
                             clock=lambda: clock[0])
    with pytest.raises(TradeAborted, match="limite de l'exchange sur ton compte"):
        await executor.execute(make_opportunity())
    attempts = buy.order_calls
    for _ in range(5):                       # next scans: no new order sent to "a"
        await executor.execute(make_opportunity())
    assert buy.order_calls == attempts
    clock[0] += 31 * 60                      # after the pause it tries again
    with pytest.raises(TradeAborted):
        await executor.execute(make_opportunity())
    assert buy.order_calls == attempts + 1


async def test_pair_refused_by_one_exchange_is_skipped_for_an_hour():
    clock = [0.0]
    buy, sell = _funded(buy_error=RuntimeError("symbol not support api"))
    executor = TradeExecutor({"a": buy, "b": sell}, make_config(max_trade_size_quote=50.0),
                             clock=lambda: clock[0])
    with pytest.raises(TradeAborted, match="paire est ignoree"):
        await executor.execute(make_opportunity())
    await executor.execute(make_opportunity())
    assert buy.order_calls == 1
