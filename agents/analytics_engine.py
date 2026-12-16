import re
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from agents.nodes.forecast_scenarios import forecast_scenario_inputs
from backend.app.core.guardrails import redact_pii
from backend.app.services.dataset_dates import normalize_business_dates
def _clean_float_list(values) -> list[float]:
    arr = np.asarray(values, dtype=float)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    return [round(float(x), 2) for x in arr.tolist()]

def _safe_quote(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def _load_dataframe(parquet_path: str) -> pd.DataFrame:
    safe_path = parquet_path.replace("\\", "/")
    con = duckdb.connect(database=":memory:")
    try:
        return con.execute(f"SELECT * FROM read_parquet('{safe_path}')").df()
    finally:
        con.close()


def _detect_key_columns(df: pd.DataFrame) -> Dict[str, Optional[str]]:
    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    cat_cols = df.select_dtypes(include=["object", "category", "string"]).columns.tolist()

    # Detect date column
    date_col = None
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            date_col = col
            break
    if not date_col:
        for col in cat_cols:
            if any(k in col.lower() for k in ("date", "time", "month", "year", "order_date")):
                parsed = normalize_business_dates(df[col])
                if parsed.notna().mean() > 0.7:
                    date_col = col
                    break

    def pick_col(cols: List[str], keywords: Tuple[str, ...]) -> Optional[str]:
        for kw in keywords:
            for c in cols:
                if kw in c.lower():
                    return c
        return None

    revenue_col = pick_col(numeric_cols, ("revenue", "sales", "amount", "total_rev", "gmv", "price", "value")) or (
        numeric_cols[0] if numeric_cols else None
    )
    profit_col = pick_col(numeric_cols, ("profit", "margin", "net_income", "ebitda"))
    cost_col = pick_col(numeric_cols, ("cost", "expense", "cogs"))
    qty_col = pick_col(numeric_cols, ("units", "qty", "quantity", "volume", "count"))

    non_date_cats = [c for c in cat_cols if c != date_col]
    item_col = pick_col(
        non_date_cats,
        ("item", "product", "sku", "category", "sub_category", "brand", "service"),
    ) or (non_date_cats[0] if non_date_cats else None)
    region_col = pick_col(non_date_cats, ("region", "country", "state", "city", "market", "channel"))

    return {
        "date_col": date_col,
        "revenue_col": revenue_col,
        "profit_col": profit_col,
        "cost_col": cost_col,
        "qty_col": qty_col,
        "item_col": item_col,
        "region_col": region_col,
    }


def _fmt_number(val: float) -> str:
    if abs(val) >= 1_000_000_000:
        return f"{val / 1_000_000_000:.2f}B"
    if abs(val) >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if abs(val) >= 1_000:
        return f"{val / 1_000:.2f}K"
    return f"{val:,.2f}"


def compute_overview_kpis_and_top10(parquet_path: str, active_focus: Optional[str] = None) -> Dict[str, Any]:
    """Computes complete executive KPIs, dataset health, Top 10 sellers, Pareto & IQR anomalies."""
    df = _load_dataframe(parquet_path)
    cols = _detect_key_columns(df)

    # Apply active focus filter if it matches any categorical column
    if active_focus:
        for c in df.select_dtypes(include=["object", "category", "string"]).columns:
            mask = df[c].astype(str).str.lower() == active_focus.lower()
            if mask.any():
                df = df[mask]
                break

    total_rows = len(df)
    total_cols = len(df.columns)
    missing_pct = float(df.isna().mean().mean() * 100) if total_rows > 0 else 0.0
    duplicate_rows = int(df.duplicated().sum()) if total_rows > 0 else 0
    health_score = max(0, min(100, round(100 - missing_pct * 1.5 - (duplicate_rows / max(1, total_rows)) * 50, 1)))

    rev_col = cols["revenue_col"]
    prof_col = cols["profit_col"]
    qty_col = cols["qty_col"]
    item_col = cols["item_col"]
    date_col = cols["date_col"]

    kpis: List[Dict[str, Any]] = []
    total_rev = float(df[rev_col].sum()) if rev_col and total_rows else 0.0
    avg_rev = float(df[rev_col].mean()) if rev_col and total_rows else 0.0

    if rev_col:
        kpis.append({"label": f"Total {rev_col.replace('_', ' ')}", "value": _fmt_number(total_rev), "raw": round(total_rev, 2)})
        kpis.append({"label": f"Avg {rev_col.replace('_', ' ')}", "value": _fmt_number(avg_rev), "raw": round(avg_rev, 2)})

    if prof_col and prof_col != rev_col:
        total_prof = float(df[prof_col].sum())
        margin_pct = (total_prof / total_rev * 100) if total_rev else 0.0
        kpis.append({
            "label": f"Total {prof_col.replace('_', ' ')}",
            "value": _fmt_number(total_prof),
            "subtext": f"{margin_pct:.1f}% margin",
            "raw": round(total_prof, 2),
        })

    if qty_col and qty_col not in (rev_col, prof_col):
        total_qty = float(df[qty_col].sum())
        kpis.append({"label": f"Total {qty_col.replace('_', ' ')}", "value": _fmt_number(total_qty), "raw": round(total_qty, 2)})

    kpis.append({"label": "Total Records", "value": f"{total_rows:,}", "subtext": f"{total_cols} columns", "raw": total_rows})
    kpis.append({"label": "Data Health Score", "value": f"{health_score}/100", "subtext": f"{missing_pct:.1f}% nulls", "raw": health_score})

    # Date range coverage
    date_range = None
    if date_col:
        parsed_dates = normalize_business_dates(df[date_col]).dropna()
        if not parsed_dates.empty:
            date_range = f"{parsed_dates.min().strftime('%Y-%m-%d')} to {parsed_dates.max().strftime('%Y-%m-%d')}"

    # Top 10 Selling / Performers
    top_performers: List[Dict[str, Any]] = []
    pareto_top3_share = 0.0
    if item_col and rev_col and total_rows > 0:
        grouped = (
            df.groupby(item_col, dropna=True)[rev_col]
            .agg(["sum", "count", "mean"])
            .sort_values("sum", ascending=False)
            .head(10)
            .reset_index()
        )
        for idx, row in grouped.iterrows():
            share = (float(row["sum"]) / total_rev * 100) if total_rev else 0.0
            top_performers.append({
                "rank": idx + 1,
                "name": str(row[item_col]),
                "total": round(float(row["sum"]), 2),
                "share_pct": round(share, 2),
                "records": int(row["count"]),
            })
        if top_performers:
            pareto_top3_share = round(sum(x["share_pct"] for x in top_performers[:3]), 1)
            kpis.insert(
                min(3, len(kpis)),
                {
                    "label": "Top Performer",
                    "value": top_performers[0]["name"],
                    "subtext": f"{top_performers[0]['share_pct']:.1f}% share",
                },
            )

    # IQR Anomaly Detection on primary metric
    anomaly_count = 0
    if rev_col and total_rows >= 10:
        s = df[rev_col].dropna()
        q1, q3 = s.quantile(0.25), s.quantile(0.75)
        iqr = q3 - q1
        if iqr > 0:
            anomaly_count = int(((s < q1 - 1.5 * iqr) | (s > q3 + 1.5 * iqr)).sum())

    return {
        "detected_columns": cols,
        "date_range": date_range,
        "health_score": health_score,
        "missing_pct": round(missing_pct, 2),
        "duplicate_rows": duplicate_rows,
        "anomaly_count": anomaly_count,
        "pareto_top3_share_pct": pareto_top3_share,
        "kpis": kpis[:6],
        "top_performers": top_performers,
    }


_FORECAST_PERIODS = {
    "day": ("D", 7), "week": ("W-SUN", 52), "month": ("M", 12),
    "quarter": ("Q-DEC", 4), "year": ("Y-DEC", 0),
}
_COUNT_WORDS = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
)}
_TENS_WORDS = {word: 10 * number for number, word in enumerate("zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()) if number >= 2}
_COUNT_PATTERN = r"(?:\d+|(?:" + "|".join(_TENS_WORDS) + r")(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|" + "|".join(_COUNT_WORDS) + r")"
_PERIOD_PATTERN = r"(day|week|month|quarter|year)s?\b"


def _forecast_count(value: str | None) -> int:
    if value is None:
        return 1
    if value.isdigit():
        return int(value)
    parts = value.replace("-", " ").split()
    return _TENS_WORDS.get(parts[0], _COUNT_WORDS.get(parts[0], 0)) + (_COUNT_WORDS[parts[1]] if len(parts) > 1 else 0)


def _forecast_horizon(question: str) -> tuple[int, str]:
    match = re.search(rf"\b(?:next|upcoming|coming|for|over|across)\s+(?:the\s+)?(?:({_COUNT_PATTERN})\s+)?{_PERIOD_PATTERN}", question, re.I)
    if not match:
        match = re.search(rf"\b(?:forecast|predict|project)\s+({_COUNT_PATTERN})\s+{_PERIOD_PATTERN}", question, re.I)
    if not match:
        match = re.search(rf"\b({_COUNT_PATTERN})\s+{_PERIOD_PATTERN}\s+ahead\b", question, re.I)
    if match:
        count, unit = match.groups()
        return _forecast_count(count.lower() if count else None), unit.lower()
    for unit in ("day", "week", "month", "quarter", "year"):
        adverb = {"day": "daily", "week": "weekly", "month": "monthly", "quarter": "quarterly", "year": "yearly"}[unit]
        if re.search(rf"\b{adverb}\b", question, re.I):
            return 6, unit
    return 6, "month"


def _forecast_features(indices: np.ndarray, season: int) -> np.ndarray:
    if not season:
        return indices.reshape(-1, 1)
    phase = 2 * np.pi * indices / season
    return np.column_stack((indices, np.sin(phase), np.cos(phase)))


def _candidate_forecast(name: str, history: np.ndarray, steps: int, season: int) -> np.ndarray:
    if name == "Last observed value":
        return np.repeat(history[-1], steps)
    if name == "Seasonal baseline":
        return np.resize(history[-season:], steps)
    model = Ridge(alpha=1.0) if name == "Ridge trend and seasonality" else HistGradientBoostingRegressor(
        max_depth=4, max_iter=50, random_state=42,
    )
    model.fit(_forecast_features(np.arange(len(history)), season), history)
    return model.predict(_forecast_features(np.arange(len(history), len(history) + steps), season))


def run_ml_forecast(
    parquet_path: str,
    question: str,
    active_focus: Optional[str] = None,
    *,
    focus_column: Optional[str] = None,
) -> Dict[str, Any]:
    """Use rolling, horizon-aware backtests to compare time-series models with simple baselines."""
    return _forecast_frame(_load_dataframe(parquet_path), question, active_focus, focus_column)


def _forecast_frame(df: pd.DataFrame, question: str, active_focus: str | None, focus_column: str | None,
                    group_filter: tuple[str, str] | None = None) -> dict:
    horizon, unit = _forecast_horizon(question)
    if not 1 <= horizon <= 60:
        return {"success": False, "warning": "A forecast can cover between 1 and 60 periods per request."}
    frequency, season = _FORECAST_PERIODS[unit]
    columns = _detect_key_columns(df)
    date_col = columns["date_col"]
    numeric_columns = df.select_dtypes(include=[np.number]).columns.tolist()
    question_tokens = " " + re.sub(r"[^a-z0-9]+", " ", question.casefold()).strip() + " "
    named = [col for col in numeric_columns if f" {re.sub(r'[^a-z0-9]+', ' ', col.casefold()).strip()} " in question_tokens]
    sales_column = next((col for col in numeric_columns if any(key in col.casefold() for key in ("sale", "revenue", "gmv"))), None)
    if re.search(r"\b(?:margin|rate|ratio|percentage|average|median|unit price|price per)\b", question_tokens):
        return {"success": False, "warning": "Forecast the underlying amounts and counts first. Rates, averages, and unit prices cannot be added across transactions."}
    if any(term in question_tokens for term in (" profit ", " profits ")):
        target = next((col for col in numeric_columns if "profit" in col.casefold() and "margin" not in col.casefold()), None)
    elif any(term in question_tokens for term in (" units ", " quantity ", " qty ")):
        target = columns["qty_col"]
    elif named:
        target = max(named, key=len)
    elif any(term in question_tokens for term in (" revenue ", " sales ")):
        target = sales_column
    else:
        target = sales_column or (numeric_columns[0] if len(numeric_columns) == 1 else None)

    if not date_col or not target:
        return {"success": False, "warning": "Forecasting requires a valid date column and a numeric field for the requested metric."}

    dates = normalize_business_dates(df[date_col])
    first_date, last_date = dates.min(), dates.max()
    if pd.isna(first_date) or pd.isna(last_date):
        return {"success": False, "warning": "No valid dates were available for this forecast."}
    first_period = first_date.to_period(frequency)
    observed_period = last_date.to_period(frequency)
    last_period = observed_period
    if first_date.date() > first_period.start_time.date():
        first_period += 1
    if last_date.date() < last_period.end_time.date():
        last_period -= 1
    skipped_periods = observed_period.ordinal - last_period.ordinal

    if active_focus:
        filter_columns = [focus_column] if focus_column in df.columns else df.select_dtypes(include=["object", "category", "string"]).columns
        for col in filter_columns:
            mask = df[col].astype(str).str.lower() == active_focus.lower()
            if mask.any():
                df, dates = df[mask], dates[mask]
                break
        else:
            return {"success": False, "warning": "The selected focus could not be matched to records for this forecast."}

    if group_filter:
        filter_column, value = group_filter
        mask = df[filter_column].astype(str).str.strip().str.casefold() == value.strip().casefold()
        df, dates = df[mask], dates[mask]

    periods = dates.dt.to_period(frequency)
    missing_metric_records = int((periods.between(first_period, last_period) & df[target].isna()).sum())
    series = df[target].groupby(periods).sum(min_count=1)
    series = series.reindex(pd.period_range(first_period, last_period, freq=frequency))
    if len(series) < 6:
        return {"success": False, "warning": f"Only {len(series)} complete {unit} periods are available. A forecast needs at least 6."}
    if series.isna().any() or not np.isfinite(series.to_numpy(dtype=float)).all():
        return {"success": False, "warning": f"Some complete {unit} periods have missing or invalid totals. Supply the missing periods or verified zero values before forecasting."}

    actual = series.to_numpy(dtype=float)
    first_cutoff = max(4, len(actual) // 2)
    last_cutoff = len(actual) - skipped_periods - 1
    cutoffs = np.unique(np.linspace(first_cutoff, last_cutoff, num=min(5, last_cutoff - first_cutoff + 1), dtype=int))
    tested_horizons = [min(horizon, len(actual) - cutoff - skipped_periods) for cutoff in cutoffs]
    candidates = ["Last observed value", "Ridge trend and seasonality" if season else "Ridge trend"]
    if season and first_cutoff >= season:
        candidates.insert(1, "Seasonal baseline")
    if first_cutoff >= 40:
        candidates.append("Histogram gradient boosting")

    observed = np.concatenate([
        actual[cutoff + skipped_periods:cutoff + skipped_periods + steps]
        for cutoff, steps in zip(cutoffs, tested_horizons)
    ])
    errors = {}
    for name in candidates:
        predictions = np.concatenate([
            _candidate_forecast(name, actual[:cutoff], steps + skipped_periods, season)[skipped_periods:]
            for cutoff, steps in zip(cutoffs, tested_horizons)
        ])
        errors[name] = observed - predictions
    scores = {name: float(np.mean(np.abs(residuals))) for name, residuals in errors.items()}
    winner = min(scores, key=scores.get)
    residuals = errors[winner]
    nonzero = np.abs(observed) > 1e-6
    mape = float(np.mean(np.abs(residuals[nonzero] / observed[nonzero])) * 100) if nonzero.any() else None
    denominator = float(np.abs(observed).sum())
    wape = float(np.abs(residuals).sum() * 100 / denominator) if denominator else None

    forecast = _candidate_forecast(winner, actual, horizon + skipped_periods, season)[skipped_periods:]
    if np.all(actual >= 0):
        forecast = np.maximum(forecast, 0)
    error_band = float(np.quantile(np.abs(residuals), 0.95))
    recent_avg = float(actual[-min(6, len(actual)):].mean())
    growth = (float(forecast.mean()) - recent_avg) * 100 / abs(recent_avg) if recent_avg else None

    def label(period: pd.Period) -> str:
        return period.end_time.date().isoformat() if unit == "week" else str(period)

    return {
        "success": True, "target_metric": target, "model_name": winner,
        "horizon_periods": horizon, "period_unit": unit,
        **({"horizon_months": horizon} if unit == "month" else {}),
        "train_periods": len(series), "last_observed_period": label(observed_period),
        "last_training_period": label(last_period),
        "historical_projection": observed_period + horizon < pd.Timestamp.today().to_period(frequency),
        "missing_metric_records": missing_metric_records,
        "backtest_windows": len(cutoffs), "backtest_horizon_periods": max(tested_horizons),
        "baseline_mae": round(scores["Last observed value"], 2),
        "backtest_error_count": len(residuals),
        "mape_pct": round(mape, 2) if mape is not None else None,
        "wape_pct": round(wape, 2) if wape is not None else None,
        "mae": round(scores[winner], 2), "rmse": round(float(np.sqrt(np.mean(residuals ** 2))), 2),
        "low_confidence": bool(missing_metric_records) or (wape is not None and wape > 30) or max(tested_horizons) < horizon,
        "interval_note": "The range is based on backtest errors and is indicative rather than a calibrated guarantee.",
        "projected_growth_pct": round(growth, 2) if growth is not None else None,
        "projected_total": round(float(forecast.sum()), 2),
        "comparison_total": round(float(actual[-horizon:].sum()), 2) if len(actual) >= horizon else None,
        "projected_change": round(float(forecast.sum() - actual[-horizon:].sum()), 2) if len(actual) >= horizon else None,
        "scenario_inputs": forecast_scenario_inputs(df.loc[periods.between(first_period, last_period)], target),
        "historical": [{"period": label(period), "actual": round(float(value), 2)} for period, value in series.tail(24).items()],
        "forecast": [
            {
                "period": label(observed_period + offset), "forecast": round(float(value), 2),
                "lower_95": round(max(0.0, float(value) - error_band) if np.all(actual >= 0) else float(value) - error_band, 2),
                "upper_95": round(float(value) + error_band, 2),
            }
            for offset, value in enumerate(forecast, start=1)
        ],
    }


def run_grouped_sales_forecast(parquet_path: str, question: str, group_column: str, group_values: list[str],
                               focus: str | None, focus_column: str | None) -> dict:
    df = _load_dataframe(parquet_path)
    if group_column not in df.columns:
        return {"success": False, "warning": "The requested grouping field is unavailable in this dataset."}
    if len(group_values) < 2:
        return {"success": False, "warning": "A grouped forecast requires at least two distinct groups."}
    rank_by_growth = bool(re.search(r"\b(?:growth|grow\w*|increase|gains?)\b", question, re.I))
    forecasts, unavailable = [], []
    for value in group_values:
        result = _forecast_frame(df, question, focus, focus_column, (group_column, value))
        if result["success"] and (not rank_by_growth or result["projected_change"] is not None):
            forecasts.append({"group": redact_pii(value)[0], **result})
        else:
            unavailable.append({"group": redact_pii(value)[0], "reason": result.get("warning") or "Too few past periods for a same-length growth comparison."})
    if not forecasts:
        return {"success": False, "warning": f"None of the selected groups had a usable forecast. {unavailable[0]['reason']}"}
    rank_metric = "projected_change" if rank_by_growth else "projected_total"
    forecasts.sort(key=lambda result: (-result[rank_metric], result["group"]))
    best = forecasts[0]
    return {
        "success": True, "group_column": group_column, "group_forecasts": forecasts, "unavailable_groups": unavailable, "rank_metric": rank_metric,
        "model_name": "Selected separately for each group", "target_metric": best["target_metric"],
        "horizon_periods": best["horizon_periods"], "period_unit": best["period_unit"], "last_observed_period": best["last_observed_period"],
        "historical_projection": best["historical_projection"],
        "backtest_windows": best["backtest_windows"], "low_confidence": bool(unavailable) or any(item["low_confidence"] for item in forecasts),
        "forecast": [{"group": forecast["group"], "projected_total": forecast["projected_total"],
                      **({"comparison_total": forecast["comparison_total"], "projected_change": forecast["projected_change"]} if rank_by_growth else {}),
                      "backtest_mae": forecast["mae"],
                      "baseline_mae": forecast["baseline_mae"]} for forecast in forecasts],
    }


def _pretty_label(name: str) -> str:
    return str(name).replace("_", " ").strip().title()


def build_rich_analytics_charts(
    parquet_path: str,
    intent_mode: str,
    rows: List[Dict[str, Any]],
    overview: Dict[str, Any],
    ml_forecast: Optional[Dict[str, Any]] = None,
    active_focus: Optional[str] = None,
    question: str = "",
) -> List[Dict[str, Any]]:
    """
    Generates 3-4 clean, real-time executive Plotly charts for every analytical question:
      - Time-series queries: Area+Line with Moving Avg, Period Growth Delta, Cumulative Trend, Segment Breakdown
      - Categorical queries: Ranked Bar (with labels), Pareto 80/20, Donut Share, Distribution + Mean
      - Forecast queries: rolling backtest and forecast with an indicative range
    """
    charts: List[Dict[str, Any]] = []

    # --- 1. ML FORECAST MODE ---
    if intent_mode == "forecast_ml" and ml_forecast and ml_forecast.get("success"):
        fc = ml_forecast
        if fc.get("group_forecasts"):
            return [{
                "title": f"Projected {fc['target_metric']} by {fc['group_column'].replace('_', ' ')}", "span": "full",
                "data": [{"type": "scatter", "mode": "lines+markers", "name": item["group"],
                          "x": [point["period"] for point in item["forecast"]],
                          "y": [point["forecast"] for point in item["forecast"]]} for item in fc["group_forecasts"]],
                "layout": {"xaxis": {"title": "Forecast period"}, "yaxis": {"title": "Projected amount"}},
            }]
        metric_lbl = _pretty_label(fc["target_metric"])
        hist_x = [r["period"] for r in fc["historical"]]
        hist_y = [r["actual"] for r in fc["historical"]]
        fc_x = [r["period"] for r in fc["forecast"]]
        fc_y = [r["forecast"] for r in fc["forecast"]]
        upper = [r["upper_95"] for r in fc["forecast"]]
        lower = [r["lower_95"] for r in fc["forecast"]]

        horizon = fc.get("horizon_periods", fc.get("horizon_months"))
        unit = fc.get("period_unit", "month")
        horizon_label = f"{horizon} {unit}{'s' if horizon != 1 else ''}"
        # Chart 1 (Hero): Forecast and range based on backtest errors.
        charts.append({
            "title": f"{metric_lbl} Forecast ({horizon_label})",
            "subtitle": f"{fc['model_name']} · Backtest MAE: {_fmt_number(fc['mae'])}",
            "span": "full",
            "data": [
                {
                    "type": "scatter",
                    "mode": "lines+markers",
                    "name": "Historical Actual",
                    "x": hist_x,
                    "y": hist_y,
                    "line": {"color": "#176B63", "width": 2.5},
                    "marker": {"size": 5},
                },
                {
                    "type": "scatter",
                    "mode": "lines+markers",
                    "name": "ML Forecast",
                    "x": fc_x,
                    "y": fc_y,
                    "line": {"color": "#0F766E", "width": 2.5, "dash": "dash"},
                    "marker": {"size": 6, "symbol": "diamond"},
                },
                {
                    "type": "scatter",
                    "mode": "lines",
                    "name": "Upper range",
                    "x": fc_x,
                    "y": upper,
                    "line": {"width": 0},
                    "showlegend": False,
                },
                {
                    "type": "scatter",
                    "mode": "lines",
                    "name": "Indicative forecast range",
                    "x": fc_x,
                    "y": lower,
                    "fill": "tonexty",
                    "fillcolor": "rgba(23, 107, 99, 0.16)",
                    "line": {"width": 0},
                },
            ],
            "layout": {
                "hovermode": "x unified",
                "xaxis": {"title": "Period", "showgrid": False},
                "yaxis": {"title": metric_lbl, "gridcolor": "#F1F0EE"},
                "legend": {"orientation": "h", "y": -0.22},
            },
        })

        # Chart 2: Period-by-period projected values.
        charts.append({
            "title": f"Projected {metric_lbl} by {unit.title()}",
            "subtitle": "Point forecast per upcoming period",
            "data": [
                {
                    "type": "bar",
                    "x": fc_x,
                    "y": fc_y,
                    "marker": {"color": "#2A9D8F", "cornerradius": 6},
                    "text": [_fmt_number(v) for v in fc_y],
                    "textposition": "outside",
                    "hovertemplate": "%{x}<br>Forecast: %{y:,.2f}<extra></extra>",
                }
            ],
            "layout": {
                "bargap": 0.3,
                "xaxis": {"title": unit.title(), "showgrid": False},
                "yaxis": {"title": metric_lbl, "gridcolor": "#F1F0EE"},
            },
        })

        # Chart 3: Top Performers Context
        tp = overview.get("top_performers") or []
        if tp:
            charts.append({
                "title": "Top Contributing Segments (Current Scope)",
                "subtitle": "Click any bar to drill down",
                "data": [
                    {
                        "type": "bar",
                        "orientation": "h",
                        "x": [r["total"] for r in tp[:8]][::-1],
                        "y": [r["name"] for r in tp[:8]][::-1],
                        "marker": {"color": "#176B63", "cornerradius": 5},
                        "text": [_fmt_number(r["total"]) for r in tp[:8]][::-1],
                        "textposition": "outside",
                    }
                ],
                "layout": {
                    "bargap": 0.25,
                    "margin": {"l": 130, "r": 50},
                    "xaxis": {"title": "Total", "gridcolor": "#F1F0EE"},
                },
            })
        return charts

    # --- 2. OVERVIEW & KPI MODE ---
    if intent_mode == "overview_kpi" and overview.get("top_performers"):
        tp = overview["top_performers"]
        labels = [r["name"] for r in tp]
        vals = [r["total"] for r in tp]
        total_sum = sum(vals) or 1.0
        cum_pct = np.cumsum(vals) / total_sum * 100.0

        # Chart 1 (Hero): Ranked Top 10 Horizontal Bar
        charts.append({
            "title": "Top 10 Selling / Performers",
            "subtitle": "Ranked by total contribution · Click any bar to filter",
            "span": "full",
            "data": [
                {
                    "type": "bar",
                    "orientation": "h",
                    "x": vals[::-1],
                    "y": labels[::-1],
                    "marker": {"color": "#176B63", "cornerradius": 6},
                    "text": [_fmt_number(v) for v in vals][::-1],
                    "textposition": "outside",
                    "hovertemplate": "%{y}<br>Total: %{x:,.2f}<extra></extra>",
                }
            ],
            "layout": {
                "bargap": 0.28,
                "margin": {"l": 140, "r": 60},
                "xaxis": {"title": "Total Value", "gridcolor": "#F1F0EE"},
                "yaxis": {"showgrid": False},
            },
        })

        # Chart 2: Pareto 80/20 Concentration Curve
        charts.append({
            "title": "Pareto (80/20) Concentration Analysis",
            "subtitle": "Individual contribution vs cumulative share %",
            "data": [
                {
                    "type": "bar",
                    "name": "Total",
                    "x": labels,
                    "y": vals,
                    "marker": {"color": "#2A9D8F", "cornerradius": 5},
                },
                {
                    "type": "scatter",
                    "mode": "lines+markers",
                    "name": "Cumulative %",
                    "x": labels,
                    "y": [round(float(p), 1) for p in cum_pct],
                    "yaxis": "y2",
                    "line": {"color": "#E76F51", "width": 2.5},
                    "marker": {"size": 6},
                },
            ],
            "layout": {
                "bargap": 0.3,
                "hovermode": "x unified",
                "xaxis": {"tickangle": -25, "showgrid": False},
                "yaxis": {"title": "Total", "gridcolor": "#F1F0EE"},
                "yaxis2": {"title": "Cumulative %", "overlaying": "y", "side": "right", "range": [0, 105], "showgrid": False},
                "legend": {"orientation": "h", "y": -0.3},
            },
        })

        # Chart 3: Share Breakdown Donut
        charts.append({
            "title": "Revenue Share Breakdown (Top 10)",
            "subtitle": "Click a slice to focus on that segment",
            "data": [
                {
                    "type": "pie",
                    "labels": labels,
                    "values": vals,
                    "hole": 0.52,
                    "textinfo": "percent",
                    "hovertemplate": "%{label}<br>Value: %{value:,.2f} (%{percent})<extra></extra>",
                }
            ],
            "layout": {"legend": {"orientation": "v", "font": {"size": 10}}},
        })

    # --- 3. DYNAMIC ANALYTICAL DRILL-DOWN MODE ---
    elif rows:
        cols = list(rows[0].keys())
        num_cols = [
            c for c in cols
            if any(r.get(c) is not None for r in rows[:50])
            and all(isinstance(r.get(c), (int, float)) for r in rows[:50] if r.get(c) is not None)
        ]
        cat_cols = [c for c in cols if c not in num_cols]

        if cat_cols and num_cols:
            x_col, y_col = cat_cols[0], num_cols[0]
            x_lbl, y_lbl = _pretty_label(x_col), _pretty_label(y_col)
            x_vals = [str(r[x_col]) for r in rows[:150]]
            y_vals = [float(r[y_col] or 0) for r in rows[:150]]
            is_time = any(k in x_col.lower() for k in ("date", "month", "year", "quarter", "period", "week", "day"))

            if is_time:
                # Chart 1 (Hero): Area + Line Trend with Moving Average
                window = min(7, max(2, len(y_vals) // 4))
                ma = pd.Series(y_vals).rolling(window=window, min_periods=1).mean().round(2).tolist()
                charts.append({
                    "title": f"{y_lbl} Trend Over {x_lbl}",
                    "subtitle": f"Actual values with {window}-period moving average ({len(x_vals)} periods)",
                    "span": "full",
                    "data": [
                        {
                            "type": "scatter",
                            "mode": "lines+markers",
                            "name": y_lbl,
                            "x": x_vals,
                            "y": y_vals,
                            "fill": "tozeroy",
                            "fillcolor": "rgba(23, 107, 99, 0.10)",
                            "line": {"color": "#176B63", "width": 2.2},
                            "marker": {"size": 4 if len(x_vals) > 30 else 6},
                            "hovertemplate": "%{x}<br>" + y_lbl + ": %{y:,.2f}<extra></extra>",
                        },
                        {
                            "type": "scatter",
                            "mode": "lines",
                            "name": f"{window}-Period Moving Avg",
                            "x": x_vals,
                            "y": ma,
                            "line": {"color": "#E76F51", "width": 2, "dash": "dot"},
                        },
                    ],
                    "layout": {
                        "hovermode": "x unified",
                        "xaxis": {"title": x_lbl, "showgrid": False},
                        "yaxis": {"title": y_lbl, "gridcolor": "#F1F0EE"},
                        "legend": {"orientation": "h", "y": -0.22},
                    },
                })

                # Chart 2: Period-over-Period Change (Delta Bar Chart)
                if len(y_vals) >= 3:
                    deltas = [0.0] + [round(y_vals[i] - y_vals[i - 1], 2) for i in range(1, len(y_vals))]
                    colors = ["#176B63" if d >= 0 else "#E76F51" for d in deltas]
                    charts.append({
                        "title": f"Period-over-Period Change in {y_lbl}",
                        "subtitle": "Green = increase vs prior period · Coral = decrease",
                        "data": [
                            {
                                "type": "bar",
                                "x": x_vals,
                                "y": deltas,
                                "marker": {"color": colors, "cornerradius": 4},
                                "hovertemplate": "%{x}<br>Change: %{y:+,.2f}<extra></extra>",
                            }
                        ],
                        "layout": {
                            "bargap": 0.25,
                            "xaxis": {"title": x_lbl, "showgrid": False},
                            "yaxis": {"title": f"Delta ({y_lbl})", "gridcolor": "#F1F0EE", "zeroline": True, "zerolinecolor": "#A8A29E"},
                        },
                    })

                # Chart 3: Cumulative Progression
                cum_vals = np.cumsum(y_vals).round(2).tolist()
                charts.append({
                    "title": f"Cumulative {y_lbl}",
                    "subtitle": f"Running total reaching {_fmt_number(cum_vals[-1])}",
                    "data": [
                        {
                            "type": "scatter",
                            "mode": "lines",
                            "x": x_vals,
                            "y": cum_vals,
                            "fill": "tozeroy",
                            "fillcolor": "rgba(42, 157, 143, 0.16)",
                            "line": {"color": "#2A9D8F", "width": 2.5},
                            "hovertemplate": "%{x}<br>Cumulative: %{y:,.2f}<extra></extra>",
                        }
                    ],
                    "layout": {
                        "xaxis": {"title": x_lbl, "showgrid": False},
                        "yaxis": {"title": f"Cumulative {y_lbl}", "gridcolor": "#F1F0EE"},
                    },
                })
            else:
                # Categorical Analytical Query
                # Chart 1 (Hero): Clean Ranked Bar Chart with Value Labels
                use_horizontal = len(x_vals) > 6
                charts.append({
                    "title": f"{y_lbl} by {x_lbl}",
                    "subtitle": "Click any bar to drill down into that segment",
                    "span": "full",
                    "data": [
                        {
                            "type": "bar",
                            "orientation": "h" if use_horizontal else "v",
                            "x": y_vals[:15][::-1] if use_horizontal else x_vals[:15],
                            "y": x_vals[:15][::-1] if use_horizontal else y_vals[:15],
                            "marker": {"color": "#176B63", "cornerradius": 6},
                            "text": [_fmt_number(v) for v in (y_vals[:15][::-1] if use_horizontal else y_vals[:15])],
                            "textposition": "outside",
                            "hovertemplate": ("%{y}<br>" + y_lbl + ": %{x:,.2f}<extra></extra>")
                            if use_horizontal
                            else ("%{x}<br>" + y_lbl + ": %{y:,.2f}<extra></extra>"),
                        }
                    ],
                    "layout": {
                        "bargap": 0.28,
                        "margin": {"l": 135 if use_horizontal else 55, "r": 50},
                        "xaxis": {"title": y_lbl if use_horizontal else x_lbl, "gridcolor": "#F1F0EE" if use_horizontal else None},
                        "yaxis": {"title": "" if use_horizontal else y_lbl, "gridcolor": None if use_horizontal else "#F1F0EE"},
                    },
                })

                # Chart 2: Share Donut Chart (if non-negative)
                if len(x_vals) >= 2 and all(v >= 0 for v in y_vals[:10]):
                    charts.append({
                        "title": f"{y_lbl} Share by {x_lbl}",
                        "subtitle": "Proportional breakdown of top segments",
                        "data": [
                            {
                                "type": "pie",
                                "labels": x_vals[:10],
                                "values": y_vals[:10],
                                "hole": 0.5,
                                "textinfo": "percent",
                                "hovertemplate": "%{label}<br>" + y_lbl + ": %{value:,.2f} (%{percent})<extra></extra>",
                            }
                        ],
                        "layout": {"legend": {"font": {"size": 10}}},
                    })

                # Chart 3: Secondary Metric Comparison OR Pareto 80/20
                if len(num_cols) >= 2:
                    y2_col = num_cols[1]
                    y2_lbl = _pretty_label(y2_col)
                    y2_vals = [float(r[y2_col] or 0) for r in rows[:15]]
                    charts.append({
                        "title": f"{y_lbl} vs {y2_lbl}",
                        "subtitle": f"Multi-metric comparison across {x_lbl}",
                        "data": [
                            {"type": "bar", "name": y_lbl, "x": x_vals[:12], "y": y_vals[:12], "marker": {"color": "#176B63", "cornerradius": 4}},
                            {"type": "bar", "name": y2_lbl, "x": x_vals[:12], "y": y2_vals[:12], "marker": {"color": "#457B9D", "cornerradius": 4}},
                        ],
                        "layout": {
                            "barmode": "group",
                            "bargap": 0.25,
                            "xaxis": {"tickangle": -20, "showgrid": False},
                            "yaxis": {"gridcolor": "#F1F0EE"},
                            "legend": {"orientation": "h", "y": -0.28},
                        },
                    })
                elif len(y_vals) >= 3 and sum(y_vals) > 0:
                    cum_pct = np.cumsum(y_vals[:12]) / sum(y_vals[:12]) * 100.0
                    charts.append({
                        "title": f"Cumulative Concentration ({y_lbl})",
                        "subtitle": "Pareto 80/20 share curve",
                        "data": [
                            {"type": "bar", "name": y_lbl, "x": x_vals[:12], "y": y_vals[:12], "marker": {"color": "#2A9D8F", "cornerradius": 5}},
                            {
                                "type": "scatter",
                                "mode": "lines+markers",
                                "name": "Cumulative %",
                                "x": x_vals[:12],
                                "y": [round(float(p), 1) for p in cum_pct],
                                "yaxis": "y2",
                                "line": {"color": "#E76F51", "width": 2.2},
                            },
                        ],
                        "layout": {
                            "bargap": 0.3,
                            "xaxis": {"tickangle": -20, "showgrid": False},
                            "yaxis": {"title": y_lbl, "gridcolor": "#F1F0EE"},
                            "yaxis2": {"title": "Cumulative %", "overlaying": "y", "side": "right", "range": [0, 105], "showgrid": False},
                            "legend": {"orientation": "h", "y": -0.28},
                        },
                    })

            # Chart 4: Properly Styled Distribution + Mean Line (or Boxplot)
            if len(y_vals) >= 5:
                mean_val = float(np.mean(y_vals))
                median_val = float(np.median(y_vals))
                charts.append({
                    "title": f"Distribution & Spread of {y_lbl}",
                    "subtitle": f"Mean: {_fmt_number(mean_val)} · Median: {_fmt_number(median_val)}",
                    "data": [
                        {
                            "type": "histogram",
                            "x": y_vals,
                            "nbinsx": min(15, max(6, len(y_vals) // 2)),
                            "marker": {
                                "color": "rgba(23, 107, 99, 0.82)",
                                "line": {"color": "#ffffff", "width": 1.5},
                            },
                            "hovertemplate": y_lbl + " Range: %{x}<br>Count: %{y}<extra></extra>",
                        }
                    ],
                    "layout": {
                        "bargap": 0.12,
                        "xaxis": {"title": y_lbl, "showgrid": False},
                        "yaxis": {"title": "Frequency", "gridcolor": "#F1F0EE"},
                        "shapes": [
                            {
                                "type": "line",
                                "x0": mean_val,
                                "x1": mean_val,
                                "y0": 0,
                                "y1": 1,
                                "yref": "paper",
                                "line": {"color": "#E76F51", "width": 2, "dash": "dash"},
                            }
                        ],
                        "annotations": [
                            {
                                "x": mean_val,
                                "y": 1.02,
                                "yref": "paper",
                                "text": f"Mean ({_fmt_number(mean_val)})",
                                "showarrow": False,
                                "font": {"size": 10, "color": "#E76F51"},
                            }
                        ],
                    },
                })

    # --- 4. SUPPLEMENTAL CONTEXT CHART (Guarantees at least 3-4 charts per question) ---
    if len(charts) < 4:
        try:
            df = _load_dataframe(parquet_path)
            det = _detect_key_columns(df)
            if active_focus:
                for c in df.select_dtypes(include=["object", "category", "string"]).columns:
                    mask = df[c].astype(str).str.lower() == active_focus.lower()
                    if mask.any():
                        df = df[mask]
                        break

            # Add Monthly Revenue Trend if not already shown
            date_c, rev_c = det.get("date_col"), det.get("revenue_col")
            has_trend = any("trend" in (ch.get("title") or "").lower() or "forecast" in (ch.get("title") or "").lower() for ch in charts)
            if date_c and rev_c and not has_trend and len(df) > 0:
                dt = pd.to_datetime(df[date_c], errors="coerce")
                ts = df.assign(_dt=dt).dropna(subset=["_dt"]).set_index("_dt")[rev_c].resample("ME").sum()
                ts = ts[ts != 0].tail(36)
                if len(ts) >= 3:
                    charts.append({
                        "title": f"Monthly {_pretty_label(rev_c)} Trend",
                        "subtitle": "Full dataset time-series context",
                        "data": [
                            {
                                "type": "scatter",
                                "mode": "lines+markers",
                                "x": [d.strftime("%Y-%m") for d in ts.index],
                                "y": [round(float(v), 2) for v in ts.values],
                                "fill": "tozeroy",
                                "fillcolor": "rgba(23, 107, 99, 0.12)",
                                "line": {"color": "#176B63", "width": 2.2},
                                "marker": {"size": 4},
                            }
                        ],
                        "layout": {
                            "xaxis": {"title": "Month", "showgrid": False},
                            "yaxis": {"title": _pretty_label(rev_c), "gridcolor": "#F1F0EE"},
                        },
                    })

            # Add Region/Channel Breakdown if still < 4 charts
            reg_c = det.get("region_col")
            if len(charts) < 4 and reg_c and rev_c and len(df) > 0:
                grp = df.groupby(reg_c, dropna=True)[rev_c].sum().sort_values(ascending=False).head(8)
                if len(grp) >= 2:
                    charts.append({
                        "title": f"{_pretty_label(rev_c)} by {_pretty_label(reg_c)}",
                        "subtitle": "Click any bar to filter by segment",
                        "data": [
                            {
                                "type": "bar",
                                "x": [str(k) for k in grp.index],
                                "y": [round(float(v), 2) for v in grp.values],
                                "marker": {"color": "#457B9D", "cornerradius": 6},
                                "text": [_fmt_number(float(v)) for v in grp.values],
                                "textposition": "outside",
                            }
                        ],
                        "layout": {
                            "bargap": 0.3,
                            "xaxis": {"tickangle": -20, "showgrid": False},
                            "yaxis": {"title": _pretty_label(rev_c), "gridcolor": "#F1F0EE"},
                        },
                    })
        except Exception:
            pass
    # --- 5. EXPLICIT PIE CHART REQUEST HANDLER (including 1-row summary CSVs) ---
    if "pie" in (question or "").lower():
        existing_pie_idx = next(
            (i for i, ch in enumerate(charts) if ch.get("data") and ch["data"][0].get("type") == "pie"),
            None,
        )
        if existing_pie_idx is not None:
            pie_chart = charts.pop(existing_pie_idx)
            pie_chart["span"] = "full"
            charts.insert(0, pie_chart)
        elif rows:
            # Case A: Single-row summary file (e.g., dataset_statistics.csv with 1 row)
            if len(rows) == 1:
                row0 = rows[0]
                labels, vals = [], []
                for k, v in row0.items():
                    if isinstance(v, (int, float)) and not np.isnan(v) and not np.isinf(v) and v > 0:
                        labels.append(_pretty_label(k))
                        vals.append(round(float(v), 2))
                if labels:
                    charts.insert(0, {
                        "title": "Metric Breakdown (Pie Chart)",
                        "subtitle": "Proportional share across summary metrics",
                        "span": "full",
                        "data": [
                            {
                                "type": "pie",
                                "labels": labels[:12],
                                "values": vals[:12],
                                "hole": 0.45,
                                "textinfo": "label+percent",
                                "hovertemplate": "%{label}<br>Value: %{value:,.2f} (%{percent})<extra></extra>",
                            }
                        ],
                        "layout": {"legend": {"font": {"size": 11}}},
                    })
            # Case B: Multi-row result without a pie chart yet
            else:
                cols = list(rows[0].keys())
                num_cols = [c for c in cols if all(isinstance(r.get(c), (int, float)) for r in rows[:20] if r.get(c) is not None)]
                cat_cols = [c for c in cols if c not in num_cols]
                if cat_cols and num_cols:
                    x_col, y_col = cat_cols[0], num_cols[0]
                    labels = [str(r[x_col]) for r in rows[:12]]
                    vals = [max(0.0, float(r[y_col] or 0)) for r in rows[:12]]
                    if sum(vals) > 0:
                        charts.insert(0, {
                            "title": f"{_pretty_label(y_col)} Share by {_pretty_label(x_col)} (Pie Chart)",
                            "subtitle": "Click a slice to focus on that segment",
                            "span": "full",
                            "data": [
                                {
                                    "type": "pie",
                                    "labels": labels,
                                    "values": vals,
                                    "hole": 0.45,
                                    "textinfo": "label+percent",
                                    "hovertemplate": "%{label}<br>" + _pretty_label(y_col) + ": %{value:,.2f} (%{percent})<extra></extra>",
                                }
                            ],
                            "layout": {"legend": {"font": {"size": 11}}},
                        })

    return charts[:4]
