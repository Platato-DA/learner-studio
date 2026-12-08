"""Learning-grant checks for saved conversations and their replay frames."""

from dataclasses import dataclass
from typing import Any

from deeptutor.services.session.workspace_preferences import (
    WORKSPACE_MODE_READING,
    upgrade_workspace_preferences,
)


@dataclass(frozen=True, slots=True)
class ReplayScope:
    surface: str
    materials: set[str]
    uncertain: bool = False
    snapshot_backed: bool = False


def message_snapshot(message: dict[str, Any]) -> dict[str, Any] | None:
    metadata = message.get("metadata") or {}
    value = metadata.get("request_snapshot") or metadata.get("requestSnapshot")
    return value if isinstance(value, dict) else None


def describe_replay_scope(
    preferences: dict[str, Any],
    capability: str | None = None,
    snapshot: dict[str, Any] | None = None,
    *,
    historical_turn: bool = False,
) -> ReplayScope:
    preferences = upgrade_workspace_preferences(preferences)
    mode = (
        snapshot.get("workspaceMode") if snapshot is not None else preferences.get("workspace_mode")
    )
    capability = capability or preferences.get("capability")
    reading = WORKSPACE_MODE_READING in (mode, capability)
    surface = "reading" if reading else "chat"
    if snapshot is not None:
        materials = {
            str(reference["material_id"])
            for reference in snapshot.get("readingReferences") or []
            if isinstance(reference, dict) and reference.get("material_id")
        }
        if snapshot.get("readingMaterialId"):
            materials.add(str(snapshot["readingMaterialId"]))
        return ReplayScope(surface, materials, snapshot_backed=True)
    material = str(preferences.get("reading_material_id") or "") if reading else ""
    return ReplayScope(
        surface, {material} if material else set(), uncertain=historical_turn and reading
    )


def replay_allowed(policy: dict[str, Any], scope: ReplayScope | None) -> bool:
    if scope is None:
        return False
    surfaces = set(policy.get("allowed_surfaces") or ["chat", "reading"])
    if scope.surface not in surfaces or (scope.materials and "reading" not in surfaces):
        return False
    reading = policy.get("reading")
    if not isinstance(reading, dict):
        return True
    assigned = set(reading.get("material_ids") or [])
    return "*" in assigned or (not scope.uncertain and scope.materials <= assigned)


def history_allowed(policy: dict[str, Any], session: dict[str, Any]) -> bool:
    preferences = session.get("preferences") or {}
    if not replay_allowed(policy, describe_replay_scope(preferences)):
        return False
    messages = session.get("messages") or []
    user_snapshots = {
        message.get("id"): message_snapshot(message)
        for message in messages
        if message.get("role") == "user"
    }
    for message in messages:
        capability = message.get("capability")
        snapshot = message_snapshot(message) or user_snapshots.get(message.get("parent_message_id"))
        if snapshot is None and capability != WORKSPACE_MODE_READING:
            continue
        scope = describe_replay_scope(preferences, capability, snapshot, historical_turn=True)
        if not replay_allowed(policy, scope):
            return False
    return True
