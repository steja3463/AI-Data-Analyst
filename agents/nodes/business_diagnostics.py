import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
from sqlglot import exp

from backend.app.core.guardrails import redact_pii
from backend.app.services.dataset_dates import choose_date_sql, date_candidates_sql, slash_date_order
from backend.app.services.sql_runner import execute_duckdb_query


_PRICE = re.compile(r"\b(?:prices?\s+(?:(?:was\s+|were\s+)?(?:deducted|reduced)|deductions?|reductions?|cuts?|dropped|fell)|discount(?:s|ed|ing)?|markdowns?|deducted price|lower(?:ed)? price)\b", re.I)
_DRIVER = re.compile(r"\b(?:why|reasons?|drivers?|cause[ds]?|diagnos\w*|explain|investigate|improve)\b", re.I)
_PERFORMANCE = re.compile(r"\b(?:sales|revenue|profits?|orders?|units|quantity|performance|underperform\w*)\b", re.I)
_CHANGE = re.compile(r"\b(?:fall|fell|declin\w*|drops?|dropped|decreas\w*|increas\w*|grow\w*|rose|chang\w*|low(?:er)?|poor|weak|underperform\w*|performance|down|up|improv\w*)\b", re.I)
_SALES = re.compile(r"\b(?:sales|revenue)\b", re.I)
_ACTION_REQUEST = re.compile(r"\b(?:recommend\w*|suggest\w*|prioriti[sz]\w*|actions?|where should|what should|which areas? should|how (?:can|should) (?:i|we))\b", re.I)
_ACTION_COUNT = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:areas?|priorities|actions?|recommendations?|ways?|opportunities)\b", re.I)
_EXPLANATION_REQUEST = re.compile(r"\b(?:why|reasons?|causes?|caused|diagnos\w*|explain)\b", re.I)
_TRENDS = re.compile(r"\b(?:trends?|over time)\b", re.I)
_CUSTOM_TREND_WINDOW = re.compile(r"\b(?:daily|weekly|quarterly|yearly|since|between|last\s+\d+|last\s+(?:week|month|quarter|year)|20\d{2})\b", re.I)
_TREND_DIMENSIONS = (
    (r"categor(?:y|ies)", "category", ("category", "productcategory")),
    (r"subcategor(?:y|ies)|sub.categor(?:y|ies)", "subcategory", ("subcategory", "productsubcategory")),
    (r"regions?|territories", "region", ("region", "territory", "market")),
    (r"channels?", "channel", ("saleschannel", "channel")),
    (r"products?|skus?", "product", ("productname", "product", "sku", "productid")),
)
_RELATIVE_PERIOD = re.compile(r"\b(last|previous|this|current)\s+(week|month|quarter|year)\b", re.I)
_NAMED_MONTH = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b", re.I)
_FREQUENCIES = {"week": "W-SUN", "month": "M", "quarter": "Q-DEC", "year": "Y-DEC"}


def diagnostic_intent(question: str) -> str | None:
    if re.search(r"\b(?:forecast|predict|project)\b", question, re.I):
        return None
    if _PRICE.search(question) and _DRIVER.search(question):
        return "deductions"
    if _SALES.search(question) and _ACTION_REQUEST.search(question) and not _EXPLANATION_REQUEST.search(question):
        return "sales_priorities"
    if _DRIVER.search(question) and _PERFORMANCE.search(question) and _CHANGE.search(question):
        return "performance"
    if _TRENDS.search(question) and not _CUSTOM_TREND_WINDOW.search(question) and re.search(r"\b(?:sales|revenue)\b", question, re.I) and any(
        re.search(rf"\b(?:{pattern})\b", question, re.I) for pattern, _, _ in _TREND_DIMENSIONS
    ):
        return "trends"
    return None


def is_generic_performance_question(question: str) -> bool:
    return bool(re.fullmatch(
        r"(?:why (?:is|was) (?:the )?performance (?:so )?(?:low|weak|poor)|"
        r"(?:what (?:is|are) the )?reasons? for low performance|how (?:can|should) (?:i|we) improve performance)\??",
        " ".join(question.casefold().split()),
    ))


def split_diagnostic_forecast(question: str) -> tuple[str, str | None]:
    """Keep the retrospective and forecast periods separate in a combined request."""
    separator = r"(?:\s+(?:and|then)\s+|;\s*)"
    before, *after = re.split(separator + r"(?=(?:forecast|predict|project)\b)", question, maxsplit=1, flags=re.I)
    if after and diagnostic_intent(before):
        return before, after[0]
    before, *after = re.split(separator + r"(?=(?:why|explain|diagnose|investigate|recommend|suggest|prioriti[sz]e)\b)", question, maxsplit=1, flags=re.I)
    if after and re.search(r"\b(?:forecast|predict|project)\b", before, re.I) and diagnostic_intent(after[0]):
        return after[0], before
    return question, None


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _identifier(name: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect="duckdb")


def _literal(value: str) -> str:
    return exp.Literal.string(value).sql(dialect="duckdb")


@dataclass
class DatasetFields:
    columns: list[dict]

    def pick(self, *aliases: str, numeric: bool = False) -> str | None:
        matched = {_key(column["name"]): column["name"] for column in self.columns
                   if not numeric or column.get("kind") == "numeric"}
        return next((_identifier(matched[alias]) for alias in aliases if alias in matched), None)

    def date_field(self) -> str | None:
        return self.pick("orderdate", "transactiondate", "salesdate", "saledate", "invoicedate", "date", "period", "month", "timestamp") or next(
            (_identifier(column["name"]) for column in self.columns if column.get("kind") == "datetime"), None,
        )

    def matched_scope(self, question: str, active_focus: str | None) -> tuple[str, str, str] | None:
        values, focused = [], []
        dimensions = {"region", "territory", "country", "state", "city", "market", "channel", "saleschannel", "category", "subcategory", "segment", "customersegment", "product", "productname", "sku", "brand"}
        for column in self.columns:
            if _key(column["name"]) not in dimensions:
                continue
            for value in column.get("top_values") or []:
                value = str(value).strip()
                if len(value) >= 3 and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", question, re.I):
                    values.append((column["name"], value))
                elif value and active_focus and value.casefold() == active_focus.casefold():
                    focused.append((column["name"], value))
        values = values or focused
        if len(set(values)) > 1:
            raise ValueError("Choose one region, product, or segment for the comparison. The question matches multiple filters.")
        proper_location = re.search(r"\b(?:in|for)\s+([A-Z][a-z]{2,})\b", question)
        named_period = _NAMED_MONTH.search(question)
        if proper_location and named_period and proper_location.group(1).casefold() == named_period.group(1).casefold():
            proper_location = None
        if not values and (active_focus or proper_location or re.search(r"\b(?:in|for)\s+(?:the\s+)?\w+\s+(?:region|territory|segment)\b", question, re.I)):
            raise ValueError("I couldn't match the requested filter to a value in the dataset. Choose a region, product, or segment shown in the file.")
        if not values:
            return None
        name, value = values[0]
        return name, value, f"LOWER(TRIM(CAST({_identifier(name)} AS VARCHAR))) = {_literal(value.casefold())}"


def is_dataset_deduction_question(question: str, columns: list) -> bool:
    prompt = " ".join(question.casefold().split()).rstrip("?!. ")
    generic = re.fullmatch(
        r"(?:why (?:were|was|are|is) (?:the )?(?:prices? (?:discounted|reduced|deducted)|discounts? applied)|"
        r"(?:explain|investigate|reasons? for|what (?:are|is) the reasons? for) (?:the )?(?:price deductions?|discounts?|markdowns?))"
        r"(?: (?:last|this) (?:week|month|quarter|year))?",
        prompt,
    )
    if generic:
        return True
    try:
        return resolve_business_scope(question, columns, None) is not None
    except ValueError:
        return False


def resolve_business_scope(question: str, columns: list, active_focus: str | None) -> tuple[str, str, str] | None:
    fields = DatasetFields([column for column in columns if isinstance(column, dict) and column.get("name") and not column.get("is_pii")])
    return fields.matched_scope(question, active_focus)


def requested_forecast_group(question: str, columns: list) -> dict | None:
    """Resolve explicit requests to forecast independently by a known business dimension."""
    grouping = r"\b(?:by|across|per|for (?:each|all)|which)\s+(?:the\s+)?(?:product\s+)?"
    for pattern, name, aliases in _TREND_DIMENSIONS:
        if not re.search(rf"{grouping}(?:{pattern})\b", question, re.I):
            continue
        field = next((column for alias in aliases for column in columns if isinstance(column, dict)
                      and not column.get("is_pii") and _key(str(column.get("name", ""))) == alias), None)
        if not field:
            return {"warning": f"A forecast by {name} requires a {name} column in the active dataset."}
        values = field.get("top_values") or []
        if len(values) != field.get("unique_count") or len(values) > 8:
            return {"warning": f"The {name} field contains too many groups for one forecast. Select a single {name} or provide a smaller grouping."}
        return {"column": field["name"], "values": [str(value) for value in values]}
    return None


@dataclass
class DiagnosticRun:
    parquet_path: str
    steps: list[dict] = field(default_factory=list)
    evidence_queries: list[dict] = field(default_factory=list)
    sql: str = ""
    error: str | None = None
    blocked: bool = False

    def query(self, label: str, sql: str) -> list[dict]:
        started = time.perf_counter()
        result = execute_duckdb_query(self.parquet_path, sql)
        self.sql = sql
        self.error = result.get("error")
        self.blocked = bool(result.get("guardrail_blocked"))
        if result["success"]:
            self.evidence_queries.append({"label": label, "sql": sql})
        self.steps.append({
            "step": label, "status": "completed" if result["success"] else "warning",
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "detail": f"Returned {len(result['rows'])} aggregate rows." if result["success"] else self.error,
        })
        return result["rows"]

    def answer(self, summary: str, *, rows: list[dict] | None = None, insights: list[str] | None = None,
               actions: list[str] | None = None, evidence: dict | None = None, follow_ups: list[str] | None = None) -> dict:
        answer_rows = rows or []
        return {
            "active_provider": "local_business_diagnostic",
            "sql_query": self.sql,
            "sql_error": self.error,
            "guardrail_blocked": self.blocked,
            "guardrail_reason": self.error if self.blocked else None,
            "query_results": {"success": bool(answer_rows) and not self.error, "columns": list(answer_rows[0]) if answer_rows else [], "rows": answer_rows},
            "narrative": {"executive_summary": summary, "key_insights": insights or [], "recommendations": actions or [], "follow_up_questions": follow_ups or []},
            "diagnostic_evidence": evidence or {},
            "evidence_queries": self.evidence_queries,
            "execution_steps": self.steps,
        }


def _coverage(run: DiagnosticRun, date_field: str) -> dict:
    iso, day_first, month_first = date_candidates_sql(date_field)
    parsed = choose_date_sql("iso", "dmy", "mdy", "CASE WHEN dmy_rows > 0 AND mdy_rows = 0 THEN dmy WHEN mdy_rows > 0 AND dmy_rows = 0 THEN mdy END")
    rows = run.query("Check dataset date coverage", (
        f"WITH candidates AS (SELECT {iso} AS iso, {day_first} AS dmy, {month_first} AS mdy FROM dataset), "
        "votes AS (SELECT *, COUNT(*) FILTER (WHERE dmy IS NOT NULL AND mdy IS NULL) OVER () AS dmy_rows, "
        "COUNT(*) FILTER (WHERE mdy IS NOT NULL AND dmy IS NULL) OVER () AS mdy_rows FROM candidates), "
        f"parsed AS (SELECT {parsed} AS order_day, dmy_rows, mdy_rows FROM votes) "
        "SELECT MIN(order_day) AS earliest, MAX(order_day) AS latest, COUNT(*) - COUNT(order_day) AS undated_rows, "
        "MAX(dmy_rows) AS dmy_rows, MAX(mdy_rows) AS mdy_rows FROM parsed"
    ))
    return rows[0] if rows else {}


def _normalized_date_expression(date_field: str, coverage: dict) -> str:
    iso, dmy, mdy = date_candidates_sql(date_field)
    order = slash_date_order(coverage["dmy_rows"], coverage["mdy_rows"])
    return choose_date_sql(iso, dmy, mdy, {"day_first": dmy, "month_first": mdy}.get(order, "NULL"))


def _period(question: str, coverage: dict, today: date) -> pd.Period | None:
    if not coverage.get("latest"):
        return None
    named = _NAMED_MONTH.search(question)
    if named:
        return pd.Period(pd.to_datetime(named.group()), freq="M")
    relative = _RELATIVE_PERIOD.search(question)
    if relative:
        direction, unit = (value.lower() for value in relative.groups())
        period = pd.Period(today, freq=_FREQUENCIES[unit])
        return period - 1 if direction in {"last", "previous"} else period
    last_record = pd.Timestamp(coverage["latest"])
    current_month = last_record.to_period("M")
    return current_month if last_record.date() == current_month.end_time.date() else current_month - 1


def _window(date_expression: str, start: date, end: date) -> str:
    return f"({date_expression}) BETWEEN DATE '{start.isoformat()}' AND DATE '{end.isoformat()}'"


def _money(value: float) -> str:
    return f"{value:,.2f}"


def _price_volume_effects(run: DiagnosticRun, sales: str, quantity: str, product: str, selection: str,
                          prior_condition: str, current_condition: str) -> dict:
    """Decompose revenue for products with complete revenue and positive units in both periods."""
    rows = run.query("Separate realized price and unit-volume effects", (
        "WITH matched AS (SELECT "
        f"SUM({sales}) FILTER (WHERE {prior_condition}) AS old_sales, "
        f"SUM({sales}) FILTER (WHERE {current_condition}) AS new_sales, "
        f"SUM({quantity}) FILTER (WHERE {prior_condition}) AS old_units, "
        f"SUM({quantity}) FILTER (WHERE {current_condition}) AS new_units "
        f"FROM dataset WHERE {selection} AND {product} IS NOT NULL GROUP BY {product} "
        f"HAVING COUNT(*) = COUNT({sales}) AND COUNT(*) = COUNT({quantity}) AND MIN({quantity}) > 0) "
        "SELECT COUNT(*) AS comparable_products, "
        "SUM((new_sales / new_units - old_sales / old_units) * (old_units + new_units) / 2) AS price_effect, "
        "SUM((new_units - old_units) * (old_sales / old_units + new_sales / new_units) / 2) AS volume_effect "
        "FROM matched WHERE old_units > 0 AND new_units > 0"
    ))
    return rows[0] if rows and rows[0]["comparable_products"] else {}


def _performance(run: DiagnosticRun, question: str, fields: DatasetFields, scope: tuple[str, str, str] | None, today: date) -> dict:
    q = question.casefold()
    if re.search(r"\bmargins?\b", q):
        return run.answer("Margin needs a defined ratio and a verified numerator and denominator. To start, ask about the change in recorded profit or sales.")
    if re.search(r"\bprofits?\b", q):
        metric, label = fields.pick("grossprofit", "profit", "netprofit", numeric=True), "profit"
    elif re.search(r"\b(?:units|quantity)\b", q):
        metric, label = fields.pick("units", "unitssold", "quantity", "qty", "orderquantity", numeric=True), "units"
    elif re.search(r"\borders\b", q):
        return run.answer("To diagnose order volume, I need a confirmed order ID and the definition of an order. Sales rows can contain multiple items per order.")
    else:
        metric, label = fields.pick("netsales", "sales", "revenue", "netrevenue", "salesamount", "totalrevenue", "totalsales", numeric=True), "sales"
    date_field = fields.date_field()
    if not date_field or not metric:
        return run.answer(f"I need a transaction date and a recorded **{label}** field to compare performance. Upload those fields to identify which segments changed.")

    if re.search(r"\b(?:yesterday|today|yoy|year.over.year|last\s+\d+|20\d{2})\b", q) and not _NAMED_MONTH.search(question):
        return run.answer("Choose a comparison I can reconcile, such as last month, last quarter, or January 2026.")
    coverage = _coverage(run, date_field)
    period = _period(question, coverage, today)
    if period is None:
        return run.answer("There are no usable transaction dates for this comparison.")
    prior = period - 1
    need_start = prior.start_time.date()
    observed_end = min(date.fromisoformat(coverage["latest"]), today)
    start, end = period.start_time.date(), period.end_time.date()
    if coverage["earliest"] > need_start.isoformat() or observed_end < start:
        return run.answer(
            f"The file covers **{coverage['earliest']} to {coverage['latest']}**. Both comparison periods need data coverage, starting {need_start.isoformat()}. Choose a period within the file or provide the missing dates.",
            follow_ups=["Why did sales change in the latest complete month in this dataset?"],
        )

    comparable_end = None
    prior_end = prior.end_time.date()
    if observed_end < end:
        matched_days = min((observed_end - start).days, (prior_end - need_start).days)
        comparable_end = "The latest period is incomplete. Both windows use the same number of elapsed calendar days."
        end = start + pd.Timedelta(days=matched_days)
        prior_end = need_start + pd.Timedelta(days=matched_days)

    date_expression = _normalized_date_expression(date_field, coverage)
    current_condition = _window(date_expression, start, end)
    prior_condition = _window(date_expression, need_start, prior_end)
    selection = f"({current_condition} OR {prior_condition})"
    if scope:
        selection += f" AND {scope[2]}"
    numeric = f"TRY_CAST({metric} AS DOUBLE)"
    measures = (
        f"SUM({numeric}) FILTER (WHERE {prior_condition}) AS prior_value, "
        f"SUM({numeric}) FILTER (WHERE {current_condition}) AS current_value, "
        f"COUNT({numeric}) FILTER (WHERE {prior_condition}) AS prior_records, "
        f"COUNT({numeric}) FILTER (WHERE {current_condition}) AS current_records"
    )
    totals = run.query("Compare the same metric across periods", f"SELECT {measures}, COUNT(*) AS scoped_records FROM dataset WHERE {selection}")
    if not totals or totals[0]["prior_value"] is None or totals[0]["current_value"] is None:
        return run.answer(f"The file has no usable **{label}** observations for at least one period in the requested scope. Check the filters and data completeness before treating a missing result as a decline.")
    total = totals[0]
    change = total["current_value"] - total["prior_value"]
    change_word = "fell" if change < 0 else "rose" if change > 0 else "was flat"
    scope_text = f" for {redact_pii(scope[1])[0]}" if scope else ""
    summary = (
        f"## Performance change\nRecorded {label}{scope_text} **{change_word}** from **{_money(total['prior_value'])}** to **{_money(total['current_value'])}** "
        f"(change: **{change:+,.2f}**). The periods are {need_start.isoformat()} through {prior_end.isoformat()} and {start.isoformat()} through {end.isoformat()}."
    )
    if comparable_end:
        summary += f" {comparable_end}"
    if coverage["undated_rows"]:
        summary += " Undated rows were excluded."
    missing_metric = total["scoped_records"] - total["prior_records"] - total["current_records"]
    if missing_metric:
        summary += f" {missing_metric:,} scoped rows had no usable {label} value."

    dimensions = (
        ("product", ("productname", "product", "sku", "item", "productid")),
        ("category", ("category", "productcategory")), ("channel", ("channel", "saleschannel")),
        ("region", ("region", "territory", "market")), ("customer segment", ("customersegment", "segment")),
    )
    explicit = re.search(r"\bby (product|category|channel|region|customer segment)s?\b", q)
    if not explicit and not scope:
        dimensions = (dimensions[3], *dimensions[:3], dimensions[4])
    selected = next(((name, column) for name, aliases in dimensions if (not explicit or explicit.group(1) == name)
                     and (column := fields.pick(*aliases)) and (not scope or column != _identifier(scope[0]))), None)
    report_rows = [_comparison_row("Overall", total["prior_value"], total["current_value"])]
    insights = []
    lead_name = None
    if selected:
        name, column = selected
        order = "delta ASC" if change <= 0 else "delta DESC"
        ranking = run.query(f"Rank {name} contributions", (
            f"WITH grouped AS (SELECT CAST({column} AS VARCHAR) AS segment, {measures} FROM dataset WHERE {selection} GROUP BY {column}) "
            f"SELECT segment, COALESCE(prior_value, 0) AS prior_value, COALESCE(current_value, 0) AS current_value, "
            f"COALESCE(current_value, 0) - COALESCE(prior_value, 0) AS delta FROM grouped "
            f"WHERE prior_records > 0 OR current_records > 0 ORDER BY {order}, segment LIMIT 5"
        ))
        if ranking:
            for row in ranking:
                report_rows.append(_comparison_row(redact_pii(row["segment"] or f"Unrecorded {name}")[0], row["prior_value"], row["current_value"]))
            remaining_prior = report_rows[0]["prior_value"] - sum(row["prior_value"] for row in report_rows[1:])
            remaining_current = report_rows[0]["current_value"] - sum(row["current_value"] for row in report_rows[1:])
            if abs(remaining_prior) >= 0.005 or abs(remaining_current) >= 0.005:
                report_rows.append(_comparison_row(f"Other {name} values", remaining_prior, remaining_current))
            lead = report_rows[1]
            lead_name = lead["segment"]
            summary += f"\n\n## Largest observed contribution\nBy {name}, **{lead['segment']}** changed by **{lead['change']:+,.2f}**. The breakdown and remaining segments reconcile to the overall change."
            verb = "declining" if change < 0 else "contributing"
            insights.append(f"Review the {verb} {name} values alongside their prior and current totals in the verified table.")
    elif explicit:
        insights.append(f"The requested {explicit.group(1)} breakdown is unavailable for this scope.")

    effects = {}
    units = fields.pick("units", "unitssold", "quantity", "qty", "orderquantity", numeric=True)
    product = fields.pick("sku", "productid", "productname", "product", "item")
    if label == "sales" and units and product and not run.error:
        evidence_sql = run.sql
        effects = _price_volume_effects(run, numeric, units, product, selection, prior_condition, current_condition)
        run.sql = evidence_sql
        if not run.blocked:
            run.error = None
        if effects:
            price_effect = round(effects["price_effect"], 2)
            volume_effect = round(effects["volume_effect"], 2)
            residual = round(report_rows[0]["change"] - price_effect - volume_effect, 2)
            effects = {**effects, "price_effect": price_effect, "volume_effect": volume_effect, "remaining_change": residual}
            summary += (
                f"\n\n## Price and volume\nAcross {effects['comparable_products']:,} comparable products, the change in realized sales per unit contributed **{price_effect:+,.2f}**, "
                f"and the change in units contributed **{volume_effect:+,.2f}**. The remaining **{residual:+,.2f}** includes products or rows outside this comparison. "
                "Realized sales per unit may reflect discounts or changes in the mix of transactions within a product."
            )

    summary += "\n\n## What the evidence supports\nThe comparison locates the change. Establishing its business cause requires checking the timing of operational or commercial changes."
    focus_name = lead_name or (redact_pii(scope[1])[0] if scope else f"the affected {label} scope")
    if effects and abs(effects["volume_effect"]) > abs(effects["price_effect"]):
        first_action = f"Review units and availability for {focus_name} first. Compare stockout days and inventory cover by period before testing additional stock or changing promotion spend."
    elif effects and abs(effects["price_effect"]) > 0:
        first_action = f"Audit realized prices for {focus_name}. Separate promotions, returns, and discount exceptions and check contribution margin before changing prices."
    else:
        first_action = f"Start with {focus_name}. Bring in unit counts, realized prices, returns, and stock records to test whether volume, pricing, or availability changed."
    return run.answer(summary, rows=report_rows, insights=insights, evidence=effects, actions=[
        first_action,
        "Once a candidate cause is documented, test the proposed action in a comparable segment and measure incremental sales and contribution margin against a baseline.",
    ])


def _comparison_row(segment: str, prior: float, current: float) -> dict:
    prior, current = round(prior, 2), round(current, 2)
    return {"segment": segment, "prior_value": prior, "current_value": current, "change": round(current - prior, 2)}


def _sales_priorities(run: DiagnosticRun, question: str, fields: DatasetFields, scope: tuple[str, str, str] | None,
                      today: date) -> dict:
    count = _ACTION_COUNT.search(question)
    words = {name: index for index, name in enumerate("zero one two three four five six seven eight nine ten".split())}
    requested = 3 if not count else int(count[1]) if count[1].isdigit() else words[count[1].casefold()]
    if not 1 <= requested <= 10:
        return run.answer("Choose between one and ten priorities for this comparison.")

    sales = fields.pick("netsales", "sales", "revenue", "netrevenue", "salesamount", "totalrevenue", "totalsales", numeric=True)
    date_field = fields.date_field()
    dimensions = {
        "Region": fields.pick("region", "territory", "market"),
        "Product category": fields.pick("category", "productcategory"),
        "Customer segment": fields.pick("customersegment", "segment"),
        "Sales channel": fields.pick("saleschannel", "channel"),
    }
    dimensions = {label: column for label, column in dimensions.items() if column and (not scope or column != _identifier(scope[0]))}
    if not dimensions:
        product = fields.pick("productname", "product", "sku", "productid")
        if product and (not scope or product != _identifier(scope[0])):
            dimensions["Product"] = product
    if not sales or not date_field or not dimensions:
        return run.answer("To recommend sales priorities, I need recorded sales, a transaction date, and a breakdown such as region, category, channel, or customer segment.")
    if re.search(r"\b(?:since|between|yesterday|today|last\s+\d+|20\d{2})\b", question, re.I) and not _NAMED_MONTH.search(question):
        return run.answer("Use a named month and year, a calendar period such as last quarter, or ask for priorities based on the most recent complete months in the file.")

    coverage = _coverage(run, date_field)
    if not coverage.get("latest"):
        return run.answer("The file has no usable dates to compare sales before recommending priorities.")
    first_date = pd.Timestamp(coverage["earliest"])
    last_date = min(pd.Timestamp(coverage["latest"]), pd.Timestamp(today))
    if _RELATIVE_PERIOD.search(question) or _NAMED_MONTH.search(question):
        recent_start = _period(question, coverage, today)
        prior_start, last = recent_start - 1, recent_start
    else:
        first_month = first_date.to_period("M") + int(first_date.day != 1)
        last = last_date.to_period("M") - int(last_date.day != last_date.days_in_month)
        window = min(3, (last.ordinal - first_month.ordinal + 1) // 2)
        if window < 1:
            return run.answer("At least two complete months are needed to compare sales before ranking priorities.")
        prior_start, recent_start = last - 2 * window + 1, last - window + 1

    start, cutoff, end = prior_start.start_time.date(), recent_start.start_time.date(), last.end_time.date()
    if start < first_date.date() or end > last_date.date():
        return run.answer(f"The file covers {first_date.date()} through {last_date.date()}. Both periods need complete coverage to rank the requested priorities.")
    date_expression = _normalized_date_expression(date_field, coverage)
    filters = _window(date_expression, start, end)
    if scope:
        filters += f" AND {scope[2]}"

    sources = ", ".join(f"{column} AS dim_{index}" for index, column in enumerate(dimensions.values()))
    groups = " UNION ALL ".join(
        f"SELECT {_literal(name)} AS dimension, CAST(dim_{index} AS VARCHAR) AS segment, "
        f"SUM(amount) FILTER (WHERE day < DATE '{cutoff}') AS prior_sales, "
        f"SUM(amount) FILTER (WHERE day >= DATE '{cutoff}') AS recent_sales, "
        "BIT_XOR(HASH(record_number)) AS cohort, COUNT(*) AS records FROM scoped "
        f"WHERE dim_{index} IS NOT NULL GROUP BY dim_{index}"
        for index, name in enumerate(dimensions)
    )
    rows = run.query("Rank evidence-backed sales opportunities across business dimensions", (
        f"WITH scoped AS (SELECT {date_expression} AS day, TRY_CAST({sales} AS DOUBLE) AS amount, ROW_NUMBER() OVER () AS record_number, {sources} "
        f"FROM dataset WHERE {filters}), grouped AS ({groups}), ranked AS ("
        "SELECT dimension, segment, prior_sales, recent_sales, recent_sales - prior_sales AS sales_change, cohort, records, "
        "ROW_NUMBER() OVER (PARTITION BY dimension ORDER BY CASE WHEN recent_sales < prior_sales THEN 0 ELSE 1 END, "
        "ABS(recent_sales - prior_sales) DESC, recent_sales DESC, segment) AS evidence_rank "
        "FROM grouped WHERE prior_sales IS NOT NULL AND recent_sales IS NOT NULL) "
        f"SELECT * FROM ranked WHERE evidence_rank <= {requested * 2} ORDER BY evidence_rank, "
        "CASE WHEN sales_change < 0 THEN 0 ELSE 1 END, ABS(sales_change) DESC, recent_sales DESC, dimension, segment"
    ))
    if not rows:
        return run.answer("No segment has usable sales in both comparison windows. Check coverage or choose another period before ranking priorities.")

    evidence, headings, actions = [], [], []
    cohorts = set()
    for row in rows:
        cohort = (row["cohort"], row["records"])
        if cohort in cohorts:
            continue
        cohorts.add(cohort)
        index = len(evidence) + 1
        label = redact_pii(row["segment"])[0]
        dimension, change = row["dimension"], row["sales_change"]
        if change < 0:
            focus = f"Recover sales in {label}"
            checks = {
                "Region": "identify the products and channels with the largest declines, then check stock availability and units sold",
                "Product category": "identify the SKUs driving the decline and check returns, discounting, and realized prices",
                "Customer segment": "compare repeat orders and order value to see whether the decline reflects fewer purchases or smaller orders",
                "Sales channel": "compare order volume and, where available, conversion and acquisition costs",
            }.get(dimension, "compare units, realized prices, returns, and availability")
            action = f"For {label}, {checks}. Pilot the most plausible fix and track recovered sales and contribution margin."
        elif change > 0:
            focus = f"Test whether {label}'s gains can be repeated"
            action = f"Identify the products or territories behind {label}'s growth. Test the strongest tactic in a comparable group and track incremental sales and contribution margin before expanding."
        else:
            focus = f"Investigate flat sales in {label}"
            action = f"Review mix and availability within {label} for offsetting changes. Track unit sales and realized prices in the next comparable period."
        evidence.append({"priority": index, "dimension": dimension, "segment": label, "prior_sales": round(row["prior_sales"], 2),
                         "recent_sales": round(row["recent_sales"], 2), "sales_change": round(change, 2)})
        headings.append(f"## {index}. {focus} ({dimension.lower()})\nSales moved from **{row['prior_sales']:,.2f}** to **{row['recent_sales']:,.2f}** (**{change:+,.2f}**). {action}")
        actions.append(f"{dimension} · {label}: {action}")
        if index == requested:
            break

    scope_text = f" for **{redact_pii(scope[1])[0]}**" if scope else ""
    summary = f"## Sales priorities\nThe comparison{scope_text} covers {start} through {cutoff - pd.Timedelta(days=1)} and {cutoff} through {end}. "
    summary += "The largest declines are prioritized within each available dimension, followed by opportunities to test whether observed gains can be repeated. Segments from different dimensions can overlap."
    if len(evidence) < requested:
        summary += f" The data supports {len(evidence)} distinct priorities across those windows."
    return run.answer(summary + "\n\n" + "\n\n".join(headings), rows=evidence, actions=actions)


def _sales_trends(run: DiagnosticRun, question: str, fields: DatasetFields, scope: tuple[str, str, str] | None,
                  today: date) -> dict:
    _, dimension, aliases = next(item for item in _TREND_DIMENSIONS if re.search(rf"\b(?:{item[0]})\b", question, re.I))
    group = fields.pick(*aliases)
    sales = fields.pick("netsales", "sales", "revenue", "netrevenue", "salesamount", "totalrevenue", "totalsales", numeric=True)
    date_field = fields.date_field()
    if not group or not sales or not date_field:
        return run.answer(f"A {dimension} field, recorded sales, and a transaction date are needed to compare trends over time.")
    coverage = _coverage(run, date_field)
    if not coverage.get("latest"):
        return run.answer("The file has no usable transaction dates for a trend comparison.")
    first_date = pd.Timestamp(coverage["earliest"])
    last_date = min(pd.Timestamp(coverage["latest"]), pd.Timestamp(today))
    first = first_date.to_period("M") + int(first_date.day != 1)
    last = last_date.to_period("M") - int(last_date.day != last_date.days_in_month)
    window = min(3, (last.ordinal - first.ordinal + 1) // 2)
    if window < 1:
        return run.answer("The dataset needs at least two complete months of sales to compare trends. Use a file with more history.")

    recent_start, prior_start = last - window + 1, last - 2 * window + 1
    date_expression = _normalized_date_expression(date_field, coverage)
    date_filter = _window(date_expression, prior_start.start_time.date(), last.end_time.date())
    scoped = f" AND {scope[2]}" if scope else ""
    month_cutoff = recent_start.start_time.date().isoformat()
    base = (
        f"SELECT CAST({group} AS VARCHAR) AS label, DATE_TRUNC('month', {date_expression}) AS month_start, "
        f"SUM({sales}) AS monthly_sales FROM dataset WHERE {date_filter}{scoped} "
        f"AND {group} IS NOT NULL AND {sales} IS NOT NULL GROUP BY 1, 2"
    )
    rows = run.query("Rank trends across comparable monthly windows", (
        f"WITH monthly AS ({base}), by_group AS (SELECT label, "
        f"SUM(monthly_sales) FILTER (WHERE month_start < DATE '{month_cutoff}') AS prior_sales, "
        f"SUM(monthly_sales) FILTER (WHERE month_start >= DATE '{month_cutoff}') AS recent_sales, "
        "COUNT(*) AS observed_months FROM monthly GROUP BY label) "
        "SELECT label, prior_sales, recent_sales, recent_sales - prior_sales AS growth "
        f"FROM by_group WHERE observed_months = {2 * window} ORDER BY growth DESC, label LIMIT 20"
    ))
    if not rows:
        return run.answer(f"No {dimension} has recorded sales in every month of both comparison windows. Supply the missing months or verified zero totals for a fair ranking.")
    ranking = [{"group": redact_pii(row["label"])[0], "prior_sales": round(float(row["prior_sales"]), 2),
                "recent_sales": round(float(row["recent_sales"]), 2), "sales_change": round(float(row["growth"]), 2)} for row in rows]
    leader = ranking[0]
    direction = "had the largest sales increase" if leader["sales_change"] > 0 else "had the strongest relative result"
    summary = (
        f"## Strongest {dimension} trend\n**{leader['group']}** {direction}, moving from **{leader['prior_sales']:,.2f}** to "
        f"**{leader['recent_sales']:,.2f}** (change **{leader['sales_change']:+,.2f}**). "
        f"The comparison uses {prior_start} through {recent_start - 1} and {recent_start} through {last}. "
        "The ranking measures the absolute change in sales and includes groups with sales recorded in every compared month."
    )
    if leader["sales_change"] <= 0:
        summary += " No eligible group increased its recorded sales."
    if coverage["undated_rows"]:
        summary += " Rows without a usable date were excluded."
    insights = [f"{entry['group']}: {entry['prior_sales']:,.2f} to {entry['recent_sales']:,.2f} in recorded sales ({entry['sales_change']:+,.2f})."
                for entry in ranking[1:3]]
    result = run.answer(summary, rows=ranking, insights=insights, actions=[
        f"Review {leader['group']} by product and region to see whether the change is concentrated. Check units, discounts, and returns where those fields are available before changing stock or promotion plans.",
    ])
    labels = ", ".join(_literal(row["label"]) for row in rows[:5])
    history = run.query("Build the monthly trend series", (
        f"WITH monthly AS ({base}) SELECT label, CAST(month_start AS VARCHAR) AS month, monthly_sales "
        f"FROM monthly WHERE label IN ({labels}) ORDER BY month_start, label"
    ))
    if history:
        result["charts"] = [{"title": f"Monthly sales trends by {dimension}", "subtitle": "Top groups by sales change", "span": "full", "data": [
            {"type": "scatter", "mode": "lines+markers", "name": redact_pii(row["label"])[0],
             "x": [point["month"] for point in history if point["label"] == row["label"]],
             "y": [float(point["monthly_sales"]) for point in history if point["label"] == row["label"]]}
            for row in rows[:5]
        ], "layout": {"xaxis": {"title": "Month"}, "yaxis": {"title": "Recorded sales"}}}]
    return result


def _deductions(run: DiagnosticRun, question: str, fields: DatasetFields, scope: tuple[str, str, str] | None, today: date) -> dict:
    amount = fields.pick("discountamount", "discountamt", "markdownamount", "discountvalue", "deductionamount", numeric=True)
    list_price = fields.pick("listunitprice", "listprice", "regularunitprice", "originalunitprice", "originalprice", numeric=True)
    net_price = fields.pick("netunitprice", "realizedunitprice", "actualunitprice", "saleunitprice", "sellingunitprice", "sellingprice", numeric=True)
    units = fields.pick("units", "unitssold", "quantity", "qty", "orderquantity", numeric=True)
    reason = fields.pick("discountreason", "discountreasoncode", "markdownreason", "markdownreasoncode", "deductionreason", "deductionreasoncode", "promotionreason", "promotioncode", "promocode")
    if not amount and not (list_price and net_price):
        return run.answer(
            "## Evidence needed for price deductions\nSales totals alone cannot establish whether a price was reduced or why it happened. "
            "Provide a **per-line discount amount** or both **list and realized unit prices**. Add quantities to calculate a total from unit prices, and a discount reason or promotion code to explain recorded deductions.",
            actions=["Ask pricing operations to export transaction-level price and promotion fields from the same order system, then compare deductions by product and recorded reason."],
        )
    expression = f"TRY_CAST({amount} AS DOUBLE)" if amount else f"(TRY_CAST({list_price} AS DOUBLE) - TRY_CAST({net_price} AS DOUBLE))"
    per_unit = not amount and not units
    if not amount and units:
        expression = f"CASE WHEN {units} > 0 THEN {expression} * {units} END"
    method = "The analysis uses recorded discount amounts." if amount else (
        "The analysis measures list price less realized price per unit. Without quantities, amounts cannot be combined into a weighted total."
        if per_unit else "The analysis multiplies the difference between list and realized unit prices by positive units."
    )
    filters = [scope[2]] if scope else []
    if _RELATIVE_PERIOD.search(question) or _NAMED_MONTH.search(question):
        date_field = fields.date_field()
        if not date_field:
            return run.answer("A transaction date is required to restrict the deduction analysis to the requested period.")
        coverage = _coverage(run, date_field)
        period = _period(question, coverage, today)
        if period is None:
            return run.answer("The file has no valid transaction dates for the requested deduction period.")
        filters.append(_window(_normalized_date_expression(date_field, coverage), period.start_time.date(), period.end_time.date()))
        method += f" The requested window is {period.start_time.date()} through {period.end_time.date()}; the file covers {coverage['earliest']} through {coverage['latest']}."
    elif re.search(r"\b(?:yesterday|today|last\s+\d+|20\d{2})\b", question, re.I):
        return run.answer("Use a named month and year or a calendar period such as last month or last quarter to date-filter deductions.")

    where = f" WHERE {' AND '.join(filters)}" if filters else ""
    base = f"SELECT {expression} AS reduction" + (f", NULLIF(TRIM(CAST({reason} AS VARCHAR)), '') AS recorded_reason" if reason else "") + f" FROM dataset{where}"
    aggregate = "AVG(reduction)" if per_unit else "SUM(reduction)"
    value_key = "average_deduction_per_unit" if per_unit else "total_deductions"
    totals = run.query("Measure recorded price deductions", (
        f"WITH prices AS ({base}) SELECT COUNT(*) AS evaluated_records, COUNT(reduction) AS priced_records, "
        f"COUNT(*) FILTER (WHERE reduction > 0) AS deducted_records, {aggregate} FILTER (WHERE reduction > 0) AS measured_value FROM prices"
    ))
    if not totals or not totals[0]["priced_records"]:
        return run.answer("No rows in the requested scope contain the price or discount fields needed for this calculation.")
    total = totals[0]
    if not total["deducted_records"]:
        return run.answer("No positive price deductions were observed in the rows with usable pricing data. Missing pricing values cannot confirm whether a deduction occurred.")
    headline = "Average observed deduction per unit" if per_unit else "Total positive deductions"
    summary = f"## Price deductions\n{headline} measured **{_money(total['measured_value'])}** across **{total['deducted_records']:,}** records with positive deductions. {method}"
    if total["priced_records"] < total["evaluated_records"]:
        summary += f" Pricing or quantity was unavailable for {total['evaluated_records'] - total['priced_records']:,} records."
    rows = [{"reason": "Overall", "deducted_records": total["deducted_records"], value_key: round(total["measured_value"], 2)}]
    if reason:
        reasons = run.query("Identify recorded deduction reasons", (
            f"WITH prices AS ({base}) SELECT recorded_reason, COUNT(*) AS deducted_records, {aggregate} AS measured_value "
            "FROM prices WHERE reduction > 0 GROUP BY recorded_reason ORDER BY deducted_records DESC, recorded_reason LIMIT 8"
        ))
        for entry in reasons:
            rows.append({"reason": redact_pii(entry["recorded_reason"] or "Unrecorded reason")[0], "deducted_records": entry["deducted_records"], value_key: round(entry["measured_value"], 2)})
        if reasons:
            summary += "\n\n## Recorded reasons\nThe verified table lists the most common recorded reasons and any unlabelled deductions among those groups. The codes document how deductions were recorded."
    else:
        summary += "\n\n## Reason evidence\nThis file does not identify why the prices were reduced. Add a discount reason, promotion code, or linked pricing event log to investigate the reason."
    return run.answer(summary, rows=rows, actions=[
        "Have pricing operations validate the leading reason codes against promotion rules and investigate deductions without a reason code.",
        "Before continuing or expanding a promotion, compare weekly units and contribution margin against a comparable group with the same product mix and availability.",
    ])


def run_business_diagnostic(parquet_path: str, question: str, columns: list, active_focus: str | None, *, today: date | None = None) -> dict:
    fields = DatasetFields([column for column in columns if isinstance(column, dict) and column.get("name") and not column.get("is_pii")])
    run = DiagnosticRun(parquet_path)
    try:
        scope = fields.matched_scope(question, active_focus)
    except ValueError as exc:
        return run.answer(str(exc))
    diagnose = {"deductions": _deductions, "trends": _sales_trends, "sales_priorities": _sales_priorities}.get(diagnostic_intent(question), _performance)
    result = diagnose(run, question, fields, scope, today or date.today())
    result["diagnostic_focus"] = scope[1] if scope else active_focus
    result["diagnostic_focus_column"] = scope[0] if scope else None
    return result
