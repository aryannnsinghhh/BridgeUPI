from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class PaymentInstruction(BaseModel):
    senderVpa: str
    receiverVpa: str
    amount: Decimal
    pinHash: str
    nonce: str
    signedAt: int


class MeshPacket(BaseModel):
    packetId: str
    ttl: int = Field(ge=0)
    createdAt: int
    ciphertext: str


class DemoSendRequest(BaseModel):
    senderVpa: str
    receiverVpa: str
    amount: Decimal
    pin: str
    ttl: int | None = None
    startDevice: str | None = None


class BridgeScheduleRequest(BaseModel):
    """Maps device id -> seconds after flush when that phone gets a signal."""

    schedule: dict[str, float]


class IngestResult(BaseModel):
    outcome: Literal["SETTLED", "REJECTED", "DUPLICATE_DROPPED", "INVALID"]
    packetHash: str
    reason: str | None
    transactionId: int | None
