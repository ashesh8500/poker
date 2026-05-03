from __future__ import annotations

import asyncio
from typing import Callable, Dict, Optional


class DevLoopbackBus:
    _subscribers: Dict[str, "LoopbackPeer"] = {}
    _lock = asyncio.Lock()

    @classmethod
    async def register(cls, peer: "LoopbackPeer"):
        async with cls._lock:
            cls._subscribers[peer.peer_id] = peer

    @classmethod
    async def broadcast(cls, sender: str, data: bytes):
        async with cls._lock:
            targets = [p for pid, p in cls._subscribers.items() if pid != sender]
        for t in targets:
            await t.incoming.put(data)


class LoopbackPeer:
    def __init__(self):
        import uuid
        self.peer_id = uuid.uuid4().hex[:8]
        self.incoming: asyncio.Queue[bytes] = asyncio.Queue()
        self._recv_task: Optional[asyncio.Task] = None

    async def start(self, on_packet: Callable[[bytes], None]):
        await DevLoopbackBus.register(self)

        async def _runner():
            while True:
                data = await self.incoming.get()
                try:
                    on_packet(data)
                except Exception:
                    pass

        self._recv_task = asyncio.create_task(_runner())

    async def send(self, data: bytes):
        await DevLoopbackBus.broadcast(self.peer_id, data)

    async def close(self):
        if self._recv_task:
            self._recv_task.cancel()


class TransportFactory:
    def __init__(self, mode: str = "loopback"):
        self.mode = mode

    def create(self):
        if self.mode == "loopback":
            return LoopbackPeer()
        raise NotImplementedError("Only loopback transport scaffold is implemented")
