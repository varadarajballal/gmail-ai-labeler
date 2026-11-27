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


settings = Settings()
