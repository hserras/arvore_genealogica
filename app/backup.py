"""Cópias de segurança: um .zip com um instantâneo consistente da base de dados e as fotos."""

import asyncio
import json
import logging
import re
import sqlite3
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Settings
from .timeutil import zone

logger = logging.getLogger("arvore.backup")

NAME_RE = re.compile(r"^arvore-\d{8}-\d{6}\.zip$")
CATCH_UP_AFTER = timedelta(hours=26)
STARTUP_DELAY_SECONDS = 60

_lock = threading.Lock()


@dataclass(frozen=True)
class BackupInfo:
    name: str
    size: int
    created: datetime  # UTC, sem fuso (como o resto da aplicação)


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def directory_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else 0


def list_backups(settings: Settings) -> list[BackupInfo]:
    directory = settings.backup_dir
    if not directory.is_dir():
        return []
    backups = []
    for path in directory.iterdir():
        if path.is_file() and NAME_RE.match(path.name):
            stat = path.stat()
            created = datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(tzinfo=None)
            backups.append(BackupInfo(path.name, stat.st_size, created))
    return sorted(backups, key=lambda b: b.name, reverse=True)


def backup_file(settings: Settings, name: str) -> Path | None:
    """Caminho de uma cópia existente, ou None se o nome for inválido ou não existir."""
    if not NAME_RE.match(name):
        return None
    path = settings.backup_dir / name
    return path if path.is_file() else None


def prune_backups(settings: Settings) -> None:
    for old in list_backups(settings)[settings.backup_keep:]:
        (settings.backup_dir / old.name).unlink(missing_ok=True)


def _snapshot_database(source: Path, target: Path) -> None:
    """Cópia consistente mesmo com a aplicação a escrever (API de backup do SQLite)."""
    origin = sqlite3.connect(source)
    try:
        destination = sqlite3.connect(target)
        try:
            origin.backup(destination)
        finally:
            destination.close()
    finally:
        origin.close()


def _revision(snapshot: Path) -> str:
    connection = sqlite3.connect(snapshot)
    try:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else ""
    finally:
        connection.close()


def create_backup(settings: Settings, now: datetime | None = None) -> Path:
    """Cria data/backups/arvore-AAAAMMDD-HHMMSS.zip. O segredo de sessão não é incluído."""
    with _lock:
        directory = settings.backup_dir
        directory.mkdir(parents=True, exist_ok=True)
        moment = (now or datetime.now(timezone.utc)).astimezone(zone(settings.timezone))
        while (directory / f"arvore-{moment:%Y%m%d-%H%M%S}.zip").exists():
            moment += timedelta(seconds=1)
        final = directory / f"arvore-{moment:%Y%m%d-%H%M%S}.zip"
        partial = final.with_name(final.name + ".part")

        try:
            with tempfile.TemporaryDirectory(dir=directory) as scratch:
                snapshot = Path(scratch) / "arvore.db"
                _snapshot_database(settings.db_path, snapshot)
                with zipfile.ZipFile(partial, "w") as archive:
                    archive.write(snapshot, "arvore.db", compress_type=zipfile.ZIP_DEFLATED)
                    if settings.media_dir.is_dir():
                        for path in sorted(settings.media_dir.rglob("*")):
                            if path.is_file():
                                # JPEG/WebP já estão comprimidos
                                archive.write(
                                    path,
                                    "media/" + path.relative_to(settings.media_dir).as_posix(),
                                    compress_type=zipfile.ZIP_STORED,
                                )
                    archive.writestr(
                        "backup.json",
                        json.dumps(
                            {"created": moment.isoformat(), "schema_revision": _revision(snapshot)}
                        ),
                    )
            partial.replace(final)
        finally:
            partial.unlink(missing_ok=True)
        prune_backups(settings)
        return final


def seconds_until_next(now: datetime, hour: int, timezone_name: str) -> float:
    """Segundos até à próxima ocorrência da hora indicada (no fuso configurado)."""
    local = now.astimezone(zone(timezone_name))
    target = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target = (target + timedelta(days=1)).replace(hour=hour)
    return (target.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()


def needs_catch_up(settings: Settings, now: datetime) -> bool:
    """Sem cópia recente (por exemplo, a NAS esteve desligada às 03:00)."""
    backups = list_backups(settings)
    if not backups:
        return True
    return now.replace(tzinfo=None) - backups[0].created > CATCH_UP_AFTER


async def _run(settings: Settings) -> None:
    try:
        path = await asyncio.to_thread(create_backup, settings)
        logger.info("Cópia de segurança criada: %s", path.name)
    except Exception:
        logger.exception("Falhou a cópia de segurança automática")


async def backup_loop(settings: Settings) -> None:
    await asyncio.sleep(STARTUP_DELAY_SECONDS)
    if needs_catch_up(settings, datetime.now(timezone.utc)):
        await _run(settings)
    while True:
        await asyncio.sleep(seconds_until_next(datetime.now(timezone.utc), settings.backup_hour, settings.timezone))
        await _run(settings)
