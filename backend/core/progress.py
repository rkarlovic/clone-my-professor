"""What a background job on a version is doing right now, for the course page.

The ingest and check jobs write their current step and counts to `kb_version.progress` (at
most every few seconds, a step change at once) and clear it when they end. The estimate of the
time left comes from how fast this installation processed earlier material
(`seconds_per_page`), or, inside a step with a known count, from the step's own pace so far.
It is a rough guide for the teacher, nothing depends on it.
"""

import time
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import app_engine
from core.models import IngestStatus, KbVersion

WRITE_EVERY_S = 2.0
HISTORY_VERSIONS = 20  # recent processed versions the pace is taken from
# Timings that grow with the material (the context step is optional and much slower; uploads
# run without it, so it is left out of the pace and estimated from its own count instead).
PACE_STEPS = ("parse_and_chunk", "embedding", "store")


class Progress:
    """Writes one job's progress to its version. Never raises: progress is only for show."""

    def __init__(self, version_id: uuid.UUID, job: str) -> None:
        self.version_id = version_id
        self.state: dict = {"job": job, "started_at": _now()}
        self._written = 0.0

    def update(self, *, force: bool = False, **fields) -> None:
        if "stage" in fields and fields["stage"] != self.state.get("stage"):
            self.state["stage_started_at"] = _now()
            force = True
        self.state.update(fields)
        if force or time.monotonic() - self._written >= WRITE_EVERY_S:
            self._write(dict(self.state, updated_at=_now()))

    def clear(self) -> None:
        self._write(None)

    def _write(self, value: dict | None) -> None:
        try:
            with Session(app_engine()) as s, s.begin():
                v = s.get(KbVersion, self.version_id)
                if v is not None:
                    v.progress = value
            self._written = time.monotonic()
        except Exception:  # noqa: BLE001 - never break the job over its progress line
            pass


class IngestProgress:
    """The ingest job's progress over its files: which file, which step, and the time left
    (files still to do at the installation's pace; the optional context step at its own)."""

    def __init__(
        self, progress: Progress, files: list[str], pages: list[int | None], pace: float | None
    ) -> None:
        self.progress, self.files, self.pages, self.pace = progress, files, pages, pace

    def for_file(self, n: int):
        """The `on_step(stage, done, total)` callback for file `n` (0-based), started now."""
        file_started = time.monotonic()
        context_started: list[float] = []

        def on_step(stage: str, done: int, total: int) -> None:
            now = time.monotonic()
            left = files_left(self.pages, n, now - file_started, self.pace)
            if stage == "context":
                if not context_started:
                    context_started.append(now)
                in_step = step_left(done, total, now - context_started[0])
                left = None if in_step is None or left is None else left + in_step
            self.progress.update(
                stage=stage,
                file=self.files[n],
                file_no=n + 1,
                files=len(self.files),
                pages=self.pages[n],
                done=done,
                total=total,
                seconds_left=None if left is None else round(left),
            )

        return on_step


def seconds_per_page(session: Session) -> float | None:
    """This installation's pace: processing seconds per page over recent processed versions
    (parse cache hits make it a little optimistic). None before anything was processed."""
    reports = session.scalars(
        select(KbVersion.ingest_report)
        .where(KbVersion.ingest_status == IngestStatus.ready, KbVersion.ingest_report.is_not(None))
        .order_by(KbVersion.created_at.desc())
        .limit(HISTORY_VERSIONS)
    ).all()
    seconds = pages = 0.0
    for r in reports:
        timings, n = r.get("timings") or {}, r.get("pages") or 0
        if n:
            seconds += sum(timings.get(k, 0.0) for k in PACE_STEPS)
            pages += n
    return seconds / pages if pages and seconds else None


def count_pages(path: Path) -> int | None:
    """Pages of a PDF, slides of a PPTX; None when it cannot be told cheaply (DOCX, a damaged
    file)."""
    try:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(path)
            try:
                return len(pdf)
            finally:
                pdf.close()
        if suffix == ".pptx":
            with zipfile.ZipFile(path) as z:
                return sum(
                    1
                    for n in z.namelist()
                    if n.startswith("ppt/slides/slide") and n.endswith(".xml")
                )
    except Exception:  # noqa: BLE001 - the estimate is optional
        return None
    return None


def files_left(pages: list[int | None], current: int, elapsed_in_file: float, pace: float | None):
    """Seconds left for files `current`… (0-based), the current one `elapsed_in_file` s in;
    None when the pace or a page count is unknown."""
    rest = pages[current:]
    if pace is None or any(p is None for p in rest):
        return None
    left = sum(rest) * pace - elapsed_in_file
    return max(left, 0.0)


def step_left(done: int, total: int, elapsed: float) -> float | None:
    """Seconds left in a counted step at its pace so far."""
    if done <= 0 or total <= done:
        return None if done <= 0 else 0.0
    return elapsed / done * (total - done)


def for_api(progress: dict | None) -> dict | None:
    """The stored progress with `elapsed` and `seconds_left` as of now (the server's clock, so
    the browser's clock does not matter)."""
    if not progress:
        return None
    now = datetime.now(UTC)
    out = dict(progress)
    started = _parse(progress.get("started_at"))
    out["elapsed"] = round((now - started).total_seconds()) if started else None
    left, updated = progress.get("seconds_left"), _parse(progress.get("updated_at"))
    if left is not None and updated:
        out["seconds_left"] = round(max(left - (now - updated).total_seconds(), 0))
    return out


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _parse(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
