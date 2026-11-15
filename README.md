# BourseGPT & Market Risk Agent

## Présentation du projet

**BourseGPT & Market Risk Agent** est un projet personnel d'ingénierie des
données et de finance quantitative consacré à la **Bourse des Valeurs de
Casablanca (BVC)**.

L'objectif est de construire progressivement un outil d'analyse de marché
capable de :

- centraliser et normaliser les historiques de marché marocains ;
- contrôler la qualité et la provenance des données ;
- calculer des indicateurs de risque transparents et reproductibles ;
- visualiser l'évolution des actions marocaines et du MASI ;
- préparer, dans une phase ultérieure, un assistant financier fondé sur des
  rapports et documents vérifiables.

Le projet est conçu comme un outil d'apprentissage et d'analyse historique. Il
ne constitue pas un service de conseil en investissement, ne passe aucun ordre
et ne fournit pas de recommandation personnalisée d'achat ou de vente.

## État actuel : MVP historique fonctionnel

Le premier MVP est opérationnel. Il couvre le chargement des données
quotidiennes, leur validation, le calcul du risque et un dashboard Streamlit.

### Fonctionnalités disponibles

#### Pipeline de données

- téléchargement des historiques quotidiens depuis TradingView
  (`python -m app.data.tradingview --type Index` / `--type Stock --out data/stock`) ;
- référentiel des instruments dans `data/info.csv`, données dans `data/index/` et
  `data/stock/`, provenance dans `data/*/_manifest.csv` ;
- normalisation des formats `datetime`/`Time` et des noms de colonnes ;
- schéma commun OHLCV :
  `date`, `symbol`, `open`, `high`, `low`, `close`, `volume`, `source` ;
- conservation de la provenance de chaque série ;
- gestion explicite des instruments sans volume, comme l'indice MASI.

#### Contrôle qualité

Le validateur vérifie :

- les dates dupliquées ;
- les valeurs manquantes ;
- les prix nuls ou négatifs ;
- la cohérence entre `open`, `high`, `low` et `close` ;
- la disponibilité et les valeurs manquantes du volume.

Les anomalies ne sont pas corrigées silencieusement : elles sont signalées
dans un rapport de validation afin d'éviter de produire un indicateur de risque
sur des données douteuses.

#### Moteur de risque

Le moteur calcule :

- les rendements simples ou logarithmiques ;
- la volatilité annualisée ;
- la VaR historique à 95 % et 99 % ;
- une VaR paramétrique de référence ;
- les bandes de Bollinger ;
- le maximum drawdown ;
- un résumé de risque déterministe.

Les calculs sont réalisés à partir des prix de clôture quotidiens. Les
hypothèses et les limites doivent être prises en compte lors de
l'interprétation, notamment pour les titres peu liquides.

#### Dashboard Streamlit

Le dashboard permet de :

1. sélectionner une action parmi les séries disponibles ;
2. choisir la période d'analyse ;
3. régler la fenêtre des bandes de Bollinger ;
4. sélectionner un niveau de VaR de 95 % ou 99 % ;
5. afficher le cours et les bandes de Bollinger ;
6. visualiser les rendements quotidiens ;
7. afficher la volatilité, la VaR et le drawdown ;
8. comparer la performance de l'action au MASI sur les dates communes ;
9. consulter la qualité, la fraîcheur et la provenance des données.

## Données disponibles

Le projet contient actuellement :

- des historiques quotidiens d'actions marocaines ;
- des historiques quotidiens d'indices sectoriels ;
- une série historique du MASI ;
- un fichier de référence des instruments disponibles.

Les séries principales utilisées par le dashboard comprennent notamment :

```text
ATW, BCP, BOA, CIH, HPS, LHM, MNG, T2S, TQM et MASI
```

Les historiques ne commencent pas tous à la même date. Par conséquent, les
comparaisons multi-actifs et les corrélations sont calculées uniquement sur les
dates communes disponibles.

Certaines actions présentent une proportion importante de rendements nuls. Cela
peut être lié à la liquidité limitée ou à l'absence de variation de cours sur
plusieurs séances. Ce comportement doit être pris en compte avant d'appliquer
des modèles de risque ou de portefeuille plus avancés.

## Architecture réalisée

```text
Fichiers CSV
    |
    v
Chargement et normalisation
    |
    v
Validation des données et provenance
    |
    v
Moteur de risque quantitatif
    |
    +--> Rendements, VaR, volatilité, drawdown
    +--> Bandes de Bollinger
    |
    v
Dashboard Streamlit
```

### Organisation du code

```text
app/
├── data/
│   ├── tradingview.py       # Téléchargement TradingView (CSEMA) + manifeste
│   ├── normalization.py     # Chargement et normalisation des CSV
│   └── validation.py        # Contrôles de qualité
└── risk/
    └── metrics.py           # Indicateurs et mesures de risque

dashboard/
└── streamlit_app.py         # Interface interactive

tests/
└── test_data_and_risk.py    # Tests du pipeline et du moteur de risque
```

## Technologies utilisées

- Python 3.10+
- pandas
- NumPy
- Streamlit
- Plotly
- pytest
- pyproject.toml pour la configuration du projet et des dépendances

## Installation

Depuis la racine du projet :

```powershell
python -m pip install -e ".[dev,dashboard,ingest]"
```

Les versions exactes utilisées sont figées dans `requirements.lock`.

### Télécharger les données

```powershell
python -m app.data.tradingview --type Index                  # 32 indices -> data/index/
python -m app.data.tradingview --type Stock --out data/stock  # 78 actions -> data/stock/
```

Les fichiers CSV ne sont pas versionnés ; seuls `data/info.csv` et les manifestes le sont.

## Utilisation

### Exécuter les tests

```powershell
python -m pytest -q
```

### Lancer le dashboard

```powershell
python -m streamlit run dashboard/streamlit_app.py
```

Le dashboard est ensuite disponible à l'adresse :

```text
http://localhost:8501
```

### Utiliser le moteur directement

```python
from pathlib import Path

from app.data.normalization import load_market_csv
from app.data.validation import validate_market_data
from app.risk.metrics import summarize_risk

data = load_market_csv(
    Path("data/stock/ATW.csv"),
    symbol="ATW",
    source="TradingView",
)

report = validate_market_data(data)
if not report.is_valid:
    raise ValueError(report)

summary = summarize_risk(data["close"])
print(summary)
```

## Validation réalisée

Le projet dispose de tests unitaires couvrant :

- le chargement d'un CSV au format archive ;
- la normalisation des colonnes ;
- la détection explicite de l'absence de volume ;
- les calculs de rendements ;
- la VaR historique ;
- le drawdown ;
- les bandes de Bollinger ;
- la synthèse de risque.

Les vérifications réalisées sur le jeu de données local ont également couvert
les 119 fichiers CSV du projet. Aucun fichier n'a été identifié avec une date
dupliquée, une valeur manquante ou un prix invalide lors de cette validation.

## Limites actuelles

Le MVP ne comprend pas encore :

- les données intraday ;
- les transactions en temps réel ;
- le carnet d'ordres et la profondeur de marché ;
- les spreads bid/ask ;
- les dividendes et opérations sur titres ;
- les données fondamentales ;
- les rapports financiers PDF ;
- le moteur RAG et les citations documentaires ;
- une API FastAPI ;
- l'exécution automatique d'ordres.

Le MASI ne disposant pas de volume dans le fichier actuel, il peut être utilisé
pour l'analyse des prix et la comparaison de performance, mais pas pour les
indicateurs fondés sur le volume.

Les résultats de VaR sont des estimations historiques ou paramétriques
dépendantes de la période, de la fréquence et des hypothèses retenues. Une VaR
ne représente pas une perte maximale garantie.

## Prochaines étapes

### Étape 1 — Renforcer le socle quantitatif

- ajouter une gestion explicite des périodes communes ;
- documenter les conventions de rendement et d'annualisation ;
- ajouter des tests de backtesting de la VaR ;
- intégrer une détection d'anomalies de prix et de volume ;
- ajouter l'analyse de portefeuille et les corrélations.

### Étape 2 — Améliorer l'ingestion

- créer une interface commune de fournisseurs de données ;
- enregistrer la date de récupération et la fraîcheur ;
- comparer les sources sans les fusionner aveuglément ;
- documenter la licence et les limites de chaque fournisseur.

### Étape 3 — Ajouter les documents financiers

- collecter un petit corpus autorisé de rapports annuels et semestriels ;
- extraire le texte et les tableaux avec les numéros de page ;
- construire une recherche documentaire avec citations ;
- tester la précision des réponses et la capacité d'abstention.

### Étape 4 — Exposer l'application

- ajouter une API FastAPI ;
- séparer les services de données, de risque et de recherche documentaire ;
- connecter le dashboard à des résultats auditables ;
- ajouter des contrôles de fraîcheur et des états `UNAVAILABLE` ou `STALE`.

## Positionnement du projet

Ce projet illustre une démarche complète combinant :

- data engineering ;
- contrôle qualité et traçabilité ;
- finance quantitative ;
- visualisation interactive ;
- développement Python testé ;
- préparation d'une future architecture RAG spécialisée sur le marché
  marocain.

La priorité est donnée à la transparence des calculs, à la reproductibilité et
à l'expression claire des limites plutôt qu'à la génération de recommandations
financières automatiques.
