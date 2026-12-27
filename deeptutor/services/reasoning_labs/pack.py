"""Read the trusted v1 schema and check a single untrusted Study Pack offline."""

from __future__ import annotations

from fractions import Fraction
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
import stat
import sys
from types import MappingProxyType
import unicodedata

from . import projection
from .contracts import CheckedRun, ErrorCode, PackError, StudyCase
from .engine import evaluate
from .registry import BUILTINS, SCHEMA_NAME, profile_for

MAX_BYTES = 64 * 1024
_PROJECT = Path(__file__).absolute().parents[3]
RESOURCE_NAMES = (SCHEMA_NAME, *(f"examples/{pack_id}.json" for pack_id in BUILTINS))
_SYSTEM_ALIASES = (
    {Path("/var"): Path("/private/var"), Path("/tmp"): Path("/private/tmp")}
    if sys.platform == "darwin"
    else {}
)


def checked_mode(path: Path) -> int:
    """Inspect ancestors first, preserving links and '..' in the supplied path."""
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        mode = part.lstat().st_mode
        if stat.S_ISLNK(mode):
            # macOS exposes ordinary temporary directories through these two
            # aliases. Check the exact hop, never resolve a user-supplied link.
            target = _SYSTEM_ALIASES.get(part)
            if part != path and target is not None and part.parent / part.readlink() == target:
                if stat.S_ISDIR(checked_mode(target)):
                    continue
            raise OSError("symbolic links are not accepted")
    return mode


def require_regular_file(path) -> None:
    regular = stat.S_ISREG(checked_mode(path)) if isinstance(path, Path) else path.is_file()
    if not regular:
        raise OSError("expected a regular file")


def resource_root():
    """Only a complete source checkout may use resources outside the package."""
    package = resources.files(__package__)
    installed = package.joinpath("builtin_packs")
    if package != _PROJECT / "deeptutor/services/reasoning_labs":
        return installed
    try:
        checked_mode(installed)
    except FileNotFoundError:
        pass
    else:
        return installed
    if any(_PROJECT.glob("learner_studio-*.dist-info")):
        return installed
    try:
        require_regular_file(_PROJECT / "pyproject.toml")
        require_regular_file(_PROJECT / "setup.py")
    except FileNotFoundError:
        return installed
    source = _PROJECT / "packs"
    for name in RESOURCE_NAMES:
        require_regular_file(source / name)
    return source


def read_pack_file(path) -> bytes:
    require_regular_file(path)
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def _pointer(parent: str, key: str) -> str:
    return parent + "/" + key.replace("~", "~0").replace("/", "~1")


class _Pairs(list):
    """Keep object pairs distinct from arrays until JSON Pointers are known."""


def _materialize(value, path: str = "", depth: int = 1):
    if not isinstance(value, list):
        if isinstance(value, float):
            raise PackError(ErrorCode.E_JSON, path, "only integer number tokens are allowed")
        return value
    if depth > 12:
        raise PackError(ErrorCode.E_JSON, path, "nesting exceeds 12 levels")
    if isinstance(value, _Pairs):
        obj = {}
        for key, item in value:
            point = _pointer(path, key)
            if key in obj:
                raise PackError(ErrorCode.E_JSON, point, "duplicate key")
            obj[key] = _materialize(item, point, depth + 1)
        return obj
    return [_materialize(v, f"{path}/{i}", depth + 1) for i, v in enumerate(value)]


def _decode(raw: bytes | str) -> dict:
    try:
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if len(raw) > MAX_BYTES:
            raise PackError(ErrorCode.E_JSON, "", "file exceeds 64 KiB")
        return _materialize(json.loads(raw.decode("utf-8"), object_pairs_hook=_Pairs))
    except PackError:
        raise
    except (ValueError, RecursionError) as exc:
        raise PackError(ErrorCode.E_JSON, "", "invalid UTF-8 JSON") from exc


_UNSAFE = re.compile(
    r"[<>\\`/]|"
    r"(?:\b[a-z][\w+.-]*://|\b(?:https?|file|data|javascript|vbscript|mailto):|\bwww\.)|"
    r"\bon[a-z]+\s*=|\b(?:eval|exec|alert)\s*\(|\]\(",
    re.IGNORECASE,
)
_ANSWER = re.compile(r"\b(?:answer|solution)\s*(?:is\b|[:=])|(?:答案|结果)\s*[是为:：=]", re.I)


def _plain(value: str, path: str) -> None:
    if (
        value != value.strip()
        or not unicodedata.is_normalized("NFC", value)
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)
        or _UNSAFE.search(re.sub(r"\bkm/h\b|公里/时|(?<!\w)\d+/\d+(?!\w)", "", value))
    ):
        raise PackError(ErrorCode.E_SCHEMA, path, "expected plain NFC text")
    if _ANSWER.search(value):
        raise PackError(ErrorCode.E_VISIBILITY, path, "remove the answer from the question")


def _fields(obj, spec: dict, path: str) -> None:
    if type(obj) is not dict:
        raise PackError(ErrorCode.E_SCHEMA, path, "expected object")
    for key in spec["required"]:
        if key not in obj:
            raise PackError(ErrorCode.E_SCHEMA, _pointer(path, key), "missing field")
    for key in obj:
        if key not in spec["properties"]:
            raise PackError(ErrorCode.E_SCHEMA, _pointer(path, key), "unexpected field")


def _scalar(value, field: dict, path: str) -> None:
    if "const" in field:
        required = field["const"]
        valid = type(value) is type(required) and value == required
    elif "enum" in field:
        valid = value in field["enum"]
    elif field["type"] == "integer":
        valid = type(value) is int and field["minimum"] <= value <= field["maximum"]
    elif field["type"] == "boolean":
        valid = type(value) is bool
    else:
        valid = (
            type(value) is str
            and field.get("minLength", 0) <= len(value) <= field.get("maxLength", MAX_BYTES)
            and ("pattern" not in field or re.search(field["pattern"], value))
        )
        if valid and not path.startswith("/expect/"):
            _plain(value, path)
    if not valid:
        raise PackError(ErrorCode.E_SCHEMA, path, "invalid value for v1 field")


def _validate(data: dict) -> None:
    # This is the fixed v1 layout. Resolve only its own local definitions.
    try:
        schema = _decode(read_pack_file(resource_root().joinpath(SCHEMA_NAME)))
    except PackError as exc:
        raise OSError("unreadable local Study Pack schema") from exc
    try:
        _validate_fields(data, schema)
    except (KeyError, TypeError, StopIteration) as exc:
        raise OSError("incomplete local Study Pack schema") from exc


def _validate_fields(data: dict, schema: dict) -> None:
    def resolve(field: dict) -> dict:
        if "$ref" in field:
            return schema["$defs"][field["$ref"].removeprefix("#/$defs/")]
        return field

    _fields(data, schema, "")
    profile_for(data["profile"])
    branch = next(
        item["properties"]
        for item in schema["oneOf"]
        if item["properties"]["profile"]["const"] == data["profile"]
    )
    for key, field in schema["properties"].items():
        spec = resolve(branch.get(key, field))
        if key not in ("source", "facts", "expect"):
            _scalar(data[key], spec, "/" + key)
            continue
        _fields(data[key], spec, "/" + key)
        for name, subfield in spec["properties"].items():
            path = f"/{key}/{name}"
            value = data[key][name]
            inner = resolve(subfield)
            if key != "expect":
                _scalar(value, inner, path)
                continue
            if type(value) is not list or not inner["minItems"] <= len(value) <= inner["maxItems"]:
                raise PackError(ErrorCode.E_SCHEMA, path, "expected a pair")
            for i, answer in enumerate(value):
                point = f"{path}/{i}"
                _scalar(answer, inner["items"], point)
                if type(answer) is str and str(Fraction(answer)) != answer:
                    raise PackError(ErrorCode.E_CANON, point, "use a reduced fraction or integer")


def _check_visibility(run: CheckedRun) -> None:
    for locale in ("en", "zh-CN"):
        artifact = projection.project(
            run.case,
            run,
            phase="prepare",
            request_id="q",
            run_id="r",
            rev=1,
            locale=locale,
            binding_ref="b",
            rule_ref=None,
        )
        allowed = {
            "schema",
            "request_id",
            "run_id",
            "rev",
            "mode",
            "state",
            "origin",
            "profile",
            "binding_ref",
            "rule_ref",
            "view",
            "change",
            "prompt",
            "response",
            "allowed",
        }
        if (
            artifact.keys() != allowed
            or artifact["state"] != "await_prediction"
            or artifact["allowed"] != ["predict", "reveal", "dismiss"]
            or set(artifact["view"])
            - run.case.facts.keys()
            - {"kind", "blueBefore", "entered", "badge"}
            or set(artifact["response"]) - {"kind", "unit"}
            or artifact["origin"].keys() != {"kind", "id", "rev"}
            or _ANSWER.search(artifact["prompt"])
            or str(run.after[1]).casefold() in artifact["prompt"].casefold()
            or any(artifact["view"].get(k) != v for k, v in run.case.facts.items())
        ):
            raise PackError(ErrorCode.E_VISIBILITY, "", "unexpected content in prepare")


def check_pack(raw: bytes | str, *, filename: str | None = None) -> CheckedRun:
    """Return the verified default run. Only the facts enter evaluate()."""
    data = _decode(raw)
    _validate(data)
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    case = StudyCase(
        data["id"],
        data["rev"],
        data["profile"],
        MappingProxyType(data["facts"]),
        hashlib.sha256(canonical.encode()).hexdigest(),
    )
    run = evaluate(case, profile_for(case.profile).changes[0], None)
    if run.before[0] != run.before[1] or run.after[0] == run.after[1]:
        raise PackError(ErrorCode.E_WITNESS, "/facts", "rules must split only after the change")
    for stage, pair in (("before", run.before), ("after", run.after)):
        for i, computed in enumerate(pair):
            declared = data["expect"][stage][i]
            if declared != computed:
                raise PackError(
                    ErrorCode.E_EXPECT,
                    f"/expect/{stage}/{i}",
                    "expectation disagrees with run",
                    id=case.id,
                    rev=case.rev,
                    digest=case.digest,
                    declared=declared,
                    computed=computed,
                )
    _check_visibility(run)
    if filename is not None and filename != case.id + ".json":
        raise PackError(ErrorCode.E_SCHEMA, "/id", "filename must equal <id>.json")
    return run


def list_builtin_packs() -> tuple[tuple[str, int], ...]:
    return tuple((name, item.rev) for name, item in BUILTINS.items())


def check_builtin_pack(pack_id: str, rev: int) -> CheckedRun:
    item = BUILTINS.get(pack_id) if isinstance(pack_id, str) else None
    if not item or type(rev) is not int or rev != item.rev:
        raise PackError(ErrorCode.E_PROFILE, "/origin", "unknown built-in pack or revision")
    filename = pack_id + ".json"
    examples = resource_root().joinpath("examples")
    run = check_pack(read_pack_file(examples.joinpath(filename)), filename=filename)
    case = run.case
    if (case.rev, case.profile, case.digest) != item:
        raise PackError(ErrorCode.E_SCHEMA, "/rev", "content does not match reviewed revision")
    return run


def load_builtin_pack(pack_id: str, rev: int) -> StudyCase:
    """Resolve a reviewed identity, never a caller-supplied path."""
    return check_builtin_pack(pack_id, rev).case
