"""Runtime settings. Every variable is prefixed ``ADJ_``; see ``.env.example``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _repo_root() -> Path:
    """The repository root (``apps/api/adjudicator/config.py`` -> three levels up)."""
    parents = Path(__file__).resolve().parents
    return parents[3] if len(parents) > 3 else parents[-1]


ROOT_DIR = _repo_root()
ENV_FILE = ROOT_DIR / ".env"


class Settings(BaseSettings):
    """Local-first defaults: SQLite in ``data/``, loopback only, AI disabled."""

    model_config = SettingsConfigDict(
        env_prefix="ADJ_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = ROOT_DIR / "data"
    # Framework catalogs and curated mappings (shipped in the repo and the image).
    catalog_dir: Path = ROOT_DIR / "catalogs"
    database_url: str = ""
    host: str = "127.0.0.1"
    port: int = 8400
    demo: bool = False
    # Browser origins allowed to call the API directly. The web app normally
    # proxies through its own origin, so this rarely needs changing.
    cors_origins: list[str] = ["http://127.0.0.1:3000", "http://localhost:3000"]
    # Host headers the API answers to (blocks DNS rebinding). "api" is the
    # Docker Compose service name the web container uses.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "api"]

    # AI provider: disabled unless explicitly configured. The model name always
    # comes from configuration, never from code.
    ai_provider: str = "disabled"
    ai_model: str = ""
    ai_api_key: str = ""
    ai_timeout_seconds: float = 120.0

    # Microsoft Graph (identity snapshots). Read-only app registration with a
    # certificate credential: the app (client) ID here, the PEM path outside the
    # repository. Client secrets are not supported.
    graph_client_id: str = ""
    graph_certificate: Path | None = None

    # Excommunicado remediation. Generating scripts is always available; direct
    # execution is off unless ADJ_ENABLE_REMEDIATION=1, and then uses a separate,
    # write-capable app registration (never the read-only one above).
    enable_remediation: bool = False
    remediation_client_id: str = ""
    remediation_certificate: Path | None = None

    # Owner login (Phase 12). Off by default: the API listens on loopback only
    # and anyone on this machine can use it. Turn it on before exposing the API
    # to collectors on other machines; `adj owner set-password` creates the owner.
    require_login: bool = False
    # Session cookies are Secure by default (browsers accept them on
    # http://127.0.0.1 and http://localhost; use HTTPS anywhere else).
    cookie_secure: bool = True
    session_hours: int = 12
    session_idle_minutes: int = 120
    # Where people open the web app, used for links in alerts ("" = relative links).
    public_url: str = ""
    # RFC 3161 timestamps on ledger checkpoints (ADR 0024). Off unless a TSA URL is set;
    # only a checkpoint's 32-byte hash is sent. tsa_roots: PEM file of trusted TSA roots.
    tsa_url: str = ""
    tsa_roots: Path | None = None
    tsa_timeout_seconds: float = 15.0

    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite+pysqlite:///{(self.data_dir / 'adjudicator.sqlite3').as_posix()}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
