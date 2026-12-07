"""Versioned study pages, independent generation and confirmed reuse."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services.study_pages import (
    BlockName,
    CreateStudyPage,
    StudyAnswer,
    StudyPageError,
    StudyPageManifest,
    add_plan,
    cancel_block,
    create_page,
    generate_block,
    read_page,
    save_note,
    submit_answer,
)
from deeptutor.services.workspace.activity import workspace_writer

router = APIRouter(dependencies=[Depends(require_learning_surface)])


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_attempt: StrictInt = Field(ge=0)


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_attempt: StrictInt | None = Field(default=None, ge=0)


class SubmitAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=32)
    answer: str = Field(max_length=1000)


class ConfirmPageAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: StrictBool


async def _handle(operation, *args):
    try:
        return await operation(*args)
    except StudyPageError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("")
@workspace_writer
async def create(request: CreateStudyPage) -> StudyPageManifest:
    return await _handle(create_page, request)


@router.get("/{page_id}")
async def read(page_id: str) -> StudyPageManifest:
    return await _handle(read_page, page_id)


@router.post("/{page_id}/blocks/{block_name}/generate")
@workspace_writer
async def generate(
    page_id: str, block_name: BlockName, request: GenerateRequest
) -> StudyPageManifest:
    return await _handle(generate_block, page_id, block_name, request.expected_attempt)


@router.post("/{page_id}/blocks/{block_name}/cancel")
@workspace_writer
async def cancel(page_id: str, block_name: BlockName, request: CancelRequest) -> StudyPageManifest:
    return await _handle(cancel_block, page_id, block_name, request.expected_attempt)


@router.post("/{page_id}/blocks/{block_name}/answer")
@workspace_writer
async def answer(page_id: str, block_name: BlockName, request: SubmitAnswerRequest) -> StudyAnswer:
    return await _handle(submit_answer, page_id, block_name, request.item_id, request.answer)


@router.post("/{page_id}/note")
@workspace_writer
async def note(page_id: str, request: ConfirmPageAction) -> StudyPageManifest:
    if not request.confirmed:
        raise HTTPException(status_code=422, detail="study_page_confirmation_required")
    return await _handle(save_note, page_id)


@router.post("/{page_id}/plan")
@workspace_writer
async def plan(page_id: str, request: ConfirmPageAction) -> StudyPageManifest:
    if not request.confirmed:
        raise HTTPException(status_code=422, detail="study_page_confirmation_required")
    return await _handle(add_plan, page_id)
