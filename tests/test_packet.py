from mesh.packet import BitchatPacket, MessageType


def test_packet_roundtrip():
    payload = b"hello world"
    pkt = BitchatPacket.build(
        mtype=MessageType.APP_ACTION,
        sender_fingerprint="a" * 64,
        payload=payload,
        ttl=5,
    )
    data = pkt.to_bytes()
    parsed = BitchatPacket.from_bytes(data)
    assert parsed.type == pkt.type
    assert parsed.payload == payload
    assert parsed.ttl == 5
