"""Adapt an explicitly configured Chat Completions profile to the common validator."""
from uuid import uuid4

from profiles import LOCAL, MODEL_TIMEOUT_SECONDS
from turn import check


def chat_client(config, name):
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from openai import OpenAI

    provider = config["provider"]
    endpoint = config.get("base_url") if provider in LOCAL else None
    runtime = resolve_runtime_provider(requested=provider, explicit_base_url=endpoint, target_model=name)
    url = runtime.get("base_url")
    key = runtime.get("api_key")
    check(runtime.get("api_mode") == "chat_completions" and isinstance(url, str)
          and url.startswith(("http://", "https://")), "unsupported_profile")
    if provider in LOCAL:
        check(runtime.get("provider") in LOCAL and url.rstrip("/") == endpoint.rstrip("/"),
              "profile_mismatch")
    else:
        check(runtime.get("provider") == provider and key, "profile_mismatch")
    return OpenAI(base_url=url, api_key=key or "local", timeout=MODEL_TIMEOUT_SECONDS, max_retries=0)


def chat_request(turn, name):
    messages = [dict(role="system", content=turn.instructions)] if turn.instructions else []
    messages.extend(dict(m, role="system") if m["role"] == "developer" else m for m in turn.messages)
    wire = dict(model=name, messages=messages, stream_options={"include_usage": True})
    if turn.functions:
        wire.update(tools=[dict(type="function", function=f) for f in turn.functions.values()],
                    parallel_tool_calls=turn.parallel)
    if turn.max_output_tokens:
        wire["max_tokens"] = turn.max_output_tokens
    if turn.output_format:
        fmt = dict(turn.output_format)
        fmt.pop("type")
        wire["response_format"] = dict(type="json_schema", json_schema=fmt)
    return wire


def chat_events(chunks):
    message_id = "msg_" + uuid4().hex
    text, calls = [], {}
    reason = usage = None
    for chunk in chunks:
        check(not chunk.get("error"), "upstream_incomplete")
        if chunk.get("usage"):
            raw = chunk["usage"]
            usage = dict(input_tokens=raw.get("prompt_tokens"), output_tokens=raw.get("completion_tokens"),
                         total_tokens=raw.get("total_tokens"))
        choices = chunk.get("choices")
        if choices == [] and chunk.get("usage"):
            continue
        check(not reason and len(choices) == 1 and choices[0]["index"] == 0, "unexpected_choice")
        choice = choices[0]
        delta = choice.get("delta") or {}
        check(not delta.get("refusal") and not delta.get("function_call"), "unsupported_message")
        if delta.get("content"):
            part = delta["content"]
            check(isinstance(part, str), "unsupported_message")
            if not text:
                yield dict(type="response.output_item.added", output_index=0,
                           item=dict(type="message", id=message_id, role="assistant", content=[]))
            text.append(part)
            yield dict(type="response.output_text.delta", item_id=message_id, output_index=0,
                       content_index=0, delta=part)
        for fragment in delta.get("tool_calls", []):
            index = fragment.get("index")
            check(type(index) is int and 0 <= index < 128 and fragment.get("type","function") == "function",
                  "invalid_call")
            fn = fragment.get("function") or {}
            call = calls.setdefault(index, dict(type="function_call", arguments=""))
            for key, value in (("call_id", fragment.get("id")), ("name", fn.get("name"))):
                if value:
                    check(call.setdefault(key, value) == value, "conflicting_call")
            call["arguments"] += fn.get("arguments") or ""
        reason = choice.get("finish_reason")
    check(reason == ("tool_calls" if calls else "stop"), "upstream_incomplete")
    check(sorted(calls) == list(range(len(calls))), "invalid_call")
    output = []
    if text:
        output.append(dict(type="message", id=message_id, role="assistant",
                           content=[dict(type="output_text", text="".join(text))]))
    output.extend(calls[index] for index in sorted(calls))
    yield dict(type="response.completed",
               response=dict(id="resp_" + uuid4().hex, status="completed", output=output, usage=usage))
