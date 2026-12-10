import secrets
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ENV_FILE = _BACKEND_DIR / ".env"
_SECRET_FILE = _BACKEND_DIR / "data" / "secret_key"
# Values shipped in code or .env.example. Anyone can read them, so they never sign tokens.
_PLACEHOLDER_SECRETS = frozenset({"", "dev-secret-key", "change-me-to-a-long-random-string"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL connection pieces (set these in .env)
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "asset_tracking"
    db_user: str = "postgres"
    db_password: str = "postgres"

    secret_key: str = ""
    # Absolute lifetime of an access token. Activity cannot extend it.
    access_token_expire_minutes: int = 480
    # Reject a sign-in that has not been used for this long, even if the token is unexpired.
    # Two hours. Activity resets this window. It does not extend the 8-hour token.
    idle_timeout_minutes: int = 120
    admin_email: str = "admin@company.com"
    # Empty: the first admin gets a random temporary password printed at startup.
    admin_password: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    algorithm: str = "HS256"
    # When true, inserts sample employees/assets on first empty DB
    seed_demo_data: bool = False

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # Public address of the web app, used for the links in approval emails (no trailing slash).
    app_base_url: str = ""
    otp_expire_minutes: int = 10
    # TasQBerry integration (plan item 1). Signs both directions / calls TasQBerry.
    tasqberry_webhook_secret: str = ""
    tasqberry_api_token: str = ""
    otp_resend_seconds: int = 60
    upload_dir: str = str(_BACKEND_DIR / "uploads")
    max_upload_bytes: int = 10 * 1024 * 1024
    # Folder of the built frontend (frontend/dist). Set by start-vm.js in production so
    # the API serves the app itself; empty in development, where Vite serves it.
    frontend_dist: str = ""
    # Backups (python -m app.backup): where they go and how many to keep.
    backup_dir: str = str(_BACKEND_DIR / "backups")
    backup_keep: int = 14
    # Folder holding pg_dump/pg_restore when they are not on PATH.
    pg_bin_dir: str = ""
    # production only on the application VM (start-vm.js). A development start uses
    # the configured database, including the company database. The Git branch is not an input.
    app_env: str = "development"
    # How long production startup waits for a database that is briefly unreachable
    # after boot. Authentication errors and revision mismatches are not retried.
    # Zero tries once. These do not change the database.
    db_startup_timeout_seconds: float = 120
    db_startup_retry_initial_seconds: float = 1
    db_startup_retry_max_seconds: float = 10

    # Windows Agent tracking
    agent_provisioning_code_ttl_hours: int = 48
    agent_provisioning_code_length: int = 12
    agent_credential_ttl_days: int = 365
    # Off by default so heartbeats stay stable; enable only when rotation is required.
    agent_credential_rotate_on_heartbeat: bool = False
    agent_heartbeat_interval_minutes: int = 15
    # Match the Windows Agent default cadence (consent + Windows permission required).
    agent_location_interval_minutes: int = 15
    agent_location_reporting_enabled: bool = True
    agent_location_mode: str = "periodic"
    agent_location_retention_days: int = 90
    agent_location_max_age_hours: int = 72
    agent_heartbeat_max_age_hours: int = 24
    agent_online_within_minutes: int = 30
    agent_stale_after_minutes: int = 120
    agent_location_stale_after_minutes: int = 60

    @property
    def smtp_from_address(self) -> str:
        # SMTP_FROM must be an email address; a plain name (or nothing) falls back to the login.
        sender = self.smtp_from.strip()
        return sender if "@" in sender else self.smtp_user.strip()

    @property
    def database_url(self) -> str:
        user = quote_plus(self.db_user)
        password = quote_plus(self.db_password)
        return (
            f"postgresql+psycopg2://{user}:{password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def resolve_secret_key(configured: str, secret_file: Path = _SECRET_FILE) -> str:
    """Use SECRET_KEY from .env, or a random key kept in backend/data when it is a placeholder.

    The generated key is saved so tokens stay valid across restarts.
    """
    value = (configured or "").strip()
    if value not in _PLACEHOLDER_SECRETS:
        if len(value) < 32:
            print("[config] SECRET_KEY is shorter than 32 characters. Use a long random value.")
        return value
    try:
        saved = secret_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        saved = ""
    if len(saved) >= 32:
        return saved
    generated = secrets.token_urlsafe(48)
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text(generated, encoding="utf-8")
    print(f"[config] SECRET_KEY is not set. Generated one and saved it to {secret_file}.")
    return generated


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.secret_key = resolve_secret_key(settings.secret_key)
    return settings
