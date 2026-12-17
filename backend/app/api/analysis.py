import math
import time
from typing import Any, Dict, Optional
from uuid import UUID

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from agents.graph import analyst_graph
from agents.nodes.dashboard_agent import build_dynamic_dashboard
from agents.nodes.local_analysis import previous_product_group
from backend.app.api.conversations import load_thread_context, save_thread_turn
from backend.app.core.observability import (
    is_kill_switch_active,
    persist_trace_and_sync_langfuse,
    start_trace_context,
)
from backend.app.core.session_store import session_manager
from backend.app.core.team_access import require_analysis_access
from backend.app.services.dataset_storage import dataset_snapshot
from backend.app.services.analysis_evidence import build_analysis_evidence
from backend.app.core.security import get_current_user
from backend.app.core.guardrails import redact_pii
from backend.app.core.trust_assurance import build_assurance_evidence, persist_assurance_record
from backend.app.core.evaluation import evaluate_analysis

router = APIRouter(prefix="/api/analysis", tags=["Analysis"])


class AskRequest(BaseModel):
    question: str
    thread_id: UUID | None = None
    dataset_id: str | None = None


class DashboardFilterRequest(BaseModel):
    dataset_id: str | None = None
    filters: Dict[str, str] = {}
    selected_metric: Optional[str] = None
    active_focus: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    granularity: str = "M"


def _json_safe(value: Any) -> Any:
    """Recursively converts NaN/Inf floats into None so FastAPI JSON encoding never fails."""
    if isinstance(value, (float, np.floating)):
        fval = float(value)
        return None if (math.isnan(fval) or math.isinf(fval)) else fval
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


@router.post("/ask")
def ask_analyst(
    payload: AskRequest,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    if x_session_id != current_user["session_id"]:
        raise HTTPException(status_code=403, detail="This dataset session does not belong to the authenticated user session.")
    active = session_manager.get_active_dataset(current_user["user_id"], payload.dataset_id)
    if not active:
        if payload.dataset_id:
            raise HTTPException(status_code=404, detail="This dataset version is unavailable in your workspace.")
        raise HTTPException(status_code=400, detail="Please upload a dataset first.")
    trace_id = start_trace_context()
    if active.get("user_id") is not None:
        require_analysis_access(current_user["user_id"], active["dataset_id"])
    t_start = time.perf_counter()
    question_redacted = redact_pii(payload.question)[0]
    if is_kill_switch_active():
        blocked_state = {
            "question": question_redacted,
            "guardrail_blocked": True,
            "guardrail_reason": "AI Monitor Kill Switch is currently active. All AI requests are paused by Admin.",
            "active_provider": "kill_switch",
            "governance_checks": {"AI_KILL_SWITCH": "BLOCKED"},
            "verification_badges": {
                "guardrail_checks": {
                    **(active.get("upload_guardrail_checks") or {}),
                    "AI_KILL_SWITCH": "BLOCKED",
                },
                "upload_guardrail_evidence": {"formula_cells_sanitized": active.get("formula_cells_sanitized", 0)},
            },
            "execution_steps": [{"step": "AI Kill Switch", "status": "blocked", "duration_ms": 0, "detail": "Administrator policy paused analysis execution."}],
            "narrative": {"executive_summary": "Analysis was blocked by the active AI Kill Switch.", "key_insights": [], "recommendations": [], "follow_up_questions": []},
        }
        safe_dataset_name = redact_pii(str(active.get("filename") or ""))[0]
        persist_trace_and_sync_langfuse(trace_id, x_session_id, None, safe_dataset_name, question_redacted, blocked_state, 0)
        evidence = build_assurance_evidence(trace_id, current_user["user_id"], x_session_id, blocked_state, active.get("filename"), "blocked")
        evidence["safety"]["controls"].append({"guardrail_id": "POLICY", "name": "AI Kill Switch", "status": "BLOCKED", "result": "Analysis execution was paused by the persisted administrator setting.", "evidence": {"source": "system_config.ai_kill_switch"}})
        persist_assurance_record(current_user["user_id"], x_session_id, active.get("filename"), "blocked", evidence)
        raise HTTPException(status_code=503, detail=blocked_state["guardrail_reason"])
    thread_id = str(payload.thread_id) if payload.thread_id else None
    if thread_id:
        turns = load_thread_context(current_user["user_id"], thread_id, active["dataset_id"], active.get("content_hash"))
        history = [
            message for turn in turns for message in (
                {"role": "user", "content": turn.get("question") or ""},
                {"role": "assistant", "content": (turn.get("narrative") or {}).get("executive_summary", "")},
            )
        ]
        successful = [turn for turn in turns if (turn.get("verification_badges") or {}).get("sql_valid") is not False]
        previous = successful[-1] if successful else {}
        previous_sql = next((turn["sql_executed"] for turn in reversed(successful)
                             if turn.get("sql_executed") and not turn["sql_executed"].startswith("--")), "")
        context = {
            "conversation_history": history,
            "active_focus": previous.get("active_focus"),
            "prev_sql": previous_sql,
            "previous_products": previous_product_group(previous.get("verified_table") or []),
        }
    else:
        transient = session_manager.transient_context(x_session_id, active["dataset_id"])
        context = {
            "conversation_history": transient.setdefault("conversation_history", []),
            "active_focus": transient.get("focus"),
            "prev_sql": transient.get("last_sql", ""),
            "previous_products": transient.get("previous_products", {}),
        }

    initial_state = {
        "session_id": x_session_id,
        "question": payload.question,
        "profile": active["profile"],
        **context,
        "sql_query": "",
        "sql_error": None,
        "query_results": {},
        "retry_count": 0,
        "charts": [],
        "narrative": None,
    }

    try:
        with dataset_snapshot(active) as parquet_path:
            final_state = analyst_graph.invoke({**initial_state, "parquet_path": parquet_path})
    except Exception:
        # Persist a redacted failure record without changing the existing API error behavior.
        total_ms = int((time.perf_counter() - t_start) * 1000)
        failed_state = {
            "question": question_redacted,
            "execution_error": True,
            "governance_checks": {"AI_KILL_SWITCH": "PASSED"},
            "active_provider": None,
            "verification_badges": {
                "guardrail_checks": {**(active.get("upload_guardrail_checks") or {}), "GRAPH_EXECUTION": "ERROR"},
                "upload_guardrail_evidence": {"formula_cells_sanitized": active.get("formula_cells_sanitized", 0)},
            },
            "execution_steps": [{"step": "LangGraph execution", "status": "warning", "duration_ms": total_ms, "detail": "Graph execution failed; internal exception details are intentionally omitted."}],
            "narrative": {},
        }
        safe_dataset_name = redact_pii(str(active.get("filename") or ""))[0]
        persist_trace_and_sync_langfuse(trace_id, x_session_id, None, safe_dataset_name, question_redacted, failed_state, total_ms)
        evidence = build_assurance_evidence(trace_id, current_user["user_id"], x_session_id, failed_state, active.get("filename"), "error")
        persist_assurance_record(current_user["user_id"], x_session_id, active.get("filename"), "error", evidence)
        raise
    badges = final_state.setdefault("verification_badges", {})
    guardrail_checks = badges.setdefault("guardrail_checks", {})
    guardrail_checks.update(active.get("upload_guardrail_checks", {}))
    badges["upload_guardrail_evidence"] = {
        "formula_cells_sanitized": active.get("formula_cells_sanitized", 0),
    }
    final_state["governance_checks"] = {"AI_KILL_SWITCH": "PASSED"}
    execution_status = "blocked" if final_state.get("guardrail_blocked") else "error" if final_state.get("sql_error") else "completed"
    try:
        final_state["trust_evaluator"] = evaluate_analysis(final_state)
    except Exception as exc:
        # Evaluator failures must be visible in the assurance record without breaking analysis.
        final_state["trust_evaluator"] = {
            "status": "NOT_EVALUATED",
            "reason": f"Evaluator failed safely ({type(exc).__name__}).",
            "metrics": [],
        }
    total_ms = int((time.perf_counter() - t_start) * 1000)
    persist_trace_and_sync_langfuse(
        trace_id=trace_id,
        session_id=x_session_id,
        user_email=None,
        dataset_name=redact_pii(str(active.get("filename") or ""))[0],
        question_redacted=redact_pii(str(final_state.get("question", payload.question)))[0],
        final_state=final_state,
        total_latency_ms=total_ms,
    )
    evidence = build_assurance_evidence(
        trace_id, current_user["user_id"], x_session_id, final_state,
        active.get("filename"), execution_status,
    )
    persist_assurance_record(current_user["user_id"], x_session_id, active.get("filename"), execution_status, evidence)

    suppress_analytics = bool(final_state.get("guardrail_blocked") or final_state.get("response_refused"))
    query_results = final_state.get("query_results") or {}
    if not suppress_analytics and not thread_id:
        if query_results.get("success"):
            transient["previous_products"] = previous_product_group(query_results.get("rows") or [])
            if final_state.get("sql_query") and not str(final_state["sql_query"]).startswith("--"):
                transient["last_sql"] = final_state["sql_query"]
        transient["focus"] = final_state.get("active_focus")
        transient["last_narrative"] = final_state.get("narrative")
        transient["conversation_history"].append({"role": "user", "content": final_state["question"]})
        transient["conversation_history"].append({
            "role": "assistant",
            "content": (final_state.get("narrative") or {}).get("executive_summary", ""),
        })

    overview = final_state.get("overview_data") or {}
    dataset_profile = active.get("profile") or {}
    response_payload = {
        "trace_id": trace_id,
        "guardrail_blocked": bool(final_state.get("guardrail_blocked")),
        "response_refused": bool(final_state.get("response_refused")),
        "question": redact_pii(str(final_state.get("question", payload.question)))[0],
        "dataset_id": active["dataset_id"],
        "dataset_name": redact_pii(str(active.get("filename") or ""))[0],
        "dataset_version": active.get("version"),
        "analysis_evidence": None if suppress_analytics or final_state.get("sql_error") else build_analysis_evidence(active, final_state),
        "dataset_metadata": {
            key: dataset_profile[key]
            for key in ("row_count", "column_count", "columns", "dtypes")
            if isinstance(dataset_profile, dict) and key in dataset_profile
        },
        "active_focus": final_state.get("active_focus"),
        "narrative": final_state.get("narrative"),
        "charts": [] if suppress_analytics else final_state.get("charts", []),
        "verified_table": [] if suppress_analytics else final_state.get("query_results", {}).get("rows", []),
        "sql_executed": None if suppress_analytics else final_state.get("sql_query"),
        "intent_mode": final_state.get("intent_mode"),
        "active_provider": final_state.get("active_provider"),
        "kpis": [] if suppress_analytics or final_state.get("sql_error") else overview.get("kpis", []),
        "top_performers": [] if suppress_analytics or final_state.get("sql_error") else overview.get("top_performers", []),
        "dashboard": None if suppress_analytics else final_state.get("dashboard"),
        "ml_forecast": None if suppress_analytics else final_state.get("ml_forecast"),
        "diagnostic_evidence": {} if suppress_analytics else final_state.get("diagnostic_evidence") or {},
        "execution_steps": final_state.get("execution_steps", []),
        "verification_badges": final_state.get("verification_badges", {}),
    }
    response_payload = _json_safe(response_payload)
    if thread_id:
        response_payload["saved_turn_id"] = save_thread_turn(
            current_user["user_id"], thread_id, response_payload, active.get("content_hash"),
        )
    return response_payload


@router.post("/dashboard/filter")
def filter_dashboard(
    req: DashboardFilterRequest,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    if x_session_id != current_user["session_id"]:
        raise HTTPException(status_code=403, detail="This dataset session does not belong to the authenticated user session.")
    active = session_manager.get_active_dataset(current_user["user_id"], req.dataset_id)
    if not active:
        if req.dataset_id:
            raise HTTPException(status_code=404, detail="This dataset version is unavailable in your workspace.")
        raise HTTPException(status_code=400, detail="Please upload a dataset first.")
    if is_kill_switch_active():
        raise HTTPException(
            status_code=503,
            detail="AI Monitor Kill Switch is currently active. All AI requests are paused by Admin.",
        )

    if active.get("user_id") is not None:
        require_analysis_access(current_user["user_id"], active["dataset_id"])
    with dataset_snapshot(active) as parquet_path:
        dashboard = build_dynamic_dashboard(
            parquet_path=parquet_path, active_focus=req.active_focus, filters=req.filters,
            selected_metric=req.selected_metric, date_from=req.date_from, date_to=req.date_to,
            granularity=req.granularity,
        )
    return _json_safe({"dashboard": dashboard})
