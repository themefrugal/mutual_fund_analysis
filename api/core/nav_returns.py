"""Monthly NAV returns grouped by calendar year or Indian financial year."""

from calendar import month_name
from datetime import date

import pandas as pd

from .common import clean_float
from .n_point import published_navs


def nav_return_tables(navs: pd.DataFrame, as_of: date | None = None) -> dict:
    """Return percentage changes for completed months using published NAVs."""
    if as_of is None:
        as_of = pd.Timestamp.now(tz="Asia/Kolkata").date()
    current_month = pd.Period(as_of, freq="M")
    published = published_navs(navs)
    periods = published["date"].dt.to_period("M")
    month_end = published.groupby(periods)["nav"].last()
    month_end = month_end.loc[month_end.index < current_month]
    if not month_end.empty:
        months = pd.period_range(month_end.index.min(), month_end.index.max(), freq="M")
        month_end = month_end.reindex(months)
    returns = month_end.pct_change(fill_method=None)
    return {
        "calendar_year": _year_table(returns, start_month=1),
        "financial_year": _year_table(returns, start_month=4),
    }


def _year_table(returns: pd.Series, start_month: int) -> dict:
    months = [month_name[(start_month - 1 + offset) % 12 + 1] for offset in range(12)]
    rows = []
    if not returns.empty:
        start_years = returns.index.year - (returns.index.month < start_month)
        for year, values in returns.groupby(start_years, sort=False):
            start = pd.Period(year=int(year), month=start_month, freq="M")
            values = values.reindex(pd.period_range(start, periods=12, freq="M"))
            available = values.dropna()
            total = None
            if not available.empty and values.loc[available.index[0]:available.index[-1]].notna().all():
                total = clean_float(((1 + available).prod() - 1) * 100)
            rows.append({
                "year": str(year) if start_month == 1 else f"{year}–{(year + 1) % 100:02d}",
                "monthly_returns": [clean_float(value * 100) for value in values],
                "year_return": total,
            })
    return {"months": months, "rows": rows[::-1]}
