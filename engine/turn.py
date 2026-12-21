"""Stateless Responses -> one Hermes model turn. No tools run in this process."""
import json
import re
from dataclasses import dataclass, field
from profiles import CODEX_MODELS

DISCOVER = "senler_load_mcp_tools"
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Invalid(ValueError):
    """Stable error code, never the request, provider message or credentials."""


def check(ok, code="invalid_request"):
    if not ok:
        raise Invalid(code)


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def named(value):
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def arguments(raw):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        check(isinstance(value, dict), "invalid_arguments")
        compact(value)
        return value
    except (ValueError, TypeError, RecursionError):
        raise Invalid("invalid_arguments") from None


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and any(
        isinstance(p, dict) and p.get("type") in ("input_image", "input_audio", "input_file")
        for p in value
    ):
        raise Invalid("unsupported_media")
    check(isinstance(value, list) and all(
        isinstance(p, dict) and p.get("type") in ("input_text", "output_text")
        and isinstance(p.get("text"), str) for p in value
    ), "unsupported_content")
    return "".join(p["text"] for p in value)


def user_content(value):
    if not isinstance(value, list) or not any(
        isinstance(p, dict) and p.get("type") == "input_image" for p in value
    ):
        return text(value)
    parts = []
    for part in value:
        check(isinstance(part, dict), "unsupported_content")
        if part.get("type") != "input_image":
            parts.append({"type": "text", "text": text([part])})
            continue
        url, detail = part.get("image_url"), part.get("detail", "auto")
        check(isinstance(url, str) and detail in ("auto", "low", "high")
              and re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}", url),
              "unsupported_media")
        parts.append({"type": "image_url", "image_url": {"url": url, "detail": detail}})
    return parts


@dataclass
class Turn:
    model: str
    instructions: str
    messages: list = field(default_factory=list)
    functions: dict = field(default_factory=dict)
    call_ids: set = field(default_factory=set)
    parallel: bool = False
    effort: str | None = None
    output_format: dict | None = None
    max_output_tokens: int | None = None

    def offer(self, tool, *, discovered=False):
        check(isinstance(tool, dict))
        kind = tool.get("type")
        if kind == "tool_search":
            check(not discovered and tool.get("execution") == "client", "unsupported_search")
            name = DISCOVER
        else:
            check(kind == "function", "unsupported_tool")
            name = tool.get("name")
            check(named(name) and name != DISCOVER and not tool.get("namespace"), "invalid_function")
        params = tool.get("parameters")
        check(isinstance(params, dict) and params.get("type") == "object", "invalid_parameters")
        description = tool.get("description") or ""
        check(isinstance(description, str))
        definition = dict(name=name, description=description, parameters=params,
                          strict=tool.get("strict") is True)
        if name in self.functions:
            check(discovered and self.functions[name] == definition, "duplicate_function")
        self.functions[name] = definition
        check(len(self.functions) <= 128, "too_many_tools")
        return name

    def history(self, items):
        pending = {}
        for item in items:
            check(isinstance(item, dict) and not item.get("namespace"), "unsupported_item")
            kind = item.get("type", "message")
            if kind == "message":
                check(not pending, "missing_output")
                role = item.get("role")
                content = (user_content(item.get("content"))
                           if role == "user" and self.model in CODEX_MODELS
                           else text(item.get("content")))
                if role in ("system", "developer") and not self.messages:
                    self.instructions = (self.instructions + "\n\n" + content).strip()
                else:
                    check(role in ("user", "assistant", "developer"), "unsupported_role")
                    self.messages.append(dict(role=role, content=content))
                continue

            call = item.get("call_id")
            check(named(call), "invalid_call_id")
            if kind in ("function_call", "tool_search_call"):
                check(call not in self.call_ids, "duplicate_call_id")
                check(item.get("status", "completed") == "completed", "partial_call")
                search = kind == "tool_search_call"
                if search:
                    check(item.get("execution") == "client", "unsupported_search")
                    name = DISCOVER
                else:
                    name = item.get("name")
                    check(named(name) and name != DISCOVER, "invalid_function")
                args = compact(arguments(item.get("arguments")))
                self.call_ids.add(call)
                if not pending and (not self.messages or self.messages[-1]["role"] != "assistant"):
                    self.messages.append(dict(role="assistant", content=None))
                check(self.messages[-1]["role"] == "assistant", "interleaved_calls")
                self.messages[-1].setdefault("tool_calls", []).append(
                    dict(id=call, type="function", function=dict(name=name, arguments=args)))
                pending[call] = search
            else:
                check(call in pending, "orphan_output")
                if pending.pop(call):
                    check(kind == "tool_search_output" and item.get("execution") == "client"
                          and isinstance(item.get("tools"), list), "invalid_search_output")
                    # Definitions must come from the trusted Senler runtime, never the model.
                    names = []
                    if DISCOVER in self.functions:
                        names = [self.offer(tool, discovered=True) for tool in item["tools"]]
                    result = compact({"available_functions": names})
                else:
                    check(kind == "function_call_output", "mismatched_output")
                    result = text(item.get("output"))
                self.messages.append(dict(role="tool", tool_call_id=call, content=result))
        check(self.messages and not pending, "missing_output")


def prepare(body, model):
    check(isinstance(body, dict) and body.get("model") == model, "model_not_configured")
    keys = {"model", "input", "instructions", "stream", "store", "tools", "tool_choice",
            "parallel_tool_calls", "reasoning", "text", "max_output_tokens"}
    check(not (body.keys() - keys), "unsupported_parameter")
    check(body.get("store", False) is False and isinstance(body.get("stream", False), bool))
    instructions = body.get("instructions")
    if instructions is None:
        instructions = ""
    check(isinstance(instructions, str))
    turn = Turn(model, instructions)
    if "max_output_tokens" in body:
        limit = body["max_output_tokens"]
        check(type(limit) is int and limit > 0, "invalid_token_limit")
        turn.max_output_tokens = limit
    turn.parallel = body.get("parallel_tool_calls", False)
    check(isinstance(turn.parallel, bool))
    reasoning = body.get("reasoning", {})
    check(isinstance(reasoning, dict) and not (reasoning.keys() - {"effort"}))
    turn.effort = reasoning.get("effort")
    check(turn.effort in (None, "low", "medium", "high"), "unsupported_effort")
    config = body.get("text", {})
    check(isinstance(config, dict) and not (config.keys() - {"format"}))
    fmt = config.get("format")
    if fmt is not None:
        check(isinstance(fmt, dict) and fmt.get("type") in ("text", "json_schema"),
              "unsupported_format")
        if fmt["type"] == "json_schema":
            check(named(fmt.get("name")) and isinstance(fmt.get("schema"), dict))
            turn.output_format = fmt
    tools = body.get("tools", [])
    check(isinstance(tools, list))
    for tool in tools:
        turn.offer(tool)
    choice = body.get("tool_choice", "auto")
    check(choice in ("auto", "none"), "unsupported_tool_choice")
    if choice == "none":
        turn.functions.clear()
    items = body.get("input")
    if isinstance(items, str):
        items = [dict(role="user", content=items)]
    check(isinstance(items, list) and 0 < len(items) <= 1000)
    turn.history(items)
    return turn
