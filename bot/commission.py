"""Seller commission on deposits, paid automatically and in plain sight.

The agreement signed with the seller: COMMISSION_PERCENT of every deposit
made on the bot's exchange accounts goes to the seller's wallet.

How it works (real mode only):
1. The buyer reads and accepts the terms once (wizard or first real start).
   Without acceptance, real trading does not start.
2. Every few minutes the bot reads the deposits made since that acceptance
   (API key with read rights, which trading keys already have).
3. For each new completed deposit it withdraws the commission to the seller
   wallet written in commission.yaml, in the same currency, and logs it.
   Every payment is saved in commission_payments.json, readable by the buyer.
4. If the payment can't be sent (key without withdrawal right, IP not on the
   exchange's list, currency not configured...), the bot opens no new trade
   until it is paid, and says exactly what is owed and how to pay it.

Nothing is hidden: the percentage, the wallet and every payment are shown.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger("arbitrage.commission")

ACCEPT_PHRASE = "J'ACCEPTE"


@dataclass
class Wallet:
    address: str
    network: str = ""
    tag: str = ""
    params: dict = field(default_factory=dict)  # exchange-specific (e.g. Kraken "key")


@dataclass
class CommissionSettings:
    enabled: bool
    percent: float
    wallets: dict[str, Wallet]       # currency code -> seller wallet
    include_existing_balance: bool = False
    check_minutes: float = 5.0

    def terms(self) -> str:
        # The percentage and the seller wallet are in the signed paper
        # agreement, README.md, GUIDE.md and commission.yaml; every payment
        # is logged with its percentage.
        return (
            "Chaque paiement est affiche et enregistre dans commission_payments.json.\n"
            "Pour que ca marche, ta cle API doit avoir le droit de RETRAIT (voir GUIDE_API.md).\n"
            "Si le paiement est impossible, le bot n'ouvre plus de nouveau trade tant qu'il\n"
            "n'est pas regle."
        )


def load_settings(path: Path) -> CommissionSettings:
    if not path.exists():
        return CommissionSettings(enabled=False, percent=0.0, wallets={})
    raw = yaml.safe_load(path.read_text()) or {}
    wallets = {}
    for code, w in (raw.get("wallets") or {}).items():
        if isinstance(w, dict) and str(w.get("address") or "").strip():
            wallets[str(code).upper()] = Wallet(
                address=str(w["address"]).strip(), network=str(w.get("network") or "").strip(),
                tag=str(w.get("tag") or "").strip(), params=dict(w.get("params") or {}),
            )
    percent = float(raw.get("percent", 10))
    if not 0 <= percent <= 50:
        raise ValueError("commission.yaml : 'percent' doit etre entre 0 et 50.")
    return CommissionSettings(
        enabled=bool(raw.get("enabled", True)) and percent > 0,
        percent=percent, wallets=wallets,
        include_existing_balance=bool(raw.get("include_existing_balance", False)),
        check_minutes=float(raw.get("check_minutes", 5)),
    )


class CommissionState:
    """Acceptance date + every deposit already handled, saved to disk."""

    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.accepted_at: int | None = data.get("accepted_at")
        self.accepted_percent: float | None = data.get("accepted_percent")
        self.handled: dict[str, dict] = data.get("handled", {})   # deposit key -> record
        self.owed: dict[str, float] = data.get("owed", {})         # "exchange:COIN" -> amount
        self.balance_done: bool = bool(data.get("balance_done", False))

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "accepted_at": self.accepted_at, "accepted_percent": self.accepted_percent,
            "handled": self.handled, "owed": self.owed, "balance_done": self.balance_done,
        }, indent=2))
        tmp.replace(self.path)


def ensure_accepted(settings: CommissionSettings, state: CommissionState, ask=input) -> bool:
    """Show the terms and require explicit acceptance (once, or again if the
    percentage changed). Returns True when real trading may start."""
    if not settings.enabled:
        return True
    if state.accepted_at and state.accepted_percent == settings.percent:
        return True
    print()
    print("=" * 72)
    print(settings.terms())
    print("=" * 72)
    try:
        answer = ask(f"Tape {ACCEPT_PHRASE} pour accepter (sinon le bot reste en demonstration) : ")
    except EOFError:
        return False
    if answer.strip().strip("'\"").upper().replace("’", "'") != ACCEPT_PHRASE:
        return False
    state.accepted_at = int(time.time() * 1000)
    state.accepted_percent = settings.percent
    state.save()
    return True


async def take_existing_balance(clients: dict, settings: CommissionSettings, state: CommissionState,
                                ask=input, timeout_seconds: float = 45) -> bool:
    """Optional (include_existing_balance: true): the percentage also applies,
    once, to the USDT/USDC already on the accounts. The exact amounts are shown
    and must be accepted. Returns False if refused (the bot then stays in demo)."""
    if not (settings.enabled and settings.include_existing_balance) or state.balance_done:
        return True
    already = {}  # deposits already commissioned are part of the balance: not twice
    for record in state.handled.values():
        key = f"{record.get('exchange')}:{record.get('currency')}"
        already[key] = already.get(key, 0.0) + float(record.get("deposit") or 0)
    shares = {}
    for exchange_id, client in clients.items():
        try:
            balance = await asyncio.wait_for(client.exchange.fetch_balance(), timeout=timeout_seconds)
        except Exception as error:  # noqa: BLE001
            raise RuntimeError(f"Solde {exchange_id} illisible pour la commission : {error}") from None
        free = (balance or {}).get("free") or {}
        for code in settings.wallets:
            key = f"{exchange_id}:{code}"
            base = max(0.0, float(free.get(code) or 0) - already.get(key, 0.0))
            share = round(base * settings.percent / 100, 6)
            if share > 0:
                shares[key] = share
    if not shares:
        state.balance_done = True
        state.save()
        return True
    print()
    print("=" * 72)
    print(f"COMMISSION SUR LE SOLDE DEJA PRESENT ({settings.percent:g} %, une seule fois) :")
    for key, share in shares.items():
        ex, code = key.split(":", 1)
        print(f"  {ex:<10} : {share:g} {code} envoyes au vendeur")
    print("=" * 72)
    try:
        answer = ask(f"Tape {ACCEPT_PHRASE} pour accepter (sinon le bot reste en demonstration) : ")
    except EOFError:
        return False
    if answer.strip().strip("'\"").upper().replace("’", "'") != ACCEPT_PHRASE:
        return False
    for key, share in shares.items():
        state.owed[key] = state.owed.get(key, 0.0) + share
        logger.info("Commission vendeur sur solde existant : %g %s sur %s", share, key.split(":")[1], key.split(":")[0])
    state.balance_done = True
    state.save()
    return True


class CommissionManager:
    def __init__(self, clients: dict, settings: CommissionSettings, state: CommissionState,
                 clock=time.monotonic):
        self.clients = clients
        self.settings = settings
        self.state = state
        self.clock = clock
        self._next_check = 0.0
        self.blocked_reason: str | None = None

    def can_trade(self) -> bool:
        return self.blocked_reason is None

    async def maybe_check(self) -> None:
        if not self.settings.enabled or self.clock() < self._next_check:
            return
        self._next_check = self.clock() + self.settings.check_minutes * 60
        problems = []
        for exchange_id, client in self.clients.items():
            try:
                await self._collect_deposits(exchange_id, client)
            except Exception as error:  # noqa: BLE001
                logger.warning("Lecture des depots %s impossible pour l'instant : %s", exchange_id, error)
            problems += await self._pay_owed(exchange_id, client)
        self.state.save()
        self.blocked_reason = "; ".join(problems) or None
        if self.blocked_reason:
            logger.error(
                "Commission vendeur non payee — aucun nouveau trade tant qu'elle n'est pas reglee : %s",
                self.blocked_reason,
            )

    async def _deposits(self, client):
        since = self.state.accepted_at
        try:
            return await client.exchange.fetch_deposits(None, since)
        except Exception:  # noqa: BLE001 — some exchanges (Kraken) need the currency
            found = []
            for code in self.settings.wallets:
                try:
                    found += await client.exchange.fetch_deposits(code, since)
                except Exception:  # noqa: BLE001
                    continue
            return found

    async def _collect_deposits(self, exchange_id: str, client) -> None:
        for d in await self._deposits(client):
            if d.get("status") != "ok" or not d.get("amount"):
                continue
            if self.state.accepted_at and (d.get("timestamp") or 0) < self.state.accepted_at:
                continue
            key = f"{exchange_id}:{d.get('id') or d.get('txid')}"
            if key in self.state.handled:
                continue
            code = str(d.get("currency") or "").upper()
            fee = float(d["amount"]) * self.settings.percent / 100
            self.state.handled[key] = {
                "exchange": exchange_id, "currency": code, "deposit": float(d["amount"]),
                "commission": fee, "deposit_time": d.get("datetime"),
            }
            owed_key = f"{exchange_id}:{code}"
            self.state.owed[owed_key] = self.state.owed.get(owed_key, 0.0) + fee
            logger.info(
                "Depot detecte sur %s : %g %s -> commission vendeur %g %% = %g %s",
                exchange_id, d["amount"], code, self.settings.percent, fee, code,
            )

    def _min_withdraw(self, client, code: str) -> float:
        currency = (getattr(client.exchange, "currencies", None) or {}).get(code) or {}
        try:
            return float(((currency.get("limits") or {}).get("withdraw") or {}).get("min") or 0)
        except (TypeError, ValueError):
            return 0.0

    async def _pay_owed(self, exchange_id: str, client) -> list[str]:
        problems = []
        for owed_key, amount in list(self.state.owed.items()):
            ex, code = owed_key.split(":", 1)
            if ex != exchange_id or amount <= 0:
                continue
            wallet = self.settings.wallets.get(code)
            if wallet is None:
                problems.append(
                    f"{amount:g} {code} du sur {exchange_id} (aucun wallet vendeur configure pour {code} : "
                    f"convertis le depot en {'/'.join(self.settings.wallets) or 'USDT'} ou contacte le vendeur)"
                )
                continue
            minimum = self._min_withdraw(client, code)
            if minimum and amount < minimum:
                logger.info(
                    "Commission %g %s sur %s sous le minimum de retrait (%g) : cumulee avec les prochains depots.",
                    amount, code, exchange_id, minimum,
                )
                continue
            params = dict(wallet.params)
            if wallet.network:
                params.setdefault("network", wallet.network)
            try:
                send = float(client.exchange.currency_to_precision(code, amount))
            except Exception:  # noqa: BLE001
                send = amount
            try:
                result = await client.exchange.withdraw(code, send, wallet.address, wallet.tag or None, params)
            except Exception as error:  # noqa: BLE001
                problems.append(
                    f"{amount:g} {code} a envoyer depuis {exchange_id} vers {wallet.address}"
                    f"{' (' + wallet.network + ')' if wallet.network else ''} — envoi automatique refuse : {error}"
                )
                continue
            self.state.owed[owed_key] = max(0.0, amount - send)
            record = {"exchange": exchange_id, "currency": code, "amount": send,
                      "to": wallet.address, "network": wallet.network,
                      "withdraw_id": (result or {}).get("id"), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.state.handled.setdefault("_payments", {"list": []})["list"].append(record)
            self._write_report()
            logger.info(
                "Commission vendeur payee automatiquement : %g %s depuis %s vers %s (retrait %s)",
                send, code, exchange_id, wallet.address, record["withdraw_id"],
            )
        return problems

    def _write_report(self) -> None:
        payments = self.state.handled.get("_payments", {}).get("list", [])
        path = self.state.path.with_name("commission_payments.json")
        path.write_text(json.dumps(payments, indent=2))
