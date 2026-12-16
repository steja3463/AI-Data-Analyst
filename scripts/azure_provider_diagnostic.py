"""Report live database and model failure categories without displaying credentials."""

import glob
import json
import os
import re
import sys
from urllib.parse import urlsplit


def classify(value):
    error = (value or "").lower()
    codes = re.findall(r"\b(400|401|403|404|408|429|500|502|503|504)\b", error)
    if codes:
        return f"HTTP {codes[0]}"
    for label, patterns in (
        ("certificate verification", ("certificate_verify_failed", "certificate verify failed")),
        ("authentication", ("api key", "unauthorized", "authentication", "password")),
        ("network or timeout", ("connect", "timed out", "dns", "name or service", "timeout")),
        ("invalid structured output", ("validation error", "valid json", "schema")),
        ("model or endpoint unavailable", ("not found", "not supported", "unavailable")),
    ):
        if any(pattern in error for pattern in patterns):
            return label
    return "other error" if error else "none"


settings = {
    "tcs": ("TCS_LLM_BASE_URL", "TCS_LLM_MODEL", "TCS_LLM_API_KEY"),
    "gemini": ("GEMINI_MODEL", "GEMINI_API_KEY"),
    "ollama": ("LOCAL_LLM_BASE_URL", "LOCAL_LLM_MODEL"),
}
report = {"settings_present": {
    provider: {key: bool(os.getenv(key, "").strip()) for key in keys}
    for provider, keys in settings.items()
}}
try:
    report["ollama_uses_loopback"] = urlsplit(
        os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434")
    ).hostname in {"127.0.0.1", "localhost", "::1"}
except ValueError:
    report["ollama_uses_loopback"] = None
for key in ("LLM_PRIMARY", "LLM_FALLBACKS", "PRIVACY_MODE"):
    allowed = {"tcs", "gemini", "ollama", "standard", "strict_local", "enterprise_only"}
    report[key] = [
        item.strip() if item.strip() in allowed else "unrecognized"
        for item in os.getenv(key, "").split(",") if item.strip()
    ]

try:
    sys.path.extend(glob.glob("/tmp/*/antenv/lib/python*/site-packages"))
    sys.path.extend(glob.glob("/home/site/wwwroot/antenv/lib/python*/site-packages"))
    import psycopg2

    dsn = os.environ["DATABASE_URL"].strip().strip('"').strip("'")
    dsn = dsn.replace("postgresql+psycopg2://", "postgresql://", 1)
    with psycopg2.connect(dsn, connect_timeout=5) as db:
        with db.cursor() as cur:
            cur.execute("SELECT 1")
            report["postgresql"] = "connected"
            cur.execute("""
                SELECT DISTINCT ON (provider) provider, status, error_message, created_at
                FROM llm_call_logs
                WHERE call_name = 'sql_agent'
                ORDER BY provider, id DESC
            """)
            report["latest_sql_provider_calls"] = {
                provider: {
                    "status": status,
                    "category": classify(error),
                    "logged_at": str(created),
                }
                for provider, status, error, created in cur.fetchall()
                if provider in settings
            }
except Exception as exc:
    report["database_probe_error"] = {"type": type(exc).__name__, "category": classify(str(exc))}
print(json.dumps(report))
