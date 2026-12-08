"""Deleting learning data has to be true twice: what it says, and what it leaves.

These tests build a real workspace with real courseware on disk. Nothing is
mocked except the service singletons, which are pointed at the temp store, so
every count and every removal is the code path the student actually gets.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from deeptutor.services.course_materials.service import (
    CourseMaterialService,
    MaterialNotFoundError,
    reset_course_material_service,
)
from deeptutor.services.courses import CourseNotFoundError, CourseService
from deeptutor.services.learning_data import (
    DELETABLE_SURFACES,
    SURFACE_STUDY_METHODS,
    ConfirmationRequired,
    LearningDataService,
    UnknownScope,
    UnsafeRoot,
    course_tombstoned,
    material_tombstoned,
    tombstoned_course_ids,
    tombstoned_material_keys,
)

MATERIALS = Path(__file__).resolve().parents[2] / "evaluation" / "materials"
ALL_SURFACES = [key for key in DELETABLE_SURFACES if key != SURFACE_STUDY_METHODS]


def _write_attempts(workspace: Path, course_id: str, rows: int) -> Path:
    path = workspace / "course-practice" / course_id / "attempts.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"attempt_id": f"attempt-{index}", "point_id": "point-1"})
        for index in range(rows)
    ]
    lines.append("not json at all")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("deeptutor.services.course_materials.service._SERVICES", {})
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    courses = CourseService(root=workspace / "courses")
    materials = CourseMaterialService(root=workspace / "course-materials")
    course = courses.create(name="Linear structures")
    data = (MATERIALS / "stem-a.pdf").read_bytes()
    material = materials.import_material(
        course.id, filename="stem-a.pdf", data=data, background=False
    )
    courses.attach_resource(
        course.id, kind="course_material", ref_id=material.id, label="stem-a.pdf"
    )
    _write_attempts(workspace, course.id, 2)

    service = LearningDataService(
        workspace_root=workspace, courses_service=courses, materials_service=materials
    )
    yield SimpleNamespace(
        workspace=workspace,
        courses=courses,
        materials=materials,
        course=course,
        material=material,
        service=service,
    )
    reset_course_material_service()


def test_inventory_counts_the_files_that_are_there(env):
    report = env.service.inventory()
    surfaces = {surface["key"]: surface for surface in report["surfaces"]}

    assert surfaces["courses"]["count"] == 1
    assert surfaces["courses"]["bytes"] == env.courses.index_file.stat().st_size
    assert surfaces["course_materials"]["count"] == 1
    assert surfaces["course_materials"]["bytes"] > env.material.size_bytes
    assert surfaces["course_materials"]["detail"]["pages"] >= 1
    assert surfaces["course_materials"]["detail"]["readable_pages"] >= 1
    assert surfaces["knowledge_points"]["count"] == len(env.material.knowledge_points) > 0
    assert surfaces["knowledge_points"]["bytes"] == 0
    assert surfaces["practice_attempts"]["count"] == 2
    assert surfaces["practice_attempts"]["bytes"] > 0

    assert report["totals"]["bytes"] == sum(s["bytes"] for s in report["surfaces"])
    assert report["totals"]["surfaces_present"] == 4
    assert report["deletable_scope"] == ALL_SURFACES
    assert {row["key"] for row in report["excluded"]} >= {
        "notebook",
        "knowledge_bases",
        "task_board_cards",
        "task_board_artifact_versions",
        "task_board_course_work_submissions",
        "workspace_artifacts",
    }
    excluded_keys = {row["key"] for row in report["excluded"]}
    assert "task_board" not in excluded_keys
    assert "chat_sessions" not in excluded_keys
    assert "memory" not in excluded_keys
    assert "mastery_progress" not in excluded_keys


def test_mastery_memory_and_parse_cache_are_deleted_with_their_files(env):
    learning = env.workspace / "learning"
    learning.mkdir()
    (learning / "mastery.sqlite3").write_bytes(b"sqlite-bytes")
    memory = env.workspace / "memory"
    (memory / "L2").mkdir(parents=True)
    (memory / "L2" / "notes.json").write_text("{}", encoding="utf-8")
    cache = env.workspace / "parse_cache"
    (cache / "ab").mkdir(parents=True)
    (cache / "ab" / "entry.json").write_text("{}", encoding="utf-8")

    report = env.service.inventory()
    surfaces = {surface["key"]: surface for surface in report["surfaces"]}
    for key in ("mastery_progress", "memory", "parse_cache"):
        assert surfaces[key]["present"] is True
        assert surfaces[key]["bytes"] > 0

    result = env.service.delete_learning_data(
        confirm="delete", scope=["mastery_progress", "memory", "parse_cache"]
    )

    assert result["changed"] is True
    for key in ("mastery_progress", "memory", "parse_cache"):
        assert result["deleted"][key]["bytes"] > 0
        assert not (env.workspace / "learning").exists()
        assert not (env.workspace / "memory").exists()
        assert not (env.workspace / "parse_cache").exists()

    again = env.service.delete_learning_data(
        confirm="delete", scope=["mastery_progress", "memory", "parse_cache"]
    )
    assert again["deleted"].get("mastery_progress") is None


def test_inventory_reports_zero_and_says_so_for_an_empty_workspace(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    report = LearningDataService(workspace_root=empty).inventory()

    for surface in report["surfaces"]:
        assert surface["count"] == 0
        assert surface["bytes"] == 0
        assert surface["present"] is False
        assert surface["note"], surface["key"]
    assert report["totals"] == {"bytes": 0, "surfaces_present": 0}


def test_inventory_narrows_to_the_courses_asked_for(env):
    other = env.courses.create(name="Another course")
    report = env.service.inventory([other.id])
    surfaces = {surface["key"]: surface for surface in report["surfaces"]}

    assert surfaces["courses"]["count"] == 1
    assert surfaces["courses"]["detail"]["shared_index"] is True
    assert surfaces["course_materials"]["count"] == 0
    assert surfaces["practice_attempts"]["count"] == 0


def test_delete_requires_the_exact_word(env):
    with pytest.raises(ConfirmationRequired):
        env.service.delete_learning_data(confirm="Delete", scope=ALL_SURFACES)
    with pytest.raises(ConfirmationRequired):
        env.service.delete_learning_data(confirm="", scope=ALL_SURFACES)

    assert (env.workspace / "course-materials").is_dir()
    assert env.courses.index_file.is_file()


def test_delete_refuses_an_unknown_surface(env):
    with pytest.raises(UnknownScope):
        env.service.delete_learning_data(confirm="delete", scope=["everything"])
    with pytest.raises(UnknownScope):
        env.service.delete_learning_data(confirm="delete", scope=[])


def test_delete_removes_the_bytes_it_named_and_writes_a_tombstone(env):
    result = env.service.delete_learning_data(confirm="delete", scope=ALL_SURFACES)

    assert result["changed"] is True
    # Only surfaces that held something appear in the receipt; the record
    # surfaces belong to the caller that owns the conversation database, and
    # empty file surfaces report nothing removed.
    assert set(result["deleted"]) == {
        "courses",
        "course_materials",
        "knowledge_points",
        "practice_attempts",
    }
    assert result["deleted"]["course_materials"]["count"] == 1
    assert result["deleted"]["practice_attempts"]["count"] == 2

    assert not (env.workspace / "course-materials").exists()
    assert not (env.workspace / "course-practice").exists()
    assert not (env.workspace / "courses").exists()

    tombstone = Path(result["tombstone"])
    assert tombstone.is_file()
    record = json.loads(tombstone.read_text(encoding="utf-8"))
    assert record["scope"] == ALL_SURFACES
    assert record["course_ids"] == [env.course.id]
    assert f"{env.course.id}:{env.material.id}" in record["material_keys"]
    assert record["counts"]["course_materials"] == 1
    assert record["reason"]

    assert env.courses.list_courses() == []
    assert tombstoned_course_ids(env.workspace) == frozenset({env.course.id})
    assert course_tombstoned(env.course.id, env.workspace) is True
    assert material_tombstoned(env.course.id, env.material.id, env.workspace) is True


def test_delete_of_materials_detaches_the_references_and_keeps_the_course(env):
    practice_log = env.workspace / "course-practice" / env.course.id / "attempts.jsonl"

    result = env.service.delete_learning_data(
        confirm="delete", scope=["course_materials", "knowledge_points"]
    )

    assert result["detached_resources"] == 1
    assert not (env.workspace / "course-materials").exists()
    assert practice_log.is_file()
    kept = env.courses.get(env.course.id)
    assert kept.resources == []

    after = {surface["key"]: surface for surface in env.service.inventory()["surfaces"]}
    assert after["course_materials"]["count"] == 0
    assert after["course_materials"]["bytes"] == 0
    assert after["practice_attempts"]["count"] == 2


def test_second_delete_removes_nothing_and_says_so(env):
    first = env.service.delete_learning_data(confirm="delete", scope=ALL_SURFACES)
    tombstones = sorted((env.workspace / "learning-data").iterdir())

    second = env.service.delete_learning_data(confirm="delete", scope=ALL_SURFACES)

    assert second["changed"] is False
    assert second["deleted"] == {}
    assert second["note"].startswith("Nothing was left")
    assert sorted((env.workspace / "learning-data").iterdir()) == tombstones


def test_a_retry_after_deletion_is_not_found(env):
    env.service.delete_learning_data(confirm="delete", scope=ALL_SURFACES)

    with pytest.raises(MaterialNotFoundError):
        env.materials.retry(env.course.id, env.material.id)
    with pytest.raises(MaterialNotFoundError):
        env.materials.get_pages(env.course.id, env.material.id)
    with pytest.raises(CourseNotFoundError):
        env.courses.get(env.course.id)


def test_a_restore_cannot_resurrect_the_rows(env, tmp_path, monkeypatch):
    backup_courses = env.workspace / "backup" / "courses.json"
    backup_courses.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(env.courses.index_file, backup_courses)
    backup_materials = env.workspace / "backup" / "course-materials"
    shutil.copytree(env.workspace / "course-materials", backup_materials)

    env.service.delete_learning_data(
        confirm="delete", scope=["course_materials", "practice_attempts"]
    )

    # Put the rows and the files back, exactly as a backup restore would.
    shutil.copy2(backup_courses, env.courses.index_file)
    shutil.copytree(backup_materials, env.workspace / "course-materials")
    # The in-process retirement is only a cache; the tombstone has to do the work.
    monkeypatch.setattr("deeptutor.services.course_materials.service._RETIRED", set())
    restored_courses = CourseService(root=env.workspace / "courses")
    restored_materials = CourseMaterialService(root=env.workspace / "course-materials")

    assert restored_courses.get(env.course.id).resources == []
    assert restored_materials.list_materials(env.course.id) == []
    with pytest.raises(MaterialNotFoundError):
        restored_materials.get_material(env.course.id, env.material.id)
    # The bytes really are back, so the inventory must admit they are there.
    assert env.service.inventory()["surfaces"][1]["bytes"] > 0


def test_a_late_parser_write_is_dropped_after_deletion(env):
    env.service.delete_learning_data(confirm="delete", scope=["course_materials"])
    material = env.material

    env.materials._save(material)
    env.materials._write_pages(material, [])

    assert not (env.workspace / "course-materials").exists()


def test_a_symlinked_surface_root_is_refused(env, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("dashboard", encoding="utf-8")
    shutil.move(str(env.workspace / "courses"), str(tmp_path / "moved-courses"))
    os.symlink(outside, env.workspace / "courses")

    with pytest.raises(UnsafeRoot):
        env.service.delete_learning_data(confirm="delete", scope=["courses"])

    assert (outside / "keep.txt").is_file()


def test_disallows_in_workspace_aliases_before_deleting_any_surface(env):
    questions = env.workspace / "learner-doubts.json"
    questions.symlink_to(env.workspace / "courses", target_is_directory=True)

    with pytest.raises(UnsafeRoot):
        env.service.delete_learning_data(confirm="delete", scope=["courses", "learner_doubts"])

    assert env.courses.get(env.course.id)
    assert questions.is_symlink()


def test_tombstone_helpers_ignore_a_missing_directory(tmp_path):
    assert tombstoned_course_ids(tmp_path / "nowhere") == frozenset()
    assert tombstoned_material_keys(tmp_path / "nowhere") == frozenset()
    assert material_tombstoned("course_1", "material_1", tmp_path / "nowhere") is False


def test_the_service_follows_the_account_instead_of_the_first_caller(tmp_path, monkeypatch):
    """A shared process must not hand one account's workspace to another.

    The router builds this service once per process, so the root cannot be
    frozen in the constructor: whoever asked first would decide where everyone
    else's deletion lands.
    """

    from deeptutor.services import learning_data as module

    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        (root / "courses").mkdir(parents=True)
        (root / "courses" / "courses.json").write_text(
            json.dumps({"courses": [{"id": root.name, "name": root.name}]}), encoding="utf-8"
        )
    monkeypatch.setattr(
        module,
        "get_path_service",
        lambda: SimpleNamespace(get_workspace_dir=lambda: active[0]),
    )
    active = [first]
    service = LearningDataService()
    assert service.workspace_root == first.resolve()
    assert [row["id"] for row in service._read_courses()] == ["first"]

    active[0] = second
    assert service.workspace_root == second.resolve()
    assert [row["id"] for row in service._read_courses()] == ["second"]

    bound = LearningDataService(first)
    active[0] = second
    assert bound.workspace_root == first.resolve()
