"""Progress of background jobs on the course page: step, counts, time left, place in the queue."""

import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from core.models import IngestStatus, KbVersion
from core.progress import IngestProgress, count_pages, files_left, for_api, step_left


def test_time_left_in_a_counted_step_and_over_files() -> None:
    assert step_left(0, 10, 5.0) is None  # no pace yet
    assert step_left(2, 10, 10.0) == 40.0
    assert step_left(10, 10, 50.0) == 0.0
    # 2 s per page; file 0 (10 pages) 5 s in, file 1 has 20 pages
    assert files_left([10, 20], 0, 5.0, 2.0) == 55.0
    assert files_left([10, 20], 1, 100.0, 2.0) == 0.0  # slower than the pace: never negative
    assert files_left([10, None], 0, 0.0, 2.0) is None  # a DOCX: pages unknown
    assert files_left([10], 0, 0.0, None) is None  # nothing processed here before


def test_api_view_counts_down_from_the_last_update() -> None:
    now = datetime.now(UTC)
    stored = {
        "job": "ingest",
        "started_at": (now - timedelta(seconds=90)).isoformat(),
        "updated_at": (now - timedelta(seconds=10)).isoformat(),
        "seconds_left": 60,
    }
    out = for_api(stored)
    assert 89 <= out["elapsed"] <= 91 and 49 <= out["seconds_left"] <= 51
    assert for_api(None) is None
    assert for_api(dict(stored, seconds_left=None))["seconds_left"] is None


def test_page_counts_before_parsing(tmp_path: Path) -> None:
    pptx = tmp_path / "a.pptx"
    with zipfile.ZipFile(pptx, "w") as z:
        for name in ("ppt/slides/slide1.xml", "ppt/slides/slide2.xml", "ppt/slides/_rels/x.rels"):
            z.writestr(name, "<x/>")
    assert count_pages(pptx) == 2
    (tmp_path / "b.docx").write_bytes(b"PK")
    assert count_pages(tmp_path / "b.docx") is None
    (tmp_path / "c.pdf").write_bytes(b"not a pdf")
    assert count_pages(tmp_path / "c.pdf") is None
    pdfium = pytest.importorskip("pypdfium2")
    pdf = pdfium.PdfDocument.new()
    for _ in range(3):
        pdf.new_page(200, 200)
    pdf.save(tmp_path / "d.pdf")
    assert count_pages(tmp_path / "d.pdf") == 3


class _Recorder:
    def __init__(self) -> None:
        self.updates: list[dict] = []

    def update(self, **fields) -> None:
        self.updates.append(fields)


def test_ingest_progress_names_the_file_step_and_time_left() -> None:
    rec = _Recorder()
    steps = IngestProgress(rec, ["a.pdf", "b.pptx"], [10, 20], 1.0)
    steps.for_file(0)("parse", 0, 0)
    steps.for_file(1)("embed", 8, 16)
    first, second = rec.updates
    assert first["file"] == "a.pdf" and first["file_no"] == 1 and first["files"] == 2
    assert 29 <= first["seconds_left"] <= 30  # 30 pages at 1 s each, just started
    assert second["file"] == "b.pptx" and second["stage"] == "embed"
    assert second["done"] == 8 and second["total"] == 16 and second["pages"] == 20


@pytest.mark.db
def test_check_job_shows_progress_while_it_runs_and_clears_it(app_engine: Engine, course) -> None:
    from core.checks import check_version
    from tests.test_checks import _search, _version

    kb_id, _ = course
    vid = _version(app_engine, kb_id, 1, {"a.pdf": ("h-a", 4)})
    seen: list[dict | None] = []

    def write(subject, slide, style):
        with Session(app_engine) as s:
            seen.append(s.get(KbVersion, vid).progress)
        return f"Pitanje o {slide.file_name} {slide.page}?"

    check_version(vid, total=3, write=write, search_fn=_search())
    assert seen[0]["job"] == "check" and seen[0]["stage"] == "write" and seen[0]["total"] == 3
    with Session(app_engine) as s:
        assert s.get(KbVersion, vid).progress is None


def _job(c, lock: str, *, status: str = "todo", scheduled_at=None) -> None:
    c.execute(
        text(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, queueing_lock, args, status,"
            " scheduled_at) VALUES ('ingest', 'test_task', :lock, '{}', :status, :at)"
        ),
        {"lock": lock, "status": status, "at": scheduled_at},
    )


@pytest.mark.db
def test_queue_place_counts_the_jobs_that_run_first(app_engine: Engine, course) -> None:
    from app.main import app
    from jobs import queue_place

    kb_id, teacher = course
    tag = uuid.uuid4().hex
    with Session(app_engine) as s, s.begin():
        v = KbVersion(kb_id=kb_id, version=1, ingest_status=IngestStatus.queued)
        s.add(v)
        s.flush()
        vid = v.id
    later = datetime.now(UTC) + timedelta(hours=1)
    try:
        with app_engine.begin() as c:
            _job(c, f"{tag}-first")
            _job(c, f"{tag}-later", scheduled_at=later)  # the periodic poll: not yet due
            _job(c, f"ingest:{vid}")
        first, mine = queue_place(f"{tag}-first"), queue_place(f"ingest:{vid}")
        assert first["running"] is False and mine["ahead"] == first["ahead"] + 1
        assert queue_place(f"{tag}-nothing") is None

        http = TestClient(app)
        listed = http.get(
            f"/api/courses/{kb_id}/versions", headers={"X-CMP-Dev-Teacher": teacher}
        ).json()
        assert listed[0]["queue"] == mine and listed[0]["progress"] is None

        with app_engine.begin() as c:
            c.execute(
                text("UPDATE procrastinate_jobs SET status = 'doing' WHERE queueing_lock = :l"),
                {"l": f"ingest:{vid}"},
            )
        assert queue_place(f"ingest:{vid}") == {"running": True, "ahead": 0}
    finally:
        with app_engine.begin() as c:
            c.execute(
                text(
                    "DELETE FROM procrastinate_jobs WHERE queueing_lock LIKE :t"
                    " OR queueing_lock = :v"
                ),
                {"t": f"{tag}%", "v": f"ingest:{vid}"},
            )
