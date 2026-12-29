"""add generation_runs, document_revisions, and typed event envelope

Revision ID: 9a1b2c3d4e5f
Revises: 86e4a4aef720
Create Date: 2026-08-27 18:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a1b2c3d4e5f'
down_revision: Union[str, None] = '86e4a4aef720'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create generation_runs table
    op.create_table(
        'generation_runs',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('project_id', sa.String(), nullable=False),
        sa.Column('branch', sa.String(), nullable=False, server_default='main'),
        sa.Column('request', sa.JSON(), nullable=False),
        sa.Column('idempotency_key', sa.String(), nullable=True),
        sa.Column('idempotency_created_at', sa.DateTime(), nullable=True),
        sa.Column('input_state_version', sa.String(), nullable=True),
        sa.Column('state_hash', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('model_version', sa.String(), nullable=True),
        sa.Column('prompt_hash', sa.String(), nullable=True),
        sa.Column('prompt_snapshot', sa.Text(), nullable=True),
        sa.Column('retrieval_snapshot', sa.JSON(), nullable=False),
        sa.Column('compiler_version', sa.String(), nullable=True),
        sa.Column('validator_version', sa.String(), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='queued'),
        sa.Column('draft_status', sa.String(), nullable=False, server_default='generated'),
        sa.Column('state_status', sa.String(), nullable=False, server_default='no_changes'),
        sa.Column('accepted', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('iteration_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cost', sa.Float(), nullable=True),
        sa.Column('token_usage', sa.JSON(), nullable=False),
        sa.Column('proposed_events', sa.JSON(), nullable=False),
        sa.Column('facts_used', sa.JSON(), nullable=False),
        sa.Column('entities_used', sa.JSON(), nullable=False),
        sa.Column('evidence', sa.JSON(), nullable=False),
        sa.Column('warnings', sa.JSON(), nullable=False),
        sa.Column('draft', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_generation_runs_project_id'), 'generation_runs', ['project_id'], unique=False)
    op.create_index(op.f('ix_generation_runs_idempotency_key'), 'generation_runs', ['idempotency_key'], unique=False)

    # 2. Create generation_run_steps table
    op.create_table(
        'generation_run_steps',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('run_id', sa.String(), nullable=False),
        sa.Column('step', sa.Integer(), nullable=False),
        sa.Column('agent', sa.String(), nullable=False),
        sa.Column('input_hash', sa.String(), nullable=True),
        sa.Column('output', sa.JSON(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('tokens', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='ok'),
        sa.ForeignKeyConstraint(['run_id'], ['generation_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_generation_run_steps_run_id'), 'generation_run_steps', ['run_id'], unique=False)

    # 3. Create document_revisions table
    op.create_table(
        'document_revisions',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('project_id', sa.String(), nullable=False),
        sa.Column('parent_revision_id', sa.String(), nullable=True),
        sa.Column('content', sa.Text(), nullable=True),
        sa.Column('content_hash', sa.String(), nullable=False),
        sa.Column('author', sa.String(), nullable=False, server_default='user'),
        sa.Column('generation_run_id', sa.String(), nullable=True),
        sa.Column('revision_metadata', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_revision_id'], ['document_revisions.id']),
        sa.ForeignKeyConstraint(['generation_run_id'], ['generation_runs.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_document_revisions_document_id'), 'document_revisions', ['document_id'], unique=False)
    op.create_index(op.f('ix_document_revisions_project_id'), 'document_revisions', ['project_id'], unique=False)

    # 4. Add head_revision_id to documents
    with op.batch_alter_table('documents') as batch:
        batch.add_column(sa.Column('head_revision_id', sa.String(), nullable=True))
        batch.create_foreign_key(
            'fk_document_head_revision',
            'document_revisions',
            ['head_revision_id'],
            ['id'],
        )

    # 5. Add aggregate_type, aggregate_id, payload to events
    op.add_column('events', sa.Column('aggregate_type', sa.String(), nullable=True))
    op.add_column('events', sa.Column('aggregate_id', sa.String(), nullable=True))
    op.add_column('events', sa.Column('payload', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('events', 'payload')
    op.drop_column('events', 'aggregate_id')
    op.drop_column('events', 'aggregate_type')
    op.drop_constraint('fk_document_head_revision', 'documents', type_='foreignkey')
    op.drop_column('documents', 'head_revision_id')
    op.drop_index(op.f('ix_document_revisions_project_id'), table_name='document_revisions')
    op.drop_index(op.f('ix_document_revisions_document_id'), table_name='document_revisions')
    op.drop_table('document_revisions')
    op.drop_index(op.f('ix_generation_run_steps_run_id'), table_name='generation_run_steps')
    op.drop_table('generation_run_steps')
    op.drop_index(op.f('ix_generation_runs_idempotency_key'), table_name='generation_runs')
    op.drop_index(op.f('ix_generation_runs_project_id'), table_name='generation_runs')
    op.drop_table('generation_runs')
