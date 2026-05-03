"""Minimal Noise XX pattern scaffold (NOT production ready).

Implements a simplistic three-step handshake to derive two symmetric keys for
transport encryption. It does NOT yet implement full cipher state management
or rekey schedule from the whitepaper. Use only for experimentation.
"""
from __future__ import annotations

import hmac
import hashlib
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from nacl import public

PROTOCOL_NAME = b"Noise_XX_25519_ChaChaPoly_SHA256_POKER"


def hkdf(chaining_key: bytes, input_key_material: bytes, info: bytes, length=64) -> bytes:
    prk = hmac.new(chaining_key, input_key_material, hashlib.sha256).digest()
    t = b""
    okm = b""
    counter = 1
    while len(okm) < length:
        t = hmac.new(prk, t + info + bytes([counter]), hashlib.sha256).digest()
        okm += t
        counter += 1
    return okm[:length]


@dataclass
class TransportKeys:
    send_key: bytes
    recv_key: bytes


class NoiseXXInitiator:
    def __init__(self, static_priv: public.PrivateKey):
        self.s_priv = static_priv
        self.e_priv: Optional[public.PrivateKey] = None
        self.remote_static: Optional[public.PublicKey] = None
        self.ck = hashlib.sha256(PROTOCOL_NAME).digest()

    def start(self) -> bytes:
        self.e_priv = public.PrivateKey.generate()
        return bytes(self.e_priv.public_key)

    def recv_handshake2(self, payload: bytes) -> bytes:
        if not self.e_priv:
            raise ValueError("handshake not started")
        e_r = public.PublicKey(payload[:32])
        box_secret1 = self.e_priv.exchange(e_r)  # ee
        k_material = hkdf(self.ck, box_secret1, b"step2")
        temp_key = k_material[:32]
        aead = ChaCha20Poly1305(temp_key)
        enc_static = payload[32:]
        s_r = aead.decrypt(b"\x00" * 12, enc_static, None)
        self.remote_static = public.PublicKey(s_r)
        secret2 = self.e_priv.exchange(self.remote_static)
        k2 = hkdf(self.ck, secret2, b"step2b")
        self.ck = k2[32:64]
        aead2 = ChaCha20Poly1305(k2[:32])
        enc_s_i = aead2.encrypt(b"\x00" * 12, bytes(self.s_priv.public_key), None)
        final = hkdf(self.ck, secret2, b"final")
        self.send_key = final[:32]
        self.recv_key = final[32:64]
        return enc_s_i

    def get_transport_keys(self) -> TransportKeys:
        return TransportKeys(self.send_key, self.recv_key)


class NoiseXXResponder:
    def __init__(self, static_priv: public.PrivateKey):
        self.s_priv = static_priv
        self.e_priv: Optional[public.PrivateKey] = None
        self.remote_ephemeral: Optional[public.PublicKey] = None
        self.remote_static: Optional[public.PublicKey] = None
        self.ck = hashlib.sha256(PROTOCOL_NAME).digest()
        self.send_key = None
        self.recv_key = None

    def recv_handshake1(self, payload: bytes) -> bytes:
        self.remote_ephemeral = public.PublicKey(payload)
        self.e_priv = public.PrivateKey.generate()
        secret1 = self.e_priv.exchange(self.remote_ephemeral)  # ee
        k_material = hkdf(self.ck, secret1, b"step2")
        temp_key = k_material[:32]
        aead = ChaCha20Poly1305(temp_key)
        enc_static = aead.encrypt(b"\x00" * 12, bytes(self.s_priv.public_key), None)
        return bytes(self.e_priv.public_key) + enc_static

    def recv_handshake3(self, payload: bytes):
        if not self.e_priv or not self.remote_ephemeral:
            raise ValueError("handshake state invalid")
        secret1 = self.e_priv.exchange(self.remote_ephemeral)
        k_material = hkdf(self.ck, secret1, b"step2")
        temp_key = k_material[:32]
        ChaCha20Poly1305(temp_key)  # mirror initiator path
        secret2 = self.s_priv.exchange(self.remote_ephemeral)
        k2 = hkdf(self.ck, secret2, b"step2b")
        aead2 = ChaCha20Poly1305(k2[:32])
        s_i = aead2.decrypt(b"\x00" * 12, payload, None)
        self.remote_static = public.PublicKey(s_i)
        final = hkdf(k2[32:64], secret2, b"final")
        self.recv_key = final[:32]
        self.send_key = final[32:64]

    def get_transport_keys(self) -> TransportKeys:
        return TransportKeys(self.send_key, self.recv_key)


class TransportCipher:
    def __init__(self, send_key: bytes, recv_key: bytes):
        self._send = ChaCha20Poly1305(send_key)
        self._recv = ChaCha20Poly1305(recv_key)
        self._send_nonce = 0
        self._recv_nonce = 0

    def _n(self, n: int) -> bytes:
        return n.to_bytes(12, "big")

    def encrypt(self, plaintext: bytes, aad: bytes = b"") -> bytes:
        ct = self._send.encrypt(self._n(self._send_nonce), plaintext, aad)
        self._send_nonce += 1
        return ct

    def decrypt(self, ciphertext: bytes, aad: bytes = b"") -> bytes:
        pt = self._recv.decrypt(self._n(self._recv_nonce), ciphertext, aad)
        self._recv_nonce += 1
        return pt
