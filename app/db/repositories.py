from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Account, Transaction


DEMO_ACCOUNTS = [
    ("alice@demo", "Alice", 500000),
    ("bob@demo", "Bob", 100000),
    ("carol@demo", "Carol", 250000),
    ("dave@demo", "Dave", 50000),
]


def seed_demo_accounts(db: Session) -> None:
    if db.scalar(select(Account).limit(1)) is not None:
        return
    for vpa, holder_name, balance_paise in DEMO_ACCOUNTS:
        db.add(Account(vpa=vpa, holder_name=holder_name, balance_paise=balance_paise))
    db.commit()


def list_accounts(db: Session) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.vpa)).all())


def list_transactions(db: Session, limit: int = 20) -> list[Transaction]:
    stmt = select(Transaction).order_by(Transaction.id.desc()).limit(limit)
    return list(db.scalars(stmt).all())
