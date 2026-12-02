from datetime import date

import numpy as np
import pandas as pd
import pytest
from pyxirr import xirr
from pydantic import ValidationError

import api.core.compare as compare
import api.core.nav as nav_core
from api.core.n_point import n_point_comparison, n_point_returns
from api.models.schemas import CompareRequest, CompareResult


def growth(rate, start="2018-01-01", end="2025-01-01"):
    dates = pd.date_range(start, end, freq="B")
    return pd.DataFrame({"date": dates, "nav": 100 * (1 + rate) ** ((dates - pd.Timestamp(start)).days / 365)})


@pytest.mark.parametrize("rate", [0.10, 0.0, -0.20])
def test_constant_growth_returns_match_for_independent_n_values(rate):
    nav = growth(rate)
    result = n_point_returns(nav, pd.DatetimeIndex(["2025-01-01"]), 3, 5).iloc[0]
    assert result.cagr == pytest.approx(rate * 100, abs=1e-6)
    assert result.xirr == pytest.approx(rate * 100, abs=1e-6)
    assert len(result.horizons) == 5


def test_arithmetic_mean_and_actual_equal_purchase_cashflows():
    nav = pd.DataFrame({"date": pd.to_datetime(["2021-01-01", "2022-01-01", "2023-01-01", "2024-01-01"]),
                        "nav": [100., 125., 90., 150.]})
    row = n_point_returns(nav, pd.DatetimeIndex(["2024-01-01"]), 3, 3).iloc[0]
    annual = [(150 / 90 - 1) * 100, ((150 / 125) ** (365 / 730) - 1) * 100,
              ((150 / 100) ** (365 / 1095) - 1) * 100]
    expected_xirr = xirr(nav.date.dt.date.tolist(), [-1000, -1000, -1000, 1000 * (150/100 + 150/125 + 150/90)]) * 100
    assert row.cagr == pytest.approx(np.mean(annual))
    assert row.xirr == pytest.approx(expected_xirr)
    assert row.cagr != pytest.approx(row.xirr)


def test_first_published_nav_after_anniversary_excludes_forward_filled_navs():
    raw = pd.DataFrame({"date": pd.to_datetime(["2023-01-06", "2023-01-09", "2024-01-08"]), "nav": [100., 120., 144.]})
    filled = raw.set_index("date").reindex(pd.date_range("2023-01-06", "2024-01-08", name="date")).ffill().reset_index()
    filled.attrs["reported_dates"] = tuple(raw.date)
    row = n_point_returns(filled, pd.DatetimeIndex(["2024-01-08"]), 1, 1).iloc[0]
    assert row.horizons[0]["target_date"] == "2023-01-08"
    assert row.horizons[0]["investment_date"] == "2023-01-09"
    expected = ((144 / 120) ** (365 / 364) - 1) * 100
    assert row.cagr == pytest.approx(expected)
    assert row.xirr == pytest.approx(expected)


def test_leap_day_uses_calendar_anniversary():
    nav = growth(.08, end="2024-03-01")
    row = n_point_returns(nav, pd.DatetimeIndex(["2024-02-29"]), 1, 1).iloc[0]
    assert row.horizons[0]["target_date"] == "2023-02-28"
    assert row.cagr == pytest.approx(8.)
    assert row.xirr == pytest.approx(8.)


def test_partial_history_is_not_averaged_and_metrics_are_independent():
    nav = growth(.1, start="2023-01-02")
    row = n_point_returns(nav, pd.DatetimeIndex(["2025-01-01"]), 3, 1).iloc[0]
    assert row.cagr is None
    assert row.xirr == pytest.approx(10.)
    assert len(row.horizons) == 1  # the oldest anniversary predates inception


def test_comparison_uses_same_endpoint_and_individual_full_histories():
    histories = {"Older": growth(.1), "Newer": growth(.2, start="2023-01-02")}
    result = n_point_comparison(histories, date(2024, 12, 1), 3, 1, date(2024, 12, 29))
    assert result["as_of_date"] == "2024-12-27"
    assert result["summary"][0]["cagr"] == pytest.approx(10.)
    assert result["summary"][1]["cagr"] is None
    assert all(point["date"] <= "2024-12-27" for point in result["series"])
    assert result["summary"][1]["xirr"] == pytest.approx(20.)


@pytest.mark.parametrize("n", [0, -1, 31, 1.5, True])
def test_invalid_n_is_rejected_by_core_and_api(n):
    with pytest.raises(ValueError):
        n_point_returns(growth(.1), pd.DatetimeIndex(["2025-01-01"]), n, 3)
    with pytest.raises(ValidationError):
        CompareRequest(scheme_codes=["a"], from_date=date(2020, 1, 1), xirr_n=n)


def test_cache_distinguishes_both_n_values_and_as_of_date(monkeypatch):
    calls = []
    def fake(*args, **kwargs):
        calls.append(kwargs)
        return kwargs
    monkeypatch.setattr(compare, "compare_analysis", fake)
    compare._compare_cache.clear()
    for kwargs in [{}, {}, {"cagr_n": 5}, {"xirr_n": 5}, {"n_point_as_of": date(2024, 1, 1)}]:
        compare.cached_compare_analysis(["a"], date(2020, 1, 1), **kwargs)
    assert len(calls) == 4
    compare._compare_cache.clear()


def test_nav_fetch_preserves_published_dates_through_cache(monkeypatch):
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
    monkeypatch.setattr(nav_core.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    monkeypatch.setattr(nav_core.json, "load", lambda response: {"data": [
        {"date": "06-01-2023", "nav": "100"}, {"date": "09-01-2023", "nav": "120"}]})
    nav_core._nav_cache.clear()
    first = nav_core.get_nav("test")
    cached = nav_core.get_nav("test")
    assert len(first) == 4
    assert cached.attrs["reported_dates"] == ("2023-01-06", "2023-01-09")
    nav_core._nav_cache.clear()


def test_comparison_response_includes_combo_and_serializes_nulls(monkeypatch):
    monkeypatch.setattr(compare, "get_scheme_codes", lambda: pd.DataFrame({"schemeCode": ["a", "b"], "schemeName": ["A", "B"]}))
    monkeypatch.setattr(compare, "get_nav", lambda code: growth(.1, start="2023-01-02"))
    result = compare.compare_analysis(["a", "b"], date(2024, 12, 1), [100.], cagr_n=3, xirr_n=1)
    validated = CompareResult.model_validate(result)
    assert [row.mf for row in validated.n_point.summary] == ["A", "B", "combo"]
    assert all(row.cagr is None for row in validated.n_point.summary)
    assert all(row.xirr == pytest.approx(10.) for row in validated.n_point.summary)
    assert 'NaN' not in validated.model_dump_json()
