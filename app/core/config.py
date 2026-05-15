from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("UPI_MESH_DATABASE_URL", "sqlite:///./upimesh.db")
    packet_max_age_seconds: int = int(os.getenv("UPI_MESH_PACKET_MAX_AGE_SECONDS", "86400"))
    idempotency_ttl_seconds: int = int(os.getenv("UPI_MESH_IDEMPOTENCY_TTL_SECONDS", "86400"))
    default_ttl: int = int(os.getenv("UPI_MESH_DEFAULT_TTL", "5"))


settings = Settings()
