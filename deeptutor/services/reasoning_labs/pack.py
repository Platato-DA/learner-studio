"""Read the trusted v1 schema and check a single untrusted Study Pack offline."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
import stat
import sys
from types import MappingProxyType

from . import projection
from .contracts import (
    ANSWER_PATTERN,
    CheckedRun,
    ErrorCode,
    PackError,
    StudyCase,
    require_plain_text,
)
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
            require_plain_text(value, path)
    if not valid:
        raise PackError(ErrorCode.E_SCHEMA, path, "invalid value for v1 field")


def _validate(data: dict) -> str:
    """Check the declaration and return the same v1 numeric pattern for computed values."""
    # This is the fixed v1 layout. Resolve only its own local definitions.
    try:
        schema = _decode(read_pack_file(resource_root().joinpath(SCHEMA_NAME)))
    except PackError as exc:
        raise OSError("unreadable local Study Pack schema") from exc
    try:
        _validate_fields(data, schema)
        return schema["$defs"]["numPair"]["items"]["pattern"]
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
        if key == "facts" and "not" in spec and data[key] == spec["not"]["const"]:
            raise PackError(ErrorCode.E_DOMAIN, "/facts", "unsupported combination of facts")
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


def _mentions_answer(prompt: str, after: set[str | bool]) -> bool:
    # Compare complete values: 100% does not expose 1, but 20/24 exposes 5/6.
    answers = {str(value).casefold() for value in after}
    for token in re.findall(r"\d+(?:/[1-9]\d*)?|true|false", prompt.casefold()):
        if "/" in token:
            token = str(Fraction(token))
        if token in answers:
            return True
    return False


def _check_visibility(default: CheckedRun) -> None:
    profile = profile_for(default.case.profile)
    for change in profile.changes:
        runs = [default if change == default.change else evaluate(default.case, change, None)]
        runs.extend(evaluate(default.case, change, rule) for rule in profile.rules)
        # A rule-specific label can give away another column even if the
        # current rule agrees with the reference.
        answers = {value for run in runs for value in run.after}
        for run in runs:
            _check_question(run, answers)


def _check_question(run: CheckedRun, answers: set[str | bool]) -> None:
    kind = profile_for(run.case.profile).kind
    fixed = {
        "schema": "lab-artifact.v1",
        "request_id": "q",
        "run_id": "r",
        "rev": 1,
        "mode": "teaching",
        "state": "await_prediction",
        "origin": {"kind": "pack", "id": run.case.id, "rev": run.case.rev},
        "profile": run.case.profile,
        "binding_ref": "b",
        "rule_ref": run.rule,
        "change": run.change,
        "allowed": ["predict", "reveal", "dismiss"],
    }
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
            rule_ref=run.rule,
        )
        if (
            artifact.keys() != fixed.keys() | {"view", "prompt", "response"}
            or any(artifact[key] != value for key, value in fixed.items())
            or not isinstance(artifact["prompt"], str)
            or not isinstance(artifact["view"], dict)
            or not isinstance(artifact["response"], dict)
        ):
            raise PackError(ErrorCode.E_VISIBILITY, "", "unexpected prepare fields")
        prompt = artifact["prompt"]
        # The exact ratio "2" can occur inside a public rate such as "20%".
        # Check every number and its unit independently of the localized template.
        if kind in projection.PROBABILITY_COPY:
            facts = run.case.facts
            size = "population" if kind == "bayes" else "patientsPerClinic"
            other = 50 if kind == "bayes" else 100 - int(facts["severeShareA"])
            public_numbers = Counter(str(v) if k == size else f"{v}%" for k, v in facts.items())
            public_numbers[f"{other}%"] += 1
            if kind == "simpson" and locale == "en":
                public_numbers["50%"] += 1  # Weight assigned to each severity group.
            numbers = Counter(re.findall(r"\d+(?:/\d+)?%?", prompt))
            safe_question = (
                prompt == projection.probability_question(run.case, locale)
                and numbers == public_numbers
                and numbers.keys().isdisjoint(answers)
                and all(
                    hidden not in prompt
                    for text in projection.PROBABILITY_COPY[kind].values()
                    for hidden in (text.explanation, *text.rules.values())
                )
                and artifact["view"] == {"kind": kind, **facts}
                and artifact["response"] == {"kind": "rational"}
            )
        elif kind == "braess":
            # A given may itself equal the answer. Only the ordered inputs are public.
            keys = ("commuters", "ratePerMin", "fixedMinutes")
            safe_question = re.findall(r"\d+", prompt) == [str(run.case.facts[k]) for k in keys]
        elif kind in ("shell", "series"):
            # The given inner fraction may itself be the shell fraction. Enforce
            # the whole list of public numbers, including repeated constants.
            facts = run.case.facts
            one = [] if locale == "en" else [1]
            givens = (
                [1, 1, facts["innerNum"], facts["innerDen"], *one, facts["dimAfter"]]
                if kind == "shell"
                else [1, 1, 2, 1, 3, 1, 4, facts["posPerNeg"], *one, facts["groups"]]
            )
            safe_question = re.findall(r"\d+", prompt) == list(map(str, givens)) and all(
                term not in prompt
                for rule in profile_for(run.case.profile).rules
                for term in projection._RULE_NAMES[rule]
            )
        else:
            if kind == "precision":
                # The public precision can coincide with a result. Mask just that one instruction.
                prompt = prompt.replace(
                    projection.precision_instruction(run.case.facts["precisionDigits"], locale),
                    projection.precision_instruction("p", locale),
                    1,
                )
            safe_question = not _mentions_answer(prompt, answers)
        if kind not in ("trip", "grid", "logic"):
            unit = {"unit": "min"} if kind == "braess" else {}
            response = "boolean" if kind == "causation" else "rational"
            if artifact["view"] != {"kind": kind, **run.case.facts} or artifact["response"] != {
                "kind": response,
                **unit,
            }:
                raise PackError(ErrorCode.E_VISIBILITY, "", "unexpected prepare metadata")
        if (
            set(artifact["view"])
            - run.case.facts.keys()
            - {"kind", "blueBefore", "entered", "badge"}
            or set(artifact["response"]) - {"kind", "unit"}
            or ANSWER_PATTERN.search(prompt)
            or not safe_question
            or any(artifact["view"].get(k) != v for k, v in run.case.facts.items())
        ):
            raise PackError(ErrorCode.E_VISIBILITY, "", "unexpected content in prepare")


def check_pack(raw: bytes | str, *, filename: str | None = None) -> CheckedRun:
    """Return the verified default run. Only the facts enter evaluate()."""
    data = _decode(raw)
    number_pattern = _validate(data)
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    case = StudyCase(
        data["id"],
        data["rev"],
        data["profile"],
        MappingProxyType(data["facts"]),
        hashlib.sha256(canonical.encode()).hexdigest(),
    )
    run = evaluate(case, profile_for(case.profile).changes[0], None)
    # A mismatch is actionable only if every computed value can be declared in v1.
    if any(
        isinstance(value, str) and not re.fullmatch(number_pattern, value)
        for value in (*run.before, *run.after)
    ):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "computed result exceeds v1 numeric limits")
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
