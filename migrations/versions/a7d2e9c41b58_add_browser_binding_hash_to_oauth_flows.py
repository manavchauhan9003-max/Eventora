"""add browser_binding_hash to oauth_flows

Revision ID: a7d2e9c41b58
Revises: f3a91c4e7b22
Create Date: 2026-12-24 08:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7d2e9c41b58"
down_revision: Union[str, Sequence[str], None] = "f3a91c4e7b22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable SHA-256 browser-binding hash for OAuth Login CSRF protection."""
    op.add_column(
        "oauth_flows",
        sa.Column("browser_binding_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    """Remove browser_binding_hash from oauth_flows."""
    op.drop_column("oauth_flows", "browser_binding_hash")
