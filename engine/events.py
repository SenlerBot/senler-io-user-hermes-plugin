"""Translate one upstream Responses stream, committing tool proposals only at completion."""
from turn import DISCOVER, Invalid, arguments, check, compact, named


def _call(item, turn, seen):
    name, call = item.get("name"), item.get("call_id")
    check(named(name) and name in turn.functions, "tool_not_offered")
    check(named(call) and call not in seen and call not in turn.call_ids, "repeated_call")
    check(item.get("status", "completed") == "completed" and not item.get("namespace"),
          "incomplete_call")
    check(turn.parallel or not seen, "unexpected_parallel_calls")
    seen.add(call)
    args = arguments(item.get("arguments"))
    base = dict(id=item.get("id") or "fc_" + call, call_id=call, status="completed")
    if name == DISCOVER:
        return dict(base, type="tool_search_call", execution="client", arguments=args)
    return dict(base, type="function_call", name=name, arguments=compact(args))


def _message(item):
    check(item.get("role") == "assistant" and item.get("status", "completed") == "completed",
          "incomplete_message")
    check(isinstance(item.get("id"), str))
    parts = item.get("content")
    check(isinstance(parts, list), "unsupported_message")
    for part in parts:
        _content(part)
    result = dict(id=item["id"], type="message", role="assistant", status="completed", content=parts)
    if item.get("phase") in ("commentary", "final_answer"):
        result["phase"] = item["phase"]
    return result


def _content(part):
    """Compare the payload, allowing annotations and other metadata to arrive late."""
    kind = part.get("type")
    check(kind in ("output_text", "refusal"), "unsupported_message")
    value = part.get("text" if kind == "output_text" else "refusal")
    check(isinstance(value, str), "unsupported_message")
    return kind, value


def _reconcile(done, response):
    output = response.get("output")
    if not output:
        return dict(sorted(done.items()))
    items = dict(enumerate(output))
    for index, item in done.items():
        end = items.get(index)
        check(end and (end.get("type"), end.get("id")) == (item["type"], item.get("id")),
              "conflicting_completion")
        if item["type"] == "function_call":
            check(item.get("status", "completed") == "completed" and not item.get("namespace")
                  and all(end.get(k) == item.get(k) for k in ("name", "call_id", "arguments")),
                  "conflicting_call")
        elif item["type"] == "message":
            earlier = _message(item)
            check([_content(p) for p in earlier["content"]] == [_content(p) for p in end["content"]],
                  "conflicting_message")
    return items


def _validated(turn, events):
    done, starts, partial_args, commands = {}, {}, {}, {}
    fragments, confirmed = {}, {}
    sequence = 0

    def remember(i, index, item_id, field, value=None):
        check(type(index) is int and index >= 0 and isinstance(item_id, str), "invalid_part")
        key = (i, index, item_id, field)
        # A part can be announced before its content is available.
        old = confirmed.get(key)
        check(old is None or value is None or old == value, "conflicting_part")
        confirmed[key] = old if value is None else value

    def frame(kind, **fields):
        nonlocal sequence
        sequence += 1
        return dict(type="response." + kind, sequence_number=sequence - 1, **fields)

    for event in events:
        kind = event["type"]
        i = event.get("output_index")
        if kind in ("error", "response.failed", "response.incomplete", "response.cancelled"):
            raise Invalid("upstream_incomplete")
        if kind == "response.output_item.added":
            item = event["item"]
            check(i not in starts, "duplicate_item")
            starts[i] = item
            if item["type"] == "message":
                for index, part in enumerate(item.get("content") or []):
                    if part.get("type") in ("output_text", "refusal"):
                        remember(i, index, item.get("id"), part["type"])
                yield frame("output_item.added", output_index=i, item=item)
        elif kind in ("response.output_text.delta", "response.refusal.delta"):
            check(starts.get(i, {}).get("type") == "message", "orphan_text")
            check(event.get("item_id") == starts[i].get("id"), "conflicting_text")
            index = event.get("content_index", 0)
            field = "output_text" if kind == "response.output_text.delta" else "refusal"
            fragments.setdefault((i, index, event["item_id"], field), []).append(event["delta"])
            if field == "output_text":
                yield frame("output_text.delta", item_id=event["item_id"], output_index=i,
                            content_index=index, delta=event["delta"], logprobs=[])
        elif kind in ("response.output_text.done", "response.refusal.done"):
            field = "output_text" if kind == "response.output_text.done" else "refusal"
            value = event.get("text" if field == "output_text" else "refusal")
            check(isinstance(value, str), "invalid_part")
            remember(i, event.get("content_index", 0), event.get("item_id"), field, value)
        elif kind in ("response.content_part.added", "response.content_part.done"):
            part = event["part"]
            if part["type"] in ("output_text", "refusal"):
                value = _content(part)[1] if kind == "response.content_part.done" else None
                remember(i, event.get("content_index", 0), event.get("item_id"), part["type"], value)
        elif kind in ("response.function_call_arguments.delta", "response.function_call_arguments.done"):
            expected = commands.setdefault(i, {"type": "function_call"})
            for key in ("id", "name", "call_id"):
                value = event.get("item_id" if key == "id" else key)
                if value is not None:
                    check(expected.setdefault(key, value) == value, "conflicting_call")
            if kind.endswith(".delta"):
                partial_args.setdefault(i, []).append(event["delta"])
            else:
                check(expected.setdefault("arguments", event["arguments"]) == event["arguments"],
                      "conflicting_arguments")
        elif kind == "response.output_item.done":
            check(i not in done, "duplicate_item")
            done[i] = event["item"]
        elif kind == "response.completed":
            response = event["response"]
            check(response.get("status") == "completed" and response.get("id"), "unconfirmed")
            items = _reconcile(done, response)
            check(starts.keys() <= items.keys(), "missing_item")
            for index, expected in commands.items():
                item = items.get(index)
                check(item and all(item.get(k) == v for k, v in expected.items()), "conflicting_arguments")
            for key, values in fragments.items():
                remember(*key, "".join(values))
            for (index, part_index, item_id, field), value in confirmed.items():
                item = items.get(index)
                check(item and item.get("type") == "message" and item.get("id") == item_id
                      and part_index < len(item["content"]), "conflicting_text")
                final_field, final_value = _content(item["content"][part_index])
                check(field == final_field and (value is None or value == final_value), "conflicting_text")
            output, seen = [], set()
            for index, item in items.items():
                start = starts.get(index, {})
                for key in ("type", "id", "call_id", "name"):
                    if start.get(key):
                        check(start[key] == item.get(key), "conflicting_item")
                if item["type"] == "reasoning":
                    continue
                if item["type"] == "function_call":
                    if index in partial_args:
                        check("".join(partial_args[index]) == item["arguments"], "conflicting_deltas")
                    result = _call(item, turn, seen)
                else:
                    check(item["type"] == "message", "unexpected_output")
                    result = _message(item)
                output.append((index, result))
            check(output, "empty_output")
            check(not (seen and any(p["type"] == "refusal" for _, m in output
                                    for p in m.get("content", []))), "refused_call")
            usage = response.get("usage")
            check(isinstance(usage, dict) and all(
                type(usage.get(k)) is int and usage[k] >= 0
                for k in ("input_tokens", "output_tokens", "total_tokens")
            ), "missing_usage")
            check(usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"], "invalid_usage")
            # No command is exposed while any item in the batch remains unconfirmed.
            for index, result in output:
                if result["type"] == "message":
                    for part_index, part in enumerate(result["content"]):
                        if part["type"] == "output_text":
                            yield frame("output_text.done", output_index=index, item_id=result["id"],
                                        content_index=part_index, text=part["text"], logprobs=[])
                yield frame("output_item.done", output_index=index, item=result)
            final = dict(id=response["id"], object="response", model=turn.model, status="completed",
                         created_at=response.get("created_at"), store=False, usage=usage,
                         output=[m for _, m in output], error=None)
            yield frame("completed", response=final)
            return
    raise Invalid("stream_truncated")


def translate(turn, events):
    """Keep streaming short replies. Hold the tail until exact usage is known.

    The subscription transport has no provider-side generation cap. A byte
    threshold is a conservative early-text bound, never a token estimate for
    billing. Tool events are always gated on the final, validated usage.
    """
    limit = turn.max_output_tokens
    if limit is None:
        yield from _validated(turn, events)
        return
    pending = []
    prefix_size = 0
    emitted = 0
    for event in _validated(turn, events):
        kind = event["type"]
        if kind == "response.output_text.delta":
            prefix_size += len(event["delta"].encode("utf-8"))
        if kind == "response.completed":
            result = event["response"]
            if result["usage"]["output_tokens"] > limit:
                yield dict(type="response.incomplete", sequence_number=emitted,
                           response=dict(result, status="incomplete", output=[],
                                         incomplete_details={"reason": "max_output_tokens"}))
                return
            yield from pending
            yield event
        elif pending or prefix_size > limit or kind.endswith(".done"):
            pending.append(event)
        else:
            emitted += 1
            yield event
