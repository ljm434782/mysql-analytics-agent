from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    app_name: str = "MySQL Analytics Agent"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    analytics_database_url: str = Field(
        default="mysql+pymysql://root:@127.0.0.1:3306/analytics_agent",
        validation_alias=AliasChoices("ANALYTICS_DATABASE_URL", "MYSQL_DATABASE_URL", "DATABASE_URL"),
    )
    auto_create_database: bool = Field(default=True, validation_alias=AliasChoices("AUTO_CREATE_DATABASE"))
    ollama_base_url: str = Field(
        default="http://127.0.0.1:11435",
        validation_alias=AliasChoices("OLLAMA_BASE_URL", "IP"),
    )

    planner_model: str = Field(default="qwen2.5:14b", validation_alias=AliasChoices("PLANNER_MODEL"))
    writer_model: str = Field(default="qwen2.5:14b", validation_alias=AliasChoices("WRITER_MODEL"))
    sql_model: str = Field(default="qwen2.5-coder:14b", validation_alias=AliasChoices("SQL_MODEL"))
    coder_model: str = Field(default="qwen2.5-coder:14b", validation_alias=AliasChoices("CODER_MODEL"))

    analyst_use_llm: bool = Field(default=True, validation_alias=AliasChoices("ANALYST_USE_LLM"))
    analyst_force_llm: bool = Field(default=False, validation_alias=AliasChoices("ANALYST_FORCE_LLM"))
    request_timeout_seconds: int = 90
    external_weather_enabled: bool = Field(default=True, validation_alias=AliasChoices("EXTERNAL_WEATHER_ENABLED"))
    demo_seed_enabled: bool = Field(default=True, validation_alias=AliasChoices("DEMO_SEED_ENABLED"))
    demo_random_seed: int = Field(default=42, validation_alias=AliasChoices("DEMO_RANDOM_SEED"))

    artifacts_dir: Path = Field(default=REPO_ROOT / "artifacts", validation_alias=AliasChoices("ARTIFACTS_DIR"))
    knowledge_base_path: Path = Field(
        default=REPO_ROOT / "data" / "knowledge" / "knowledge_base.json",
        validation_alias=AliasChoices("KNOWLEDGE_BASE_PATH"),
    )
    report_template_path: Path = Field(
        default=REPO_ROOT / "backend" / "app" / "templates" / "report.html.j2",
        validation_alias=AliasChoices("REPORT_TEMPLATE_PATH"),
    )
    frontend_path: Path = REPO_ROOT / "frontend" / "index.html"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.artifacts_dir.mkdir(parents=True, exist_ok=True)
    return settings
