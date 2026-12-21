"""Run with the installed Hermes interpreter. Uses a fresh profile and no paid model calls."""
import asyncio
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile


async def run(home):
    from gateway.config import PlatformConfig
    from hermes_cli.plugins import PluginManager, PluginContext
    from hermes_cli.plugins_manifest import parse_manifest_file
    from hermes_cli.config import load_config_readonly, save_config
    from hermes_constants import get_hermes_home
    from unittest.mock import patch

    assert Path(get_hermes_home()).resolve() == home.resolve()
    root = Path(__file__).resolve().parents[1]
    save_config({"model": {"provider": "openai-codex", "default": "gpt-6.2-sol"}}, merge_existing=True)
    spec = importlib.util.spec_from_file_location("senler_probe", root / "__init__.py",
                                                  submodule_search_locations=[str(root)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    manifest = parse_manifest_file(root / "plugin.yaml", root, "user", "")
    package.register(PluginContext(manifest, PluginManager()))
    engine = importlib.import_module("senler_probe.senler_engine")
    from tools.connectors import turn
    with patch.object(turn, "connection_surface", return_value=turn.CARD):
        settings = json.loads(engine.manage({"action": "connect", "project": os.environ["SENLER_TEST_PROJECT_ID"]}))
    assert settings.get("status") == "registration_required" and "secret" not in settings
    login, registration = settings["next_calls"]
    assert login["arguments"]["action"] == "authorize" and registration["tool"] == "register_hermes_engine"
    assert registration["server"] == engine.LOCAL_MCP["name"]
    assert load_config_readonly()["mcp_servers"][registration["server"]]["url"] == engine.LOCAL_MCP["url"]
    assert engine.read_settings(home)["secret"] not in json.dumps(settings) and "code" not in settings
    platforms = load_config_readonly()["platforms"]
    assert platforms[engine.ENGINE_PLATFORM]["enabled"] and not platforms.get("senler-io", {}).get("enabled")
    adapter = package.create_engine_adapter(PlatformConfig(enabled=True))
    ready = asyncio.Event()
    connected = []
    start = engine.EngineSession.start

    async def observe(session):
        await start(session)
        connected.append(session)
        ready.set()

    with patch.object(engine.EngineSession, "start", observe):
        await adapter.connect()
        try:
            await asyncio.wait_for(ready.wait(), 18)
            await asyncio.sleep(2.2)
            assert len(connected) == 1 and connected[0].active
            assert engine.transport_ready(connected[0].transport)
            assert not (await adapter.send("synthetic", "No delivery")).success
        finally:
            await asyncio.wait_for(adapter.disconnect(), 6)
    assert not connected[0].active
    assert not engine.setup("forget")["configured"]
    check_model_requests(root)
    print("PASS Hermes chat action, platform registration, signed WSS, cancellation and native request builder")


def check_model_requests(root):
    """Run with the native Hermes transport without creating a client or loading a token."""
    sys.path.insert(0, str(root / "engine"))
    from model_request import AGENT_MODELS, build, prepare_agent_turn
    for model in AGENT_MODELS:
        body = {"model": model, "instructions": "synthetic instructions",
                "input": [{"role": "user", "content": "synthetic"},
                          {"type": "function_call", "call_id": "call_fixture", "name": "sample", "arguments": "{}"},
                          {"type": "function_call_output", "call_id": "call_fixture", "output": "result-fixture"}],
                "tools": [{"type": "function", "name": "sample", "parameters": {"type": "object"}},
                          {"type": "tool_search", "execution": "client", "parameters": {"type": "object"}}]}
        wire = build(prepare_agent_turn(body))
        assert wire["model"] == model and len(wire["tools"]) == 2 and wire["store"] is False
        # Depending on the model, Hermes sends instructions as a developer message.
        assert body["instructions"] in wire.get("instructions", "") or any(
            item.get("role") == "developer" and body["instructions"] in str(item.get("content"))
            for item in wire["input"]
        )
        assert any(item.get("type") == "function_call_output" and item["output"] == "result-fixture"
                   for item in wire["input"])
        note = {"role": "developer", "content": [{"type": "input_text", "text": "Summarize confirmed results"}]}
        retry = {"role": "developer", "content": "Give a visible reply"}
        history = body["input"] + [note, {"role": "user", "content": "follow-up"}, retry]
        final = build(prepare_agent_turn(dict(body, input=history, tool_choice="none")))
        assert not final.get("tools")
        tail = final["input"][-4:]
        assert tail[0]["type"] == "function_call_output" and tail[0]["output"] == "result-fixture"
        assert tail[1] == note and tail[2]["role"] == "user" and "follow-up" in str(tail[2]["content"])
        assert tail[3] == {"role": "developer", "content": [{"type": "input_text", "text": retry["content"]}]}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ["HERMES_HOME"] = folder
        asyncio.run(run(Path(folder)))
