from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.core.demo import create_packet
from app.db import session as db_session
from app.db.models import Account, Transaction


def test_concurrent_distinct_payments_from_one_account_all_debit(client):
    """Two different payments settling at the same instant must both move money.

    Regression: settle() used to read balance_paise into Python and write back a
    computed value, so two concurrent settlements read the same starting balance
    and the second UPDATE silently clobbered the first. Two SETTLED ledger rows,
    one debit.
    """
    # Distinct nonces -> distinct ciphertexts -> distinct hashes. The packet-hash
    # UNIQUE constraint does NOT serialise these, so the debit itself must be safe.
    packets = [create_packet("alice@demo", "bob@demo", 100, "1234", 5).model_dump() for _ in range(4)]
    assert len({p["ciphertext"] for p in packets}) == 4

    with db_session.SessionLocal() as db:
        alice_before = db.get(Account, "alice@demo").balance_paise
        bob_before = db.get(Account, "bob@demo").balance_paise
        tx_before = db.scalar(select(func.count()).select_from(Transaction))

    def deliver(index_and_packet):
        index, packet = index_and_packet
        response = client.post(
            "/api/bridge/ingest",
            json=packet,
            headers={"X-Bridge-Node-Id": f"bridge-{index}", "X-Hop-Count": "2"},
        )
        assert response.status_code == 200
        return response.json()["outcome"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(deliver, enumerate(packets)))

    assert outcomes == ["SETTLED"] * 4

    with db_session.SessionLocal() as db:
        alice_after = db.get(Account, "alice@demo").balance_paise
        bob_after = db.get(Account, "bob@demo").balance_paise
        tx_after = db.scalar(select(func.count()).select_from(Transaction))

    assert alice_after == alice_before - 4 * 10000
    assert bob_after == bob_before + 4 * 10000
    assert tx_after == tx_before + 4


def test_concurrent_payments_cannot_overdraw(client):
    """Dave has Rs.500. Six concurrent Rs.100 payments: at most five may settle."""
    packets = [create_packet("dave@demo", "carol@demo", 100, "1234", 5).model_dump() for _ in range(6)]

    with db_session.SessionLocal() as db:
        dave_before = db.get(Account, "dave@demo").balance_paise

    def deliver(index_and_packet):
        index, packet = index_and_packet
        return client.post(
            "/api/bridge/ingest",
            json=packet,
            headers={"X-Bridge-Node-Id": f"bridge-{index}"},
        ).json()["outcome"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(deliver, enumerate(packets)))

    settled = outcomes.count("SETTLED")

    with db_session.SessionLocal() as db:
        dave_after = db.get(Account, "dave@demo").balance_paise

    assert settled == 5
    assert outcomes.count("REJECTED") == 1
    assert dave_after == dave_before - settled * 10000
    assert dave_after >= 0
