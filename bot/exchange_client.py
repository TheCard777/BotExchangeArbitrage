"""Thin async wrapper around ccxt exchanges used by the bot."""
from __future__ import annotations

import logging
import re

# ccxt.pro is a superset of ccxt.async_support: same REST methods, plus
# WebSocket streaming (watch_ticker) for real-time prices.
import ccxt.pro as ccxt

from bot.config import Config
from bot.diagnostics import BLOCKED, NETWORK, TIMEOUT, classify_error, describe_error

logger = logging.getLogger("arbitrage.exchange")

# Some exchanges publish a mirror domain for networks/regions where their main
# API host is blocked. Bybit's api.bytick.com is the documented alternate for
# api.bybit.com. We fall back to it automatically when the main host is
# unreachable, so a blocked main domain doesn't cost the user the exchange.
ALTERNATE_HOSTNAMES = {"bybit": "bytick.com"}
# Failure categories where trying the alternate domain makes sense.
_FALLBACK_CATEGORIES = {NETWORK, BLOCKED, TIMEOUT}

# Credential fields stripped from the key-less "public twin" used to load markets.
_CREDENTIAL_FIELDS = ("apiKey", "secret", "password", "uid")

# ccxt methods that load DERIVATIVES markets (swaps, futures, options,
# contracts). Some exchanges (MEXC, BingX) call them whatever the options say,
# so on the market-loading twin they are replaced by an empty result.
_DERIVATIVE_MARKET_LOADERS = re.compile(r"^fetch_\w*(swap|future|option|contract)\w*_markets$")


def _skip_derivative_markets(exchange) -> None:
    async def no_markets(*_args, **_kwargs):
        return []

    for name in dir(exchange):
        if _DERIVATIVE_MARKET_LOADERS.match(name):
            setattr(exchange, name, no_markets)


def _disabled(value):
    """Turn a market-type switch off, keeping its shape (bool or sub-dict)."""
    if isinstance(value, dict):
        return {key: False for key in value}
    return False


def spot_only_options(defaults: dict) -> dict:
    """ccxt option overrides that make an exchange load SPOT markets only.

    The bot only trades spot, but recent ccxt versions also load futures, swaps,
    options and margin markets at startup — from separate endpoints, often on
    separate domains (api-futures.kucoin.com, hbdm.vn, ...) that are geo-blocked
    in many countries. A single refused derivatives call (403) used to fail the
    whole exchange as "unreachable" even though its spot API worked fine."""
    overrides = {"defaultType": "spot", "fetchMargins": False}
    fetch_markets = defaults.get("fetchMarkets")
    if isinstance(fetch_markets, dict) and "types" in fetch_markets:
        types = fetch_markets["types"]
        if isinstance(types, list):
            spot_types = ["spot"]
        elif isinstance(types, dict):
            spot_types = {name: (True if name == "spot" else _disabled(value))
                          for name, value in types.items()}
        else:
            spot_types = types
        overrides["fetchMarkets"] = {**fetch_markets, "types": spot_types}
    return overrides


class ExchangeClient:
    def __init__(self, exchange_id: str, config: Config):
        self.id = exchange_id
        exchange_class = getattr(ccxt, exchange_id)
        creds = config.credentials_for(exchange_id) if not config.dry_run else config.api_keys.get(exchange_id, {})
        params = {
            "apiKey": creds.get("apiKey", ""),
            "secret": creds.get("secret", ""),
            "enableRateLimit": True,
            # ccxt's 10s default is too tight on slow/high-latency
            # connections, where it's the main cause of false
            # "can't connect" failures (the request is in flight,
            # just slow — not actually blocked).
            "timeout": int(config.request_timeout_seconds * 1000),
            # Honour the system/env proxy (HTTP_PROXY/HTTPS_PROXY) like a
            # browser does. On networks where internet is only reachable
            # through a proxy/tunnel, this is what lets the bot connect
            # at all instead of failing with DNS/connection errors.
            "aiohttp_trust_env": True,
            # Some exchanges (KuCoin above all) sit behind Cloudflare, which
            # returns 403 to requests whose User-Agent looks like a bot/library
            # rather than a browser — even when the same network reaches the
            # exchange fine from a normal app. Presenting a real browser
            # User-Agent avoids that false "blocked" 403.
            "userAgent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
        }
        # KuCoin/OKX also need an API passphrase; pass it only when present.
        password = creds.get("password", "")
        if password:
            params["password"] = password
        self._exchange_class = exchange_class
        self._params = params
        self._alt_hostname = ALTERNATE_HOSTNAMES.get(exchange_id)
        self._tried_alt = False
        self._account_mode_checked = False
        self.exchange = self._build(params)

    def _build(self, params: dict):
        """Instantiate the ccxt exchange, restricted to spot markets."""
        exchange = self._exchange_class(params)
        exchange.options.update(spot_only_options(exchange.options))
        return exchange

    async def _switch_to_alternate_domain(self) -> None:
        self._tried_alt = True
        logger.warning(
            "%s injoignable sur son domaine principal — bascule sur le domaine "
            "alternatif api.%s...",
            self.id,
            self._alt_hostname,
        )
        try:
            await self.exchange.close(clean_instance_data=True)
        except Exception:
            pass
        self._params = {**self._params, "hostname": self._alt_hostname}
        self._account_mode_checked = False
        self.exchange = self._build(self._params)

    async def _load_public_spot_markets(self):
        """Load spot markets through a KEY-LESS twin of this exchange, then hand
        them to the authenticated client.

        With API keys set, ccxt's load_markets also calls private endpoints
        (account mode, margin pairs, wallet config...) that the bot doesn't
        need and that are refused in many countries or for keys without margin
        rights — a 403 there used to make the exchange look unreachable. The
        markets themselves are public data, so loading them without keys only
        touches the public spot endpoints, like a simple price app does."""
        public_params = {k: v for k, v in self._params.items() if k not in _CREDENTIAL_FIELDS}
        public = self._build(public_params)
        _skip_derivative_markets(public)
        try:
            await public.load_markets()
            self.exchange.set_markets_from_exchange(public)
        finally:
            try:
                await public.close()
            except Exception:
                pass
        return self.exchange.markets

    async def load_markets(self):
        try:
            return await self._load_public_spot_markets()
        except Exception as error:  # noqa: BLE001 — inspect then re-raise
            category, _ = classify_error(error)
            if self._alt_hostname and not self._tried_alt and category in _FALLBACK_CATEGORIES:
                await self._switch_to_alternate_domain()
                return await self._load_public_spot_markets()
            raise

    def has_market(self, symbol: str) -> bool:
        """True if this exchange lists the pair. Falls back to True when markets
        aren't loaded yet, so we never wrongly hide a pair before connecting."""
        markets = getattr(self.exchange, "markets", None)
        if not markets:
            return True
        return symbol in markets

    def taker_fee(self, symbol: str) -> float:
        market = self.exchange.markets.get(symbol, {})
        return market.get("taker", 0.001)

    def amount_to_precision(self, symbol: str, amount: float) -> float:
        """Round an order quantity to this exchange's allowed precision so the
        order isn't rejected for having too many decimals. Safe fallback to the
        raw amount if precision info isn't available."""
        try:
            return float(self.exchange.amount_to_precision(symbol, amount))
        except Exception:
            return float(amount)

    def _limit(self, symbol: str, kind: str) -> float | None:
        market = self.exchange.markets.get(symbol, {}) or {}
        limits = market.get("limits", {}) or {}
        return (limits.get(kind, {}) or {}).get("min")

    def min_amount(self, symbol: str) -> float | None:
        """Smallest order quantity the exchange accepts for this pair (or None)."""
        return self._limit(symbol, "amount")

    def min_cost(self, symbol: str) -> float | None:
        """Smallest order value (amount x price) the exchange accepts (or None)."""
        return self._limit(symbol, "cost")

    async def fetch_ticker(self, symbol: str):
        return await self.exchange.fetch_ticker(symbol)

    async def fetch_tickers(self):
        """Every pair's ticker in one request (where the exchange allows it)."""
        if not self.exchange.has.get("fetchTickers"):
            raise RuntimeError(f"{self.id} ne donne pas tous les prix en une requete")
        return await self.exchange.fetch_tickers()

    async def fetch_order_book(self, symbol: str, limit: int = 20):
        try:
            return await self.exchange.fetch_order_book(symbol, limit)
        except Exception:
            # Some exchanges only accept specific depths (5, 10, 50, 100...).
            return await self.exchange.fetch_order_book(symbol)

    @property
    def supports_websocket(self) -> bool:
        return bool(self.exchange.has.get("watchTicker"))

    async def watch_ticker(self, symbol: str):
        """Wait for the next real-time ticker update over WebSocket."""
        return await self.exchange.watch_ticker(symbol)

    async def _ensure_account_mode(self) -> None:
        """Recent ccxt versions check, before EVERY balance read and order on
        KuCoin, whether the account is a Unified Trading Account — through a
        separate endpoint (/api/ua/v2/account/mode) that is refused (403) in
        some regions even though the classic spot API works. Run that check
        once ourselves; if it's refused, use the classic account mode (that of
        the vast majority of accounts) instead of failing every trade."""
        if self._account_mode_checked or not hasattr(self.exchange, "is_uta_enabled"):
            return
        self._account_mode_checked = True
        try:
            await self.exchange.is_uta_enabled()
        except Exception as error:  # noqa: BLE001 — fall back, don't block trading
            self.exchange.options["uta"] = False
            logger.warning(
                "%s : verification du type de compte (compte unifie) refusee — le bot "
                "utilise le compte classique. Detail : %s",
                self.id,
                describe_error(error),
            )

    async def fetch_balance(self):
        await self._ensure_account_mode()
        return await self.exchange.fetch_balance()

    async def create_market_order(self, symbol: str, side: str, amount: float):
        await self._ensure_account_mode()
        return await self.exchange.create_order(symbol, "market", side, amount)

    async def close(self):
        # ccxt only releases the underlying aiohttp session/connector when
        # clean_instance_data=True; without it, close() is a no-op for REST
        # and leaves "Unclosed client session" warnings on exit.
        await self.exchange.close(clean_instance_data=True)
