# BourseGPT & Market Risk Agent (Bourse de Casablanca)
**Projet Personnel d'Apprentissage (2026)**

---

## 1. Vue d'Ensemble du Projet

**BourseGPT & Market Risk Agent** est un système complet d'intelligence artificielle appliquée à la finance de marché, adapté spécifiquement au marché financier marocain (**Bourse des Valeurs de Casablanca - BVC**). 

Le projet combine :
* **Ingénierie de données (Data Engineering) :** Ingestion temps réel/différé des cours du MASI avec résilience (Fallback).
* **Finance Quantitative (Quant Risk) :** Calcul d'indicateurs de risque (VaR, Bandes de Bollinger) et détection d'anomalies sur les séries temporelles.
* **Traitement du Langage Naturel (RAG & NLP) :** Assistant financier intelligent capable d'analyser les rapports financiers de l'AMMC et des sociétés cotées tout en citant ses sources.
* **Garde-fous & Auditability (LLMOps) :** Vérification de la factualité des réponses pour éviter les hallucinations financières.
* **Architecture Web moderne :** Backend REST asynchrone avec FastAPI et Dashboard interactif avec Streamlit.

---

## 2. Architecture Technique & Flux de Données

```text
[ Sources de Données ] ──(Cascade Fallback)──> [ Pipeline de Données ]
(BVCscrap / yfinance / Synthétique)                     │
                                                         ▼
               ┌─────────────────────────────────────────┴─────────────────────────────────────────┐
               ▼                                                                                   ▼
 [ Quantitative Risk Engine ]                                                            [ Financial RAG Engine ]
 (VaR, Bollinger, Anomalies)                                                             (PDF Parser, VectorDB)
               │                                                                                   │
               └─────────────────────────────────────────┬─────────────────────────────────────────┘
                                                         ▼
                                          [ Couche d'Audit & Factualité ]
                                           (Guardrails & Anti-hallucination)
                                                         │
                                                         ▼
                                                [ Backend API FastAPI ]
                                                         │
                                                         ▼
                                              [ Interface Streamlit ]
```

---

## 3. Décomposition des Briques Techniques

### A. Pipeline de Données avec Fallback en Cascade
Afin d'assurer une haute disponibilité du système sur le marché casablancais :

1. **Source Principale (`BVCscrap`) :** Extraction web directe depuis les portails locaux et le site de la BVC pour récupérer les cours, carnets d'ordres, dividendes et poids de l'indice MASI.
2. **Source Secondaire (`yfinance`) :** Tentative de récupération des tickers marocains avec le suffixe `.MA` (ex: `ATW.MA` pour Attijariwafa Bank, `IAM.MA` pour Maroc Telecom) en cas de défaillance du scraping.
3. **Fallback Ultime (Données Synthétiques) :** Générateur statistique basé sur un **Mouvement Brownien Géométrique (GBM)** calibré sur la volatilité historique du MASI pour éviter tout blocage du système hors séance ou lors de pannes d'API.

---

### B. Moteur de Risque Quantitatif (Quant Risk Engine)

* **Value at Risk (VaR 95% / 99%) :** Calcul de la perte maximale potentielle à un horizon donné (historique et Cornish-Fisher), ajusté aux contraintes de liquidité du marché marocain.
* **Bandes de Bollinger :** Calcul de la moyenne mobile simple à 20 jours ($SMA_{20}$) et des bornes à $\pm 2\sigma$ pour détecter les zones de surachat/survente.
* **Détection d'Anomalies :** Surveillance des variations de cours dépassant les seuils de réservation officiels de la BVC ($\pm 6\%$ ou $\pm 10\%$) et détection de pics de volumes anormaux via $Z\text{-score}$ ou `IsolationForest`.

---

### C. Assistant RAG & Base de Connaissances Marocaine

* **Documents Ingérés :**
  * Rapports financiers annuels/semestriels déposés auprès de l'**AMMC** (Autorité Marocaine du Marché des Capitaux).
  * Communiqués de presse des entreprises cotées au MASI 20 (Résultats RNPG, PNB bancaire).
  * Notes de recherche et d'analyse financière.
* **Recherche Vectorielle & Citation :** Indexation des chunks de texte dans une base vectorielle (**Qdrant** / **Chroma**). Chaque réponse générée par le LLM inclut des citations explicites de la source (`[Rapport_ATW_2024.pdf, Page 12]`).

---

### D. Couche d'Audit & Guardrails

* **Vérification de Factualité :** Validation que les chiffres annoncés par le LLM correspondent strictement aux données extraites des rapports financiers.
* **Conformité Réglementaire :** Interdiction stricte de délivrer des conseils d'achat/vente directs, avec ajout automatique d'avertissements de risque.

---

### E. Application FastAPI + Streamlit

* **Backend FastAPI :** Expose les endpoints REST (`/api/v1/risk/var`, `/api/v1/chat`, `/api/v1/data/ticks`).
* **Frontend Streamlit :**
  * *Onglet Dashboard Financier :* Graphiques interactifs (Plotly) du MASI, indicateurs de risque en temps réel.
  * *Onglet Chatbot BourseGPT :* Interface de chat RAG avec affichage dynamique des sources citées.

---

## 4. BVCscrap : Rôle & Analyse de Pertinence

Le package [BVCscrap](https://github.com/AmineAndam04/BVCscrap) est une bibliothèque Python dédiée au marché marocain.

### Fonctions Clés & Utilité

| Fonction | Description | Utilité dans le Projet |
| --- | --- | --- |
| `bvc.loadata('BCP')` | Historique des cours (Date, Cours, Min, Max, Vol) | Ingestion pour calcul de la VaR et des Bandes de Bollinger |
| `bvc.loadmany(['BCP', 'CIH'])` | Comparatif multi-actions sur une période | Analyse de portefeuille et corrélations |
| `bvc.getIntraday('MASI')` | Ticks minute par minute de la séance | Alimentation des graphiques temps réel sur Streamlit |
| `bvc.getCours("BOA")` | Carnet d'ordres et limites | Suivi de séance en direct |
| `bvc.getKeyIndicators('BOA')` | Ratios financiers, actionnariat | Enrichissement du contexte pour le RAG |
| `bvc.getDividend("BOA")` | Historique des dividendes détachés | Analyse fondamentale pour l'assistant |
| `bvc.getPond()` | Poids des actions dans le MASI | Calibration du générateur synthétique et calculs d'indices |

---

## 5. Feuille de Route d'Apprentissage (Roadmap)

### Étape 1 : Data Engineering & Ingestion
- [ ] Installer et tester `BVCscrap` sur quelques actions phares (`ATW`, `IAM`, `BCP`).
- [ ] Construire la classe Python `DataPipeline` gérant la stratégie de fallback en cascade (`BVCscrap` → `yfinance` → `Synthetic Generator`).
- [ ] Structurer les données sous forme de DataFrames `pandas`.

### Étape 2 : Quantitative Risk Engine
- [ ] Écrire le module de calcul de la VaR Historique et Paramétrique.
- [ ] Implémenter le calcul des Bandes de Bollinger.
- [ ] Développer un module simple de détection d'anomalies de volume/prix.

### Étape 3 : Financial RAG Engine
- [ ] Collecter un jeu de données de 5 à 10 rapports financiers PDF d'entreprises du MASI.
- [ ] Mettre en place la base vectorielle locale (`Qdrant` ou `Chroma`).
- [ ] Construire la chaîne RAG avec citation automatique de la source via `LangChain` ou `LangGraph`.

### Étape 4 : API & Dashboard
- [ ] Développer l'API REST avec `FastAPI` pour exposer le moteur de risque et le chatbot.
- [ ] Créer le Dashboard `Streamlit` intégrant les graphiques `Plotly` et l'interface de chat.