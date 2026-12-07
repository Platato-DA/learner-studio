# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""HTTP endpoint for chat attachment downloads / previews.

The chat turn runtime persists every uploaded attachment to the
:class:`~deeptutor.services.storage.AttachmentStore` and records the public
URL on the message. The frontend preview drawer loads files via this
router, which only serves paths the store hands back — every component is
sanitised to defend against directory traversal.

URL shape::

    GET /files/attachments/{session_id}/{attachment_id}/{filename}

Authenticated accounts use their own attachment roots unless a shared
default directory is configured. Shared-directory reads additionally require
a conversation in the caller's current account store.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from deeptutor.api.routers import auth
from deeptutor.api.utils.http_headers import content_disposition, file_headers
from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.multi_user.models import LOCAL_ADMIN_ID
from deeptutor.services.storage import (
    LocalDiskAttachmentStore,
    get_attachment_store,
)
from deeptutor.services.storage.attachment_store import shared_default_attachment_root

router = APIRouter()


_content_disposition = content_disposition


async def resolve_authorized_attachment(session_id: str, attachment_id: str, filename: str) -> Path:
    """Resolve a direct download or Office preview under the same access rule."""
    if (
        auth.AUTH_ENABLED
        and not auth.POCKETBASE_ENABLED
        and shared_default_attachment_root() is not None
    ):
        from deeptutor.services.session import get_session_store

        actor = get_current_user_or_none()
        if (
            actor is None
            or actor.id == LOCAL_ADMIN_ID
            or not await get_session_store().get_session(session_id)
        ):
            raise HTTPException(status_code=404, detail="Attachment not found")
    store = get_attachment_store()
    if not isinstance(store, LocalDiskAttachmentStore):
        raise HTTPException(status_code=501, detail="Attachment backend not servable")
    target = store.resolve_path(
        session_id=session_id, attachment_id=attachment_id, filename=filename
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return target


@router.get("/{session_id}/{attachment_id}/{filename:path}")
async def get_attachment(
    session_id: str,
    attachment_id: str,
    filename: str,
):
    """Serve a previously uploaded chat attachment.

    Responds with ``Content-Disposition: inline`` so browsers preview PDFs
    and images directly in an ``<iframe>`` / ``<img>``. For unknown types
    the browser still falls back to download, which is fine for the
    drawer's "Download" button path.
    """
    target = await resolve_authorized_attachment(session_id, attachment_id, filename)

    media_type, _ = mimetypes.guess_type(target.name)
    if not media_type:
        media_type = "application/octet-stream"

    # ``inline`` lets the browser preview the file when possible while still
    # honouring the suggested filename for the drawer's download action.
    headers = {
        **file_headers(target.name, media_type),
        # User-uploaded data; do not let intermediaries cache it.
        "Cache-Control": "private, max-age=0, must-revalidate",
    }
    return FileResponse(path=str(target), media_type=media_type, headers=headers)
