"""Guard that the wizard's generated config.yaml is always loadable.

This is the seam most likely to break silently: if someone changes the
config template or the loader's required fields, this test fails instead of
the user discovering it when the bot won't start.
"""
import pytest

import setup_wizard
from bot.config import load_config
from setup_wizard import parse_exchange_selection, parse_pair_selection


def test_pairs_select_by_numbers():
    assert parse_pair_selection("1,2") == ["BTC/USDT", "ETH/USDT"]


def test_pairs_select_by_range():
    assert parse_pair_selection("1-3") == ["BTC/USDT", "ETH/USDT", "SOL/USDT"]


def test_pairs_select_all():
    assert parse_pair_selection("tous") == setup_wizard.POPULAR_PAIRS


def test_pairs_custom_typed():
    assert parse_pair_selection("btc/usdt, sol/usdt") == ["BTC/USDT", "SOL/USDT"]


def test_pairs_custom_invalid_format():
    assert parse_pair_selection("BTCUSDT") is None


def test_pairs_number_out_of_range():
    assert parse_pair_selection("999") is None


def test_pairs_empty_is_none():
    assert parse_pair_selection("") is None


def test_automatic_mode_watches_all_popular_and_auto_focuses(monkeypatch):
    # User picks option "1" (Automatic): universe = all popular pairs, and
    # top_movers is enabled without them having to type "tous" or a number.
    monkeypatch.setattr(setup_wizard, "ask_choice", lambda *a, **k: "1")
    pairs, top_movers = setup_wizard.choose_pairs_and_focus()
    assert pairs == setup_wizard.POPULAR_PAIRS
    assert top_movers == setup_wizard.AUTO_TOP_MOVERS


def test_manual_mode_uses_chosen_pairs(monkeypatch):
    monkeypatch.setattr(setup_wizard, "ask_choice", lambda *a, **k: "2")
    monkeypatch.setattr(setup_wizard, "choose_pairs", lambda: ["BTC/USDT", "ETH/USDT"])
    monkeypatch.setattr(setup_wizard, "choose_top_movers", lambda n: 0)
    pairs, top_movers = setup_wizard.choose_pairs_and_focus()
    assert pairs == ["BTC/USDT", "ETH/USDT"]
    assert top_movers == 0


def test_choose_top_movers_yes_enables_automatic(monkeypatch):
    monkeypatch.setattr(setup_wizard, "ask", lambda *a, **k: "o")
    assert setup_wizard.choose_top_movers(19) == 8  # follows the 8 most volatile


def test_choose_top_movers_no_keeps_all(monkeypatch):
    monkeypatch.setattr(setup_wizard, "ask", lambda *a, **k: "n")
    assert setup_wizard.choose_top_movers(19) == 0


def test_choose_top_movers_skips_when_few_pairs():
    # 3 or fewer pairs: nothing to narrow, no question asked.
    assert setup_wizard.choose_top_movers(3) == 0


def test_read_secret_visible_input_when_not_a_tty(monkeypatch):
    # No real console (e.g. raw Git Bash/mintty) -> visible input, no getpass.
    monkeypatch.setattr(setup_wizard, "_masked_input_supported", lambda: False)
    monkeypatch.setattr("builtins.input", lambda prompt="": "  mykey  ")
    monkeypatch.setattr(
        setup_wizard.getpass, "getpass", lambda *a, **k: (_ for _ in ()).throw(AssertionError("getpass used"))
    )
    assert setup_wizard.read_secret("Cle : ") == "mykey"


def test_read_secret_masked_input_on_a_tty(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_masked_input_supported", lambda: True)
    monkeypatch.setattr(setup_wizard.getpass, "getpass", lambda *a, **k: "  secret  ")
    assert setup_wizard.read_secret("Cle : ") == "secret"


def test_read_secret_falls_back_to_input_if_getpass_fails(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_masked_input_supported", lambda: True)
    monkeypatch.setattr(
        setup_wizard.getpass, "getpass", lambda *a, **k: (_ for _ in ()).throw(OSError("no tty"))
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "typed")
    assert setup_wizard.read_secret("Cle : ") == "typed"


def test_live_confirmation_accepts_activer_variants():
    from setup_wizard import is_live_confirmation

    # Plain, with copied quotes, with spaces, lowercase — all mean "go live".
    assert is_live_confirmation("ACTIVER")
    assert is_live_confirmation("'ACTIVER'")
    assert is_live_confirmation('"ACTIVER"')
    assert is_live_confirmation("  activer  ")


def test_live_confirmation_rejects_anything_else():
    from setup_wizard import is_live_confirmation

    # Anything that isn't clearly ACTIVER stays in safe demo mode.
    assert not is_live_confirmation("")
    assert not is_live_confirmation("oui")
    assert not is_live_confirmation("active")
    assert not is_live_confirmation("y")


def test_default_pairs_are_valid_and_broad():
    # More than just BTC/ETH, and all well-formed.
    assert len(setup_wizard.DEFAULT_PAIRS) >= 3
    for pair in setup_wizard.DEFAULT_PAIRS:
        assert len(pair.split("/")) == 2


def test_select_multiple_by_comma():
    assert parse_exchange_selection("1,2") == ["binance", "kraken"]


def test_select_by_range():
    assert parse_exchange_selection("1-3") == ["binance", "kraken", "coinbase"]


def test_select_all_keyword():
    all_ids = [eid for eid, _ in setup_wizard.SUPPORTED_EXCHANGES]
    result = parse_exchange_selection("tous")
    assert result == all_ids
    assert parse_exchange_selection("all") == result


def test_all_supported_exchanges_are_valid_ccxt_ids():
    import ccxt.pro as ccxtpro

    available = set(ccxtpro.exchanges)
    for eid, _ in setup_wizard.SUPPORTED_EXCHANGES:
        assert eid in available, f"{eid} is not a valid ccxt.pro exchange id"
        assert getattr(ccxtpro, eid)().has.get("watchTicker"), f"{eid} lacks watchTicker"


def test_select_dedupes_and_keeps_order():
    assert parse_exchange_selection("2,1,2") == ["kraken", "binance"]


def test_select_rejects_fewer_than_two():
    assert parse_exchange_selection("1") is None


def test_select_rejects_out_of_range():
    assert parse_exchange_selection("1,99") is None


def test_select_rejects_garbage():
    assert parse_exchange_selection("abc") is None


def test_generated_config_loads_back(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_config(
        dry_run=True,
        exchanges=["binance", "kraken"],
        pairs=["BTC/USDT", "ETH/USDT"],
        max_trade_size_quote=250.0,
    )
    config = load_config(tmp_path / "config.yaml")
    assert config.dry_run is True
    assert config.exchanges == ["binance", "kraken"]
    assert config.pairs == ["BTC/USDT", "ETH/USDT"]
    assert config.max_trade_size_quote == 250.0
    # The timeout field added for slow connections must survive the round-trip.
    assert config.request_timeout_seconds == 60


def test_generated_config_live_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_config(
        dry_run=False,
        exchanges=["binance", "coinbase"],
        pairs=["BTC/USDT"],
        max_trade_size_quote=50.0,
    )
    config = load_config(tmp_path / "config.yaml")
    assert config.dry_run is False


def _read_env(path):
    from dotenv import dotenv_values

    return dotenv_values(path, interpolate=False)


def test_write_env_round_trips_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_env({"binance": ("mykey", "mysecret", "")})
    values = _read_env(tmp_path / ".env")
    assert values["BINANCE_API_KEY"] == "mykey"
    assert values["BINANCE_API_SECRET"] == "mysecret"
    # Binance has no passphrase line.
    assert "PASSPHRASE" not in (tmp_path / ".env").read_text()


def test_write_env_writes_passphrase_for_kucoin(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_env({"kucoin": ("k", "s", "myphrase")})
    values = _read_env(tmp_path / ".env")
    assert values["KUCOIN_API_KEY"] == "k"
    assert values["KUCOIN_API_SECRET"] == "s"
    assert values["KUCOIN_API_PASSPHRASE"] == "myphrase"


def test_write_env_accepts_legacy_two_tuple(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_env({"binance": ("k", "s")})  # old 2-tuple still works
    assert _read_env(tmp_path / ".env")["BINANCE_API_KEY"] == "k"


@pytest.mark.parametrize(
    "passphrase",
    ["abc #1", "it's", "back\\slash", "${HOME}x", "p@ss$word!", '"quoted', "\u00e9\u20ac"],
)
def test_write_env_keeps_special_characters_exactly(tmp_path, monkeypatch, passphrase):
    # Unquoted, python-dotenv would cut "abc #1" to "abc" and the exchange
    # would reject the passphrase.
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    setup_wizard.write_env({"kucoin": ("k", "s", passphrase)})
    assert _read_env(tmp_path / ".env")["KUCOIN_API_PASSPHRASE"] == passphrase


def test_read_secret_refuses_ctrl_v_character_and_asks_again(monkeypatch, capsys):
    # In Git Bash, Ctrl+V does not paste: it types the invisible \x16.
    answers = iter(["\x16", "realkey"])
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: next(answers))
    monkeypatch.setattr(setup_wizard, "read_clipboard", lambda: "")  # clipboard unreadable
    assert setup_wizard.read_secret("Cle : ") == "realkey"
    out = capsys.readouterr().out
    assert "Caractere invisible" in out
    assert "Ctrl+V" in out
    assert "recu (7 caracteres)" in out


def test_read_secret_drops_zero_width_characters(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: "\ufeffab\u200bc ")
    assert setup_wizard.read_secret("Cle : ") == "abc"


def test_read_secret_empty_skips_without_count(monkeypatch, capsys):
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: "")
    assert setup_wizard.read_secret("Cle : ") == ""
    assert "recu" not in capsys.readouterr().out


def test_corrupted_env_entries_found(tmp_path):
    env = tmp_path / ".env"
    env.write_text("KUCOIN_API_KEY=\x16\nKUCOIN_API_SECRET=ok\nKRAKEN_API_KEY=fine\n")
    assert setup_wizard.corrupted_env_entries(env) == ["KUCOIN_API_KEY"]


def test_wizard_suggests_replacing_a_corrupted_env(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    (tmp_path / ".env").write_text("KUCOIN_API_KEY=\x16\n")
    defaults = []

    def fake_ask(prompt, default=None):
        defaults.append(default)
        return "n"  # keep it: the wizard stops right there

    monkeypatch.setattr(setup_wizard, "ask", fake_ask)
    setup_wizard.main()
    assert defaults == ["o"]
    assert "KUCOIN_API_KEY" in capsys.readouterr().out


def test_wizard_keeps_a_healthy_env_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_wizard, "ROOT_DIR", tmp_path)
    (tmp_path / ".env").write_text("KUCOIN_API_KEY='good'\n")
    defaults = []
    monkeypatch.setattr(setup_wizard, "ask", lambda prompt, default=None: defaults.append(default) or "n")
    setup_wizard.main()
    assert defaults == ["n"]


def test_ctrl_v_reads_the_key_from_the_clipboard(monkeypatch, capsys):
    # Git Bash turns Ctrl+V into \x16: the wizard pastes the clipboard itself.
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: "\x16")
    monkeypatch.setattr(setup_wizard, "read_clipboard", lambda: "6501abcdef0123456789abcd\r\n")
    assert setup_wizard.read_secret("Cle : ") == "6501abcdef0123456789abcd"
    assert "presse-papiers" in capsys.readouterr().out


def test_clipboard_with_garbage_is_not_used(monkeypatch):
    answers = iter(["\x16", "typedkey"])
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: next(answers))
    monkeypatch.setattr(setup_wizard, "read_clipboard", lambda: "line1\nline2")
    assert setup_wizard.read_secret("Cle : ") == "typedkey"


def test_api_key_preview_shows_start_and_end_only(monkeypatch, capsys):
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: "6501abcdef0123456789wxyz")
    setup_wizard.read_secret("Cle : ", show_preview=True)
    out = capsys.readouterr().out
    assert "recu (24 caracteres) : 6501...wxyz" in out
    assert "abcdef0123456789" not in out


def test_refused_keys_are_asked_again(monkeypatch):
    typed = iter(["badkey", "badsecret", "badpass", "goodkey", "goodsecret", "goodpass"])
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: next(typed))
    verdicts = iter([False, True])
    tested = []

    def fake_verify(eid, label, key, secret, passphrase):
        tested.append(key)
        return next(verdicts)

    monkeypatch.setattr(setup_wizard, "verify_keys_now", fake_verify)
    monkeypatch.setattr(setup_wizard, "ask", lambda prompt, default=None: "o")
    keys = setup_wizard.collect_api_keys(["kucoin"])
    assert tested == ["badkey", "goodkey"]
    assert keys["kucoin"] == ("goodkey", "goodsecret", "goodpass")


def test_refused_keys_can_be_kept_on_purpose(monkeypatch):
    typed = iter(["k", "s"])
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: next(typed))
    monkeypatch.setattr(setup_wizard, "verify_keys_now", lambda *a: False)
    monkeypatch.setattr(setup_wizard, "ask", lambda prompt, default=None: "n")
    assert setup_wizard.collect_api_keys(["kraken"])["kraken"] == ("k", "s", "")


def test_skipped_exchange_is_not_tested(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_read_secret_once", lambda prompt: "")
    monkeypatch.setattr(
        setup_wizard, "verify_keys_now", lambda *a: (_ for _ in ()).throw(AssertionError("tested"))
    )
    assert setup_wizard.collect_api_keys(["kraken"])["kraken"] == ("", "", "")


def test_network_hiccup_during_test_does_not_block_setup(monkeypatch):
    import bot.key_check as key_check
    from bot.diagnostics import NETWORK

    async def fake_check(*a, **k):
        return key_check.KeyCheck("kraken", False, NETWORK, "reseau lent")

    monkeypatch.setattr(key_check, "check_keys", fake_check)
    assert setup_wizard.verify_keys_now("kraken", "Kraken", "k", "s", "") is True


def test_refused_verdict_from_exchange(monkeypatch, capsys):
    import bot.key_check as key_check
    from bot.diagnostics import AUTH

    async def fake_check(*a, **k):
        return key_check.KeyCheck("kucoin", False, AUTH, "passphrase invalide")

    monkeypatch.setattr(key_check, "check_keys", fake_check)
    assert setup_wizard.verify_keys_now("kucoin", "KuCoin", "k", "s", "p") is False
    assert "passphrase invalide" in capsys.readouterr().out
