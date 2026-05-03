from __future__ import annotations

import time
import struct
from dataclasses import dataclass
from typing import Optional, ClassVar


class PacketFlags:
    HAS_RECIPIENT = 0x01
    HAS_SIGNATURE = 0x02
    IS_COMPRESSED = 0x04


class MessageType:
    # Core protocol
    HANDSHAKE_1 = 0x10
    HANDSHAKE_2 = 0x11
    HANDSHAKE_3 = 0x12
    PEER_ANNOUNCE = 0x20
    APP_ACTION = 0x30  # Poker action/event
    STATE_SNAPSHOT = 0x31
    DELIVERY_ACK = 0x40


BLOCK_SIZES = (256, 512, 1024, 2048)


def pad(data: bytes) -> bytes:
    """
    Pad data to obscure the true payload length. Padding bytes follow a PKCS7-like
    scheme but are limited to 1..255 so the pad length always fits inside a single byte.
    When the gap to the target block would exceed 255 bytes we cap the padding to 255,
    which still keeps the payload opaque while avoiding ValueError from bytes().
    """

    def _emit(buf: bytes, pad_len: int) -> bytes:
        pad_len = max(1, min(255, pad_len))
        return buf + bytes([pad_len]) * pad_len

    for size in BLOCK_SIZES:
        if len(data) < size:
            pad_len = size - len(data)
            return _emit(data, pad_len)
    # Cap overly large to next 4096 boundary
    size = ((len(data) + 4095) // 4096) * 4096
    pad_len = size - len(data)
    return _emit(data, pad_len)


def unpad(data: bytes) -> bytes:
    if not data:
        return data
    pad_len = data[-1]
    if pad_len == 0 or pad_len > len(data):
        return data  # invalid padding fallback
    return data[:-pad_len]


@dataclass
class BitchatPacket:
    version: int
    type: int
    ttl: int
    timestamp_ms: int
    flags: int
    sender_id: bytes  # 8 bytes
    recipient_id: Optional[bytes]
    payload: bytes
    signature: Optional[bytes]

    HEADER_STRUCT: ClassVar[struct.Struct] = struct.Struct(
        ">BBBQBH"  # version, type, ttl, timestamp, flags, payload_len
    )

    @staticmethod
    def truncate_peer_id(fingerprint_hex: str) -> bytes:
        return bytes.fromhex(fingerprint_hex)[:8]

    def to_bytes(self) -> bytes:
        payload_len = len(self.payload)
        header = self.HEADER_STRUCT.pack(
            self.version,
            self.type,
            self.ttl,
            self.timestamp_ms,
            self.flags,
            payload_len,
        )
        body = [header, self.sender_id]
        if self.flags & PacketFlags.HAS_RECIPIENT:
            assert self.recipient_id is not None
            body.append(self.recipient_id)
        body.append(self.payload)
        if self.flags & PacketFlags.HAS_SIGNATURE:
            assert self.signature is not None
            body.append(self.signature)
        return pad(b"".join(body))

    @classmethod
    def from_bytes(cls, data: bytes) -> "BitchatPacket":
        raw = unpad(data)
        header_size = cls.HEADER_STRUCT.size
        if len(raw) < header_size + 8:
            raise ValueError("packet too small")
        version, mtype, ttl, timestamp_ms, flags, payload_len = cls.HEADER_STRUCT.unpack(
            raw[:header_size]
        )
        off = header_size
        sender_id = raw[off : off + 8]
        off += 8
        recipient_id = None
        if flags & PacketFlags.HAS_RECIPIENT:
            recipient_id = raw[off : off + 8]
            off += 8
        payload = raw[off : off + payload_len]
        off += payload_len
        signature = None
        if flags & PacketFlags.HAS_SIGNATURE:
            signature = raw[off : off + 64]
            off += 64
        return cls(
            version=version,
            type=mtype,
            ttl=ttl,
            timestamp_ms=timestamp_ms,
            flags=flags,
            sender_id=sender_id,
            recipient_id=recipient_id,
            payload=payload,
            signature=signature,
        )

    @classmethod
    def build(
        cls,
        mtype: int,
        sender_fingerprint: str,
        payload: bytes,
        recipient_fingerprint: str | None = None,
        ttl: int = 5,
        sign_fn=None,
    ) -> "BitchatPacket":
        sender_id = cls.truncate_peer_id(sender_fingerprint)
        flags = 0
        recipient_id = None
        if recipient_fingerprint:
            flags |= PacketFlags.HAS_RECIPIENT
            recipient_id = cls.truncate_peer_id(recipient_fingerprint)
        signature = None
        if sign_fn:
            timestamp_ms = int(time.time() * 1000)
            base = (
                mtype.to_bytes(1, "big")
                + timestamp_ms.to_bytes(8, "big")
                + sender_id
                + (recipient_id or b"")
                + payload
            )
            signature = sign_fn(base)
            flags |= PacketFlags.HAS_SIGNATURE
        else:
            timestamp_ms = int(time.time() * 1000)
        return cls(
            version=1,
            type=mtype,
            ttl=ttl,
            timestamp_ms=timestamp_ms,
            flags=flags,
            sender_id=sender_id,
            recipient_id=recipient_id,
            payload=payload,
            signature=signature,
        )

    def clone_decrement_ttl(self) -> Optional["BitchatPacket"]:
        if self.ttl <= 1:
            return None
        return BitchatPacket(
            version=self.version,
            type=self.type,
            ttl=self.ttl - 1,
            timestamp_ms=self.timestamp_ms,
            flags=self.flags,
            sender_id=self.sender_id,
            recipient_id=self.recipient_id,
            payload=self.payload,
            signature=self.signature,
        )
