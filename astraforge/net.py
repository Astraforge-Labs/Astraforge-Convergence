# SPDX-License-Identifier: AGPL-3.0-only
"""The only place that makes outbound web requests.

Rules: HTTPS unless the address is on your own network, no cloud metadata addresses, no surprise
redirects, a time limit and a size limit on every request.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from . import __version__
from .errors import AppError, ServiceError, UsageLimit

MAX_BYTES = 20 * 1024 * 1024


def _resolve(host: str, port: int, allow_private: bool) -> tuple[str, bool]:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError:
        raise ServiceError(f"Could not find {host}. Check the address and your connection.") from None
    private = False
    for text in addresses:
        ip = ipaddress.ip_address(text.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if (
            ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved and not ip.is_loopback
        ):  # Python calls ::1 reserved
            raise AppError("That address is not allowed.")
        if not ip.is_global:
            private = True
    if private and not allow_private:
        raise AppError(f"{host} is on a private network. This service must use a public address.")
    return sorted(addresses, key=lambda a: ":" in a)[0], private


class _Pinned(http.client.HTTPSConnection):
    """Connects to the address that was checked, while still verifying the certificate for the name."""

    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def _connection(url, allow_private: bool, timeout: float) -> http.client.HTTPConnection:
    host, port = url.hostname, url.port or (443 if url.scheme == "https" else 80)
    proxies = urllib.request.getproxies()
    proxy = proxies.get(url.scheme)
    if proxy and not urllib.request.proxy_bypass(host) and host not in ("localhost", "127.0.0.1", "::1"):
        try:  # a proxy could reach an inner address for us, so a plain number is checked here too
            ipaddress.ip_address(host)
            _resolve(host, port, allow_private)
        except ValueError:
            pass  # a name, which only the proxy can look up
        target = urlsplit(proxy if "://" in proxy else "http://" + proxy)
        if url.scheme != "https":
            raise AppError("Plain HTTP through a proxy is not supported. Use HTTPS.")
        link = http.client.HTTPSConnection(
            target.hostname, target.port or 8080, timeout=timeout, context=ssl.create_default_context()
        )
        headers = {}
        if target.username:
            import base64

            headers["Proxy-Authorization"] = (
                "Basic " + base64.b64encode(f"{target.username}:{target.password or ''}".encode()).decode()
            )
        link.set_tunnel(host, port, headers)
        return link
    address, private = _resolve(host, port, allow_private)
    if url.scheme == "http":
        if not private:
            raise AppError("Use an https:// address. Plain http:// is only allowed on your own network.")
        return http.client.HTTPConnection(address, port, timeout=timeout)
    return _Pinned(host, port, address, timeout)


@contextmanager
def open_url(
    url: str,
    *,
    method: str = "GET",
    headers: dict | None = None,
    body: bytes | None = None,
    timeout: float = 30,
    allow_private: bool = False,
    redirect_hosts: tuple[str, ...] = (),
) -> Iterator[http.client.HTTPResponse]:
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise AppError("That address is not valid.")
    sent = {
        "User-Agent": f"AstraForge/{__version__}",
        "Accept": "application/json",
        "Host": parts.netloc,
        **(headers or {}),
    }
    if any("\r" in str(v) or "\n" in str(v) for v in sent.values()):
        raise AppError("A key or setting contains a line break. Copy it again.")
    link = _connection(parts, allow_private, timeout)
    try:
        try:
            link.request(
                method, (parts.path or "/") + ("?" + parts.query if parts.query else ""), body=body, headers=sent
            )
            response = link.getresponse()
        except ssl.SSLCertVerificationError:
            raise ServiceError(f"The security certificate for {parts.hostname} could not be verified.") from None
        except (OSError, http.client.HTTPException):
            raise ServiceError(f"Could not reach {parts.hostname}. Check the address and your connection.") from None
        if response.status in (301, 302, 303, 307, 308):
            target = response.getheader("Location") or ""
            host = urlsplit(target).hostname
            if method == "GET" and host in redirect_hosts:
                kept = {k: v for k, v in (headers or {}).items() if k.lower() not in ("authorization", "cookie")}
                with open_url(target, headers=kept, timeout=timeout) as final:
                    yield final
                return
            raise ServiceError(
                f"{parts.hostname} redirected the request, which was stopped for safety. Check the address."
            )
        yield response
    finally:
        link.close()


def read_limited(response, limit: int = MAX_BYTES) -> bytes:
    try:
        data = response.read(limit + 1)
    except (OSError, http.client.HTTPException):
        raise ServiceError("The connection was lost before the reply finished.") from None
    if len(data) > limit:
        raise ServiceError("The reply was too large.")
    return data


def explain(status: int, host: str) -> str:
    return {
        400: f"{host} did not accept the request. Check the settings.",
        401: f"{host} did not accept the key or sign-in.",
        403: f"{host} refused this. The key may be missing a permission.",
        404: f"{host} could not find that. Check the name and the key's access.",
        409: f"{host} reported a conflict. Reload and try again.",
        422: f"{host} did not accept the values that were sent.",
        429: f"{host} is limiting requests. Wait a moment and try again.",
    }.get(status, f"{host} returned an error ({status}). Try again later.")


def retry_at(value, now: float | None = None) -> float | None:
    """Retry-After is seconds or an HTTP date; do not invent a time."""
    now = time.time() if now is None else now
    if not value:
        return None
    try:
        raw = str(value).strip()
        if raw.isascii() and raw.isdigit():
            result = now + int(raw)
        else:
            date = parsedate_to_datetime(raw)
            if date.tzinfo is None:
                return None
            result = date.timestamp()
        return result if now <= result <= now + 366 * 86400 else None
    except (AttributeError, ValueError, TypeError, OverflowError, OSError):
        return None


def request_json(url: str, *, data=None, form: str | None = None, **options):
    headers = dict(options.pop("headers", None) or {})
    body = None
    if form is not None:
        body, headers["Content-Type"] = form.encode(), "application/x-www-form-urlencoded"
    elif data is not None:
        body = json.dumps(data).encode()
        headers.setdefault("Content-Type", "application/json")
    if body is not None:
        options.setdefault("method", "POST")
    with open_url(url, headers=headers, body=body, **options) as response:
        raw = read_limited(response)
        if not 200 <= response.status < 300:
            if response.status == 429:
                raise UsageLimit(explain(429, urlsplit(url).hostname), retry_at(response.getheader("Retry-After")))
            raise ServiceError(explain(response.status, urlsplit(url).hostname), response.status)
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise ServiceError(
            f"{urlsplit(url).hostname} sent a reply that is not valid data. Check the address."
        ) from None
