import json

from sqlalchemy import select

from app.db import session as db_session
from app.db.models import Account, Transaction


def _events(client, path):
    with client.stream("GET", path) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                yield json.loads(line[6:])


def test_three_bridges_surfacing_at_different_times_settle_exactly_once(client):
    client.post(
        "/api/demo/send",
        json={"senderVpa": "alice@demo", "receiverVpa": "bob@demo", "amount": 500, "pin": "1234", "ttl": 5},
    )
    client.post("/api/mesh/gossip")

    # Short delays keep the test fast; the dashboard preset uses 0/3/7 seconds.
    schedule = {"phone-stranger1": 0, "phone-stranger2": 0.2, "phone-stranger4": 0.4}
    configured = client.post("/api/mesh/bridges", json={"schedule": schedule})
    assert configured.status_code == 200
    assert configured.json()["schedule"] == {k: float(v) for k, v in schedule.items()}

    with db_session.SessionLocal() as db:
        alice_before = db.get(Account, "alice@demo").balance_paise
        bob_before = db.get(Account, "bob@demo").balance_paise

    events = list(_events(client, "/api/mesh/flush-staggered"))

    start = next(e for e in events if e["type"] == "start")
    assert start["uploadsScheduled"] == 3

    uploads = [e for e in events if e["type"] == "upload"]
    assert [u["bridgeNode"] for u in uploads] == ["phone-stranger1", "phone-stranger2", "phone-stranger4"]
    assert [u["outcome"] for u in uploads] == ["SETTLED", "DUPLICATE_DROPPED", "DUPLICATE_DROPPED"]

    # Every bridge carried the same packet, so every hash matches.
    assert len({u["packetHash"] for u in uploads}) == 1

    # Each upload waited for its own scheduled moment. Windows timer resolution
    # lets sleep() wake up to ~16ms early, so allow a small tolerance.
    for upload in uploads:
        assert upload["actualAtSeconds"] >= upload["scheduledAtSeconds"] - 0.05

    assert any(e["type"] == "done" for e in events)

    with db_session.SessionLocal() as db:
        assert db.get(Account, "alice@demo").balance_paise == alice_before - 50000
        assert db.get(Account, "bob@demo").balance_paise == bob_before + 50000
        assert len(db.scalars(select(Transaction)).all()) == 1


def test_configure_bridges_rejects_unknown_device(client):
    response = client.post("/api/mesh/bridges", json={"schedule": {"phone-nope": 1}})
    assert response.status_code == 400
    assert "phone-nope" in response.json()["detail"]


def test_reset_puts_every_phone_back_underground(client):
    client.post("/api/mesh/bridges", json={"schedule": {"phone-stranger1": 0, "phone-stranger2": 2}})
    client.post("/api/mesh/reset")

    devices = client.get("/api/mesh/state").json()["devices"]
    assert [d["deviceId"] for d in devices if d["hasInternet"]] == []


def test_no_phone_has_internet_before_bridges_are_nominated(client):
    devices = client.get("/api/mesh/state").json()["devices"]
    assert len(devices) == 5
    assert all(d["onlineAtSeconds"] is None for d in devices)

    stream = client.get("/api/mesh/flush-staggered")
    assert stream.status_code == 200
    assert '"uploadsScheduled": 0' in stream.text
