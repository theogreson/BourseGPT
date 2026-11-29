# BourseGPT — TODO (ordered by priority)

Work top to bottom. Each block has a "done when" check so a step is not half-finished.
Last review: 2026-11-15.

---

## 1. Repo hygiene (do first, ~30 min)

- [x] Move `lettre de recommandation ensicaen.txt` out of the project folder (now in `../`).
- [x] `git init` at the project root (branch `main`).
- [x] Add `.gitignore`: `.venv/`, `*.egg-info/`, `.pytest_cache/`, `__pycache__/`, `.env`,
      `data/**/*.csv` **except** `data/info.csv` and `data/**/_manifest.csv`.
- [x] Delete the 10 duplicate root CSVs (`*_tradingview_2026-10-22.csv`) — every row is in
      `data/stock/` / `data/index/`. Note: BOA differs by a constant 2.3 % on all columns —
      TradingView back-adjusted the whole history for a corporate action after 2026-10-22.
      Lesson recorded for block 7: TradingView series are **adjusted and can change retroactively**.
- [x] `archive/cse-data/info.csv` → `data/info.csv` (reference file); `archive/` deleted.
      T2S added to the reference (it was on TradingView but missing from `info.csv`).
- [x] Pin dependencies → `requirements.lock` (`pip freeze`).
- [x] First commit (`b678ca2`, 22 files; only `data/info.csv` + manifests tracked from `data/`).

**Done when:** `git status` is clean, `pytest -q` passes, nothing personal or generated is tracked. ✅ 2026-11-15

---

## 2. Liquidity-aware validation (biggest credibility fix, 1–2 days)

Problem: TradingView emits a bar only on days with a trade. Median stock has 78 % of business
days; NEJ/BAL/UMR/DRI have 8–15 %. The risk engine currently treats every row as one trading day.

- [x] `app/data/calendar.py`: two calendars — **reference** (dates on which the MASI printed,
      i.e. the empirical BVC calendar, 3,628 sessions) and **rule-based** fallback
      (weekdays minus fixed holidays; misses the ~6 moving Islamic holidays/yr — documented).
- [x] In `validation.py` add to `ValidationReport`:
  - `coverage` = observed calendar days ÷ expected trading days in the span
  - `missing_days`, `off_calendar_days`, `gaps_over_7d`, `max_gap_days`
  - `zero_return_share`
  - `zero_volume_price_moves` count
  - `liquidity_status` ∈ {`LIQUID`, `THIN`, `ILLIQUID`, `INSUFFICIENT`}; thresholds in the module docstring
- [x] Tests for each new check using tiny hand-built frames (`tests/test_validation.py`).
- [x] `python -m app.data.quality` writes `data/stock/_quality.csv` / `data/index/_quality.csv`.
      Result 2026-11-15: stocks 37 LIQUID / 23 THIN / 18 ILLIQUID; indices 28 / 2 / 2
      (BOISS, PHARM flagged ILLIQUID: ~45 % zero-return days).

**Done when:** NEJ is flagged `ILLIQUID`, ATW is `LIQUID`, and the thresholds are written in the docstring.
✅ 2026-11-15 — NEJ: coverage 8 %, ILLIQUID; ATW: coverage 99.8 %, LIQUID.

---

## 3. Make the risk engine refuse bad inputs (1 day)

- [x] `summarize_risk(close, liquidity_status=...)` returns `status` OK / CAUTION (THIN) /
      UNAVAILABLE (ILLIQUID, INSUFFICIENT, or < 250 returns) with `reasons`; metrics are `None`
      when unavailable.
- [x] Historical VaR uses `np.quantile(..., method="lower")` (no interpolation), documented.
- [x] Parametric VaR: zero mean, `scipy.stats.norm.ppf`; 95 % and 99 % both reported.
- [x] `RiskSummary` carries window start/end, observations, return convention, horizon,
      annualisation, both VaR methods, liquidity status.
- [x] Hand-computed fixture in `tests/test_risk_reference.py` (10 returns, arithmetic in the docstring).
- [x] Dashboard: liquidity is assessed on the **selected window**; UNAVAILABLE shows an error
      instead of numbers; conventions shown under the metrics.

**Done when:** tests assert independently computed numbers, and `summarize_risk(NEJ)` does not
return a VaR. ✅ 2026-11-15 — NEJ, BOISS → UNAVAILABLE; GTM → UNAVAILABLE (221 returns).
Observation: on ATW/IAM/MASI historical VaR 99 % > parametric 99 % (fat tails) — the normal
model under-states tail risk; motivates the block 5 backtest.

---

## 4. Dashboard on top of `data/` (half a day)

- [x] Read instruments from `data/info.csv` + `data/*/_manifest.csv`
      (drop the root glob).
- [x] Sidebar: pick **Stock** or **Index**, show full name, last date, coverage badge,
      liquidity status.
- [x] Compute Bollinger bands on the **full** series, then slice to the selected period
      (currently the first `window` days of any period have no bands).
- [x] Add file mtime to the `st.cache_data` key so re-downloads show up without restart.
- [x] Show the `RiskSummary` metadata (window, n, method) next to the metrics.
- [x] Comparison panel: allow any index, not only MASI; compute correlation on a
      common-calendar basis (reindex both to business days, keep only days where both traded).

**Done when:** every instrument in `data/` is selectable and an illiquid one shows a clear
"risk metrics unavailable" state instead of numbers.
✅ 2026-11-22 — catalog in `app/data/catalog.py` (110 instruments: 78 stocks, 32 indices);
headless run over all 110: stocks 34 OK / 23 CAUTION / 21 UNAVAILABLE, indices 28 / 2 / 2,
no exceptions. Correlation uses `common_calendar_returns` (MASI session calendar; a return
after a missing session is dropped, not counted as a one-day move).

---

## 5. VaR backtest (1 day — strongest portfolio piece)

- [x] `app/risk/backtest.py`: rolling-window historical VaR (e.g. 250-day window, 1-day ahead),
      count exceedances, Kupiec POF test, report evaluation period and n.
      Parametric VaR backtested too; hand-computed fixtures in `tests/test_backtest.py`.
- [x] Run on MASI, ATW, IAM, BCP; store results in `docs/backtest_results.md`
      with the exact parameters used (`python -m app.risk.backtest` regenerates it).
- [x] Dashboard tab showing exceedances over time (evaluated on the selected period,
      forecasts may use earlier history; refused on ILLIQUID series).

**Done when:** you can state "95 % VaR on ATW, 250-day window, 2013–2026: X exceedances
expected, Y observed, Kupiec p = Z".
✅ 2026-11-22 — 95 % historical VaR on ATW, 250-return window, 2013-04-02 → 2026-11-13:
168.6 exceedances expected, 190 observed (5.64 %), Kupiec p = 0.096 (not rejected).
Findings: parametric 99 % rejected on all four (too many exceedances — fat tails);
parametric 95 % has *too few* (rejected on MASI, IAM); historical 99 % rejected on MASI, BCP.
Next idea: Christoffersen independence test (exceedance clustering), not done.

---

## 6. Portfolio & cross-sectional analysis (2 days)

- [x] `app/risk/portfolio.py`: align returns on a common calendar, user weights
      (validate sum = 1), portfolio returns, vol, VaR, drawdown.
      Long-only by default, no silent renormalisation, daily rebalancing to constant weights;
      reports dropped sessions and the component with the shortest history.
- [x] Correlation matrix limited to `LIQUID` instruments; display the common period and n.
      One common period for all pairs (37 liquid stocks share only 33 sessions because of
      T2S, so the dashboard lets you pick; default 12 instruments → 2020-03-24, n = 1,128).
- [x] Sector view: each stock vs its sector index from `data/info.csv` (needs a `sector`
      column — add it). `Sector` = symbol of the BVC sector index; 77/78 stocks filled.
      Checked against return correlations: CTM → TRANS and CMG → IAG corrected (ρ ≈ 0.98);
      illiquid names kept on the BVC classification (correlations uninformative).
      **T2S sector unknown — fill in from the BVC listing.**

✅ 2026-11-22 — ATW/IAM/BCP/MNG equal weights, 2013–2026: n = 3,087, vol 15.9 %,
historical VaR 95 % 1.48 %, max drawdown −44.4 %.

---

## 7. Data layer tidy-up (1 day)

- [x] `MarketDataProvider` interface; `TradingViewProvider` wraps `tradingview.py`.
      `app/data/providers.py`; download/update code only talks to the interface (tested with a fake provider).
- [x] `data/info.csv`: add `sector`, `currency` (MAD), `isin`, `listing_date`;
      add the extra TradingView symbols (stocks: T2S, NRJ, LPH, DIS, DLM, SAM;
      indices: MADX, MADXD, MADXE, MADXR, MADRN, MS20R, MS20RN, EEE, SAC).
      `Currency`: MAD except MASIE/MADXE (EUR), MASID/MADXD (USD). Probed every symbol:
      LPH returns no data → not added. Most extras are **discontinued** (MADEX family ends
      2021-12-31, SAM 2015, DIS 2013, DLM 2023, EEE 2021, SAC 2022); NRJ, MS20R, MS20RN are new.
      The dashboard flags series > 30 days behind. Now 82 stocks / 41 indices.
- [x] Incremental update mode: download only bars after the manifest's `last_date`.
      `--update`: re-fetches 10 stored bars as overlap; any change → full re-download
      (retroactive adjustment, the BOA case); last stored bar always replaced (may be intraday);
      source down → stored file kept and `retrieved_at` not faked.
      First real run 2026-11-22: 107 incremental (+5 bars to 2026-11-20), 13 new full, 3 dropped
      connections retried OK, 0 adjustments. ATW/MASI/IAM files identical to a fresh full download.
- [x] Document TradingView usage limits / terms in `docs/data_sources.md`.

**Still to fill by hand from the official BVC listing** (never inferred): `ISIN`, `ListingDate`
for every row; names of NRJ, DIS, EEE, SAC; sector of T2S, NRJ, DIS.

---

## 8. Docs honesty pass (half a day)

- [ ] Keep `BourseGPT_Project_Overview_and_Roadmap.md` as the single roadmap;
      delete or move `boursegpt_project_architecture.md` to `docs/archive/`
      (it promises real-time ticks, order books, GBM synthetic fallback, IsolationForest,
      Qdrant/LangGraph — none planned for now).
- [x] README: remove the "119 CSV files validated" claim; describe `data/` layout, the
      download command, the liquidity caveat, and what is **not** implemented.
- [ ] Never implement the synthetic-data fallback in the risk path.

---

## 9. Engineering quality (half a day)

- [ ] `ruff` + `mypy` config in `pyproject.toml`, `pre-commit` hook.
- [ ] GitHub Actions: `pytest` on push.
- [ ] Fix pandas 3 deprecation warnings.

---

## 10. Secure cloud deployment — Mini Projet 4 (Azure, ~1 week)

Goal: deploy BourseGPT on Azure with HTTPS, a cloud firewall and access control.
Account: Azure for Students ($100 credit, started 2026-11-23).

**Decision 2026-11-23 — no pfSense VM.** The brief lists one, but on Azure the NSGs already do
stateful port/IP filtering; pfSense is not free on the Azure Marketplace and would only duplicate
them. Firewalling = NSG per subnet + `ufw` on each VM (defense in depth).
**Tell the teacher and justify it in the report.**

```
Internet
   │  NSG-web: 443 + 80 (redirect / Let's Encrypt) from anywhere, 22 from my IP only
   ▼
VM1 – Docker server (public IP)
   ├─ Nginx      HTTPS, HTTP→HTTPS, login, security headers
   ├─ Streamlit  dashboard
   └─ FastAPI    API
   │  NSG-db: 5432 from the web subnet only, 22 from VM1 only
   ▼
VM2 – PostgreSQL (no public IP)
```

### 10a. Local stack with Docker Compose (free — do first)

- [x] FastAPI in `app/api/`: `/health`, `/market/prices/{symbol}`, `/risk/summary/{symbol}`;
      Pydantic models exposing data status (source, last date, liquidity, risk `status`). Tests.
- [x] PostgreSQL schema (instruments, prices, manifests) + loader `python -m app.data.load_db`.
      App reads Postgres when `DATABASE_URL` is set, the CSVs otherwise (tests stay CSV-based).
- [x] Dockerfiles (api, dashboard) + `docker-compose.yml`: `nginx`, `dashboard`, `api`, `db`.
      Secrets in `.env` (gitignored), `.env.example` committed.
- [x] Nginx: `/` → Streamlit (WebSocket `Upgrade`/`Connection` headers), `/api/` → FastAPI;
      HTTP→HTTPS, self-signed cert locally, TLS 1.2/1.3 only, HSTS + security headers, login
      (basic auth to start).

**Done when:** `docker compose up` → `https://localhost` asks for a login, the dashboard and
`/api/health` work, and the database port is not published on the host.
✅ 2026-11-23 — 123 instruments / 277,326 rows loaded; 401 without login, HTTP→HTTPS 301, WebSocket 101,
TLS 1.1 refused; db/api/dashboard ports closed on the host; api/dashboard have no internet route
(internal networks, only nginx on `edge`); reader role cannot write or create. 74 tests pass.

### 10b. Azure infrastructure

- [x] Budget alerts at $20 and $50; everything in one resource group `rg-boursegpt`, one allowed region.
      `10b-budget.ps1`: $50/month on the subscription, e-mail at $20, $50 and forecast $50.
- [x] VNet with two subnets (`web`, `db`), one NSG each; rules written as a table for the report.
      `10b-network.ps1` prints the table.
- [x] VM1: Ubuntu 24.04, static public IP + DNS label, SSH key only (password
      login off), Docker installed, stack deployed (`10b-vms.ps1`, `cloud-init-web.yaml`, `10b-deploy-app.ps1`).
      **Size change:** B1s and B2pts_v2 are not offered in spaincentral and B2ats_v2 is blocked in
      zone 1 → both VMs are **B2ats_v2 in zone 2** (free meter: 750 h/month shared by the two VMs).
      NICs created explicitly so `az vm create` does not add a NIC NSG with 22 open to the world.
- [x] VM2: no public IP, PostgreSQL listening on the private IP only, `pg_hba.conf` limited to
      the web subnet with `scram-sha-256` **and `hostssl`**; a read-only app user and a separate loader user
      (`10b-db-roles.ps1`, passwords in gitignored `.env.azure`). Admin access via `ssh -J` through VM1.
- [x] `ufw` on both VMs, `unattended-upgrades`, `fail2ban` on VM1.
- [x] Container egress lock on VM1 (`docker-egress.sh`): the backend bridge can only reach
      10.10.2.4:5432; no container reaches IMDS / wire server.
- [x] Deallocation: portal auto-shutdown is not offered in spaincentral → systemd timer on VM1 at
      22:00 UTC, VM1 managed identity with custom role **BourseGPT VM Deallocator** (read + deallocate
      only) on the two VMs (`10b-auto-shutdown.ps1`). Still deallocate by hand when done. No Azure Bastion (~$140/month).
- Home IP is dynamic: `10b-allow-my-ip.ps1` re-points the SSH rule.

✅ 2026-11-29 — verified from outside: HTTP→HTTPS 301, `/` and `/api/` 401 without login, 200 with;
TLS 1.1 refused; only 22/80/443 open (5432/8000/8501 closed). 123 instruments / 277,326 rows loaded
into VM2. From the api container: VM2:5432 open, internet / IMDS / VM2:22 blocked; connection is
`boursegpt_reader` over TLSv1.3; DELETE refused (read-only transaction). Identity: GET VM 200,
start / runCommand / NSG read 403; sees only the two VMs.

### 10c. Security layer

- [x] Domain (Azure DNS label or DuckDNS) + Let's Encrypt via certbot, automatic renewal.
      `10c-letsencrypt.ps1`: certbot webroot on VM1 (nginx keeps serving), ECDSA key, deploy hook
      copies to `/opt/boursegpt-certs` and reloads nginx; `certbot.timer` renews.
      ✅ 2026-11-29 — issuer Let's Encrypt YE2, valid to 2027-02-27, TLS 1.3, strict curl (no `-k`) → 401,
      renewal dry-run OK.
- [x] Azure IAM: dedicated user / service principal scoped to `rg-boursegpt` with least-privilege
      roles; MFA on; no secrets in git (Key Vault optional).
      Tenant is Abdesslam's (teammate; I'm a guest, both Owner on the subscription).
      - Entra **security defaults enabled** (MFA for every account; screenshot). "Access management
        for Azure resources" left at **No** (tenant admin does not inherit subscription access).
      - User `boursegpt-operator` (object ID 63e569d0-…) with custom role **BourseGPT Operator**
        (15 actions, `10c-iam.ps1`) on `rg-boursegpt` only. Accepted risk: NSG rule write (dynamic home IP).
      - VM1 managed identity: **BourseGPT VM Deallocator** on the two VMs (10b).
      - No secrets in git: `.env`, `.env.azure` gitignored; DB passwords never in cloud-init.
      ✅ 2026-11-29 — `10c-test-operator.ps1` (separate az profile, operator signed in with MFA): 13/13.
      Allowed: sees only rg-boursegpt, list VMs, update SSH rule, deallocate, start.
      Refused (`AuthorizationFailed` + action): runCommand, extensions/write (SSH key reset),
      virtualMachines/write, delete, NSG create, roleAssignments/write; role-assignment and budget
      reads return nothing. Owners' Activity Log shows every operator action with `caller`.
      Finding: **device-code sign-in blocked by security defaults** (AADSTS 530035) even with
      the right password + MFA — browser sign-in required (screenshot).
- [x] App access control: login in front of both dashboard and API — TradingView data must never
      be public (see `docs/data_sources.md`). Nginx basic auth on every path (401 on `/` and `/api/`,
      verified 10b). Upgrade path: oauth2-proxy (per-user accounts) — not done.
- [ ] Optional: TLS between VM1 and Postgres (**done**: `hostssl` + `sslmode=require`, TLSv1.3
      verified; certificate not verified by the client — snakeoil cert), nightly `pg_dump` (not done).

### 10d. Proof and report

- [ ] `nmap` from outside: only 80/443 open (22 only from my IP).
- [ ] SSL Labs grade (aim for A); certificate details screenshot.
- [ ] Direct connection to VM2:5432 fails from the internet, works from VM1.
- [ ] Unauthenticated request → 401 on both `/` and `/api/`.
- [ ] Report: architecture diagram, NSG rules table, IAM roles, why no pfSense, screenshots,
      actual cost, limits.
      Draft: `docs/rapport/rapport.tex` (French, LaTeX, `latexmk -pdf`), 11 pages. Evidence:
      `deploy/azure/10d-evidence.ps1` → `docs/evidence/`. Still to fill (red in the PDF): authors,
      SSL Labs grade, nmap home + hotspot output, final cost, screenshots in `docs/rapport/figures/`.
- [ ] After grading: delete `rg-boursegpt` so the credit stops being spent.

**Done when:** the app is reachable only over HTTPS behind a login, the database is unreachable
from the internet, and every claim in the report has a test or screenshot behind it.

---

## 11. Later — only after 1–10 are green

- [ ] RAG prototype on 5–10 AMMC reports with page-level citations and an abstention test set.
