"""One streamed model request in the selected Hermes Relay profile."""
from pathlib import Path
import json
import sys
from contextlib import closing, redirect_stdout

sys.path.insert(0, str(Path(__file__).resolve().parent))
from events import translate
from profiles import MODEL_TIMEOUT_SECONDS, capabilities
from chat_stream import chat_client, chat_events, chat_request
from model_request import build, prepare_agent_turn
from turn import Invalid, check, compact


def run(body, emit):
    # The plugin supplies the path to its own installed Hermes module.
    sys.path.insert(1, sys.argv[1])
    from hermes_cli.config import load_config_readonly

    config = load_config_readonly()
    manifest = capabilities(config)
    profile = manifest.get("profile")
    turn = prepare_agent_turn(body, [profile["id"]] if profile else manifest["models"])
    if profile:
        wire = chat_request(turn, profile["name"])
        client = chat_client(config["model"], profile["name"])
    else:
        from agent.auxiliary_client import _build_codex_client
        from hermes_cli.auth_constants import DEFAULT_CODEX_BASE_URL
        wire = build(turn)
        client, model = _build_codex_client(turn.model)
    check(client is not None, "profile_unavailable")
    with closing(client):
        if profile:
            create = client.chat.completions.create
        else:
            check(model == turn.model and str(client.base_url).rstrip("/") == DEFAULT_CODEX_BASE_URL,
                  "profile_mismatch")
            # Consume native events on the Hermes-managed client without buffering the reply.
            create = client._real_client.with_options(
                max_retries=0, timeout=MODEL_TIMEOUT_SECONDS
            ).responses.create
        # Only an explicit HTTP rejection while opening the request is eligible
        # for failover. Never infer it from a later stream error or timeout.
        from openai import AuthenticationError, RateLimitError
        try:
            response = create(**wire, stream=True)
        except (AuthenticationError, RateLimitError) as exc:
            emit({"type": "failure", "code": f"provider_{exc.status_code}", "rejected": True})
            return
        emit({"type": "sent"})
        with response as stream:
            raw = (chunk.model_dump(mode="json", exclude_none=True) for chunk in stream)
            for event in translate(turn, chat_events(raw) if profile else raw):
                emit(event)


def main():
    def write(frame):
        print(compact(frame), file=sys.__stdout__, flush=True)

    try:
        # Keep library banners and provider errors off the protocol channel.
        with redirect_stdout(sys.stderr):
            run(json.load(sys.stdin), write)
    except Invalid as exc:
        write({"type": "failure", "code": str(exc)})
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        code = f"provider_{status}" if isinstance(status, int) else "transport_failure"
        write({"type": "failure", "code": code})


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    main()
