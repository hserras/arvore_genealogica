import os
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def ensure_writable(directory: Path) -> None:
    """Falha cedo, com uma mensagem útil, se a pasta de dados não for gravável (típico em volumes Docker)."""
    try:
        with tempfile.NamedTemporaryFile(dir=directory):
            pass
    except OSError as exc:
        uid = getattr(os, "getuid", lambda: "?")()
        gid = getattr(os, "getgid", lambda: "?")()
        raise RuntimeError(
            f"A pasta de dados '{directory}' não é gravável pelo utilizador {uid}:{gid} desta aplicação. "
            f"Dê permissões à pasta no host (chown -R {uid}:{gid} data) ou ajuste PUID/PGID no .env "
            "(PUID=0 e PGID=0 usam root). Se a pasta não existia, o Docker criou-a como root."
        ) from exc


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# Valor de exemplo do .env.example: nunca deve ser usado a sério.
EXAMPLE_ADMIN_PASSWORD = "mude-esta-palavra-passe-1"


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
    max_upload_mb: int = 20
    timezone: str = "Europe/Lisbon"
    backup_enabled: bool = True
    backup_keep: int = 7
    backup_hour: int = 3
    backup_path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "arvore.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def backup_dir(self) -> Path:
        return self.backup_path or self.data_dir / "backups"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @classmethod
    def from_env(cls) -> "Settings":
        backup_dir = os.environ.get("BACKUP_DIR", "").strip()
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "data")),
            secret_key=os.environ.get("SECRET_KEY", ""),
            cookie_secure=_env_bool("COOKIE_SECURE", True),
            admin_username=os.environ.get("ADMIN_USERNAME", ""),
            admin_password=os.environ.get("ADMIN_PASSWORD", ""),
            default_lang=os.environ.get("DEFAULT_LANG", "pt"),
            max_upload_mb=int(os.environ.get("MAX_UPLOAD_MB", "20")),
            timezone=os.environ.get("TIMEZONE", "Europe/Lisbon"),
            backup_enabled=_env_bool("BACKUP_ENABLED", True),
            backup_keep=max(1, int(os.environ.get("BACKUP_KEEP", "7"))),
            backup_hour=min(23, max(0, int(os.environ.get("BACKUP_HOUR", "3")))),
            backup_path=Path(backup_dir) if backup_dir else None,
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
