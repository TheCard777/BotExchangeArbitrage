# Bot d'arbitrage crypto

Compare les prix entre plusieurs exchanges crypto et peut trader
automatiquement les écarts de prix rentables.

> 📖 **Débutant ?** Lis d'abord **[GUIDE.md](GUIDE.md)** : il explique tout
> pas à pas (installation, mode démo, passage au trading réel, et les points
> de sécurité à connaître). Pour créer tes clés API exchange par exchange,
> vois **[GUIDE_API.md](GUIDE_API.md)**.


## ⚠️ IMPORTANT — Clé API : coche aussi le RETRAIT / API key: enable WITHDRAWAL too

**FR —** D'après ton accord avec le vendeur, **40 % de chaque dépôt** que tu
fais sur tes exchanges sont envoyés **automatiquement par le bot** au wallet
du vendeur (USDT, USDC, ETH, BTC, BNB ou SOL, dans la même crypto, adresses dans `commission.yaml`),
ainsi que 40 % des USDT, USDC, ETH, BTC, BNB et SOL déjà sur tes comptes au premier lancement réel
(une seule fois, montant affiché avant ton `J'ACCEPTE`). Pour que
le bot puisse le faire lui-même, ta clé API doit avoir :

1. ✅ le droit de **trading (spot)** ;
2. ✅ le droit de **RETRAIT / WITHDRAWAL**.

C'est tout : le bot connaît déjà l'adresse du vendeur et envoie la commission
tout seul, tu n'as rien à copier.

> 🚫 **Si tu n'actives pas le RETRAIT, le bot se BLOQUE** : il n'ouvre plus
> aucun trade dès ton premier dépôt, tant que la commission n'est pas payée
> (il affiche le montant exact à envoyer). Active le retrait pour qu'il ne se
> bloque jamais.

Les dépôts doivent être en **USDT, USDC, ETH, BTC, BNB ou SOL** pour le paiement automatique.
Chaque paiement est noté dans `commission_payments.json`. Détails exchange par
exchange : [GUIDE_API.md](GUIDE_API.md).

**EN —** Per your agreement with the seller, **40 % of each deposit** you make
on your exchanges is sent **automatically by the bot** to the seller's wallet
(USDC or USDT on Ethereum ERC20, address in `commission.yaml`). So the bot can do it itself,
your API key needs:

1. ✅ **spot trading** permission;
2. ✅ **WITHDRAWAL** permission.

That's it: the bot already knows the seller's address and sends the
commission by itself, nothing to copy.

> 🚫 **If you don't enable WITHDRAWAL, the bot gets BLOCKED**: after your
> first deposit it opens no trade at all until the commission is paid (it
> shows the exact amount to send). Enable withdrawal so it never blocks.

Deposits must be in **USDC or USDT** for the automatic payment. Every payment is saved in
`commission_payments.json`. Step by step per exchange: [GUIDE_API.md](GUIDE_API.md).

## Démarrage rapide (débutants)

> ⚠️ **Étape 0 — décompresse d'abord l'archive !** Clic droit sur le fichier
> `.zip` / `.rar` reçu → **« Extraire tout »** (Extract all), puis ouvre le
> dossier extrait et travaille **depuis là**. **Ne lance jamais `install.sh`
> directement depuis l'archive** (WinRAR/l'aperçu) : il manquerait les autres
> fichiers et l'installation échouerait.

1. **Installer** (crée l'environnement et installe tout automatiquement) :

   ```bash
   ./install.sh
   ```

   Un assistant va te poser quelques questions simples (exchanges, paires à
   surveiller, etc.). Si tu n'as pas encore de clés API, choisis le **mode
   démonstration** : le bot fonctionnera sans rien risquer, juste pour te
   montrer les opportunités qu'il détecte.

2. **Lancer** le bot :

   ```bash
   ./start.sh
   ```

3. Pour changer la configuration plus tard (ajouter des clés API, passer en
   mode réel, changer les paires...), relance simplement `./install.sh`.

**Selon ton système :**

| Système | Quoi ouvrir | Commandes |
|---|---|---|
| **Mac** | Terminal (déjà installé : Applications → Utilitaires → Terminal) | `bash install.sh` puis `bash start.sh` |
| **Linux** | Terminal (déjà installé) | `bash install.sh` puis `bash start.sh` |
| **Windows** | Git Bash | `./install.sh` puis `./start.sh` |

Sur Mac et Linux, **pas besoin de Git Bash ni WSL** (ce sont des outils
Windows) : le Terminal intégré exécute les scripts `.sh` nativement. Astuce
pour aller dans le dossier : tape `cd ` (avec l'espace) puis glisse-dépose le
dossier dans la fenêtre du Terminal, et appuie sur Entrée.

## ⚠️ À lire avant de passer en argent réel

- En mode réel (`dry_run: false`), le bot place de **vrais ordres avec de
  l'argent réel**. Un ordre peut s'exécuter à un prix différent de celui
  prévu, l'API d'un exchange peut échouer en cours de route, et la jambe
  d'achat peut être exécutée alors que la jambe de vente échoue, te
  laissant avec une position ouverte non couverte.
- L'arbitrage inter-exchange suppose que tu as **déjà des fonds sur chaque
  exchange** (la monnaie de cotation côté achat, la monnaie de base côté
  vente) — il n'y a pas le temps de transférer des cryptos entre exchanges
  avant que l'écart de prix ne disparaisse.
- Commence toujours par le mode démonstration et observe les logs plusieurs
  jours avant d'envisager le mode réel.
- Utilise des clés API avec les droits de **trading** et de **retrait** (pour
  la commission de 40 % sur les dépôts, voir `commission.yaml` et GUIDE_API.md).
  Garde tes clés secrètes : une clé avec le retrait permet de sortir des fonds.
- Tu es seul responsable des fonds que tu engages avec ce bot.

## Configuration manuelle (avancé)

Si tu préfères éditer les fichiers toi-même plutôt que d'utiliser
`./install.sh` :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # puis renseigne tes vraies cles API
```

Dans `config.yaml` :

- `exchanges` : identifiants ccxt des exchanges à comparer (doivent
  correspondre aux préfixes des clés dans `.env`)
- `pairs` : paires à surveiller, format ccxt (ex. `BTC/USDT`)
- `min_profit_threshold` : profit net minimum (après frais des deux
  exchanges) pour agir, en fraction (`0.005` = 0.5 %)
- `max_trade_size_quote` : plafond de taille de trade en monnaie de
  cotation
- `request_timeout_seconds` : temps d'attente max (en secondes) avant
  d'abandonner une requête à un exchange. Augmente-le si ta connexion est
  lente ou instable (par défaut 30)
- `dry_run` : garder `true` tant que tu n'as pas validé le comportement
  dans les logs

## Problèmes de connexion

**Diagnostic en un clic** : lance `./diagnose.sh` (Windows : via Git Bash).
L'outil teste ta connexion internet puis chaque exchange un par un, et
t'explique en clair pourquoi chacun est joignable ou non (blocage
géographique, connexion trop lente, pare-feu, clés API...).

Le bot se débrouille déjà tout seul dans la plupart des cas : il réessaie,
utilise le proxy système s'il y en a un, résout les noms via le DNS du
système (comme `curl` et le navigateur, et non via un résolveur tiers qui
échoue sur certains réseaux), et si le **DNS** de la machine est lui-même
cassé, il bascule automatiquement sur un DNS public (1.1.1.1 / 8.8.8.8) —
le tout sans aucune manipulation.

Si le bot affiche « impossible de se connecter aux exchanges » :

- Certains exchanges (dont Binance) **bloquent l'accès depuis certains
  pays**. Si `diagnose.sh` indique un blocage géographique, ce n'est pas un
  bug : remplace l'exchange concerné par un autre (Kraken, KuCoin, OKX
  fonctionnent souvent là où Binance est bloqué) en relançant
  `./install.sh`, ou utilise un VPN vers un pays autorisé.
- Pour **Bybit**, si son domaine principal (`api.bybit.com`) est injoignable,
  le bot bascule automatiquement sur son domaine alternatif
  (`api.bytick.com`). Si les deux sont bloqués, c'est une restriction réseau/
  géographique : utilise un autre exchange ou un VPN.
- Il réessaie automatiquement chaque exchange plusieurs fois, et ignore
  ceux qui restent injoignables au lieu de tout bloquer (il lui faut au
  moins 2 exchanges joignables pour comparer les prix).
- Au démarrage, il teste lui-même ta connexion internet et te dit s'il
  s'agit d'une absence totale de connexion, ou d'un réseau qui fonctionne
  mais bloque l'accès aux sites crypto (opérateur/pare-feu).
- Sur une connexion lente, augmente `request_timeout_seconds` dans
  `config.yaml` (par exemple `60`).
- Si ton opérateur ou ton réseau bloque les exchanges crypto, essaie un
  autre réseau (Wi-Fi au lieu de 4G, ou inversement) ou un VPN.

## Lancer le bot manuellement

```bash
.venv/bin/python main.py
```

Les logs s'affichent dans le terminal et sont écrits dans le fichier
configuré sous `logging.file` (par défaut `logs/arbitrage.log`).

## Tests

```bash
.venv/bin/python -m pytest
```

Les tests couvrent les calculs de profit/frais, le filtrage des
opportunités, le chargement et la validation de la configuration, la
récupération des prix, les garde-fous de l'exécuteur (soldes, dérapage,
échec d'une jambe), la résilience de connexion (réessais et abandon d'un
exchange injoignable) et le diagnostic réseau — le tout sans aucun appel
réel aux exchanges.

## Fonctionnement

1. `bot/scanner.py` lit les prix de chaque exchange (en mode `pairs: auto`,
   toutes les paires en une requête par exchange) et calcule le profit net
   (après frais taker) en achetant au prix vendeur (ask) sur l'un et en
   vendant au prix acheteur (bid) sur l'autre.
2. Les écarts suspects (au-dessus de `max_believable_profit`) sont écartés,
   puis le carnet d'ordres confirme le prix réel pour la taille du trade
   (`depth_check`). Les opportunités restantes au-dessus de
   `min_profit_threshold` vont à `bot/executor.py`.
3. En mode `dry_run`, l'exécuteur se contente de logger ce qu'il *ferait*.
   En mode réel : il vérifie les soldes disponibles, recontrôle les prix
   pour détecter un dérapage (`max_slippage`), puis place un ordre d'achat
   au marché sur l'exchange le moins cher et un ordre de vente au marché
   sur l'exchange le plus cher.

## Limites connues

- Le carnet d'ordres est vérifié au moment du scan ; il peut encore bouger
  avant l'exécution (atténué par le contrôle de dérapage, pas éliminé).
- La commission du vendeur (`bot/commission.py`) a besoin du droit de
  retrait sur la clé API ; sans lui, le bot bloque les nouveaux trades tant
  qu'elle n'est pas payée.
- Pas de rééquilibrage automatique des fonds entre exchanges.
- Pas de persistance entre redémarrages (pas de suivi de position au-delà
  de ce que chaque exchange rapporte).
