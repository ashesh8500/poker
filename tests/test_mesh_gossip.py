import asyncio
import pytest
from mesh.mesh_node import MeshNode


@pytest.mark.asyncio
async def test_mesh_action_gossip():
    received = []

    def apply_action(a):
        received.append(a)

    def dummy_state():
        return {"n": 1}

    n1 = MeshNode(apply_action=lambda a: None, get_full_state=dummy_state, transport_mode="loopback")
    n2 = MeshNode(apply_action=apply_action, get_full_state=dummy_state, transport_mode="loopback")
    await n1.start()
    await n2.start()
    await n1.broadcast_action({"action": "test", "value": 42})
    await asyncio.sleep(0.3)
    assert any(a.get("action") == "test" for a in received)
