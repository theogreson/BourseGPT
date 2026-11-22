# Data sources

BourseGPT has one market-data source today: **TradingView**, exchange code `CSEMA`
(Bourse de Casablanca), read through the community library
[`tvdatafeed`](https://github.com/rongardF/tvdatafeed). Everything below about limits was
**observed** on this project (last checked 2026-11-22), not taken from official documentation,
because there is none for this route.

## What the source is (and is not)

- `tvdatafeed` is an **unofficial** client. It talks to TradingView's non-public websocket API,
  is not affiliated with or endorsed by TradingView, and can stop working without notice.
- TradingView is a **redistributor**, not the exchange. The reference for prices, corporate
  actions and the trading calendar is the Bourse de Casablanca (`casablanca-bourse.com`).
- **Terms of use.** TradingView's Terms of Use govern the use of its data and services and
  restrict automated access and redistribution. Read the current text at
  <https://www.tradingview.com/policies/> before relying on this pipeline. This file is not
  legal advice. What the project does to stay on the safe side:
  - downloaded CSVs stay **local** and are **not committed** (`.gitignore`); only `data/info.csv`,
    the manifests and the quality reports are versioned;
  - the project is personal, educational and non-commercial;
  - nothing derived from TradingView data should be published as a data set. Anything public
    should use official BVC data or a licensed vendor (add it as a new provider, see below).

## Observed behaviour and limits

| Topic | What we see | Consequence in the code |
|---|---|---|
| Login | anonymous ("nologin") mode works | `--username/--password` are optional |
| History depth | the oldest bar is **2012-03-26** for every long series, even when 10,000 bars are requested | nothing before 2012 is available through this route |
| Bars per request | requested `n_bars` up to 10,000 (`MAX_BARS`) | full history in one request |
| Reliability | requests sometimes come back empty (ATW needed 2 attempts on 2026-11-22) | `download_symbol` retries with back-off; an update failure keeps the stored file |
| Symbol search | `search_symbol` returned non-JSON responses (broken) | new symbols are checked by fetching their history |
| Trading days | a bar exists **only on days with a trade** | `app.data.validation` measures coverage against the MASI calendar |
| Adjustments | prices are **back-adjusted** and change **retroactively** (BOA: whole history −2.3 % after 2026-10-22) | `--update` re-checks an overlap and re-downloads in full on any change |
| Last bar | a download during the session returns an **incomplete** last bar | `--update` always replaces the last stored bar |
| Timestamps | daily bars are stamped with the session open time | normalised to the date |
| Volume | absent (all zero) for indices; units not documented | the `volume` column is dropped rather than filled with zeros |
| Currency | MAD except MASIE / MADXE (EUR) and MASID / MADXD (USD) | `Currency` column in `data/info.csv` |

## Instruments

`data/info.csv` drives the downloads.

| Column | Meaning |
|---|---|
| `Symbol`, `Type`, `Asset` | TradingView ticker on `CSEMA`, `Stock` or `Index`, full name |
| `Sector` | for stocks, the symbol of their BVC sector index (checked against return correlations) |
| `Currency` | quotation currency |
| `ISIN`, `ListingDate` | **empty on purpose**: to be filled from the official BVC listing, never inferred. The first TradingView bar is *not* a listing date (history is cut at 2012-03-26). |

Symbols added on 2026-11-22 after probing (`first → last` bar at that date):

| Symbol | Type | History | Note |
|---|---|---|---|
| SAM (SAMIR) | Stock | 2012-03-26 → 2015-08-05 | trading suspended since 2015 |
| DIS | Stock | 2012-03-26 → 2013-03-14 | name to confirm |
| DLM (Delattre Levivier Maroc) | Stock | 2012-03-26 → 2023-01-09 | no longer quoted |
| NRJ | Stock | 2026-11-16 → | new listing, name to confirm |
| MADX, MADXD, MADXE, MADXR, MADRN | Index | → 2021-12-31 | MADEX family, discontinued |
| MS20R, MS20RN | Index | 2026-11-03 → | MASI 20 total-return indices, new |
| EEE | Index | 2012-03-26 → 2021-12-06 | discontinued, name to confirm |
| SAC | Index | 2012-03-26 → 2022-12-29 | discontinued, name to confirm |

LPH was listed as a candidate but returned no data after four attempts, so it is not in the file.
The dashboard flags any series more than 30 calendar days behind the freshest one.

## Commands

```powershell
# full download (first time, or to start over)
python -m app.data.tradingview --type Index --out data/index
python -m app.data.tradingview --type Stock --out data/stock

# incremental: only bars after each manifest last_date (+ 10 stored bars of overlap)
python -m app.data.tradingview --type Index --out data/index --update
python -m app.data.tradingview --type Stock --out data/stock --update

# then refresh the quality reports
python -m app.data.quality
```

Each manifest row says how the file was produced in `message`: `incremental +N bars`,
`full re-download: <reason>` (adjustment detected, columns changed…), `full download (no stored
history)`, or `update failed …; stored history kept` (in which case `retrieved_at` keeps the
date of the data actually on disk).

## Adding a source

`app/data/providers.py` defines `MarketDataProvider` (`name`, `fetch_daily(symbol, n_bars)`
returning the project CSV layout). `TradingViewProvider` in `app/data/tradingview.py` is the
only implementation. A new source (official BVC files, a licensed vendor) implements the same
method, and `download_instruments` / `update_instruments` work unchanged. Do not merge two
sources into one series silently: keep them in separate folders and compare them.
