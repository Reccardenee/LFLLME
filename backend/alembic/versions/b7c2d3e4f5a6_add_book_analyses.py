"""add book analyses

Revision ID: b7c2d3e4f5a6
Revises: 9a1b2c3d4e5f
"""
from alembic import op
import sqlalchemy as sa

revision = 'b7c2d3e4f5a6'
down_revision = '9a1b2c3d4e5f'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'book_analyses',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('project_id', sa.String(), nullable=False),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='queued'),
        sa.Column('source_title', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('provider', sa.String(), nullable=True),
        sa.Column('source_hash', sa.String(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('proposals', sa.JSON(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_book_analyses_project_id', 'book_analyses', ['project_id'])
    op.create_index('ix_book_analyses_document_id', 'book_analyses', ['document_id'])


def downgrade():
    op.drop_index('ix_book_analyses_document_id', table_name='book_analyses')
    op.drop_index('ix_book_analyses_project_id', table_name='book_analyses')
    op.drop_table('book_analyses')
