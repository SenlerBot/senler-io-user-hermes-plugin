"""Lifecycle only. Engine inputs are never dispatched as inbound user messages."""
import asyncio

from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter, SendResult
from hermes_constants import get_hermes_home

from .senler_engine import ENGINE_PLATFORM, maintain


class EnginePlatform(BasePlatformAdapter):
    def __init__(self, config):
        super().__init__(config, Platform(ENGINE_PLATFORM))
        self.task = None

    async def connect(self, *, is_reconnect=False):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(maintain(get_hermes_home()))
        self._running = True
        self._mark_connected()
        return True

    async def disconnect(self):
        self._running = False
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def get_chat_info(self, chat_id):
        return {"name": "Senler AI", "type": "dm"}

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=False, error="Senler AI has no chat delivery channel")
