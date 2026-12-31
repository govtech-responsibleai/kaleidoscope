"""
Configuration management for Kaleidoscope API.

Loads environment variables and provides centralized configuration access.
"""

from typing import Optional
from pydantic_settings import BaseSettings
from functools import lru_cache

MODEL_KEYWORDS_WITH_FIXED_TEMPERATURE = {"gpt-5"}

class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # API Settings
    api_title: str = "Kaleidoscope API"
    api_version: str = "1.0.0"
    api_prefix: str = "/api/v1"

    # Logging
    log_level: str = "INFO"

    # Local development only. When true, the backend starts with weak or
    # missing secrets (it logs a warning) and seeds the dev admin account.
    # Never set DEV_MODE on a host that other people can reach.
    dev_mode: bool = False

    # Database Settings
    database_url: str = "postgresql://localhost:5432/kaleidoscope"
    database_echo: bool = False  # Set to True for SQL query logging
    # Connection pool ceiling = db_pool_size + db_max_overflow. This MUST stay at
    # or below the database's per-role connection limit (shared across all app
    # replicas using the same role), or Postgres rejects new connections with
    # "FATAL: too many connections". Managed tiers can be as low as 10.
    db_pool_size: int = 5       # Base connections kept open
    db_max_overflow: int = 5    # Additional burst connections (ceiling = size + overflow)
    db_pool_timeout: int = 30   # Seconds to wait for a free connection before failing

    # LLM Settings
    default_llm_model: str = "gemini/gemini-2.5-flash-lite"
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    gemini_api_key: Optional[str] = None  # For Gemini models and Vertex AI
    azure_api_key: Optional[str] = None
    azure_api_base: Optional[str] = None
    aws_bearer_token_bedrock: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openrouter_api_base: Optional[str] = None
    fireworks_ai_api_key: Optional[str] = None
    litellm_proxy_api_key: Optional[str] = None
    litellm_proxy_api_base: Optional[str] = None

    # Web Search (Serper API)
    serper_api_key: Optional[str] = None

    # LLM Retry and Rate Limiting
    llm_num_retries: int = 5  # Number of retries for 429/503/timeout errors
    llm_timeout: int = 120  # Per-call LLM timeout (seconds); caps how long one stuck call blocks
    llm_max_concurrent: int = 3  # Max concurrent async LLM calls (prevents upstream rate limiting)
    batch_max_concurrent_jobs: int = 3  # Max QA jobs processed in parallel within a batch
    batch_max_concurrent_claims: int = 5  # Max claims checked/scored in parallel per job
    batch_max_concurrent_scorers_per_job: int = 2  # Accuracy + rubric scorers within one QA job

    # Langfuse Observability (optional)
    langfuse_public_key: Optional[str] = None
    langfuse_secret_key: Optional[str] = None
    langfuse_base_url: Optional[str] = None  # Defaults to Langfuse cloud if not set

    # Auth Settings
    jwt_secret_key: str  # Required - set in .env
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 4320  # 3 days
    admin_api_key: str  # Required - for creating users via API
    # Required. Encrypts stored target and provider secrets. Keep it separate
    # from jwt_secret_key, so that the login secret can change on its own.
    credentials_encryption_key: str
    google_client_id: Optional[str] = None
    allowed_email_domains: str = ""
    # Path to an editable plain-text whitelist (one email per line) gating self-signup.
    signup_whitelist_path: str = "backend/signup_whitelist.txt"

    # Demo target seed (optional; enabled when DEMO_TARGET_ENDPOINT is set)
    demo_target_name: str = "Demo Chatbot"
    demo_target_agency: Optional[str] = None
    demo_target_purpose: Optional[str] = None
    demo_target_target_users: Optional[str] = None
    demo_target_endpoint: Optional[str] = None
    demo_target_response_path: Optional[str] = None
    demo_target_retrieved_context_path: Optional[str] = None
    demo_target_body_template: Optional[str] = None
    demo_target_headers: Optional[str] = None

    # Admin seed (creates admin user on startup if both set and user doesn't exist).
    # SEED_ADMIN_PASSWORD must pass the startup check in src/common/startup_checks.py.
    seed_admin_username: Optional[str] = None
    seed_admin_password: Optional[str] = None

    # Extensions (comma-separated list, e.g. "custom")
    kaleidoscope_extensions: str = ""

    # When true, target endpoints may use local and private addresses (for
    # example localhost or 10.x). Keep false unless the targets are internal.
    allow_private_targets: bool = False

    # CORS (comma-separated list of allowed origins, merged with localhost defaults)
    cors_allowed_origins: str = ""

    # Nemotron persona dataset — Singapore is the default; swap via env var
    # for other countries. Must be a valid nvidia/Nemotron-Personas-* HF path.
    # Known datasets: Singapore, USA, India, Japan, Korea, France, Brazil.
    # See README.md → "Customising personas" for details.
    nemotron_personas_dataset: str = "nvidia/Nemotron-Personas-Singapore"

    # Generation Defaults
    default_persona_count: int = 5
    default_question_count: int = 10

    # Question type/scope distribution ratios
    question_ratios_with_kb: dict = {
        ("typical", "in_kb"): 0.70,
        ("typical", "out_kb"): 0.10,
        ("edge", "in_kb"): 0.15,
        ("edge", "out_kb"): 0.05,
    }
    question_ratios_no_kb: dict = {
        ("typical", "out_kb"): 0.80,
        ("edge", "out_kb"): 0.20,
    }

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
