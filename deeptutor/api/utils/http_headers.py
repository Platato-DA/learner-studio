# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Shared HTTP header builders.

Small, boring, and easy to get wrong in ways that only show up for non-English
users — so they live in one place rather than once per router.
"""

from __future__ import annotations

from urllib.parse import quote


def content_disposition(filename: str, *, disposition: str = "inline") -> str:
    """Build a Content-Disposition header that survives non-ASCII filenames.

    HTTP/1.1 headers are latin-1, so dropping a Chinese / accented filename
    straight into ``filename="..."`` blows up with UnicodeEncodeError. RFC
    6266 / RFC 5987 cover this: emit ``filename*=UTF-8''<percent-encoded>``
    plus an ASCII fallback on ``filename=`` for legacy clients.
    """
    ascii_fallback = filename.encode("ascii", errors="replace").decode("ascii")
    # Quotes / backslashes break the simple-quoted-string form; collapse them.
    ascii_fallback = ascii_fallback.replace('"', "_").replace("\\", "_")
    ascii_fallback = "".join(ch if 32 <= ord(ch) < 127 else "_" for ch in ascii_fallback)
    encoded = quote(filename, safe="", errors="replace")
    return f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


FILE_SANDBOX_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "sandbox; default-src 'none'; img-src 'self' data: blob:; "
        "style-src 'unsafe-inline'; media-src 'self' blob:"
    ),
}


def file_headers(
    filename: str, media_type: str | None = None, *, download: bool = False
) -> dict[str, str]:
    """Sandbox untrusted bytes and download formats browsers can execute."""
    mime = (media_type or "").partition(";")[0].strip().lower()
    active_mime = mime in {
        "text/html",
        "text/xml",
        "application/xml",
        "text/css",
        "application/javascript",
        "text/javascript",
        "application/ecmascript",
        "text/ecmascript",
        "application/x-javascript",
        "application/x-ecmascript",
        "text/x-javascript",
        "text/x-ecmascript",
        "text/jscript",
        "text/livescript",
        # The HTML script MIME set retains the six numbered Netscape spellings.
        "text/javascript1.0",
        "text/javascript1.1",
        "text/javascript1.2",
        "text/javascript1.3",
        "text/javascript1.4",
        "text/javascript1.5",
    } or mime.endswith("+xml")
    active_suffix = (
        filename.rstrip(" .")
        .lower()
        .endswith((".html", ".htm", ".svg", ".xhtml", ".xml", ".js", ".mjs", ".css"))
    )
    active = active_mime or active_suffix
    headers = {
        **FILE_SANDBOX_HEADERS,
        "Content-Disposition": content_disposition(
            filename, disposition="attachment" if download or active else "inline"
        ),
    }
    if active:
        # A script or stylesheet subresource runs under its embedding document.
        # The non-executable MIME and nosniff also cover that use of this URL.
        headers["Content-Type"] = "application/octet-stream"
    return headers


__all__ = ["FILE_SANDBOX_HEADERS", "content_disposition", "file_headers"]
