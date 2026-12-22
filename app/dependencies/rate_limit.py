import hashlib

from fastapi import Depends, Request

from app.core import rate_limit
from app.dependencies.auth import CurrentUser


def client_ip(request: Request) -> str:
    """The address of the connection. X-Forwarded-For is NOT read here: anyone can send it.
    Behind a reverse proxy, let Uvicorn apply it: --forwarded-allow-ips="<proxy address>"."""
    return request.client.host if request.client else "unknown"


def limit_by_ip(bucket: str):
    def check(request: Request) -> None:
        rate_limit.enforce(bucket, client_ip(request))

    return Depends(check)


def limit_by_user(bucket: str):
    def check(user: CurrentUser) -> None:
        rate_limit.enforce(bucket, str(user.id))

    return Depends(check)


def limit_login(request: Request, email: str) -> None:
    """Per address AND per address+email, so one attacker cannot lock a victim out everywhere."""
    ip = client_ip(request)
    rate_limit.enforce("login_ip", ip)
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]  # no emails in Redis
    rate_limit.enforce("login", f"{ip}:{digest}")