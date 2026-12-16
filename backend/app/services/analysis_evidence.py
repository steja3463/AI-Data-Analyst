import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from backend.app.core.guardrails import redact_pii


def _safe(text: str) -> str:
    return redact_pii(text)[0]


def _query_evidence(sql: str, label: str) -> dict | None:
    if not sql or sql.startswith("--"):
        return None
    try:
        statement = sqlglot.parse_one(sql, read="duckdb")
    except (ParseError, TokenError):
        return None
    if not isinstance(statement, exp.Select):
        return None

    definitions = [
        {"label": _safe(item.alias_or_name or "Calculated value"), "expression": _safe(item.unalias().sql(dialect="duckdb"))}
        for item in statement.expressions
        if not isinstance(item, (exp.Column, exp.Star)) or item.find(exp.AggFunc)
    ]
    predicates = [where.this for where in statement.find_all(exp.Where)]
    aggregations = [expr for item in statement.expressions for expr in item.find_all(exp.Case, exp.Filter)]
    dates = sorted({
        literal.this for node in [*predicates, *aggregations] for literal in node.find_all(exp.Literal)
        if literal.is_string and re.fullmatch(r"\d{4}-\d{2}-\d{2}", literal.this)
    })
    return {
        "label": _safe(label),
        "filters": list(dict.fromkeys(_safe(node.sql(dialect="duckdb")) for node in predicates)),
        "date_bounds": dates,
        "metrics": definitions,
        "sql": _safe(sql),
    }


def build_analysis_evidence(active: dict, state: dict) -> dict:
    profile = active.get("profile") or {}
    forecast = state.get("ml_forecast") or {}
    dashboard = state.get("dashboard") or {}
    queries = state.get("evidence_queries") or [{"label": "Executed query", "sql": state.get("sql_query")}]
    evidence = {
        "source": {
            "dataset_id": active["dataset_id"], "filename": _safe(active.get("filename") or "Dataset"),
            "version": active.get("version"), "uploaded_at": active.get("loaded_at"),
            "date_coverage": profile.get("date_coverage"),
        },
        "focus": _safe(str(state["active_focus"])) if state.get("active_focus") else None,
        "queries": [entry for item in queries if (entry := _query_evidence(item.get("sql"), item["label"]))],
        "metric_definitions": [],
        "headline_metrics": [],
    }
    if state.get("intent_mode") == "overview_kpi" or dashboard.get("enabled"):
        overview = state.get("overview_data") or {}
        kpis = dashboard.get("kpis") if dashboard.get("enabled") else overview.get("kpis")
        evidence["headline_metrics"].extend(
            {"label": _safe(str(kpi["label"])), "value": kpi["raw"]}
            for kpi in (kpis or []) if isinstance(kpi.get("raw"), (int, float))
        )
    if forecast.get("success"):
        series = (forecast.get("group_forecasts") or [forecast])[0]
        points = series.get("forecast") or []
        if points:
            evidence["forecast_period"] = {"start": points[0]["period"], "end": points[-1]["period"]}
        evidence["training_end"] = series.get("last_training_period")
        if forecast.get("scope"):
            evidence["focus"] = forecast["scope"]
        evidence["metric_definitions"].append({
            "label": _safe(forecast["target_metric"]),
            "expression": f"Projected sum of recorded {_safe(forecast['target_metric'])} per {forecast.get('period_unit', 'forecast period')}.",
        })
        if not forecast.get("group_forecasts"):
            evidence["headline_metrics"].extend(
                {"label": label, "value": forecast[key]}
                for label, key in (("Projected total", "projected_total"), ("Backtest MAE", "mae"), ("Last-observed baseline MAE", "baseline_mae"))
                if forecast.get(key) is not None
            )
    if dashboard.get("enabled"):
        date_range = dashboard.get("date_range") or {}
        evidence["dashboard_period"] = {"start": date_range.get("selected_min"), "end": date_range.get("selected_max")}
        evidence["dashboard_filters"] = {
            _safe(str(key)): _safe(str(value)) for key, value in (dashboard.get("active_filters") or {}).items()
        }
        metric = dashboard.get("primary_metric")
        if metric:
            evidence["metric_definitions"].append({"label": _safe(metric), "expression": f"Sum of recorded {_safe(metric)}."})
    return evidence
