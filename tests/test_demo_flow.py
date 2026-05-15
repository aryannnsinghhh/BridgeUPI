def test_dashboard_demo_flow_end_to_end(client):
    send = client.post(
        "/api/demo/send",
        json={"senderVpa": "alice@demo", "receiverVpa": "bob@demo", "amount": 500, "pin": "1234", "ttl": 5},
    )
    assert send.status_code == 200
    assert send.json()["injectedAt"] == "phone-alice"

    first_gossip = client.post("/api/mesh/gossip")
    second_gossip = client.post("/api/mesh/gossip")
    assert first_gossip.status_code == 200
    assert second_gossip.status_code == 200

    state = client.get("/api/mesh/state").json()
    assert any(device["deviceId"] == "phone-bridge" and device["packetCount"] == 1 for device in state["devices"])

    flush = client.post("/api/mesh/flush")
    assert flush.status_code == 200
    results = flush.json()["results"]
    assert len(results) == 1
    assert results[0]["outcome"] == "SETTLED"

    transactions = client.get("/api/transactions").json()
    assert len(transactions) == 1
    assert transactions[0]["senderVpa"] == "alice@demo"
    assert transactions[0]["receiverVpa"] == "bob@demo"
    assert transactions[0]["amount"] == "500.00"
