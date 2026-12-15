"""What a background job is doing right now, for the course page.

- kb_version.progress: the ingest or check job's current step, counts and time estimate while
  it runs; NULL when no job runs on the version.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-15
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE kb_version ADD COLUMN progress jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE kb_version DROP COLUMN progress")
