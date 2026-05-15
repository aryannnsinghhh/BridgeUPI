import base64


def test_tampered_ciphertext_is_rejected_and_does_not_settle(client):
    before_accounts = {row["vpa"]: row["balance"] for row in client.get("/api/accounts").json()}
    packet = client.post(
        "/api/demo/send",
        json={"senderVpa": "alice@demo", "receiverVpa": "bob@demo", "amount": 50, "pin": "1234", "ttl": 5},
    ).json()

    mesh_state = client.get("/api/mesh/state").json()
    assert mesh_state["devices"][0]["packetCount"] == 1

    # Build a fresh packet through the demo API state and tamper with ciphertext bytes.
    # The dashboard flow hides the ciphertext except for a preview, so tests create one directly.
    from app.core.demo import create_packet

    direct_packet = create_packet("alice@demo", "bob@demo", 50, "1234", 5).model_dump()
    raw = bytearray(base64.b64decode(direct_packet["ciphertext"]))
    raw[len(raw) // 2] ^= 1
    direct_packet["ciphertext"] = base64.b64encode(raw).decode("ascii")

    response = client.post("/api/bridge/ingest", json=direct_packet, headers={"X-Bridge-Node-Id": "bridge-x"})
    assert response.status_code == 200
    assert response.json()["outcome"] == "INVALID"

    after_accounts = {row["vpa"]: row["balance"] for row in client.get("/api/accounts").json()}
    assert after_accounts == before_accounts
    assert client.get("/api/transactions").json() == []
