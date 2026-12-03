"""Validate and pin tenant-configured outbound HTTP destinations."""

import asyncio
import ipaddress
import socket

import httpx

from app.core.config import Environment, settings

_DNS_TIMEOUT = 3.0
# These IPv6 prefixes can route through translators/tunnels to an IPv4 network.
_IPV6_TRANSITION_NETWORKS = tuple(
    ipaddress.IPv6Network(prefix)
    for prefix in ("64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16")
)


class InvalidWebhookDestination(ValueError):
    pass


def _allow_private() -> bool:
    return (
        settings.ENVIRONMENT == Environment.DEV
        and settings.OUTBOUND_WEBHOOKS_ALLOW_PRIVATE
    )


def _parse_url(raw_url: str) -> httpx.URL:
    try:
        url = httpx.URL(raw_url)
    except (httpx.InvalidURL, ValueError):
        raise InvalidWebhookDestination("Enter a valid webhook URL") from None
    allowed_schemes = {"https", "http"} if _allow_private() else {"https"}
    if (
        url.scheme not in allowed_schemes
        or not url.host
        or url.userinfo
        or url.fragment
        or "%" in url.host  # IPv6 scope IDs / encoded hostnames
        or (url.port is not None and not 1 <= url.port <= 65535)
    ):
        raise InvalidWebhookDestination(
            "Enter a valid webhook URL without credentials or a fragment"
        )
    return url


def masked_url(raw_url: str) -> str:
    url = httpx.URL(raw_url)
    return f"{url.scheme}://{url.netloc.decode('ascii')}/…"


def _normalize_address(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # is_global excludes shared/carrier-grade NAT too; multicast can be global.
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not (
            isinstance(address, ipaddress.IPv6Address)
            and (
                address.is_site_local
                or any(address in network for network in _IPV6_TRANSITION_NETWORKS)
            )
        )
    )


async def resolve_destination(raw_url: str) -> tuple[httpx.URL, str]:
    url = _parse_url(raw_url)
    host = url.raw_host.decode("ascii")
    try:
        # A numeric address needs no resolver, and IPv4-mapped literals must
        # be evaluated as their underlying IPv4 destination.
        addresses = [_normalize_address(host)]
    except ValueError:
        try:
            endpoints = await asyncio.wait_for(
                asyncio.get_running_loop().getaddrinfo(
                    host,
                    url.port or (443 if url.scheme == "https" else 80),
                    family=socket.AF_UNSPEC,
                    type=socket.SOCK_STREAM,
                    proto=socket.IPPROTO_TCP,
                ),
                timeout=_DNS_TIMEOUT,
            )
            addresses = [_normalize_address(endpoint[4][0]) for endpoint in endpoints]
        except (OSError, TimeoutError, ValueError):
            raise InvalidWebhookDestination(
                "Could not resolve the webhook host"
            ) from None
    if not addresses:
        raise InvalidWebhookDestination("Could not resolve the webhook host")
    if not _allow_private() and any(not _is_public(address) for address in addresses):
        raise InvalidWebhookDestination(
            "The webhook host must resolve only to public addresses"
        )
    # Choose one vetted address per send; retries stay pinned to that address.
    return url, str(addresses[0])
