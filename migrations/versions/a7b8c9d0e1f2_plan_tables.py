"""Adaptive Daily Plan tables (Phase 1+2, 2026-12-05)

Revision ID: a7b8c9d0e1f2
Revises: ef8a36f12059
Create Date: 2026-12-05

- New daily_plan table: one row per user per IST calendar day holding
  the engine's plan payload (blocks, readiness, blocked notes).
- New topic_mastery table: per-(user, topic, source) mastery baseline
  written by the diagnostic (source="diagnostic"); "practice" rows are
  reserved for a future sync — practice mastery is computed live from
  attempt tables today.
- user.target_date (Date, nullable) + user.daily_minutes (Integer,
  nullable): optional plan preferences. No countdown UI exists when
  target_date is NULL.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "a7b8c9d0e1f2"
down_revision = "ef8a36f12059"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "daily_plan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "plan_date",
                            name="uq_daily_plan_user_date"),
        sa.Index("ix_daily_plan_user_id", "user_id"),
        sa.Index("ix_daily_plan_plan_date", "plan_date"),
    )
    op.create_table(
        "topic_mastery",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("topic_key", sa.String(length=80), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("correct", sa.Integer(), nullable=False),
        sa.Column("last_practised", sa.DateTime(), nullable=True),
        sa.Column("mastery", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("self_reported", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "topic_key", "source",
                            name="uq_topic_mastery_user_topic_source"),
        sa.Index("ix_topic_mastery_user_id", "user_id"),
        sa.Index("ix_topic_mastery_topic_key", "topic_key"),
        sa.Index("ix_topic_mastery_user_topic", "user_id", "topic_key"),
    )
    op.add_column("user", sa.Column("target_date", sa.Date(), nullable=True))
    op.add_column("user", sa.Column("daily_minutes", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("user", "daily_minutes")
    op.drop_column("user", "target_date")
    op.drop_table("topic_mastery")
    op.drop_table("daily_plan")
