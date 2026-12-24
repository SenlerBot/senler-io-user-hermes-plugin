from contextvars import ContextVar
from datetime import datetime, timezone
import asyncio
import importlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from uuid import uuid4

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("senler_engine_unit", root / "__init__.py",
                                              submodule_search_locations=[str(root)])
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)
engine = importlib.import_module("senler_engine_unit.senler_engine")
health = importlib.import_module("senler_engine_unit.engine.health")


PROJECT = str(uuid4())


def fixture():
    return dict(client=str(uuid4()), project=str(uuid4()), secret="a" * 64)


class PairingTests(unittest.TestCase):
    def test_engine_command_reports_setup_errors_without_changing_json(self):
        store = importlib.import_module("senler_engine_unit.senler_relay_store")
        config = SimpleNamespace(load_config_readonly=lambda: {}, save_config=MagicMock())

        def command(action, project=PROJECT):
            args = SimpleNamespace(senler_action="engine", engine_action=action, project=project)
            with patch("sys.stdout", new_callable=io.StringIO) as output:
                status = plugin.handle_command(args)
            return status, json.loads(output.getvalue())

        with tempfile.TemporaryDirectory() as home, patch.dict(sys.modules, {
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: Path(home)),
            "hermes_cli.config": config,
        }), patch.object(engine.urllib.request, "build_opener") as network:
            for project in ("unknown", PROJECT):
                status, result = command("connect", project)
                self.assertEqual(status, 1)
                self.assertIn("error", result)
            status, result = command("status")
            self.assertEqual(status, 0)
            self.assertFalse(result["configured"])
            path = engine.settings_file(home)
            path.write_text(json.dumps(fixture()))
            with store.try_profile_lock(path.with_suffix(".lock")):
                status, result = command("forget")
                self.assertEqual(status, 1)
                self.assertIn("error", result)
                self.assertTrue(path.exists())
            status, result = command("forget")
            self.assertEqual(status, 0)
            self.assertFalse(result["configured"])
            self.assertFalse(path.exists())
            network.assert_not_called()

    def test_compatible_worker_resolves_credentials_locally_and_rejects_profile_changes(self):
        config = {"model": {"provider": "custom", "default": "local/test", "base_url": "http://localhost:9999/v1"}}
        runtime = MagicMock(return_value=dict(provider="custom", base_url=config["model"]["base_url"],
                                              api_mode="chat_completions", api_key="fixture-only"))
        client = MagicMock()
        create = client.return_value.chat.completions.create
        response = dict(choices=[dict(index=0, delta={"content": "ok"}, finish_reason="stop")],
                        usage=dict(prompt_tokens=5, completion_tokens=1, total_tokens=6))
        create.return_value.__enter__.return_value = [SimpleNamespace(model_dump=lambda **kw: response)]
        modules = {
            "hermes_cli.config": SimpleNamespace(load_config_readonly=lambda: config),
            "hermes_cli.runtime_provider": SimpleNamespace(resolve_runtime_provider=runtime),
            "openai": SimpleNamespace(OpenAI=client, AuthenticationError=PermissionError, RateLimitError=TimeoutError),
        }
        with patch.dict(sys.modules, modules), patch.object(sys, "path", list(sys.path)), \
                patch.object(sys, "argv", ["worker", str(root)]):
            spec = importlib.util.spec_from_file_location("profile_worker", root / "engine/hermes_step.py")
            step = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(step)
            model = step.capabilities(config)["profile"]["id"]
            body = {"model": model, "input": "synthetic history", "store": False}
            frames = []
            step.run(body, frames.append)
            self.assertEqual(frames[0], {"type": "sent"})
            self.assertEqual(frames[-1]["response"]["model"], model)
            self.assertNotIn("fixture-only", json.dumps(frames))
            self.assertNotIn("localhost", json.dumps(frames))
            self.assertEqual(create.call_args.kwargs["model"], "local/test")
            self.assertEqual(client.call_args.kwargs["max_retries"], 0)
            self.assertEqual(client.call_args.kwargs["timeout"], 120)
            runtime.return_value["base_url"] = "https://other.invalid"
            with self.assertRaisesRegex(step.Invalid, "profile_mismatch"):
                step.run(body, frames.append)
            config["model"]["default"] = "local/other"
            with self.assertRaisesRegex(step.Invalid, "model_not_configured"):
                step.run(body, frames.append)
            create.assert_called_once()

    def test_only_confirmed_rejection_is_sent_before_stream_start(self):
        class Limited(Exception):
            status_code = 429

        model = "gpt-6.2-sol"
        client = MagicMock(base_url="https://example.invalid")
        sdk = client._real_client.with_options.return_value
        modules = {
            "agent.auxiliary_client": SimpleNamespace(_build_codex_client=lambda requested: (client, model)),
            "hermes_cli.auth_constants": SimpleNamespace(DEFAULT_CODEX_BASE_URL=client.base_url),
            "hermes_cli.config": SimpleNamespace(load_config_readonly=lambda: {"model": {"provider": "openai-codex"}}),
            "openai": SimpleNamespace(AuthenticationError=PermissionError, RateLimitError=Limited),
        }
        with patch.dict(sys.modules, modules), patch.object(sys, "path", list(sys.path)), \
                patch.object(sys, "argv", ["worker", str(root)]):
            spec = importlib.util.spec_from_file_location("engine_step", root / "engine/hermes_step.py")
            step = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(step)
            replace_build = patch.object(step, "build", return_value={})
            replace_build.start()
            self.addCleanup(replace_build.stop)
            body = {"model": model, "input": [{"role": "user", "content": "synthetic"}]}
            frames = []
            sdk.responses.create.side_effect = Limited()
            step.run(body, frames.append)
            client._real_client.with_options.assert_called_once_with(max_retries=0, timeout=120)
            self.assertEqual(frames, [{"type": "failure", "code": "provider_429", "rejected": True}])
            frames.clear()
            sdk.responses.create.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                step.run(body, frames.append)
            self.assertEqual(frames, [])
            sdk.responses.create.side_effect = None
            sdk.responses.create.return_value.__enter__.side_effect = Limited()
            with self.assertRaises(Limited):
                step.run(body, frames.append)
            self.assertEqual(frames, [{"type": "sent"}])
            sdk.responses.create.assert_called_with(stream=True)

    def test_does_not_store_a_binding_for_the_wrong_project(self):
        raw = json.dumps(dict(fixture(), registered=False)).encode()
        with tempfile.TemporaryDirectory() as home, patch.object(engine.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(raw)
            with self.assertRaises(ValueError):
                engine.prepare(home, PROJECT)
            self.assertIsNone(engine.read_settings(home))

    def test_local_identity_retries_without_disclosing_credentials_or_replacing_keys(self):
        data = fixture()
        data["project"] = PROJECT
        raw = json.dumps(dict(data, registered=False)).encode()
        with tempfile.TemporaryDirectory() as home, patch.object(engine.urllib.request, "build_opener") as opener:
            opener.return_value.open.side_effect = [io.BytesIO(raw), io.BytesIO(raw),
                io.BytesIO(json.dumps(dict(fixture(), registered=False)).encode())]
            result, created, registered = engine.prepare(home, PROJECT)
            self.assertTrue(created)
            self.assertFalse(registered)
            self.assertNotIn(data["secret"], json.dumps(result))
            self.assertNotIn("code", result)
            self.assertEqual(result["tool"], "register_hermes_engine")
            self.assertEqual(result["server"], "senler-io-user")
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url, "https://api.senler.io/api/hermes-relay/engines/initialize")
            self.assertEqual(engine.settings_file(home).name, "senler-io-production-engine.json")
            self.assertEqual(result["arguments"], {"project_id": data["project"], "client_id": data["client"]})
            self.assertEqual((result, False, False), engine.prepare(home, PROJECT))
            self.assertIn("proof", json.loads(opener.return_value.open.call_args.args[0].data))
            with self.assertRaises(ValueError):
                engine.prepare(home, PROJECT)
            with self.assertRaises(ValueError):
                engine.prepare(home, "Another project")
            with self.assertRaises(ValueError):
                engine.prepare(home, str(uuid4()))
            self.assertEqual(opener.return_value.open.call_count, 3)
            self.assertEqual(data, engine.read_settings(home))

    def test_registered_profile_verifies_access_and_presence_without_replacing_identity(self):
        data = fixture()
        data["project"] = PROJECT
        chat = importlib.import_module("senler_engine_unit.senler_chat")
        config = {"model": {"provider": "openai-codex"}, "platforms": {engine.ENGINE_PLATFORM: {"enabled": True}}}
        api = SimpleNamespace(load_config_readonly=lambda: config, save_config=MagicMock())
        auth = {"tool": "manage_connections", "arguments": {"action": "authorize"}}
        with tempfile.TemporaryDirectory() as home, patch.dict(sys.modules, {"hermes_cli.config": api}), \
                patch.object(chat, "_config_api"), patch.object(chat, "_prepare", return_value={"next_calls": [auth]}), \
                patch.object(engine.urllib.request, "build_opener") as opener:
            opener.return_value.open.side_effect = [
                io.BytesIO(json.dumps(dict(data, registered=known)).encode()) for known in (False, True, False)
            ]
            new = engine._connect(home, PROJECT)
            known = engine._connect(home, PROJECT)
            removed = engine._connect(home, PROJECT)
            self.assertEqual(new["status"], "registration_required")
            self.assertEqual(known["status"], "verification_required")
            self.assertIn("уже зарегистрирован", known["message"])
            self.assertNotIn("online", known)
            self.assertFalse(known["gateway_restart_required"])
            self.assertNotIn(data["secret"], json.dumps(known))
            self.assertEqual(known["next_calls"], new["next_calls"])
            self.assertEqual(known["next_calls"][0], auth)
            self.assertEqual(known["next_calls"][1]["tool"], "register_hermes_engine")
            self.assertEqual(removed["status"], "registration_required")
            self.assertEqual(engine.read_settings(home), data)
            api.save_config.assert_not_called()

    def test_profile_changes_exclude_other_writers_until_rollback_and_allow_retry(self):
        data = fixture()
        data["project"] = PROJECT
        raw = json.dumps(dict(data, registered=False)).encode()
        chat = importlib.import_module("senler_engine_unit.senler_chat")
        config = {"model": {"provider": "openai-codex"}}
        constants = SimpleNamespace()
        api = SimpleNamespace(load_config_readonly=lambda: config, save_config=MagicMock())
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as other, \
                patch.dict(sys.modules, {"hermes_constants": constants, "hermes_cli.config": api}), \
                patch.object(chat, "_config_api"), patch.object(chat, "_prepare", return_value={"next_calls": []}), \
                patch.object(engine.urllib.request, "build_opener") as opener:
            constants.get_hermes_home = lambda: home
            opener.return_value.open.side_effect = lambda *a, **kw: io.BytesIO(raw)

            def fail_during_save(*args, **kwargs):
                self.assertIn("error", engine.setup("connect", PROJECT))
                self.assertIn("error", engine.setup("forget"))
                self.assertEqual(engine.read_settings(home), data)
                with patch.object(constants, "get_hermes_home", return_value=other):
                    self.assertFalse(engine.setup("forget")["configured"])
                raise OSError("save failed")

            api.save_config.side_effect = fail_during_save
            with self.assertRaisesRegex(OSError, "save failed"):
                engine.setup("connect", PROJECT)
            self.assertIsNone(engine.read_settings(home))
            opener.return_value.open.assert_called_once()

            api.save_config.side_effect = lambda changes, **kw: config.update(changes)
            self.assertEqual(engine.setup("connect", PROJECT)["status"], "registration_required")
            self.assertEqual(engine.read_settings(home), data)
            del config["platforms"]
            api.save_config.side_effect = OSError("save failed")
            with self.assertRaisesRegex(OSError, "save failed"):
                engine.setup("connect", PROJECT)
            self.assertEqual(engine.read_settings(home), data)
            self.assertFalse(engine.setup("forget")["configured"])
            self.assertIsNone(engine.read_settings(home))

    def test_no_setup_from_event_side_session_or_cron(self):
        attempt = ContextVar("engine_test", default=None)
        turns = SimpleNamespace(CARD="card", connection_surface=lambda: "card")
        session = SimpleNamespace(get_session_env=lambda key, default="": "")
        actions = SimpleNamespace(_attempt=attempt)
        with patch.dict(sys.modules, {"tools.connectors.turn": turns, "gateway.session_context": session,
                                      "senler_engine_unit.senler_relay_actions": actions}), patch.object(engine, "setup") as setup:
            setup.return_value = {"configured": False}
            args = {"action": "connect", "project": PROJECT}
            token = attempt.set("event")
            self.assertIn("error", json.loads(engine.manage(args)))
            attempt.reset(token)
            turns.connection_surface = lambda: "side"
            self.assertIn("error", json.loads(engine.manage(args)))
            turns.connection_surface = lambda: "card"
            session.get_session_env = lambda key, default="": "cron"
            self.assertIn("error", json.loads(engine.manage(args)))
            setup.assert_not_called()
            session.get_session_env = lambda key, default="": ""
            self.assertNotIn("error", json.loads(engine.manage(args)))
            setup.assert_called_once_with("connect", PROJECT)


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_usage_without_changing_the_old_handshake(self):
        desc = SimpleNamespace(platform=engine.PLATFORM, contract_version=1,
                               supported_ops=["senler_engine_ready", "senler_engine_frames"])
        transport = SimpleNamespace(connect=AsyncMock(), handshake=AsyncMock(return_value=desc),
                                    set_inbound_handler=MagicMock(), send_outbound=AsyncMock())
        session = engine.EngineSession(fixture(), transport, MagicMock())
        transport.send_outbound.return_value = {"success": True}
        self.assertFalse(await session.start())
        self.assertEqual(transport.send_outbound.await_args.args[0]["pluginVersion"], engine.PLUGIN_VERSION)
        transport.send_outbound.return_value = {"success": True, "usageReports": 1}
        self.assertTrue(await session.start())
        with patch.object(health, "read_usage", side_effect=RuntimeError("private provider error")):
            await session.report_usage(root)
        self.assertEqual(transport.send_outbound.await_args.args[0]["usage"], {"state": "unavailable"})
        self.assertTrue(session.active)
        transport.send_outbound.side_effect = TimeoutError()
        with patch.object(health, "read_usage", return_value={"state": "private"}):
            await session.report_usage(root)
        self.assertTrue(session.active)

    def test_only_allowed_quota_fields_leave_the_profile(self):
        weekly = SimpleNamespace(label="Weekly", used_percent=100, reset_at=datetime(2030, 1, 1, tzinfo=timezone.utc))
        invalid = SimpleNamespace(label="Session", used_percent=float("nan"))
        personal = SimpleNamespace(provider="openai-codex", plan="Pro", identity="private",
                                   raw={"email": "private"}, details=["private"],
                                   windows=[invalid, weekly])
        self.assertEqual(health.public_usage(personal),
                         {"state": "ready", "plan": "pro", "windows": [
                             {"minutes": 10080, "usedPercent": 100, "resetAt": 1893456000000}]})
        personal.plan = "private"
        personal.windows = [SimpleNamespace(label="Session", used_percent=0, reset_at=None)]
        self.assertEqual(health.public_usage(personal), {"state":"ready","windows":[{"minutes":300,"usedPercent":0}]})
        personal.windows = [invalid]
        self.assertEqual(health.public_usage(personal), {"state":"unavailable"})

    def test_usage_is_read_only_scoped_and_skips_rotating_or_private_accounts(self):
        config = {"model": {"provider": "openai-codex"}}
        fetch = MagicMock(return_value=None)
        pool = MagicMock(return_value=[])
        modules = {
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: root),
            "hermes_cli.config": SimpleNamespace(load_config_readonly=lambda: config),
            "hermes_cli.auth": SimpleNamespace(read_credential_pool=pool),
            "hermes_cli.auth_constants": SimpleNamespace(DEFAULT_CODEX_BASE_URL="https://example.test"),
            "hermes_cli.auth_codex": SimpleNamespace(_codex_pool_route_base_url=lambda value: value),
            "agent.account_usage": SimpleNamespace(fetch_account_usage=fetch),
            "agent.credential_pool": SimpleNamespace(PooledCredential=MagicMock()),
            "agent.auxiliary_client": SimpleNamespace(_codex_base_url_override=lambda: "",
                                                      _read_codex_singleton_token=lambda: "local-only"),
        }
        with patch.dict(sys.modules, modules):
            self.assertEqual(health.read_usage(root.parent)["state"], "unavailable")
            config["senler_engine"] = {"share_usage": False}
            self.assertEqual(health.read_usage(root)["state"], "private")
            pool.assert_not_called()
            config["senler_engine"] = {}
            pool.return_value = [{}, {}]
            self.assertEqual(health.read_usage(root)["state"], "multiple")
            pool.return_value = []
            fetch.assert_not_called()
            self.assertEqual(health.read_usage(root)["state"], "unavailable")
            self.assertTrue(fetch.call_args.kwargs["read_only"])
            self.assertEqual(fetch.call_args.kwargs["api_key"], "local-only")
            self.assertEqual(fetch.call_args.kwargs["base_url"], "https://example.test")
            pool.return_value = [{"label": "local"}]
            credential = modules["agent.credential_pool"].PooledCredential.from_dict.return_value
            credential.runtime_base_url = "https://example.test/"
            credential.runtime_api_key = "pool-only"
            fetch.return_value = SimpleNamespace(provider="openai-codex", plan="Plus", windows=[
                SimpleNamespace(label="Session", used_percent=34, reset_at=None, scope="account"),
                SimpleNamespace(label="Weekly", used_percent=40, reset_at=None, scope="model"),
            ])
            self.assertEqual(health.read_usage(root), {"state": "ready", "plan": "plus", "windows": [
                {"minutes": 300, "usedPercent": 34}]})
            self.assertEqual(fetch.call_args.kwargs["api_key"], "pool-only")
            self.assertTrue(fetch.call_args.kwargs["read_only"])

            def unauthorized(*args, **kwargs):
                kwargs["on_error"](SimpleNamespace(response=SimpleNamespace(status_code=401)))

            fetch.side_effect = unauthorized
            self.assertEqual(health.read_usage(root), {"state": "unauthorized"})
            credential.runtime_base_url = "https://different.example.test"
            fetch.reset_mock()
            self.assertEqual(health.read_usage(root), {"state": "unsupported"})
            fetch.assert_not_called()

    async def test_desktop_and_current_connection_lifecycle(self):
        desktop = SimpleNamespace(_ws=object(), auth_revoked=False)
        self.assertTrue(engine.transport_ready(desktop))
        desktop.auth_revoked = True
        self.assertFalse(engine.transport_ready(desktop))
        desktop._ws = None
        desktop.auth_revoked = False
        self.assertFalse(engine.transport_ready(desktop))
        desktop.is_platform_ready = lambda name: name == engine.PLATFORM
        self.assertTrue(engine.transport_ready(desktop))

    async def test_cancellation_wrong_project_and_duplicate_never_repeat(self):
        data = fixture()
        calls = []
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def model(body):
            calls.append(body)
            try:
                started.set()
                yield {"type": "sent"}
                await asyncio.sleep(30)
            finally:
                stopped.set()

        transport = SimpleNamespace(send_outbound=AsyncMock(return_value={"success": True}),
                                    disconnect=AsyncMock())
        session = engine.EngineSession(data, transport, model)
        session.active = True
        req = dict(client=data["client"], project=data["project"], kind="step", id=str(uuid4()), body={"input": []})

        async def send(**patches):
            await session.receive(SimpleNamespace(text=json.dumps(dict(req, **patches))))

        await send(project=str(uuid4()))
        await send(client=str(uuid4()))
        self.assertFalse(session.jobs)
        await send()
        await asyncio.wait_for(started.wait(), 2)
        await send()
        await send(kind="cancel")
        await asyncio.wait_for(stopped.wait(), 2)
        await send()
        self.assertEqual(len(calls), 1)
        await session.close()

    async def test_vision_refusal_does_not_start_a_text_only_model_call(self):
        transport = SimpleNamespace(send_outbound=AsyncMock(side_effect=[
            {"success": False}, {"success": True}
        ]), disconnect=AsyncMock())
        session = engine.EngineSession(fixture(), transport, MagicMock())
        session.active = True
        await session.step("photo", {"input": [{"role": "user", "content": [
            {"type": "input_image", "image_url": "senler-image:0"}]}]})
        session.model.assert_not_called()
        self.assertEqual(transport.send_outbound.await_args.args[0]["frames"],
                         [{"type": "failure", "code": "image_unavailable"}])
        await session.close()

    async def test_timeout_does_not_close_other_model_streams(self):
        self.assertEqual(engine.MODEL_TIMEOUT_SECONDS, 120)
        data = fixture()
        async def model(body):
            if body.get("slow"):
                await asyncio.sleep(10)
            yield {"type": "response.completed"}
        transport = SimpleNamespace(send_outbound=AsyncMock(return_value={"success": True}),
                                    disconnect=AsyncMock())
        session = engine.EngineSession(data, transport, model)
        session.active = True
        with patch.object(engine, "MODEL_TIMEOUT_SECONDS", .1):
            await asyncio.gather(session.step("slow", {"slow": True}), session.step("fast", {}))
        self.assertTrue(session.active)
        events = {item.args[0]["id"]: item.args[0]["frames"][-1]
                  for item in transport.send_outbound.await_args_list}
        self.assertEqual(events, {"slow": {"type": "failure", "code": "model_timeout"},
                                  "fast": {"type": "response.completed"}})
        await session.close()

    async def test_only_model_events_not_chat_or_credential_fields(self):
        data = fixture()
        async def model(body):
            for i in range(40):
                yield {"type": "response.output_text.delta", "sequence_number": i}
            yield {"type": "response.completed"}
        transport = SimpleNamespace(send_outbound=AsyncMock(return_value={"success": True}),
                                    disconnect=AsyncMock())
        session = engine.EngineSession(data, transport, model)
        session.active = True
        await session.step(str(uuid4()), {})
        actions = [item.args[0] for item in transport.send_outbound.await_args_list]
        self.assertTrue(all(a["op"] == "senler_engine_frames" and len(a["frames"]) <= 16 for a in actions))
        self.assertEqual(sum(len(a["frames"]) for a in actions), 41)
        self.assertNotIn(data["secret"], json.dumps(actions))
        await session.close()
