import os

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Bootstrap Settings class to detect environment without os.getenv
class EnvBootstrap(BaseSettings):
    ENVIRONMENT: str = "development"


_env = EnvBootstrap()
TARGET_ENV_FILE = ".env.test" if _env.ENVIRONMENT == "testing" else ".env"


class Settings(BaseSettings):
    # API Settings
    PROJECT_NAME: str = "Quittung"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # Database
    DATABASE_URL: str

    # Redis
    REDIS_URL: str

    # Security
    API_KEY: str | None = None
    JWT_SECRET_KEY: str = "change-me-in-production-jwt-secret-key-min-32-chars"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    CORS_ORIGINS: list[str] | str = [
        "http://localhost:8000",
        "http://localhost:3000",
        "http://localhost:5173",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str] | str:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    # Integrations
    GOOGLE_API_KEY: str | None = None
    TELEGRAM_BOT_TOKEN: str | None = None

    # Webhook security: set this to a random secret and pass it when registering
    # the webhook with Telegram via set_webhook(secret_token=...).
    TELEGRAM_WEBHOOK_SECRET: str

    # Storage
    UPLOAD_CLEANUP_HOURS: int = 24
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 10

    @field_validator("UPLOAD_DIR")
    @classmethod
    def validate_upload_dir(cls, v: str) -> str:
        if not os.path.exists(v):
            os.makedirs(v, exist_ok=True)
        return v

    # Supported file formats for Gemini
    SUPPORTED_MIME_TYPES: list[str] = [
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/heic",
        "image/heif",
        "application/pdf",
    ]

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.ENVIRONMENT.strip().lower() != "production":
            return self

        jwt_key = (self.JWT_SECRET_KEY or "").strip()
        if len(jwt_key) < 32 or jwt_key.lower().startswith(("change-me", "change_me")):
            raise ValueError(
                "JWT_SECRET_KEY must be at least 32 characters and not a placeholder in production"
            )

        if self.API_KEY and self.API_KEY.strip().lower().startswith(("change-me", "change_me")):
            raise ValueError("API_KEY cannot use a placeholder value in production")

        webhook_secret = (self.TELEGRAM_WEBHOOK_SECRET or "").strip()
        if webhook_secret.lower().startswith(("change-me", "change_me")):
            raise ValueError(
                "TELEGRAM_WEBHOOK_SECRET cannot use a placeholder value in production"
            )
        return self

    model_config = SettingsConfigDict(
        env_file=TARGET_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()