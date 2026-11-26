from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration lives here. Values come from environment variables or the .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    database_url: str = "sqlite:///data/labeler.db"
    batch_size: int = 30            # how many inbox emails to look at per run
    llm_delay_seconds: float = 2.5  # pause after each AI call (free-tier request limit)


settings = Settings()
