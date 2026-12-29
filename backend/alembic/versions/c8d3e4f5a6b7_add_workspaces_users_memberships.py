"""add users, workspaces, memberships, projects.workspace_id

Revision ID: c8d3e4f5a6b7
Revises: b7c2d3e4f5a6

Auth/workspace models (User, Workspace, Membership in
app/models/{user,workspace,membership}.py + Project.workspace_id)
were added without a migration, so existing databases fail on
POST /projects with "table projects has no column named workspace_id".

Guards: dev servers run Base.metadata.create_all on startup, which may
have already created the tables (but never adds the missing column to
the existing projects table). Each step is skipped if already applied.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8d3e4f5a6b7'
down_revision: Union[str, None] = 'b7c2d3e4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_names(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _column_names(bind, table: str) -> set:
    try:
        return {c['name'] for c in sa.inspect(bind).get_columns(table)}
    except Exception:
        return set()


def _index_names(bind, table: str) -> set:
    try:
        return {i['name'] for i in sa.inspect(bind).get_indexes(table)}
    except Exception:
        return set()


def upgrade() -> None:
    bind = op.get_bind()
    tables = _table_names(bind)

    if 'users' not in tables:
        op.create_table(
            'users',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('email', sa.String(), nullable=False),
            sa.Column('hashed_password', sa.String(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
    if 'ix_users_email' not in _index_names(bind, 'users'):
        op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)

    if 'workspaces' not in tables:
        op.create_table(
            'workspaces',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('owner_id', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'workspace_memberships' not in tables:
        op.create_table(
            'workspace_memberships',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('workspace_id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('role', sa.String(), nullable=False, server_default='editor'),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
    membership_indexes = _index_names(bind, 'workspace_memberships')
    if 'ix_workspace_memberships_workspace_id' not in membership_indexes:
        op.create_index(
            op.f('ix_workspace_memberships_workspace_id'),
            'workspace_memberships', ['workspace_id'], unique=False,
        )
    if 'ix_workspace_memberships_user_id' not in membership_indexes:
        op.create_index(
            op.f('ix_workspace_memberships_user_id'),
            'workspace_memberships', ['user_id'], unique=False,
        )

    if 'workspace_id' not in _column_names(bind, 'projects'):
        op.add_column('projects', sa.Column('workspace_id', sa.String(), nullable=True))
    if 'ix_projects_workspace_id' not in _index_names(bind, 'projects'):
        op.create_index(op.f('ix_projects_workspace_id'), 'projects', ['workspace_id'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if 'ix_projects_workspace_id' in _index_names(bind, 'projects'):
        op.drop_index(op.f('ix_projects_workspace_id'), table_name='projects')
    if 'workspace_id' in _column_names(bind, 'projects'):
        op.drop_column('projects', 'workspace_id')
    tables = _table_names(bind)
    if 'workspace_memberships' in tables:
        op.drop_table('workspace_memberships')
    if 'workspaces' in tables:
        op.drop_table('workspaces')
    if 'users' in tables:
        op.drop_table('users')
