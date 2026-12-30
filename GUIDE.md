# Guide d'utilisation — Bot d'arbitrage crypto

Ce guide explique, étape par étape et en langage simple, comment utiliser le
bot : de l'installation jusqu'au trading réel. Prends ton temps, lis tout une
fois avant de commencer.

---

## 1. C'est quoi ce bot, en une phrase

Il compare en continu le prix d'une même crypto (ex. Bitcoin) entre plusieurs
exchanges (Binance, Kraken...) et, quand l'écart de prix est assez grand pour
être rentable **après les frais**, il peut **acheter là où c'est moins cher et
vendre là où c'est plus cher** — automatiquement.

Le bot **trade tout seul**. Tu ne cliques pas « acheter » à la main : tu le
surveilles, et lui exécute quand c'est rentable.

---

## 2. Installer et lancer (mode démonstration, sans risque)

1. **Décompresse d'abord l'archive** : clic droit sur le fichier `.zip`/`.rar`
   reçu → **« Extraire tout »** (Extract all), dans un endroit simple (ex. le
   Bureau). Ouvre ensuite le **dossier extrait**.
   > ⚠️ **Ne lance JAMAIS `install.sh` directement depuis l'archive** (en
   > double-cliquant dedans dans WinRAR) : il manquerait les autres fichiers
   > du bot et l'installation échouerait avec une erreur `requirements.txt`.
   > Il faut toujours **extraire d'abord**, puis travailler dans le dossier.
   >
   > Astuce : ne garde qu'**une seule** copie du dossier, pour ne pas lancer
   > par erreur une vieille version.
2. **Ouvre un terminal selon ton système :**
   - **Mac** : ouvre l'app **Terminal** (Applications → Utilitaires → Terminal).
     Pas besoin de Git Bash ni WSL — c'est du Windows, inutile ici.
   - **Linux** : ouvre ton **Terminal**.
   - **Windows** : clic droit dans le dossier → *Git Bash Here*.
3. **Va dans le dossier du bot** : tape `cd ` (avec l'espace) puis glisse-dépose
   le dossier dans la fenêtre du terminal, et appuie sur Entrée.
4. **Installe** :
   - Mac / Linux : `bash install.sh`
   - Windows : `./install.sh`

   Un assistant te pose quelques questions simples (exchanges, paires...).
   Choisis le mode **démonstration** (aucun risque).
5. **Lance le bot** :
   - Mac / Linux : `bash start.sh`
   - Windows : `./start.sh`

> Sur Mac, `bash install.sh` (plutôt que `./install.sh`) évite un éventuel
> souci de permission après décompression. Prérequis : **Python 3** — si le
> script dit qu'il manque, installe-le depuis python.org puis relance.

En mode démonstration, le bot **n'achète jamais rien**. Il affiche seulement
ce qu'il observe et ce qu'il *ferait*.

### Conseil pour une connexion lente
Choisis **seulement 2 exchanges** (ex. Binance + Kraken) : c'est plus rapide à
démarrer et 2 suffisent pour comparer les prix.

---

## 3. Comprendre ce qui s'affiche

Au démarrage tu verras, par exemple :

```
Bot d'arbitrage version 1.25.0
Diagnostic DNS : resolveur=ThreadedResolver, test api.binance.com=OK
Connexion aux exchanges en cours (binance, kraken)...
Connecte a binance
Connecte a kraken
Tous les exchanges sont connectes : binance, kraken
```

Puis, à chaque scan, une ligne de « battement de cœur » (mode AUTO) :

```
Scan OK — 214 paires comparees sur 4 exchanges | top ecarts nets : SOL/USDT +0.12% (kucoin->gate) | LTC/USDT -0.04% (kucoin->kraken) | ... | seuil 0.50% | 0 opportunite(s) exploitable(s)
```

Ça veut dire : **le bot travaille bien.** Il a comparé 214 paires, voici les
3 meilleurs écarts **nets** (après frais, au vrai prix d'achat et de vente).
Ils sont sous le seuil de 0,5 %, donc le bot n'agit pas.

Tu peux aussi voir :

```
Ecart suspect ignore : XYZ/USDT +38.00% (mexc->gate) — trop beau pour etre vrai ...
```

Un écart énorme est presque toujours un piège (retraits bloqués sur un des
deux exchanges, ou un autre token avec le même nom) : le bot ne le trade pas.

> **C'est normal de ne « rien voir » pendant longtemps.** Les vraies
> opportunités rentables sont rares (voir section 6). Tant que la ligne
> « Scan OK » défile, tout va bien.

Quand une opportunité dépasse le seuil, en démonstration tu verras :

```
[DRY RUN] BTC/USDT: buy on binance @ 109820, sell on kraken @ 110500, net profit 0.62%
```

`[DRY RUN]` = simulation. Le bot montre ce qu'il *ferait*, sans rien acheter.

---

## 4. Passer au trading RÉEL (argent réel)

⚠️ **À ne faire que quand tu as observé la démo et que tu comprends le
comportement du bot.** À partir d'ici, le bot utilise ton vrai argent.

### Ce qu'il te faut avant

1. **Des clés API** sur chaque exchange utilisé, avec le droit de
   **TRADING** et de **RETRAIT** (le retrait sert à la commission de 40 % sur
   les dépôts prévue par ton accord ; le bot l'envoie tout seul).
   > 📖 Marche à suivre détaillée, exchange par exchange :
   > **[GUIDE_API.md](GUIDE_API.md)**.
2. **De l'argent réparti sur CHAQUE exchange** : de l'USDT **et** les cryptos
   que tu veux trader, sur chacun. Voir juste en dessous « Comment répartir ».

### Comment répartir ton argent (le plus important)

Tu ne peux **pas savoir à l'avance** sur quel exchange le bot va acheter ou
vendre : ça change à chaque écart. Donc la règle est simple :

> **Sur CHAQUE exchange : moitié en USDT, moitié en cryptos** (les mêmes
> cryptos partout).

**Exemple : 600 USDT, 3 exchanges (KuCoin, Gate, MEXC), cryptos BTC et ETH.**

| Exchange | USDT | BTC | ETH |
|---|---|---|---|
| KuCoin | 100 USDT | 50 USDT de BTC | 50 USDT d'ETH |
| Gate | 100 USDT | 50 USDT de BTC | 50 USDT d'ETH |
| MEXC | 100 USDT | 50 USDT de BTC | 50 USDT d'ETH |

Comment faire : dépose 200 USDT sur chaque exchange, puis, sur chacun, achète
toi-même pour 50 USDT de BTC et pour 50 USDT d'ETH.

- Le bot ne trade **que les cryptos que tu as**. Choisis-en **2 à 5** et mets-en
  sur chaque exchange. En mode AUTO, s'il voit un écart sur une crypto que tu
  n'as pas, il te le dit et passe son tour.
- Mets `max_trade_size_quote` (montant max par trade) à **la moitié** de ce que
  tu as d'une crypto sur un exchange (ici 25 USDT), pour qu'il puisse trader
  plusieurs fois.
- **Au démarrage en mode réel, le bot affiche un tableau de répartition** : ce
  que tu as sur chaque exchange, et ce qui manque (« 0 USDT sur Gate : le bot ne
  pourra jamais acheter sur Gate »).
- Après plusieurs trades dans le même sens, un côté se vide : **rééquilibre à
  la main** de temps en temps (le bot ne transfère rien tout seul).

### Les étapes

1. Relance **`install.sh`**.
2. Entre tes **clés API** quand c'est demandé.
3. Indique ton **montant maximum par trade** (commence petit, ex. 20 à 50 USDT).
4. À la dernière question, tape **`ACTIVER`** pour activer le trading réel.
   (Si tu appuies juste sur Entrée, tu restes en démonstration.)
5. Lance **`start.sh`**. Le bot surveille et exécute automatiquement dès qu'une
   opportunité rentable apparaît. Surveille les logs.

Pour **revenir en démonstration** à tout moment : relance `install.sh` et
n'écris pas `ACTIVER` à la dernière question.

---

## 5. Comment un trade réel se passe

Quand le bot trouve un écart > seuil, il fait, **en même temps** :

1. un **achat au marché** sur l'exchange le moins cher ;
2. une **vente au marché** sur l'exchange le plus cher.

Avant d'agir, il vérifie :
- que tu as **assez de solde** des deux côtés ;
- que l'écart est **toujours là** (contrôle de « slippage ») — sinon il annule ;
- il **arrondit la quantité** à la précision de chaque exchange et vérifie les
  **montants minimums** — si c'est trop petit, il annule proprement au lieu
  d'envoyer un ordre qui serait refusé.

Le profit = différence de prix − frais des deux exchanges.

### « Mais il envoie l'argent d'un exchange à l'autre comment ? » → il n'envoie RIEN

C'est le point qui trouble tout le monde. **Aucun argent ne circule entre les
deux exchanges.** L'argent est déjà présent des deux côtés, et chaque ordre se
fait localement, sur son propre exchange.

**L'image des 2 poches :** tu as 100 € en billets dans la poche gauche, et un
objet valant ~100 € dans la poche droite. Dans un magasin l'objet est moins
cher, dans un autre il est plus cher. Tu **achètes** le pas cher avec les
billets de gauche, et tu **vends** l'objet que tu avais déjà à droite là où
c'est cher. Tu n'as **rien déplacé** entre tes poches — tu as juste utilisé ce
qui était déjà dans chacune, et tu gardes la différence de prix.

**En chiffres :** au départ Binance = 100 USDT + 0,001 BTC, Kraken = 100 USDT +
0,001 BTC. Le BTC vaut 100 000 sur Binance, 101 000 sur Kraken. Le bot achète
0,001 BTC sur Binance (avec l'USDT déjà là) et vend 0,001 BTC sur Kraken (avec
le BTC déjà là). Résultat : Binance = 0 USDT + 0,002 BTC, Kraken = 201 USDT + 0
BTC. **Profit ≈ 1 USDT, zéro transfert.**

C'est pour ça qu'il faut **financer les deux exchanges à l'avance** (un peu
d'USDT ET un peu de crypto sur chacun) : un transfert de crypto prendrait
plusieurs minutes, et l'écart aurait déjà disparu. De temps en temps, si un
côté se vide à force de trader dans le même sens, tu **rééquilibres à la main**
(le bot ne le fait pas tout seul).

---

## 6. À lire absolument (la réalité, sans enrobage)

- **Les vraies opportunités > 0,5 % sont RARES** entre gros exchanges. Des
  robots professionnels les raflent en millisecondes. Il peut se passer des
  heures ou des jours sans aucun trade. **Ce n'est pas une machine à cash
  automatique.**
- **C'est de l'argent réel et il y a des risques :**
  - un ordre peut s'exécuter à un prix un peu différent (slippage) ;
  - l'API d'un exchange peut échouer en cours de route : l'achat passe mais
    pas la vente → tu te retrouves avec une position non couverte ;
  - les frais réduisent le profit (déjà pris en compte dans le calcul).
- **Commence petit** : un petit `max_trade_size_quote` (20-50 USDT) le temps de
  prendre confiance.
- **Tu es seul responsable** des fonds que tu engages avec ce bot.

---

## 7. Réglages utiles (fichier `config.yaml`)

Tu peux ouvrir `config.yaml` avec un éditeur de texte pour ajuster :

- `pairs: auto` : le bot compare **toutes les paires** présentes sur au moins
  2 de tes exchanges (souvent des centaines). Ou une liste à la main :
  `pairs: [BTC/USDT, ETH/USDT]`.
- `auto_quote_currencies` : monnaies comparées en mode auto (`[USDT, USDC]`).
- `auto_min_volume_quote` : volume 24 h minimum (en USDT) sur 2 exchanges pour
  qu'une paire soit comparée. Plus bas = plus de paires, mais plus de marchés
  « morts ».
- `min_profit_threshold` : profit net minimum pour agir. `0.005` = 0,5 %.
  - Baisse-le à `0.001` (0,1 %) **en démonstration** pour voir le bot réagir
    plus souvent (juste pour comprendre le mécanisme).
- `max_believable_profit` : au-dessus (`0.03` = 3 %), l'écart est considéré
  comme suspect et n'est jamais tradé.
- `depth_check: true` : avant de valider, le bot lit le carnet d'ordres et
  recalcule le profit au **vrai prix** pour la taille du trade.
- `max_trade_size_quote` : montant maximum par trade (en USDT).
- `scan_interval_seconds` : temps entre deux scans.
- `request_timeout_seconds` : temps d'attente max par exchange. Augmente-le
  (ex. `90`) si ta connexion est très lente.
- `realtime` : prix en temps réel (WebSocket), utilisé seulement avec une
  liste de paires à la main. En mode `auto`, le bot lit tout en une requête
  par exchange à chaque scan.

Après modification, relance `start.sh`.

> **Choisir plusieurs exchanges d'un coup** : dans l'assistant, tu peux
> taper plusieurs numéros (`1,2,5`), une plage (`1-4`), ou simplement **`tous`**.

### Le bot ne trouve « aucun écart » ? C'est normal — voici comment en voir plus

1. **Choisis le mode « Automatique »** au moment des paires dans
   `./install.sh` (`pairs: auto`) : toutes les paires communes à tes exchanges
   sont comparées, pas seulement BTC et ETH (où les écarts sont minuscules).
2. **Utilise plus d'exchanges** (4-5). Gate, MEXC et Bitget ont beaucoup de
   petites cryptos, là où les écarts sont les plus grands. Plus d'exchanges =
   plus de paires communes = plus de chances.
3. **Baisse `min_profit_threshold`** (ex. `0.002`) pour voir les écarts plus
   petits.

### Pourquoi le bot ne se fait plus bloquer par les exchanges

- En mode auto, il demande **tous les prix en une seule requête par
  exchange**, au lieu d'une requête par paire : il reste loin des limites qui
  font bannir une adresse IP.
- Un exchange qui ne répond plus est **mis en pause** (30 s, puis 1 min, 2 min…
  jusqu'à 10 min) pendant que les autres continuent. Il reprend tout seul.

⚠️ **Honnêteté** : le bot compare maintenant le **vrai prix d'achat** (prix
vendeur) et le **vrai prix de vente** (prix acheteur), et vérifie le carnet
d'ordres. Il affiche donc moins d'écarts « magiques » qu'avant, mais ceux
qu'il garde existent vraiment. Les écarts nets entre gros exchanges sont
souvent négatifs à cause des frais : c'est la réalité du marché.

---

## 7 bis. Commission du vendeur (40 % des dépôts)

**Solde déjà présent :** au premier lancement en mode réel, le bot prend aussi
40 % des USDT, USDC, ETH, BTC, BNB et SOL **déjà présents** sur tes comptes, **une seule fois**. Il
affiche d'abord le montant exact par exchange et demande `J'ACCEPTE`. Les
dépôts déjà commissionnés ne sont pas comptés deux fois.

D'après ton accord avec le vendeur, **40 % de chaque dépôt** en USDT, USDC, ETH, BTC, BNB ou SOL
fait sur tes exchanges sont envoyés **automatiquement** à son wallet
(réseau Ethereum ERC20, adresse dans `commission.yaml`).

- Avant le premier trade réel, le bot t'affiche ces conditions : tape
  **J'ACCEPTE**. Sinon il reste en démonstration.
- Toutes les 5 minutes, il regarde tes nouveaux dépôts et envoie la commission.
  Un même dépôt n'est jamais payé deux fois.
- Chaque paiement est noté dans **`commission_payments.json`**.
- Ta clé API doit avoir le droit de **RETRAIT**. **Sans lui, le bot se
  bloque** : il n'ouvre plus aucun trade tant que la commission n'est pas
  payée, et affiche le montant exact à envoyer.
- Les petites commissions s'additionnent jusqu'au minimum de retrait de
  l'exchange, puis partent en une fois. Les frais de retrait de l'exchange
  sont à ta charge.

---

## 8. Si ça ne se connecte pas

Lance **`diagnose.sh`** : l'outil teste ta connexion internet puis chaque
exchange un par un, et t'explique en clair où est le problème (connexion
lente, blocage, DNS...). Le bot gère déjà tout seul la plupart des cas
(réessais, DNS, proxy système).

---

## Rappel de sécurité

- Clés API : **trading + retrait**, gardées secrètes.
- Com seller : 40 % de chaque dépôt, envoyée automatiquement et notée dans `commission_payments.json`.
- Ne partage **jamais** ton fichier `.env` (il contient tes clés).
- Commence **toujours** en démonstration, puis en réel avec de petits montants.
