import os
from datetime import datetime, timezone
from dotenv import load_dotenv
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, JSON, UniqueConstraint, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base, validates
from sqlalchemy import create_engine, Column, Integer, Float, String, Text, DateTime, JSON, Boolean
load_dotenv(override=True)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://aba_user:aba_pass@127.0.0.1:5433/aba_db",
).strip().strip('"').strip("'")

if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class SessionHistory(Base):
    __tablename__ = "session_history"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(128), index=True, nullable=False)
    dataset_id = Column(String(64), nullable=False)
    filename = Column(String(255), nullable=False)
    summary_profile = Column(JSON, nullable=False)
    executive_summary = Column(Text, nullable=True)
    archived_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    full_name = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), default="user", nullable=False)  # user | analyst | auditor | admin
    totp_secret = Column(String(64), nullable=True)
    mfa_enabled = Column(Boolean, default=False, nullable=False)
    backup_codes_hashes = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    @validates("role")
    def validate_role(self, _key: str, value: str) -> str:
        normalized = str(value).strip().lower()
        if normalized not in {"user", "analyst", "auditor", "admin"}:
            raise ValueError("Role must be user, analyst, auditor, or admin.")
        return normalized


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(128), unique=True, index=True, nullable=False)
    user_id = Column(Integer, index=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DatasetWorkspace(Base):
    __tablename__ = "dataset_workspaces"

    user_id = Column(Integer, primary_key=True)
    active_dataset_id = Column(String(64), nullable=True)


class Organization(Base):
    __tablename__ = "organizations"
    id = Column(String(36), primary_key=True)
    name = Column(String(100), nullable=False)


class OrganizationMember(Base):
    __tablename__ = "organization_members"
    organization_id = Column(String(36), primary_key=True)
    user_id = Column(Integer, primary_key=True)
    role = Column(String(16), nullable=False)


class OrganizationInvite(Base):
    __tablename__ = "organization_invites"
    digest = Column(String(64), primary_key=True)
    organization_id = Column(String(36), nullable=False)
    role = Column(String(16), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class OrganizationShare(Base):
    __tablename__ = "organization_shares"
    organization_id = Column(String(36), primary_key=True)
    kind = Column(String(16), primary_key=True)
    resource_id = Column(String(64), primary_key=True)
    shared_by = Column(Integer, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(String(36), primary_key=True)
    organization_id = Column(String(36), nullable=True, index=True)
    actor_id = Column(Integer, nullable=True)
    action = Column(String(64), nullable=False)
    resource_id = Column(String(128), nullable=True)
    details = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class EntraIdentity(Base):
    __tablename__ = "entra_identities"
    tenant_id = Column(String(36), primary_key=True)
    object_id = Column(String(36), primary_key=True)
    user_id = Column(Integer, nullable=False, unique=True)


class SignInFlow(Base):
    __tablename__ = "sign_in_flows"
    digest = Column(String(64), primary_key=True)
    payload = Column(JSON, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class DatasetVersionCounter(Base):
    __tablename__ = "dataset_version_counters"

    user_id = Column(Integer, primary_key=True)
    filename_key = Column(String(64), primary_key=True)
    last_version = Column(Integer, nullable=False)


class WorkspaceDataset(Base):
    __tablename__ = "workspace_datasets"
    __table_args__ = (UniqueConstraint("user_id", "filename_key", "version"),)

    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    filename_key = Column(String(64), nullable=False)
    filename = Column(String(255), nullable=False)
    version = Column(Integer, nullable=False)
    content_hash = Column(String(64), nullable=False)
    container_url = Column(Text, nullable=True)
    profile = Column(JSON, nullable=False)
    pii_columns = Column(JSON, nullable=False)
    upload_guardrail_checks = Column(JSON, nullable=False)
    formula_cells_sanitized = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    thread_id = Column(String(36), nullable=True, index=True)
    title = Column(String(500), nullable=False)
    status = Column(String(32), nullable=False, default="Completed")
    response = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
class AgentTrace(Base):
    __tablename__ = "agent_traces"

    id = Column(Integer, primary_key=True, index=True)
    trace_id = Column(String(64), unique=True, index=True, nullable=False)
    session_id = Column(String(128), index=True, nullable=False)
    user_email = Column(String(255), nullable=True)
    dataset_name = Column(String(255), nullable=True)
    question_redacted = Column(Text, nullable=False)
    intent_mode = Column(String(64), nullable=True)
    active_provider = Column(String(64), nullable=True)
    status = Column(String(32), default="completed")  # completed | blocked | error
    guardrail_blocked = Column(Boolean, default=False)
    guardrail_reason = Column(Text, nullable=True)
    faithfulness_pct = Column(Float, nullable=True)
    ml_mape_pct = Column(Float, nullable=True)
    total_input_tokens = Column(Integer, default=0)
    total_output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    total_cost_usd = Column(Float, default=0.0)
    total_latency_ms = Column(Integer, default=0)
    execution_steps = Column(JSON, default=list)
    guardrail_checks = Column(JSON, default=dict)
    langfuse_synced = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AssuranceRecord(Base):
    __tablename__ = "assurance_records"

    id = Column(String(36), primary_key=True, index=True)
    report_id = Column(String(36), unique=True, index=True, nullable=False)
    trace_id = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(Integer, index=True, nullable=False)
    session_id = Column(String(128), index=True, nullable=False)
    dataset_name = Column(String(255), nullable=True)
    execution_status = Column(String(32), index=True, nullable=False)
    evidence = Column(JSON, nullable=False)
    integrity_sha256 = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class LLMCallLog(Base):
    __tablename__ = "llm_call_logs"

    id = Column(Integer, primary_key=True, index=True)
    trace_id = Column(String(64), index=True, nullable=False)
    call_name = Column(String(64), nullable=False)  # sql_agent | writer_agent | fallback
    provider = Column(String(64), nullable=False)
    model_name = Column(String(128), nullable=False)
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)
    latency_ms = Column(Integer, default=0)
    status = Column(String(32), default="success")  # success | error
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SystemConfig(Base):
    __tablename__ = "system_config"

    key = Column(String(64), primary_key=True)
    value = Column(String(255), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        if "thread_id" not in {column["name"] for column in inspect(connection).get_columns("conversations")}:
            connection.execute(text("ALTER TABLE conversations ADD COLUMN thread_id VARCHAR(36)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_conversations_thread_id ON conversations (thread_id)"))
