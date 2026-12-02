"""Calendar-anniversary return measures, using published NAVs only."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from pyxirr import xirr

from .common import clean_float


def published_navs(nav: pd.DataFrame) -> pd.DataFrame:
    dates = nav.attrs.get("reported_dates")
    result = nav.loc[nav["date"].isin(pd.DatetimeIndex(dates))] if dates is not None else nav
    result = result[["date", "nav"]].dropna().sort_values("date").drop_duplicates("date")
    return result.loc[np.isfinite(result["nav"]) & (result["nav"] > 0)].reset_index(drop=True)


def validate_n(n: int) -> None:
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 30:
        raise ValueError("n must be an integer between 1 and 30.")


def n_point_returns(nav: pd.DataFrame, endpoints: pd.DatetimeIndex, cagr_n: int, xirr_n: int) -> pd.DataFrame:
    """Returns in percent; missing full history produces null, never fewer points.

    CAGR and XIRR both annualize with actual elapsed days / 365. Anniversary
    purchases use the first published NAV on or after the target date.
    """
    validate_n(cagr_n)
    validate_n(xirr_n)
    nav = published_navs(nav)
    rows = []
    if nav.empty:
        return pd.DataFrame(columns=["date", "cagr", "xirr", "horizons"])
    dates = pd.DatetimeIndex(nav["date"])
    values = nav["nav"].to_numpy()
    for end in endpoints:
        end_index = dates.get_indexer([end])[0]
        if end_index < 0:
            continue
        horizons = []
        investment_dates = []
        ratios = []
        for year in range(1, max(cagr_n, xirr_n) + 1):
            target = end - pd.DateOffset(years=year)
            if target < dates[0]:
                break
            index = dates.searchsorted(target, side="left")
            actual = dates[index]
            days = (end - actual).days
            if days <= 0:
                break
            ratio = values[end_index] / values[index]
            investment_dates.append(actual.date())
            ratios.append(ratio)
            horizons.append({"years": year, "target_date": target.strftime("%Y-%m-%d"),
                             "investment_date": actual.strftime("%Y-%m-%d"),
                             "cagr": clean_float(100 * (ratio ** (365 / days) - 1))})
        cagr_value = None
        xirr_value = None
        if len(horizons) >= cagr_n:
            cagr_value = clean_float(np.mean([h["cagr"] for h in horizons[:cagr_n]]))
        if len(horizons) >= xirr_n:
            # A unit investment at each anniversary; amount scale cancels out.
            cash_dates = investment_dates[:xirr_n] + [end.date()]
            amounts = [-1.0] * xirr_n + [sum(ratios[:xirr_n])]
            rate = xirr(cash_dates, amounts)
            xirr_value = clean_float(rate * 100) if rate is not None else None
        rows.append({"date": end, "cagr": cagr_value, "xirr": xirr_value, "horizons": horizons})
    return pd.DataFrame(rows, columns=["date", "cagr", "xirr", "horizons"])


def n_point_comparison(histories: dict[str, pd.DataFrame], from_date: date,
                       cagr_n: int = 3, xirr_n: int = 3, as_of: date | None = None) -> dict:
    validate_n(cagr_n)
    validate_n(xirr_n)
    published = {name: published_navs(nav) for name, nav in histories.items()}
    common = None
    for nav in published.values():
        index = pd.DatetimeIndex(nav["date"])
        common = index if common is None else common.intersection(index)
    common = pd.DatetimeIndex([]) if common is None else common.sort_values()
    if as_of is not None:
        common = common[common <= pd.Timestamp(as_of)]
    result = {"cagr_n": cagr_n, "xirr_n": xirr_n, "as_of_date": None, "summary": [], "series": []}
    if common.empty:
        return result
    end = common[-1]
    result["as_of_date"] = end.strftime("%Y-%m-%d")
    endpoints = common[common >= pd.Timestamp(from_date)].union(pd.DatetimeIndex([end]))
    for name, nav in published.items():
        returns = n_point_returns(nav, endpoints, cagr_n, xirr_n)
        latest = returns.iloc[-1]
        result["summary"].append({"mf": name, "cagr": clean_float(latest["cagr"]),
                                  "xirr": clean_float(latest["xirr"]), "horizons": latest["horizons"]})
        result["series"].extend({"date": row.date.strftime("%Y-%m-%d"), "mf": name,
                                 "cagr": clean_float(row.cagr), "xirr": clean_float(row.xirr)}
                                for row in returns.itertuples() if row.date >= pd.Timestamp(from_date))
    return result
