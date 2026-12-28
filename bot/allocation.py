"""Real-mode startup check: is the money spread so that the bot can trade?

Cross-exchange arbitrage buys on one exchange and sells on another AT THE
SAME TIME, and nobody knows in advance which exchange will be the cheap one.
So every exchange needs stablecoins (to buy) AND the same coins (to sell).
This prints what is where and, in plain words, what is missing.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger("arbitrage.allocation")

STABLES = ("USDT", "USDC")
# Coins too small to count (dust left after trades), in USDT.
DUST_USDT = 2.0


def _free(balance: dict) -> dict[str, float]:
    free = (balance or {}).get("free") or {}
    return {a: float(v) for a, v in free.items() if isinstance(v, (int, float)) and v > 0}


def analyse(holdings: dict[str, dict[str, float]], values: dict[str, dict[str, float]]) -> tuple[list[str], list[str]]:
    """holdings[exchange][asset] = free amount; values[exchange][asset] = value in USDT.
    Returns (table lines, problems in plain words)."""
    coins = sorted({
        a for ex, assets in values.items() for a, v in assets.items()
        if a not in STABLES and v >= DUST_USDT
    })
    lines, problems = [], []
    for ex in holdings:
        stable = sum(values[ex].get(s, 0.0) for s in STABLES)
        parts = [f"{stable:.0f} USDT/USDC"] + [
            f"{values[ex].get(c, 0.0):.0f} USDT de {c}" for c in coins
        ]
        lines.append(f"  {ex:<10} : " + " | ".join(parts))
        if stable < DUST_USDT:
            problems.append(f"0 USDT/USDC sur {ex} : le bot ne pourra jamais ACHETER sur {ex}.")
    for c in coins:
        missing = [ex for ex in holdings if values[ex].get(c, 0.0) < DUST_USDT]
        if missing and len(missing) < len(holdings):
            problems.append(
                f"Pas de {c} sur {', '.join(missing)} : le bot ne pourra pas VENDRE {c} la-bas. "
                f"Achete un peu de {c} sur {', '.join(missing)}."
            )
    if not coins:
        problems.append(
            "Aucune crypto (BTC, ETH...) sur tes exchanges, seulement des USDT : le bot ne peut rien "
            "VENDRE. Sur chaque exchange, achete un peu des memes cryptos (moitie USDT, moitie crypto)."
        )
    return lines, problems


async def _value_in_usdt(client, asset: str, amount: float) -> float:
    if asset in STABLES:
        return amount
    for quote in STABLES:
        try:
            ticker = await client.fetch_ticker(f"{asset}/{quote}")
            price = float(ticker.get("bid") or ticker.get("last") or 0)
            if price > 0:
                return amount * price
        except Exception:  # noqa: BLE001 — pair not listed there
            continue
    return 0.0


async def report_allocation(clients: dict, timeout_seconds: float = 45) -> list[str]:
    """Log the spread of funds per exchange and what is missing. Returns the problems."""
    async def read(ex, client):
        balance = await asyncio.wait_for(client.fetch_balance(), timeout=timeout_seconds)
        held = _free(balance)
        values = {}
        for asset, amount in held.items():
            values[asset] = await _value_in_usdt(client, asset, amount)
        return ex, held, values

    results = await asyncio.gather(*(read(e, c) for e, c in clients.items()), return_exceptions=True)
    holdings, values = {}, {}
    for item in results:
        if isinstance(item, Exception):
            continue
        ex, held, val = item
        holdings[ex], values[ex] = held, val
    if not holdings:
        return []
    lines, problems = analyse(holdings, values)
    logger.info("Repartition de ton argent (montants libres, en equivalent USDT) :\n%s", "\n".join(lines))
    if problems:
        for p in problems:
            logger.warning("Repartition : %s", p)
        logger.warning(
            "Regle : sur CHAQUE exchange, moitie en USDT et moitie dans les memes cryptos "
            "(voir GUIDE.md, « Comment repartir ton argent »)."
        )
    else:
        logger.info("Repartition OK : USDT et cryptos presents sur chaque exchange.")
    return problems
