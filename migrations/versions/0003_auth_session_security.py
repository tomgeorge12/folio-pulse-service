"""Add CSRF state, pending email changes, and auth throttling.

Revision ID: 0003_auth_session_security
Revises: 0002_users_and_ownership
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_auth_session_security"
down_revision = "0002_users_and_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("pending_email", sa.String(length=320), nullable=True))
    op.add_column("users", sa.Column("pending_email_normalized", sa.String(length=320), nullable=True))
    with op.batch_alter_table("users") as batch_op:
        batch_op.create_unique_constraint(
            "uq_users_pending_email_normalized", ["pending_email_normalized"]
        )

    op.add_column(
        "sessions", sa.Column("csrf_token_hash", sa.String(length=64), nullable=True)
    )
    with op.batch_alter_table("sessions") as batch_op:
        batch_op.alter_column("csrf_token_hash", existing_type=sa.String(length=64), nullable=False)

    op.add_column(
        "email_verification_tokens", sa.Column("target_email", sa.String(length=320), nullable=True)
    )

    op.create_table(
        "auth_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_auth_attempts_action_key_time",
        "auth_attempts",
        ["action", "key_hash", "attempted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_auth_attempts_action_key_time", table_name="auth_attempts")
    op.drop_table("auth_attempts")
    op.drop_column("email_verification_tokens", "target_email")
    with op.batch_alter_table("sessions") as batch_op:
        batch_op.drop_column("csrf_token_hash")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("uq_users_pending_email_normalized", type_="unique")
        batch_op.drop_column("pending_email_normalized")
        batch_op.drop_column("pending_email")
