from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Callable, Optional

from .identity import IdentityManager
from .packet import BitchatPacket, MessageType, PacketFlags
from .bloom import BloomFilter
from .transport import TransportFactory


class MeshNode:
    """Poker mesh node bridging local game state with decentralized gossip."""

    def __init__(
        self,
        apply_action: Callable[[dict], None],
        get_full_state: Callable[[], dict],
        on_state_received: Optional[Callable[[dict], None]] = None,
        transport_mode: str = "loopback",
    ) -> None:
        self.identity = IdentityManager().identity
        self.apply_action = apply_action
        self.get_full_state = get_full_state
        self.on_state_received = on_state_received or (lambda state: None)
        self.transport = TransportFactory(transport_mode).create()
        self.bloom = BloomFilter()
        self.running = False
        # Reliability tracking structures
        self._outstanding: dict[str, dict] = {}
        # Known peer signing keys: fingerprint->verify key (hex)
        self._peer_signing_keys: dict[str, str] = {}

    @property
    def fingerprint(self) -> str:
        return self.identity.fingerprint

    async def start(self):
        await self.transport.start(self._on_raw_packet)
        self.running = True
        asyncio.create_task(self._snapshot_loop())
        asyncio.create_task(self._retry_loop())
        asyncio.create_task(self._broadcast_peer_announce())

    async def _snapshot_loop(self):
        while self.running:
            await asyncio.sleep(15)
            await self.broadcast_state_snapshot()

    def _on_raw_packet(self, data: bytes):
        try:
            pkt = BitchatPacket.from_bytes(data)
        except Exception:
            return
        pid = pkt.sender_id + pkt.payload[:8]
        if pid in self.bloom:
            return
        self.bloom.add(pid)
        fwd = pkt.clone_decrement_ttl()
        if fwd:
            asyncio.create_task(self.transport.send(fwd.to_bytes()))
        # Verify signature if present and we know key
        if pkt.flags & PacketFlags.HAS_SIGNATURE:
            # Reconstruct base for signature
            base = (
                pkt.type.to_bytes(1, "big")
                + pkt.timestamp_ms.to_bytes(8, "big")
                + pkt.sender_id
                + (pkt.recipient_id or b"")
                + pkt.payload
            )
            sender_fpr_hex = pkt.sender_id.hex()
            # Map truncated id back to stored full keys (simple linear search)
            valid = False
            for full_fpr, verify_hex in self._peer_signing_keys.items():
                if full_fpr.startswith(sender_fpr_hex):
                    try:
                        from nacl import signing
                        vk = signing.VerifyKey(bytes.fromhex(verify_hex))
                        vk.verify(base, pkt.signature or b"")
                        valid = True
                    except Exception:
                        valid = False
                    break
            if not valid:
                return  # drop unsigned/invalid packets
        if pkt.type == MessageType.PEER_ANNOUNCE:
            try:
                info = json.loads(pkt.payload.decode("utf-8"))
                fpr = info.get("fingerprint")
                s_pub = info.get("signing_pub")
                if fpr and s_pub:
                    self._peer_signing_keys[fpr] = s_pub
            except Exception:
                return
        elif pkt.type == MessageType.APP_ACTION:
            try:
                action = json.loads(pkt.payload.decode("utf-8"))
            except Exception:
                return
            if action.get("origin") == self.fingerprint:
                return
            self.apply_action(action)
            # Send ack
            if "id" in action:
                asyncio.create_task(self._send_ack(action["id"]))
        elif pkt.type == MessageType.DELIVERY_ACK:
            try:
                ack = json.loads(pkt.payload.decode("utf-8"))
            except Exception:
                return
            aid = ack.get("ack")
            if aid and aid in self._outstanding:
                self._outstanding.pop(aid, None)
        elif pkt.type == MessageType.STATE_SNAPSHOT:
            try:
                snap = json.loads(pkt.payload.decode("utf-8"))
            except Exception:
                return
            self.on_state_received(snap)

    async def broadcast_action(self, action: dict):
        action = dict(action)
        action.setdefault("id", uuid.uuid4().hex)
        action.setdefault("ts", int(time.time() * 1000))
        action.setdefault("origin", self.fingerprint)
        payload = json.dumps(action, separators=(",", ":")).encode()
        pkt = BitchatPacket.build(
            mtype=MessageType.APP_ACTION,
            sender_fingerprint=self.fingerprint,
            payload=payload,
            ttl=5,
            sign_fn=self._sign,
        )
        await self.transport.send(pkt.to_bytes())
        self.apply_action(action)
        self._outstanding[action["id"]] = {"action": action, "attempts": 0, "last": time.time()}

    async def broadcast_state_snapshot(self):
        snapshot = self.get_full_state()
        payload = json.dumps({"snapshot": snapshot, "origin": self.fingerprint}).encode()
        pkt = BitchatPacket.build(
            mtype=MessageType.STATE_SNAPSHOT,
            sender_fingerprint=self.fingerprint,
            payload=payload,
            ttl=3,
            sign_fn=self._sign,
        )
        await self.transport.send(pkt.to_bytes())

    async def _broadcast_peer_announce(self):
        desc = {
            "fingerprint": self.fingerprint,
            "signing_pub": bytes(self.identity.signing_public).hex(),
        }
        payload = json.dumps(desc, separators=(",", ":")).encode()
        pkt = BitchatPacket.build(
            mtype=MessageType.PEER_ANNOUNCE,
            sender_fingerprint=self.fingerprint,
            payload=payload,
            ttl=5,
            sign_fn=self._sign,
        )
        await self.transport.send(pkt.to_bytes())

    async def _send_ack(self, action_id: str):
        payload = json.dumps({"ack": action_id}, separators=(",", ":")).encode()
        pkt = BitchatPacket.build(
            mtype=MessageType.DELIVERY_ACK,
            sender_fingerprint=self.fingerprint,
            payload=payload,
            ttl=3,
            sign_fn=self._sign,
        )
        await self.transport.send(pkt.to_bytes())

    async def _retry_loop(self):
        while self.running:
            await asyncio.sleep(5)
            now = time.time()
            to_retry = [aid for aid, meta in self._outstanding.items() if now - meta["last"] > 5 and meta["attempts"] < 3]
            for aid in to_retry:
                meta = self._outstanding.get(aid)
                if not meta:
                    continue
                action = meta["action"]
                payload = json.dumps(action, separators=(",", ":")).encode()
                pkt = BitchatPacket.build(
                    mtype=MessageType.APP_ACTION,
                    sender_fingerprint=self.fingerprint,
                    payload=payload,
                    ttl=5,
                    sign_fn=self._sign,
                )
                await self.transport.send(pkt.to_bytes())
                meta["attempts"] += 1
                meta["last"] = now
            # Drop permanently failed
            failed = [aid for aid, meta in self._outstanding.items() if meta["attempts"] >= 3]
            for aid in failed:
                self._outstanding.pop(aid, None)

    # Signing helper
    def _sign(self, data: bytes) -> bytes:
        return self.identity.signing_private.sign(data).signature
