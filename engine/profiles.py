"""The local profile is the sole authority for models, credentials and endpoints."""
import hashlib
import re

# One step owns the whole deadline. The SDK must not time out a quiet stream first.
MODEL_TIMEOUT_SECONDS = 120
CODEX_MODELS = ("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra")
LOCAL = ("custom", "ollama", "vllm", "llamacpp")


def capabilities(config):
    model = config.get("model")
    if not isinstance(model, dict):
        raise ValueError("missing_profile")
    provider = model.get("provider")
    if provider == "openai-codex":
        enabled = config.get("senler_engine", {}).get("models", list(CODEX_MODELS))
        if (not isinstance(enabled, list) or not enabled or
                any(item not in CODEX_MODELS for item in enabled) or len(enabled) != len(set(enabled))):
            raise ValueError("invalid_models")
        return {"models": enabled, "vision": True}
    name = model.get("default")
    if (provider not in (*LOCAL, "openrouter", "groq", "deepseek", "mistral") or
            not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:+/-]{0,95}", name)
            or "://" in name or (provider in LOCAL and not model.get("base_url"))):
        raise ValueError("unsupported_profile")
    key = hashlib.sha256(f"{provider}\n{name}".encode()).hexdigest()[:24]
    return {"profile": {"id": "hermes-profile-" + key, "name": name}}
