# VaR backtest results

Generated 2026-11-22 by `python -m app.risk.backtest` (do not edit by hand; re-run the command).

## Parameters

| Parameter | Value |
|---|---|
| Data | TradingView CSEMA daily closes in `data/` (see the manifests for retrieval dates) |
| Returns | simple, between consecutive observations |
| Horizon | 1 day, forecast made from the previous window only (no look-ahead) |
| Estimation window | 250 returns, rolling |
| Historical VaR | lower order statistic (`numpy.quantile(..., method="lower")`) |
| Parametric VaR | normal, zero mean, sample std (`ddof=1`) |
| Exceedance | return < −VaR (strict) |
| Test | Kupiec POF, chi²(1), two-sided, rejected when p < 0.05 |

## Results

| Symbol | Method | Conf. | Evaluation period | n | Expected | Observed | Rate | Kupiec LR | p-value | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| MASI | historical | 95% | 2013-03-29 → 2026-11-13 | 3,377 | 168.9 | 183 | 5.42% | 1.22 | 0.270 | not rejected |
| MASI | historical | 99% | 2013-03-29 → 2026-11-13 | 3,377 | 33.8 | 48 | 1.42% | 5.36 | 0.021 | **rejected** |
| MASI | parametric | 95% | 2013-03-29 → 2026-11-13 | 3,377 | 168.9 | 143 | 4.23% | 4.38 | 0.036 | **rejected** |
| MASI | parametric | 99% | 2013-03-29 → 2026-11-13 | 3,377 | 33.8 | 58 | 1.72% | 14.46 | 0.000 | **rejected** |
| ATW | historical | 95% | 2013-04-02 → 2026-11-13 | 3,371 | 168.6 | 190 | 5.64% | 2.76 | 0.096 | not rejected |
| ATW | historical | 99% | 2013-04-02 → 2026-11-13 | 3,371 | 33.7 | 40 | 1.19% | 1.12 | 0.290 | not rejected |
| ATW | parametric | 95% | 2013-04-02 → 2026-11-13 | 3,371 | 168.6 | 151 | 4.48% | 1.99 | 0.158 | not rejected |
| ATW | parametric | 99% | 2013-04-02 → 2026-11-13 | 3,371 | 33.7 | 55 | 1.63% | 11.41 | 0.001 | **rejected** |
| IAM | historical | 95% | 2013-04-02 → 2026-11-13 | 3,366 | 168.3 | 192 | 5.70% | 3.37 | 0.067 | not rejected |
| IAM | historical | 99% | 2013-04-02 → 2026-11-13 | 3,366 | 33.7 | 42 | 1.25% | 1.94 | 0.164 | not rejected |
| IAM | parametric | 95% | 2013-04-02 → 2026-11-13 | 3,366 | 168.3 | 136 | 4.04% | 6.96 | 0.008 | **rejected** |
| IAM | parametric | 99% | 2013-04-02 → 2026-11-13 | 3,366 | 33.7 | 65 | 1.93% | 23.17 | 0.000 | **rejected** |
| BCP | historical | 95% | 2013-04-09 → 2026-11-13 | 3,340 | 167.0 | 190 | 5.69% | 3.20 | 0.074 | not rejected |
| BCP | historical | 99% | 2013-04-09 → 2026-11-13 | 3,340 | 33.4 | 51 | 1.53% | 8.07 | 0.005 | **rejected** |
| BCP | parametric | 95% | 2013-04-09 → 2026-11-13 | 3,340 | 167.0 | 154 | 4.61% | 1.09 | 0.296 | not rejected |
| BCP | parametric | 99% | 2013-04-09 → 2026-11-13 | 3,340 | 33.4 | 65 | 1.95% | 23.66 | 0.000 | **rejected** |

## Reading the table

- *Expected* = n × (1 − confidence). *Not rejected* means the number of exceedances is consistent
  with the confidence level; it does **not** prove the model is right.
- Kupiec only counts exceedances. It does not test whether they cluster in time (Christoffersen
  independence test — not implemented yet).
