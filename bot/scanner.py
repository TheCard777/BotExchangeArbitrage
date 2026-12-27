"""Pure profit math plus the async loop that polls exchanges for prices."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from bot.exchange_client import ExchangeClient
from bot.market_scan import ExchangeHealth, bulk_quotes, buy_price, common_pairs, fill_price, quote_of, sell_price

logger = logging.getLogger("arbitrage.scanner")


def _lists_pair(client, pair: str) -> bool:
    """True if the exchange lists the pair (unknown → assume yes)."""
    has_market = getattr(client, "has_market", None)
    return has_market(pair) if callable(has_market) else True


@dataclass
class Opportunity:
    pair: str
    buy_exchange: str
    sell_exchange: str
    buy_price: float
    sell_price: float
    net_profit_fraction: float
    # Quote value (e.g. USDT) really fillable at that profit, from the order
    # books. None = not checked.
    depth_quote: float | None = None


def net_profit_fraction(buy_price: float, sell_price: float, buy_fee: float, sell_fee: float) -> float:
    """Profit fraction of buying on one exchange and selling on another,
    net of both exchanges' taker fees. Does not account for withdrawal
    fees/time, since this bot assumes pre-funded balances on each exchange.
    """
    if buy_price <= 0:
        return 0.0
    cost = buy_price * (1 + buy_fee)
    proceeds = sell_price * (1 - sell_fee)
    return (proceeds - cost) / cost


def find_opportunities(
    tickers: dict[str, dict[str, float]],
    fees: dict[str, dict[str, float]],
    pairs: list[str],
    min_profit_threshold: float,
) -> list[Opportunity]:
    """tickers[exchange_id][pair] = {'bid', 'ask'} (or a plain price).
    Buys at the ask, sells at the bid. fees[exchange_id][pair] = taker fee."""
    opportunities = []
    exchange_ids = list(tickers.keys())

    for pair in pairs:
        for buy_ex in exchange_ids:
            buy_at = buy_price(tickers[buy_ex].get(pair))
            if not buy_at:
                continue
            for sell_ex in exchange_ids:
                if buy_ex == sell_ex:
                    continue
                sell_at = sell_price(tickers[sell_ex].get(pair))
                if not sell_at:
                    continue

                profit = net_profit_fraction(
                    buy_at,
                    sell_at,
                    fees[buy_ex].get(pair, 0.001),
                    fees[sell_ex].get(pair, 0.001),
                )
                if profit >= min_profit_threshold:
                    opportunities.append(
                        Opportunity(
                            pair=pair,
                            buy_exchange=buy_ex,
                            sell_exchange=sell_ex,
                            buy_price=buy_at,
                            sell_price=sell_at,
                            net_profit_fraction=profit,
                        )
                    )

    opportunities.sort(key=lambda o: o.net_profit_fraction, reverse=True)
    return opportunities


class ArbitrageScanner:
    def __init__(
        self,
        clients: dict[str, ExchangeClient],
        pairs: list[str],
        min_profit_threshold: float,
        price_feed=None,
        auto_pairs: bool = False,
        quote_currencies: list[str] | None = None,
        min_volume_quote: float = 100_000,
        max_believable_profit: float = 0.03,
        depth_check: bool = True,
        trade_size_quote: float = 100,
        health: ExchangeHealth | None = None,
    ):
        self.clients = clients
        self.pairs = pairs
        self.min_profit_threshold = min_profit_threshold
        # When set, prices come from this live WebSocket cache instead of REST.
        self.price_feed = price_feed
        self._rest_fallback_active = False
        # Automatic mode: every pair listed on 2+ exchanges is scanned, read
        # in one bulk request per exchange.
        self.auto_pairs = auto_pairs
        self.quote_currencies = quote_currencies or ["USDT", "USDC"]
        self.min_volume_quote = min_volume_quote
        # A net spread above this is almost never real: deposits/withdrawals
        # suspended on one side, or two different tokens with the same ticker.
        self.max_believable_profit = max_believable_profit
        self.depth_check = depth_check
        self.trade_size_quote = trade_size_quote
        self.health = health or ExchangeHealth()
        self._suspect_logged: dict[tuple, float] = {}
        # Summary of the most recent scan, so the bot can show a heartbeat
        # (it's alive, and the best spread it saw) even when nothing beats the
        # profit threshold — which is the normal case most of the time.
        self.last_scan_summary: dict = {}

    async def load_markets(self):
        await asyncio.gather(*(client.load_markets() for client in self.clients.values()))

    async def _fetch_bulk(self) -> dict[str, dict[str, dict]]:
        """Automatic mode: all pairs of each exchange, one request each."""
        async def one(exchange_id, client):
            if not self.health.available(exchange_id):
                return exchange_id, None
            try:
                quotes = await bulk_quotes(client)
            except Exception as error:  # noqa: BLE001
                self.health.failure(exchange_id, error)
                return exchange_id, None
            self.health.success(exchange_id)
            return exchange_id, quotes

        results = await asyncio.gather(*(one(e, c) for e, c in self.clients.items()))
        tickers = {eid: q for eid, q in results if q}
        self.pairs = common_pairs(tickers, self.quote_currencies, self.min_volume_quote)
        return tickers

    async def _fetch_all_tickers(self) -> dict[str, dict[str, float]]:
        if self.auto_pairs:
            return await self._fetch_bulk()
        if self.price_feed is None:
            return await self._fetch_rest_tickers({eid: list(self.pairs) for eid in self.clients})

        # Real-time mode: read the live WebSocket cache (no network cost), and
        # fall back to a plain REST read for any pair the stream hasn't priced
        # — not started yet, or WebSockets blocked on this network (antivirus,
        # box, company firewall). Without this, a blocked stream meant the bot
        # waited for prices forever.
        tickers = self.price_feed.snapshot()
        missing = {
            eid: [p for p in self.pairs
                  if p not in tickers.get(eid, {}) and _lists_pair(client, p)]
            for eid, client in self.clients.items()
        }
        missing = {eid: pairs for eid, pairs in missing.items() if pairs}
        if missing:
            if not self._rest_fallback_active:
                logger.info(
                    "Prix temps reel pas (encore) disponibles pour %d paire(s) — lecture "
                    "classique (REST) en attendant, le bot continue de scanner.",
                    sum(len(p) for p in missing.values()),
                )
            for eid, prices in (await self._fetch_rest_tickers(missing)).items():
                tickers.setdefault(eid, {}).update(prices)
        elif self._rest_fallback_active:
            logger.info("Prix temps reel (WebSocket) recus partout — lecture REST arretee.")
        self._rest_fallback_active = bool(missing)
        return tickers

    async def _fetch_rest_tickers(
        self, wanted: dict[str, list[str]]
    ) -> dict[str, dict[str, float]]:
        """Read the last price of each wanted pair over plain REST."""

        async def fetch_for_exchange(exchange_id: str, client: ExchangeClient):
            results = {}
            if not self.health.available(exchange_id):
                return exchange_id, results
            last_error = None
            for pair in wanted.get(exchange_id, []):
                try:
                    ticker = await client.fetch_ticker(pair)
                except Exception as error:  # noqa: BLE001
                    last_error = error
                    continue
                # Real prices: ask to buy, bid to sell. Only keep usable,
                # strictly-positive prices: some exchanges return None/0 for
                # an illiquid or unlisted pair.
                quote = quote_of(ticker)
                if quote:
                    results[pair] = quote
            if results or last_error is None:
                self.health.success(exchange_id)
            else:
                self.health.failure(exchange_id, last_error)
            return exchange_id, results

        results = await asyncio.gather(
            *(fetch_for_exchange(eid, c) for eid, c in self.clients.items() if eid in wanted),
            return_exceptions=True,
        )
        return {
            exchange_id: prices
            for item in results
            if not isinstance(item, Exception)
            for exchange_id, prices in [item]
        }

    def _fee_table(self) -> dict[str, dict[str, float]]:
        return {
            exchange_id: {pair: client.taker_fee(pair) for pair in self.pairs}
            for exchange_id, client in self.clients.items()
        }

    def _drop_suspects(self, spreads: list[Opportunity]) -> tuple[list[Opportunity], int]:
        kept, suspects = [], 0
        now = time.monotonic()
        for o in spreads:
            if o.net_profit_fraction > self.max_believable_profit:
                suspects += 1
                key = (o.pair, o.buy_exchange, o.sell_exchange)
                if now - self._suspect_logged.get(key, -1e9) > 1800:
                    self._suspect_logged[key] = now
                    logger.info(
                        "Ecart suspect ignore : %s %+.2f%% (%s->%s) — trop beau pour etre vrai : "
                        "retraits/depots souvent suspendus sur un des deux, ou token different avec "
                        "le meme nom. Pas trade par securite.",
                        o.pair, o.net_profit_fraction * 100, o.buy_exchange, o.sell_exchange,
                    )
                continue
            kept.append(o)
        return kept, suspects

    async def _confirm_depth(self, o: Opportunity) -> Opportunity | None:
        """Recompute the profit with the price really paid for the trade size."""
        buy_client, sell_client = self.clients[o.buy_exchange], self.clients[o.sell_exchange]
        try:
            buy_book, sell_book = await asyncio.gather(
                buy_client.fetch_order_book(o.pair), sell_client.fetch_order_book(o.pair)
            )
        except Exception as error:  # noqa: BLE001
            logger.debug("Carnet d'ordres illisible pour %s : %s", o.pair, error)
            return None
        size = self.trade_size_quote
        buy_avg, buy_depth = fill_price(buy_book.get("asks"), size)
        sell_avg, sell_depth = fill_price(sell_book.get("bids"), size)
        if not buy_avg or not sell_avg:
            return None
        profit = net_profit_fraction(
            buy_avg, sell_avg, buy_client.taker_fee(o.pair), sell_client.taker_fee(o.pair)
        )
        return Opportunity(
            pair=o.pair, buy_exchange=o.buy_exchange, sell_exchange=o.sell_exchange,
            buy_price=buy_avg, sell_price=sell_avg, net_profit_fraction=profit,
            depth_quote=min(buy_depth, sell_depth),
        )

    async def scan(self) -> list[Opportunity]:
        tickers = await self._fetch_all_tickers()
        fees = self._fee_table()
        # Compute every spread (unfiltered) once, so we can both return the
        # profitable ones and report the best one seen for the heartbeat.
        all_spreads = find_opportunities(tickers, fees, self.pairs, float("-inf"))
        all_spreads, suspects = self._drop_suspects(all_spreads)
        candidates = [o for o in all_spreads if o.net_profit_fraction >= self.min_profit_threshold]
        if self.depth_check and candidates:
            # Only the few best: order books cost one request each.
            checked = await asyncio.gather(*(self._confirm_depth(o) for o in candidates[:3]))
            candidates = [
                o for o in checked
                if o is not None and o.net_profit_fraction >= self.min_profit_threshold
                and (o.depth_quote or 0) >= self.trade_size_quote * 0.5
            ]
        priced_pairs = {pair for prices in tickers.values() for pair in prices}
        self.last_scan_summary = {
            "exchanges": len(tickers),
            "pairs_priced": len(priced_pairs),
            "pairs_compared": len(self.pairs),
            "suspects": suspects,
            "best": all_spreads[0] if all_spreads else None,
            "top": all_spreads[:3],
        }
        return candidates
