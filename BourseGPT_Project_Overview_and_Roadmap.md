# BourseGPT & Market Risk Agent
## Project Overview and Development Roadmap

**Project type:** Personal learning and portfolio project  
**Domain:** AI Engineering, Data Engineering, and Quantitative Finance  
**Market focus:** Bourse des Valeurs de Casablanca (BVC)  
**Status:** Proposed architecture — implementation and data-source capabilities must be validated

---

## 1. Project Overview

**BourseGPT & Market Risk Agent** is a proposed financial analysis application focused on the Moroccan stock market. It combines market-data ingestion, quantitative risk calculations, document-grounded question answering, and a web interface.

The goal is to build a system that can:

- Retrieve and validate historical market data for selected Moroccan-listed instruments.
- Calculate transparent, reproducible risk and technical indicators.
- Answer questions about financial reports using retrieval-augmented generation (RAG).
- Provide answers with traceable citations to source documents.
- Expose functionality through a REST API and an interactive dashboard.
- Clearly communicate data freshness, source limitations, and uncertainty.

This is a learning and analysis tool, not an automated trading system or a source of personalized investment advice.

## 2. Project Goals

### Primary goals

1. **Reliable data ingestion:** Retrieve market data from supported sources, normalize it, validate it, and record its provenance.
2. **Quantitative analysis:** Implement and test historical Value at Risk (VaR), parametric VaR, Bollinger Bands, and basic anomaly detection.
3. **Financial RAG:** Search financial reports and generate evidence-grounded answers with page-level citations.
4. **Auditable results:** Keep calculations deterministic where possible, validate outputs, and make missing or uncertain evidence visible.
5. **Accessible interface:** Provide a FastAPI backend and a Streamlit dashboard with interactive charts and a chat interface.

### Out of scope for the initial version

- Automated trading or order execution.
- Personalized buy/sell recommendations.
- Claims that simulated prices represent actual market observations.
- A guarantee of real-time data availability.
- Complex multi-agent orchestration before a simpler workflow is proven useful.

---

## 3. Proposed Architecture

```text
                   MARKET DATA PROVIDERS
             BVCscrap / validated alternatives
                            |
                            v
              +---------------------------+
              | Data Ingestion & Adapter  |
              | Normalization             |
              | Validation                |
              | Provenance Metadata       |
              +-------------+-------------+
                            |
                            v
              +---------------------------+
              | Historical Data Store     |
              +-------------+-------------+
                            |
                +-----------+-----------+
                |                       |
                v                       v
      +-------------------+   +------------------------+
      | Quant Risk Engine |   | Financial Document RAG |
      | Returns / VaR     |   | PDF extraction         |
      | Volatility        |   | Chunking and retrieval |
      | Drawdown / Stress |   | Answers with citations |
      | Bollinger Bands   |   |                        |
      +---------+---------+   +-----------+------------+
                |                         |
                +------------+------------+
                             v
              +---------------------------+
              | Validation & Audit Layer  |
              | Data and output checks    |
              | Citation checks           |
              | Clear failure states      |
              +-------------+-------------+
                            |
                            v
              +---------------------------+
              | FastAPI REST Backend      |
              +-------------+-------------+
                            |
                            v
              +---------------------------+
              | Streamlit + Plotly UI     |
              | Dashboard and AI chat     |
              +---------------------------+
```

The risk engine and RAG pipeline should remain separate modules. The LLM may interpret a question, select an appropriate tool, and explain results, but numerical financial metrics should be calculated by tested Python functions rather than guessed by the model.

## 4. Main Components

### 4.1 Market-data pipeline

The proposed provider strategy is:

1. **Primary candidate:** `BVCscrap`.
2. **Secondary candidate:** `yfinance`, where the required Moroccan instruments and data are actually available.
3. **Synthetic data:** For development, testing, and clearly labelled demonstrations only.

The current availability, functionality, coverage, licensing, and reliability of each provider must be tested before depending on it. Do not assume that every proposed `BVCscrap` function works in the installed version.

#### Provider abstraction

Keep provider-specific logic behind a common interface so the rest of the application does not depend directly on one package.

```python
class MarketDataProvider:
    def get_historical_prices(self, symbol, start_date, end_date):
        raise NotImplementedError
```

Possible implementations:

- `BVCscrapProvider`
- `YahooFinanceProvider`
- `SyntheticDataProvider`

The common interface should normalize output fields, not conceal differences in coverage, timestamps, or price definitions.

#### Data validation and provenance

Every dataset should carry relevant metadata, such as:

- Instrument symbol and identifier.
- Provider and retrieval timestamp.
- Latest observation timestamp.
- Currency and price definition.
- Data status: `LIVE`, `HISTORICAL`, `STALE`, `SYNTHETIC`, or `UNAVAILABLE`.
- Validation warnings and missing-data information.

Validate duplicates, missing dates, invalid prices, unexpected gaps, timestamp consistency, and schema changes.

**Important:** Synthetic observations must never be presented as real market data. In the production risk path, reject synthetic data or return no risk estimate. Synthetic data can be used in explicitly labelled tests and demonstrations.

### 4.2 Quantitative risk engine

Start with individual instruments and then extend to portfolios.

#### Initial metrics

- Daily simple or logarithmic returns, with the choice documented.
- Historical VaR at 95% and 99%.
- Parametric VaR, stating the distributional assumptions.
- Bollinger Bands using a 20-period simple moving average and ±2 standard deviations.
- Basic price and volume anomaly detection.
- Maximum drawdown as a useful additional portfolio metric.

#### Portfolio analysis

Once single-instrument calculations are validated, support user-defined portfolio weights. Calculate portfolio returns from aligned return series and the specified weights. Later additions may include correlations, scenario analysis, and risk contributions, with their assumptions documented.

#### Risk-model validation

- Write tests with small datasets whose expected answers can be independently calculated.
- Specify the observation window, return convention, confidence level, horizon, and currency for each VaR result.
- Check data sufficiency and fail clearly when observations are missing or unsuitable.
- Add historical VaR exceedance analysis / backtesting after the basic calculations work.
- Explain that VaR is a model-based threshold, not a maximum possible loss.

Any market-specific price-movement limits must be verified against applicable official rules before being hard-coded.

### 4.3 Financial RAG engine

The RAG system should answer questions grounded in selected financial documents, such as annual and interim reports or company announcements.

#### Proposed workflow

1. Collect a small, permitted set of source documents.
2. Extract text and tables from PDFs.
3. Preserve document name, company, reporting period, page number, and relevant section metadata.
4. Split content into retrievable chunks.
5. Generate embeddings and store them in a vector database.
6. Retrieve relevant passages for a user question.
7. Generate an answer constrained by the retrieved evidence.
8. Validate and display citations that point to the original document and page.

Chroma is a reasonable starting option for a local prototype; Qdrant is another option. Choose one initially rather than implementing both.

#### Financial-number handling

For questions involving numerical comparisons, prefer structured extraction and deterministic Python calculations where practical. Preserve units, currency, reporting period, and accounting basis. For example, revenue growth should be calculated from verified figures, with sources cited for both values.

#### RAG evaluation

Build a small manually checked test set and evaluate separately:

- Retrieval relevance.
- Correct extraction of values and units.
- Citation accuracy.
- Numerical calculation accuracy.
- Whether the assistant abstains when the evidence is insufficient.

A citation is only useful if the cited page actually supports the answer.

### 4.4 Validation, audit, and guardrails

Use different checks for different kinds of output:

- **Market data:** schema, timestamps, duplicates, gaps, prices, and provenance.
- **Quantitative results:** valid inputs, assumptions, units, observation counts, and numerical tests.
- **RAG answers:** evidence relevance, source citations, units, and consistency with extracted facts.
- **API responses:** input validation, predictable error responses, and explicit data status.

The assistant should distinguish verified facts, calculated metrics, assumptions, stale data, and synthetic examples. It should say when the answer cannot be established from available evidence. Include clear educational/risk disclaimers and avoid personalized buy/sell recommendations.

### 4.5 API and dashboard

#### Proposed FastAPI endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | Report application health |
| `GET /api/v1/market/prices/{symbol}` | Retrieve validated historical prices |
| `GET /api/v1/risk/indicators/{symbol}` | Retrieve supported indicators |
| `GET /api/v1/risk/var` | Calculate VaR with explicit parameters |
| `POST /api/v1/chat` | Ask a question about supported financial data and documents |

Exact endpoint methods and request schemas can evolve during implementation. Use Pydantic models for input/output validation and document the API.

#### Streamlit dashboard

Suggested views:

- **Market overview:** selected instruments, latest available observation time, and data status.
- **Instrument analysis:** historical prices, returns, Bollinger Bands, and anomalies.
- **Portfolio risk:** weights, volatility, VaR, drawdown, and scenario results.
- **Financial assistant:** questions, answers, and source-page citations.
- **System status:** provider availability and data freshness.

Use Plotly for interactive visualizations. Clearly label historical, stale, and synthetic data.

---

## 5. Recommended Technology Stack

| Area | Initial choice | Notes |
|---|---|---|
| Language | Python | Core application and calculations |
| Data handling | Pandas, NumPy | Cleaning, alignment, and numerical operations |
| Statistics | SciPy | Statistical functions where needed |
| Market data | BVCscrap / validated alternative | Verify provider support before relying on it |
| PDF processing | PyMuPDF or a suitable parser | Inspect table extraction quality |
| Vector database | Chroma | Start with one local vector store |
| LLM orchestration | Direct calls or one framework | Add LangChain/LangGraph only when justified |
| Backend | FastAPI, Pydantic | REST endpoints and schema validation |
| Frontend | Streamlit, Plotly | Dashboard and interactive charts |
| Tests | Pytest | Unit, integration, and regression tests |
| Persistence | SQLite initially | Consider PostgreSQL as the scope grows |
| Packaging | Docker later | Add after local workflows are stable |

---

## 6. Development Roadmap

Build in increments. Each phase should have a working deliverable and a clear acceptance check.

### Phase 0 — Validate assumptions and set up the project

**Tasks**
- Create a repository and a clean Python environment.
- Test installation and basic usage of `BVCscrap`.
- Verify which functions and instruments are supported in practice.
- Test the availability and coverage of the proposed alternative data source.
- Check source terms and permitted uses.
- Define a common price-data schema and data-status conventions.

**Deliverable:** A short provider-validation report and a runnable project skeleton.

**Acceptance criteria**
- At least one source can return usable historical observations for the selected test instruments, or the limitation is documented.
- Source capabilities are based on tests, not assumptions.
- The schema and data-status rules are documented.

### Phase 1 — Data ingestion and validation

**Tasks**
- Retrieve historical daily prices for a small initial set such as ATW, IAM, and BCP, subject to source availability.
- Implement provider adapters and normalization.
- Validate duplicates, missing dates, invalid values, and unexpected gaps.
- Store retrieval time, latest observation time, source, currency, and price definition.
- Add clear errors when data is unavailable.
- Keep synthetic data isolated to testing and labelled demonstrations.

**Deliverable:** A reproducible pipeline that saves validated historical data.

**Acceptance criteria**
- The same input range can be reprocessed consistently.
- Invalid data is flagged rather than silently accepted.
- Data source and freshness are visible.
- Synthetic data cannot silently enter production risk calculations.

### Phase 2 — Quantitative risk engine

**Tasks**
- Implement daily returns.
- Implement historical VaR at 95% and 99%.
- Implement parametric VaR with documented assumptions.
- Implement 20-period Bollinger Bands.
- Add a basic Z-score anomaly detector.
- Write unit tests with independently verifiable expected values.
- Define clear behavior for insufficient or invalid observations.

**Deliverable:** A tested Python risk module with reproducible outputs.

**Acceptance criteria**
- Tests cover normal inputs, edge cases, and invalid inputs.
- Each result records the method, confidence level where relevant, horizon, observation window, and data status.
- Results can be reproduced independently.

### Phase 3 — Portfolio analysis and model evaluation

**Tasks**
- Align return series across selected instruments.
- Support user-specified portfolio weights and validate their sum.
- Calculate portfolio returns and VaR.
- Add volatility, maximum drawdown, and basic scenario analysis.
- Implement historical VaR exceedance analysis.
- Document model assumptions and limitations.

**Deliverable:** Portfolio-level analysis with basic evaluation of risk forecasts.

**Acceptance criteria**
- Portfolio calculations pass tests against small reference examples.
- Missing or misaligned data is handled explicitly.
- Backtesting results report the evaluation period and number of observations.

### Phase 4 — Financial RAG prototype

**Tasks**
- Collect 5–10 permitted reports or announcements.
- Extract text and inspect table extraction quality.
- Preserve page numbers and document metadata.
- Implement chunking, embeddings, and vector retrieval.
- Generate evidence-grounded answers with source citations.
- Add a small, manually verified question-and-answer test set.
- Test abstention when the evidence is insufficient.

**Deliverable:** A local financial-document assistant with verifiable page citations.

**Acceptance criteria**
- Citations resolve to the correct source document and page.
- Numerical answers preserve units and reporting periods.
- Evaluation records retrieval, extraction, citation, and answer correctness separately.
- The assistant can decline to assert unsupported facts.

### Phase 5 — Validation and audit layer

**Tasks**
- Add data-quality checks at ingestion boundaries.
- Validate numerical inputs and risk outputs.
- Check RAG citations against retrieved source metadata.
- Separate source facts, calculations, assumptions, and generated explanations.
- Define predictable error and abstention behavior.
- Add suitable educational and risk disclaimers.

**Deliverable:** Shared validation utilities and documented failure behavior.

**Acceptance criteria**
- Invalid or unsupported results are not presented as verified facts.
- The application explains when data is missing, stale, or synthetic.
- Failed citation checks are surfaced rather than hidden.

### Phase 6 — FastAPI backend

**Tasks**
- Expose data, risk, and chat capabilities through REST endpoints.
- Define Pydantic request and response models.
- Add input validation and consistent error responses.
- Add a health endpoint and basic logging.
- Document endpoints and example requests.

**Deliverable:** A documented API for the working modules.

**Acceptance criteria**
- Endpoints work with valid and invalid requests as expected.
- API responses identify relevant data status and assumptions.
- Automated API tests pass.

### Phase 7 — Streamlit dashboard

**Tasks**
- Create a market overview.
- Add historical price and indicator charts using Plotly.
- Display risk metrics with their methodology and observation window.
- Add portfolio analysis.
- Connect the RAG chat interface and show source citations.
- Display provider status and data freshness prominently.

**Deliverable:** A usable interactive demonstration of the system.

**Acceptance criteria**
- Users can distinguish actual historical data from synthetic examples.
- Charts and metrics show their relevant time range and units.
- Citations are accessible from chatbot answers.
- Missing data produces a clear message rather than a misleading chart.

### Phase 8 — Final quality, documentation, and demonstration

**Tasks**
- Run unit and integration tests.
- Add a clear README and setup instructions.
- Document architecture, data sources, assumptions, and limitations.
- Record evaluation results rather than inventing performance claims.
- Add screenshots or a short demo.
- Optionally containerize the application with Docker after the local setup is stable.

**Deliverable:** A reproducible portfolio repository.

**Acceptance criteria**
- Another person can follow the README to run the project.
- Tests and example workflows are documented.
- Data-source limitations and model assumptions are explicit.
- Reported performance metrics have a documented evaluation method.

---

## 7. Suggested Repository Structure

```text
boursegpt/
├── app/
│   ├── api/
│   │   ├── routes/
│   │   └── schemas.py
│   ├── data/
│   │   ├── providers/
│   │   ├── normalization.py
│   │   ├── validation.py
│   │   └── provenance.py
│   ├── risk/
│   │   ├── returns.py
│   │   ├── var.py
│   │   ├── indicators.py
│   │   ├── anomalies.py
│   │   └── portfolio.py
│   ├── rag/
│   │   ├── ingestion.py
│   │   ├── retrieval.py
│   │   ├── generation.py
│   │   └── citations.py
│   ├── audit/
│   └── main.py
├── dashboard/
│   └── streamlit_app.py
├── tests/
│   ├── test_data_validation.py
│   ├── test_risk.py
│   ├── test_portfolio.py
│   ├── test_rag.py
│   └── test_api.py
├── data/
│   ├── samples/
│   └── documents/
├── notebooks/
├── docs/
│   └── architecture.md
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

This is a suggested structure, not a requirement to create every file immediately. Keep credentials out of version control, and avoid committing data or documents unless their licenses permit redistribution.

---

## 8. Evaluation and Success Metrics

Measure quality once a working implementation exists. Useful metrics include:

### Data pipeline
- Percentage of records passing validation.
- Missing-data and duplicate counts.
- Provider success rate over a defined test period.
- Data freshness relative to the expected market schedule.

### Quantitative engine
- Unit-test pass rate.
- Agreement with independently calculated reference values.
- VaR exceedance rate over a specified backtesting window.
- Number of observations and evaluation period.

### RAG system
- Retrieval relevance on a manually checked question set.
- Correctness of extracted figures and units.
- Citation accuracy.
- Answer correctness and appropriate abstention rate.

### Application
- API latency under a defined test workload.
- Error rates.
- Successful completion of documented user workflows.

Do not report a metric without stating how it was measured and on which test set or period.

---

## 9. Key Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Data source becomes unavailable | Use provider adapters, health checks, and explicit unavailable states |
| Different sources disagree | Track provenance and price definitions; do not merge blindly |
| Synthetic data is mistaken for real data | Label it and block it from production risk calculations |
| PDF tables are parsed incorrectly | Inspect extraction, preserve units, and verify important figures |
| RAG gives unsupported answers | Use page-level citations, evaluation sets, and abstention |
| VaR is misinterpreted | State assumptions, horizon, confidence level, and backtesting limitations |
| Project scope grows too quickly | Complete one phase and its acceptance checks before moving on |
| Dependencies change or break | Pin dependencies and add automated tests |
| Sensitive credentials are exposed | Use environment variables and keep secrets out of Git |

---

## 10. First-Week Plan

A practical first week should focus on validating the foundation rather than starting every component.

### Day 1 — Environment and repository
- Create the project repository and Python environment.
- Add a minimal README and dependency configuration.

### Day 2 — Provider verification
- Install and test `BVCscrap`.
- Inspect actual return types, fields, timestamps, and error behavior.

### Day 3 — Data-source comparison
- Test the proposed alternative provider for the same instruments and period.
- Record differences in coverage and price definitions.

### Day 4 — Common schema
- Normalize one dataset into a consistent structure.
- Add source and retrieval metadata.

### Day 5 — Data-quality checks
- Detect duplicates, missing values, invalid prices, and date gaps.
- Write basic tests.

### Day 6 — First calculation
- Calculate daily returns and historical VaR on validated historical data.
- Verify the output against a small independent example.

### Day 7 — Review and document
- Record what works, what fails, and which assumptions remain unverified.
- Decide whether the data source is reliable enough to continue with.

**End-of-week target:** One tested historical-data workflow and one independently verified risk calculation.

---

## 11. Definition of Done

The initial version is ready to demonstrate when:

- Historical data can be retrieved or a clear unavailable state is returned.
- Every dataset exposes its source and data status.
- Risk metrics are tested and disclose their assumptions.
- Synthetic data is isolated from production-style risk results.
- The RAG assistant cites source pages and can abstain.
- The API validates inputs and returns predictable errors.
- The dashboard displays data freshness and clear metric labels.
- Setup instructions and limitations are documented.

## 12. Final Guiding Principles

1. **Correctness before complexity.** A simple, tested calculation is better than an advanced unvalidated model.
2. **Evidence before generated explanations.** Financial claims should be supported by data or source documents.
3. **Traceability by design.** Store provenance and page metadata from the beginning.
4. **Fail clearly.** Missing data should be reported, not silently replaced with plausible-looking values.
5. **Build incrementally.** Validate each component before adding the next.
6. **Measure rather than claim.** Evaluate the system and publish only results supported by tests.
7. **Keep the project honest.** Describe it as a learning and analysis tool, not a production-grade financial service until it has been validated to that standard.

---

**Recommended immediate next step:** Validate `BVCscrap` and the alternative data source, then build the historical-data pipeline and tested VaR module. Do not begin with the LLM interface.
