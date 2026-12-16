from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_DIR / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Dessert Groove API"
    environment: str = "development"
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'dg.db').as_posix()}"
    backend_url: str = "http://127.0.0.1:8000"
    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    session_cookie_name: str = "dg_session"
    session_days: int = 7
    session_secret: str = "change-this-session-secret"
    admin_email: str = "owner@dessertgroove.local"
    admin_password: str = "change-me-now"
    admin_name: str = "Dessert Groove Owner"

    auto_seed: bool = True
    media_dir: Path = BACKEND_DIR / "media"
    media_url_prefix: str = "/backend/media"
    max_upload_bytes: int = 5 * 1024 * 1024

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    agent_max_steps: int = 8
    agent_timeout_seconds: int = 45

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
