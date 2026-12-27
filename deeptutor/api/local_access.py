"""Enforce the browser and socket boundary for single-user local mode."""

from ipaddress import ip_address
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")
_LOCAL_AUTHORITY = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?")
_FRONTEND_HOST = "x-deeptutor-frontend-host"
_BROWSER_CALLBACK_PATHS = {
    "/api/auth/openai-codex/callback",
    "/api/space/mcp/oauth/callback",
    "/api/video-learning/invidious/account/callback",
}


def _is_local_authority(authority: str) -> bool:
    match = _LOCAL_AUTHORITY.fullmatch(authority.lower())
    return match is not None and (match[1] is None or 1 <= int(match[1]) <= 65535)


def _is_local_origin(origin: str) -> bool:
    scheme, _, authority = origin.partition("://")
    return scheme in ("http", "https") and _is_local_authority(authority)


def local_browser_origins(ports: tuple[int, ...], extra_origins: list[str]) -> list[str]:
    origins = (f"http://{host}:{port}" for port in ports for host in _LOOPBACK_HOSTS)
    return list(dict.fromkeys([*origins, *filter(_is_local_origin, extra_origins)]))


def _is_loopback_peer(client: tuple[str, int] | None) -> bool:
    if client is None:
        return False
    try:
        return ip_address(client[0]).is_loopback
    except ValueError:
        return False


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp, *, origins: list[str]) -> None:
        self.app = app
        self.origins = frozenset(origin.lower() for origin in origins)

    def _allows(self, scope: Scope) -> bool:
        if not _is_loopback_peer(scope.get("client")):
            return False

        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1 or not _is_local_authority(hosts[0]):
            return False

        # On the loopback connection from Next, this is the Host that
        # reached the frontend before the proxy rewrote it to the API's Host.
        frontend_hosts = headers.getlist(_FRONTEND_HOST)
        if len(frontend_hosts) > 1 or any(not _is_local_authority(host) for host in frontend_hosts):
            return False

        origins = headers.getlist("origin")
        if not origins:
            if headers.get("sec-fetch-site") != "cross-site":
                return True
            # Providers redirect the browser back here without Origin. All
            # three callbacks verify short-lived state before any write.
            return (
                scope["type"] == "http"
                and scope["method"] == "GET"
                and scope["path"] in _BROWSER_CALLBACK_PATHS
                and headers.get("sec-fetch-mode") == "navigate"
            )
        if len(origins) != 1 or not _is_local_origin(origins[0]):
            return False

        origin = origins[0].lower()
        if origin in self.origins:
            return True

        # This also covers an explicit `serve --port` or a locally mapped
        # frontend port that differs from the port in settings.
        _, _, authority = origin.partition("://")
        return any(authority == host.lower() for host in (*hosts, *frontend_hosts))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self._allows(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse(
            {"detail": "Local access only."}, status_code=403, headers={"Cache-Control": "no-store"}
        )
        await response(scope, receive, send)
