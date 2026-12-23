"""allow register purpose in oauth_flows

Revision ID: f3a91c4e7b22
Revises: c8e4b2a91f07
Create Date: 2026-12-23 22:10:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "f3a91c4e7b22"
down_revision: Union[str, Sequence[str], None] = "c8e4b2a91f07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Allow 'register' as an explicit OAuth flow purpose."""
    op.drop_constraint(
        op.f("ck_oauth_flows_purpose_valid"), "oauth_flows", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_oauth_flows_purpose_valid"),
        "oauth_flows",
        "purpose IN ('login', 'register', 'link', 'exchange')",
    )


def downgrade() -> None:
    """Revert oauth_flows purpose constraint to exclude 'register'."""
    op.execute("DELETE FROM oauth_flows WHERE purpose = 'register'")
    op.drop_constraint(
        op.f("ck_oauth_flows_purpose_valid"), "oauth_flows", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_oauth_flows_purpose_valid"),
        "oauth_flows",
        "purpose IN ('login', 'link', 'exchange')",
    )
