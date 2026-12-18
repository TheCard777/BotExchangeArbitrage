"""Plain-language classification of exchange connection failures.

Turns a raw ccxt/network exception into a category + a clear French message,
so both the running bot and the standalone diagnose.py tool can tell the user
*why* an exchange is unreachable (geo-block, slow link, firewall, keys...)
instead of dumping a cryptic stack trace.
"""
from __future__ import annotations

import re

# (category, message) — category is a stable key for code, message is shown.
GEOBLOCK = "geoblock"
BLOCKED = "blocked"
TIMEOUT = "timeout"
NETWORK = "network"
MAINTENANCE = "maintenance"
AUTH = "auth"
UNKNOWN = "unknown"

_GEOBLOCK_HINTS = (
    "451",
    "restricted location",
    "unavailable for legal",
    "eligibility",
    "restricted jurisdiction",
    "not available in your",
    "service unavailable from a restricted",
)
_TIMEOUT_HINTS = ("timeout", "timed out", "request timeout")
_NETWORK_HINTS = (
    "name or service not known",
    "cannot connect",
    "getaddrinfo",
    "temporary failure in name",
    "connection refused",
    "network is unreachable",
    "ssl",
    "certificate",
    "connection reset",
    "connection aborted",
)
_MAINTENANCE_HINTS = ("maintenance", "system maintenance")
_AUTH_HINTS = ("invalid api", "authentication", "api-key", "apikey", "signature", "permission denied")

_AUTH_MESSAGE = (
    "Probleme de cles API pour cet exchange : cle/secret invalide, permissions "
    "insuffisantes, ou restriction d'IP. Verifie que la cle a bien le droit de "
    "TRADING (lecture + trade), qu'elle n'a PAS de restriction d'IP (ou ajoute ton "
    "IP), et qu'elle vient du compte principal (pas testnet). Sinon, reste en mode "
    "demonstration (aucune cle requise). Reessayer ne corrigera pas une cle invalide."
)

_CORRUPTED_KEY_MESSAGE = (
    "Ta cle API contient un caractere invisible, donc la requete n'est meme pas "
    "envoyee. Ce n'est PAS un blocage reseau. C'est presque toujours un Ctrl+V : "
    "dans la fenetre Git Bash, Ctrl+V ne colle pas, il ajoute un caractere "
    "invisible. Relance ./install.sh, reponds 'o' pour remplacer la configuration "
    "et colle tes cles avec un clic droit ou Maj+Inser (Shift+Insert)."
)


def classify_http_status(status: int) -> tuple[str | None, str]:
    """Classify a *literal* HTTP status from a raw probe to an exchange API.

    Returns (category, message); category is None when the API answered
    normally, which means it is reachable and the problem lies elsewhere.
    """
    if status == 451:
        return GEOBLOCK, (
            f"HTTP {status} : l'exchange refuse explicitement les connexions depuis ce "
            "pays/region (restriction legale). C'est une restriction de l'exchange, pas un "
            "bug du bot — il faut un VPN vers un pays autorise, ou un autre exchange."
        )
    if status == 403:
        return BLOCKED, (
            f"HTTP {status} : acces refuse. Ton operateur/pare-feu bloque cette adresse, ou "
            "restriction geographique. Essaie un autre reseau (Wi-Fi/4G) ou un VPN."
        )
    if status == 429:
        return BLOCKED, (
            f"HTTP {status} : trop de requetes / protection anti-abus (souvent lie a l'IP). "
            "Reessaie plus tard ou change de reseau."
        )
    if status >= 500:
        return MAINTENANCE, (
            f"HTTP {status} : l'exchange a un probleme de son cote (serveur indisponible ou "
            "maintenance). Reessaie plus tard."
        )
    # 2xx, or a 4xx like 400/401/404 — the server answered, so it IS reachable.
    return None, f"HTTP {status} : l'API repond, l'exchange est joignable depuis ce reseau."


def classify_error(exc: BaseException) -> tuple[str, str]:
    """Return (category, human-readable French message) for a connection error."""
    text = f"{type(exc).__name__}: {exc}".lower()
    # ccxt exception class names along the inheritance chain are themselves a
    # strong signal even when the message has no recognizable keyword.
    type_names = {cls.__name__.lower() for cls in type(exc).__mro__}

    # Must run before the "forbidden"/403 check: aiohttp's "Forbidden control
    # character detected in headers" is a corrupted API key, not a network block.
    if "control character" in text or "header injection" in text:
        return AUTH, _CORRUPTED_KEY_MESSAGE
    if any(h in text for h in _GEOBLOCK_HINTS):
        return GEOBLOCK, (
            "L'exchange refuse les connexions depuis ce pays/region (restriction legale, "
            "code 451). Aucun reglage du bot ne peut contourner ca : il faut un VPN vers un "
            "pays autorise, ou remplacer cet exchange par un autre disponible dans ta region."
        )
    if any(h in text for h in _TIMEOUT_HINTS):
        return TIMEOUT, (
            "Delai depasse : la connexion est trop lente ou instable pour cet exchange. "
            "Augmente request_timeout_seconds dans config.yaml (ex: 60) ou change de reseau."
        )
    if "403" in text or "forbidden" in text:
        return BLOCKED, (
            "Acces refuse (403) : ton reseau, ton operateur ou un pare-feu bloque cet exchange "
            "(ou restriction geographique). Essaie un autre reseau (Wi-Fi/4G) ou un VPN."
        )
    if any(h in text for h in _NETWORK_HINTS):
        return NETWORK, (
            "Impossible d'atteindre le serveur (DNS/reseau/pare-feu). Verifie ta connexion, "
            "coupe un eventuel VPN/proxy, ou essaie un autre reseau."
        )
    if any(h in text for h in _MAINTENANCE_HINTS):
        return MAINTENANCE, "L'exchange est en maintenance. Reessaie plus tard."
    if any(h in text for h in _AUTH_HINTS):
        return AUTH, _AUTH_MESSAGE

    # No keyword matched — fall back to the exception type. ccxt names are:
    # RequestTimeout, OnMaintenance, AuthenticationError/PermissionDenied,
    # DDoSProtection, ExchangeNotAvailable, and the NetworkError base class.
    if "requesttimeout" in type_names or "timeouterror" in type_names:
        return TIMEOUT, (
            "Delai depasse : la connexion est trop lente ou instable pour cet exchange. "
            "Augmente request_timeout_seconds dans config.yaml (ex: 60) ou change de reseau."
        )
    if "onmaintenance" in type_names:
        return MAINTENANCE, "L'exchange est en maintenance. Reessaie plus tard."
    if {"authenticationerror", "permissiondenied"} & type_names:
        return AUTH, _AUTH_MESSAGE
    if "ddosprotection" in type_names:
        return BLOCKED, (
            "L'exchange a refuse la connexion (protection anti-abus / trop de requetes, "
            "souvent lie a l'IP ou au reseau). Essaie un autre reseau ou un VPN."
        )
    if "exchangenotavailable" in type_names:
        return NETWORK, (
            "L'exchange ne repond pas correctement : indisponible, bloque par le reseau, "
            "ou non accessible depuis ta region. Essaie un autre reseau (Wi-Fi/4G) ou un VPN ; "
            "si ca persiste, remplace cet exchange par un autre dans config.yaml."
        )
    if "networkerror" in type_names:
        return NETWORK, (
            "Impossible d'atteindre le serveur (reseau/pare-feu). Verifie ta connexion, "
            "coupe un eventuel VPN/proxy, ou essaie un autre reseau."
        )
    return UNKNOWN, f"Erreur inattendue : {type(exc).__name__}: {exc}"


_URL_RE = re.compile(r"https?://[^\s'\"]+")


def failing_url(exc: BaseException) -> str | None:
    """The URL of the request that failed, when the error mentions one (ccxt
    errors usually do: "kucoin GET https://api.kucoin.com/... 403 ...")."""
    match = _URL_RE.search(str(exc))
    return match.group(0).split("?")[0] if match else None


def describe_error(exc: BaseException) -> str:
    """classify_error's message plus the exact request that failed, so a
    screenshot of the log shows WHICH endpoint was refused — not just that
    the exchange was."""
    _, reason = classify_error(exc)
    url = failing_url(exc)
    return f"{reason} [requete en echec : {url}]" if url else reason
