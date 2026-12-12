"""Funnel instrumentation: funnel_event table (Phase 2 Batch D)

Revision ID: b7c8d9e0f1a2
Revises: a39d2fb566f8
Create Date: 2026-12-12

- New append-only funnel_event table: event name + timestamp +
  nullable user id + optional short ref tag (utm_source/ref,
  sanitised, <=64 chars). No resume content, no email/name, no IP,
  no user agent. Events: try_analyse, analyse, signup, login_return
  (see studybuddy/funnel.py).
- Additive only: prod boot (_ensure_prod_schema) creates missing
  tables, so this applies without a manual upgrade step.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "b7c8d9e0f1a2"
down_revision = "a39d2fb566f8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "funnel_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("ref", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_funnel_event_event_type", "event_type"),
        sa.Index("ix_funnel_event_user_id", "user_id"),
        sa.Index("ix_funnel_event_created_at", "created_at"),
        sa.Index("ix_funnel_event_type_created", "event_type", "created_at"),
    )


def downgrade():
    op.drop_table("funnel_event")
