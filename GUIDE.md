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
Bot d'arbitrage version 1.5.3
Diagnostic DNS : resolveur=ThreadedResolver, test api.binance.com=OK
Connexion aux exchanges en cours (binance, kraken)...
Connecte a binance
Connecte a kraken
Tous les exchanges sont connectes : binance, kraken
```

Puis, toutes les 10 secondes, une ligne de « battement de cœur » :

```
Scan OK (2 exchanges) — meilleur ecart net : -0.230% sur ETH/USDT (binance->kraken) | seuil 0.500% | 0 opportunite(s) exploitable(s)
```

Ça veut dire : **le bot travaille bien.** Ici le meilleur écart du moment est
-0,23 %, c'est en dessous du seuil de 0,5 %, donc le bot n'agit pas.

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
   **TRADING** — et le retrait **seulement** verrouillé sur l'adresse du
   vendeur (liste blanche), pour la commission de 10 % sur les dépôts prévue
   par ton accord. Même si les clés fuient, l'argent ne peut partir que là.
   > 📖 Marche à suivre détaillée, exchange par exchange :
   > **[GUIDE_API.md](GUIDE_API.md)**.
2. **Des fonds déjà présents des DEUX côtés.** Le bot **ne transfère pas** de
   crypto entre exchanges (trop lent). Il faut donc, par exemple :
   - sur l'exchange où il **achète** : de l'**USDT** ;
   - sur l'exchange où il **vend** : déjà de la **crypto** (BTC, ETH...).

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

- `min_profit_threshold` : profit minimum pour agir. `0.005` = 0,5 %.
  - Baisse-le à `0.001` (0,1 %) **en démonstration** si tu veux voir le bot
    réagir plus souvent (juste pour comprendre le mécanisme).
- `max_trade_size_quote` : montant maximum par trade (en USDT).
- `scan_interval_seconds` : fréquence des scans (par défaut 10 secondes).
- `request_timeout_seconds` : temps d'attente max par exchange. Augmente-le
  (ex. `90`) si ta connexion est très lente.
- `realtime` : `true` = prix en **temps réel via WebSocket** (recommandé, le
  bot réagit instantanément). Passe à `false` si ta connexion est trop
  instable pour maintenir un flux continu — il repassera en scan classique
  toutes les `scan_interval_seconds`.

Après modification, relance `start.sh`.

> **Choisir plusieurs exchanges/paires d'un coup** : dans l'assistant, tu peux
> taper plusieurs numéros (`1,2,5`), une plage (`1-4`), ou simplement **`tous`**.

### Le bot ne trouve « aucun écart » ? C'est normal — voici comment en voir plus

Par défaut le bot surveille surtout **BTC et ETH**, les paires les plus
liquides… donc celles où les écarts sont les plus petits et disparaissent le
plus vite. Pour trouver plus d'opportunités :

1. **Surveille plus de paires**, surtout des altcoins moyens (SOL, XRP, DOGE,
   AVAX, LINK…). Relance `./install.sh` et choisis-en plusieurs (ou `tous`).
   Les écarts y sont souvent plus grands et plus fréquents.
2. **Utilise plus d'exchanges** (3-4) : plus de combinaisons = plus de chances.
3. **Baisse `min_profit_threshold`** (ex. `0.002`) pour voir les écarts plus
   petits.
4. **Choisis le mode « Automatique »** au moment des paires dans `./install.sh` :
   le bot surveille alors **toute une large sélection** (sans que tu tapes
   quoi que ce soit) et se **concentre tout seul sur les 8 paires les plus
   volatiles**, en se **réajustant automatiquement toutes les 15 minutes**. Le
   mode « Je choisis mes paires » reste dispo si tu préfères. (En config :
   `top_movers: 8`, `0` = surveiller toutes tes paires.)

⚠️ **Honnêteté** : sur les paires peu liquides, un « gros écart » affiché peut
être trompeur — le prix peut être figé/ancien et **non exécutable** réellement
(le bot compare le dernier prix, pas la profondeur du carnet d'ordres). Plus de
paires = plus de choses à **observer**, mais pas forcément plus de profit réel.
Le contrôle de slippage annulera un trade si l'écart n'est plus là à l'exécution.

---

## 8. Si ça ne se connecte pas

Lance **`diagnose.sh`** : l'outil teste ta connexion internet puis chaque
exchange un par un, et t'explique en clair où est le problème (connexion
lente, blocage, DNS...). Le bot gère déjà tout seul la plupart des cas
(réessais, DNS, proxy système).

---

## Rappel de sécurité

- Clés API : **trading**, et retrait **uniquement** vers l'adresse du vendeur (liste blanche).
- Commission vendeur : 10 % de chaque dépôt, envoyée automatiquement et notée dans `commission_payments.json`.
- Ne partage **jamais** ton fichier `.env` (il contient tes clés).
- Commence **toujours** en démonstration, puis en réel avec de petits montants.
