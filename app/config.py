from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration lives here. Values come from environment variables or the .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    database_url: str = "sqlite:///data/labeler.db"
    batch_size: int = 30            # how many inbox emails to look at per run
    llm_delay_seconds: float = 2.5  # pause after each AI call (free-tier request limit)
    poll_interval_minutes: int = 2  # how often the background scheduler checks Gmail

    # Retry queue (Week 6): wait base * 2^(attempt-1) seconds, give up after max_attempts
    retry_base_seconds: int = 60
    retry_max_attempts: int = 5
    retry_max_delay_seconds: int = 3600
    rate_limit_pause_seconds: int = 60  # pause used when a 429 does not say how long to wait

    # Confidence threshold and optional actions (Week 7)
    confidence_threshold: float = Field(default=0.70, ge=0.0, le=1.0)  # below this: AI/Review only
    enable_star: bool = False                  # OFF by default
    enable_archive: bool = False               # OFF by default
    star_categories: str = "Urgent"            # comma separated
    archive_categories: str = "Promotions,Newsletters"
    archive_min_confidence: float = Field(default=0.90, ge=0.0, le=1.0)

    # HTTP API and token encryption (Week 8)
    api_key: str = ""                  # callers send it as the X-API-Key header
    token_encryption_key: str = ""     # Fernet key; encrypts the saved Gmail token
    api_host: str = "127.0.0.1"        # 127.0.0.1 = only this computer can connect
    api_port: int = 8000
    run_scheduler: bool = True         # the API process also runs the background polling

    @staticmethod
    def _split(text):
        return frozenset(x.strip() for x in text.split(",") if x.strip())

    @property
    def star_set(self):
        return self._split(self.star_categories)

    @property
    def archive_set(self):
        return self._split(self.archive_categories)


settings = Settings()
