"""
Checks and limits for outbound HTTP calls to target endpoints.

Every connector sends its requests through ``send_target_request``. That
function:

- accepts only http and https URLs,
- resolves the host and refuses loopback, private, link-local, and other
  non-public addresses (unless ``ALLOW_PRIVATE_TARGETS`` is on),
- connects only to the addresses that it checked, in DNS order, so a second
  DNS answer cannot change the destination,
- when an HTTP_PROXY, HTTPS_PROXY or ALL_PROXY setting applies to the URL,
  sends the request by host name through that proxy (the proxy does its own
  DNS lookup, so the request cannot be pinned to an address),
- does not follow redirects,
- clamps the timeout and applies it as a total deadline,
- stops reading when the response body is larger than ``MAX_RESPONSE_BYTES``.
"""

import asyncio
import contextlib
import ipaddress
import socket
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import httpx

from src.common.config import get_settings

ALLOWED_SCHEMES = ("http", "https")
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 120.0
MAX_RESPONSE_BYTES = 5 * 1024 * 1024

_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOCAL_HOSTNAMES = ("localhost", "localhost.localdomain")
_DROPPED_RESPONSE_HEADERS = ("content-encoding", "content-length", "transfer-encoding")
_PRIVATE_TARGETS_HINT = "Local and private addresses are allowed only when ALLOW_PRIVATE_TARGETS=true."


class TargetUrlError(ValueError):
    """Raised when a target endpoint URL is not allowed."""


class TargetResponseTooLargeError(Exception):
    """Raised when a target response body is larger than the size limit."""


@dataclass(frozen=True)
class ResolvedTarget:
    """A checked target URL and the addresses that the request may use, in order."""

    url: httpx.URL
    addresses: Tuple[str, ...]


def _private_targets_allowed() -> bool:
    return bool(get_settings().allow_private_targets)


def parse_target_url(url: Optional[str]) -> httpx.URL:
    """Parse a target URL and check its scheme and host.

    Args:
        url: The endpoint URL.

    Returns:
        The parsed URL.

    Raises:
        TargetUrlError: If the URL is empty, malformed, uses a scheme other
            than http or https, or has no host.
    """
    text = (url or "").strip()
    if not text:
        raise TargetUrlError("Enter an endpoint URL.")
    try:
        parsed = httpx.URL(text)
    except (httpx.InvalidURL, TypeError, ValueError) as exc:
        raise TargetUrlError(f"The endpoint URL is not valid: {exc}") from exc
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise TargetUrlError("The endpoint URL must start with http:// or https://.")
    if not parsed.host:
        raise TargetUrlError("The endpoint URL must include a host name.")
    return parsed


def is_public_address(address: str) -> bool:
    """Return True when the IP address is a public unicast address.

    Loopback, private (RFC 1918 and IPv6 unique local), link-local, cloud
    metadata, shared, multicast, unspecified, and reserved addresses return
    False. IPv4-mapped IPv6 addresses are checked as their IPv4 address.
    """
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _ip_literal(host: str) -> Optional[str]:
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def _blocked_error(host: str) -> TargetUrlError:
    return TargetUrlError(
        f"The endpoint host '{host}' is a local, private, or reserved address. {_PRIVATE_TARGETS_HINT}"
    )


def check_target_url(url: Optional[str]) -> httpx.URL:
    """Check a target URL without a DNS lookup.

    Use this when a target is saved. It checks the scheme, the host, IP
    literals, and local host names. ``send_target_request`` checks the
    resolved addresses again before each call.

    Raises:
        TargetUrlError: If the URL is not allowed.
    """
    parsed = parse_target_url(url)
    if _private_targets_allowed():
        return parsed
    host = parsed.host.lower().rstrip(".")
    literal = _ip_literal(host)
    if literal is not None and not is_public_address(literal):
        raise _blocked_error(parsed.host)
    if host in _LOCAL_HOSTNAMES or host.endswith(".localhost"):
        raise _blocked_error(parsed.host)
    return parsed


async def _resolve_host(host: str, port: int) -> List[str]:
    """Return every IP address that the host name resolves to."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: List[str] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        address = str(sockaddr[0])
        if address not in addresses:
            addresses.append(address)
    return addresses


def _effective_port(parsed: httpx.URL) -> int:
    return parsed.port or _DEFAULT_PORTS[parsed.scheme]


async def resolve_target_url(url: Optional[str]) -> ResolvedTarget:
    """Check a target URL, resolve its host, and check every address.

    Returns:
        The parsed URL and every resolved address, in DNS order.

    Raises:
        TargetUrlError: If the URL or any resolved address is not allowed.
        httpx.ConnectError: If the host name does not resolve.
    """
    parsed = check_target_url(url)
    host = parsed.host
    literal = _ip_literal(host)
    if literal is not None:
        return ResolvedTarget(url=parsed, addresses=(literal,))

    try:
        addresses = await _resolve_host(host, _effective_port(parsed))
    except (OSError, UnicodeError) as exc:
        raise httpx.ConnectError(f"Could not resolve host '{host}': {exc}") from exc
    if not addresses:
        raise httpx.ConnectError(f"Could not resolve host '{host}'.")

    if not _private_targets_allowed() and not all(is_public_address(address) for address in addresses):
        raise _blocked_error(host)
    return ResolvedTarget(url=parsed, addresses=tuple(addresses))


def target_origin(url: Optional[str]) -> Optional[Tuple[str, str, int]]:
    """Return (scheme, host, port) for a URL, or None if it does not parse."""
    try:
        parsed = parse_target_url(url)
    except TargetUrlError:
        return None
    return parsed.scheme, parsed.host.lower().rstrip("."), _effective_port(parsed)


def same_origin(first: Optional[str], second: Optional[str]) -> bool:
    """Return True when both URLs have the same scheme, host, and port."""
    first_origin = target_origin(first)
    return first_origin is not None and first_origin == target_origin(second)


def clamp_timeout(value: Any, default: float) -> float:
    """Clamp a user-set timeout to the allowed range.

    A missing or invalid value gives the default.
    """
    try:
        seconds = float(value) if value is not None else float(default)
    except (TypeError, ValueError):
        seconds = float(default)
    if seconds != seconds:  # NaN
        seconds = float(default)
    return max(MIN_TIMEOUT_SECONDS, min(MAX_TIMEOUT_SECONDS, seconds))


def _host_header(parsed: httpx.URL) -> str:
    host = parsed.host
    if ":" in host:
        host = f"[{host}]"
    if parsed.port is not None:
        return f"{host}:{parsed.port}"
    return host


def _env_proxy(parsed: httpx.URL) -> Optional[str]:
    """Return the proxy URL from the environment for this URL, if one applies."""
    proxies = urllib.request.getproxies_environment()
    proxy = proxies.get(parsed.scheme) or proxies.get("all")
    if not proxy or urllib.request.proxy_bypass_environment(parsed.host, proxies):
        return None
    return proxy


async def _send_once(
    method: str,
    parsed: httpx.URL,
    *,
    address: Optional[str],
    proxy: Optional[str],
    headers: Optional[Dict[str, str]],
    json: Any,
    data: Any,
    timeout: float,
) -> httpx.Response:
    request_headers = {
        key: value for key, value in (headers or {}).items() if key.lower() != "host"
    }
    extensions: Dict[str, Any] = {}
    if address is None:
        request_url = parsed
    else:
        request_url = parsed.copy_with(host=address)
        request_headers["Host"] = _host_header(parsed)
        if parsed.scheme == "https" and _ip_literal(parsed.host) is None:
            extensions["sni_hostname"] = parsed.host

    request_kwargs: Dict[str, Any] = {"headers": request_headers, "extensions": extensions}
    if json is not None:
        request_kwargs["json"] = json
    if data is not None:
        request_kwargs["data"] = data

    # An explicit transport makes httpx ignore proxy variables, so only the
    # proxy chosen here is used. CA bundle variables still apply.
    transport = httpx.AsyncHTTPTransport(proxy=proxy)
    async with httpx.AsyncClient(
        transport=transport, timeout=timeout, follow_redirects=False
    ) as client:
        async with client.stream(method, request_url, **request_kwargs) as response:
            chunks: List[bytes] = []
            size = 0
            async with contextlib.aclosing(response.aiter_bytes()) as body:
                async for chunk in body:
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise TargetResponseTooLargeError(
                            f"The target response is larger than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB."
                        )
                    chunks.append(chunk)
            kept_headers = [
                (key, value)
                for key, value in response.headers.multi_items()
                if key.lower() not in _DROPPED_RESPONSE_HEADERS
            ]
            return httpx.Response(
                response.status_code,
                headers=kept_headers,
                content=b"".join(chunks),
                request=httpx.Request(method, str(parsed)),
            )


async def send_target_request(
    method: str,
    url: str,
    *,
    timeout: float,
    headers: Optional[Dict[str, str]] = None,
    json: Any = None,
    data: Any = None,
) -> httpx.Response:
    """Send one checked request to a target endpoint.

    Args:
        method: HTTP method.
        url: Target endpoint URL.
        timeout: Seconds. Clamped to the allowed range and used both for
            each network step and as the total deadline.
        headers: Request headers.
        json: JSON body.
        data: Form body.

    Returns:
        The response, with the body fully read.

    Raises:
        TargetUrlError: If the URL or its resolved address is not allowed.
        TargetResponseTooLargeError: If the body is larger than the limit.
        httpx.TimeoutException: If the call does not finish in time.
        httpx.HTTPError: For other transport errors.
    """
    seconds = clamp_timeout(timeout, MAX_TIMEOUT_SECONDS)
    try:
        async with asyncio.timeout(seconds):
            resolved = await resolve_target_url(url)
            send = dict(headers=headers, json=json, data=data, timeout=seconds)
            proxy = _env_proxy(resolved.url)
            if proxy is not None:
                return await _send_once(
                    method.upper(), resolved.url, address=None, proxy=proxy, **send
                )
            # A connect error means that no request was sent, so the next
            # address is safe to try.
            for address in resolved.addresses[:-1]:
                try:
                    return await _send_once(
                        method.upper(), resolved.url, address=address, proxy=None, **send
                    )
                except httpx.ConnectError:
                    continue
            return await _send_once(
                method.upper(), resolved.url, address=resolved.addresses[-1], proxy=None, **send
            )
    except TimeoutError as exc:
        raise httpx.TimeoutException(
            f"The target endpoint did not respond within {seconds:g} seconds."
        ) from exc
