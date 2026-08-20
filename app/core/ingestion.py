from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import crypto_service
from app.core.demo import amount_to_paise
from app.core.schemas import IngestResult, MeshPacket, PaymentInstruction
from app.db.models import Account, Transaction


def ingest_packet(db: Session, packet: MeshPacket, bridge_node_id: str, hop_count: int) -> IngestResult:
    try:
        ciphertext_bytes = crypto_service.decode_ciphertext(packet.ciphertext)
    except Exception:
        return IngestResult(outcome="INVALID", packetHash="?", reason="invalid_base64", transactionId=None)

    packet_hash = crypto_service.hash_ciphertext_bytes(ciphertext_bytes)

    if _transaction_exists(db, packet_hash):
        return IngestResult(outcome="DUPLICATE_DROPPED", packetHash=packet_hash, reason=None, transactionId=None)

    # End the read-only transaction opened by the existence check so the
    # settlement below has one explicit transaction boundary.
    db.rollback()

    try:
        instruction = crypto_service.decrypt_bytes(ciphertext_bytes)
    except Exception:
        return IngestResult(outcome="INVALID", packetHash=packet_hash, reason="decryption_failed", transactionId=None)

    stale_reason = _freshness_failure(instruction.signedAt)
    if stale_reason:
        return IngestResult(outcome="INVALID", packetHash=packet_hash, reason=stale_reason, transactionId=None)

    try:
        with db.begin():
            tx = settle(db, instruction, packet_hash, bridge_node_id, hop_count)
            db.flush()
            transaction_id = tx.id
            outcome = tx.status
            reason = "insufficient_funds" if tx.status == "REJECTED" else None
    except IntegrityError:
        db.rollback()
        return IngestResult(outcome="DUPLICATE_DROPPED", packetHash=packet_hash, reason=None, transactionId=None)
    except ValueError as exc:
        db.rollback()
        return IngestResult(outcome="INVALID", packetHash=packet_hash, reason=str(exc), transactionId=None)

    return IngestResult(outcome=outcome, packetHash=packet_hash, reason=reason, transactionId=transaction_id)


def settle(
    db: Session,
    instruction: PaymentInstruction,
    packet_hash: str,
    bridge_node_id: str,
    hop_count: int,
) -> Transaction:
    sender = db.get(Account, instruction.senderVpa)
    receiver = db.get(Account, instruction.receiverVpa)
    if sender is None:
        raise ValueError(f"unknown_sender:{instruction.senderVpa}")
    if receiver is None:
        raise ValueError(f"unknown_receiver:{instruction.receiverVpa}")

    amount_paise = amount_to_paise(instruction.amount)
    if amount_paise <= 0:
        raise ValueError("amount_must_be_positive")

    # Debit and the sufficient-funds check happen in ONE statement. Reading the
    # balance into Python and writing back a computed number lets two concurrent
    # settlements both read the old value and clobber each other's write.
    debited = db.execute(
        update(Account)
        .where(Account.vpa == instruction.senderVpa, Account.balance_paise >= amount_paise)
        .values(balance_paise=Account.balance_paise - amount_paise, version=Account.version + 1)
        .execution_options(synchronize_session=False)
    )

    if debited.rowcount == 1:
        status = "SETTLED"
        db.execute(
            update(Account)
            .where(Account.vpa == instruction.receiverVpa)
            .values(balance_paise=Account.balance_paise + amount_paise, version=Account.version + 1)
            .execution_options(synchronize_session=False)
        )
    else:
        status = "REJECTED"

    tx = Transaction(
        packet_hash=packet_hash,
        sender_vpa=instruction.senderVpa,
        receiver_vpa=instruction.receiverVpa,
        amount_paise=amount_paise,
        signed_at=datetime.fromtimestamp(instruction.signedAt / 1000, tz=timezone.utc),
        settled_at=datetime.now(timezone.utc),
        bridge_node_id=bridge_node_id,
        hop_count=hop_count,
        status=status,
    )
    db.add(tx)
    return tx


def _transaction_exists(db: Session, packet_hash: str) -> bool:
    stmt = select(Transaction.id).where(Transaction.packet_hash == packet_hash).limit(1)
    return db.scalar(stmt) is not None


def _freshness_failure(signed_at_millis: int) -> str | None:
    now_millis = int(datetime.now(timezone.utc).timestamp() * 1000)
    age_seconds = (now_millis - signed_at_millis) // 1000
    if age_seconds > settings.packet_max_age_seconds:
        return "stale_packet"
    if age_seconds < -300:
        return "future_dated"
    return None
