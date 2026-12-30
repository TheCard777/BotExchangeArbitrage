"""Entrypoint: scan configured exchanges/pairs for arbitrage and act on them."""
from __future__ import annotations

import asyncio
import logging
import signal
import socket

import aiohttp

from bot import __version__
from bot.allocation import report_allocation
from bot.commission import (CommissionManager, CommissionState, ensure_accepted, load_settings,
                            take_existing_balance)
from bot.config import ROOT_DIR, load_config
from bot.diagnostics import AUTH, GEOBLOCK, classify_error, describe_error
from bot.key_check import check_client_keys
from bot.dns_fallback import install as install_dns_fallback
from bot.exchange_client import ExchangeClient
from bot.executor import TradeAborted, TradeExecutor
from bot.logger import setup_logging
from bot.price_feed import RealtimePriceFeed
from bot.scanner import ArbitrageScanner

logger = logging.getLogger("arbitrage.main")

# How often the automatic top-movers mode re-picks the most volatile pairs.
TOP_MOVERS_REFRESH_SECONDS = 900  # 15 minutes


# A few independent, highly-reliable endpoints. We try several so one blocked
# or slow host (some networks block specific domains) can't produce a false
# "no internet" verdict — reaching ANY of them proves the path works.
CONNECTIVITY_CHECK_URLS = (
    "https://www.cloudflare.com/cdn-cgi/trace",
    "https://www.google.com/generate_204",
    "https://www.gstatic.com/generate_204",
)


async def check_internet_connectivity(per_host_timeout: float = 6) -> bool:
    """Quick, exchange-independent reachability check used to tell apart
    'no internet at all' from 'internet works but exchanges don't' when
    every configured exchange fails to connect. Returns True if ANY of a
    handful of reliable hosts answers — receiving any HTTP response (even an
    error status) proves the network path works; only exceptions on every
    host (timeout, DNS failure, connection refused) mean no connectivity.
    """
    timeout = aiohttp.ClientTimeout(total=per_host_timeout)
    try:
        # trust_env=True so a system/env proxy is used, matching the browser.
        async with aiohttp.ClientSession(trust_env=True) as session:
            for url in CONNECTIVITY_CHECK_URLS:
                try:
                    async with session.get(url, timeout=timeout):
                        return True
                except Exception:
                    continue
            return False
    except Exception:
        return False


async def select_top_movers(clients: dict, pairs: list[str], count: int) -> list[str]:
    """Keep the `count` most volatile pairs (largest absolute 24h price change).
    Volatile pairs are where the widest cross-exchange spreads tend to appear.

    Only pairs available on at least TWO connected exchanges are eligible —
    a pair listed on a single exchange can never produce an arbitrage
    opportunity, so watching it would be pointless. Falls back to all pairs if
    nothing qualifies (e.g. no 24h data)."""
    async def probe(exchange_id: str, client, pair: str):
        try:
            ticker = await client.fetch_ticker(pair)
            pct = (ticker or {}).get("percentage")
            volatility = abs(float(pct)) if pct is not None else 0.0
            return pair, True, volatility
        except Exception:
            return pair, False, 0.0

    results = await asyncio.gather(
        *(probe(eid, c, p) for eid, c in clients.items() for p in pairs),
        return_exceptions=True,
    )
    available: dict[str, int] = {}   # pair -> number of exchanges that list it
    volatility: dict[str, float] = {}  # pair -> max abs 24h change
    for item in results:
        if isinstance(item, Exception):
            continue
        pair, listed, vol = item
        if listed:
            available[pair] = available.get(pair, 0) + 1
            volatility[pair] = max(volatility.get(pair, 0.0), vol)

    tradeable = [p for p in pairs if available.get(p, 0) >= 2]
    if not tradeable:
        return pairs  # nothing comparable across exchanges — keep the universe
    tradeable.sort(key=lambda p: volatility.get(p, 0.0), reverse=True)
    return tradeable[:count]


async def connect_with_retries(
    scanner: ArbitrageScanner,
    attempts: int = 5,
    delay_seconds: float = 5,
    timeout_seconds: float = 45,
) -> None:
    """Connect to every configured exchange, retrying only the ones still
    failing on each attempt. An exchange that never connects is dropped
    instead of blocking the others — one flaky/unreachable exchange
    shouldn't stop the bot from running on the rest. Each exchange has a hard
    timeout so a single stalled connection can't freeze startup, and progress
    is logged per exchange so a slow link looks like progress, not a freeze.
    """
    async def connect_one(exchange_id: str, client) -> None:
        await asyncio.wait_for(client.load_markets(), timeout=timeout_seconds)
        logger.info("Connecte a %s", exchange_id)

    remaining = dict(scanner.clients)
    for attempt in range(1, attempts + 1):
        logger.info(
            "Connexion aux exchanges en cours (%s) — essai %d/%d. Cela peut prendre "
            "jusqu'a %ds par exchange sur une connexion lente, patiente...",
            ", ".join(remaining),
            attempt,
            attempts,
            int(timeout_seconds),
        )
        results = await asyncio.gather(
            *(connect_one(exchange_id, client) for exchange_id, client in remaining.items()),
            return_exceptions=True,
        )
        failures = {
            exchange_id: result
            for exchange_id, result in zip(remaining.keys(), results)
            if isinstance(result, Exception)
        }
        if not failures:
            logger.info("Tous les exchanges sont connectes : %s", ", ".join(scanner.clients))
            return

        # Split failures: a bad API key or a geo-block won't fix itself on
        # retry, so drop those immediately with a clear message instead of
        # wasting five attempts on them.
        transient = {}
        for exchange_id, error in failures.items():
            category, _ = classify_error(error)
            reason = describe_error(error)
            if category in (AUTH, GEOBLOCK):
                logger.warning("%s ignore pour cette session — %s", exchange_id, reason)
                await scanner.clients[exchange_id].close()
                del scanner.clients[exchange_id]
            else:
                transient[exchange_id] = error

        if not transient:
            break

        if attempt == attempts:
            for exchange_id, error in transient.items():
                reason = describe_error(error)
                logger.warning(
                    "%s injoignable apres %d tentatives — %s (exchange ignore pour cette session)",
                    exchange_id,
                    attempts,
                    reason,
                )
                await scanner.clients[exchange_id].close()
                del scanner.clients[exchange_id]
            break

        logger.warning(
            "Connexion aux exchanges impossible (essai %d/%d) : %s — nouvelle tentative dans %ds",
            attempt,
            attempts,
            ", ".join(transient),
            delay_seconds,
        )
        remaining = {exchange_id: remaining[exchange_id] for exchange_id in transient}
        await asyncio.sleep(delay_seconds)

    if len(scanner.clients) < 2:
        raise RuntimeError("Pas assez d'exchanges connectes (minimum 2) pour comparer les prix.")

    logger.info(
        "Demarrage avec %d exchange(s) connecte(s) : %s",
        len(scanner.clients),
        ", ".join(scanner.clients),
    )


class KeysRefused(ValueError):
    """API keys refused by the exchange: only the user can fix them."""


async def verify_api_keys(scanner: ArbitrageScanner, timeout_seconds: float = 45) -> None:
    """Real mode: read each balance right after connecting, so a refused key
    shows up at startup with its reason, not at the first opportunity."""
    results = await asyncio.gather(
        *(check_client_keys(client, timeout_seconds) for client in scanner.clients.values())
    )
    refused = []
    for result in results:
        if result.ok:
            logger.info("Cles API %s OK — %s", result.exchange_id, result.message)
        elif result.keys_refused:
            logger.error("Cles API %s REFUSEES — %s", result.exchange_id, result.message)
            refused.append(result.exchange_id)
            await scanner.clients[result.exchange_id].close()
            del scanner.clients[result.exchange_id]
        else:
            logger.warning(
                "Verification des cles %s impossible pour l'instant — %s (le bot continue)",
                result.exchange_id,
                result.message,
            )
    if refused and len(scanner.clients) < 2:
        raise KeysRefused(
            f"Cles API refusees par {', '.join(refused)} : le bot ne peut pas trader avec. "
            "La raison est ecrite juste au-dessus. Relance ./install.sh pour les re-saisir : "
            "l'assistant les teste en direct et te dit tout de suite si elles marchent."
        )


async def setup_commission(config, clients, root=ROOT_DIR, ask=input):
    """Real mode: the seller commission terms must be accepted, else the bot
    stays in demo. Returns the manager that pays it, or None."""
    if config.dry_run:
        return None
    settings = load_settings(root / "commission.yaml")
    if settings.enabled and not settings.wallets:
        raise RuntimeError(
            "commission.yaml : aucun wallet vendeur renseigne. Contacte ton vendeur pour une "
            "version a jour du bot (le mode reel ne peut pas demarrer sans)."
        )
    state = CommissionState(root / "commission_state.json")
    if not ensure_accepted(settings, state, ask=ask):
        config.dry_run = True
        logger.warning(
            "Conditions de commission non acceptees : le bot reste en mode DEMONSTRATION "
            "(aucun ordre reel)."
        )
        return None
    if not settings.enabled:
        return None
    if not await take_existing_balance(clients, settings, state, ask=ask):
        config.dry_run = True
        logger.warning("Commission sur le solde existant non acceptee : le bot reste en mode DEMONSTRATION.")
        return None
    logger.info(
        "Commission vendeur active : %g %% de chaque depot, payee automatiquement "
        "(historique dans commission_payments.json).", settings.percent,
    )
    return CommissionManager(clients, settings, state)


def _dns_self_test(host: str = "api.binance.com") -> str:
    """Resolve a known host via the OS resolver and return a short verdict, so
    the log shows whether DNS works at runtime (and which resolver is active)."""
    try:
        import aiohttp.connector as _connector

        resolver = _connector.DefaultResolver.__name__
    except Exception:
        resolver = "?"
    try:
        socket.getaddrinfo(host, 443)
        return f"resolveur={resolver}, test {host}=OK"
    except Exception as e:
        return f"resolveur={resolver}, test {host}=ECHEC ({type(e).__name__})"


async def run() -> None:
    # Make DNS resilient (OS resolver like curl + DoH fallback) before any
    # network call, so a broken/third-party DNS can't stop the bot.
    install_dns_fallback()

    config = load_config()
    setup_logging(config.logging)

    logger.info("Bot d'arbitrage version %s", __version__)
    logger.info("Diagnostic DNS : %s", _dns_self_test())

    if config.dry_run:
        logger.info("Demarrage en mode DEMONSTRATION — aucun ordre reel ne sera passe.")
    else:
        logger.warning("Demarrage en mode REEL — des ordres reels seront passes avec de l'argent reel.")

    clients = {eid: ExchangeClient(eid, config) for eid in config.exchanges}
    scanner = ArbitrageScanner(
        clients, config.pairs, config.min_profit_threshold,
        auto_pairs=config.auto_pairs,
        quote_currencies=config.auto_quote_currencies,
        min_volume_quote=config.auto_min_volume_quote,
        max_believable_profit=config.max_believable_profit,
        depth_check=config.depth_check,
        trade_size_quote=config.max_trade_size_quote,
    )
    executor = TradeExecutor(clients, config)

    try:
        # Give each exchange a bit more than its own request timeout, so a
        # large market download on a slow link isn't cut off prematurely.
        await connect_with_retries(scanner, timeout_seconds=config.request_timeout_seconds + 20)
    except RuntimeError:
        connected = list(scanner.clients)
        blocked = [eid for eid in config.exchanges if eid not in scanner.clients]
        if connected:
            # At least one exchange connected — don't claim "none reachable"
            # (the user can see it DID connect to one). Name what works, what's
            # blocked, and that arbitrage needs two at once.
            raise RuntimeError(
                f"Un seul exchange est joignable depuis ce reseau ({', '.join(connected)}), "
                f"mais l'arbitrage compare les prix entre DEUX exchanges au minimum. "
                f"Bloque(s) ici : {', '.join(blocked)} — souvent un 403/une restriction de ton "
                f"operateur ou de ta region, pas un bug du bot. Deux solutions : rends-les "
                f"joignables (autre reseau Wi-Fi/4G, ou un VPN), OU remplace-les dans "
                f"config.yaml par un exchange qui marche chez toi (ex. coinbase, bybit) et "
                f"ajoute ses cles API dans .env."
            ) from None
        if await check_internet_connectivity():
            raise RuntimeError(
                "Internet fonctionne sur cette machine, mais aucun exchange crypto n'est joignable "
                "depuis ce reseau (operateur/pare-feu qui bloque l'acces aux sites crypto, ou connexion "
                "trop lente). Essaie un autre reseau (Wi-Fi au lieu de 4G, ou inversement) ou un VPN."
            ) from None
        raise RuntimeError(
            "Aucune connexion internet detectee sur cette machine. Verifie ton Wi-Fi/4G "
            "(et coupe ton VPN si tu en as un), puis relance ./start.sh."
        ) from None

    if not config.dry_run:
        await verify_api_keys(scanner, timeout_seconds=config.request_timeout_seconds + 20)
        try:
            await report_allocation(scanner.clients, timeout_seconds=config.request_timeout_seconds + 20)
        except Exception as error:  # noqa: BLE001 — a display, never a reason to stop
            logger.warning("Tableau de repartition indisponible : %s", error)

    commission = await setup_commission(config, scanner.clients)

    # Top-movers mode: the full configured list is the "universe"; the bot
    # automatically focuses on the most volatile pairs from it, and re-picks
    # them periodically while running (see the loop below).
    universe = list(scanner.pairs)
    top_movers_on = (not config.auto_pairs and bool(config.top_movers)
                     and config.top_movers < len(universe))
    if top_movers_on:
        scanner.pairs = await select_top_movers(scanner.clients, universe, config.top_movers)
        logger.info(
            "Mode automatique top-movers — le bot suit les %d paires les plus volatiles : %s",
            len(scanner.pairs),
            ", ".join(scanner.pairs),
        )

    # Real-time mode: stream prices over WebSocket from the surviving exchanges
    # and scan the live cache fast. Falls back to REST polling if disabled.
    price_feed = None
    if config.auto_pairs:
        # Hundreds of pairs: one bulk request per exchange per scan is far
        # lighter than hundreds of WebSocket streams, and never gets banned.
        loop_interval = max(config.scan_interval_seconds, 3.0)
        logger.info(
            "Mode AUTO : toutes les paires presentes sur au moins 2 exchanges (%s, volume 24h >= %g) "
            "— 1 requete par exchange toutes les %gs.",
            "/".join(config.auto_quote_currencies), config.auto_min_volume_quote, loop_interval,
        )
    elif config.realtime:
        price_feed = RealtimePriceFeed(scanner.clients, scanner.pairs)
        price_feed.start()
        scanner.price_feed = price_feed
        loop_interval = 1.0
    else:
        logger.info("Mode temps reel desactive — scan REST toutes les %ss.", config.scan_interval_seconds)
        loop_interval = config.scan_interval_seconds

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    heartbeat_every = 10.0  # seconds between heartbeat log lines
    last_heartbeat = 0.0
    last_commission_notice = -1e9
    last_movers_refresh = loop.time()

    try:
        while not stop_event.is_set():
            # Automatic top-movers refresh: periodically re-pick the most
            # volatile pairs from the universe and re-point the feed at them, so
            # the bot follows the market on its own without any manual change.
            if top_movers_on and loop.time() - last_movers_refresh >= TOP_MOVERS_REFRESH_SECONDS:
                last_movers_refresh = loop.time()
                new_pairs = await select_top_movers(scanner.clients, universe, config.top_movers)
                if set(new_pairs) != set(scanner.pairs):
                    logger.info("Top-movers reajustes automatiquement : %s", ", ".join(new_pairs))
                    scanner.pairs = new_pairs
                    if price_feed is not None:
                        await price_feed.stop()
                        price_feed = RealtimePriceFeed(scanner.clients, new_pairs)
                        price_feed.start()
                        scanner.price_feed = price_feed

            try:
                opportunities = await scanner.scan()
            except Exception:
                logger.exception("Echec du scan, nouvelle tentative au prochain cycle")
                opportunities = []

            # Heartbeat: show the bot is alive and the best spread it sees,
            # even when nothing beats the threshold (the normal case) — so an
            # idle-looking screen is clearly "working, no opportunity" not
            # "frozen". Throttled so fast real-time scanning doesn't spam.
            now = loop.time()
            summary = scanner.last_scan_summary
            best = summary.get("best")
            if now - last_heartbeat >= heartbeat_every:
                last_heartbeat = now
                if best is not None and scanner.auto_pairs:
                    top = " | ".join(
                        f"{o.pair} {o.net_profit_fraction * 100:+.2f}% ({o.buy_exchange}->{o.sell_exchange})"
                        for o in summary.get("top", [])
                    )
                    logger.info(
                        "Scan OK — %d paires comparees sur %d exchanges | top ecarts nets : %s | seuil %.2f%% | "
                        "%d opportunite(s) exploitable(s)%s",
                        summary.get("pairs_compared", 0), summary.get("exchanges", 0), top,
                        scanner.min_profit_threshold * 100, len(opportunities),
                        f" | {summary['suspects']} ecart(s) suspect(s) ignore(s)" if summary.get("suspects") else "",
                    )
                elif best is not None:
                    logger.info(
                        "Scan OK (%d exchanges) — meilleur ecart net : %+.3f%% sur %s (%s->%s) | seuil %.3f%% | %d opportunite(s) exploitable(s)",
                        summary.get("exchanges", 0),
                        best.net_profit_fraction * 100,
                        best.pair,
                        best.buy_exchange,
                        best.sell_exchange,
                        scanner.min_profit_threshold * 100,
                        len(opportunities),
                    )
                else:
                    logger.info("Scan OK — en attente de prix exploitables depuis les exchanges...")

            if commission is not None:
                try:
                    await commission.maybe_check()
                except Exception:
                    logger.exception("Verification de la commission impossible, nouvel essai plus tard")
                if opportunities and not commission.can_trade():
                    if now - last_commission_notice >= 60:
                        last_commission_notice = now
                        logger.warning(
                            "%d opportunite(s) ignoree(s) : commission vendeur a regler d'abord (%s)",
                            len(opportunities), commission.blocked_reason,
                        )
                    opportunities = []

            for opportunity in opportunities:
                try:
                    await executor.execute(opportunity)
                except TradeAborted as e:
                    logger.warning("Trade annule : %s", e)
                except Exception:
                    logger.exception("Erreur inattendue lors de l'execution d'une opportunite")

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=loop_interval)
            except asyncio.TimeoutError:
                pass
    finally:
        if price_feed is not None:
            await price_feed.stop()
        # Close every client even if one close() fails — return_exceptions
        # keeps a single bad shutdown from leaking the other sessions.
        await asyncio.gather(
            *(client.close() for client in clients.values()),
            return_exceptions=True,
        )


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Bot arrete.")
    except FileNotFoundError:
        print("Configuration introuvable. Lance d'abord : ./install.sh")
    except ValueError as e:
        print(f"Probleme de configuration : {e}")
        print("Relance ./install.sh pour corriger la configuration.")
    except Exception as e:
        print(f"Le bot n'a pas pu demarrer : {e}")
        print("Verifie ta connexion internet, puis relance ./start.sh.")
