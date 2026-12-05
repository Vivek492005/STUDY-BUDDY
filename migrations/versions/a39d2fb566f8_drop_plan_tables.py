"""Drop Adaptive Daily Plan tables (revert of Phase 1+2, 2026-12-05)

Revision ID: a39d2fb566f8
Revises: a7b8c9d0e1f2
Create Date: 2026-12-05

Vivek asked for the whole Today Plan feature to be removed the same night
it shipped. A plain ``git revert`` of the feature commit deleted the
a7b8c9d0e1f2 migration file — but that migration had already applied on
prod (the app stamps to head at boot), so the next deploy failed at
startup with "Can't locate revision identified by 'a7b8c9d0e1f2'".

Rule learned: never delete an applied migration. Instead, restore the
file and add a new migration that undoes it. This one drops the two plan
tables and the two User columns. On prod the app only stamps to head at
boot (``flask db upgrade`` never runs there), so the tables stay in the
database as orphans until someone runs the upgrade — harmless, no user
data ever lived in them (prod has 0 users; guest plans were session-only).
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "a39d2fb566f8"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("topic_mastery")
    op.drop_table("daily_plan")
    op.drop_column("user", "daily_minutes")
    op.drop_column("user", "target_date")


def downgrade():
    # Recreate exactly what a7b8c9d0e1f2 created (copied verbatim).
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
