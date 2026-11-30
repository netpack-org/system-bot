"""Local session artifact storage (uploads, screenshots) and retention cleanup."""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path


class FileStore:
    """Manages per-session uploads and screenshots with N-day retention cleanup."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def session_dir(self, session_id: str) -> Path:
        path = self.base_dir / session_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_upload(self, session_id: str, filename: str, data: bytes) -> Path:
        safe_name = Path(filename).name or "upload.bin"
        uploads_dir = self.session_dir(session_id) / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        target = uploads_dir / safe_name
        target.write_bytes(data)
        return target

    def screenshot_path(self, session_id: str, name: str) -> Path:
        shots_dir = self.session_dir(session_id) / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(name).name
        if not safe_name.endswith(".png"):
            safe_name = f"{safe_name}.png"
        return shots_dir / safe_name

    def cleanup_expired(self, retention_days: int) -> list[str]:
        """Delete session artifact folders older than `retention_days`."""
        if retention_days <= 0:
            return []
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        deleted: list[str] = []
        for entry in self.base_dir.iterdir():
            if not entry.is_dir():
                continue
            mtime = datetime.fromtimestamp(entry.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                deleted.append(entry.name)
        return deleted
