from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select

from backend.app.core.database import AuditEvent, OrganizationMember, OrganizationShare, SessionLocal, WorkspaceDataset


TEAM_ROLES = {"admin", "analyst", "viewer"}


def audit(db, actor: int, action: str, resource: str | None = None, organization: str | None = None, **details):
    db.add(AuditEvent(id=str(uuid4()), actor_id=actor, action=action, resource_id=resource,
                      organization_id=organization, details=details))


def membership(db, organization_id: str, user_id: int, roles=None):
    member = db.get(OrganizationMember, (organization_id, user_id))
    if member is None:
        raise HTTPException(404, "Organization unavailable.")
    if roles and member.role not in roles:
        raise HTTPException(403, "Your team role does not permit this action.")
    return member


def shared_ids(user_id: int, kind: str, roles=TEAM_ROLES):
    return select(OrganizationShare.resource_id).join(
        OrganizationMember, OrganizationMember.organization_id == OrganizationShare.organization_id,
    ).where(OrganizationMember.user_id == user_id, OrganizationMember.role.in_(roles), OrganizationShare.kind == kind)


def dataset_query(db, user_id: int):
    return db.query(WorkspaceDataset).filter(or_(
        WorkspaceDataset.user_id == user_id, WorkspaceDataset.id.in_(shared_ids(user_id, "dataset")),
    ))


def require_analysis_access(user_id: int, dataset_id: str):
    with SessionLocal() as db:
        row = db.query(WorkspaceDataset).filter(WorkspaceDataset.id == dataset_id).first()
        if row is None:
            raise HTTPException(404, "Dataset version unavailable.")
        if row.user_id != user_id:
            allowed = db.query(OrganizationShare).join(
                OrganizationMember, OrganizationMember.organization_id == OrganizationShare.organization_id,
            ).filter(OrganizationShare.kind == "dataset", OrganizationShare.resource_id == dataset_id,
                     OrganizationMember.user_id == user_id, OrganizationMember.role.in_(("admin", "analyst"))).first()
            if allowed is None:
                raise HTTPException(403, "An Analyst or Admin team role is required to analyze a shared dataset.")
            audit(db, user_id, "dataset.analyzed", dataset_id, allowed.organization_id)
            db.commit()


def can_read_report(db, user_id: int, trace_id: str):
    return db.query(OrganizationShare).join(
        OrganizationMember, OrganizationMember.organization_id == OrganizationShare.organization_id,
    ).filter(OrganizationShare.kind == "report", OrganizationShare.resource_id == trace_id,
             OrganizationMember.user_id == user_id).first() is not None
