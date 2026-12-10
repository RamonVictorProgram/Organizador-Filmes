from collections import deque
import json
import math
import threading
import time
from typing import Callable

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "frame-ancestors 'none'"
)


class _PayloadTooLarge(Exception):
    pass


async def _send_json_error(
    send: Send,
    status_code: int,
    message: str,
    extra_headers: dict[str, str] | None = None,
) -> None:
    payload = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(payload)).encode("ascii")),
    ]
    if extra_headers:
        for key, value in extra_headers.items():
            headers.append((key.lower().encode("ascii"), value.encode("ascii")))

    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": payload,
            "more_body": False,
        }
    )


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = _CSP_POLICY
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Permissions-Policy"] = (
                    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
                )
                headers["Cross-Origin-Opener-Policy"] = "same-origin"
                headers["Cross-Origin-Resource-Policy"] = "same-origin"

                if path.startswith("/api/"):
                    headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
                    headers["Pragma"] = "no-cache"
                else:
                    headers["Cache-Control"] = "no-cache, must-revalidate"

            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class RequestSizeLimitMiddleware:
    _BODY_METHODS = {"POST", "PUT", "PATCH"}

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        raw_content_length = headers.get("content-length")
        if raw_content_length is not None:
            try:
                declared_length = int(raw_content_length)
            except ValueError:
                await _send_json_error(
                    send, 400, "Cabeçalho Content-Length inválido."
                )
                return

            if declared_length < 0:
                await _send_json_error(
                    send, 400, "Cabeçalho Content-Length inválido."
                )
                return

            if declared_length > self.max_body_bytes:
                await _send_json_error(
                    send,
                    413,
                    "Corpo da requisição excede o limite máximo permitido de 10 KB.",
                )
                return

        method: str = scope.get("method", "GET").upper()
        has_body_framing = (
            method in self._BODY_METHODS
            or raw_content_length is not None
            or headers.get("transfer-encoding") is not None
        )

        if has_body_framing:
            chunks: list[bytes] = []
            received_bytes = 0
            disconnected = False

            while True:
                message = await receive()
                msg_type = message.get("type")
                if msg_type == "http.disconnect":
                    disconnected = True
                    break
                if msg_type == "http.request":
                    chunk = message.get("body", b"")
                    received_bytes += len(chunk)
                    if received_bytes > self.max_body_bytes:
                        await _send_json_error(
                            send,
                            413,
                            "Corpo da requisição excede o limite máximo permitido de 10 KB.",
                        )
                        return
                    if chunk:
                        chunks.append(chunk)
                    if not message.get("more_body", False):
                        break

            full_body = b"".join(chunks)
            body_delivered = False

            async def replay_receive() -> Message:
                nonlocal body_delivered
                if not body_delivered:
                    body_delivered = True
                    if disconnected:
                        return {"type": "http.disconnect"}
                    return {
                        "type": "http.request",
                        "body": full_body,
                        "more_body": False,
                    }
                return await receive()

            await self.app(scope, replay_receive, send)
            return

        received_bytes = 0
        too_large = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes, too_large
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                received_bytes += len(chunk)
                if received_bytes > self.max_body_bytes:
                    too_large = True
                    raise _PayloadTooLarge()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if too_large:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _PayloadTooLarge:
            if not response_started:
                await _send_json_error(
                    send,
                    413,
                    "Corpo da requisição excede o limite máximo permitido de 10 KB.",
                )
            return

        if too_large and not response_started:
            await _send_json_error(
                send,
                413,
                "Corpo da requisição excede o limite máximo permitido de 10 KB.",
            )


class APISecurityMiddleware:
    _MUTATING_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
    _JSON_BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        if not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        method: str = scope.get("method", "GET").upper()
        headers = Headers(scope=scope)

        if method in self._MUTATING_METHODS:
            sec_fetch_site = headers.get("sec-fetch-site")
            if sec_fetch_site is not None and sec_fetch_site.strip().lower() not in {
                "same-origin",
                "none",
            }:
                await _send_json_error(
                    send, 403, "Origem da requisição não autorizada."
                )
                return

            origin = headers.get("origin")
            if origin is not None:
                host = headers.get("host")
                if not host:
                    await _send_json_error(
                        send, 403, "Origem da requisição não autorizada."
                    )
                    return

                allowed_origins = {
                    f"http://{host.strip().lower()}",
                    f"https://{host.strip().lower()}",
                }
                if origin.strip().lower() not in allowed_origins:
                    await _send_json_error(
                        send, 403, "Origem da requisição não autorizada."
                    )
                    return

        if method in self._JSON_BODY_METHODS:
            raw_content_type = headers.get("content-type", "")
            media_type = raw_content_type.split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                await _send_json_error(
                    send,
                    400,
                    "Content-Type inválido. Utilize application/json.",
                )
                return

        await self.app(scope, receive, send)


class InMemoryRateLimiter:
    def __init__(
        self,
        max_requests: int,
        window_seconds: int,
        max_tracked_ips: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_tracked_ips = max_tracked_ips
        self._clock = clock
        self._lock = threading.Lock()
        self._requests: dict[str, deque[float]] = {}

    def _evict_stale(self, cutoff: float) -> None:
        stale_ips = [
            ip
            for ip, timestamps in self._requests.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for ip in stale_ips:
            del self._requests[ip]

        while len(self._requests) >= self.max_tracked_ips:
            oldest_ip = next(iter(self._requests))
            del self._requests[oldest_ip]

    def check(self, client_ip: str) -> tuple[bool, int, int]:
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            if client_ip not in self._requests and len(self._requests) >= self.max_tracked_ips:
                self._evict_stale(cutoff)

            timestamps = self._requests.setdefault(client_ip, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (now - timestamps[0])))
                return False, 0, retry_after

            timestamps.append(now)
            remaining = max(0, self.max_requests - len(timestamps))
            return True, remaining, 0


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, limiter: InMemoryRateLimiter) -> None:
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        if not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        client: tuple[str, int] | None = scope.get("client")
        client_ip = client[0] if client and client[0] else "unknown"

        allowed, remaining, retry_after = self.limiter.check(client_ip)
        if not allowed:
            await _send_json_error(
                send,
                429,
                "Muitas requisições. Aguarde um momento e tente novamente.",
                extra_headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(self.limiter.max_requests),
                    "X-RateLimit-Remaining": "0",
                },
            )
            return

        async def send_with_rate_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(self.limiter.max_requests)
                headers["X-RateLimit-Remaining"] = str(remaining)
            await send(message)

        await self.app(scope, receive, send_with_rate_headers)
