from datetime import date

import pandas as pd
import pytest

from agents.analytics_engine import run_grouped_sales_forecast, run_ml_forecast
from agents import graph
from agents.nodes.business_diagnostics import run_business_diagnostic
from backend.app.services.ingestion import build_sanitized_profile
from backend.app.services.dataset_dates import normalize_business_dates


def write_dataset(tmp_path, records, names):
    dataset = pd.DataFrame(records, columns=names)
    path = tmp_path / "transactions.parquet"
    dataset.to_parquet(path, index=False)
    return str(path), build_sanitized_profile(dataset, [])


@pytest.fixture
def sales(tmp_path):
    return write_dataset(tmp_path, [
        ("2025-01-01", "West", "A", 200, 20, 15, "Winter offer"),
        ("2025-01-30", "West", "B", 100, 10, 0, None),
        ("2025-02-04", "West", "A", 120, 12, 25, "Winter offer"),
        ("2025-02-28", "West", "C", 20, 2, 4, None),
        ("2025-02-28", "East", "A", 800, 80, 17, "Clearance"),
    ], ["Order_Date", "Region", "Product_Name", "Sales", "Quantity", "Discount_Amount", "Discount_Reason"])


def test_performance_diagnosis_reconciles_contributions(sales):
    path, profile = sales
    answer = run_business_diagnostic(path, "Why did West sales fall last month?", profile["columns"], None, today=date(2025, 3, 5))
    assert not answer["sql_error"], answer
    overall, *drivers = answer["query_results"]["rows"]
    assert overall == {"segment": "Overall", "prior_value": 300, "current_value": 140, "change": -160}
    assert sum(row["change"] for row in drivers) == overall["change"]
    assert drivers[0]["segment"] == "B"
    assert len(answer["execution_steps"]) == 4
    assert answer["diagnostic_evidence"] == {
        "comparable_products": 1, "price_effect": 0, "volume_effect": -80, "remaining_change": -80,
    }
    assert "business cause" in answer["narrative"]["executive_summary"]


def test_diagnostic_distinguishes_price_reasons_and_missing_fields(sales):
    path, profile = sales
    question = "Why were prices discounted in West?"
    answer = run_business_diagnostic(path, question, profile["columns"], None)
    assert not answer["sql_error"], answer
    assert [(row["reason"], row["total_deductions"]) for row in answer["query_results"]["rows"]] == [
        ("Overall", 44), ("Winter offer", 40), ("Unrecorded reason", 4),
    ]

    columns = [column for column in profile["columns"] if column["name"] != "Discount_Reason"]
    without_reason = run_business_diagnostic(path, question, columns, None)
    assert "does not identify why" in without_reason["narrative"]["executive_summary"]
    missing = run_business_diagnostic(path, question, [column for column in columns if column["name"] != "Discount_Amount"], None)
    assert missing["query_results"]["rows"] == []
    assert "list and realized unit prices" in missing["narrative"]["executive_summary"]


def test_incomplete_period_uses_the_same_elapsed_days(sales):
    path, profile = sales
    answer = run_business_diagnostic(path, "Why did West sales fall this month?", profile["columns"], None, today=date(2025, 2, 10))
    assert answer["query_results"]["rows"][0]["prior_value"] == 200
    assert answer["query_results"]["rows"][0]["current_value"] == 120
    assert "same number of elapsed calendar days" in answer["narrative"]["executive_summary"]


def test_mixed_dates_infer_day_first_consistently(tmp_path):
    path, profile = write_dataset(tmp_path, [
        ("2025-01-01 00:00:00", 100), ("18/02/2025", 10), ("06/02/2025", 50), ("2025-02-28", 20),
    ], ["Order_Date", "Sales"])
    result = run_business_diagnostic(path, "Why did sales fall last month?", profile["columns"], None, today=date(2025, 3, 1))
    assert result["query_results"]["rows"][0]["current_value"] == 80
    mixed = normalize_business_dates(pd.Series(["18/02/2025", "06/02/2025", "2025-01-01 00:00:00"]))
    assert mixed.dt.strftime("%Y-%m-%d").tolist() == ["2025-02-18", "2025-02-06", "2025-01-01"]
    assert normalize_business_dates(pd.Series(["06/02/2025"])).isna().all()


def test_exact_category_trend_question_ranks_and_plots_mixed_date_sales(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Category trends are computed locally")

    monkeypatch.setattr(graph, "invoke_llm", unexpected)
    monkeypatch.setattr(graph, "moderate_text", unexpected)
    path, profile = write_dataset(tmp_path, [
        ("2025-01-01", "Furniture", 100), ("2025-01-01", "Technology", 50),
        ("18/02/2025", "Technology", 150), ("06/02/2025", "Technology", 25),
        ("2025-02-28 00:00:00", "Furniture", 105),
    ], ["Order_Date", "Category", "Sales"])
    answer = graph.analyst_graph.invoke({
        "session_id": "category-trend-regression", "parquet_path": path, "profile": profile,
        "question": "Which product categories show the strongest sales trends over time?",
    })
    assert not answer["guardrail_blocked"]
    assert answer["sql_error"] is None
    assert answer["query_results"]["rows"][0] == {
        "group": "Technology", "prior_sales": 50, "recent_sales": 175, "sales_change": 125,
    }
    assert answer["charts"][0]["data"][0]["y"] == [50, 175]


def test_price_deductions_use_quantities_only_when_available(tmp_path):
    path, profile = write_dataset(tmp_path, [
        (20, 15, 2, "Promo"), (40, 30, 3, "Promo"), (20, 25, 4, None),
    ], ["List_Unit_Price", "Realized_Unit_Price", "Quantity", "Discount_Reason"])
    with_units = run_business_diagnostic(path, "Why were prices discounted?", profile["columns"], None)
    assert with_units["query_results"]["rows"][0] == {"reason": "Overall", "deducted_records": 2, "total_deductions": 40}
    without_units = run_business_diagnostic(path, "Why were prices discounted?", [column for column in profile["columns"] if column["name"] != "Quantity"], None)
    assert without_units["query_results"]["rows"][0] == {"reason": "Overall", "deducted_records": 2, "average_deduction_per_unit": 7.5}


def test_normal_graph_runs_diagnostics_locally_and_keeps_relevance_block(sales, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Local diagnostics and relevance blocks should not call the model or Azure")

    monkeypatch.setattr(graph, "invoke_llm", unexpected)
    monkeypatch.setattr(graph, "moderate_text", unexpected)
    path, profile = sales
    state = {"session_id": "business-diagnostics-test", "parquet_path": path, "profile": profile}
    answered = graph.analyst_graph.invoke({**state, "question": "Why were prices discounted in West?"})
    assert answered["intent_mode"] == "business_diagnostic"
    assert answered["query_results"]["rows"][0]["total_deductions"] == 44
    assert not answered["guardrail_blocked"]
    blocked = graph.analyst_graph.invoke({**state, "question": "How was the movie last week?"})
    assert blocked["guardrail_blocked"]


@pytest.mark.parametrize(("question", "unit", "first_period"), [
    ("Forecast sales for the next 2 weeks", "week", "2026-01-11"),
    ("Forecast sales for the next 2 quarters", "quarter", "2026Q1"),
    ("Forecast sales for the next 2 months", "month", "2026-01"),
    ("What is the sales outlook for the next two quarters?", "quarter", "2026Q1"),
])
def test_forecast_uses_the_requested_period(tmp_path, question, unit, first_period):
    dates = pd.date_range("2023-01-01", "2025-12-31", freq="D")
    path, _ = write_dataset(tmp_path, [(day, 10) for day in dates], ["Order_Date", "Sales"])
    result = run_ml_forecast(path, question)
    assert result["success"], result
    assert result["period_unit"] == unit
    assert result["horizon_periods"] == len(result["forecast"]) == 2
    assert result["forecast"][0]["period"] == first_period
    assert result["backtest_windows"] > 1
    assert result["mae"] <= result["baseline_mae"]
    assert result["backtest_error_count"] >= result["backtest_windows"]
    assert result["scenario_inputs"] == {"price": False, "volume": False, "discount": None}


def test_forecast_scenarios_validate_training_data_per_group(tmp_path):
    dates = pd.date_range("2025-01-01", "2025-12-31", freq="D")
    path, _ = write_dataset(tmp_path, [
        (day, group, 80, gross, qty, 20)
        for day in dates
        for group, gross, qty in (("valid", 100, 4), ("unreconciled", 120, None))
    ], ["Order Date", "Category", "Sales", "Gross Sales", "Quantity", "Discount %"])

    result = run_grouped_sales_forecast(
        path, "Forecast sales for the next 2 months", "Category", ["valid", "unreconciled"], None, None,
    )
    assert result["success"]
    groups = {entry["group"]: entry["scenario_inputs"] for entry in result["group_forecasts"]}
    assert groups["valid"]["price"] and groups["valid"]["volume"]
    assert groups["valid"]["discount"]["baseline_rate"] == pytest.approx(0.2)
    assert groups["unreconciled"] == {"price": False, "volume": False, "discount": None}

    units = run_ml_forecast(path, "Forecast units for the next 2 months", "valid")
    assert units["scenario_inputs"] == {"price": False, "volume": True, "discount": None}


def test_graph_combines_retrospective_diagnosis_and_forecast(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Combined diagnosis and forecast should use local evidence")

    monkeypatch.setattr(graph, "invoke_llm", unexpected)
    monkeypatch.setattr(graph, "moderate_text", unexpected)
    dates = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    path, profile = write_dataset(tmp_path, [(day, "West", 10) for day in dates], ["Order_Date", "Region", "Sales"])
    result = graph.analyst_graph.invoke({
        "session_id": "combined-diagnostic-test", "parquet_path": path, "profile": profile,
        "question": "Why did West sales change in the latest complete month and forecast sales for the next 2 quarters?",
    })
    assert result["query_results"]["rows"][0]["segment"] == "Overall"
    assert result["ml_forecast"]["period_unit"] == "quarter"
    assert len(result["ml_forecast"]["forecast"]) == 2
    assert result["charts"]
    assert "Performance change" in result["narrative"]["executive_summary"]
    assert "Forecast" in result["narrative"]["executive_summary"]

    standalone = graph.analyst_graph.invoke({
        "session_id": "standalone-forecast-test", "parquet_path": path, "profile": profile,
        "question": "Forecast West sales for the next 2 weeks",
    })
    assert standalone["active_provider"] == "local_forecast"
    assert standalone["ml_forecast"]["period_unit"] == "week"
    assert standalone["ml_forecast"]["scope"] == "West"


def test_screenshot_question_returns_three_priorities_not_a_performance_summary(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Sales priorities use local, verified evidence")

    monkeypatch.setattr(graph, "moderate_text", unexpected)
    monkeypatch.setattr(graph, "invoke_llm", unexpected)
    source = [(day, region, category, segment, 100 if day == "2025-01-01" else (
        100 - 10 * (region == "West") - 15 * (category == "Furniture") - 20 * (segment == "Corporate")
    )) for day in ("2025-01-01", "2025-02-28") for region in ("West", "East")
        for category in ("Furniture", "Technology") for segment in ("Consumer", "Corporate")]
    path, profile = write_dataset(tmp_path, source, ["Order_Date", "Region", "Category", "Segment", "Sales"])
    result = graph.analyst_graph.invoke({
        "session_id": "sales-priorities-regression", "parquet_path": path, "profile": profile,
        "question": "Based on the dataset, recommend three areas where the business should focus to improve sales.",
    })
    rows = result["query_results"]["rows"]
    assert len(rows) == len(result["narrative"]["recommendations"]) == 3
    assert {row["dimension"] for row in rows} == {"Region", "Product category", "Customer segment"}
    assert {row["segment"]: row["sales_change"] for row in rows} == {"West": -110, "Furniture": -120, "Corporate": -130}
    assert "Sales priorities" in result["narrative"]["executive_summary"]
    assert "Performance change" not in result["narrative"]["executive_summary"]
    assert result["verification_badges"]["faithfulness_pct"] == 100


def test_category_forecast_and_compound_priorities_honor_written_horizon(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Grouped forecasts and priorities should not call external services")

    monkeypatch.setattr(graph, "moderate_text", unexpected)
    monkeypatch.setattr(graph, "invoke_llm", unexpected)
    dates = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    source = [(day, category, amount) for day in dates for category, amount in (("Technology", 20), ("Furniture", 10))]
    path, profile = write_dataset(tmp_path, source, ["Order_Date", "Category", "Sales"])
    state = {"session_id": "grouped-forecast-regression", "parquet_path": path, "profile": profile}
    result = graph.analyst_graph.invoke({**state, "question": "What is the sales outlook by category for the next two quarters?"})
    assert result["ml_forecast"]["horizon_periods"] == 2
    assert result["ml_forecast"]["period_unit"] == "quarter"
    assert [row["group"] for row in result["query_results"]["rows"]] == ["Technology", "Furniture"]
    assert len(result["charts"][0]["data"]) == 2
    growing = graph.analyst_graph.invoke({**state, "question": "Which product categories will see the strongest sales growth in the next two quarters?"})
    assert growing["ml_forecast"]["rank_metric"] == "projected_change"
    assert "comparison_total" in growing["query_results"]["rows"][0]

    combined = graph.analyst_graph.invoke({**state, "question": "Recommend two areas to improve sales and forecast sales for the next two quarters."})
    assert len(combined["narrative"]["recommendations"]) == 2
    assert combined["ml_forecast"]["horizon_periods"] == 2
    assert "Sales priorities" in combined["narrative"]["executive_summary"]
    assert "Forecast" in combined["narrative"]["executive_summary"]
