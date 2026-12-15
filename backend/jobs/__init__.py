"""Background jobs. Code enqueues work only through the functions here (CLAUDE.md "Traffic and
scaling"): the queue behind them (Procrastinate today) can be swapped without touching callers.

Callers must have opened the queue once per process: `open_queue()` (the API does it at
startup) and `close_queue()` at shutdown.
"""

import uuid


def open_queue() -> None:
    from jobs.app import app

    app.open()


def close_queue() -> None:
    from jobs.app import app

    app.close()


def enqueue_ingest(kb_version_id: uuid.UUID, kb_id: uuid.UUID) -> int:
    """Queue processing of an uploaded draft version. One ingest per course runs at a time
    (lock), and the same version is never queued twice while waiting (queueing_lock)."""
    from jobs.tasks import ingest_version

    return ingest_version.configure(
        lock=f"kb:{kb_id}", queueing_lock=f"ingest:{kb_version_id}"
    ).defer(kb_version_id=str(kb_version_id))


def enqueue_checks(kb_version_id: uuid.UUID, kb_id: uuid.UUID) -> int:
    """Queue the check of a processed version (write check questions for new documents, score
    its search). Same per-course lock as ingest, so two checks never write questions for the
    same new document at once."""
    from jobs.tasks import check_version

    return check_version.configure(
        lock=f"kb:{kb_id}", queueing_lock=f"check:{kb_version_id}"
    ).defer(kb_version_id=str(kb_version_id))


def enqueue_persona_check(persona_id: uuid.UUID, kb_id: uuid.UUID) -> int:
    """Queue the activation check of a persona (answers a sample with it, then activates or
    rejects it)."""
    from jobs.tasks import check_persona

    return check_persona.configure(lock=f"kb:{kb_id}", queueing_lock=f"persona:{persona_id}").defer(
        persona_id=str(persona_id)
    )


def enqueue_sync(map_id: uuid.UUID, kb_id: uuid.UUID) -> int | None:
    """Queue a material sync of one linked LMS course (same per-course lock as ingest). None if
    one is already waiting."""
    from procrastinate.exceptions import AlreadyEnqueued

    from jobs.tasks import sync_course

    try:
        return sync_course.configure(lock=f"kb:{kb_id}", queueing_lock=f"sync:{map_id}").defer(
            map_id=str(map_id)
        )
    except AlreadyEnqueued:
        return None


def queue_place(queueing_lock: str) -> dict | None:
    """Where a waiting or running job stands: {"running": bool, "ahead": jobs that run before
    it}. None when no such job waits or runs. Jobs run one at a time (scripts.worker), in
    priority and then queueing order; jobs scheduled for later (the periodic LMS poll) are not
    counted until their time."""
    from sqlalchemy import text

    from core.db import app_engine

    with app_engine().connect() as c:
        mine = c.execute(
            text(
                "SELECT id, priority, status FROM procrastinate_jobs"
                " WHERE queueing_lock = :lock AND status IN ('todo', 'doing')"
                " ORDER BY id LIMIT 1"
            ),
            {"lock": queueing_lock},
        ).first()
        if mine is None:
            return None
        if mine.status == "doing":
            return {"running": True, "ahead": 0}
        ahead = c.execute(
            text(
                "SELECT count(*) FROM procrastinate_jobs WHERE id <> :id AND ("
                " status = 'doing' OR (status = 'todo'"
                "  AND (scheduled_at IS NULL OR scheduled_at <= now())"
                "  AND (priority > :priority OR (priority = :priority AND id < :id))))"
            ),
            {"id": mine.id, "priority": mine.priority},
        ).scalar_one()
    return {"running": False, "ahead": ahead}
