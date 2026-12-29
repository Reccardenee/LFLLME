"""Align version history and workspace references with the ORM."""

import sqlalchemy as sa
from alembic import op

revision = "d9e4f6a1b2c3"
down_revision = "c8d3e4f5a6b7"
branch_labels = None
depends_on = None

WORKSPACE_FK = "fk_projects_workspace_id_workspaces"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not any(column["name"] == "event_cursor" for column in inspector.get_columns("project_versions")):
        op.add_column("project_versions", sa.Column("event_cursor", sa.Integer(), nullable=True))

    if not any(fk["constrained_columns"] == ["workspace_id"] for fk in inspector.get_foreign_keys("projects")):
        # Older databases could store a workspace reference without an existing workspace.
        op.execute(
            "UPDATE projects SET workspace_id = NULL "
            "WHERE workspace_id IS NOT NULL AND workspace_id NOT IN (SELECT id FROM workspaces)"
        )
        with op.batch_alter_table("projects") as batch:
            batch.create_foreign_key(WORKSPACE_FK, "workspaces", ["workspace_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if any(fk["name"] == WORKSPACE_FK for fk in inspector.get_foreign_keys("projects")):
        with op.batch_alter_table("projects") as batch:
            batch.drop_constraint(WORKSPACE_FK, type_="foreignkey")
    with op.batch_alter_table("project_versions") as batch:
        batch.drop_column("event_cursor")
