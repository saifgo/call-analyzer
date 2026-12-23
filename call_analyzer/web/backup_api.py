"""HTTP API for backups (see backup.py): Settings > Backup makes one in the background, lists them, downloads and
deletes them. Admins only (not in AGENT_ALLOWED, see server.py): a backup holds every call and contact."""
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import backup, db

router = APIRouter()
STALE_PART_SECONDS = 3600


class BackupRequest(BaseModel):
    include_audio: bool = False
    since: str | None = None  # YYYY-MM-DD, inclusive
    until: str | None = None  # YYYY-MM-DD, exclusive


class _Runner:
    """One backup at a time, written to <name>.zip.part and renamed when complete, so an unfinished file is never
    offered for download."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state: dict | None = None

    @property
    def running(self) -> bool:
        return bool(self.state and self.state["running"])

    def start(self, req: BackupRequest, app_url: str) -> dict:
        with self.lock:
            if self.running:
                raise HTTPException(409, "A backup is already being made")
            name = backup.new_name()
            self.state = {"running": True, "name": name, "step": "Starting", "include_audio": req.include_audio,
                          "started_at": datetime.now().isoformat(timespec="seconds"), "finished_at": None,
                          "error": None}
            threading.Thread(target=self._run, args=(name, req, app_url), name="backup", daemon=True).start()
            return dict(self.state)

    def _run(self, name: str, req: BackupRequest, app_url: str) -> None:
        folder = backup.backups_dir()
        part = folder / f"{name}.part"
        try:
            backup.create(part, include_audio=req.include_audio, since=req.since or None, until=req.until or None,
                          app_url=app_url, progress=lambda step: self.state.update(step=step))
            part.replace(folder / name)
        except Exception as exc:
            traceback.print_exc()
            part.unlink(missing_ok=True)
            self.state.update(error=str(exc) if isinstance(exc, backup.BackupError) else f"Backup failed: {exc}")
        finally:
            self.state.update(running=False, finished_at=datetime.now().isoformat(timespec="seconds"))


runner = _Runner()


def _path(name: str) -> Path:
    if not backup.NAME_RE.fullmatch(name):
        raise HTTPException(404, "Backup not found")
    path = backup.backups_dir() / name
    if not path.is_file():
        raise HTTPException(404, "Backup not found")
    return path


def _listing() -> dict:
    folder = backup.backups_dir()
    items = []
    if folder.is_dir():
        # Left by a backup stopped in the middle (a server restart): one being written changes all the time.
        for stale in folder.glob("*.zip.part"):
            try:
                if time.time() - stale.stat().st_mtime > STALE_PART_SECONDS:
                    stale.unlink()
            except OSError:
                pass
        for path in sorted(folder.glob("call-analyzer-backup-*.zip"), reverse=True):
            if not backup.NAME_RE.fullmatch(path.name):
                continue
            manifest = backup.read_manifest(path) or {}
            options = manifest.get("options") or {}
            files = manifest.get("files_summary") or {}
            items.append({
                "name": path.name, "bytes": path.stat().st_size, "created_at": manifest.get("created_at"),
                "calls": (manifest.get("tables") or {}).get("calls"), "include_audio": options.get("include_audio"),
                "recordings": files.get("recordings"), "period": options.get("period") or "",
            })
    conn = db.connect()
    calls, audio_kb = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(size_kb) FILTER (WHERE audio_path IS NOT NULL), 0) FROM calls").fetchone()
    conn.close()
    return {"backups": items, "current": runner.state, "calls": calls, "audio_bytes": int(audio_kb) * 1024}


@router.get("/api/backups")
async def list_backups():
    return await run_in_threadpool(_listing)


@router.post("/api/backups")
def start_backup(req: BackupRequest):
    from .server import _base_url  # the address the app's own links use (PUBLIC_URL, else this PC)
    try:
        backup.check_period(req.since or None, req.until or None)
    except backup.BackupError as exc:
        raise HTTPException(400, str(exc))
    return runner.start(req, _base_url())


@router.get("/api/backups/{name}")
def download_backup(name: str):
    return FileResponse(_path(name), media_type="application/zip", filename=name)


@router.delete("/api/backups/{name}")
def delete_backup(name: str):
    _path(name).unlink()
    return {"ok": True}
