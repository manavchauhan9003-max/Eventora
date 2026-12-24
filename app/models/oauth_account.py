from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.user import User


class OAuthAccount(Base):
    """Normalized link between an Eventora user and an external OIDC provider identity.

    Provider access tokens, refresh tokens, and ID tokens are deliberately never stored.
    """

    __tablename__ = "oauth_accounts"
    __table_args__ = (
        CheckConstraint("provider IN ('google')", name="provider_valid"),
        CheckConstraint("provider_email = lower(provider_email)", name="provider_email_lowercase"),
        UniqueConstraint("provider", "provider_subject", name="uq_oauth_accounts_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_oauth_accounts_user_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    provider_subject: Mapped[str] = mapped_column(String(255))
    # Stored for audit/reference only; never used for silent email-based linking.
    provider_email: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship()

    def __repr__(self) -> str:
        return f"<OAuthAccount id={self.id} user_id={self.user_id} provider={self.provider!r}>"


class OAuthFlow(Base):
    """Short-lived server-side state for OIDC authorization and one-time token handoff.

    Raw `state`, `exchange_code`, and browser-binding values are never stored:
    only their SHA-256 hex digests.
    """

    __tablename__ = "oauth_flows"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('login', 'register', 'link', 'exchange')",
            name="purpose_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    purpose: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    browser_binding_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nonce: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_verifier: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        # Deliberately excludes token_hash, browser_binding_hash, nonce, and code_verifier.
        return f"<OAuthFlow id={self.id} purpose={self.purpose!r}>"
