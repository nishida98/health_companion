from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = 'postgresql+psycopg://health:local-development-only@localhost:55432/health_companion'
    ollama_url: str = 'http://127.0.0.1:11434'
    embedding_model: str = 'nomic-embed-text:v1.5'
    embedding_dimensions: int = 768
    chat_model: str = 'qwen2.5:1.5b'
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[1] / '.env', extra='ignore')

settings = Settings()
EMBEDDING_MODEL = settings.embedding_model
DIMENSIONS = settings.embedding_dimensions

