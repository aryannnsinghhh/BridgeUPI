from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Account(Base):
    __tablename__ = "accounts"

    vpa: Mapped[str] = mapped_column(String(128), primary_key=True)
    holder_name: Mapped[str] = mapped_column(String(128), nullable=False)
    balance_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("packet_hash", name="uq_transactions_packet_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    packet_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sender_vpa: Mapped[str] = mapped_column(String(128), nullable=False)
    receiver_vpa: Mapped[str] = mapped_column(String(128), nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    settled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    bridge_node_id: Mapped[str] = mapped_column(String(128), nullable=False)
    hop_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
