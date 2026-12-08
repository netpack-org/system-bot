"""Application settings loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Enquiry Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini API
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    # Fast model for text / Excel / typed PDFs
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    # Stronger model for photos, handwriting and scanned PDFs (empty = use GEMINI_MODEL)
    gemini_vision_model: str = Field(default="gemini-3.8-flash", alias="GEMINI_VISION_MODEL")
    # Tried when the primary model is busy; the other model above is always tried last
    gemini_fallback_models: str = Field(default="", alias="GEMINI_FALLBACK_MODELS")
    # minimal | low | medium | high (empty = model default). Lower = faster.
    gemini_thinking_level: str = Field(default="low", alias="GEMINI_THINKING_LEVEL")
    google_maps_api_key: str = Field(default="", alias="GOOGLE_MAPS_API_KEY")
    api_auth_token: str = Field(default="", alias="API_AUTH_TOKEN")
    cors_origins: str = Field(default="*", alias="CORS_ORIGINS")

    # Target browser / form
    form_url: str = Field(default="http://127.0.0.1:8010/", alias="FORM_URL")
    browser_cdp_url: str = Field(default="", alias="BROWSER_CDP_URL")
    playwright_user_data_dir: Path = Field(
        default=Path("./data/browser_profile"), alias="PLAYWRIGHT_USER_DATA_DIR"
    )
    headless: bool = Field(default=False, alias="HEADLESS")
    dry_run: bool = Field(default=False, alias="DRY_RUN")

    # Server
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=8000, alias="PORT")

    # Storage & Retention
    database_path: Path = Field(
        default=Path("./data/enquiry_agent.db"), alias="DATABASE_PATH"
    )
    files_dir: Path = Field(default=Path("./data/sessions"), alias="FILES_DIR")
    retention_days: int = Field(default=30, alias="RETENTION_DAYS")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
