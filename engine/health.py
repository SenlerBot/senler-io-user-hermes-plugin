"""Read a single profile's usage. Never return credentials, provider payloads or error text."""
import math
from pathlib import Path

PROVIDER = "openai-codex"
PLANS = {"free", "go", "plus", "pro", "business", "team", "enterprise", "edu"}
WINDOWS = {"Session": 300, "Weekly": 10080}


def public_usage(snapshot):
    if not snapshot or snapshot.provider != PROVIDER:
        return {"state": "unavailable"}
    windows = {}
    for window in snapshot.windows:
        minutes = WINDOWS.get(window.label)
        used = window.used_percent
        if (not minutes or getattr(window, "scope", "account") != "account"
                or type(used) not in (int, float) or not math.isfinite(used) or not 0 <= used <= 100):
            continue
        item = {"minutes": minutes, "usedPercent": used}
        if window.reset_at is not None:
            item["resetAt"] = int(window.reset_at.timestamp() * 1000)
        windows[minutes] = item
    if not windows:
        return {"state": "unavailable"}
    result = {"state": "ready", "windows": [windows[key] for key in sorted(windows)]}
    plan = str(snapshot.plan or "").lower()
    if plan in PLANS:
        result["plan"] = plan
    return result


def read_usage(home):
    # asyncio.to_thread propagates the gateway profile's context. A different
    # active profile must never supply an account for this connection.
    from hermes_constants import get_hermes_home
    from hermes_cli.config import load_config_readonly
    if Path(get_hermes_home()).resolve() != Path(home).resolve():
        return {"state": "unavailable"}
    config = load_config_readonly()
    if config.get("model", {}).get("provider") != PROVIDER:
        return {"state": "unsupported"}
    if config.get("senler_engine", {}).get("share_usage", True) is not True:
        return {"state": "private"}

    from agent.account_usage import fetch_account_usage
    from agent.auxiliary_client import _codex_base_url_override, _read_codex_singleton_token
    from agent.credential_pool import PooledCredential
    from hermes_cli.auth import read_credential_pool
    from hermes_cli.auth_codex import _codex_pool_route_base_url
    from hermes_cli.auth_constants import DEFAULT_CODEX_BASE_URL

    # Selecting from a rotating pool advances it. A gauge must not select,
    # refresh or combine logins, and must use the same host as hermes_step.
    rows = read_credential_pool(PROVIDER)
    if len(rows) > 1:
        return {"state": "multiple"}
    entry = PooledCredential.from_dict(PROVIDER, rows[0]) if rows else None
    url = _codex_base_url_override() or (
        _codex_pool_route_base_url(entry.runtime_base_url) if entry else DEFAULT_CODEX_BASE_URL)
    if url.rstrip("/") != DEFAULT_CODEX_BASE_URL:
        return {"state": "unsupported"}
    key = entry.runtime_api_key if entry else _read_codex_singleton_token()
    if not key or not key.strip():
        return {"state": "unavailable"}
    errors = []
    snapshot = fetch_account_usage(PROVIDER, api_key=key, base_url=DEFAULT_CODEX_BASE_URL,
                                   read_only=True, on_error=errors.append)
    if any(getattr(getattr(error, "response", None), "status_code", None) == 401 for error in errors):
        return {"state": "unauthorized"}
    return public_usage(snapshot)
