import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path("data"))
    secret_key: str = ""
    cookie_secure: bool = True
    session_max_age: int = 14 * 24 * 3600
    admin_username: str = ""
    admin_password: str = ""
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    default_lang: str = "pt"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "data")),
            secret_key=os.environ.get("SECRET_KEY", ""),
            cookie_secure=_env_bool("COOKIE_SECURE", True),
            admin_username=os.environ.get("ADMIN_USERNAME", ""),
            admin_password=os.environ.get("ADMIN_PASSWORD", ""),
            default_lang=os.environ.get("DEFAULT_LANG", "pt"),
        )

    def resolve_secret_key(self) -> str:
        """Usa SECRET_KEY se definida; senão gera e persiste uma chave no volume de dados."""
        if self.secret_key:
            return self.secret_key
        key_file = self.data_dir / "secret_key"
        if key_file.exists():
            return key_file.read_text().strip()
        key = secrets.token_urlsafe(48)
        key_file.write_text(key)
        try:
            key_file.chmod(0o600)
        except OSError:
            pass
        return key
