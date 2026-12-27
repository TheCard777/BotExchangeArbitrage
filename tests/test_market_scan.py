"""Wide scanning: bulk prices, real bid/ask, suspects, order book depth, pauses."""
from bot.market_scan import ExchangeHealth, common_pairs, fill_price, quote_of
from bot.scanner import ArbitrageScanner, find_opportunities


class BulkClient:
    def __init__(self, eid, tickers=None, books=None, error=None, fee=0.001):
        self.id = eid
        self._tickers = tickers or {}
        self._books = books or {}
        self._error = error
        self._fee = fee
        self.bulk_calls = 0
        self.exchange = type("E", (), {"markets": {}})()

    async def fetch_tickers(self):
        self.bulk_calls += 1
        if self._error:
            raise self._error
        return self._tickers

    async def fetch_order_book(self, symbol):
        return self._books[symbol]

    def taker_fee(self, symbol):
        return self._fee

    def has_market(self, symbol):
        return True


def t(bid, ask, vol=1_000_000):
    return {"bid": bid, "ask": ask, "quoteVolume": vol}


def test_buy_at_ask_sell_at_bid_removes_fake_spreads():
    # last prices 100 vs 100.6 look like +0.6 %, but the books overlap.
    tickers = {"a": {"X/USDT": {"bid": 99.9, "ask": 100.4}}, "b": {"X/USDT": {"bid": 100.3, "ask": 100.8}}}
    fees = {"a": {"X/USDT": 0.0}, "b": {"X/USDT": 0.0}}
    best = find_opportunities(tickers, fees, ["X/USDT"], float("-inf"))[0]
    assert best.buy_price == 100.4 and best.sell_price == 100.3
    assert best.net_profit_fraction < 0


def test_quote_of_rejects_crossed_or_empty_book():
    assert quote_of({"bid": 0, "ask": 0, "last": 0}) is None
    assert quote_of({"bid": 101, "ask": 100}) is None
    assert quote_of({"bid": 100, "ask": 101, "quoteVolume": 5})["volume"] == 5


def test_common_pairs_needs_two_liquid_exchanges():
    quotes = {
        "a": {"X/USDT": {"volume": 500_000}, "Y/USDT": {"volume": 500_000}, "Z/BTC": {"volume": 9e9}},
        "b": {"X/USDT": {"volume": 500_000}, "Y/USDT": {"volume": 10}},
    }
    assert common_pairs(quotes, ["USDT"], 100_000) == ["X/USDT"]


def test_fill_price_walks_the_book():
    avg, depth = fill_price([[100, 0.5], [102, 10]], 100)   # 50 at 100, 50 at 102
    assert round(avg, 3) == 100.990 and round(depth) == 100
    avg, depth = fill_price([[100, 0.2]], 100)               # only 20 available
    assert depth == 20


async def test_auto_mode_scans_every_common_pair_with_one_request_each():
    a = BulkClient("a", {"X/USDT": t(10.0, 10.01), "Y/USDT": t(5.0, 5.01), "ONLY/USDT": t(1, 1.01)})
    b = BulkClient("b", {"X/USDT": t(10.12, 10.13), "Y/USDT": t(5.0, 5.01)})
    scanner = ArbitrageScanner({"a": a, "b": b}, [], 0.003, auto_pairs=True, depth_check=False)
    opportunities = await scanner.scan()
    assert scanner.pairs == ["X/USDT", "Y/USDT"]
    assert [(o.pair, o.buy_exchange) for o in opportunities] == [("X/USDT", "a")]
    assert a.bulk_calls == b.bulk_calls == 1


async def test_too_good_to_be_true_spread_is_not_traded():
    a = BulkClient("a", {"X/USDT": t(10.0, 10.01)})
    b = BulkClient("b", {"X/USDT": t(14.0, 14.01)})          # +40 %: withdrawals closed
    scanner = ArbitrageScanner({"a": a, "b": b}, [], 0.003, auto_pairs=True, depth_check=False)
    assert await scanner.scan() == []
    assert scanner.last_scan_summary["suspects"] == 1


async def test_thin_order_book_kills_the_opportunity():
    a = BulkClient("a", {"X/USDT": t(10.0, 10.01)}, books={"X/USDT": {"asks": [[10.01, 1], [10.5, 100]]}})
    b = BulkClient("b", {"X/USDT": t(10.12, 10.13)}, books={"X/USDT": {"bids": [[10.12, 100]]}})
    scanner = ArbitrageScanner({"a": a, "b": b}, [], 0.003, auto_pairs=True, trade_size_quote=100)
    assert await scanner.scan() == []                        # 100 USDT pays ~10.46 on a


async def test_deep_book_confirms_and_reports_real_prices():
    a = BulkClient("a", {"X/USDT": t(10.0, 10.01)}, books={"X/USDT": {"asks": [[10.01, 100]]}})
    b = BulkClient("b", {"X/USDT": t(10.12, 10.13)}, books={"X/USDT": {"bids": [[10.12, 100]]}})
    scanner = ArbitrageScanner({"a": a, "b": b}, [], 0.003, auto_pairs=True, trade_size_quote=100)
    [o] = await scanner.scan()
    assert o.depth_quote >= 100 and o.buy_price == 10.01


async def test_failing_exchange_is_paused_and_others_keep_scanning():
    clock = [0.0]
    health = ExchangeHealth(clock=lambda: clock[0])
    bad = BulkClient("bad", error=ConnectionError("429 too many requests"))
    a = BulkClient("a", {"X/USDT": t(10.0, 10.01)})
    b = BulkClient("b", {"X/USDT": t(10.12, 10.13)})
    scanner = ArbitrageScanner({"bad": bad, "a": a, "b": b}, [], 0.003, auto_pairs=True,
                               depth_check=False, health=health)
    for _ in range(4):
        assert len(await scanner.scan()) == 1
    assert bad.bulk_calls == 2                               # paused after 2 failures
    clock[0] += 31
    await scanner.scan()
    assert bad.bulk_calls == 3                               # retried after the pause
