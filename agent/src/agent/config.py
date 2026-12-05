"""Agent configuration from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Agent settings."""

    clickhouse_host: str = "localhost"
    clickhouse_reader_user: str = "agent_reader"
    clickhouse_reader_pass: str = Field("", alias="AGENT_READER_PASS")
    clickhouse_writer_user: str = "agent_writer"
    clickhouse_writer_pass: str = Field("", alias="AGENT_WRITER_PASS")
    clickhouse_promoter_user: str = "agent_promoter"
    clickhouse_promoter_pass: str = Field("", alias="AGENT_PROMOTER_PASS")
    clickhouse_asset_promoter_user: str = "agent_asset_promoter"
    clickhouse_asset_promoter_pass: str = Field("", alias="AGENT_ASSET_PROMOTER_PASS")

    # Asset autopilot: proposals with confidence >= threshold are moved to assets
    # right away (no manual approved); below the threshold they wait for manual approval.
    asset_auto_promote_threshold: float = 0.9

    litellm_base_url: str = "http://localhost:4000"
    litellm_api_key: str = ""

    agent_model: str = "ollama/gemma4:q3-26b"

    # Web UI: independent session secret (never derived from the master key),
    # host/port for the local dev server (loopback only).
    ui_session_secret: str = Field("", alias="UI_SESSION_SECRET")
    ui_host: str = "127.0.0.1"
    ui_port: int = 8080

    metrics_port: int = 9101

    observer_interval_sec: int = 300
    correlator_interval_sec: int = 60
    rule_engine_interval_sec: int = 3600
    rule_engine_timeout_sec: float = 240.0
    rule_engine_max_tokens: int = 4096
    rule_engine_disable_thinking: bool = True

    # .env lives in the repository root; the Makefile runs the agent from the root,
    # but we also support running from agent/ («../.env»).
    model_config = {
        "env_prefix": "",
        "case_sensitive": False,
        "env_file": (".env", "../.env"),
        "extra": "ignore",
    }


settings = Settings()
