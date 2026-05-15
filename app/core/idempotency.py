from datetime import datetime, timedelta, timezone
from threading import Lock

from app.core.config import settings


class IdempotencyService:
    def __init__(self) -> None:
        self._seen: dict[str, datetime] = {}
        self._lock = Lock()

    def claim(self, packet_hash: str) -> bool:
        now = datetime.now(timezone.utc)
        self.evict_expired(now)
        with self._lock:
            if packet_hash in self._seen:
                return False
            self._seen[packet_hash] = now
            return True

    def evict_expired(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=settings.idempotency_ttl_seconds)
        with self._lock:
            expired = [key for key, seen_at in self._seen.items() if seen_at < cutoff]
            for key in expired:
                self._seen.pop(key, None)

    def size(self) -> int:
        with self._lock:
            return len(self._seen)

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


idempotency_service = IdempotencyService()
