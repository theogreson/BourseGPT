# BourseGPT & Market Risk Agent

Projet personnel d'ingénierie des données et de finance quantitative consacré à la
**Bourse des Valeurs de Casablanca (BVC)** : historiques quotidiens, contrôle qualité,
indicateurs de risque reproductibles, dashboard et API, déployables derrière HTTPS.

Outil d'apprentissage et d'analyse historique : pas de conseil en investissement, aucun
ordre passé, aucune recommandation d'achat ou de vente.

## État actuel

| Bloc | Contenu | État |
|---|---|---|
| Données | téléchargement TradingView, mises à jour incrémentales, référentiel, manifestes | fait |
| Qualité | couverture du calendrier BVC, statut de liquidité par série | fait |
| Risque | volatilité, VaR historique et paramétrique, drawdown, refus des séries inadaptées | fait |
| Backtest | VaR glissante, test de Kupiec | fait |
| Portefeuille | rendements alignés, VaR, drawdown, corrélations, vue sectorielle | fait |
| API + Docker | FastAPI, PostgreSQL, Nginx HTTPS avec login (stack locale) | fait |
| Déploiement Azure | réseau, VM, base privée, verrou de sortie des conteneurs (Mini Projet 4) | fait ; Let's Encrypt et IAM à faire |
| Documents (RAG) | rapports AMMC avec citations | plus tard |

La feuille de route détaillée est dans [TODO.md](TODO.md).

## Démarrage rapide

Deux façons de lancer le projet. Toutes les commandes se tapent dans PowerShell, à la racine
du projet.

### Option A — stack complète avec Docker (HTTPS, login, PostgreSQL)

Prérequis : **Docker Desktop lancé** (icône de la baleine dans la barre des tâches) et les
données présentes dans `data/` (sinon voir « Télécharger ou mettre à jour les données »).

1. **Une seule fois** : créer le fichier des mots de passe, puis remplacer chaque valeur.

   ```powershell
   copy .env.example .env
   ```

2. **Démarrer** (le premier lancement construit les images, ce qui prend quelques minutes) :

   ```powershell
   docker compose up -d --build
   ```

   - `up` crée et démarre les conteneurs ;
   - `-d` les lance en arrière-plan et rend la main au terminal ;
   - `--build` reconstruit les images si le code a changé (sans effet sinon).

3. **Ouvrir** **https://localhost**. Le navigateur signale un certificat non fiable, ce qui
   est normal en local (certificat auto-signé) : cliquer sur « Avancé », puis « Continuer ».
   Se connecter avec `BASIC_AUTH_USER` / `BASIC_AUTH_PASSWORD` de `.env`.
   Le dashboard est sur `/`, la documentation de l'API sur `/api/docs`.

4. **Arrêter** :

   ```powershell
   docker compose down
   ```

   La base de données est conservée. `docker compose down -v` la supprime aussi ; elle sera
   rechargée depuis `data/` au prochain démarrage.

Commandes utiles :

| Commande | Effet |
|---|---|
| `docker compose ps` | état des services (`healthy` = prêt) |
| `docker compose logs -f nginx` | journaux d'un service en direct (`api`, `dashboard`, `db`, `loader`) |
| `docker compose logs loader` | résultat du chargement des données dans PostgreSQL |
| `docker compose restart dashboard` | redémarrer un seul service |
| `docker compose up -d` | recharger `data/` dans la base après une mise à jour des données |

En cas de problème :

- `failed to connect to the docker API` : Docker Desktop n'est pas lancé.
- `set POSTGRES_PASSWORD in .env` : le fichier `.env` manque ou est incomplet.
- La page ne répond pas juste après le démarrage : attendre que `docker compose ps` affiche
  `healthy` pour `api` et `dashboard`.
- Port 80 ou 443 déjà utilisé : arrêter le programme qui l'occupe (IIS, Skype, un autre serveur web).

### Option B — sans Docker (CSV, pour développer)

```powershell
.venv\Scripts\activate
python -m streamlit run dashboard/streamlit_app.py   # dashboard sur http://localhost:8501
uvicorn app.api.main:app --reload                    # API sur http://localhost:8000/docs
```

Sans Docker, il n'y a ni HTTPS ni login, et les données sont lues directement depuis les CSV.

## Données

- **Source unique : TradingView** (code `CSEMA`), via la bibliothèque non officielle
  `tvdatafeed`. Les limites observées et les conditions d'utilisation sont décrites dans
  [docs/data_sources.md](docs/data_sources.md).
- **123 instruments** : 82 actions et 41 indices, historique à partir du 2012-03-26.
- Organisation :

```text
data/
├── info.csv            # référentiel : symbole, type, nom, secteur, devise (versionné)
├── stock/              # une CSV par action + _manifest.csv + _quality.csv
└── index/              # une CSV par indice + _manifest.csv + _quality.csv
```

Seuls `info.csv`, les manifestes et les rapports qualité sont versionnés. Les CSV de prix ne
le sont pas : les données TradingView ne doivent pas être redistribuées. Pour la même raison,
l'application déployée est entièrement derrière un login.

### Points d'attention

- **Liquidité.** TradingView ne produit une barre que les jours où le titre a été échangé.
  Chaque série est comparée au calendrier des séances (les dates du MASI) et classée
  `LIQUID`, `THIN`, `ILLIQUID` ou `INSUFFICIENT`. Les seuils sont documentés dans
  [app/data/validation.py](app/data/validation.py).
- **Refus plutôt qu'estimation.** Sur une série `ILLIQUID` ou avec moins de 250 rendements,
  le moteur de risque renvoie `UNAVAILABLE` sans aucun chiffre. Une série `THIN` donne
  `CAUTION`.
- **Ajustements rétroactifs.** TradingView réajuste parfois tout l'historique après une
  opération sur titre (cas BOA, −2,3 %). La mise à jour incrémentale le détecte et
  retélécharge la série complète.
- Les colonnes `ISIN` et `ListingDate` de `info.csv` sont vides volontairement : elles doivent
  venir de la cote officielle de la BVC, jamais être déduites.

## Méthodes de risque

Conventions répétées dans chaque résultat (`RiskSummary`) :

- rendements simples quotidiens, horizon 1 séance, annualisation √252 ;
- VaR historique : quantile empirique sans interpolation (`numpy`, `method="lower"`) ;
- VaR paramétrique : loi normale, moyenne nulle, écart-type de l'échantillon ;
- 95 % et 99 % toujours rapportés ;
- la VaR est un seuil issu d'un modèle, pas une perte maximale.

Exemple de backtest (détails et paramètres dans [docs/backtest_results.md](docs/backtest_results.md)) :
VaR historique 95 % sur ATW, fenêtre de 250 rendements, 2013-04-02 → 2026-11-13 :
168,6 dépassements attendus, 190 observés, Kupiec p = 0,096 (non rejeté). La VaR
paramétrique 99 % est rejetée sur les quatre séries testées : les queues de distribution
sont plus épaisses que la loi normale.

## Organisation du code

```text
app/
├── data/
│   ├── tradingview.py     # téléchargement et mise à jour incrémentale
│   ├── providers.py       # interface commune des fournisseurs de données
│   ├── catalog.py         # instruments disponibles (référentiel + manifestes)
│   ├── calendar.py        # calendrier des séances BVC
│   ├── normalization.py   # chargement et normalisation des CSV
│   ├── validation.py      # contrôles qualité et statut de liquidité
│   ├── quality.py         # rapports _quality.csv
│   ├── store.py           # lecture des données : CSV ou PostgreSQL
│   └── load_db.py         # chargement de data/ dans PostgreSQL
├── risk/
│   ├── metrics.py         # rendements, VaR, volatilité, drawdown, Bollinger
│   ├── backtest.py        # backtest de la VaR, test de Kupiec
│   └── portfolio.py       # portefeuille et corrélations
└── api/
    └── main.py            # API FastAPI en lecture seule

dashboard/streamlit_app.py # vues Instrument, Portefeuille, Corrélations et secteurs
deploy/                    # configuration Nginx et PostgreSQL
docker-compose.yml         # stack complète
tests/                     # 74 tests
```

## Installation

Python 3.10+ dans un environnement virtuel (les versions exactes sont dans `requirements.lock`) :

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[dev,dashboard,api,db,ingest]"
```

## Utilisation

### Télécharger ou mettre à jour les données

```powershell
python -m app.data.tradingview --type Index --out data/index            # premier téléchargement
python -m app.data.tradingview --type Stock --out data/stock
python -m app.data.tradingview --type Stock --out data/stock --update   # seulement les nouvelles séances
python -m app.data.quality                                              # rapports qualité
python -m app.risk.backtest                                             # régénère docs/backtest_results.md
```

### Lancer le dashboard en local (sur les CSV)

```powershell
python -m streamlit run dashboard/streamlit_app.py
```

Le dashboard est alors disponible sur `http://localhost:8501`.

### Lancer l'API en local

```powershell
uvicorn app.api.main:app --reload
```

| Route | Contenu |
|---|---|
| `GET /health` | état de la source de données |
| `GET /instruments` | liste des instruments |
| `GET /market/prices/{symbol}?start=&end=` | prix et statut des données sur la période |
| `GET /risk/summary/{symbol}?start=&end=` | métriques de risque, statut et raisons d'un refus |

Documentation interactive : `http://localhost:8000/docs`.

### Stack complète (Docker)

Les étapes sont dans [Démarrage rapide](#démarrage-rapide), option A.

Sécurité de la stack :

- Nginx est le seul service joignable : HTTPS (TLS 1.2 et 1.3 uniquement), redirection
  HTTP → HTTPS, login, en-têtes de sécurité, limitation du débit ;
- PostgreSQL, l'API et le dashboard ne publient aucun port ; ils n'ont pas accès à internet ;
- l'API et le dashboard utilisent un compte PostgreSQL en lecture seule ;
- les conteneurs tournent sans privilèges root, avec un système de fichiers en lecture seule ;
- les mots de passe sont dans `.env`, qui n'est jamais versionné.

### Tests

```powershell
python -m pytest -q
```

Un test compare la lecture PostgreSQL à la lecture CSV. Il ne s'exécute que si
`TEST_DATABASE_URL` pointe vers une base jetable, car il vide les tables.

## Limites

Non implémenté :

- certificat Let's Encrypt et IAM Azure (bloc 10c) : le site déployé utilise encore un
  certificat auto-signé ; scripts de déploiement dans [deploy/azure/](deploy/azure/) ;
- données intraday, temps réel, carnet d'ordres, spreads ;
- dividendes et opérations sur titres (les prix TradingView sont ajustés sans détail) ;
- données fondamentales, rapports PDF, moteur RAG ;
- intégration continue et linters ;
- authentification par utilisateur (un seul login Nginx pour l'instant).

Le MASI n'a pas de volume. Il sert au calendrier et aux comparaisons de prix, pas aux
indicateurs fondés sur le volume.
