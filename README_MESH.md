# Decentralized Mesh Poker Extension

This project extends the original centralized FastAPI poker table with a BitChat-inspired decentralized gossip layer.

## Layers

1. **Application**: Poker actions (join, bet, fold, etc.) + periodic state snapshots.
2. **Session**: Packet framing (`BitchatPacket`) with TTL + Bloom filter deduplication.
3. **Security**: Ed25519 signing for authenticity & integrity (confidentiality deferred until transport encryption added).
4. **Transport**: Development loopback bus (in-process). Planned: Bluetooth LE via `bleak` + Noise XX.

## Key Components

| File | Purpose |
|------|---------|
| `mesh/identity.py` | Persistent static Noise/Ed25519 keys + fingerprints |
| `mesh/packet.py` | Compact padded packet format with signature & TTL |
| `mesh/bloom.py` | Probabilistic duplicate suppression |
| `mesh/mesh_node.py` | Core gossip node: announce, sign, relay, reliability (ACK + retry) |
| `mesh/noise_xx.py` | Scaffold for Noise XX handshake (not wired yet) |
| `mesh/transport.py` | Loopback transport; placeholder for BLE adapter |

## Reliability

Outgoing actions are tracked until an ACK is received (or 3 retry attempts). Retries fire every 5s. ACKs contain `{ "ack": <action_id> }`.

## Security Roadmap

Current:
* Ed25519 signatures (authenticity, integrity)
* Padding to coarse block sizes

Planned:
* Noise XX handshake for symmetric link keys
* ChaCha20-Poly1305 encryption per link
* Rekey & replay protection windows
* Optional LZ4 compression for large snapshots

## Usage

Run the server:
```bash
uvicorn app.main:app --reload
```
Get local fingerprint:
```bash
curl http://127.0.0.1:8000/fingerprint
```

## Tests
```bash
pytest -q
```

## Limitations
* No payload confidentiality yet.
* Loopback bus = broadcast; no selective encryption.
* Noise scaffold unused; BLE not implemented.

## Next Steps
1. BLE transport implementation.
2. Integrate Noise XX & encrypt payloads.
3. Fragmentation + compression.
4. Trust scoring & blocking.

---
Experimental prototype; not production ready.
