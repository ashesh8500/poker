"""BitChat-inspired decentralized mesh components for the Poker app.

This package provides a minimal implementation of the BitChat whitepaper
concepts adapted for synchronizing poker game state without a central server.

Layers:
    Application: Poker actions & state snapshots
    Session:     Packet framing, TTL, gossip, fragmentation (simplified)
    Encryption:  Noise_XX_25519_ChaChaPoly_SHA256 (skeleton implementation)
    Transport:   Bluetooth LE (planned) + dev loopback fallback

NOTE: The cryptographic code provided here is an initial scaffold and NOT yet
audited. Do not rely on it for sensitive data. It aims to mirror the structure
of the Swift implementation for incremental hardening.
"""

from .identity import IdentityManager

__all__ = ["IdentityManager", "MeshNode"]


def __getattr__(name):
    if name == "MeshNode":
        from .mesh_node import MeshNode  # local import for lazy load
        return MeshNode
    raise AttributeError(name)
