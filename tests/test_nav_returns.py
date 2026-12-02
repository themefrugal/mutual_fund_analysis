from datetime import date

import pandas as pd
import pytest

from api.core.nav_returns import nav_return_tables


def test_tables_use_published_month_ends_and_compound_through_last_complete_month():
    dates = pd.to_datetime(["2025-10-31", "2025-11-28", "2025-12-31", "2026-01-30",
                            "2026-02-27", "2026-03-31", "2026-04-30", "2026-05-04"])
    nav = pd.Series([100, 110, 99, 108.9, 121, 133.1, 119.79, 150], index=dates)
    history = nav.reindex(pd.date_range(dates[0], dates[-1], name="date")).ffill().reset_index(name="nav")
    history.attrs["reported_dates"] = tuple(dates)

    tables = nav_return_tables(history, as_of=date(2026, 5, 4))
    calendar = tables["calendar_year"]
    assert (calendar["months"][0], calendar["months"][-1]) == ("January", "December")
    previous, current = calendar["rows"]
    assert current["year"] == "2026"
    assert current["monthly_returns"][4:] == [None] * 8
    assert current["year_return"] == pytest.approx((119.79 / 99 - 1) * 100)
    assert previous["year"] == "2025"
    assert previous["monthly_returns"][:10] == [None] * 10
    assert previous["monthly_returns"][10:] == pytest.approx([10, -10])
    assert previous["year_return"] == pytest.approx(-1)

    financial = tables["financial_year"]
    assert (financial["months"][0], financial["months"][-1]) == ("April", "March")
    previous, current = financial["rows"]
    assert current["year"] == "2026–27"
    assert current["monthly_returns"][0] == pytest.approx(-10)
    assert current["year_return"] == pytest.approx(-10)
    assert previous["year"] == "2025–26"
    assert previous["monthly_returns"][-1] == pytest.approx(10)
    assert previous["year_return"] == pytest.approx(33.1)


def test_missing_month_does_not_create_a_return_or_a_discontinuous_year_total():
    history = pd.DataFrame({
        "date": pd.to_datetime(["2026-01-30", "2026-02-27", "2026-04-30", "2026-05-29"]),
        "nav": [100, 110, 90, 99],
    })
    row = nav_return_tables(history, as_of=date(2026, 6, 1))["calendar_year"]["rows"][0]
    assert row["monthly_returns"][:5] == [None, pytest.approx(10), None, None, pytest.approx(10)]
    assert row["year_return"] is None


def test_fund_with_only_current_month_nav_has_no_completed_months():
    history = pd.DataFrame({"date": pd.to_datetime(["2026-05-04"]), "nav": [100]})
    tables = nav_return_tables(history, as_of=date(2026, 5, 4))
    assert tables["calendar_year"]["rows"] == tables["financial_year"]["rows"] == []
