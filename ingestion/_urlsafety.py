"""Internal helpers for URL validation and SSRF protection.

Shared by discovery.py (validating manually-supplied URLs) and fetcher.py
(defense-in-depth check right before any network call is made). Blocking is
unconditional -- there is intentionally no override flag anywhere in this
module, per the product's privacy requirements.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

ALLOWED_SCHEMES = {"http", "https"}

# Hostnames that are always blocked regardless of what they resolve to.
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain"}

# Cloud metadata endpoints, explicitly called out even though they also fall
# under the 169.254.0.0/16 (link-local) range below -- kept explicit so the
# intent is obvious to a future reader.
_METADATA_IPS = {"169.254.169.254"}

_BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),  # loopback
    ipaddress.ip_network("10.0.0.0/8"),  # private
    ipaddress.ip_network("172.16.0.0/12"),  # private
    ipaddress.ip_network("192.168.0.0/16"),  # private
    ipaddress.ip_network("169.254.0.0/16"),  # link-local / cloud metadata
    ipaddress.ip_network("::1/128"),  # IPv6 loopback
    ipaddress.ip_network("fc00::/7"),  # IPv6 unique local
    ipaddress.ip_network("fe80::/10"),  # IPv6 link-local
]


def _is_blocked_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip_str in _METADATA_IPS:
        return True
    return any(ip in network for network in _BLOCKED_NETWORKS)


def validate_url(url: str) -> tuple[bool, str | None]:
    """Validate a URL for well-formedness, scheme, and SSRF risk.

    Returns (is_valid, reason). reason is None when is_valid is True.

    Note: this performs a DNS resolution to catch hostnames that resolve to
    internal IPs (a common SSRF bypass). If resolution fails, the URL is
    rejected rather than assumed safe.
    """
    if not url or not isinstance(url, str):
        return False, "empty or non-string URL"

    try:
        parsed = urlparse(url)
    except ValueError as exc:
        return False, f"malformed URL: {exc}"

    if parsed.scheme not in ALLOWED_SCHEMES:
        return False, f"disallowed scheme '{parsed.scheme}' (only http/https allowed)"

    if not parsed.netloc or not parsed.hostname:
        return False, "malformed URL: missing host"

    hostname = parsed.hostname.lower()

    if hostname in _BLOCKED_HOSTNAMES:
        return False, f"blocked internal hostname: {hostname}"

    # If the hostname is already a literal IP, check it directly.
    if _is_blocked_ip(hostname):
        return False, f"blocked internal/private IP address: {hostname}"

    # Otherwise resolve DNS and check every returned address, since a
    # hostname like "attacker.example.com" could resolve to 127.0.0.1.
    try:
        addrinfo = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        return False, f"DNS resolution failed: {exc}"

    resolved_ips = {info[4][0] for info in addrinfo}
    for ip_str in resolved_ips:
        if _is_blocked_ip(ip_str):
            return False, f"hostname resolves to blocked internal/private IP ({ip_str})"

    return True, None
