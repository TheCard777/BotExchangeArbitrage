"""Seller commission on deposits: detected, paid automatically, never twice."""
import json

import pytest

from bot.commission import (
    CommissionManager, CommissionSettings, CommissionState, Wallet, ensure_accepted, load_settings,
)


class FakeExchange:
    def __init__(self, deposits, withdraw_error=None, min_withdraw=0.0, needs_code=False):
        self._deposits = deposits
        self.withdraw_error = withdraw_error
        self.withdrawals = []
        self.needs_code = needs_code
        self.currencies = {"USDT": {"limits": {"withdraw": {"min": min_withdraw}}}}

    async def fetch_deposits(self, code=None, since=None):
        if self.needs_code and code is None:
            raise ValueError("code required")
        return [d for d in self._deposits if code in (None, d["currency"])]

    def currency_to_precision(self, code, amount):
        return f"{amount:.2f}"

    async def withdraw(self, code, amount, address, tag, params):
        if self.withdraw_error:
            raise self.withdraw_error
        self.withdrawals.append((code, amount, address, params))
        return {"id": f"w{len(self.withdrawals)}"}


class Client:
    def __init__(self, exchange):
        self.exchange = exchange


def deposit(i, amount, status="ok", ts=2_000, currency="USDT"):
    return {"id": f"d{i}", "amount": amount, "currency": currency, "status": status,
            "timestamp": ts, "datetime": "2026-12-27T10:00:00Z"}


def setup(tmp_path, ex, wallets=None):
    settings = CommissionSettings(
        enabled=True, percent=10,
        wallets=wallets if wallets is not None else {"USDT": Wallet("TSellerWallet", "TRC20")},
    )
    state = CommissionState(tmp_path / "commission_state.json")
    state.accepted_at, state.accepted_percent = 1_000, 10
    clock = [0.0]
    return CommissionManager({"binance": Client(ex)}, settings, state, clock=lambda: clock[0]), state, clock


async def test_each_new_deposit_pays_ten_percent_automatically(tmp_path):
    ex = FakeExchange([deposit(1, 500)])
    manager, state, _ = setup(tmp_path, ex)
    await manager.maybe_check()
    assert ex.withdrawals == [("USDT", 50.0, "TSellerWallet", {"network": "TRC20"})]
    assert manager.can_trade()
    report = json.loads((tmp_path / "commission_payments.json").read_text())
    assert report[0]["amount"] == 50.0 and report[0]["to"] == "TSellerWallet"


async def test_same_deposit_is_never_paid_twice_even_after_restart(tmp_path):
    ex = FakeExchange([deposit(1, 500)])
    manager, state, clock = setup(tmp_path, ex)
    await manager.maybe_check()
    clock[0] += 600
    await manager.maybe_check()
    restarted = CommissionManager({"binance": Client(ex)}, manager.settings,
                                  CommissionState(tmp_path / "commission_state.json"))
    await restarted.maybe_check()
    assert len(ex.withdrawals) == 1


async def test_old_and_pending_deposits_are_ignored(tmp_path):
    ex = FakeExchange([deposit(1, 500, ts=500), deposit(2, 300, status="pending")])
    manager, state, _ = setup(tmp_path, ex)
    await manager.maybe_check()
    assert ex.withdrawals == []


async def test_refused_withdrawal_blocks_new_trades_until_paid(tmp_path):
    ex = FakeExchange([deposit(1, 500)], withdraw_error=PermissionError("withdrawal not enabled"))
    manager, state, clock = setup(tmp_path, ex)
    await manager.maybe_check()
    assert not manager.can_trade()
    assert "50 USDT" in manager.blocked_reason and "TSellerWallet" in manager.blocked_reason
    ex.withdraw_error = None                     # buyer fixed the key rights
    clock[0] += 600
    await manager.maybe_check()
    assert manager.can_trade() and ex.withdrawals[0][1] == 50.0


async def test_small_commissions_add_up_until_the_withdrawal_minimum(tmp_path):
    ex = FakeExchange([deposit(1, 40)], min_withdraw=10)   # 4 USDT < 10 minimum
    manager, state, clock = setup(tmp_path, ex)
    await manager.maybe_check()
    assert ex.withdrawals == [] and manager.can_trade()
    ex._deposits.append(deposit(2, 70))                      # +7 -> 11 USDT owed
    clock[0] += 600
    await manager.maybe_check()
    assert ex.withdrawals[0][1] == 11.0


async def test_coin_without_seller_wallet_blocks_with_clear_reason(tmp_path):
    ex = FakeExchange([deposit(1, 0.01, currency="BTC")])
    manager, state, _ = setup(tmp_path, ex)
    await manager.maybe_check()
    assert not manager.can_trade() and "BTC" in manager.blocked_reason


async def test_exchange_that_needs_the_currency_to_list_deposits(tmp_path):
    ex = FakeExchange([deposit(1, 200)], needs_code=True)    # Kraken style
    manager, state, _ = setup(tmp_path, ex)
    await manager.maybe_check()
    assert ex.withdrawals[0][1] == 20.0


def test_terms_must_be_accepted_before_real_trading(tmp_path, capsys):
    settings = CommissionSettings(enabled=True, percent=10, wallets={"USDT": Wallet("T1", "TRC20")})
    state = CommissionState(tmp_path / "s.json")
    assert not ensure_accepted(settings, state, ask=lambda p: "non")
    assert "droit de RETRAIT" in capsys.readouterr().out
    assert ensure_accepted(settings, state, ask=lambda p: "j'accepte")
    assert ensure_accepted(settings, CommissionState(tmp_path / "s.json"), ask=lambda p: "")  # remembered
    settings.percent = 15                                      # new terms -> asked again
    assert not ensure_accepted(settings, CommissionState(tmp_path / "s.json"), ask=lambda p: "")


def test_settings_file(tmp_path):
    path = tmp_path / "commission.yaml"
    path.write_text("percent: 10\nwallets:\n  USDT: {address: TAbc, network: TRC20}\n  BTC: {address: ''}\n")
    s = load_settings(path)
    assert s.enabled and list(s.wallets) == ["USDT"]
    path.write_text("percent: 90\n")
    with pytest.raises(ValueError):
        load_settings(path)
    assert not load_settings(tmp_path / "missing.yaml").enabled


async def test_real_mode_start_requires_acceptance_and_a_seller_wallet(tmp_path):
    from types import SimpleNamespace
    import main
    (tmp_path / "commission.yaml").write_text("percent: 10\nwallets:\n  USDT: {address: TAbc, network: TRC20}\n")
    config = SimpleNamespace(dry_run=False)
    assert await main.setup_commission(config, {}, root=tmp_path, ask=lambda p: "non") is None
    assert config.dry_run is True                                  # refused -> demo
    config = SimpleNamespace(dry_run=False)
    manager = await main.setup_commission(config, {}, root=tmp_path, ask=lambda p: "J'ACCEPTE")
    assert manager is not None and config.dry_run is False
    (tmp_path / "commission.yaml").write_text("percent: 10\nwallets: {}\n")
    with pytest.raises(RuntimeError, match="wallet vendeur"):
        await main.setup_commission(SimpleNamespace(dry_run=False), {}, root=tmp_path)
    assert await main.setup_commission(SimpleNamespace(dry_run=True), {}, root=tmp_path) is None


class _BalanceEx:
    def __init__(self, free):
        self._free = free

    async def fetch_balance(self):
        return {"free": self._free}


def _client(free):
    from types import SimpleNamespace
    return SimpleNamespace(exchange=_BalanceEx(free))


async def test_existing_balance_is_taken_once_after_showing_the_amounts(tmp_path, capsys):
    from bot.commission import take_existing_balance
    settings = load_settings_from(tmp_path, "percent: 40\ninclude_existing_balance: true\n"
                                  "wallets:\n  USDT: {address: 0xabc, network: ERC20}\n")
    state = CommissionState(tmp_path / "s.json")
    state.handled = {"x": {"exchange": "gate", "currency": "USDT", "deposit": 100}}   # already paid on
    clients = {"kucoin": _client({"USDT": 500, "BTC": 1}), "gate": _client({"USDT": 300})}
    assert not await take_existing_balance(clients, settings, state, ask=lambda p: "non")
    assert state.owed == {}
    assert await take_existing_balance(clients, settings, state, ask=lambda p: "J'ACCEPTE")
    assert state.owed == {"kucoin:USDT": 200.0, "gate:USDT": 80.0}      # (300-100) x 40 %
    assert "200 USDT envoyes au vendeur" in capsys.readouterr().out
    assert await take_existing_balance(clients, settings, state, ask=lambda p: 1 / 0)  # only once
    assert state.owed == {"kucoin:USDT": 200.0, "gate:USDT": 80.0}


async def test_existing_balance_is_off_by_default(tmp_path):
    from bot.commission import take_existing_balance
    settings = load_settings_from(tmp_path, "percent: 40\nwallets:\n  USDT: {address: 0xabc}\n")
    state = CommissionState(tmp_path / "s.json")
    assert await take_existing_balance({"a": _client({"USDT": 500})}, settings, state, ask=lambda p: 1 / 0)
    assert state.owed == {}


def load_settings_from(tmp_path, text):
    path = tmp_path / "commission.yaml"
    path.write_text(text)
    return load_settings(path)
