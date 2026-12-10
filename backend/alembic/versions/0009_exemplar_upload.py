"""draft exemplars: uploader, check time, de-identification report

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0009'
down_revision: Union[str, None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('draft_exemplars', sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
    op.add_column('draft_exemplars', sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('draft_exemplars', sa.Column('deid_report', sa.JSON(), nullable=True))
    op.add_column('draft_exemplars', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for col in ('updated_at', 'deid_report', 'checked_at', 'created_by'):
        op.drop_column('draft_exemplars', col)
