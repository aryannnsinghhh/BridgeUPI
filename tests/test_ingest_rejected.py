from sqlalchemy import select

from app.core.demo import create_packet
from app.db import session as db_session
from app.db.models import Account, Transaction


def test_insufficient_funds_returns_rejected_and_records_ledger(client):
    packet = create_packet("dave@demo", "alice@demo", 1000, "1234", 5).model_dump()

    with db_session.SessionLocal() as db:
        dave_before = db.get(Account, "dave@demo").balance_paise
        alice_before = db.get(Account, "alice@demo").balance_paise

    response = client.post(
        "/api/bridge/ingest",
        json=packet,
        headers={"X-Bridge-Node-Id": "bridge-reject", "X-Hop-Count": "1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "REJECTED"
    assert body["reason"] == "insufficient_funds"
    assert body["transactionId"] is not None

    with db_session.SessionLocal() as db:
        dave_after = db.get(Account, "dave@demo").balance_paise
        alice_after = db.get(Account, "alice@demo").balance_paise
        tx = db.scalar(select(Transaction).where(Transaction.id == body["transactionId"]))

    assert dave_after == dave_before
    assert alice_after == alice_before
    assert tx is not None
    assert tx.status == "REJECTED"
    assert tx.sender_vpa == "dave@demo"
    assert tx.receiver_vpa == "alice@demo"
