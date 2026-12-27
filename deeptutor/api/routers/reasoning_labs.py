"""Read-only lab previews under the application's existing account guard."""

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from deeptutor.api.contracts.reasoning_labs import (
    ReasoningLabPreviewRequest,
    ReasoningLabPreviewResponse,
)
from deeptutor.services.course_materials import MaterialConflictError, MaterialNotFoundError
from deeptutor.services.courses import CourseNotFoundError
from deeptutor.services.reasoning_labs.binding import BindingConflict, InvalidLabRequest
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.preview import preview_reasoning_lab
from deeptutor.services.workspace.models import WorkspaceError


class NoStoreAPIRoute(APIRoute):
    """Keep previews and their errors out of caches."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def no_store(request: Request) -> Response:
            try:
                response = await handler(request)
            except StarletteHTTPException as exc:
                exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
                raise
            except RequestValidationError as exc:
                # Preserve the application's validation input redaction.
                response = await request.app.exception_handlers[RequestValidationError](
                    request, exc
                )
            response.headers["Cache-Control"] = "no-store"
            return response

        return no_store


router = APIRouter(prefix="/reasoning-labs", route_class=NoStoreAPIRoute)


@router.post(
    "/preview", response_model=ReasoningLabPreviewResponse, response_model_exclude_unset=True
)
def preview_lab(body: ReasoningLabPreviewRequest, request: Request):
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "JSON required")
    # The local frontend proxy preserves the browser-facing Host for this check.
    host = request.headers.get("x-deeptutor-frontend-host") or request.url.netloc
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin" or (
        origin and origin != f"{request.url.scheme}://{host}"
    ):
        raise HTTPException(403, "Same origin required")
    try:
        return preview_reasoning_lab(**body.model_dump())
    except (PermissionError, WorkspaceError) as exc:
        raise HTTPException(403, "Lab unavailable in this scope") from exc
    except (CourseNotFoundError, MaterialNotFoundError) as exc:
        raise HTTPException(404, "Source unavailable") from exc
    except (BindingConflict, MaterialConflictError) as exc:
        raise HTTPException(409, "Reopen the current source") from exc
    except InvalidLabRequest as exc:
        raise HTTPException(422, "Invalid lab selection") from exc
    except (PackError, OSError) as exc:
        raise HTTPException(503, "Lab unavailable") from exc
