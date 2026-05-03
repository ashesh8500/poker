from __future__ import annotations

import os
import json
import hashlib
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

from nacl import public, signing

IDENTITY_DIR = Path(os.environ.get("POKER_MESH_STATE", ".mesh_state"))
IDENTITY_DIR.mkdir(exist_ok=True)


@dataclass
class Identity:
    noise_private: public.PrivateKey
    noise_public: public.PublicKey
    signing_private: signing.SigningKey
    signing_public: signing.VerifyKey

    @property
    def fingerprint(self) -> str:
        # SHA256(noise_static_public)
        return hashlib.sha256(bytes(self.noise_public)).hexdigest()

    def to_json(self) -> dict:
        return {
            "noise_private": bytes(self.noise_private).hex(),
            "signing_private": bytes(self.signing_private).hex(),
        }

    @staticmethod
    def from_json(data: dict) -> "Identity":
        noise_priv = public.PrivateKey(bytes.fromhex(data["noise_private"]))
        sign_priv = signing.SigningKey(bytes.fromhex(data["signing_private"]))
        return Identity(
            noise_private=noise_priv,
            noise_public=noise_priv.public_key,
            signing_private=sign_priv,
            signing_public=sign_priv.verify_key,
        )


class IdentityManager:
    """Manages persistent identity keys & social metadata (simplified)."""

    def __init__(self, path: Path | None = None):
        self._path = (path or IDENTITY_DIR) / "identity.json"
        self._identity: Optional[Identity] = None
        self._load_or_create()

    def _load_or_create(self):
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text())
                self._identity = Identity.from_json(data)
                return
            except Exception:
                pass  # fall through to regenerate
        # Create new
        noise_priv = public.PrivateKey.generate()
        sign_priv = signing.SigningKey.generate()
        ident = Identity(
            noise_private=noise_priv,
            noise_public=noise_priv.public_key,
            signing_private=sign_priv,
            signing_public=sign_priv.verify_key,
        )
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(ident.to_json()))
        os.replace(tmp, self._path)
        self._identity = ident

    @property
    def identity(self) -> Identity:
        assert self._identity is not None
        return self._identity

    def export_public_descriptor(self) -> dict:
        ident = self.identity
        return {
            "fingerprint": ident.fingerprint,
            "noise_pub": bytes(ident.noise_public).hex(),
            "signing_pub": bytes(ident.signing_public).hex(),
        }

    # Convenience
    def sign(self, data: bytes) -> bytes:
        return self.identity.signing_private.sign(data).signature

    def verify(self, signing_pub_hex: str, data: bytes, sig: bytes) -> bool:
        try:
            vk = signing.VerifyKey(bytes.fromhex(signing_pub_hex))
            vk.verify(data, sig)
            return True
        except Exception:
            return False
