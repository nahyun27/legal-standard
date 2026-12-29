"""draft learning: 최종본 예시·작성 규칙·초안 품질

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-29 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0011'
down_revision: Union[str, None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('draft_exemplars', sa.Column('source', sa.String(10), nullable=False, server_default='upload'))
    op.add_column('draft_exemplars', sa.Column('case_id', sa.Integer(), sa.ForeignKey('cases.id', ondelete='SET NULL'), nullable=True))
    op.create_index('ix_draft_exemplars_case_id', 'draft_exemplars', ['case_id'], unique=True)
    op.add_column('cases', sa.Column('draft_metrics', sa.JSON(), nullable=True))
    op.create_table(
        'draft_style_rules',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('service_slug', sa.String(40), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
        sa.Column('source', sa.String(10), nullable=False, server_default='ai'),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('approved_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_draft_style_rules_service_slug', 'draft_style_rules', ['service_slug'])


def downgrade() -> None:
    op.drop_index('ix_draft_style_rules_service_slug', 'draft_style_rules')
    op.drop_table('draft_style_rules')
    op.drop_column('cases', 'draft_metrics')
    op.drop_index('ix_draft_exemplars_case_id', 'draft_exemplars')
    op.drop_column('draft_exemplars', 'case_id')
    op.drop_column('draft_exemplars', 'source')
