import hashlib
import time
import uuid
from decimal import Decimal

from app.core.config import settings
from app.core.crypto import crypto_service
from app.core.schemas import MeshPacket, PaymentInstruction


def amount_to_paise(amount: Decimal) -> int:
    return int((amount * Decimal("100")).quantize(Decimal("1")))


def paise_to_amount(paise: int) -> str:
    return f"{Decimal(paise) / Decimal('100'):.2f}"


def create_packet(sender_vpa: str, receiver_vpa: str, amount: Decimal, pin: str, ttl: int | None = None) -> MeshPacket:
    instruction = PaymentInstruction(
        senderVpa=sender_vpa,
        receiverVpa=receiver_vpa,
        amount=amount,
        pinHash=hashlib.sha256(pin.encode("utf-8")).hexdigest(),
        nonce=str(uuid.uuid4()),
        signedAt=int(time.time() * 1000),
    )
    ciphertext = crypto_service.encrypt(instruction)
    return MeshPacket(
        packetId=str(uuid.uuid4()),
        ttl=ttl if ttl is not None else settings.default_ttl,
        createdAt=int(time.time() * 1000),
        ciphertext=ciphertext,
    )
