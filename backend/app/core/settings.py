from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    admin_email: str | None = None
    admin_password: str | None = None

    database_url: str
    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "documents"

    llm_base_url: str = "http://host.docker.internal:8080/v1"
    llm_model: str = "default_model"
    llm_api_key: str = "mlx"

    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_max_seq_length: int = 512

    upload_dir: str = "/data/uploads"
    max_upload_mb: int = 25
    domain_config_path: str = "/app/config/domain.yaml"

    # Gmail MCP
    gmail_mcp_client_id: str | None = None
    gmail_mcp_client_secret: str | None = None
    google_redirect_uri: str = "http://localhost:3000/api/integrations/gmail/callback"
    token_encryption_key: str | None = None
    gmail_sync_config_path: str = "/app/config/gmail_sync.yaml"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()