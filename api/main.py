"""
FastAPI entry point for the Mutual Fund Analysis API.

Run with:
    uvicorn api.main:app --reload
"""

from __future__ import annotations

import math

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from api.core.cagr import cagr_distributions, get_all_cagrs, get_cagr_stats
from api.core.common import clean_float
from api.core.compare import cached_compare_analysis
from api.core.funds import get_scheme_codes
from api.core.nav import get_nav
from api.core.nav_returns import nav_return_tables
from api.core.past_forward import (
    AnalysisConfig,
    build_observations,
    generate_narrative,
    nearest_conditional_observations,
    return_zones,
    scatter_metric_matrices,
    summarize_observations,
)
from api.core.rolling import align_rolling_sip, rolling_sip_xirr as calculate_rolling_sip, rolling_sip_xirr_records
from api.core.sip import sip_analysis
from api.core.stp import stp_analysis
from api.core.swp import swp_analysis
from api.models.schemas import (
    CAGRPoint,
    CAGRStatPoint,
    CompareRequest,
    CompareResult,
    FundItem,
    NAVPoint,
    NAVRange,
    NAVReturnTables,
    PastForwardRequest,
    RollingXIRRPoint,
    SIPRequest,
    SIPResult,
    STPRequest,
    STPResult,
    SWPRequest,
    SWPResult,
)

app = FastAPI(
    title="Mutual Fund Analysis API",
    description="REST API for mutual fund NAV, CAGR, SIP, SWP and STP analysis.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve_scheme_code(scheme_code: str) -> str:
    """Validate scheme_code against the fund catalogue; raise 404 if absent."""
    df_mfs = get_scheme_codes()
    scheme_code = str(scheme_code).strip()
    if scheme_code not in df_mfs["schemeCode"].astype(str).values:
        raise HTTPException(
            status_code=404,
            detail=f"scheme_code not found: {scheme_code}",
        )
    return scheme_code


def _validate_scheme_codes(scheme_codes: list[str]) -> list[str]:
    """Validate a batch against one catalogue lookup instead of one per fund."""
    df_mfs = get_scheme_codes()
    known_codes = set(df_mfs["schemeCode"].astype(str))
    resolved_codes = [str(code).strip() for code in scheme_codes]
    missing_code = next((code for code in resolved_codes if code not in known_codes), None)
    if missing_code is not None:
        raise HTTPException(status_code=404, detail=f"scheme_code not found: {missing_code}")
    return resolved_codes


def _frame_records(frame: pd.DataFrame) -> list[dict]:
    """Convert analysis frames to JSON-safe records without changing the engine."""
    records: list[dict] = []
    for record in frame.to_dict(orient="records"):
        clean: dict[str, object] = {}
        for key, value in record.items():
            if value is None or (isinstance(value, float) and math.isnan(value)):
                clean[key] = None
            elif hasattr(value, "strftime"):
                clean[key] = value.strftime("%Y-%m-%d")
            elif hasattr(value, "item"):
                clean[key] = value.item()
            else:
                clean[key] = value
        records.append(clean)
    return records


@app.get("/api/funds", response_model=list[FundItem], tags=["Funds"])
def list_funds():
    """Return the complete fund catalogue with schemeCode, schemeName and schemeISIN."""
    df_mfs = get_scheme_codes()
    return df_mfs[["schemeCode", "schemeISIN", "schemeName"]].to_dict(orient="records")


@app.get("/api/nav/{scheme_code}", response_model=list[NAVPoint], tags=["NAV"])
def get_nav_history(scheme_code: str):
    """Return full NAV history for a fund (forward-filled over weekends/holidays)."""
    _resolve_scheme_code(scheme_code)
    try:
        df = get_nav(scheme_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {"date": row["date"].strftime("%Y-%m-%d"), "nav": clean_float(row["nav"])}
        for _, row in df.iterrows()
    ]


@app.get("/api/nav/{scheme_code}/range", response_model=NAVRange, tags=["NAV"])
def get_nav_range(scheme_code: str):
    code = _resolve_scheme_code(scheme_code)
    try:
        dates = get_nav(code)["date"]
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"first_date": dates.min().date().isoformat(), "last_date": dates.max().date().isoformat()}


@app.get("/api/nav/{scheme_code}/returns", response_model=NAVReturnTables, tags=["NAV"])
def get_nav_returns(scheme_code: str):
    code = _resolve_scheme_code(scheme_code)
    try:
        navs = get_nav(code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return nav_return_tables(navs)


@app.get("/api/cagr/{scheme_code}", response_model=list[CAGRPoint], tags=["CAGR"])
def get_cagr_history(scheme_code: str):
    """Return rolling CAGR time-series for holding periods of 1-10 years."""
    _resolve_scheme_code(scheme_code)
    try:
        df = get_all_cagrs(scheme_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "years": int(row["years"]),
            "cagr": clean_float(row["cagr"]),
        }
        for _, row in df.iterrows()
    ]


@app.get("/api/cagr/{scheme_code}/stats", response_model=list[CAGRStatPoint], tags=["CAGR"])
def get_cagr_statistics(scheme_code: str):
    """Return per-holding-period CAGR stats (min, P25, median, mean, P75, max)."""
    _resolve_scheme_code(scheme_code)
    try:
        return get_cagr_stats(scheme_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/cagr/{scheme_code}/distributions", tags=["CAGR"])
def get_cagr_distributions(scheme_code: str):
    code = _resolve_scheme_code(scheme_code)
    try:
        return _frame_records(cagr_distributions(get_all_cagrs(code)))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/past-forward", tags=["Past vs Forward Returns"])
def analyze_past_forward_returns(req: PastForwardRequest):
    """Expose the existing within-fund past-to-forward analysis to all UIs."""
    scheme_code = _resolve_scheme_code(req.scheme_code)
    if req.start_date is not None and req.end_date is not None and req.start_date >= req.end_date:
        raise HTTPException(status_code=422, detail="start_date must be before end_date")
    try:
        navs = get_nav(scheme_code)
        config = AnalysisConfig(
            backward_years=req.backward_years,
            forward_years=req.forward_years,
            frequency=req.frequency,
            non_overlapping=req.non_overlapping,
            hurdle_rate=req.hurdle_rate,
        )
        observations, current_trailing = build_observations(navs, config, req.start_date, req.end_date)
        if observations.empty:
            raise HTTPException(status_code=422, detail="No complete backward and forward return windows are available for these settings.")
        summary = summarize_observations(observations, config)
        baseline_target = current_trailing if current_trailing is not None else float(observations["trailing_cagr"].median())
        target = baseline_target if req.target_return is None else req.target_return
        matched, conditional = nearest_conditional_observations(observations, float(target), req.hurdle_rate)
        baseline_conditional = conditional
        if target != baseline_target:
            _, baseline_conditional = nearest_conditional_observations(observations, baseline_target, req.hurdle_rate)
        zoned, zone_summary = return_zones(observations, req.hurdle_rate)
        matrices = scatter_metric_matrices(navs, req.frequency, req.non_overlapping, req.start_date or navs["date"].min(), req.end_date or navs["date"].max())
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "observations": _frame_records(observations),
        "summary": summary,
        "current_trailing": current_trailing,
        "target_return": target,
        "conditional": conditional,
        "matched_observations": _frame_records(matched),
        "zones": _frame_records(zoned),
        "zone_summary": _frame_records(zone_summary),
        "narrative": generate_narrative(summary, baseline_conditional, config, current_trailing),
        "matrices": {name: matrix.to_dict(orient="split") for name, matrix in matrices.items()},
    }


@app.post("/api/sip", response_model=SIPResult, tags=["SIP"])
def run_sip(req: SIPRequest):
    """Run a Systematic Investment Plan (SIP) analysis with optional annual step-up."""
    _resolve_scheme_code(req.scheme_code)
    if req.start_date >= req.end_date:
        raise HTTPException(status_code=400, detail="start_date must be before end_date.")
    if req.monthly_amount <= 0:
        raise HTTPException(status_code=400, detail="monthly_amount must be positive.")
    try:
        return sip_analysis(
            scheme_code=req.scheme_code,
            start_date=req.start_date,
            end_date=req.end_date,
            monthly_amount=req.monthly_amount,
            step_up_pct=req.step_up_pct,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class _RollingXIRRRequest(BaseModel):
    scheme_code: str
    window_years: int = 7
    monthly_amount: float = 1000.0
    step_up_pct: float = 0.0
    frequency: str = "Monthly"


@app.post("/api/sip/rolling-xirr", response_model=list[RollingXIRRPoint], tags=["SIP"])
def rolling_sip_xirr(req: _RollingXIRRRequest):
    """Compute monthly SIP XIRR through each window's full-year redemption date."""
    _resolve_scheme_code(req.scheme_code)
    if req.window_years <= 0:
        raise HTTPException(status_code=400, detail="window_years must be positive.")
    if req.monthly_amount <= 0:
        raise HTTPException(status_code=400, detail="monthly_amount must be positive.")
    if req.step_up_pct < 0:
        raise HTTPException(status_code=400, detail="step_up_pct must be zero or positive.")
    try:
        return rolling_sip_xirr_records(
            get_nav(req.scheme_code),
            req.window_years,
            req.monthly_amount,
            req.step_up_pct,
            req.frequency,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class _RollingComparisonRequest(_RollingXIRRRequest):
    comparison_codes: list[str]


@app.post("/api/sip/rolling-comparison", tags=["SIP"])
def compare_rolling_sip(req: _RollingComparisonRequest):
    codes = _validate_scheme_codes([req.scheme_code, *req.comparison_codes])
    if len(codes) > 6 or len(set(codes)) != len(codes):
        raise HTTPException(status_code=422, detail="Choose up to five distinct comparison funds.")
    frames = {}
    unavailable = []
    try:
        for code in codes:
            try:
                nav = get_nav(code)
            except ValueError:
                if code == codes[0]:
                    raise
                unavailable.append(code)
                continue
            frames[code] = calculate_rolling_sip(
                nav, req.window_years, req.monthly_amount, req.step_up_pct, req.frequency
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    base = frames[codes[0]].dropna(subset=["xirr"])
    aligned = align_rolling_sip(frames)
    compared = len(frames) > 1 and not aligned.empty
    stats = aligned[list(frames)].describe().T if compared else base[["xirr"]].rename(columns={"xirr": codes[0]}).describe().T
    stats.index.name = "scheme_code"
    return {
        "base": _frame_records(base.rename(columns={"startDate": "start_date", "endDate": "end_date"})),
        "comparison": _frame_records(aligned.rename(columns={"startDate": "start_date", "endDate": "end_date"})) if compared else [],
        "comparison_codes": list(frames)[1:],
        "unavailable_codes": unavailable,
        "statistics": _frame_records(stats.reset_index()) if not base.empty else [],
    }


@app.post("/api/swp", response_model=SWPResult, tags=["SWP"])
def run_swp(req: SWPRequest):
    """Run a Systematic Withdrawal Plan (SWP) analysis."""
    _resolve_scheme_code(req.scheme_code)
    if req.start_date >= req.end_date:
        raise HTTPException(status_code=400, detail="start_date must be before end_date.")
    if req.initial_investment <= 0:
        raise HTTPException(status_code=400, detail="initial_investment must be positive.")
    if req.monthly_withdrawal <= 0:
        raise HTTPException(status_code=400, detail="monthly_withdrawal must be positive.")
    try:
        return swp_analysis(
            scheme_code=req.scheme_code,
            start_date=req.start_date,
            end_date=req.end_date,
            initial_investment=req.initial_investment,
            monthly_withdrawal=req.monthly_withdrawal,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/stp", response_model=STPResult, tags=["STP"])
def run_stp(req: STPRequest):
    """Run a Systematic Transfer Plan (STP) analysis."""
    _resolve_scheme_code(req.source_scheme_code)
    _resolve_scheme_code(req.target_scheme_code)
    if req.source_scheme_code == req.target_scheme_code:
        raise HTTPException(status_code=400, detail="Source and target funds must be different.")
    if req.start_date >= req.end_date:
        raise HTTPException(status_code=400, detail="start_date must be before end_date.")
    if req.initial_investment <= 0:
        raise HTTPException(status_code=400, detail="initial_investment must be positive.")
    if req.monthly_transfer <= 0:
        raise HTTPException(status_code=400, detail="monthly_transfer must be positive.")
    try:
        return stp_analysis(
            source_scheme_code=req.source_scheme_code,
            target_scheme_code=req.target_scheme_code,
            start_date=req.start_date,
            end_date=req.end_date,
            initial_investment=req.initial_investment,
            monthly_transfer=req.monthly_transfer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/compare", response_model=CompareResult, tags=["Compare"])
def compare_funds(req: CompareRequest):
    """
    Compare multiple funds on cumulative returns, drawdown and rolling CAGR.

    If combo_weights is provided, a weighted combination column is also included.
    """
    scheme_codes = _validate_scheme_codes(req.scheme_codes)
    try:
        return cached_compare_analysis(
            scheme_codes=scheme_codes,
            from_date=req.from_date,
            combo_weights=req.combo_weights,
            cagr_n=req.cagr_n,
            xirr_n=req.xirr_n,
            n_point_as_of=req.n_point_as_of,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

