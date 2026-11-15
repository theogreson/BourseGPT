"""Trading calendar for the Bourse de Casablanca (BVC).

Two calendars are available, in order of preference:

1. :func:`reference_calendar` — the empirical calendar: every date on which the
   MASI index printed a value. The MASI is computed on every trading session, so
   its date index *is* the exchange calendar (it includes the moving Islamic
   holidays, exceptional closures, and the 2012 start of our history).
2. :func:`rule_based_calendar` — Monday to Friday minus the fixed-date Moroccan
   public holidays below. It does **not** know the moving Islamic holidays
   (Eid al-Fitr, Eid al-Adha, 1 Muharram, Mawlid: 4–6 sessions a year), so
   coverage computed against it is slightly *underestimated* (~2 %). Use it only
   when no reference series is available.

Neither calendar is authoritative; the BVC publishes the official one each year.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE_SERIES = PROJECT_ROOT / "data" / "index" / "MASI.csv"

# Fixed-date public holidays on which the BVC is closed (month, day).
FIXED_HOLIDAYS: tuple[tuple[int, int], ...] = (
    (1, 1),    # Nouvel an
    (1, 11),   # Manifeste de l'indépendance
    (5, 1),    # Fête du travail
    (7, 30),   # Fête du trône
    (8, 14),   # Allégeance Oued Eddahab
    (8, 20),   # Révolution du Roi et du peuple
    (8, 21),   # Fête de la jeunesse
    (11, 6),   # Marche verte
    (11, 18),  # Fête de l'indépendance
)
# Nouvel an amazigh (14 January) is a public holiday only since 2024; the MASI printed on it before.
AMAZIGH_NEW_YEAR_FROM = 2024


def rule_based_calendar(start: pd.Timestamp | str, end: pd.Timestamp | str) -> pd.DatetimeIndex:
    """Weekdays between ``start`` and ``end`` (inclusive) minus fixed-date holidays."""

    days = pd.bdate_range(pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize())
    mask = [
        (d.month, d.day) not in FIXED_HOLIDAYS
        and not (d.year >= AMAZIGH_NEW_YEAR_FROM and (d.month, d.day) == (1, 14))
        for d in days
    ]
    return days[mask]


def reference_calendar(path: str | Path = DEFAULT_REFERENCE_SERIES) -> pd.DatetimeIndex | None:
    """Trading days observed in a reference series (MASI by default).

    Returns ``None`` when the file is missing so callers can fall back to
    :func:`rule_based_calendar` explicitly rather than crash.
    """

    csv_path = Path(path)
    if not csv_path.is_file():
        return None
    raw = pd.read_csv(csv_path, usecols=lambda c: str(c).strip().lower() in {"datetime", "date", "time"})
    column = raw.columns[0]
    dates = pd.to_datetime(raw[column], errors="coerce").dropna().dt.normalize()
    return pd.DatetimeIndex(sorted(dates.unique()))


def expected_trading_days(
    start: pd.Timestamp,
    end: pd.Timestamp,
    calendar: pd.DatetimeIndex | None = None,
) -> pd.DatetimeIndex:
    """Trading days in ``[start, end]`` from ``calendar`` or, failing that, the rule-based one."""

    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    if calendar is not None and len(calendar):
        return calendar[(calendar >= start) & (calendar <= end)]
    return rule_based_calendar(start, end)
