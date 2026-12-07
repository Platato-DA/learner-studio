"""Own-account study export and local package preview/restore."""

from __future__ import annotations

import asyncio
import ipaddress

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.datastructures import UploadFile

from deeptutor.api.routers.auth import require_auth
from deeptutor.multi_user.context import get_current_user
from deeptutor.services.auth import TokenPayload
from deeptutor.services.study_backup.service import (
    MAX_PACKAGE_BYTES,
    StudyBackupError,
    get_study_backup_service,
)


def _loopback(request: Request) -> None:
    try:
        address = ipaddress.ip_address(request.client.host if request.client else "")
        allowed = address.is_loopback or bool(
            getattr(address, "ipv4_mapped", None) and address.ipv4_mapped.is_loopback
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise HTTPException(403, "Study packages are only available on the local computer.")


async def _export_access(
    request: Request, payload: TokenPayload | None = Depends(require_auth)
) -> None:
    if payload is None:
        _loopback(request)
    elif not payload.user_id or payload.user_id != get_current_user().id:
        raise HTTPException(403, "Only your own learning data can be exported.")


async def _local_import(
    request: Request, payload: TokenPayload | None = Depends(require_auth)
) -> None:
    # A hosted reverse proxy can itself connect over loopback. Authentication
    # mode does not expose the untrusted database parser through that proxy.
    if payload is not None:
        raise HTTPException(403, "Restore study packages in a local recovery workspace.")
    _loopback(request)


router = APIRouter()


class RestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: str = Field(min_length=40, max_length=80)
    workspace_name: str | None = Field(default=None, min_length=1, max_length=100)
    confirmed: StrictBool


async def _run(method: str, *args, **kwargs):
    try:
        return await asyncio.to_thread(
            lambda: getattr(get_study_backup_service(), method)(*args, **kwargs)
        )
    except StudyBackupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(
            409, "Study data is busy. Retry after the current save finishes."
        ) from exc


@router.post("/export", dependencies=[Depends(_export_access)])
async def export_study():
    raw = await _run("export")
    return Response(
        raw,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="deeptutor-study-backup.zip"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/preview",
    dependencies=[Depends(_local_import)],
    responses={422: {"description": "Invalid study package"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def preview_study(request: Request):
    # Parse the multipart body only after the local-only dependency passes.
    async with request.form(max_files=1, max_fields=0) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "Choose a study ZIP package.")
        raw = await file.read(MAX_PACKAGE_BYTES + 1)
    if len(raw) > MAX_PACKAGE_BYTES:
        raise HTTPException(413, "Choose a study ZIP package of at most 50 MiB.")
    return await _run("preview", raw)


@router.post("/restore", dependencies=[Depends(_local_import)])
async def restore_study(request: RestoreRequest):
    return await _run(
        "restore",
        request.preview_token,
        confirmed=request.confirmed,
        workspace_name=request.workspace_name,
    )
