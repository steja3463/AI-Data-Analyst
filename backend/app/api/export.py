import json
import hashlib
import hmac
from io import BytesIO
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.app.core.database import AssuranceRecord, SessionLocal
from backend.app.core.security import get_current_user
from backend.app.core.team_access import audit, can_read_report
from backend.app.services.reporting import analysis_report, assurance_report, render_csv, render_docx, render_html, render_pdf, safe_filename, spreadsheet_safe

router = APIRouter(prefix="/api/export", tags=["Export"])


class ExportPayload(BaseModel):
    filename: str = "analysis_report"
    trace_id: str | None = None
    dataset_metadata: dict[str, Any] = Field(default_factory=dict)
    active_focus: str | None = None
    question: str | None = None
    business_context: str | None = None
    reporting_period: str | None = None
    intent_mode: str | None = None
    active_provider: str | None = None
    execution_steps: list[dict[str, Any]] = Field(default_factory=list)
    sql_executed: str | None = None
    executive_summary: str = ""
    key_insights: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    verified_table: list[dict[str, Any]] = Field(default_factory=list)
    kpis: list[dict[str, Any]] = Field(default_factory=list)
    charts: list[dict[str, Any]] = Field(default_factory=list)
    verification_badges: dict[str, Any] = Field(default_factory=dict)


def _report(payload: ExportPayload, user: dict[str, Any]) -> dict[str, Any]:
    if payload.trace_id:
        db = SessionLocal()
        try:
            record = db.query(AssuranceRecord).filter(
                AssuranceRecord.trace_id == payload.trace_id,
            ).first()
            if not record or (record.user_id != user["user_id"] and not can_read_report(db, user["user_id"], record.trace_id)):
                raise HTTPException(status_code=404, detail="Analysis trace not found for this account.")
            canonical = json.dumps(record.evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(digest, record.integrity_sha256):
                raise HTTPException(status_code=409, detail="Analysis evidence integrity verification failed.")
            return assurance_report({**record.evidence, "integrity_sha256": record.integrity_sha256}, record.report_id, record.created_at, record.dataset_name)
        finally:
            db.close()
    return analysis_report(payload)


def _download(content: bytes, filename: str, media_type: str):
    return StreamingResponse(BytesIO(content), media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"})


@router.post("/{format}")
def export_report(format: str, payload: ExportPayload, current_user: dict = Depends(get_current_user)):
    if format not in {"pdf", "docx", "csv", "json", "excel", "html"}:
        raise HTTPException(status_code=404, detail="Unsupported report format.")
    report = _report(payload, current_user)
    with SessionLocal() as db:
        audit(db, current_user["user_id"], "report.export_requested", payload.trace_id, format=format)
        from backend.app.core.database import OrganizationShare, OrganizationMember
        teams = db.query(OrganizationShare.organization_id).join(
            OrganizationMember, OrganizationMember.organization_id == OrganizationShare.organization_id,
        ).filter(OrganizationShare.kind == "report", OrganizationShare.resource_id == payload.trace_id,
                 OrganizationMember.user_id == current_user["user_id"]).all()
        for (team,) in teams:
            audit(db, current_user["user_id"], "report.export_requested", payload.trace_id, team, format=format)
        db.commit()
    stem = (report.get("report_id") or payload.filename).replace("/", "_").replace("\\", "_")
    if format == "pdf":
        return _download(render_pdf(report), safe_filename(stem, "pdf"), "application/pdf")
    if format == "docx":
        return _download(render_docx(report), safe_filename(stem, "docx"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if format == "csv":
        return _download(render_csv(report), safe_filename(stem, "csv"), "text/csv; charset=utf-8")
    if format == "json":
        body = json.dumps(report, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        return _download(body, safe_filename(stem, "json"), "application/json")
    if format == "html":
        return _download(render_html(report), safe_filename(stem, "html"), "text/html; charset=utf-8")

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        sections = [{"Section": key, "Content": spreadsheet_safe(json.dumps(value, ensure_ascii=False, default=str) if isinstance(value, (dict, list)) else str(value))} for key, value in report.items() if key != "result_rows"]
        pd.DataFrame(sections).to_excel(writer, sheet_name="Report", index=False)
        if report.get("result_rows"):
            pd.DataFrame(spreadsheet_safe(report["result_rows"])).to_excel(writer, sheet_name="Recorded Results", index=False)
        kpis = report.get("kpis") or []
        if kpis:
            pd.DataFrame(spreadsheet_safe(kpis)).to_excel(writer, sheet_name="KPIs", index=False)
    return _download(buffer.getvalue(), safe_filename(stem, "xlsx"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
