"""Wide, rate-limit friendly market scanning.

- One bulk request per exchange per scan (fetch_tickers) instead of one per
  pair: hundreds of pairs for the cost of one call, far from the rate limits
  that get an IP temporarily banned.
- Real buy/sell prices: buy at the ASK, sell at the BID. The "last" price
  shows spreads that do not exist (nobody sells to you at the last price).
- Circuit breaker: an exchange that keeps failing is paused with an
  increasing delay instead of being hammered, and the others keep scanning.
- Order book depth: the price really paid for the trade size, not just the
  best line of the book.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from bot.diagnostics import describe_error

logger = logging.getLogger("arbitrage.market")


def quote_of(ticker: dict | None) -> dict | None:
    """{'bid', 'ask', 'volume'} from a ccxt ticker, or None if unusable."""
    if not ticker:
        return None
    try:
        bid = float(ticker.get("bid") or 0)
        ask = float(ticker.get("ask") or 0)
    except (TypeError, ValueError):
        return None
    if bid <= 0 or ask <= 0:
        # Some streams only carry the last trade price. Use it, flagged: the
        # order book check confirms the real price before any trade.
        try:
            last = float(ticker.get("last") or 0)
        except (TypeError, ValueError):
            return None
        if last <= 0:
            return None
        bid = ask = last
    if ask < bid:
        return None
    try:
        volume = float(ticker.get("quoteVolume") or 0)
    except (TypeError, ValueError):
        volume = 0.0
    if not volume:
        try:
            volume = float(ticker.get("baseVolume") or 0) * (bid + ask) / 2
        except (TypeError, ValueError):
            volume = 0.0
    return {"bid": bid, "ask": ask, "volume": volume}


def buy_price(value) -> float | None:
    """Price paid to buy: the ask (or a plain number, for old callers)."""
    if isinstance(value, dict):
        return value.get("ask")
    return value


def sell_price(value) -> float | None:
    """Price received when selling: the bid (or a plain number)."""
    if isinstance(value, dict):
        return value.get("bid")
    return value


@dataclass
class ExchangeHealth:
    """Pause an exchange that keeps failing: 30 s, 60 s, 120 s... up to 10 min."""
    base_delay: float = 30.0
    max_delay: float = 600.0
    clock: object = time.monotonic
    failures: dict = field(default_factory=dict)
    paused_until: dict = field(default_factory=dict)

    def available(self, exchange_id: str) -> bool:
        return self.clock() >= self.paused_until.get(exchange_id, 0.0)

    def success(self, exchange_id: str) -> None:
        if self.failures.get(exchange_id):
            logger.info("%s repond de nouveau — reprise du scan.", exchange_id)
        self.failures[exchange_id] = 0
        self.paused_until.pop(exchange_id, None)

    def failure(self, exchange_id: str, error: BaseException) -> None:
        count = self.failures.get(exchange_id, 0) + 1
        self.failures[exchange_id] = count
        if count < 2:
            return  # one hiccup is normal, retry at the next scan
        delay = min(self.base_delay * 2 ** (count - 2), self.max_delay)
        self.paused_until[exchange_id] = self.clock() + delay
        logger.warning(
            "%s ne repond pas (%s) — mis en pause %.0fs pour eviter un blocage, les autres continuent.",
            exchange_id, describe_error(error), delay,
        )


async def bulk_quotes(client) -> dict[str, dict]:
    """Every spot pair of the exchange in ONE request: {symbol: quote}."""
    tickers = await client.fetch_tickers()
    markets = getattr(client.exchange, "markets", None) or {}
    quotes = {}
    for symbol, ticker in (tickers or {}).items():
        market = markets.get(symbol)
        if markets and (not market or not market.get("spot", True) or market.get("active") is False):
            continue
        q = quote_of(ticker)
        if q:
            quotes[symbol] = q
    return quotes


def common_pairs(quotes_by_exchange: dict[str, dict[str, dict]], quote_currencies: list[str],
                 min_volume: float) -> list[str]:
    """Pairs listed on at least 2 exchanges with enough 24h volume on at
    least 2 of them (dead markets show fake spreads you can't trade)."""
    liquid_on: dict[str, int] = {}
    for quotes in quotes_by_exchange.values():
        for symbol, q in quotes.items():
            parts = symbol.split("/")
            if len(parts) != 2 or ":" in symbol or parts[1] not in quote_currencies:
                continue
            if q["volume"] >= min_volume:
                liquid_on[symbol] = liquid_on.get(symbol, 0) + 1
    return sorted(s for s, n in liquid_on.items() if n >= 2)


def fill_price(levels, quote_amount: float) -> tuple[float | None, float]:
    """Average price to spend/receive `quote_amount` walking the order book
    (levels = [[price, amount], ...] best first). Returns (avg price or None
    if the book is empty, quote value really available)."""
    spent = 0.0
    base = 0.0
    for level in levels or []:
        try:
            price, amount = float(level[0]), float(level[1])
        except (TypeError, ValueError, IndexError):
            continue
        if price <= 0 or amount <= 0:
            continue
        take = min(amount, (quote_amount - spent) / price)
        spent += take * price
        base += take
        if spent >= quote_amount * 0.999:
            break
    if base <= 0:
        return None, 0.0
    return spent / base, spent
