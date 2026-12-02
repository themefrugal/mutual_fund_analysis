from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

import api.core.compare as compare_core
from api.core.funds import parse_amfi_latest_nav
from api.core.compare import build_comparison_data, drawdown_long, growth_long, rebased_nav_long, rolling_cagr_long
from api.core.rolling import align_rolling_sip, rolling_sip_xirr, rolling_sip_xirr_records
from api.core.past_forward import (
    AnalysisConfig,
    build_observations,
    generate_narrative,
    nearest_conditional_observations,
    return_zones,
    scatter_metric_matrices,
    summarize_observations,
)
from api.core.sip import sip_analysis
from api.core.stp import stp_analysis
from api.core.swp import swp_analysis


def nav_frame(start: str, end: str, nav: float = 10.0) -> pd.DataFrame:
    return pd.DataFrame({"date": pd.date_range(start=start, end=end, freq="D"), "nav": nav})


def test_rolling_sip_comparison_requires_valid_shared_start_dates():
    dates = pd.date_range("2022-01-01", periods=4)
    base = pd.DataFrame({"startDate": dates[:3], "endDate": dates[:3] + pd.DateOffset(years=1), "xirr": [1.0, 2.0, 3.0]})
    other = pd.DataFrame({"startDate": dates[1:], "endDate": dates[1:] + pd.DateOffset(years=1), "xirr": [4.0, None, 6.0]})
    aligned = align_rolling_sip({"base": base, "other": other})
    assert aligned.to_dict("records") == [
        {"startDate": dates[1], "endDate": dates[1] + pd.DateOffset(years=1), "base": 2.0, "other": 4.0}
    ]
    assert align_rolling_sip({"base": base, "other": other.iloc[:0]}).empty


def test_return_zones_support_a_single_complete_window():
    observations = pd.DataFrame({"trailing_cagr": [3.0], "forward_cagr": [12.0]})
    zones, summary = return_zones(observations, hurdle_rate=10.0)
    assert zones["zone"].tolist() == ["Middle"]
    assert summary.loc[0, "median_forward"] == 12.0


def test_parse_amfi_latest_nav_uses_scheme_name_column():
    raw = pd.DataFrame(
        [
            ["Scheme Code", "ISIN Div Payout/ ISIN Growth", "ISIN Div Reinvestment", "Scheme Name"],
            ["119551", "INF209KA12Z1", "INF209KA13Z9", "Aditya Birla Sun Life Banking Fund"],
            ["Open Ended Schemes(Debt Scheme)", None, None, None],
        ]
    )

    parsed = parse_amfi_latest_nav(raw)

    assert parsed.to_dict(orient="records") == [
        {
            "schemeCode": "119551",
            "schemeISIN": "INF209KA12Z1",
            "schemeName": "Aditya Birla Sun Life Banking Fund",
        }
    ]


def test_parse_amfi_latest_nav_handles_name_before_isin_columns():
    raw = pd.DataFrame(
        [
            ["119551", "Aditya Birla Sun Life Banking Fund", "INF209KA12Z1", "INF209KA13Z9"],
            ["119552", "INF00XX01150", "INF00XX01184", "-"],
        ]
    )

    parsed = parse_amfi_latest_nav(raw)

    assert parsed.to_dict(orient="records") == [
        {
            "schemeCode": "119551",
            "schemeISIN": "INF209KA12Z1",
            "schemeName": "Aditya Birla Sun Life Banking Fund",
        }
    ]


def test_sip_step_up_affects_units_and_invested_amount(monkeypatch):
    monkeypatch.setattr("api.core.sip.get_nav", lambda scheme_code: nav_frame("2020-01-01", "2021-12-31", 10.0))

    result = sip_analysis(
        "123",
        dt.date(2020, 1, 1),
        dt.date(2021, 12, 31),
        monthly_amount=1000.0,
        step_up_pct=20.0,
    )

    last = result["series"][-1]
    assert round(last["invested_amount"], 2) == 26400.0
    assert round(last["cum_units"], 2) == 2640.0
    assert round(last["current_value"], 2) == 26400.0


def test_swp_caps_withdrawals_at_available_corpus(monkeypatch):
    monkeypatch.setattr("api.core.swp.get_nav", lambda scheme_code: nav_frame("2020-01-01", "2020-06-30", 10.0))

    result = swp_analysis(
        "123",
        dt.date(2020, 1, 1),
        dt.date(2020, 6, 30),
        initial_investment=1000.0,
        monthly_withdrawal=600.0,
    )

    assert result["depleted_on"] is not None
    assert result["series"][-1]["cur_value"] == 0.0
    assert result["series"][-1]["cum_amount"] == 1000.0


def test_stp_partial_transfer_does_not_create_extra_target_value(monkeypatch):
    source_nav = nav_frame("2020-01-01", "2020-03-31", 10.0)
    target_nav = nav_frame("2020-01-01", "2020-03-31", 10.0)

    def fake_get_nav(code: str) -> pd.DataFrame:
        return source_nav if code == "source" else target_nav

    monkeypatch.setattr("api.core.stp.get_nav", fake_get_nav)

    result = stp_analysis(
        "source",
        "target",
        dt.date(2020, 1, 1),
        dt.date(2020, 3, 31),
        initial_investment=1000.0,
        monthly_transfer=600.0,
    )

    assert [row["transfer_amount"] for row in result["series"]] == [600.0, 400.0, 0.0]
    assert result["source_final"] == 0.0
    assert result["target_final"] == 1000.0
    assert result["total_final"] == 1000.0


def test_rolling_sip_returns_empty_when_history_is_too_short():
    df_nav = nav_frame("2020-01-01", "2020-12-31", 10.0)

    result = rolling_sip_xirr(df_nav, window_years=2, monthly_amount=1000.0, step_up_pct=0.0)

    assert result.empty


@pytest.mark.parametrize(
    ("frequency", "first_start", "second_start"),
    [
        ("Monthly", "2020-01-31", "2020-02-29"),
        ("Weekly", "2020-01-06", "2020-01-13"),
        ("Daily", "2020-01-01", "2020-01-02"),
    ],
)
def test_rolling_sip_start_frequency_keeps_monthly_investments(monkeypatch, frequency, first_start, second_start):
    cashflow_dates = []

    def fake_xirr(dates, amounts):
        cashflow_dates.append(list(dates))
        return 0.1

    monkeypatch.setattr("api.core.rolling.xirr", fake_xirr)
    result = rolling_sip_xirr(nav_frame("2020-01-01", "2021-02-28"), 1, 1000.0, 0.0, frequency)

    assert result["startDate"].iloc[:2].dt.strftime("%Y-%m-%d").tolist() == [first_start, second_start]
    assert result["xirr"].eq(10.0).all()
    assert len(cashflow_dates[0]) == 13  # twelve monthly purchases and final redemption
    assert pd.Timestamp(cashflow_dates[0][0]).date() == pd.Timestamp(first_start).date()
    assert pd.Timestamp(cashflow_dates[0][1]).date() == (pd.Timestamp(first_start) + pd.DateOffset(months=1)).date()
    assert pd.Timestamp(cashflow_dates[0][-1]).date() == (pd.Timestamp(first_start) + pd.DateOffset(years=1)).date()


def test_daily_rolling_sip_requires_full_seven_years():
    navs = nav_frame("2019-10-01", "2026-10-05")

    result = rolling_sip_xirr(navs, 7, 1000.0, 0.0, "Daily")
    records = rolling_sip_xirr_records(navs, 7, 1000.0, 0.0, "Daily")

    assert result["startDate"].max() == pd.Timestamp("2019-10-05")
    assert result["endDate"].max() == pd.Timestamp("2026-10-05")
    assert records[-1]["start_date"] == "2019-10-05"
    assert records[-1]["end_date"] == "2026-10-05"


def test_monthly_rolling_sip_uses_calendar_anniversary_across_leap_year():
    navs = nav_frame("2019-02-28", "2020-02-28")

    result = rolling_sip_xirr(navs, 1, 1000.0, 0.0, "Monthly")

    assert result[["startDate", "endDate"]].iloc[0].tolist() == [
        pd.Timestamp("2019-02-28"), pd.Timestamp("2020-02-28")
    ]


def test_rolling_sip_redeems_at_maturity_nav(monkeypatch):
    navs = nav_frame("2020-01-01", "2021-01-01")
    navs.loc[navs["date"].eq(pd.Timestamp("2021-01-01")), "nav"] = 20.0
    cashflows = []

    def fake_xirr(dates, amounts):
        cashflows.append((dates, amounts))
        return 0.1

    monkeypatch.setattr("api.core.rolling.xirr", fake_xirr)
    rolling_sip_xirr(navs, 1, 1000.0, 0.0, "Daily")

    assert pd.Timestamp(cashflows[0][0][-1]) == pd.Timestamp("2021-01-01")
    assert cashflows[0][1][-1] == 24000.0


def test_compare_core_builds_combo_and_shared_frames(monkeypatch):
    df_mfs = pd.DataFrame(
        {
            "schemeCode": ["a", "b"],
            "schemeISIN": ["INF000000001", "INF000000002"],
            "schemeName": ["Fund A", "Fund B"],
        }
    )
    nav_a = pd.DataFrame({"date": pd.date_range("2020-01-01", "2021-12-31", freq="D"), "nav": 10.0})
    nav_b = pd.DataFrame({"date": pd.date_range("2020-01-01", "2021-12-31", freq="D"), "nav": 20.0})

    monkeypatch.setattr("api.core.compare.get_scheme_codes", lambda: df_mfs)
    monkeypatch.setattr("api.core.compare.get_nav", lambda code: nav_a if code == "a" else nav_b)

    comp = build_comparison_data(["a", "b"], combo_weights=[100.0])
    rebased = rebased_nav_long(comp, dt.date(2020, 1, 1))
    drawdown = drawdown_long(rebased)
    cagr = rolling_cagr_long(comp, years=1)
    growth = growth_long(comp, holding_years=1)

    assert comp.plot_names == ["Fund A", "Fund B", "combo"]
    assert comp.nav_wide["combo"].iloc[0] == 20.0
    assert set(rebased["mf"]) == {"Fund A", "Fund B", "combo"}
    assert drawdown["draw_down"].max() == 0.0
    assert set(cagr["mf"]) == {"Fund A", "Fund B", "combo"}
    assert set(growth["mf"]) == {"Fund A", "Fund B", "combo"}


def test_cached_compare_analysis_reuses_identical_request(monkeypatch):
    calls = 0

    def fake_compare(scheme_codes, from_date, combo_weights=None, **kwargs):
        nonlocal calls
        calls += 1
        return {"funds": [scheme_codes, from_date.isoformat(), combo_weights]}

    monkeypatch.setattr(compare_core, "compare_analysis", fake_compare)
    compare_core._compare_cache.clear()

    first = compare_core.cached_compare_analysis(["a", "b"], dt.date(2020, 1, 1), [100])
    second = compare_core.cached_compare_analysis(["a", "b"], dt.date(2020, 1, 1), [100.0])

    assert calls == 1
    assert second == first


def test_past_forward_observations_calculate_complete_calendar_year_windows():
    dates = pd.date_range("2018-01-01", "2025-12-31", freq="D")
    # 10% annual compounding makes each annualised window exactly 10%.
    navs = pd.DataFrame({"date": dates, "nav": 100 * (1.10 ** ((dates - dates[0]).days / 365))})
    config = AnalysisConfig(backward_years=2, forward_years=3, frequency="Monthly")

    observations, current = build_observations(navs, config)

    assert not observations.empty
    assert observations["as_of_date"].max() <= pd.Timestamp("2022-12-31")
    assert observations["trailing_cagr"].iloc[0] == pytest.approx(10.0, abs=.02)
    assert observations["forward_cagr"].iloc[0] == pytest.approx(10.0, abs=.02)
    assert current == pytest.approx(10.0, abs=.02)


def test_past_forward_summary_and_conditional_history_are_deterministic():
    dates = pd.date_range("2010-01-01", "2025-12-31", freq="D")
    navs = pd.DataFrame({"date": dates, "nav": 100 * (1.08 ** ((dates - dates[0]).days / 365))})
    config = AnalysisConfig(backward_years=1, forward_years=1, frequency="Weekly")
    observations, current = build_observations(navs, config)

    summary = summarize_observations(observations, config)
    matched, conditional = nearest_conditional_observations(observations, current or 0, 0)
    narrative = generate_narrative(summary, conditional, config, current)

    assert summary["valid_observations"] == len(observations)
    assert summary["regression_slope"] is not None
    assert len(matched) == conditional["matches"]
    assert "forecast" in " ".join(narrative["conclusion"]).lower()


def test_scatter_metric_matrices_cover_every_requested_horizon_pair():
    dates = pd.date_range("2000-01-01", "2025-12-31", freq="D")
    navs = pd.DataFrame({"date": dates, "nav": 100 * (1.06 ** ((dates - dates[0]).days / 365))})

    matrices = scatter_metric_matrices(navs, "Monthly", False, dates.min(), dates.max())

    assert matrices["Pearson correlation"].shape == (5, 10)
    assert matrices["Fitted line equation"].shape == (5, 10)
    assert matrices["Observation count"].at["1Y", "1Y"] != 0
