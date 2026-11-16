"""In-process async job table for batch generation.

Jobs live in memory (lost on restart); generation is idempotent so the
agent can simply re-submit. Terminal snapshots are appended to a JSONL
history file (M2-T3) and restored read-only on startup — the history is
INSPECTABLE after a restart but never resumable: retry/cancel answer 404,
re-submit instead. See design doc §D6.
"""
import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .core.config import DATA_DIR

logger = logging.getLogger(__name__)


@dataclass
class JobItem:
    payload: Dict[str, Any]
    status: str = "pending"          # pending|running|done|error|cancelled
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@dataclass
class Job:
    id: str
    total: int
    items: List[JobItem] = field(default_factory=list)
    status: str = "queued"           # queued|running|done|cancelled
    created_at: str = ""
    concurrency: int = 1
    # worker kept for E-2 failed-item retry (never serialized)
    worker: Optional[Callable[[Dict[str, Any]], Any]] = None
    # E-1 cooperative cancel: checked before each item starts; a running
    # SwarmUI request is never interrupted mid-flight.
    cancelled: bool = False
    # guards against two concurrent retry_failed() passes double-submitting
    # the same payloads to SwarmUI (review P2)
    retrying: bool = False


_jobs: Dict[str, Job] = {}
_semaphores: Dict[str, asyncio.Semaphore] = {}
# payload items carry img2img base64 data URLs — bound the table (LRU over
# terminal jobs) so a long-running server doesn't grow without end
_MAX_JOBS = 32

# --- M2-T3 history persistence: JSONL of terminal snapshots -------------
_HISTORY_FILE = DATA_DIR / "jobs" / "history.jsonl"
_HISTORY_LIMIT = 200          # restored snapshots kept in memory
_ROTATE_BYTES = 5 * 1024 * 1024
_RESTORED: Dict[str, Dict[str, Any]] = {}   # job_id -> snapshot (read-only)


def _load_history() -> None:
    """Startup restore: last N terminal snapshots, READ-ONLY (inspectable,
    never resumable)."""
    if not _HISTORY_FILE.exists():
        return
    try:
        lines = _HISTORY_FILE.read_text(encoding="utf-8").strip().splitlines()
        for line in lines[-_HISTORY_LIMIT:]:
            try:
                snap = json.loads(line)
                _RESTORED[snap.get("job_id", "")] = snap
            except (json.JSONDecodeError, KeyError):
                continue
        if _RESTORED:
            logger.info("restored %d terminal job snapshot(s) from history",
                        len(_RESTORED))
    except OSError as e:
        logger.warning("job history unreadable: %s", e)


def _rotate_history() -> None:
    try:
        if _HISTORY_FILE.exists() and _HISTORY_FILE.stat().st_size > _ROTATE_BYTES:
            lines = _HISTORY_FILE.read_text(encoding="utf-8").strip().splitlines()
            _HISTORY_FILE.write_text(
                "\n".join(lines[-_HISTORY_LIMIT:]) + "\n", encoding="utf-8")
    except OSError as e:
        logger.warning("job history rotation skipped: %s", e)


def _persist_snapshot(job: Job) -> None:
    try:
        _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        snap = job_snapshot(job.id)
        if not snap:
            return
        snap["persisted_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(_HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(snap, ensure_ascii=False) + "\n")
        _RESTORED[snap["job_id"]] = snap
        _rotate_history()
    except (OSError, TypeError, ValueError) as e:
        # TypeError/ValueError: a future non-JSON-serializable result must
        # not become an unhandled task exception (review P3)
        logger.warning("job history write skipped: %s", e)


_load_history()


def create_job(payloads: List[Dict[str, Any]], concurrency: int = 1) -> Job:
    job = Job(id=uuid.uuid4().hex, total=len(payloads),
              items=[JobItem(payload=p) for p in payloads],
              created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              concurrency=max(1, min(4, concurrency)))
    _jobs[job.id] = job
    _semaphores[job.id] = asyncio.Semaphore(job.concurrency)
    _evict_old_jobs()
    return job


def _evict_old_jobs() -> None:
    terminal = [j for j in _jobs.values()
                if all(i.status in ("done", "error", "cancelled")
                       for i in j.items)]
    excess = len(_jobs) - _MAX_JOBS
    if excess <= 0:
        return
    # oldest terminal jobs first (created_at is second-granular; id breaks ties)
    terminal.sort(key=lambda j: (j.created_at, j.id))
    for job in terminal[:excess]:
        _jobs.pop(job.id, None)
        _semaphores.pop(job.id, None)


def job_snapshot(job_id: str) -> Optional[Dict[str, Any]]:
    job = _jobs.get(job_id)
    if not job:
        restored = _RESTORED.get(job_id)
        if restored:
            out = dict(restored)
            out["restored"] = True   # inspectable history, NOT resumable
            return out
        return None
    done = sum(1 for i in job.items if i.status in ("done", "error"))
    if job.total == 0 or (done == job.total and job.total > 0):
        job.status = "done"
    elif job.cancelled or any(i.status == "cancelled" for i in job.items):
        job.status = "cancelled"
    elif done > 0 or any(i.status == "running" for i in job.items):
        job.status = "running"
    # else: keep the honest "queued" (a first poll must not fake "running")
    # prompt echo is truncated and payload-only: init/mask images (base64)
    # are never part of the prompt field, so snapshots stay small (E-2).
    return {"job_id": job.id, "status": job.status, "total": job.total,
            "done": done, "created_at": job.created_at,
            "cancelled": job.cancelled,
            "items": [{"index": n, "panel_id": i.payload.get("panel_id"),
                       "prompt": (i.payload.get("prompt") or "")[:200],
                       "status": i.status, "result": i.result, "error": i.error}
                      for n, i in enumerate(job.items)]}


def cancel_job(job_id: str) -> Optional[Job]:
    """Cooperative cancel (E-1): flag the job; pending items skip execution
    (marked 'cancelled' by the runner), running items finish naturally.
    Idempotent — cancelling twice is a no-op."""
    job = _jobs.get(job_id)
    if job is None:
        return None
    job.cancelled = True
    return job


async def run_job(job_id: str, worker: Callable[[Dict[str, Any]], Any]) -> None:
    job = _jobs.get(job_id)
    if job is None:
        return
    job.worker = worker
    await _run_items(job, list(job.items))


async def retry_failed(job_id: str,
                       indices: Optional[List[int]] = None) -> Optional[Dict[str, Any]]:
    """Re-run failed OR cancelled items (E-2) with their original in-memory
    payloads — a cancelled job can be resumed deterministically this way.
    Returns {"job": job, "retried": [indices...]} or None for unknown job /
    missing worker. Indices pointing at done/running/pending items are
    rejected."""
    job = _jobs.get(job_id)
    if job is None or job.worker is None:
        return None
    if job.retrying:
        raise ValueError("a retry of this job is already in progress")
    job.retrying = True
    try:
        return await _retry_failed_inner(job, indices)
    finally:
        job.retrying = False


async def _retry_failed_inner(job: Job,
                              indices: Optional[List[int]]) -> Dict[str, Any]:
    wanted = set(indices) if indices is not None else None
    targets: List[int] = []
    for n, item in enumerate(job.items):
        retryable = item.status in ("error", "cancelled")
        if wanted is not None and n not in wanted:
            continue
        if wanted is not None and not retryable:
            raise ValueError(f"item {n} is {item.status}, not error/cancelled")
        if retryable:
            targets.append(n)
    if wanted is not None and not targets:
        raise ValueError("no failed/cancelled items among the given indices")
    if not targets:
        return {"job": job, "retried": []}

    job.cancelled = False   # a retry re-arms a cancelled job
    await _run_items(job, [job.items[n] for n in targets])
    return {"job": job, "retried": targets}


async def _run_items(job: Job, items: List[JobItem]) -> None:
    sem = _semaphores[job.id]
    job.status = "running"

    async def _one(item: JobItem):
        async with sem:
            if job.cancelled:
                item.status = "cancelled"
                return
            item.status = "running"
            try:
                item.result = await job.worker(item.payload)
                item.status = "done"
            except Exception as e:
                item.error = str(e)
                item.status = "error"

    await asyncio.gather(*[_one(i) for i in items])
    if all(i.status in ("done", "error", "cancelled") for i in job.items):
        job.status = "cancelled" if any(i.status == "cancelled"
                                        for i in job.items) else "done"
        _persist_snapshot(job)   # M2-T3: terminal snapshots land in the JSONL
