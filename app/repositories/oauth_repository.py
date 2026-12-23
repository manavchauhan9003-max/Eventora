from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.oauth_account import OAuthAccount, OAuthFlow


def get_account_by_provider_subject(
    db: Session, provider: str, provider_subject: str
) -> OAuthAccount | None:
    return db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.provider == provider,
            OAuthAccount.provider_subject == provider_subject,
        )
    )


def get_account_by_user_provider(
    db: Session, user_id: int, provider: str
) -> OAuthAccount | None:
    return db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.user_id == user_id,
            OAuthAccount.provider == provider,
        )
    )


def add_account(db: Session, account: OAuthAccount) -> OAuthAccount:
    db.add(account)
    db.flush()
    return account


def add_flow(db: Session, flow: OAuthFlow) -> OAuthFlow:
    db.add(flow)
    db.flush()
    return flow


def get_flow_by_hash_for_update(
    db: Session,
    token_hash: str,
    purposes: tuple[str, ...] | None = None,
) -> OAuthFlow | None:
    """Fetch and row-lock a flow so concurrent callbacks/exchanges are serialized."""
    stmt = select(OAuthFlow).where(OAuthFlow.token_hash == token_hash)
    if purposes is not None:
        stmt = stmt.where(OAuthFlow.purpose.in_(purposes))
    return db.scalar(stmt.with_for_update())


def delete_expired_flows_before(db: Session, cutoff: datetime) -> int:
    """Remove expired OAuth state/exchange rows. The caller commits."""
    return db.execute(delete(OAuthFlow).where(OAuthFlow.expires_at < cutoff)).rowcount
