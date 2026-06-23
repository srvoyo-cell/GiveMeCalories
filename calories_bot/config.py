from dataclasses import dataclass
import os

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    openai_api_key: str
    openai_base_url: str | None
    openai_model: str
    db_path: str
    telegram_proxy: str | None
    qdrant_url: str
    qdrant_collection: str
    ollama_base_url: str
    embedding_model: str


def load_settings() -> Settings:
    load_dotenv()

    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    openai_api_key = os.getenv("OPENAI_API_KEY")

    if not telegram_bot_token:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN в .env")

    if not openai_api_key:
        raise RuntimeError("Не задан OPENAI_API_KEY в .env")

    return Settings(
        telegram_bot_token=telegram_bot_token,
        openai_api_key=openai_api_key,
        openai_base_url=os.getenv("OPENAI_BASE_URL"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        db_path=os.getenv("DB_PATH", "calories.db"),
        telegram_proxy=os.getenv("TELEGRAM_PROXY", "http://127.0.0.1:10809"),
        qdrant_url=os.getenv("QDRANT_URL", "http://localhost:6333"),
        qdrant_collection=os.getenv("QDRANT_COLLECTION", "user_products"),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "qwen3-embedding:4b"),
    )
