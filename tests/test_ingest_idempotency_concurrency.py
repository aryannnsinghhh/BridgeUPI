from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.core.demo import create_packet
from app.db import session as db_session
from app.db.models import Account, Transaction


def test_single_packet_delivered_by_three_bridges_settles_exactly_once(client):
    packet = create_packet("alice@demo", "bob@demo", 100, "1234", 5).model_dump()

    with db_session.SessionLocal() as db:
        alice_before = db.get(Account, "alice@demo").balance_paise
        bob_before = db.get(Account, "bob@demo").balance_paise
        tx_count_before = db.scalar(select(func.count()).select_from(Transaction))

    def post_from_bridge(index: int) -> str:
        response = client.post(
            "/api/bridge/ingest",
            json=packet,
            headers={"X-Bridge-Node-Id": f"bridge-{index}", "X-Hop-Count": "3"},
        )
        assert response.status_code == 200
        return response.json()["outcome"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(post_from_bridge, range(3)))

    print(f"concurrency outcomes: SETTLED={outcomes.count('SETTLED')} DUPLICATE_DROPPED={outcomes.count('DUPLICATE_DROPPED')}")
    assert outcomes.count("SETTLED") == 1
    assert outcomes.count("DUPLICATE_DROPPED") == 2

    with db_session.SessionLocal() as db:
        alice_after = db.get(Account, "alice@demo").balance_paise
        bob_after = db.get(Account, "bob@demo").balance_paise
        txs = db.scalars(select(Transaction)).all()

    assert alice_after == alice_before - 10000
    assert bob_after == bob_before + 10000
    assert len(txs) == tx_count_before + 1
