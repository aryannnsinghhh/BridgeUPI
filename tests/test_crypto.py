from decimal import Decimal

from app.core.crypto import crypto_service
from app.core.schemas import PaymentInstruction


def test_encrypt_decrypt_round_trip(client):
    original = PaymentInstruction(
        senderVpa="alice@demo",
        receiverVpa="bob@demo",
        amount=Decimal("123.45"),
        pinHash="abcdef",
        nonce="nonce-1",
        signedAt=1760000000000,
    )

    ciphertext = crypto_service.encrypt(original)
    ciphertext_bytes = crypto_service.decode_ciphertext(ciphertext)
    decrypted = crypto_service.decrypt_bytes(ciphertext_bytes)

    assert decrypted.senderVpa == original.senderVpa
    assert decrypted.receiverVpa == original.receiverVpa
    assert decrypted.amount == original.amount
    assert decrypted.nonce == original.nonce
    assert decrypted.signedAt == original.signedAt
