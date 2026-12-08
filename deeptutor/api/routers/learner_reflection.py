"""Private deterministic retrospective and explicit learner method-card writes."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date
import re
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.services import study_methods as methods
from deeptutor.services.study_retrospective import (
    Retrospective,
    StudySuggestion,
    activity_dates,
    build_retrospective,
    set_mistake_reason,
)

router = APIRouter(dependencies=[Depends(require_learning_surface)])


class ActivityDates(BaseModel):
    activity_dates: list[date]


class StudyMethodCreate(BaseModel):
    text: methods.MethodText
    subject_family: methods.SubjectFamily = "general"


class StudyMethodEdit(StudyMethodCreate):
    revision: int = Field(ge=1)


class MethodPreference(BaseModel):
    teaching_style: methods.TeachingStyle


class MistakeRetag(BaseModel):
    week: date
    timezone: str = Field(default="UTC", max_length=64)
    reason: methods.MistakeReason


class ReflectOnWeek(BaseModel):
    week: date
    timezone: str = Field(default="UTC", max_length=64)
    language: Literal["en", "zh"] = "zh"


class AdoptSuggestion(ReflectOnWeek):
    # A card is created only through this explicit action. The shown text may
    # be the suggestion's original wording, AI phrasing, or the learner's edit.
    confirmed: Literal[True]
    text: methods.MethodText | None = None


class PhrasedSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestion_id: str
    text: methods.MethodText


def _zone(timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Choose a valid timezone.") from exc


def _week(week: date | None, timezone: str) -> Retrospective:
    try:
        return build_retrospective(week, _zone(timezone))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Choose a valid study week.") from exc


def _suggestion(suggestion_id: str, body: ReflectOnWeek) -> tuple[Retrospective, StudySuggestion]:
    review = _week(body.week, body.timezone)
    item = next((row for row in review.suggestions if row.id == suggestion_id), None)
    if item is None:
        raise HTTPException(status_code=409, detail="The evidence changed. Refresh the review.")
    return review, item


@router.get("/study-activity")
def get_study_activity(
    start: date, end: date, timezone: str = Query("UTC", max_length=64)
) -> ActivityDates:
    try:
        return ActivityDates(activity_dates=activity_dates(start, end, _zone(timezone)))
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="Choose a date range of up to 366 days."
        ) from exc


@router.get("/retrospective")
def get_retrospective(
    week: date | None = None, timezone: str = Query("UTC", max_length=64)
) -> Retrospective:
    return _week(week, timezone)


@router.put("/retrospective/reasons/{attempt_key}", status_code=204)
def retag_mistake(attempt_key: str, body: MistakeRetag) -> Response:
    try:
        set_mistake_reason(body.week, _zone(body.timezone), attempt_key, body.reason)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Choose a valid study week.") from exc
    return Response(status_code=204)


@router.get("/study-methods")
def list_study_methods() -> methods.StudyMethods:
    return methods.get_study_methods()


@router.put("/study-methods")
def choose_study_style(body: MethodPreference) -> methods.StudyMethods:
    return methods.change_teaching_style(body.teaching_style)


@router.post("/study-methods/cards", status_code=201)
def create_study_card(body: StudyMethodCreate) -> methods.StudyMethodCard:
    try:
        return methods.create_method_card(body.text, body.subject_family)
    except methods.StudyMethodConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/study-methods/cards/{card_id}")
def edit_study_card(card_id: str, body: StudyMethodEdit) -> methods.StudyMethodCard:
    try:
        return methods.update_method_card(card_id, body.revision, body.text, body.subject_family)
    except methods.StudyMethodConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/study-methods/cards/{card_id}", status_code=204)
def remove_study_card(card_id: str, revision: int = Query(ge=1)) -> Response:
    try:
        methods.delete_method_card(card_id, revision)
    except methods.StudyMethodConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/study-methods/export")
def export_study_cards(format: Literal["skill", "markdown"] = "skill") -> Response:
    name = "SKILL.md" if format == "skill" else "study-methods.md"
    return Response(
        methods.export_study_methods(skill=format == "skill"),
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/retrospective/suggestions/{suggestion_id}/adopt", status_code=201)
def save_reflection_suggestion(
    suggestion_id: str, body: AdoptSuggestion
) -> methods.StudyMethodCard:
    review, suggestion = _suggestion(suggestion_id, body)
    try:
        return methods.create_method_card(
            body.text or suggestion.text[body.language],
            suggestion.subject_family,
            evidence=methods.ReflectionEvidence(
                suggestion_id=suggestion.id,
                week_start=review.week_start,
                reason=suggestion.reason,
                count=suggestion.count,
            ),
        )
    except methods.StudyMethodConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/retrospective/suggestions/{suggestion_id}/phrase")
async def phrase_reflection_suggestion(suggestion_id: str, body: ReflectOnWeek) -> dict[str, str]:
    _, suggestion = await asyncio.to_thread(_suggestion, suggestion_id, body)
    from deeptutor.services.llm.config import get_llm_config, get_token_limit_kwargs
    from deeptutor.services.llm.factory import complete_with_config
    from deeptutor.services.provider_registry import find_by_name

    fallback = suggestion.text[body.language]
    try:
        config = await asyncio.to_thread(get_llm_config)
        provider = find_by_name(config.provider_name or config.binding)
        if (
            provider is None
            or not provider.supports_wire_api_selection
            or config.api_format not in {"auto", "openai_chat"}
            or config.wire_api not in {"auto", "chat_completions"}
        ):
            return {"text": fallback, "source": "local"}
        config = replace(config, wire_api="chat_completions", api_format="openai_chat")
        language = "Simplified Chinese" if body.language == "zh" else "English"
        async with asyncio.timeout(20):
            text = await complete_with_config(
                config,
                prompt=(
                    f"Suggestion id: {suggestion.id}\n"
                    f"Write one short learner action in {language}. Rephrase the advice without adding a new claim. "
                    f"Subject: {suggestion.subject_family}. Recorded errors tagged {suggestion.reason}: {suggestion.count}. "
                    f"Advice: {fallback}"
                ),
                system_prompt=(
                    'Return only JSON with keys "suggestion_id" and "text". Copy the suggestion id verbatim. '
                    "The text is one sentence of advice. Do not include counts, names, or diagnoses."
                ),
                max_retries=0,
                single_request=True,
                **get_token_limit_kwargs(config.model, 128),
            )
        payload = text.strip().removeprefix("```json").removesuffix("```").strip()
        reply = PhrasedSuggestion.model_validate_json(payload)
        text = " ".join(reply.text.split())
        if reply.suggestion_id == suggestion.id and not re.search(r"\d", text):
            return {"text": text, "source": "ai"}
    except Exception:
        # Leave the original evidence-backed advice available on model failure.
        pass
    return {"text": fallback, "source": "local"}
