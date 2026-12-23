"""add oauth tables and nullable password

Revision ID: c8e4b2a91f07
Revises: 3694c71145dd
Create Date: 2026-12-23 16:47:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8e4b2a91f07'
down_revision: Union[str, Sequence[str], None] = '3694c71145dd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'oauth_accounts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('provider_subject', sa.String(length=255), nullable=False),
        sa.Column('provider_email', sa.String(length=254), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("provider IN ('google')", name=op.f('ck_oauth_accounts_provider_valid')),
        sa.CheckConstraint('provider_email = lower(provider_email)', name=op.f('ck_oauth_accounts_provider_email_lowercase')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_oauth_accounts_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_oauth_accounts')),
        sa.UniqueConstraint('provider', 'provider_subject', name='uq_oauth_accounts_provider_subject'),
        sa.UniqueConstraint('user_id', 'provider', name='uq_oauth_accounts_user_provider'),
    )
    op.create_index(op.f('ix_oauth_accounts_user_id'), 'oauth_accounts', ['user_id'], unique=False)

    op.create_table(
        'oauth_flows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('purpose', sa.String(length=16), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('nonce', sa.String(length=64), nullable=True),
        sa.Column('code_verifier', sa.String(length=128), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("purpose IN ('login', 'link', 'exchange')", name=op.f('ck_oauth_flows_purpose_valid')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_oauth_flows_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_oauth_flows')),
        sa.UniqueConstraint('token_hash', name=op.f('uq_oauth_flows_token_hash')),
    )
    op.create_index(op.f('ix_oauth_flows_expires_at'), 'oauth_flows', ['expires_at'], unique=False)

    op.alter_column(
        'users',
        'hashed_password',
        existing_type=sa.String(length=255),
        nullable=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        'users',
        'hashed_password',
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.drop_index(op.f('ix_oauth_flows_expires_at'), table_name='oauth_flows')
    op.drop_table('oauth_flows')
    op.drop_index(op.f('ix_oauth_accounts_user_id'), table_name='oauth_accounts')
    op.drop_table('oauth_accounts')
