import os
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "CMRL IT Asset Management & Monitoring System"
    APP_ENV: str = "development"
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'cmrl_itam.db').as_posix()}"

    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "dev-only-secret-override-via-env")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
    LOGIN_RATE_LIMIT_IP_MAX: int = 30
    LOGIN_RATE_LIMIT_ACCOUNT_MAX: int = 10
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = 300
    ACCOUNT_LOCKOUT_THRESHOLD: int = 5
    ACCOUNT_LOCKOUT_MINUTES: int = 15
    AUTO_SCHEDULER_ENABLED: bool = True
    ALERT_SCAN_INTERVAL_MINUTES: int = 60
    ALERT_SCAN_MAX_RETRIES: int = 2
    LOG_LEVEL: str = "INFO"

    def validate_production_security(self) -> None:
        insecure_defaults = {
            "dev-only-secret-override-via-env",
            "replace-with-secure-random-hex-secret-in-production",
            "replace-with-secure-random-hex-secret",
            "changeme",
            "secret",
        }
        if self.APP_ENV.strip().lower() == "production":
            if self.JWT_SECRET_KEY.strip() in insecure_defaults or len(self.JWT_SECRET_KEY.strip()) < 32:
                raise RuntimeError(
                    "APP_ENV=production requires a strong non-default JWT_SECRET_KEY (>= 32 characters)."
                )

    CORS_ORIGINS: str = (
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,"
        "https://cmrl-kyfz.onrender.com"
    )

    UPLOAD_DIR: str = "storage/uploads"
    QR_DIR: str = "storage/qrcodes"
    MAX_UPLOAD_SIZE_MB: int = 10

    AUTO_SEED_DEMO: bool = False
    FRONTEND_BASE_URL: str = (
        "https://cmrl-kyfz.onrender.com" if os.getenv("RENDER") else "http://localhost:5173"
    )

    @property
    def cors_origin_list(self) -> list[str]:
        origins: list[str] = []
        for raw in [*self.CORS_ORIGINS.split(","), self.FRONTEND_BASE_URL, "https://cmrl-kyfz.onrender.com"]:
            cleaned = raw.strip().rstrip("/")
            if cleaned and cleaned not in origins:
                origins.append(cleaned)
        return origins

    @property
    def upload_path(self) -> Path:
        p = Path(self.UPLOAD_DIR)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def qr_path(self) -> Path:
        p = Path(self.QR_DIR)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
