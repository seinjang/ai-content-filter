"""cafe article feedback

Revision ID: b3c1f2a9d4e7
Revises: 78eaf18dd46d
Create Date: 2026-11-28 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3c1f2a9d4e7"
down_revision: str | Sequence[str] | None = "78eaf18dd46d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cafe_articles",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("cafe", sa.String(length=50), nullable=False),
        sa.Column("article_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cafe", "article_id"),
    )
    op.drop_constraint("feedback_target_type", "feedback", type_="check")
    op.create_check_constraint(
        "feedback_target_type", "feedback", "target_type IN ('blog', 'post', 'cafe')"
    )
    op.add_column(
        "feedback", sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("feedback", "context")
    op.execute("DELETE FROM feedback WHERE target_type = 'cafe'")
    op.drop_constraint("feedback_target_type", "feedback", type_="check")
    op.create_check_constraint(
        "feedback_target_type", "feedback", "target_type IN ('blog', 'post')"
    )
    op.drop_table("cafe_articles")
