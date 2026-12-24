import hashlib
import ipaddress

from fastapi import Depends, Request

from app.core import rate_limit
from app.core.config import get_settings
from app.dependencies.auth import CurrentUser


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate or "%" in candidate:
        return None
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    # Normalize IPv4-mapped IPv6 (e.g. ::ffff:203.0.113.9) so dual-stack proxies match
    # IPv4 trusted networks and cannot split one client across two rate-limit buckets.
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _is_trusted(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    return any(addr in network for network in networks)


def client_ip(request: Request) -> str:
    """Return the client IP address, trusting X-Forwarded-For ONLY from explicit proxies.

    Configure proxy trust in ONE layer only (do NOT enable mismatched lists in both
    Uvicorn's ProxyHeadersMiddleware and TRUSTED_PROXY_IPS, because Uvicorn overwrites
    `scope["client"]` without preserving the original socket peer IP):
      - App-level (recommended): run Uvicorn with `--no-proxy-headers` and set
        `TRUSTED_PROXY_IPS` to the exact proxy IP(s)/CIDR(s).
      - Proxy-header middleware (if `X-Forwarded-Proto` rewriting is also needed): run
        Uvicorn with `--forwarded-allow-ips="<exact proxy IP(s)/CIDR(s)>"` and leave
        `TRUSTED_PROXY_IPS` empty.
    """
    peer_raw = request.client.host if request.client else None
    if not peer_raw:
        return "unknown"

    peer_ip = _parse_ip(peer_raw)
    trusted = get_settings().trusted_proxy_networks
    if not trusted:
        return str(peer_ip) if peer_ip is not None else peer_raw

    if peer_ip is None or not _is_trusted(peer_ip, trusted):
        return str(peer_ip) if peer_ip is not None else peer_raw

    xff_values = request.headers.getlist("x-forwarded-for")
    if not xff_values:
        return str(peer_ip)

    # Combine multiple X-Forwarded-For headers in order and walk right-to-left (closest hop
    # first), stopping at the first untrusted IP so leading spoofed values are ignored.
    hops = [hop for value in xff_values for hop in value.split(",")]
    for raw_hop in reversed(hops):
        hop_ip = _parse_ip(raw_hop)
        if hop_ip is None:
            return str(peer_ip)
        if not _is_trusted(hop_ip, trusted):
            return str(hop_ip)

    return str(peer_ip)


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