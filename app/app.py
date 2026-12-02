from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.core.cagr import cagr_distributions, get_cagr  # noqa: E402
from api.core.compare import (  # noqa: E402
    build_comparison_data,
    drawdown_long,
    growth_long,
    rebased_nav_long,
    rolling_cagr_long,
    validate_combo_weights,
)
from api.core.common import validate_date_range  # noqa: E402
from api.core.funds import get_scheme_codes as core_get_scheme_codes  # noqa: E402
from api.core.nav import get_nav as core_get_nav  # noqa: E402
from api.core.nav_returns import nav_return_tables  # noqa: E402
from api.core.n_point import n_point_comparison  # noqa: E402
from api.core.past_forward import (  # noqa: E402
    AnalysisConfig,
    FREQUENCIES,
    build_observations,
    generate_narrative,
    nearest_conditional_observations,
    return_zones,
    scatter_metric_matrices,
    summarize_observations,
)
from api.core.rolling import align_rolling_sip, rolling_sip_xirr  # noqa: E402
from api.core.sip import sip_analysis  # noqa: E402
from api.core.stp import stp_analysis  # noqa: E402
from api.core.swp import swp_analysis  # noqa: E402
APP_DIR = str(Path(__file__).resolve().parent)
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)
from presentation import PALETTE, apply_style, brand, data_table, page_header, plot_chart, section, welcome  # noqa: E402


st.set_page_config(page_title="Mutual Fund Analysis", page_icon="◈", layout="wide")
apply_style()


@st.cache_data(ttl=12 * 60 * 60)
def get_scheme_codes() -> pd.DataFrame:
    return core_get_scheme_codes()


@st.cache_data(ttl=12 * 60 * 60)
def get_nav(scheme_code: str) -> pd.DataFrame:
    return core_get_nav(scheme_code)


@st.cache_data(show_spinner=False)
def get_full_duration_rolling_sip_xirr(
    df_navs: pd.DataFrame, window_years: int, monthly_amount: float, step_up_pct: float, frequency: str
) -> pd.DataFrame:
    return rolling_sip_xirr(df_navs, window_years, monthly_amount, step_up_pct, frequency)


@st.cache_data(show_spinner=False)
def get_scatter_metric_matrices(
    df_navs: pd.DataFrame,
    frequency: str,
    non_overlapping: bool,
    start_date: dt.date,
    end_date: dt.date,
) -> dict[str, pd.DataFrame]:
    return scatter_metric_matrices(
        df_navs,
        frequency,
        non_overlapping,
        pd.Timestamp(start_date),
        pd.Timestamp(end_date),
    )


def show_error(exc: Exception) -> None:
    st.error(str(exc))


def as_date(value: pd.Timestamp) -> dt.date:
    return pd.Timestamp(value).date()


def get_selected_code(df_mfs: pd.DataFrame, scheme_name: str) -> str:
    matches = df_mfs.loc[df_mfs["schemeName"] == scheme_name, "schemeCode"]
    if matches.empty:
        raise ValueError(f"Could not resolve scheme code for {scheme_name}.")
    return str(matches.iloc[0]).strip()


def parse_weights(weight_text: str, expected_count: int) -> list[float]:
    try:
        weights = [float(x.strip()) for x in weight_text.split(",") if x.strip()]
    except ValueError as exc:
        raise ValueError("Weights must be comma-separated numbers.") from exc
    validate_combo_weights(weights, expected_count)
    return weights


def records_to_df(records: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(records)
    if not df.empty and "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    return df


def nav_return_cell_style(value: float | None) -> str:
    if pd.isna(value):
        return "background-color: #e2e8f0"
    if value > 0:
        return "background-color: #bbf7d0; color: #14532d"
    if value < 0:
        return "background-color: #fecaca; color: #7f1d1d"
    return ""


def render_nav_returns(df_navs: pd.DataFrame) -> None:
    section("Monthly NAV returns",
            "Returns use the last published NAV of each completed month. "
            "The Year column compounds the available months. Blank cells indicate unavailable returns.")
    tables = nav_return_tables(df_navs)
    calendar, financial = st.tabs(["Calendar year", "Financial year"])
    for tab, table in ((calendar, tables["calendar_year"]), (financial, tables["financial_year"])):
        with tab:
            if not table["rows"]:
                st.info("No completed months of NAV history are available.")
                continue
            columns = [*table["months"], "Year"]
            values = [[*row["monthly_returns"], row["year_return"]] for row in table["rows"]]
            frame = pd.DataFrame(values, columns=columns, dtype=float)
            frame.insert(0, "Period", [row["year"] for row in table["rows"]])
            styled = frame.style.map(nav_return_cell_style, subset=columns).set_properties(
                subset=["Year"], **{"font-weight": "bold"},
            )
            config = {column: st.column_config.NumberColumn(format="%.2f%%") for column in columns}
            st.dataframe(styled, width="stretch", hide_index=True, column_config=config)


def render_nav(df_navs: pd.DataFrame) -> None:
    nav = df_navs["nav"]
    latest, high, return_card, count = st.columns(4)
    latest.metric("Latest NAV", f"₹{nav.iloc[-1]:,.4f}")
    high.metric("All-time high", f"₹{nav.max():,.4f}")
    return_card.metric("Since first available NAV", f"{(nav.iloc[-1] / nav.iloc[0] - 1):.1%}")
    count.metric("Calendar days", f"{len(nav):,}")
    section("Net asset value", "Daily NAV across the available history. Use the scale control to change the chart display.")
    nav_log_y = st.checkbox("Log Y-Axis", value=True, key="nav_log_y")
    plot_chart(px.line(df_navs, x="date", y="nav", log_y=nav_log_y), width="stretch")
    render_nav_returns(df_navs)
    with st.expander("Explore NAV data"):
        data_table(df_navs, width="stretch", column_config={
            "date": st.column_config.DateColumn("Date", format="DD MMM YYYY"),
            "nav": st.column_config.NumberColumn("NAV (₹)", format="%.4f"),
        })


def render_cagr(df_navs: pd.DataFrame) -> None:
    frames = [get_cagr(df_navs, y) for y in range(1, 11)]
    df_cagrs = pd.concat(frames, ignore_index=True)
    if df_cagrs.empty:
        st.warning("This fund does not have enough NAV history for CAGR analysis.")
        return

    section("Rolling CAGR", "Annualised returns across holding periods from 1 to 10 years.")
    plot_chart(px.line(df_cagrs, x="date", y="cagr", color="years"), width="stretch")
    with st.expander("Explore rolling CAGR data"):
        data_table(df_cagrs, width="stretch")

    stats = df_cagrs.groupby("years")["cagr"].describe().reset_index()
    with st.expander("CAGR statistics · minimum, median and maximum"):
        data_table(stats, width="stretch")

    df_yield = df_cagrs.groupby("years")["cagr"].agg(["min", "max"]).reset_index()
    df_yield_long = pd.melt(df_yield, id_vars="years", value_vars=["min", "max"], var_name="stat", value_name="cagr")
    section("Returns by holding period", "Minimum and maximum CAGR for each holding period.")
    plot_chart(px.line(df_yield_long, x="years", y="cagr", color="stat", markers=True), width="stretch")

    distributions = cagr_distributions(df_cagrs)
    if not distributions.empty:
        section("Return distributions")
        distributions["period"] = distributions["years"].astype(str) + "Y"
        plot_chart(px.line(distributions, x="cagr", y="density", color="period",
                           labels={"cagr": "CAGR (%)", "density": "Density", "period": "Holding period"}), width="stretch")

    valid_years = sorted(df_cagrs.loc[df_cagrs["cagr"].notna(), "years"].unique().tolist())
    if not valid_years:
        return
    sel_year = st.selectbox(
        "Year for Histogram:",
        valid_years,
        index=0,
        key="cagr_hist_year",
    )
    df_hist = df_cagrs.loc[df_cagrs["years"] == sel_year, "cagr"].dropna()
    fig_hist = go.Figure(go.Histogram(x=df_hist, nbinsx=50))
    for val, color, label, dash in [
        (df_hist.mean(), "black", "Mean", "dash"),
        (df_hist.median(), "red", "Median", "dash"),
        (df_hist.quantile(0.25), "blue", "P25", "dot"),
        (df_hist.quantile(0.75), "blue", "P75", "dot"),
        (df_hist.min(), "black", "Min", "solid"),
        (df_hist.max(), "black", "Max", "solid"),
    ]:
        if pd.notna(val):
            fig_hist.add_vline(x=val, line_dash=dash, line_color=color, annotation_text=label)
    section(f"CAGR distribution · {sel_year}-year holding period")
    plot_chart(fig_hist, width="stretch")


def render_past_vs_forward(df_navs: pd.DataFrame, fund_name: str) -> None:
    """Render the dedicated within-fund trailing-versus-forward analysis."""
    section("Analysis settings")
    st.caption("Within-fund historical analysis. It describes previous return combinations and is not a forecast or recommendation.")
    minimum_date, maximum_date = as_date(df_navs["date"].min()), as_date(df_navs["date"].max())
    with st.container(border=True, key="mf-panel-0"):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            backward_years = st.selectbox("Trailing period", list(range(1, 11)), index=1, format_func=lambda y: f"{y} years")
        with c2:
            forward_years = st.selectbox("Forward period", list(range(1, 11)), index=2, format_func=lambda y: f"{y} years")
        with c3:
            frequency = st.selectbox("Observation frequency", list(FREQUENCIES), index=1)
        with c4:
            non_overlapping = st.checkbox("Use non-overlapping observations", value=False)
        d1, d2, d3 = st.columns(3)
        with d1:
            start_date = st.date_input("Analysis start", value=minimum_date, min_value=minimum_date, max_value=maximum_date, key="pvf_start")
        with d2:
            end_date = st.date_input("Analysis end", value=maximum_date, min_value=minimum_date, max_value=maximum_date, key="pvf_end")
        with d3:
            hurdle_rate = st.number_input("Annual hurdle rate (%)", value=0.0, step=1.0, key="pvf_hurdle")
    if start_date >= end_date:
        st.warning("Analysis start must be before analysis end.")
        return

    config = AnalysisConfig(backward_years, forward_years, frequency, non_overlapping, float(hurdle_rate))
    observations, current_trailing = build_observations(df_navs, config, pd.Timestamp(start_date), pd.Timestamp(end_date))
    if observations.empty:
        st.warning("No complete backward and forward return windows are available for these settings.")
        return
    summary = summarize_observations(observations, config)
    st.caption(
        "Return mode: absolute CAGR. Benchmark-relative analysis and comparison-fund overlays are unavailable because this application has no reliable benchmark-history source. "
        "Daily observations provide the most, and most heavily overlapping, points; weekly and monthly observations reduce overlap."
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Valid observations", summary["valid_observations"])
    m2.metric("Approx. independent windows", summary["approx_independent_windows"])
    m3.metric("Median trailing CAGR", f"{summary['median_trailing']:.2f}%")
    m4.metric("Median subsequent CAGR", f"{summary['median_forward']:.2f}%")
    st.warning(
        f"Overlap warning: {len(observations)} plotted observations are rolling windows. Their approximate independent-window count is "
        f"{summary['approx_independent_windows']}; correlations and fitted lines are descriptive diagnostics only.",
        icon="⚠️",
    )
    st.caption(
        f"Eligible as-of dates run from {summary['earliest_as_of_date']} to {summary['latest_as_of_date']}. "
        f"Recent dates are excluded because a complete {forward_years}-year forward period is not yet available."
    )

    section("Trailing vs subsequent returns", "Each point represents one historical observation window.")
    show_zero, show_medians, show_regression = st.columns(3)
    with show_zero:
        zero_lines = st.checkbox("Show zero lines", value=True)
    with show_medians:
        median_lines = st.checkbox("Show median lines", value=False)
    with show_regression:
        regression_line = st.checkbox("Show fitted line", value=True)
    fig = px.scatter(
        observations,
        x="trailing_cagr",
        y="forward_cagr",
        labels={"trailing_cagr": f"Trailing {backward_years}-year CAGR (%)", "forward_cagr": f"Subsequent {forward_years}-year CAGR (%)"},
        custom_data=["as_of_date", "backward_start_date", "forward_end_date", "backward_start_nav", "as_of_nav", "forward_end_nav"],
        opacity=.7,
    )
    fig.update_traces(
        marker={"color": "#2563eb", "size": 8},
        hovertemplate=(f"Fund: {fund_name}<br>As-of date: %{{customdata[0]|%Y-%m-%d}}<br>"
            "Trailing window: %{customdata[1]|%Y-%m-%d} to %{customdata[0]|%Y-%m-%d}<br>"
            "Trailing CAGR: %{x:.2f}%<br>Forward window: %{customdata[0]|%Y-%m-%d} to %{customdata[2]|%Y-%m-%d}<br>"
            "Subsequent CAGR: %{y:.2f}%<br>Calendar-aligned NAVs: %{customdata[3]:.2f}, %{customdata[4]:.2f}, %{customdata[5]:.2f}<extra></extra>"),
    )
    if zero_lines:
        fig.add_vline(x=0, line_dash="dash", line_color="gray")
        fig.add_hline(y=0, line_dash="dash", line_color="gray")
    if median_lines:
        fig.add_vline(x=observations.trailing_cagr.median(), line_dash="dot", line_color="#f59e0b")
        fig.add_hline(y=observations.forward_cagr.median(), line_dash="dot", line_color="#f59e0b")
    if regression_line and summary.get("regression_slope") is not None:
        line_x = np.linspace(observations.trailing_cagr.min(), observations.trailing_cagr.max(), 100)
        line_y = summary["regression_intercept"] + summary["regression_slope"] * line_x
        fig.add_scatter(x=line_x, y=line_y, mode="lines", name="Linear fit", line={"color": "#f59e0b"})
    plot_chart(fig, width="stretch")

    range_min, range_max = float(observations.trailing_cagr.min()), float(observations.trailing_cagr.max())
    if range_min < range_max:
        _, range_column, _ = st.columns([1, 10, 1])
        with range_column:
            selected_range = st.slider(
                f"Trailing {backward_years}-year CAGR range for the distribution (%)", range_min, range_max,
                (range_min, range_max), step=max((range_max - range_min) / 100, .01), key="pvf_range",
            )
        distribution = observations.loc[observations.trailing_cagr.between(*selected_range), "forward_cagr"]
    else:
        distribution = observations.forward_cagr
    section(f"Distribution of subsequent {forward_years}-year returns")
    st.caption(f"{len(distribution):,} of {len(observations):,} plotted observations match the selected trailing-return range.")
    distribution_fig = go.Figure(go.Histogram(x=distribution, nbinsx=50))
    distribution_fig.update_layout(xaxis_title=f"Subsequent {forward_years}-year CAGR (%)", yaxis_title="Occurrences")
    for value, colour, label in [(distribution.mean(), "black", "Mean"), (distribution.median(), "red", "Median")]:
        distribution_fig.add_vline(x=value, line_dash="dash", line_color=colour, annotation_text=label)
    plot_chart(distribution_fig, width="stretch")

    section("Historical interpretation")
    matched, conditional = nearest_conditional_observations(observations, current_trailing if current_trailing is not None else float(observations.trailing_cagr.median()), float(hurdle_rate))
    narrative = generate_narrative(summary, conditional, config, current_trailing)
    with st.container(border=True, key="mf-panel-1"):
        for narrative_section in ["data_coverage", "relationship", "conditional_history", "limitations", "conclusion"]:
            for sentence in narrative[narrative_section]:
                st.write(sentence)

    st.subheader("What historically followed similar trailing returns?")
    target = st.number_input(
        f"Trailing {backward_years}-year CAGR to compare (%)", value=float(current_trailing if current_trailing is not None else observations.trailing_cagr.median()), step=1.0,
    )
    matched, conditional = nearest_conditional_observations(observations, float(target), float(hurdle_rate))
    st.caption("Historical conditional estimates from nearest within-fund observations; they are not model predictions.")
    if not matched.empty:
        data_table(pd.DataFrame([conditional]), width="stretch")
        st.download_button("Download matched observations CSV", matched.to_csv(index=False), "conditional-history.csv", "text/csv")

    st.subheader("Return zones within this fund")
    zoned, zone_summary = return_zones(observations, float(hurdle_rate))
    data_table(zone_summary, width="stretch")
    plot_chart(
        px.box(
            zoned,
            x="zone",
            y="forward_cagr",
            category_orders={"zone": ["Low", "Middle", "High"]},
            labels={"zone": "Trailing-return zone", "forward_cagr": f"Subsequent {forward_years}-year CAGR (%)"},
        ),
        width="stretch",
    )

    with st.expander("Detailed descriptive statistics"):
        data_table(pd.DataFrame([summary]), width="stretch")
    section("Research data")
    download_columns = st.columns(2)
    with download_columns[0]:
        st.download_button("Download observation-level CSV", observations.to_csv(index=False), "past-forward-observations.csv", "text/csv")
    with download_columns[1]:
        st.download_button("Download statistics CSV", pd.DataFrame([summary]).to_csv(index=False), "past-forward-statistics.csv", "text/csv")
    with st.expander("Methodology and limitations"):
        st.markdown(
            f"Each point is an as-of date: its x-value is the annualised return over the preceding {backward_years} years and its y-value is the annualised return over the following {forward_years} years. "
            "NAV history is calendar-expanded by carrying the latest published NAV through weekends and holidays. Recent as-of dates cannot appear until a complete forward window exists. "
            "Daily, weekly, and monthly observations overlap heavily; this view is descriptive, not evidence of causation or a forecast. Benchmark-relative mode and benchmark comparisons are unavailable because this application has no reliable benchmark history source."
        )

    st.subheader("Complete scatter-derived metric tables")
    st.caption("Rows are trailing-return horizons; columns are subsequent-return horizons. Every cell uses all complete observations from its own scatter and is independent of the selections above.")
    matrices = get_scatter_metric_matrices(df_navs, frequency, non_overlapping, start_date, end_date)
    table_tabs = st.tabs(["Correlation", "R-squared", "Line equation", "Observations", "Diagnostics"])
    with table_tabs[0]:
        st.markdown("**Pearson correlation**")
        data_table(matrices["Pearson correlation"], width="stretch")
        st.markdown("**Spearman rank correlation**")
        data_table(matrices["Spearman correlation"], width="stretch")
    with table_tabs[1]:
        data_table(matrices["R-squared"], width="stretch")
    with table_tabs[2]:
        st.caption("Each equation is `subsequent CAGR = intercept + slope × trailing CAGR`; returns are measured in percentage points.")
        data_table(matrices["Fitted line equation"], width="stretch")
    with table_tabs[3]:
        data_table(matrices["Observation count"], width="stretch")
    with table_tabs[4]:
        st.markdown("**Regression slope**")
        data_table(matrices["Regression slope"], width="stretch")
        st.markdown("**Regression intercept**")
        data_table(matrices["Regression intercept"], width="stretch")
        st.markdown("**Residual standard error**")
        data_table(matrices["Residual standard error"], width="stretch")


def render_comparison(df_mfs: pd.DataFrame, sel_name: str) -> None:
    section("Comparison settings", "Select up to five comparison funds. The fund in the sidebar remains the base fund.")
    with st.container(border=True, key="mf-panel-2"):
        check_combo = st.checkbox("Compare against a combination of MF?", value=False)
        names_comp = st.multiselect("Select Mutual Funds to Compare:", [name for name in df_mfs.schemeName.unique() if name != sel_name], max_selections=5)
        all_names = [sel_name, *names_comp]
        scheme_codes = [get_selected_code(df_mfs, name) for name in all_names]
        weights = None

        if check_combo:
            if not names_comp:
                st.warning("Select at least one comparison fund to build a weighted combo.")
                return
            default = ", ".join([f"{100 / len(names_comp):.2f}"] * len(names_comp))
            wt_text = st.text_input("Weightage for comparison funds only:", value=default, key=f"weights_{tuple(scheme_codes)}")
            try:
                weights = parse_weights(wt_text, len(names_comp))
                st.success("Weights add up to 100.0.")
                st.caption("The selected/base fund is excluded from the combo.")
            except ValueError as exc:
                st.error(str(exc))
                return

    try:
        comp = build_comparison_data(scheme_codes, combo_weights=weights)
    except ValueError as exc:
        st.warning(str(exc))
        return

    fund_colors = {name: PALETTE[i % len(PALETTE)] for i, name in enumerate(comp.plot_names)}
    recovery = pd.DataFrame(comp.drawdown_recovery)
    if not recovery.empty:
        recovery = recovery.rename(
            columns={
                "name": "Fund",
                "latest_date": "LatestDate",
                "latest_nav": "LatestNAV",
                "last_seen_date": "BackToDate",
                "last_seen_nav": "NAVThen",
            }
        )
        with st.expander("Drawdown recovery · when the current NAV level was last seen"):
            data_table(recovery, width="stretch", column_config={
                "LatestDate": "Latest date", "LatestNAV": "Latest NAV (₹)",
                "BackToDate": "Level last seen", "NAVThen": "NAV then (₹)",
            })

    min_date = as_date(comp.nav_wide.index.min())
    max_date = as_date(comp.nav_wide.index.max())
    section("Cumulative growth")
    col1, col2 = st.columns(2)
    with col1:
        from_date = st.date_input("From Date:", value=min_date, min_value=min_date, max_value=max_date)
    with col2:
        log_y = st.checkbox("Log Y-Axis", value=True, key="cumr_log_y")

    try:
        df_rebased_long = rebased_nav_long(comp, from_date)
    except ValueError as exc:
        st.warning(str(exc))
        return

    plot_chart(
        px.line(df_rebased_long, x="date", y="rebased_nav", color="mf", log_y=log_y),
        width="stretch", colors=fund_colors,
    )

    section("N-point returns", "Compare annual entry points ending on the same date.")
    nc1, nc2, nc3 = st.columns(3)
    with nc1:
        cagr_n = st.number_input("N-point CAGR · n", min_value=1, max_value=30, value=3, step=1)
    with nc2:
        xirr_n = st.number_input("N-point XIRR · n", min_value=1, max_value=30, value=3, step=1)
    with nc3:
        n_as_of = st.date_input("N-point comparison date", value=max_date, min_value=min_date, max_value=max_date)
    points = n_point_comparison(comp.published_histories, from_date, int(cagr_n), int(xirr_n), n_as_of)
    st.caption("CAGR averages the annualized returns from 1 through n years ago. XIRR uses equal annual purchases and one final redemption. "
               "Purchases use the first published NAV on or after each anniversary; annualization uses actual days / 365.")
    if points["as_of_date"] is None:
        st.warning("No shared published NAV date is available on or before the comparison date.")
    else:
        st.caption(f"Valuation date: {points['as_of_date']} · last shared published NAV date on or before your selection. "
                   "N/A means the full n-year history is unavailable. Historical charts begin at From Date.")
        table = pd.DataFrame(points["summary"])[["mf", "cagr", "xirr"]]
        table["CAGR rank"] = table["cagr"].rank(ascending=False, method="min").astype("Int64")
        table["XIRR rank"] = table["xirr"].rank(ascending=False, method="min").astype("Int64")
        data_table(table.sort_values("cagr", ascending=False).rename(columns={"mf": "Fund", "cagr": f"{cagr_n}-point CAGR (%)", "xirr": f"{xirr_n}-point XIRR (%)"}), width="stretch")
        if all(row["cagr"] is None and row["xirr"] is None for row in points["summary"]):
            st.info("Not enough history for these n values. Choose a smaller n or a later comparison date.")
        details = [{"Fund": row["mf"], **h} for row in points["summary"] for h in row["horizons"]]
        with st.expander("Annual entry dates and individual CAGR returns"):
            if details:
                data_table(pd.DataFrame(details).rename(columns={"years": "Years ago", "target_date": "Anniversary", "investment_date": "Published NAV date", "cagr": "CAGR (%)"}), width="stretch")
        history = pd.DataFrame(points["series"])
        if not history.empty:
            for metric, n in [("cagr", cagr_n), ("xirr", xirr_n)]:
                valid = history.dropna(subset=[metric])
                if not valid.empty:
                    plot_chart(px.line(valid, x="date", y=metric, color="mf", title=f"{n}-point {metric.upper()} over time",
                                       labels={metric: "Annualized return (%)", "date": "Valuation date", "mf": "Fund"}), width="stretch", colors=fund_colors)

    section("Rolling CAGR comparison")
    sel_year = st.number_input("Investment Duration (Number of Years):", value=1, min_value=1, max_value=10, step=1)
    df_cagr_all = rolling_cagr_long(comp, from_date=from_date, years=int(sel_year))
    if df_cagr_all.empty:
        st.warning("Not enough history for the selected rolling CAGR period.")
    else:
        plot_chart(px.line(df_cagr_all, x="date", y="cagr", color="mf"), width="stretch", colors=fund_colors)

    section("Drawdown comparison")
    df_drawdown = drawdown_long(df_rebased_long)
    drawdown_chart = px.line(df_drawdown, x="date", y="draw_down", color="mf", labels={"draw_down": "Drawdown"})
    drawdown_chart.update_yaxes(tickformat=".0%", hoverformat=".2%", rangemode="tozero")
    plot_chart(drawdown_chart, width="stretch", colors=fund_colors)

    section("Growth of ₹1,000")
    sel_growth = st.number_input("Holding Period (Years):", value=5, min_value=1, max_value=10, step=1, key="growth_year")
    df_growth = growth_long(comp, from_date=from_date, holding_years=int(sel_growth))
    if not df_growth.empty:
        plot_chart(px.line(df_growth, x="date", y="end_value", color="mf"), width="stretch", colors=fund_colors)
    else:
        st.warning("Not enough history for the selected holding period.")

def render_sip(sel_code: str, df_navs: pd.DataFrame) -> None:
    section("Investment settings", "Amounts are in Indian rupees. Results update when you change a setting.")
    min_date = as_date(df_navs["date"].min())
    max_date = as_date(df_navs["date"].max())
    with st.container(border=True, key="mf-panel-3"):
        col1, col2, col3 = st.columns(3)
        with col1:
            start_date = st.date_input("Start Date:", min_date, min_value=min_date, max_value=max_date, key=f"sip_start_{sel_code}")
        with col2:
            end_date = st.date_input("End Date:", max_date, min_value=min_date, max_value=max_date, key=f"sip_end_{sel_code}")
        with col3:
            monthly_amount = st.number_input("Monthly SIP Amount:", value=1000, min_value=100, step=100)
        step_up_pct = st.number_input("Annual Step-up (%):", value=5.0, min_value=0.0, step=1.0)

    try:
        validate_date_range(start_date, end_date)
        result = sip_analysis(sel_code, start_date, end_date, float(monthly_amount), float(step_up_pct))
    except Exception as exc:
        show_error(exc)
        return

    df_series = records_to_df(result["series"])
    if df_series.empty:
        st.warning("No SIP series could be generated.")
        return
    last = df_series.iloc[-1]
    xirr, invested, value, gain = st.columns(4)
    xirr.metric("XIRR", f"{result['xirr']:.2f}%" if result["xirr"] is not None else "N/A")
    invested.metric("Total invested", f"₹{last['invested_amount']:,.2f}")
    value.metric("Current value", f"₹{last['current_value']:,.2f}")
    gain.metric("Gain / loss", f"₹{last['current_value'] - last['invested_amount']:,.2f}")
    df_long = pd.melt(df_series[["date", "invested_amount", "current_value"]], id_vars="date", var_name="component", value_name="amount")
    section("Invested amount vs current value")
    plot_chart(px.line(df_long, x="date", y="amount", color="component"), width="stretch")

    section("Unit accumulation · normalised")
    df_norm = df_series.copy()
    df_norm["invested_amount"] = df_norm["invested_amount"] / df_norm["invested_amount"].iloc[-1]
    df_norm["cum_units"] = df_norm["cum_units"] / df_norm["cum_units"].iloc[-1]
    df_norm_long = pd.melt(df_norm[["date", "invested_amount", "cum_units"]], id_vars="date", var_name="component", value_name="proportion")
    plot_chart(px.line(df_norm_long, x="date", y="proportion", color="component"), width="stretch")


def render_rolling_sip(df_navs: pd.DataFrame, df_mfs: pd.DataFrame, sel_name: str) -> None:
    max_date = as_date(df_navs["date"].max())
    section("Rolling SIP analysis", "Compare outcomes by the date each SIP window ends. Investments remain monthly; frequency controls how often a new rolling window starts.")
    with st.container(border=True, key="mf-panel-4"):
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            window_years = st.number_input("SIP Duration (years):", value=7, min_value=1, max_value=20, step=1)
        with col2:
            roll_amount = st.number_input("Rolling Monthly SIP Amount:", value=1000, min_value=100, step=100)
        with col3:
            roll_step_up = st.number_input("Rolling Annual Step-up (%):", value=0.0, min_value=0.0, step=1.0)
        with col4:
            roll_frequency = st.selectbox("Rolling start frequency:", ["Monthly", "Weekly", "Daily"])
    try:
        df_roll = get_full_duration_rolling_sip_xirr(df_navs, int(window_years), float(roll_amount), float(roll_step_up), roll_frequency).dropna(subset=["xirr"])
    except Exception as exc:
        show_error(exc)
        return
    if df_roll.empty:
        st.warning("No valid rolling windows found for this duration and date range.")
        return
    st.caption(
        f"Latest NAV: {max_date:%d %b %Y}. Each window redeems after the full {int(window_years)}-year period. "
        "Daily starts use calendar days, weekly starts use Mondays, and investments remain monthly. "
        "Weekend and holiday NAVs use the latest published value."
    )
    plot_chart(px.histogram(df_roll, x="xirr", nbins=40, labels={"xirr": "XIRR (%)"}), width="stretch")
    rolling_chart = st.empty()
    comparison_names = st.multiselect(
        "Select Mutual Funds to Compare:",
        sorted(name for name in df_mfs.schemeName.dropna().unique() if name != sel_name),
        max_selections=5,
        key="sip_rolling_comparison_funds",
    )
    rolling_by_fund = {sel_name: df_roll}
    for name in comparison_names:
        try:
            code = get_selected_code(df_mfs, name)
            fund_navs = get_nav(code)
            fund_roll = get_full_duration_rolling_sip_xirr(
                fund_navs, int(window_years), float(roll_amount), float(roll_step_up), roll_frequency
            ).dropna(subset=["xirr"])
        except Exception as exc:
            st.warning(f"Could not calculate rolling SIP returns for {name}: {exc}")
            continue
        rolling_by_fund[name] = fund_roll
    comparison = align_rolling_sip(rolling_by_fund)
    has_comparison = len(rolling_by_fund) > 1 and not comparison.empty
    if has_comparison:
        comparison_long = comparison.melt(id_vars=["startDate", "endDate"], var_name="Fund", value_name="xirr")
        line_fig = px.line(
            comparison_long,
            x="endDate",
            y="xirr",
            color="Fund",
            hover_data={"startDate": "|%Y-%m-%d"},
            labels={"startDate": "SIP Start Date", "endDate": "SIP End Date", "xirr": "XIRR (%)"},
            render_mode="webgl",
        )
    else:
        line_fig = px.line(
            df_roll, x="endDate", y="xirr", hover_data={"startDate": "|%Y-%m-%d"},
            labels={"startDate": "SIP Start Date", "endDate": "SIP End Date", "xirr": "XIRR (%)"},
        )
    with rolling_chart:
        plot_chart(line_fig, width="stretch")
    if comparison_names:
        if comparison.empty:
            st.warning("The selected funds have no common rolling SIP start dates for these settings.")
        elif has_comparison:
            st.caption(f"Comparison uses {len(comparison):,} start dates shared by all displayed funds.")
    with st.expander("Rolling SIP descriptive statistics"):
        if has_comparison:
            stats = comparison.drop(columns=["startDate", "endDate"]).describe().T
            stats.index.name = "Fund"
        else:
            stats = df_roll[["xirr"]].describe().T
        data_table(stats, width="stretch")


def render_swp(sel_code: str, df_navs: pd.DataFrame) -> None:
    section("Withdrawal settings", "Set the initial investment, monthly withdrawal and analysis dates. Amounts are in Indian rupees.")
    min_date = as_date(df_navs["date"].min())
    max_date = as_date(df_navs["date"].max())
    with st.container(border=True, key="mf-panel-5"):
        col1, col2 = st.columns(2)
        with col1:
            inv_amount = st.number_input("Amount Invested:", value=100000, min_value=1000, step=10000)
            start_date = st.date_input("Start Date:", min_date, min_value=min_date, max_value=max_date, key=f"swp_start_{sel_code}")
        with col2:
            red_amount = st.number_input("Monthly Withdrawn:", value=1000, min_value=100, step=100)
            end_date = st.date_input("End Date:", max_date, min_value=min_date, max_value=max_date, key=f"swp_end_{sel_code}")
    try:
        result = swp_analysis(sel_code, start_date, end_date, float(inv_amount), float(red_amount))
    except Exception as exc:
        show_error(exc)
        return
    if result.get("depleted_on"):
        st.warning(f"Corpus depleted on {result['depleted_on']}; later withdrawals are capped at available value.")
    df_series = records_to_df(result["series"])
    last = df_series.iloc[-1]
    xirr, withdrawals, remaining, value = st.columns(4)
    xirr.metric("XIRR", f"{result['xirr']:.2f}%" if result["xirr"] is not None else "N/A")
    withdrawals.metric("Total withdrawn", f"₹{last['cum_amount']:,.2f}")
    remaining.metric("Remaining corpus", f"₹{last['cur_value']:,.2f}")
    value.metric("Total value", f"₹{last['total']:,.2f}")
    df_long = pd.melt(df_series[["date", "inv_value", "cur_value", "cum_amount", "total"]], id_vars="date", var_name="component", value_name="amount")
    section("Corpus and withdrawals", "Track the remaining corpus alongside cumulative withdrawals.")
    plot_chart(px.line(df_long, x="date", y="amount", color="component"), width="stretch")


def render_stp(df_mfs: pd.DataFrame, sel_name: str, sel_code: str, df_navs: pd.DataFrame) -> None:
    section("Transfer settings", "Amounts are in Indian rupees. Transfers flow from the source fund to the selected target fund.")
    source_name = st.selectbox("Source Fund (transfer FROM):", [name for name in df_mfs.schemeName.unique() if name != sel_name], index=None, key=f"stp_source_{sel_code}")
    if source_name is None:
        return
    try:
        source_code = get_selected_code(df_mfs, source_name)
        source_navs = get_nav(source_code)
    except ValueError as exc:
        show_error(exc)
        return
    min_date = as_date(max(source_navs["date"].min(), df_navs["date"].min()))
    max_date = as_date(min(source_navs["date"].max(), df_navs["date"].max()))
    if min_date >= max_date:
        st.warning("The source and target funds do not have a shared NAV date range.")
        return
    with st.container(border=True, key="mf-panel-6"):
        source_column, target_column = st.columns(2)
        source_column.caption("FROM · SOURCE FUND")
        source_column.write(source_name)
        target_column.caption("TO · TARGET FUND")
        target_column.write(sel_name)
    with st.container(border=True, key="mf-panel-7"):
        col1, col2 = st.columns(2)
        with col1:
            inv_amount = st.number_input("Amount Invested in Source:", value=100000, min_value=1000, step=10000, key="stp_inv")
            start_date = st.date_input("Start Date:", min_date, min_value=min_date, max_value=max_date, key=f"stp_start_{source_code}_{sel_code}")
        with col2:
            transfer = st.number_input("Monthly Transfer Amount:", value=5000, min_value=100, step=500, key="stp_transfer")
            end_date = st.date_input("End Date:", max_date, min_value=min_date, max_value=max_date, key=f"stp_end_{source_code}_{sel_code}")
    try:
        result = stp_analysis(source_code, sel_code, start_date, end_date, float(inv_amount), float(transfer))
    except Exception as exc:
        show_error(exc)
        return
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("XIRR (%)", f"{result['xirr']:.2f}%" if result["xirr"] is not None else "N/A")
    m2.metric("Final Source Value", f"{result['source_final']:,.0f}")
    m3.metric("Final Target Value", f"{result['target_final']:,.0f}")
    m4.metric("Total Portfolio Value", f"{result['total_final']:,.0f}")

    df_series = records_to_df(result["series"])
    df_val_long = pd.melt(df_series[["date", "value_src", "value_tgt", "total_value"]], id_vars="date", var_name="component", value_name="value")
    section("Portfolio value over time")
    plot_chart(px.line(df_val_long, x="date", y="value", color="component"), width="stretch")
    df_units_long = pd.melt(df_series[["date", "src_units_norm", "tgt_units_norm"]], id_vars="date", var_name="component", value_name="proportion")
    section("Units tracker · normalised")
    plot_chart(px.line(df_units_long, x="date", y="proportion", color="component"), width="stretch")


with st.sidebar:
    brand()

df_mfs = get_scheme_codes()
if df_mfs.empty:
    st.error("No mutual fund catalogue data is available.")
    st.stop()

scheme_names = sorted(df_mfs.schemeName.dropna().unique().tolist())
sel_name = st.sidebar.selectbox("Select a Mutual Fund:", scheme_names, index=None, placeholder="Choose a fund")
st.sidebar.caption("One fund. Every perspective.")

if not sel_name:
    welcome()
    st.stop()

try:
    sel_code = get_selected_code(df_mfs, sel_name)
    df_navs = get_nav(sel_code)
except Exception as exc:
    show_error(exc)
    st.stop()

st.sidebar.divider()
page = st.sidebar.radio(
    "Analysis",
    ["Home / NAV History", "CAGR Charts", "Past vs Forward Returns", "Comparative Analysis", "SIP", "SWP", "STP"],
    format_func=lambda value: {"Home / NAV History": "NAV history", "CAGR Charts": "Rolling returns",
                               "Comparative Analysis": "Fund comparison"}.get(value, value),
)
st.sidebar.divider()
st.sidebar.caption("Historical data · Research workspace")
page_header(page, sel_name, df_navs["date"])

if page == "Home / NAV History":
    render_nav(df_navs)
elif page == "CAGR Charts":
    render_cagr(df_navs)
elif page == "Past vs Forward Returns":
    render_past_vs_forward(df_navs, sel_name)
elif page == "Comparative Analysis":
    render_comparison(df_mfs, sel_name)
elif page == "SIP":
    render_sip(sel_code, df_navs)
    st.divider()
    render_rolling_sip(df_navs, df_mfs, sel_name)
elif page == "SWP":
    render_swp(sel_code, df_navs)
elif page == "STP":
    render_stp(df_mfs, sel_name, sel_code, df_navs)

