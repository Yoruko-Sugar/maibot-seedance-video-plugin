"""Seedance 视频任务 SQLite 持久化。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional
import json
import secrets
import sqlite3
import uuid

from .models import GenerationRequest, TaskSnapshot


ACTIVE_STATUSES = {
    "created",
    "submitting",
    "submitted",
    "pending",
    "processing",
    "result_pending",
}
RESUMABLE_STATUSES = ACTIVE_STATUSES | {"tracking_timeout"}


class VideoRepository:
    """保存任务、供应商结果与发送尝试。"""

    def __init__(self, database_path: Path) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(database_path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = RLock()
        self._initialize()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS video_jobs (
                    id TEXT PRIMARY KEY,
                    short_id TEXT NOT NULL UNIQUE,
                    vendor_task_id TEXT NOT NULL DEFAULT '',
                    triggering_message_id TEXT NOT NULL DEFAULT '',
                    platform TEXT NOT NULL DEFAULT '',
                    stream_id TEXT NOT NULL,
                    group_id TEXT NOT NULL DEFAULT '',
                    requester_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    vendor_status TEXT NOT NULL DEFAULT '',
                    progress INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL DEFAULT '',
                    optimized_prompt TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    source_job_id TEXT NOT NULL DEFAULT '',
                    delivery_status TEXT NOT NULL DEFAULT 'pending',
                    error_type TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    submitted_at TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_video_jobs_trigger
                ON video_jobs(stream_id, triggering_message_id)
                WHERE triggering_message_id <> '';

                CREATE INDEX IF NOT EXISTS idx_video_jobs_stream_created
                ON video_jobs(stream_id, created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_video_jobs_user_created
                ON video_jobs(requester_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS video_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    result_index INTEGER NOT NULL,
                    video_url TEXT NOT NULL,
                    last_frame_url TEXT NOT NULL DEFAULT '',
                    duration REAL NOT NULL DEFAULT 0,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    mime_type TEXT NOT NULL DEFAULT 'video/mp4',
                    vendor_result_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    UNIQUE(job_id, result_index),
                    FOREIGN KEY(job_id) REFERENCES video_jobs(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS delivery_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    result_index INTEGER NOT NULL,
                    delivery_mode TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    platform_message_id TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES video_jobs(id) ON DELETE CASCADE
                );
                """
            )

    def create_job(
        self,
        *,
        request: GenerationRequest,
        platform: str,
        stream_id: str,
        group_id: str,
        requester_id: str,
        triggering_message_id: str,
    ) -> tuple[Dict[str, Any], bool]:
        now = _utc_now()
        with self._lock, self._connection:
            if triggering_message_id:
                existing = self.get_job_by_trigger(stream_id, triggering_message_id)
                if existing is not None:
                    return existing, False
            job_id = str(uuid.uuid4())
            short_id = self._new_short_id()
            self._connection.execute(
                """
                INSERT INTO video_jobs (
                    id, short_id, triggering_message_id, platform, stream_id, group_id,
                    requester_id, operation, status, summary, optimized_prompt,
                    request_json, source_job_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'created', ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    short_id,
                    triggering_message_id,
                    platform,
                    stream_id,
                    group_id,
                    requester_id,
                    request.operation.value,
                    request.summary,
                    request.prompt,
                    request.to_json(),
                    request.source_job_id,
                    now,
                    now,
                ),
            )
            job = self.get_job(job_id)
            if job is None:
                raise RuntimeError("创建视频任务后无法读取记录")
            return job, True

    def get_job(self, identifier: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM video_jobs WHERE id = ? OR short_id = ? OR vendor_task_id = ? LIMIT 1",
                (identifier, identifier, identifier),
            ).fetchone()
        return dict(row) if row else None

    def get_job_by_trigger(self, stream_id: str, message_id: str) -> Optional[Dict[str, Any]]:
        if not message_id:
            return None
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM video_jobs WHERE stream_id = ? AND triggering_message_id = ? LIMIT 1",
                (stream_id, message_id),
            ).fetchone()
        return dict(row) if row else None

    def mark_submitting(self, job_id: str) -> None:
        self._update_job(job_id, status="submitting")

    def mark_submitted(self, job_id: str, vendor_task_id: str) -> None:
        now = _utc_now()
        self._update_job(
            job_id,
            status="submitted",
            vendor_status="submitted",
            vendor_task_id=vendor_task_id,
            submitted_at=now,
            error_type="",
            error_message="",
        )

    def update_snapshot(self, job_id: str, snapshot: TaskSnapshot) -> None:
        status = snapshot.status if snapshot.status in {"pending", "processing"} else "result_pending"
        self._update_job(
            job_id,
            status=status,
            vendor_status=snapshot.status,
            progress=snapshot.progress,
        )

    def complete_job(self, job_id: str, snapshot: TaskSnapshot) -> None:
        now = _utc_now()
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM video_results WHERE job_id = ?", (job_id,))
            for index, video in enumerate(snapshot.videos, 1):
                self._connection.execute(
                    """
                    INSERT INTO video_results (
                        job_id, result_index, video_url, last_frame_url, duration,
                        width, height, size_bytes, mime_type, vendor_result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        index,
                        video.url,
                        video.last_frame_url,
                        video.duration,
                        video.width,
                        video.height,
                        video.size_bytes,
                        video.mime_type,
                        json.dumps(snapshot.raw_data.get("result", {}), ensure_ascii=False),
                        now,
                    ),
                )
            self._connection.execute(
                """
                UPDATE video_jobs
                SET status = 'completed', vendor_status = 'completed', progress = 100,
                    completed_at = ?, updated_at = ?, error_type = '', error_message = ''
                WHERE id = ?
                """,
                (now, now, job_id),
            )

    def mark_failed(self, job_id: str, *, status: str, error_type: str, error_message: str) -> None:
        self._update_job(job_id, status=status, error_type=error_type, error_message=error_message)

    def set_delivery_status(self, job_id: str, status: str) -> None:
        self._update_job(job_id, delivery_status=status)

    def record_delivery_attempt(
        self,
        *,
        job_id: str,
        result_index: int,
        delivery_mode: str,
        success: bool,
        platform_message_id: str = "",
        error_message: str = "",
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO delivery_attempts (
                    job_id, result_index, delivery_mode, success,
                    platform_message_id, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    result_index,
                    delivery_mode,
                    int(success),
                    platform_message_id,
                    error_message,
                    _utc_now(),
                ),
            )

    def get_results(self, job_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM video_results WHERE job_id = ? ORDER BY result_index",
                (job_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_resumable_jobs(self) -> List[Dict[str, Any]]:
        placeholders = ",".join("?" for _ in RESUMABLE_STATUSES)
        with self._lock:
            rows = self._connection.execute(
                f"SELECT * FROM video_jobs WHERE status IN ({placeholders}) AND vendor_task_id <> '' ORDER BY created_at",
                tuple(sorted(RESUMABLE_STATUSES)),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_stream_jobs(self, stream_id: str, *, page: int = 1, page_size: int = 10) -> List[Dict[str, Any]]:
        offset = max(0, page - 1) * page_size
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM video_jobs WHERE stream_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (stream_id, page_size, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_active_stream_jobs(self, stream_id: str) -> List[Dict[str, Any]]:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        with self._lock:
            rows = self._connection.execute(
                f"SELECT * FROM video_jobs WHERE stream_id = ? AND status IN ({placeholders}) ORDER BY created_at",
                (stream_id, *sorted(ACTIVE_STATUSES)),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_completed_job(self, stream_id: str, requester_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM video_jobs
                WHERE stream_id = ? AND requester_id = ? AND status = 'completed'
                ORDER BY completed_at DESC LIMIT 1
                """,
                (stream_id, requester_id),
            ).fetchone()
        return dict(row) if row else None

    def latest_user_job(self, stream_id: str, requester_id: str) -> Optional[Dict[str, Any]]:
        """返回当前用户在聊天流中的最近任务，不要求已完成。"""

        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM video_jobs
                WHERE stream_id = ? AND requester_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (stream_id, requester_id),
            ).fetchone()
        return dict(row) if row else None

    def count_active_stream_jobs(self, stream_id: str) -> int:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        with self._lock:
            row = self._connection.execute(
                f"SELECT COUNT(*) AS count FROM video_jobs WHERE stream_id = ? AND status IN ({placeholders})",
                (stream_id, *sorted(ACTIVE_STATUSES)),
            ).fetchone()
        return int(row["count"])

    def latest_user_created_at(self, requester_id: str) -> str:
        with self._lock:
            row = self._connection.execute(
                "SELECT created_at FROM video_jobs WHERE requester_id = ? ORDER BY created_at DESC LIMIT 1",
                (requester_id,),
            ).fetchone()
        return str(row["created_at"]) if row else ""

    def count_user_jobs_since(self, requester_id: str, since: str) -> int:
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM video_jobs WHERE requester_id = ? AND created_at >= ?",
                (requester_id, since),
            ).fetchone()
        return int(row["count"])

    def _update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _utc_now()
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [*fields.values(), job_id]
        with self._lock, self._connection:
            self._connection.execute(f"UPDATE video_jobs SET {assignments} WHERE id = ?", values)

    def _new_short_id(self) -> str:
        while True:
            short_id = f"vid_{secrets.token_hex(4).upper()}"
            row = self._connection.execute("SELECT 1 FROM video_jobs WHERE short_id = ?", (short_id,)).fetchone()
            if row is None:
                return short_id


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
