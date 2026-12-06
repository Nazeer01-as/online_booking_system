from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    hold_ttl_seconds: int = Field(default=120, ge=1)
    max_seats_per_hold: int = Field(default=10, ge=1)

    cors_origins: str = "http://localhost:5173"

    expiry_interval_seconds: int = Field(default=10, ge=1)
    enable_scheduler: bool = True

    rate_limit_enabled: bool = True
    allow_organizer_signup: bool = True

    db_pool_size: int = 20
    db_max_overflow: int = 20

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        # Hosted providers hand out postgres:// or postgresql://; force the psycopg3 driver.
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+psycopg://" + v[len("postgresql://"):]
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
