"""Separate, opt-in AI engine for the Senler cabinet. Registration requires Senler User MCP."""
import asyncio
import base64
from collections import deque
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from uuid import UUID

from .engine.profiles import MODEL_TIMEOUT_SECONDS

ROOT = Path(__file__).resolve().parent
TARGET = json.loads((ROOT / "engine/relay.json").read_text(encoding="utf-8"))
BASE = TARGET["base"]
PROJECT_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
ENGINE_MCP = TARGET.get("mcp") or json.loads((ROOT / "mcp-server.json").read_text(encoding="utf-8"))
PLATFORM = "senler-io"
ENGINE_PLATFORM = "senler-io-engine"
MAX_CONCURRENCY = 32
STREAM_FINISH_SECONDS = 10
USAGE_INTERVAL_SECONDS = 180


def plugin_version():
    try:
        match = re.search(r'^version: "(\d+\.\d+\.\d+)"$', (ROOT / "plugin.yaml").read_text(encoding="utf-8"), re.M)
        return match[1] if match else None
    except OSError:
        return None


PLUGIN_VERSION = plugin_version()
SCHEMA = {
    "name": "senler_engine",
    "description": (
        "Connect this Hermes profile as a model server to a Senler project. "
        "Only for an explicit interactive operator request. Pairing shares this profile's configured "
        "model capacity after Senler User MCP authorization. Complete next_calls in order. "
        "Only connect after an explicit request. Never use for event subscriptions."
    ),
    "parameters": {
        "type": "object", "additionalProperties": False, "required": ["action"],
        "properties": {
            "action": {"type": "string", "enum": ["connect", "status", "forget"]},
            "project": {"type": "string", "description": "Exact project UUID copied from the Senler agent editor for connect"},
        },
    },
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def settings_file(home):
    return Path(home) / TARGET["settings"]


def valid(data):
    return (isinstance(data, dict) and set(data) == {"client", "project", "secret"}
            and all(isinstance(data[k], str) and str(UUID(data[k])) == data[k] for k in ("client", "project"))
            and isinstance(data["secret"], str) and re.fullmatch("[a-f0-9]{64}", data["secret"]))


def read_settings(home):
    path = settings_file(home)
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 1024:
        raise ValueError("Invalid local engine settings")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not valid(data):
        raise ValueError("Invalid local engine settings")
    return data


def prepare(home, project):
    if not isinstance(project, str) or not PROJECT_ID.fullmatch(project):
        raise ValueError("Check project")
    existing = read_settings(home)
    body = {"project": project}
    if existing is not None:
        if existing["project"] != project:
            raise ValueError("This profile is already bound to another project")
        client = existing["client"]
        body.update(client=client, proof=hmac.new(existing["secret"].encode(),
                    ("resume:" + client).encode(), "sha256").hexdigest())
    request = urllib.request.Request(BASE + "initialize", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Senler-Engine": "1"})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=8) as response:
        data = json.loads(response.read(1025))
    registered = data.pop("registered")
    if type(registered) is not bool or not valid(data) or data["project"] != project or (existing is not None and data != existing):
        raise ValueError("Invalid registration")
    if existing is None:
        fd, temp = tempfile.mkstemp(dir=home, prefix=".senler-engine-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(data, file)
            os.link(temp, settings_file(home))
        finally:
            os.unlink(temp)
    # This is a public installation identity. No Relay key or OAuth token
    # crosses the operator's conversation or the MCP tool boundary.
    registration = {"tool": "register_hermes_engine", "server": ENGINE_MCP["name"],
                    "arguments": {"project_id": data["project"], "client_id": data["client"]}}
    return registration, existing is None, registered


def setup(action, project=None):
    from hermes_constants import get_hermes_home
    from .senler_relay_store import try_profile_lock
    home = get_hermes_home()
    if action == "status":
        return {"configured": bool(read_settings(home)), "check_connection": "Серверы Hermes в кабинете"}
    if action != "forget" and (action != "connect" or not isinstance(project, str)
                               or not PROJECT_ID.fullmatch(project)):
        return {"error": "Скопируйте команду с ID проекта из окна подключения Hermes в кабинете Senler."}
    lock = try_profile_lock(settings_file(home).with_suffix(".lock"))
    if lock is None:
        return {"error": "В этом профиле уже меняются настройки сервера Senler. Повторите после завершения."}
    with lock:
        if action == "forget":
            settings_file(home).unlink(missing_ok=True)
            return {"configured": False, "notice": "Удалите сервер и в кабинете Senler для отзыва ключа."}
        existing = read_settings(home)
        if existing and existing["project"] != project:
            return {"error": "Профиль уже связан с другим проектом. Для нового подключения используйте отдельный профиль Hermes."}
        return _connect(home, project)


def _connect(home, project):
    from hermes_cli.config import load_config_readonly, save_config
    from .senler_chat import _config_api, _prepare
    config = load_config_readonly()
    from .engine.profiles import capabilities
    try:
        capabilities(config)
    except ValueError:
        return {"error": "Настройте ChatGPT или совместимую модель в профиле Hermes."}
    auth = _prepare(_config_api(), ENGINE_MCP)
    was_enabled = config.get("platforms", {}).get(ENGINE_PLATFORM, {}).get("enabled") is True
    registration, created, registered = prepare(home, project)
    try:
        if not was_enabled:
            save_config({"platforms": {ENGINE_PLATFORM: {"enabled": True}}}, merge_existing=True)
            if load_config_readonly().get("platforms", {}).get(ENGINE_PLATFORM, {}).get("enabled") is not True:
                raise ValueError("Platform not enabled")
    except Exception:
        if created:
            settings_file(home).unlink(missing_ok=True)
        raise
    # A saved binding alone does not confirm the operator's access or a live socket.
    notice = ("Сервер уже зарегистрирован. Проверим права и доступность подключения через Senler."
              if registered else "Для регистрации сервера нужно подтвердить доступ через Senler.")
    return {
        "status": "verification_required" if registered else "registration_required",
        "server": ENGINE_MCP["name"], "project": project,
        "gateway_restart_required": not was_enabled,
        "next_calls": [*auth["next_calls"], registration],
        "message": (
            f"{notice} Run next_calls in order. Use Hermes manage_connections to authorize the Senler MCP. "
            "Stop on cancellation or failure. Discover register_hermes_engine on this exact MCP "
            "connection and pass its arguments unchanged. Do not ask the operator to copy anything. "
            "After the MCP confirms registered=true, report its online status. If offline, start or "
            "restart the Hermes gateway in this profile. The operator chooses the server in the editor."
        ),
    }


def manage(args, **kwargs):
    try:
        from tools.connectors.turn import CARD, connection_surface
        from gateway.session_context import get_session_env
        from .senler_relay_actions import _attempt
        if (connection_surface() != CARD or _attempt.get() is not None
                or get_session_env("HERMES_CRON_SESSION", "") or os.environ.get("HERMES_KANBAN_TASK")
                or not isinstance(args, dict) or set(args) - {"action", "project"}):
            return json.dumps({"error": "Use the operator's interactive Hermes chat."})
        return json.dumps(setup(args.get("action"), args.get("project")), ensure_ascii=False)
    except Exception:
        return json.dumps({"error": "Check the Senler cabinet, trusted TLS certificate and Hermes profile."})


def handle_command(args):
    try:
        if args.engine_action != "serve":
            result = setup(args.engine_action, args.project)
            print(json.dumps(result, ensure_ascii=False))
            return 1 if "error" in result else 0
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
        if not read_settings(home):
            raise ValueError("Connect first")
        asyncio.run(maintain(home))
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        print("Senler engine: check cabinet TLS, pairing and Hermes profile.", file=sys.stderr)
        return 1


async def run_model(body, home):
    """Hermes owns authentication. No shell, tool execution, webhook prompts or profile overrides."""
    import hermes_cli
    runner = Path(__file__).parent / "engine/hermes_step.py"
    root = Path(hermes_cli.__file__).resolve().parent.parent
    worker = await asyncio.create_subprocess_exec(
        sys.executable, "-IBu", str(runner), str(root),
        env=dict(os.environ, HERMES_HOME=str(home)),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2**21,
    )
    try:
        worker.stdin.write(json.dumps(body, ensure_ascii=False).encode())
        await worker.stdin.drain()
        worker.stdin.close()
        async for line in worker.stdout:
            yield json.loads(line)
    finally:
        if worker.returncode is None:
            try:
                worker.kill()
            except ProcessLookupError:
                pass
        await worker.wait()


class EngineSession:
    def __init__(self, data, transport, model):
        self.data, self.transport, self.model = data, transport, model
        self.jobs = {}
        self.tasks = set()
        self.active = False
        self.seen = deque(maxlen=128)

    async def send(self, op, **args):
        reply = await asyncio.wait_for(self.transport.send_outbound({"op": op, **args}), 8)
        if reply.get("success") is not True:
            raise ConnectionError("Engine relay refused the frame")
        return reply

    async def resolve_images(self, identifier, body):
        # Only the owning step may read its attachments. Never fetch a URL
        # or a local path supplied by a message, tool, or model.
        index = 0
        remaining = 8 * 1024 * 1024  # 6 MiB of image bytes, encoded as base64.
        for item in body.get("input", []):
            if item.get("role") != "user" or not isinstance(item.get("content"), list):
                continue
            for part in item["content"]:
                if part.get("type") != "input_image":
                    continue
                if index >= 8 or part.get("image_url") != f"senler-image:{index}":
                    raise ValueError("Invalid image reference")
                chunks = []
                while True:
                    reply = await self.send("senler_engine_frames", id=identifier, image=index)
                    chunk = reply.get("data")
                    if (reply.get("image") != index or not isinstance(chunk, str)
                            or not 0 < len(chunk) <= min(remaining, 524288)
                            or type(reply.get("last")) is not bool
                            or (not reply["last"] and len(chunk) != 524288)):
                        raise ValueError("Invalid image chunk")
                    remaining -= len(chunk)
                    chunks.append(chunk)
                    if reply["last"]:
                        break
                encoded = "".join(chunks)
                header = base64.b64decode(encoded[:16], validate=True)
                if header.startswith(b"\x89PNG\r\n\x1a\n"):
                    mime = "image/png"
                elif header.startswith(b"\xff\xd8\xff"):
                    mime = "image/jpeg"
                elif header.startswith(b"RIFF") and header[8:12] == b"WEBP":
                    mime = "image/webp"
                else:
                    raise ValueError("Unsupported image")
                part["image_url"] = f"data:{mime};base64,{encoded}"
                index += 1

    async def start(self, manifest=None):
        self.transport.set_inbound_handler(self.receive)
        await asyncio.wait_for(self.transport.connect(), 12)
        descriptor = await asyncio.wait_for(self.transport.handshake(), 8)
        if (descriptor.platform != PLATFORM or descriptor.contract_version != 1
                or set(descriptor.supported_ops) != {"senler_engine_ready", "senler_engine_frames"}):
            raise ValueError("Wrong Relay descriptor")
        self.active = True
        # Keep the original operation set. Old relays ignore the optional
        # version and never receive unsolicited status updates.
        reply = await self.send("senler_engine_ready", project=self.data["project"],
                                concurrency=MAX_CONCURRENCY, pluginVersion=PLUGIN_VERSION,
                                **(manifest or {}))
        return reply.get("usageReports") == 1

    async def report_usage(self, home):
        try:
            from .engine.health import read_usage
            usage = await asyncio.wait_for(asyncio.to_thread(read_usage, home), 25)
        except Exception:
            usage = {"state": "unavailable"}
        if self.active:
            try:
                await self.send("senler_engine_ready", project=self.data["project"], usage=usage)
            except Exception:
                # Status is advisory. Do not disconnect active model streams.
                pass

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def cancel_step(self, identifier, job):
        await asyncio.gather(job, return_exceptions=True)
        self.jobs.pop(identifier, None)
        if self.active:
            try:
                await self.send("senler_engine_frames", id=identifier, frames=[{"type": "cancelled"}])
            except Exception:
                self.active = False

    async def receive(self, event):
        # The native reader also resolves outbound ACKs. Never wait for inference on that reader.
        frame = json.loads(event.text)
        if not self.active or any(frame.get(k) != self.data[k] for k in ("client", "project")):
            return
        identifier = frame.get("id")
        if not isinstance(identifier, str) or not re.fullmatch("[a-f0-9-]{36}", identifier):
            return
        if frame.get("kind") == "cancel":
            job = self.jobs.get(identifier)
            if job:
                self.jobs[identifier] = None
                job.cancel()
                self.spawn(self.cancel_step(identifier, job))
            return
        if (frame.get("kind") != "step" or not isinstance(frame.get("body"), dict)
                or identifier in self.seen):
            return
        self.seen.append(identifier)
        if len(self.jobs) >= MAX_CONCURRENCY or len(self.tasks) >= 2 * MAX_CONCURRENCY:
            self.active = False
            return
        self.jobs[identifier] = self.spawn(self.step(identifier, frame["body"]))

    async def step(self, identifier, body):
        queue = asyncio.Queue(maxsize=32)

        async def produce():
            try:
                await self.resolve_images(identifier, body)
            except Exception:
                await queue.put({"type": "failure", "code": "image_unavailable"})
                return
            source = self.model(body)
            final = {"type": "failure"}
            try:
                async for event in source:
                    if event.get("type") in ("response.completed", "response.incomplete", "failure"):
                        final = event
                        break
                    await queue.put(event)
            except Exception:
                pass
            finally:
                await source.aclose()
            await queue.put(final)

        async def bounded_model():
            try:
                await asyncio.wait_for(produce(), MODEL_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                # The provider might already have accepted the call. Never mark it rejected.
                await queue.put({"type": "failure", "code": "model_timeout"})
            except Exception:
                # A stalled model must not disconnect the other streams.
                await queue.put({"type": "failure"})

        producer = asyncio.create_task(bounded_model())
        try:
            async def stream():
                # On Python 3.10 an outbound ACK can win the race with cancellation
                # inside wait_for(). Check again before waiting on an empty queue.
                while self.active and not (identifier in self.jobs and self.jobs[identifier] is None):
                    batch = [await queue.get()]
                    while len(batch) < 16 and not queue.empty():
                        batch.append(queue.get_nowait())
                    terminal = batch[-1].get("type") in ("response.completed", "response.incomplete", "failure")
                    if terminal:
                        # The worker is closed before produce() queues the terminal.
                        # Another step can arrive in the same read as its ACK.
                        self.jobs.pop(identifier, None)
                    await self.send("senler_engine_frames", id=identifier, frames=batch)
                    if terminal:
                        return
            await asyncio.wait_for(stream(), MODEL_TIMEOUT_SECONDS + STREAM_FINISH_SECONDS)
        except Exception:
            self.active = False
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)
            if self.jobs.get(identifier) is asyncio.current_task():
                self.jobs.pop(identifier, None)

    async def close(self):
        self.active = False
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.jobs.clear()
        await self.transport.disconnect(budget_s=3)


def transport_ready(transport):
    ready = getattr(transport, "is_platform_ready", None)
    if callable(ready):
        return ready(PLATFORM)
    # Older Desktop transports only signal socket loss by clearing _ws in
    # _read_loop. This is checked after the descriptor and ready ACK.
    return getattr(transport, "_ws", None) is not None and not transport.auth_revoked


async def maintain(home):
    """Reconnect the independent engine channel. Never replay a previous turn."""
    from gateway.relay.ws_transport import WebSocketRelayTransport
    from hermes_cli.config import load_config_readonly
    from .engine.profiles import capabilities
    delay = 1
    next_usage = 0
    loop = asyncio.get_running_loop()
    while True:
        session = None
        try:
            data = read_settings(home)
            if not data:
                await asyncio.sleep(4)
                continue
            transport = WebSocketRelayTransport(
                BASE + data["client"], PLATFORM, data["client"],
                gateway_id=data["client"], upgrade_secret=data["secret"], reconnect=False)
            # Always pin to the owning gateway profile. The WebSocket reader can
            # run outside its context on installations with multiplexed profiles.
            session = EngineSession(data, transport, lambda body: run_model(body, home))
            manifest = capabilities(load_config_readonly())
            reports = await session.start(manifest)
            delay = 1
            while session.active and transport_ready(transport) and read_settings(home) == data:
                if reports and "models" in manifest and loop.time() >= next_usage:
                    next_usage = loop.time() + USAGE_INTERVAL_SECONDS
                    session.spawn(session.report_usage(home))
                await asyncio.sleep(1)
        except Exception:
            delay = min(delay * 2, 30)
        finally:
            if session:
                try:
                    # The native disconnect helper can absorb CancelledError during
                    # bounded teardown. Keep cancellation of this supervisor separate.
                    await asyncio.shield(session.close())
                except Exception:
                    pass
        await asyncio.sleep(delay)
