from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
KB_DIR = BASE_DIR / "data" / "kb"
CHROMA_DIR = BASE_DIR / "data" / "chroma"
KBSearchStrategy = Literal["dense", "passage"]


class Settings(BaseSettings):
    APP_NAME: str = "财税智能助手"
    APP_VERSION: str = "0.1.0"
    DATABASE_URL: str = ""
    JWT_SECRET_KEY: str = ""
    JWT_EXPIRE_HOURS: int = 24
    JWT_ALGORITHM: str = "HS256"
    INIT_DB_ON_STARTUP: bool = False
    KB_WARMUP_ON_STARTUP: bool = False
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-zh-v1.5"
    EMBEDDING_LOCAL_FILES_ONLY: bool = True
    CHROMA_COLLECTION_NAME: str = "yunzhangfang_rules"
    KB_SEARCH_STRATEGY: KBSearchStrategy = "passage"
    KB_PASSAGE_TOP_K: PositiveInt = 8
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = ""
    LLM_MODEL_PROFILES: dict[str, str] = {}
    LLM_FILE_MODEL: str = ""
    LLM_VISION_MODEL: str = ""
    LLM_VISION_BASE_URL: str = ""
    LLM_VISION_API_KEY: str = ""
    LLM_TIMEOUT_SECONDS: int = 60
    LLM_MAX_RETRIES: int = Field(default=2, ge=0, le=5)
    AGENT_READ_MAX_RETRIES: int = Field(default=2, ge=0, le=5)
    AGENT_MAX_CONSECUTIVE_ERRORS: PositiveInt = 3
    AGENT_RECURSION_LIMIT: int = 20
    AGENT_MAX_TOOL_CALLS: int = 50
    AGENT_CONTEXT_WINDOW_TOKENS: PositiveInt = 1_000_000
    AGENT_MAX_INPUT_TOKENS: PositiveInt | None = 475_000
    AGENT_OUTPUT_RESERVE_TOKENS: PositiveInt = 4096
    AGENT_TOKEN_MARGIN: PositiveInt = 2048
    AGENT_HISTORY_WINDOW_TOKENS: PositiveInt = 475_000
    AGENT_HISTORY_SUMMARY_TOKENS: PositiveInt = 1200
    AGENT_TOOL_RESULT_TOKENS: PositiveInt = 3000

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
