"""lawyer signature: 변호사 서명 이미지(PNG)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-30 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0012'
down_revision: Union[str, None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('signature_file', sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'signature_file')
