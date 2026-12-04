"""Add users, sessions, auth tokens, and owner-scoped investment data.

Revision ID: 0002_users_and_ownership
Revises: 0001_initial
"""
import os
from datetime import datetime, timezone
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from pwdlib import PasswordHash


revision = "0002_users_and_ownership"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use the same credentials that currently protect the deployed application
    # so that the legacy login remains valid after the auth implementation lands.
    legacy_username = os.getenv("APP_USERNAME")
    legacy_password = os.getenv("APP_PASSWORD")
    if not legacy_username or not legacy_password:
        raise RuntimeError(
            "Set the current APP_USERNAME and APP_PASSWORD before applying this migration. "
            "The existing portfolio data will be assigned to that legacy user."
        )

    bind = op.get_bind()
    legacy_user_id = uuid4()
    password_hash = PasswordHash.recommended().hash(legacy_password)

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("username_normalized", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("email_normalized", sa.String(length=320), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username_normalized", name="uq_users_username_normalized"),
        sa.UniqueConstraint("email_normalized", name="uq_users_email_normalized"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_sessions_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])

    for table_name in ("email_verification_tokens", "password_reset_tokens"):
        op.create_table(
            table_name,
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(
                ["user_id"], ["users.id"], name=f"fk_{table_name}_user_id_users", ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name=f"uq_{table_name}_token_hash"),
        )
        op.create_index(f"ix_{table_name}_user_id", table_name, ["user_id"])
        op.create_index(f"ix_{table_name}_expires_at", table_name, ["expires_at"])

    insert_legacy_user = sa.text(
            "INSERT INTO users "
            "(id, username, username_normalized, email, email_normalized, password_hash, "
            "email_verified_at, is_active, created_at) "
            "VALUES (:id, :username, :username_normalized, NULL, NULL, :password_hash, NULL, TRUE, :created_at)"
        ).bindparams(
            sa.bindparam("id", type_=sa.Uuid()),
            sa.bindparam("created_at", type_=sa.DateTime(timezone=True)),
        )
    bind.execute(
        insert_legacy_user,
        {
            "id": legacy_user_id,
            "username": legacy_username,
            "username_normalized": legacy_username.strip().casefold(),
            "password_hash": password_hash,
            "created_at": datetime.now(timezone.utc),
        },
    )

    op.add_column(
        "asset_classes",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", name="fk_asset_classes_user_id_users", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "accounts",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", name="fk_accounts_user_id_users", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    user_id_parameter = sa.bindparam("user_id", type_=sa.Uuid())
    bind.execute(
        sa.text("UPDATE asset_classes SET user_id = :user_id").bindparams(user_id_parameter),
        {"user_id": legacy_user_id},
    )
    bind.execute(
        sa.text("UPDATE accounts SET user_id = :user_id").bindparams(user_id_parameter),
        {"user_id": legacy_user_id},
    )

    # Replace global name uniqueness with per-user uniqueness and add a unique
    # parent key for the account-to-asset-class tenant consistency constraint.
    op.drop_index("ix_asset_classes_name", table_name="asset_classes")
    with op.batch_alter_table("asset_classes") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_unique_constraint("uq_asset_classes_id_user_id", ["id", "user_id"])
        batch_op.create_unique_constraint("uq_asset_classes_user_name", ["user_id", "name"])
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_foreign_key(
            "fk_accounts_asset_class_owner",
            "asset_classes",
            ["asset_class_id", "user_id"],
            ["id", "user_id"],
            ondelete="CASCADE",
        )
    op.create_index("ix_asset_classes_user_id", "asset_classes", ["user_id"])
    op.create_index("ix_accounts_user_id", "accounts", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_accounts_user_id", table_name="accounts")
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_constraint("fk_accounts_asset_class_owner", type_="foreignkey")
        batch_op.drop_column("user_id")

    op.drop_index("ix_asset_classes_user_id", table_name="asset_classes")
    with op.batch_alter_table("asset_classes") as batch_op:
        batch_op.drop_constraint("uq_asset_classes_user_name", type_="unique")
        batch_op.drop_constraint("uq_asset_classes_id_user_id", type_="unique")
        batch_op.drop_column("user_id")
    op.create_index("ix_asset_classes_name", "asset_classes", ["name"], unique=True)

    for table_name in ("password_reset_tokens", "email_verification_tokens"):
        op.drop_index(f"ix_{table_name}_expires_at", table_name=table_name)
        op.drop_index(f"ix_{table_name}_user_id", table_name=table_name)
        op.drop_table(table_name)
    op.drop_index("ix_sessions_expires_at", table_name="sessions")
    op.drop_index("ix_sessions_user_id", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("users")
