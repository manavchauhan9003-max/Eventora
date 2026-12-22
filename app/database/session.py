from collections.abc import Generator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,   # test a connection before lending it out
    pool_size=settings.db_pool_size,        # connections kept open
    max_overflow=settings.db_max_overflow,  # extra ones under load
    pool_timeout=settings.db_pool_timeout,  # seconds to wait for one
    pool_recycle=1800,    # replace connections older than 30 minutes
)

SessionLocal = sessionmaker(
    bind=engine,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Provide one database session per request and always close it."""
    with SessionLocal() as db:
        yield db


# Use as a parameter type in endpoints: def endpoint(db: DbSession)
DbSession = Annotated[Session, Depends(get_db)]