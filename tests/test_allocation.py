"""Startup check of how the money is spread across exchanges."""
from bot.allocation import analyse, report_allocation


def test_good_spread_has_no_problem():
    holdings = {"kucoin": {}, "gate": {}}
    values = {"kucoin": {"USDT": 100, "BTC": 50}, "gate": {"USDT": 100, "BTC": 50}}
    lines, problems = analyse(holdings, values)
    assert problems == [] and "50 USDT de BTC" in lines[0]


def test_missing_usdt_and_missing_coin_are_explained():
    holdings = {"kucoin": {}, "gate": {}}
    values = {"kucoin": {"USDT": 200, "BTC": 100}, "gate": {"BTC": 100, "ETH": 1}}
    _, problems = analyse(holdings, values)
    assert any("ACHETER sur gate" in p for p in problems)
    assert not any("ETH" in p for p in problems)            # 1 USDT of ETH is dust


def test_only_usdt_everywhere_means_nothing_to_sell():
    _, problems = analyse({"a": {}, "b": {}}, {"a": {"USDT": 100}, "b": {"USDT": 100}})
    assert any("rien" in p and "VENDRE" in p for p in problems)


class Client:
    def __init__(self, free, prices):
        self._free, self._prices = free, prices

    async def fetch_balance(self):
        return {"free": self._free}

    async def fetch_ticker(self, symbol):
        if symbol not in self._prices:
            raise KeyError(symbol)
        return {"bid": self._prices[symbol]}


async def test_report_values_coins_in_usdt_and_flags_gaps(caplog):
    caplog.set_level("INFO")
    clients = {
        "kucoin": Client({"USDT": 100, "BTC": 0.001}, {"BTC/USDT": 100_000}),
        "gate": Client({"USDT": 100}, {"BTC/USDT": 100_000}),
    }
    problems = await report_allocation(clients)
    assert problems == ["Pas de BTC sur gate : le bot ne pourra pas VENDRE BTC la-bas. Achete un peu de BTC sur gate."]
    assert "100 USDT de BTC" in caplog.text
