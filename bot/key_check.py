"""Check API keys for real against the exchange, before any trade.

Used by the setup wizard (right after the keys are typed, so a bad key is
caught and typed again on the spot) and by the bot at startup in real mode
(so a refused key is reported at once, not at the first opportunity).
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from bot.config import Config, LoggingConfig
from bot.diagnostics import AUTH, GEOBLOCK, classify_error, describe_error


@dataclass
class KeyCheck:
    exchange_id: str
    ok: bool
    category: str | None  # diagnostics category when not ok
    message: str

    @property
    def keys_refused(self) -> bool:
        """True when retrying cannot help: the keys themselves are refused."""
        return not self.ok and self.category in (AUTH, GEOBLOCK)


# The exchange's own wording ("Invalid KC-API-PASSPHRASE", "EAPI:Invalid key",
# "IP not whitelisted"...) tells which part of the key is wrong.
_EXCHANGE_REPLY_RE = re.compile(
    r'"(?:msg|message|error_message|error|retMsg)"\s*:\s*\[?\s*"([^"]{3,200})"'
)


def exchange_reply(error: BaseException) -> str | None:
    match = _EXCHANGE_REPLY_RE.search(str(error))
    return match.group(1) if match else None


def balance_summary(balance: dict, limit: int = 4) -> str:
    totals = (balance or {}).get("total") or {}
    held = sorted(
        ((asset, amount) for asset, amount in totals.items() if isinstance(amount, (int, float)) and amount > 0),
        key=lambda item: -item[1],
    )
    if not held:
        return "compte vide (0 sur toutes les cryptos)"
    shown = ", ".join(f"{amount:g} {asset}" for asset, amount in held[:limit])
    more = f" (+{len(held) - limit} autres)" if len(held) > limit else ""
    return f"solde : {shown}{more}"


async def check_client_keys(client, timeout: float = 45) -> KeyCheck:
    """Read the balance with an already-built ExchangeClient."""
    try:
        if not getattr(client.exchange, "markets", None):
            await asyncio.wait_for(client.load_markets(), timeout)
        balance = await asyncio.wait_for(client.fetch_balance(), timeout)
    except Exception as error:  # noqa: BLE001 — every failure is reported, not raised
        category, _ = classify_error(error)
        message = describe_error(error)
        reply = exchange_reply(error)
        if reply:
            message += f" [reponse de l'exchange : {reply}]"
        return KeyCheck(client.id, False, category, message)
    return KeyCheck(client.id, True, None, balance_summary(balance))


async def check_keys(exchange_id: str, api_key: str, secret: str, passphrase: str = "",
                     timeout: float = 45) -> KeyCheck:
    """Build a throw-away client for these keys and read the balance."""
    from bot.exchange_client import ExchangeClient

    config = Config(
        dry_run=False,
        scan_interval_seconds=10,
        exchanges=[exchange_id],
        pairs=["BTC/USDT"],
        min_profit_threshold=0.005,
        max_trade_size_quote=1,
        max_balance_fraction_per_trade=1.0,
        max_slippage=0.002,
        logging=LoggingConfig(),
        request_timeout_seconds=timeout,
        api_keys={exchange_id: {"apiKey": api_key, "secret": secret, "password": passphrase}},
    )
    try:
        client = ExchangeClient(exchange_id, config)
    except Exception as error:  # noqa: BLE001 — e.g. missing passphrase
        return KeyCheck(exchange_id, False, AUTH, str(error))
    try:
        return await check_client_keys(client, timeout)
    finally:
        try:
            await client.close()
        except Exception:
            pass
