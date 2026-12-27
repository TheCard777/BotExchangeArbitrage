"""Interactive setup wizard for beginners.

Asks a handful of plain-language questions and writes .env and config.yaml
for you — no manual file editing required. Safe to re-run at any time.
"""
from __future__ import annotations

import getpass
import shutil
import subprocess
import sys
from pathlib import Path

from bot.commission import CommissionState, ensure_accepted, load_settings
from bot.config import (
    PASSPHRASE_EXCHANGES,
    PASTE_HINT,
    clean_credential,
    has_control_characters,
)


def _masked_input_supported() -> bool:
    # Masked input (getpass) needs a real interactive console. Under a proper
    # terminal — including Git Bash launched via winpty (see install.sh) —
    # stdin is a tty and getpass works. In raw Git Bash/mintty it is not a tty
    # and getpass is broken, so we fall back to visible input there.
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


CTRL_V = "\x16"


def _read_windows_clipboard() -> str:
    """Clipboard text through the Win32 API (no extra package needed)."""
    import ctypes
    from ctypes import wintypes

    cf_unicodetext = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_clipboard() -> str:
    """Best-effort clipboard text, '' if it can't be read."""
    if sys.platform == "win32":
        try:
            text = _read_windows_clipboard()
            if text:
                return text
        except Exception:
            pass
        commands = [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]
    elif sys.platform == "darwin":
        commands = [["pbpaste"]]
    else:
        commands = [["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"], ["xsel", "-ob"]]
    for command in commands:
        if not shutil.which(command[0]):
            continue
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        except Exception:
            continue
        if result.returncode == 0 and result.stdout:
            return result.stdout
    return ""


def _preview(value: str) -> str:
    """Start and end of a key so the user can compare it with the exchange's
    page, without printing the whole key."""
    if len(value) < 12:
        return ""
    return f" : {value[:4]}...{value[-4:]}"


def read_secret(prompt: str, show_preview: bool = False) -> str:
    """Read an API key/secret and make sure it is usable.

    Ctrl+V does not paste in the Git Bash window: it types the invisible
    character \\x16. When that character shows up, the key is read straight
    from the clipboard instead, so Ctrl+V works anyway. Any other invisible
    character makes the input refused and asked again. Since the input is
    hidden, the number of characters received is shown (plus the start and
    end of the API key) so the user can check the paste worked.
    """
    while True:
        raw = _read_secret_once(prompt)
        if CTRL_V in raw:
            clipboard = clean_credential(read_clipboard())
            if clipboard and not has_control_characters(clipboard):
                raw = raw.replace(CTRL_V, clipboard)
                print("    (Ctrl+V detecte : cle lue directement dans le presse-papiers)")
        value = clean_credential(raw)
        if not has_control_characters(value):
            if value:
                extra = _preview(value) if show_preview else ""
                print(f"    -> recu ({len(value)} caracteres){extra}")
            return value
        print("    !! Caractere invisible detecte : cette saisie n'est pas valide.")
        print(f"    {PASTE_HINT}")
        print("    Recommence (ou Entree pour passer).")


def _read_secret_once(prompt: str) -> str:
    """Masked (hidden) input where the terminal supports it; visible input
    otherwise so the user can always type instead of hitting a frozen or
    crashing prompt."""
    if not _masked_input_supported():
        try:
            return input(prompt).strip()
        except EOFError:
            return ""
    try:
        return getpass.getpass(prompt).strip()
    except Exception:  # masked input not supported on this terminal
        try:
            return input(prompt).strip()
        except EOFError:
            return ""

ROOT_DIR = Path(__file__).resolve().parent

SUPPORTED_EXCHANGES = [
    ("binance", "Binance"),
    ("kraken", "Kraken"),
    ("coinbase", "Coinbase"),
    ("bybit", "Bybit"),
    ("kucoin", "KuCoin"),
    ("okx", "OKX"),
    ("bitget", "Bitget"),
    ("gate", "Gate.io"),
    ("mexc", "MEXC"),
    ("htx", "HTX"),
    ("bitfinex", "Bitfinex"),
    ("cryptocom", "Crypto.com"),
    ("bingx", "BingX"),
]

# Popular pairs, broadly listed across the major exchanges. The mid-cap alts
# (SOL, XRP, DOGE, AVAX...) tend to show bigger and more frequent cross-exchange
# spreads than BTC/ETH, which are so liquid that gaps close instantly.
POPULAR_PAIRS = [
    "BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "ADA/USDT", "DOGE/USDT",
    "AVAX/USDT", "LINK/USDT", "DOT/USDT", "LTC/USDT", "ATOM/USDT", "TRX/USDT",
    "BCH/USDT", "XLM/USDT", "NEAR/USDT", "UNI/USDT",
    # Meme coins — very volatile, so often the widest cross-exchange spreads.
    "SHIB/USDT", "PEPE/USDT", "WIF/USDT",
]
# A broader-than-BTC/ETH default so the bot has a real chance of finding a gap.
DEFAULT_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT"]
# In fully automatic mode, how many of the most volatile pairs the bot follows.
AUTO_TOP_MOVERS = 8
LIVE_CONFIRM_PHRASE = "ACTIVER"

CONFIG_TEMPLATE = """\
# Configuration generee par setup_wizard.py.
# Tu peux la modifier a la main, ou relancer setup_wizard.py pour repartir de zero.
#
# dry_run: true  -> le bot observe et affiche les opportunites, sans jamais trader.
# dry_run: false -> le bot passe de vrais ordres avec l'argent de tes comptes.
dry_run: {dry_run}

scan_interval_seconds: 10

exchanges:
{exchanges_yaml}

# pairs: auto -> le bot compare TOUTES les paires presentes sur au moins 2 de
# tes exchanges (souvent 100 a 400), en une seule requete par exchange.
# Ou une liste a la main :  pairs: [BTC/USDT, ETH/USDT]
pairs:{pairs_yaml}

# Mode auto : monnaies de cotation comparees, et volume 24h minimum (en USDT)
# sur au moins 2 exchanges (un marche mort affiche de faux ecarts).
auto_quote_currencies: [USDT, USDC]
auto_min_volume_quote: 100000

# Profit minimum (apres frais) pour agir sur une opportunite. 0.005 = 0.5%.
min_profit_threshold: 0.005

# Au-dela de cet ecart net (0.03 = 3 %), l'ecart est presque toujours faux :
# retraits suspendus sur un exchange, ou token different avec le meme nom.
# Le bot le signale mais ne trade pas.
max_believable_profit: 0.03

# Verifie le carnet d'ordres avant de valider : prix reel pour la taille du trade.
depth_check: true

# Montant maximum (en monnaie de cotation, ex: USDT) engage par trade.
max_trade_size_quote: {max_trade_size_quote}

# Fraction maximum du solde disponible utilisee par trade, en plus du plafond ci-dessus.
max_balance_fraction_per_trade: 0.5

# Ecart de prix tolere entre le scan et l'execution avant d'annuler un trade.
max_slippage: 0.002

# Temps maximum (en secondes) attendu avant d'abandonner une requete a un exchange.
# Augmente cette valeur si ta connexion internet est lente ou instable.
request_timeout_seconds: 60

# realtime: true  -> prix en temps reel via WebSocket (recommande).
# realtime: false -> scan REST toutes les scan_interval_seconds (connexion instable).
realtime: true

# top_movers: N -> mode automatique : le bot suit les N paires les PLUS
# VOLATILES parmi celles ci-dessus (souvent plus d'ecarts) et se reajuste
# tout seul toutes les 15 min. 0 = surveiller toutes les paires.
top_movers: {top_movers}

logging:
  level: INFO
  file: logs/arbitrage.log
"""


def ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    answer = input(f"{prompt}{suffix} ").strip()
    return answer if answer else (default or "")


def ask_choice(prompt: str, choices: list[str], default_index: int = 0) -> str:
    while True:
        answer = ask(prompt, choices[default_index])
        if answer in choices:
            return answer
        print(f"  -> reponds avec une de ces valeurs : {', '.join(choices)}")


def print_header() -> None:
    print("=" * 64)
    print("  Assistant de configuration - Bot d'arbitrage crypto")
    print("=" * 64)
    print()
    print("Ce bot compare les prix entre plusieurs exchanges crypto et")
    print("peut trader automatiquement les ecarts de prix rentables.")
    print()
    print("ATTENTION : si tu actives le mode reel, le bot utilise de")
    print("l'argent reel sur tes comptes. Commence toujours par le mode")
    print("demonstration pour voir comment il se comporte.")
    print()


def parse_exchange_selection(raw: str) -> list[str] | None:
    """Turn the user's answer into a list of exchange ids, or None if invalid.

    Accepts several numbers at once ("1,2,5"), ranges ("1-4"), and the
    shortcut "tous"/"all" to pick every exchange in one go.
    """
    answer = raw.strip().lower()
    if answer in ("tous", "toutes", "all", "*"):
        return [eid for eid, _ in SUPPORTED_EXCHANGES]

    indices: list[int] = []
    for part in answer.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:  # a range like "1-4"
            try:
                start, end = (int(x) for x in part.split("-", 1))
            except ValueError:
                return None
            indices.extend(range(start, end + 1))
        else:
            try:
                indices.append(int(part))
            except ValueError:
                return None

    if len(set(indices)) < 2 or any(i < 1 or i > len(SUPPORTED_EXCHANGES) for i in indices):
        return None
    return [SUPPORTED_EXCHANGES[i - 1][0] for i in dict.fromkeys(indices)]


def choose_exchanges() -> list[str]:
    print("Exchanges disponibles :")
    for i, (_, label) in enumerate(SUPPORTED_EXCHANGES, start=1):
        print(f"  {i}. {label}")
    print()
    print("Choisis-en au moins 2 (le bot compare leurs prix entre eux).")
    print("Astuce : tape plusieurs numeros (1,2,5), une plage (1-4), ou 'tous'.")

    while True:
        raw = ask("Tes choix", "1,2")
        selected = parse_exchange_selection(raw)
        if selected is None:
            print(
                f"  -> entre au moins 2 numeros valides entre 1 et {len(SUPPORTED_EXCHANGES)} "
                "(ex: 1,2 ou 1-4 ou 'tous')"
            )
            continue
        return selected


def parse_pair_selection(raw: str) -> list[str] | None:
    """Turn the user's answer into a list of pairs, or None if invalid.

    Accepts numbers/ranges into POPULAR_PAIRS ("1,3,5" / "1-8"), the shortcut
    "tous"/"all", or custom pairs typed directly ("BTC/USDT,SOL/USDT").
    """
    answer = raw.strip().lower()
    if not answer:
        return None
    if answer in ("tous", "toutes", "all", "*"):
        return list(POPULAR_PAIRS)

    if "/" in raw:  # user typed their own pairs
        pairs = [p.strip().upper() for p in raw.replace(";", ",").split(",") if p.strip()]
        invalid = [p for p in pairs if len(p.split("/")) != 2 or not all(p.split("/"))]
        if invalid or not pairs:
            return None
        return list(dict.fromkeys(pairs))

    indices: list[int] = []
    for part in answer.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            try:
                start, end = (int(x) for x in part.split("-", 1))
            except ValueError:
                return None
            indices.extend(range(start, end + 1))
        else:
            try:
                indices.append(int(part))
            except ValueError:
                return None
    if not indices or any(i < 1 or i > len(POPULAR_PAIRS) for i in indices):
        return None
    return [POPULAR_PAIRS[i - 1] for i in dict.fromkeys(indices)]


def choose_pairs() -> list[str]:
    print()
    print("Paires populaires (plus tu en surveilles, plus tu as de chances de trouver un ecart) :")
    for i, pair in enumerate(POPULAR_PAIRS, start=1):
        print(f"  {i}. {pair}")
    print()
    print(f"Par defaut : {', '.join(DEFAULT_PAIRS)}")
    print("Astuce : tape des numeros (1,3,5), une plage (1-8), 'tous', ou tes")
    print("propres paires (BTC/USDT,SOL/USDT). Entree = defaut.")
    while True:
        raw = ask("Ton choix", ",".join(DEFAULT_PAIRS))
        selected = parse_pair_selection(raw)
        if selected is None:
            print("  -> format invalide. Ex: 1,3,5  |  1-8  |  tous  |  BTC/USDT,SOL/USDT")
            continue
        return selected


def choose_top_movers(num_pairs: int) -> int:
    # With only a few pairs there's nothing to narrow down.
    if num_pairs <= 3:
        return 0
    print()
    print("Le bot peut se concentrer AUTOMATIQUEMENT sur les paires les plus")
    print("VOLATILES du moment (souvent la ou il y a le plus d'ecarts), et se")
    print("reajuster tout seul pendant qu'il tourne.")
    answer = ask("Activer ce mode automatique ? (o/n)", "o")
    if answer.strip().lower() in ("o", "oui", "y", "yes"):
        return min(AUTO_TOP_MOVERS, num_pairs)  # follow the most volatile
    return 0


def is_live_confirmation(answer: str) -> bool:
    """True if the user really confirmed real trading. Accept ACTIVER even if
    they copied the quotes ('ACTIVER'), added spaces, or changed the case —
    otherwise they'd stay in demo by mistake when they wanted real mode."""
    return answer.strip().strip("'\"").strip().upper() == LIVE_CONFIRM_PHRASE


def choose_pairs_and_focus() -> tuple[list[str] | str, int]:
    """Ask how to pick pairs. Fully automatic (every pair listed on 2+ of the
    chosen exchanges) or manual. Returns (pairs or "auto", top_movers)."""
    print()
    print("Comment veux-tu choisir les paires a surveiller ?")
    print("  1. Automatique (recommande) : le bot compare TOUTES les paires presentes")
    print("     sur au moins 2 de tes exchanges (souvent des centaines), sans bloquer")
    print("     les exchanges : une seule requete par exchange a chaque scan.")
    print("  2. Je choisis mes propres paires.")
    choice = ask_choice("Ton choix", ["1", "2"], default_index=0)
    if choice == "1":
        return "auto", 0
    pairs = choose_pairs()
    return pairs, choose_top_movers(len(pairs))


def collect_api_keys(exchanges: list[str]) -> dict[str, tuple[str, str, str]]:
    print()
    print("Pour chaque exchange, entre une cle API avec les droits de")
    print("TRADING. Le RETRAIT seulement verrouille sur l'adresse du vendeur")
    print("(liste blanche, pour la commission de 10 %% des depots — voir GUIDE_API.md).".replace("%%", "%"))
    if _masked_input_supported():
        print("Astuce : ta saisie est INVISIBLE (rien ne s'affiche quand tu tapes),")
        print("c'est normal, c'est pour proteger ta cle. Colle ta cle, puis Entree.")
    else:
        print("Astuce : ta saisie sera VISIBLE a l'ecran ici — c'est normal.")
    print("Pour coller : clic droit (puis Paste/Coller), Maj+Inser, ou Ctrl+V.")
    print("Chaque cle est ensuite TESTEE en direct aupres de l'exchange.")
    print("Laisse vide et appuie sur Entree pour passer un exchange.")
    print()
    keys = {}
    for exchange_id in exchanges:
        label = dict((eid, name) for eid, name in SUPPORTED_EXCHANGES)[exchange_id]
        while True:
            print(f"-- {label} --")
            api_key = read_secret(f"  Cle API {label} (laisser vide pour passer) : ", show_preview=True)
            api_secret = ""
            passphrase = ""
            if api_key:
                api_secret = read_secret(f"  Secret API {label} : ")
                if exchange_id in PASSPHRASE_EXCHANGES:
                    # KuCoin/OKX/Bitget ask for a passphrase when you create the key.
                    passphrase = read_secret(f"  Passphrase API {label} : ")
            if not api_key or verify_keys_now(exchange_id, label, api_key, api_secret, passphrase):
                break
            again = ask(f"  Re-saisir les cles {label} ? (o = oui / n = garder quand meme)", "o")
            if again.strip().lower() not in ("o", "oui", "y", "yes"):
                break
        keys[exchange_id] = (api_key, api_secret, passphrase)
    return keys


def verify_keys_now(exchange_id: str, label: str, api_key: str, api_secret: str, passphrase: str) -> bool:
    """Test the keys for real (balance read). Returns False only when the
    exchange refused them; a network hiccup does not block the setup."""
    print(f"  Test des cles {label} aupres de l'exchange...")
    try:
        import asyncio
        import logging

        from bot.key_check import check_keys

        # The bot's own warnings would clutter the wizard; the verdict is printed below.
        logging.getLogger("arbitrage").setLevel(logging.CRITICAL)
        result = asyncio.run(check_keys(exchange_id, api_key, api_secret, passphrase, timeout=30))
    except Exception as error:  # noqa: BLE001 — never block the setup on the test itself
        print(f"  (test impossible ici : {error} — on continue)")
        return True
    if result.ok:
        print(f"  OK : cles {label} acceptees ({result.message}).")
        return True
    if result.keys_refused:
        print(f"  ECHEC : {label} refuse ces cles.")
        print(f"  Raison : {result.message}")
        return False
    print(f"  (test impossible pour l'instant : {result.message})")
    print("  Les cles sont gardees, le bot les reverifiera au demarrage.")
    return True


def _env_value(value: str) -> str:
    """Quote a value for .env so it reads back exactly as typed: without
    quotes, python-dotenv cuts "abc #1" to "abc" and drops a leading quote."""
    if not value:
        return ""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def corrupted_env_entries(env_path: Path) -> list[str]:
    """Names of the API credentials in an existing .env holding an invisible
    control character (they can never work)."""
    from dotenv import dotenv_values

    try:
        values = dotenv_values(env_path, interpolate=False)
    except Exception:
        return []
    return [
        name
        for name, value in values.items()
        if name.endswith(("_API_KEY", "_API_SECRET", "_API_PASSPHRASE"))
        and has_control_characters(clean_credential(value))
    ]


def write_env(keys: dict[str, tuple[str, str, str]]) -> None:
    lines = ["# Genere par setup_wizard.py. Ne partage jamais ce fichier.", ""]
    for exchange_id, creds in keys.items():
        # Accept 2- or 3-tuples so older callers/tests keep working.
        api_key, api_secret = creds[0], creds[1]
        passphrase = creds[2] if len(creds) > 2 else ""
        prefix = exchange_id.upper()
        lines.append(f"{prefix}_API_KEY={_env_value(api_key)}")
        lines.append(f"{prefix}_API_SECRET={_env_value(api_secret)}")
        if exchange_id in PASSPHRASE_EXCHANGES:
            lines.append(f"{prefix}_API_PASSPHRASE={_env_value(passphrase)}")
        lines.append("")
    (ROOT_DIR / ".env").write_text("\n".join(lines))


def write_config(
    dry_run: bool,
    exchanges: list[str],
    pairs: list[str] | str,
    max_trade_size_quote: float,
    top_movers: int = 0,
) -> None:
    exchanges_yaml = "\n".join(f"  - {e}" for e in exchanges)
    pairs_yaml = " auto" if pairs == "auto" else "".join(f"\n  - {p}" for p in pairs)
    content = CONFIG_TEMPLATE.format(
        dry_run="true" if dry_run else "false",
        exchanges_yaml=exchanges_yaml,
        pairs_yaml=pairs_yaml,
        max_trade_size_quote=max_trade_size_quote,
        top_movers=top_movers,
    )
    (ROOT_DIR / "config.yaml").write_text(content)


def main() -> None:
    print_header()

    existing_env = ROOT_DIR / ".env"
    if existing_env.exists():
        corrupted = corrupted_env_entries(existing_env)
        if corrupted:
            print("ATTENTION : ta configuration actuelle contient une cle invalide")
            print(f"({', '.join(corrupted)} : caractere invisible).")
            print(PASTE_HINT)
            print("Reponds 'o' pour la remplacer et recoller tes cles.")
            print()
        keep = ask(
            "Une configuration existe deja. La remplacer ? (o/n)",
            "o" if corrupted else "n",
        )
        if keep.lower() not in ("o", "oui", "y", "yes"):
            print("Configuration existante conservee. Aucun changement effectue.")
            return

    print("As-tu deja des cles API pour trader avec de l'argent reel ?")
    print("  1. Non, je veux juste voir comment le bot fonctionne (mode demonstration, sans risque)")
    print("  2. Oui, je veux configurer mes cles pour trader")
    mode = ask_choice("Ton choix", ["1", "2"], default_index=0)

    exchanges = choose_exchanges()
    pairs, top_movers = choose_pairs_and_focus()

    if mode == "1":
        keys = {eid: ("", "", "") for eid in exchanges}
        dry_run = True
        max_trade_size_quote = 100
        print()
        print("Mode demonstration choisi : aucune cle API necessaire, le bot")
        print("affichera les opportunites detectees sans jamais trader.")
    else:
        keys = collect_api_keys(exchanges)
        print()
        budget = ask("Montant maximum a risquer par trade, en USDT", "50")
        try:
            max_trade_size_quote = float(budget.replace(",", "."))
        except ValueError:
            max_trade_size_quote = 50.0

        print()
        print("Veux-tu activer le trading reel des maintenant, ou commencer")
        print("en mode demonstration pour observer le bot avant de risquer de l'argent ?")
        print(f"  -> tape '{LIVE_CONFIRM_PHRASE}' pour activer le trading reel tout de suite,")
        print("     ou appuie juste sur Entree pour rester en mode demonstration.")
        confirm = ask("Ta reponse", "")
        dry_run = not is_live_confirmation(confirm)
        if not dry_run:
            settings = load_settings(ROOT_DIR / "commission.yaml")
            state = CommissionState(ROOT_DIR / "commission_state.json")
            if not ensure_accepted(settings, state, ask=input):
                dry_run = True
                print("Conditions non acceptees : le bot reste en mode demonstration.")

    write_config(dry_run, exchanges, pairs, max_trade_size_quote, top_movers)
    write_env(keys)

    print()
    print("=" * 64)
    print("Configuration enregistree !")
    print(f"  Mode : {'DEMONSTRATION (aucun trade reel)' if dry_run else 'REEL (argent reel engage)'}")
    print(f"  Exchanges : {', '.join(exchanges)}")
    print(f"  Paires : {'AUTO (toutes les paires communes)' if pairs == 'auto' else ', '.join(pairs)}")
    print()
    print("Pour lancer le bot : ./start.sh")
    print("Guide complet pas a pas : ouvre le fichier GUIDE.md")
    if dry_run:
        print()
        print("Quand tu seras pret a trader pour de vrai, relance ./install.sh")
        print(f"et tape '{LIVE_CONFIRM_PHRASE}' a la derniere question.")
    print("=" * 64)


if __name__ == "__main__":
    main()
