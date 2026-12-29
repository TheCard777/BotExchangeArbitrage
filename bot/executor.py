"""Places real orders for a detected opportunity, with safety checks.

Assumes balances are pre-funded on each exchange (quote currency on the buy
side, base currency on the sell side) since moving crypto between exchanges
takes time the price gap won't survive.
"""
from __future__ import annotations

import logging
import time

from bot.config import Config
from bot.exchange_client import ExchangeClient
from bot.scanner import Opportunity, net_profit_fraction

logger = logging.getLogger("arbitrage.executor")


class TradeAborted(Exception):
    pass


# Order refusals that concern the whole account on that exchange (limits,
# rate, API trading disabled): retrying every few seconds makes it worse.
_ACCOUNT_LIMIT_HINTS = (
    "order limit", "too many", "rate limit", "frequency", "30035", "429",
    "trading disabled", "api trading", "not allowed", "forbidden", "restricted",
)
_BALANCE_HINTS = ("insufficient", "balance", "not enough")
EXCHANGE_PAUSE_SECONDS = 30 * 60
PAIR_PAUSE_SECONDS = 60 * 60


def _order_refusal(exchange_id: str, error: BaseException) -> tuple[str, str]:
    """('exchange' | 'pair' | 'balance', plain explanation) for a refused order."""
    text = f"{type(error).__name__}: {error}"
    low = text.lower()
    reply = str(error)
    if "{" in reply:
        reply = reply[reply.index("{"):][:200]
    if any(h in low for h in _BALANCE_HINTS):
        return "balance", f"{exchange_id} refuse l'ordre : solde insuffisant ({reply})."
    if any(h in low for h in _ACCOUNT_LIMIT_HINTS):
        return "exchange", (
            f"{exchange_id} refuse les ordres de ton compte ({reply}). C'est une limite de "
            f"l'exchange sur ton compte (nombre d'ordres, verification KYC, ou trading API "
            f"desactive), pas un bug du bot. Verifie ton compte {exchange_id} (KYC, "
            f"restrictions) ou contacte son support. Le bot n'y envoie plus d'ordre pendant "
            f"{EXCHANGE_PAUSE_SECONDS // 60} min et continue sur les autres."
        )
    return "pair", (
        f"{exchange_id} refuse l'ordre ({reply}). Cette paire est ignoree sur {exchange_id} "
        f"pendant {PAIR_PAUSE_SECONDS // 60} min (souvent : crypto non tradable par API sur cet exchange)."
    )


class TradeExecutor:
    def __init__(self, clients: dict[str, ExchangeClient], config: Config, clock=time.monotonic):
        self.clients = clients
        self.config = config
        self.clock = clock
        self._exchange_paused: dict[str, float] = {}
        self._pair_paused: dict[tuple[str, str], float] = {}

    def _paused(self, opportunity: Opportunity) -> bool:
        now = self.clock()
        for ex in (opportunity.buy_exchange, opportunity.sell_exchange):
            if self._exchange_paused.get(ex, 0) > now:
                return True
            if self._pair_paused.get((opportunity.pair, ex), 0) > now:
                return True
        return False

    def _remember_refusal(self, exchange_id: str, pair: str, error: BaseException) -> str:
        kind, message = _order_refusal(exchange_id, error)
        if kind == "exchange":
            self._exchange_paused[exchange_id] = self.clock() + EXCHANGE_PAUSE_SECONDS
        elif kind == "pair":
            self._pair_paused[(pair, exchange_id)] = self.clock() + PAIR_PAUSE_SECONDS
        return message

    async def execute(self, opportunity: Opportunity) -> None:
        if self.config.dry_run:
            logger.info(
                "[DRY RUN] %s: buy on %s @ %.6f, sell on %s @ %.6f, net profit %.3f%%",
                opportunity.pair,
                opportunity.buy_exchange,
                opportunity.buy_price,
                opportunity.sell_exchange,
                opportunity.sell_price,
                opportunity.net_profit_fraction * 100,
            )
            return

        if self._paused(opportunity):
            # Refused a moment ago: don't hammer the exchange with the same order.
            return

        base, quote = opportunity.pair.split("/")
        buy_client = self.clients[opportunity.buy_exchange]
        sell_client = self.clients[opportunity.sell_exchange]

        trade_size_quote = await self._size_trade(opportunity, base, quote, buy_client, sell_client)
        amount = trade_size_quote / opportunity.buy_price

        # Round to a quantity valid on BOTH exchanges (double-rounding gives a
        # value both accept), then check each exchange's minimums — so a real
        # order is never rejected for bad precision or being too small.
        amount = buy_client.amount_to_precision(opportunity.pair, amount)
        amount = sell_client.amount_to_precision(opportunity.pair, amount)
        self._check_order_minimums(opportunity, amount, buy_client, sell_client)

        await self._check_slippage(opportunity, buy_client, sell_client)

        logger.info(
            "Executing arbitrage: buy %.6f %s on %s, sell on %s (size %.2f %s)",
            amount,
            base,
            opportunity.buy_exchange,
            opportunity.sell_exchange,
            trade_size_quote,
            quote,
        )

        try:
            buy_order = await buy_client.create_market_order(opportunity.pair, "buy", amount)
        except Exception as error:  # noqa: BLE001 — nothing was bought, nothing at risk
            raise TradeAborted(
                f"Achat {opportunity.pair} sur {opportunity.buy_exchange} refuse — "
                + self._remember_refusal(opportunity.buy_exchange, opportunity.pair, error)
            ) from None
        try:
            sell_order = await sell_client.create_market_order(opportunity.pair, "sell", amount)
        except Exception as error:  # noqa: BLE001
            message = self._remember_refusal(opportunity.sell_exchange, opportunity.pair, error)
            logger.error(
                "ATTENTION : achat de %s %s fait sur %s, mais la vente sur %s a ete refusee — %s "
                "Tu detiens maintenant ce %s sur %s : vends-le a la main si besoin.",
                amount, base, opportunity.buy_exchange, opportunity.sell_exchange, message,
                base, opportunity.buy_exchange,
            )
            raise TradeAborted(f"Vente {opportunity.pair} sur {opportunity.sell_exchange} refusee apres l'achat.") from None

        logger.info("Buy order: %s", buy_order.get("id"))
        logger.info("Sell order: %s", sell_order.get("id"))

    async def _size_trade(
        self,
        opportunity: Opportunity,
        base: str,
        quote: str,
        buy_client: ExchangeClient,
        sell_client: ExchangeClient,
    ) -> float:
        buy_balance = await buy_client.fetch_balance()
        sell_balance = await sell_client.fetch_balance()

        quote_free = buy_balance.get(quote, {}).get("free", 0) or 0
        base_free = sell_balance.get(base, {}).get("free", 0) or 0
        base_free_in_quote = base_free * opportunity.sell_price

        available = min(quote_free, base_free_in_quote) * self.config.max_balance_fraction_per_trade
        trade_size_quote = min(self.config.max_trade_size_quote, available)

        if trade_size_quote <= 0:
            # Cross-exchange arbitrage buys and sells AT THE SAME TIME, so it
            # needs inventory on BOTH sides at once: the quote currency on the
            # buy exchange AND the base currency already sitting on the sell
            # exchange. Holding only quote on one side is NOT enough — the most
            # common confusion ("but I have money in the bot!").
            if base_free <= 0:
                reason = (
                    f"you hold 0 {base} on {opportunity.sell_exchange} to sell. "
                    f"To sell {base} on {opportunity.sell_exchange} the instant it buys on "
                    f"{opportunity.buy_exchange}, that {base} must already be on "
                    f"{opportunity.sell_exchange} first"
                )
            elif quote_free <= 0:
                reason = (
                    f"you hold 0 {quote} on {opportunity.buy_exchange} to buy with"
                )
            else:
                reason = "one side is below the per-trade minimum once capped"
            raise TradeAborted(
                f"Insufficient balance for {opportunity.pair} "
                f"({opportunity.buy_exchange}->{opportunity.sell_exchange}): {reason}. "
                f"Have {quote_free:.2f} {quote} on {opportunity.buy_exchange} and "
                f"{base_free:.6f} {base} on {opportunity.sell_exchange}. "
                f"Cross-exchange arbitrage needs BOTH funded before it can trade: "
                f"{quote} on {opportunity.buy_exchange} AND {base} on {opportunity.sell_exchange}."
            )
        return trade_size_quote

    def _check_order_minimums(
        self,
        opportunity: Opportunity,
        amount: float,
        buy_client: ExchangeClient,
        sell_client: ExchangeClient,
    ) -> None:
        if amount <= 0:
            raise TradeAborted(
                f"Montant nul pour {opportunity.pair} apres arrondi a la precision de l'exchange "
                "(trade trop petit)."
            )
        for client, price, name in (
            (buy_client, opportunity.buy_price, opportunity.buy_exchange),
            (sell_client, opportunity.sell_price, opportunity.sell_exchange),
        ):
            min_amount = client.min_amount(opportunity.pair)
            if min_amount and amount < min_amount:
                raise TradeAborted(
                    f"Montant {amount} sous le minimum {min_amount} sur {name} pour {opportunity.pair}."
                )
            min_cost = client.min_cost(opportunity.pair)
            if min_cost and amount * price < min_cost:
                raise TradeAborted(
                    f"Valeur du trade ({amount * price:.2f}) sous le minimum {min_cost} sur {name}."
                )

    async def _check_slippage(
        self, opportunity: Opportunity, buy_client: ExchangeClient, sell_client: ExchangeClient
    ) -> None:
        fresh_buy = await buy_client.fetch_ticker(opportunity.pair)
        fresh_sell = await sell_client.fetch_ticker(opportunity.pair)

        # Real prices: ask to buy, bid to sell.
        buy_last = (fresh_buy or {}).get("ask") or (fresh_buy or {}).get("last")
        sell_last = (fresh_sell or {}).get("bid") or (fresh_sell or {}).get("last")
        if not buy_last or not sell_last or buy_last <= 0 or sell_last <= 0:
            # Can't confirm a fresh price on both sides — abort rather than
            # trade blind with real money.
            raise TradeAborted(
                f"Prix frais indisponibles pour {opportunity.pair} — trade annule par securite."
            )

        fresh_profit = net_profit_fraction(
            buy_last,
            sell_last,
            buy_client.taker_fee(opportunity.pair),
            sell_client.taker_fee(opportunity.pair),
        )
        drift = opportunity.net_profit_fraction - fresh_profit
        if drift > self.config.max_slippage:
            raise TradeAborted(
                f"Slippage too high for {opportunity.pair}: scanned profit "
                f"{opportunity.net_profit_fraction:.4f}, now {fresh_profit:.4f}"
            )
