"""Report live database and model failure categories without displaying credentials."""

import glob
import json
import os
import re
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urlsplit


def classify(value):
    error = (value or "").lower()
    for signal in (
        "api_key_invalid", "api_key_expired", "api_key_service_blocked",
        "unauthenticated", "certificate_verify_failed", "connection refused",
        "name or service not known",
    ):
        if signal in error:
            return signal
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

try:
    roots = [os.getenv("APP_PATH", ""), "/home/site/wwwroot", *glob.glob("/tmp/*")]
    app_root = next(root for root in roots if root and (Path(root) / "backend/app/core/llm_provider.py").is_file())
    sys.path.insert(0, app_root)
    from backend.app.core.llm_provider import _build_provider

    def probe_provider(name):
        try:
            if name == "ollama":
                url = urlsplit(os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434"))
                with socket.create_connection((url.hostname, url.port or 11434), timeout=4):
                    return "port reachable"
            provider = _build_provider(name)
            if provider is None:
                return "missing or placeholder configuration"
            provider.invoke("Reply with the single word OK.")
            return "accepted synthetic prompt"
        except Exception as exc:
            return {"type": type(exc).__name__, "category": classify(str(exc))}

    pool = ThreadPoolExecutor(max_workers=3)
    futures = {name: pool.submit(probe_provider, name) for name in settings}
    wait(futures.values(), timeout=45)
    report["live_provider_probes"] = {
        name: future.result() if future.done() else "timed out waiting for response"
        for name, future in futures.items()
    }
    pool.shutdown(wait=False, cancel_futures=True)
except Exception as exc:
    report["provider_probe_error"] = {"type": type(exc).__name__, "category": classify(str(exc))}
print(json.dumps(report))
