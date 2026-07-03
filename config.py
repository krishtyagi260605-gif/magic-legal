import os
import logging
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("config")

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=os.path.join(os.path.dirname(__file__), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    PORT: int = 8000
    HOST: str = "0.0.0.0"
    
    # LLM Settings
    LLM_PROVIDER: str = "groq"  # Options: 'gemini' or 'groq'
    GROQ_API_KEY: Optional[str] = None
    GEMINI_API_KEY: Optional[str] = None
    LLM_MODEL: str = "llama-3.3-70b-versatile"
    GEMINI_MODEL: str = "gemini-1.5-flash"
    
    # Database Settings
    DATABASE_URL: str = "magic_legal.db"  # SQLite local file path

# Load settings
settings = Settings()
logger.info(f"Configuration settings loaded. Provider: {settings.LLM_PROVIDER}")
