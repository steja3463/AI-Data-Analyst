from datetime import datetime, timedelta, timezone
from hashlib import sha256
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import update

from backend.app.core.database import (
    AuditEvent, AssuranceRecord, Organization, OrganizationInvite, OrganizationMember,
    OrganizationShare, SessionLocal, User, WorkspaceDataset,
)
from backend.app.core.security import get_current_user
from backend.app.core.team_access import audit, membership


router = APIRouter(prefix="/api/teams", tags=["Team workspaces"])
TeamRole = Literal["admin", "analyst", "viewer"]


class CreateTeam(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class SetRole(BaseModel):
    role: TeamRole


class JoinTeam(BaseModel):
    code: str = Field(min_length=20, max_length=100)


class ShareResource(BaseModel):
    kind: Literal["dataset", "report"]
    resource_id: str = Field(min_length=1, max_length=64)


def lock_team(db, team: str):
    if not db.execute(update(Organization).where(Organization.id == team).values(name=Organization.name)).rowcount:
        raise HTTPException(404, "Organization unavailable.")


@router.get("")
def list_teams(user=Depends(get_current_user)):
    with SessionLocal() as db:
        return [{"id": org.id, "name": org.name, "role": member.role} for org, member in db.query(
            Organization, OrganizationMember,
        ).join(OrganizationMember, OrganizationMember.organization_id == Organization.id).filter(
            OrganizationMember.user_id == user["user_id"],
        ).order_by(Organization.name).all()]


@router.post("", status_code=201)
def create_team(payload: CreateTeam, user=Depends(get_current_user)):
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(422, "Enter a team name.")
    with SessionLocal() as db:
        org = Organization(id=str(uuid4()), name=name)
        db.add(org)
        db.add(OrganizationMember(organization_id=org.id, user_id=user["user_id"], role="admin"))
        audit(db, user["user_id"], "organization.created", org.id, org.id)
        db.commit()
        return {"id": org.id, "name": name, "role": "admin"}


@router.get("/activity")
def personal_activity(user=Depends(get_current_user)):
    with SessionLocal() as db:
        records = db.query(AuditEvent).filter_by(actor_id=user["user_id"]).order_by(AuditEvent.created_at.desc()).limit(200).all()
        return [{"id": row.id, "action": row.action, "resource": row.resource_id,
                 "created_at": row.created_at.isoformat(), "details": row.details} for row in records]


@router.post("/join")
def join_team(payload: JoinTeam, user=Depends(get_current_user)):
    digest = sha256(payload.code.encode()).hexdigest()
    with SessionLocal() as db:
        invite = db.get(OrganizationInvite, digest)
        if invite is None:
            raise HTTPException(400, "Invitation is invalid or expired.")
        lock_team(db, invite.organization_id)
        db.expire_all()
        invite = db.get(OrganizationInvite, digest)
        if invite is None:
            raise HTTPException(400, "Invitation is invalid or expired.")
        expires = invite.expires_at.replace(tzinfo=timezone.utc)
        if expires <= datetime.now(timezone.utc):
            raise HTTPException(400, "Invitation is invalid or expired.")
        team = invite.organization_id
        existing = db.get(OrganizationMember, (team, user["user_id"]))
        if existing is not None:
            raise HTTPException(409, "You already belong to this organization.")
        db.add(OrganizationMember(organization_id=team, user_id=user["user_id"], role=invite.role))
        audit(db, user["user_id"], "membership.joined", str(user["user_id"]), team, role=invite.role)
        db.delete(invite)
        db.commit()
        return {"joined": team}


@router.get("/{team_id}")
def team_detail(team_id: UUID, user=Depends(get_current_user)):
    team = str(team_id)
    with SessionLocal() as db:
        member = membership(db, team, user["user_id"])
        members = db.query(OrganizationMember, User).join(User, User.id == OrganizationMember.user_id).filter(
            OrganizationMember.organization_id == team,
        ).all()
        shares = db.query(OrganizationShare).filter_by(organization_id=team).all()
        resources = []
        for share in shares:
            if share.kind == "dataset":
                row = db.get(WorkspaceDataset, share.resource_id)
                if row:
                    resources.append({"kind": "dataset", "id": row.id, "label": row.filename, "version": row.version})
            else:
                row = db.query(AssuranceRecord).filter_by(trace_id=share.resource_id).first()
                if row:
                    resources.append({"kind": "report", "id": row.trace_id, "label": row.dataset_name or "Analysis report"})
        return {
            "id": team, "role": member.role,
            "members": [{"id": account.id, "name": account.full_name, "role": entry.role} for entry, account in members],
            "shares": resources,
            "invites": [{"id": item.digest, "role": item.role, "expires": item.expires_at.isoformat()} for item in
                        db.query(OrganizationInvite).filter_by(organization_id=team).all()] if member.role == "admin" else [],
        }


@router.post("/{team_id}/invites", status_code=201)
def invite_member(team_id: UUID, payload: SetRole, user=Depends(get_current_user)):
    team = str(team_id)
    code = secrets.token_urlsafe(32)
    with SessionLocal() as db:
        lock_team(db, team)
        membership(db, team, user["user_id"], {"admin"})
        db.add(OrganizationInvite(digest=sha256(code.encode()).hexdigest(), organization_id=team,
                                  role=payload.role, expires_at=datetime.now(timezone.utc) + timedelta(days=2)))
        audit(db, user["user_id"], "invitation.created", organization=team, role=payload.role)
        db.commit()
        return {"code": code}


@router.delete("/{team_id}/invites/{digest}")
def revoke_invite(team_id: UUID, digest: str, user=Depends(get_current_user)):
    team = str(team_id)
    with SessionLocal() as db:
        lock_team(db, team)
        membership(db, team, user["user_id"], {"admin"})
        deleted = db.query(OrganizationInvite).filter_by(organization_id=team, digest=digest).delete()
        audit(db, user["user_id"], "invitation.revoked", organization=team)
        db.commit()
        return {"deleted": deleted}


def change_member(team: str, member_id: int, role: str | None, user: dict):
    with SessionLocal() as db:
        lock_team(db, team)
        membership(db, team, user["user_id"], {"admin"})
        target = membership(db, team, member_id)
        if target.role == "admin" and role != "admin" and db.query(OrganizationMember).filter_by(organization_id=team, role="admin").count() <= 1:
            raise HTTPException(409, "Keep at least one organization Admin.")
        before = target.role
        if role:
            target.role = role
        else:
            db.delete(target)
        audit(db, user["user_id"], "membership.changed" if role else "membership.removed",
              str(member_id), team, before=before, after=role)
        db.commit()
        return {"updated": member_id}


@router.patch("/{team_id}/members/{member_id}")
def update_member(team_id: UUID, member_id: int, payload: SetRole, user=Depends(get_current_user)):
    return change_member(str(team_id), member_id, payload.role, user)


@router.delete("/{team_id}/members/{member_id}")
def remove_member(team_id: UUID, member_id: int, user=Depends(get_current_user)):
    return change_member(str(team_id), member_id, None, user)


@router.post("/{team_id}/shares")
def share_resource(team_id: UUID, payload: ShareResource, user=Depends(get_current_user)):
    team = str(team_id)
    with SessionLocal() as db:
        lock_team(db, team)
        membership(db, team, user["user_id"], {"admin", "analyst"})
        model = WorkspaceDataset if payload.kind == "dataset" else AssuranceRecord
        field = model.id if payload.kind == "dataset" else model.trace_id
        if not db.query(model).filter(field == payload.resource_id, model.user_id == user["user_id"]).first():
            raise HTTPException(404, "Owned resource unavailable.")
        key = (team, payload.kind, payload.resource_id)
        if db.get(OrganizationShare, key) is None:
            db.add(OrganizationShare(organization_id=team, kind=payload.kind, resource_id=payload.resource_id, shared_by=user["user_id"]))
            audit(db, user["user_id"], "resource.shared", payload.resource_id, team, kind=payload.kind)
        db.commit()
        return {"shared": payload.resource_id}


@router.delete("/{team_id}/shares/{kind}/{resource_id}")
def unshare_resource(team_id: UUID, kind: Literal["dataset", "report"], resource_id: str, user=Depends(get_current_user)):
    team = str(team_id)
    with SessionLocal() as db:
        lock_team(db, team)
        member = membership(db, team, user["user_id"])
        share = db.get(OrganizationShare, (team, kind, resource_id))
        if share is None:
            raise HTTPException(404, "Shared resource unavailable.")
        if member.role != "admin" and share.shared_by != user["user_id"]:
            raise HTTPException(403, "Only an Admin or the sharing owner can revoke access.")
        db.delete(share)
        audit(db, user["user_id"], "resource.unshared", resource_id, team, kind=kind)
        db.commit()
        return {"removed": resource_id}


@router.get("/{team_id}/audit")
def audit_log(team_id: UUID, user=Depends(get_current_user)):
    team = str(team_id)
    with SessionLocal() as db:
        membership(db, team, user["user_id"], {"admin"})
        records = db.query(AuditEvent).filter_by(organization_id=team).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(200).all()
        return [{"id": row.id, "actor_id": row.actor_id, "action": row.action, "resource": row.resource_id,
                 "details": row.details, "created_at": row.created_at.isoformat()} for row in records]
