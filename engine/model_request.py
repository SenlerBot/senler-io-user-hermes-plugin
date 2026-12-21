"""Prepare the model request for the Hermes Relay worker."""
from itertools import groupby
from uuid import uuid4

from profiles import CODEX_MODELS
from turn import check, prepare


def prepare_agent_turn(body, allowed=CODEX_MODELS):
    model = body.get("model") if isinstance(body, dict) else None
    check(isinstance(model, str) and model in allowed,
          "model_not_configured")
    return prepare(body, model)


def build(turn):
    from agent.transports.codex import ResponsesApiTransport
    from hermes_cli.auth_constants import DEFAULT_CODEX_BASE_URL

    tools = [dict(type="function", function=f) for f in turn.functions.values()]
    reasoning = {"enabled": True, "effort": turn.effort} if turn.effort else None
    instructions = turn.instructions or "Answer the user using the supplied conversation."
    if turn.max_output_tokens:
        # Codex does not accept a wire-level max_output_tokens. Enforce the
        # reported limit again at the receiver before committing any action.
        instructions += f"\nKeep this response within {turn.max_output_tokens} output tokens."
    # Hermes drops developer messages when converting chat history. Keep each
    # instruction after the evidence it refers to, including tool-limit replies.
    history = groupby(turn.messages, key=lambda msg: msg["role"] == "developer")
    _, first = next(history)  # Leading instructions were already extracted by Turn.
    transport = ResponsesApiTransport()
    options = dict(provider="openai-codex", base_url=DEFAULT_CODEX_BASE_URL,
                   is_codex_backend=True, replay_encrypted_reasoning=False)
    wire = transport.build_kwargs(
        turn.model, list(first), tools, instructions=instructions, session_id=str(uuid4()),
        reasoning_config=reasoning, **options,
    )
    for developer, messages in history:
        if developer:
            wire["input"].extend(
                {"role": "developer", "content": [{"type": "input_text", "text": msg["content"]}]}
                for msg in messages
            )
        else:
            wire["input"].extend(transport.convert_messages(list(messages), model=turn.model, **options))
    check(wire.get("store") is False and wire.get("model") == turn.model, "provider_mismatch")
    check([f["name"] for f in wire.get("tools", [])] == list(turn.functions), "tools_changed")
    for kind in ("function_call", "function_call_output"):
        ids = [it["call_id"] for it in wire["input"] if it.get("type") == kind]
        check(len(ids) == len(turn.call_ids) and set(ids) == turn.call_ids, "history_changed")
    if turn.functions:
        wire["parallel_tool_calls"] = turn.parallel
    if turn.output_format:
        wire["text"] = {"format": turn.output_format}
    return wire
