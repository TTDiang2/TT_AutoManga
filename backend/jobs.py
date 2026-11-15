"""In-process async job table for batch generation.

Jobs live in memory only (lost on restart); generation is idempotent so the
agent can simply re-submit. See design doc §D6.
"""
import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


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


_jobs: Dict[str, Job] = {}
_semaphores: Dict[str, asyncio.Semaphore] = {}


def create_job(payloads: List[Dict[str, Any]], concurrency: int = 1) -> Job:
    job = Job(id=uuid.uuid4().hex, total=len(payloads),
              items=[JobItem(payload=p) for p in payloads],
              created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              concurrency=max(1, min(4, concurrency)))
    _jobs[job.id] = job
    _semaphores[job.id] = asyncio.Semaphore(job.concurrency)
    return job


def job_snapshot(job_id: str) -> Optional[Dict[str, Any]]:
    job = _jobs.get(job_id)
    if not job:
        return None
    done = sum(1 for i in job.items if i.status in ("done", "error"))
    if done == job.total and job.total > 0:
        job.status = "done"
    elif job.cancelled or any(i.status == "cancelled" for i in job.items):
        job.status = "cancelled"
    elif done > 0 or job.status == "queued":
        job.status = "running"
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
    """Re-run error items (E-2) with their original in-memory payloads.
    Returns {"job": job, "retried": [indices...]} or None for unknown job /
    missing worker. Non-error indices are rejected."""
    job = _jobs.get(job_id)
    if job is None or job.worker is None:
        return None
    wanted = set(indices) if indices is not None else None
    targets: List[int] = []
    for n, item in enumerate(job.items):
        if wanted is not None and n not in wanted:
            continue
        if wanted is not None and item.status != "error":
            raise ValueError(f"item {n} is {item.status}, not error")
        if item.status == "error":
            targets.append(n)
    if wanted is not None and not targets:
        raise ValueError("no failed items among the given indices")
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
