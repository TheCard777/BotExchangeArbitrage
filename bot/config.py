"""Loads config.yaml and .env into a single Config object."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

# Exchanges that require a third credential (an API passphrase) on top of the
# key and secret. Without it, real-mode auth on these exchanges fails.
PASSPHRASE_EXCHANGES = {"kucoin", "okx", "bitget"}

# Zero-width characters and BOMs that copy-paste from a web page or a PDF can
# slip into a key. Never part of a real key, so they are silently dropped.
_INVISIBLE_CHARS_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
# Control characters (code < 32, DEL). The usual culprit is Ctrl+V in the Git
# Bash window: it does NOT paste there, it inserts the character \x16. HTTP
# refuses such a key ("Forbidden control character detected in headers").
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

PASTE_HINT = (
    "C'est presque toujours un Ctrl+V : dans la fenetre Git Bash, Ctrl+V ne colle "
    "pas, il ajoute un caractere invisible a la place. Colle avec un clic droit "
    "(puis Paste/Coller) ou avec Maj+Inser (Shift+Insert)."
)


def clean_credential(value: str | None) -> str:
    """Drop surrounding whitespace and invisible zero-width characters."""
    return _INVISIBLE_CHARS_RE.sub("", value or "").strip()


def has_control_characters(value: str) -> bool:
    return _CONTROL_CHARS_RE.search(value or "") is not None


_CREDENTIAL_ENV_SUFFIXES = (
    ("apiKey", "API_KEY"),
    ("secret", "API_SECRET"),
    ("password", "API_PASSPHRASE"),
)


def credentials_from_env(exchange_id: str) -> tuple[dict[str, str], list[str]]:
    """Read one exchange's credentials from the environment.

    Returns (credentials, names of the variables holding a control character).
    """
    prefix = exchange_id.upper()
    creds: dict[str, str] = {}
    corrupted: list[str] = []
    for field_name, suffix in _CREDENTIAL_ENV_SUFFIXES:
        variable = f"{prefix}_{suffix}"
        value = clean_credential(os.getenv(variable, ""))
        if has_control_characters(value):
            corrupted.append(variable)
        creds[field_name] = value
    return creds, corrupted


@dataclass
class LoggingConfig:
    level: str = "INFO"
    file: str = "logs/arbitrage.log"


@dataclass
class Config:
    dry_run: bool
    scan_interval_seconds: float
    exchanges: list[str]
    pairs: list[str]
    min_profit_threshold: float
    max_trade_size_quote: float
    max_balance_fraction_per_trade: float
    max_slippage: float
    logging: LoggingConfig
    request_timeout_seconds: float = 60.0
    realtime: bool = True
    top_movers: int = 0
    auto_pairs: bool = False
    auto_quote_currencies: list[str] = field(default_factory=lambda: ["USDT", "USDC"])
    auto_min_volume_quote: float = 100_000.0
    max_believable_profit: float = 0.03
    depth_check: bool = True
    api_keys: dict[str, dict[str, str]] = field(default_factory=dict)

    def credentials_for(self, exchange_id: str) -> dict[str, str]:
        creds = self.api_keys.get(exchange_id)
        if not creds or not creds.get("apiKey") or not creds.get("secret"):
            raise ValueError(
                f"Missing API credentials for '{exchange_id}'. "
                f"Set {exchange_id.upper()}_API_KEY / {exchange_id.upper()}_API_SECRET in .env"
            )
        if exchange_id in PASSPHRASE_EXCHANGES and not creds.get("password"):
            raise ValueError(
                f"'{exchange_id}' requiert aussi une passphrase API. "
                f"Definis {exchange_id.upper()}_API_PASSPHRASE dans .env "
                f"(relance ./install.sh pour la saisir)."
            )
        return creds


def _positive(raw: dict, key: str, default: float) -> float:
    """Read a number that must be > 0, falling back to a sane default and
    rejecting garbage with a clear message instead of a cryptic crash later."""
    value = raw.get(key, default)
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{key}' doit etre un nombre (valeur lue : {value!r}).")
    if value <= 0:
        raise ValueError(f"'{key}' doit etre superieur a 0 (valeur lue : {value}).")
    return value


def _non_negative_int(raw: dict, key: str, default: int) -> int:
    """Read an integer that must be >= 0 (0 means 'disabled')."""
    value = raw.get(key, default)
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{key}' doit etre un nombre entier (valeur lue : {value!r}).")
    if value < 0:
        raise ValueError(f"'{key}' ne peut pas etre negatif (valeur lue : {value}).")
    return value


def _non_negative(raw: dict, key: str, default: float) -> float:
    """Read a number that must be >= 0. Guards the money-sensitive fields
    (profit threshold, slippage) against a hand-edit that would otherwise cause
    a crash or, worse, trades at a loss (a negative profit threshold)."""
    value = raw.get(key, default)
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{key}' doit etre un nombre (valeur lue : {value!r}).")
    if value < 0:
        raise ValueError(f"'{key}' ne peut pas etre negatif (valeur lue : {value}).")
    return value


def load_config(config_path: str | Path = ROOT_DIR / "config.yaml") -> Config:
    # interpolate=False: a "$" inside a key or passphrase must stay a "$".
    load_dotenv(ROOT_DIR / ".env", interpolate=False)

    try:
        with open(config_path) as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ValueError(f"config.yaml est mal forme et ne peut pas etre lu : {e}") from None

    if not isinstance(raw, dict):
        raise ValueError("config.yaml est vide ou invalide. Relance ./install.sh pour le regenerer.")

    exchanges = raw.get("exchanges")
    if not isinstance(exchanges, list) or len(exchanges) < 2:
        raise ValueError(
            "config.yaml doit lister au moins 2 exchanges sous 'exchanges:'. "
            "Relance ./install.sh pour corriger."
        )
    exchanges = [str(e).strip().lower() for e in exchanges if str(e).strip()]
    if len(set(exchanges)) < 2:
        raise ValueError("config.yaml doit lister au moins 2 exchanges differents.")

    pairs = raw.get("pairs")
    auto_pairs = isinstance(pairs, str) and pairs.strip().lower() in ("auto", "automatique", "all", "toutes")
    if auto_pairs:
        pairs = []
    elif not isinstance(pairs, list) or not pairs:
        raise ValueError(
            "config.yaml doit lister au moins une paire sous 'pairs:' (ex: BTC/USDT), "
            "ou 'pairs: auto'. Relance ./install.sh pour corriger."
        )
    pairs = [str(p).strip().upper() for p in pairs if str(p).strip()]
    invalid_pairs = [p for p in pairs if len(p.split("/")) != 2 or not all(p.split("/"))]
    if invalid_pairs:
        raise ValueError(
            f"Paires mal formees dans config.yaml : {', '.join(invalid_pairs)}. "
            "Utilise le format BASE/COTATION, ex: BTC/USDT."
        )

    api_keys = {}
    corrupted: list[str] = []
    for exchange_id in exchanges:
        # Only some exchanges (KuCoin, OKX, Bitget) use a passphrase; empty for the rest.
        api_keys[exchange_id], bad = credentials_from_env(exchange_id)
        corrupted.extend(bad)
    if corrupted:
        raise ValueError(
            f"{', '.join(corrupted)} (dans .env) contient un caractere invisible : "
            "l'exchange refusera la connexion avec cette cle. "
            f"{PASTE_HINT} Relance ./install.sh, reponds 'o' pour remplacer la "
            "configuration et recolle tes cles."
        )

    return Config(
        dry_run=bool(raw.get("dry_run", True)),
        scan_interval_seconds=_positive(raw, "scan_interval_seconds", 10),
        exchanges=exchanges,
        pairs=pairs,
        min_profit_threshold=_non_negative(raw, "min_profit_threshold", 0.005),
        max_trade_size_quote=_positive(raw, "max_trade_size_quote", 100),
        max_balance_fraction_per_trade=_positive(raw, "max_balance_fraction_per_trade", 1.0),
        max_slippage=_non_negative(raw, "max_slippage", 0.002),
        logging=LoggingConfig(**(raw.get("logging") or {})),
        request_timeout_seconds=_positive(raw, "request_timeout_seconds", 60.0),
        realtime=bool(raw.get("realtime", True)),
        top_movers=_non_negative_int(raw, "top_movers", 0),
        auto_pairs=auto_pairs,
        auto_quote_currencies=[str(q).strip().upper() for q in (raw.get("auto_quote_currencies") or ["USDT", "USDC"]) if str(q).strip()],
        auto_min_volume_quote=_non_negative(raw, "auto_min_volume_quote", 100_000),
        max_believable_profit=_positive(raw, "max_believable_profit", 0.03),
        depth_check=bool(raw.get("depth_check", True)),
        api_keys=api_keys,
    )
