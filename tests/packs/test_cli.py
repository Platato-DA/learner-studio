"""CLI behavior, including false positives a JSON Schema alone cannot catch."""

from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator
import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import pack
from deeptutor.services.reasoning_labs.registry import PROFILES

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "packs"
RIDE = PACKS / "examples/ride.home.json"
SCHEMA = json.loads((PACKS / "study-pack.v1.schema.json").read_bytes())
VALIDATOR = Draft202012Validator(SCHEMA)


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_offline_builtins_and_draft_schema():
    Draft202012Validator.check_schema(SCHEMA)
    result = cli()
    assert result.returncode == 0, result.stderr
    assert "13/13 PASS source=packs" in result.stdout
    for source in (PACKS / "examples").glob("*.json"):
        assert f"PASS {source.stem}@1 " in result.stdout
        VALIDATOR.validate(json.loads(source.read_bytes()))


def test_green_red_green_read_only(tmp_path):
    path = tmp_path / RIDE.name
    raw = RIDE.read_bytes()
    path.write_bytes(raw)
    assert cli(path).returncode == 0
    bad = raw.replace(b'"20","15"', b'"20","20"')
    path.write_bytes(bad)
    result = cli(path, "--json")
    assert result.returncode == 1
    (failure,) = json.loads(result.stdout)["results"]
    assert failure["code"] == "E_EXPECT"
    assert failure["pointer"] == "/expect/after/1"
    assert failure["declared"] == "20" and failure["computed"] == "15"
    assert path.read_bytes() == bad
    path.write_bytes(raw)
    assert cli(path).returncode == 0


@pytest.mark.parametrize(
    "name,path,value",
    [
        ("ride.home", "", []),
        ("ride.home", "extra", "x"),
        ("ride.home", "title", None),
        ("ride.home", "schema", True),
        ("ride.home", "schema", 2),
        ("ride.home", "rev", 10001),
        ("ride.home", "id", "Ride.Home"),
        ("ride.home", "split", "exam"),
        ("ride.home", "facts.outHours", True),
        ("ride.home", "facts.backKmh", 0),
        ("ride.home", "source.url", "x"),
        ("ride.home", "source.origin", "private"),
        ("ride.home", "expect.after", ["20", "15", "30"]),
        ("ride.home", "expect.before", ["1/0", "20"]),
        ("ride.home", "profile", "rate.pool.v1"),
        ("ride.home", "profile", "rate.necessity.v1"),
        ("books.blue", "profile", "prob.swap.v1"),
        ("books.blue", "facts.total", 99),
        ("books.blue", "facts.blueBefore", 10),
        ("logic.badge", "profile", "logic.only.v1"),
        ("logic.badge", "expect.after", ["false", "true"]),
        ("logic.badge", "expect.after", [0, 1]),
    ],
)
def test_structural_rejections_agree_with_draft(tmp_path, capsys, name, path, value):
    filename = name + ".json"
    data = json.loads((PACKS / "examples" / filename).read_bytes())
    if path:
        *parents, key = path.split(".")
        obj = data
        for parent in parents:
            obj = obj[parent]
        if value is None:
            del obj[key]
        else:
            obj[key] = value
    else:
        data = value
    assert not VALIDATOR.is_valid(data)
    file = tmp_path / filename
    file.write_text(json.dumps(data), encoding="utf-8")
    assert main(["check", str(file), "--json"]) == 1
    (row,) = json.loads(capsys.readouterr().out)["results"]
    assert row["code"] == ("E_PROFILE" if path == "profile" else "E_SCHEMA")
    assert row["pointer"].startswith("/" + path.replace(".", "/") if path else "")


@pytest.mark.parametrize(
    "name,section,key,value,code",
    [
        ("ride.home", "expect", "after", ["20", "20"], "E_EXPECT"),
        ("ride.home", "facts", "backKmh", 30, "E_DOMAIN"),
        ("books.blue", "facts", "blueAfter", 99, "E_DOMAIN"),
        ("books.blue", "facts", "both", 19, "E_DOMAIN"),
        ("books.blue", "expect", "after", ["4/5", "8/40"], "E_CANON"),
        ("logic.badge", "facts", "event", "wore a badge", "E_DOMAIN"),
    ],
)
def test_schema_valid_semantic_rejections(tmp_path, name, section, key, value, code):
    path = tmp_path / f"{name}.json"
    data = json.loads((PACKS / "examples" / path.name).read_bytes())
    data[section][key] = value
    VALIDATOR.validate(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    result = cli(path, "--json")
    assert result.returncode == 1 and code in result.stdout


@pytest.mark.parametrize(
    "invalid",
    [
        b"\xef\xbb\xbf" + RIDE.read_bytes(),
        b"\xff",
        b'{"a":1,"a":2}',
        RIDE.read_bytes().replace(b'"outKmh":30', b'"outKmh":30.0'),
        RIDE.read_bytes().replace(b'"outKmh":30', b'"outKmh":3e1'),
        b'{"x":NaN}',
        b'{"x":-Infinity}',
        b"[" * 13 + b"]" * 13,
        b" " * 65537,
    ],
)
def test_invalid_json_or_limits(tmp_path, capsys, invalid):
    path = tmp_path / RIDE.name
    path.write_bytes(invalid)
    assert main(["check", str(path)]) == 1
    assert "E_JSON" in capsys.readouterr().out


@pytest.mark.parametrize(
    "title",
    [
        " leading",
        "trailing ",
        "hidden\x00text",
        "bad\ud800",
        "e\u0301",
        "a\u202eb",
        "../private",
        "/etc/example",
        "C:\\fixtures\\example",
        "folder/file.pdf",
        "https://example.org",
        "javascript:alert(1)",
        "<script>anything</script>",
        "答案是 15",
        "Answer: 15",
    ],
)
def test_plain_text_and_overt_spoilers(tmp_path, title):
    path = tmp_path / RIDE.name
    path.write_text(json.dumps({**json.loads(RIDE.read_bytes()), "title": title}), encoding="utf-8")
    assert main(["check", str(path)]) == 1


def test_directory_never_silently_skips_errors(tmp_path):
    assert cli(tmp_path / "missing.json").returncode == 2
    assert cli(tmp_path).returncode == 2
    (tmp_path / "other.id.json").write_bytes(RIDE.read_bytes())
    (tmp_path / RIDE.name).write_bytes(RIDE.read_bytes())
    result = cli(tmp_path, "--json")
    assert result.returncode == 1
    duplicate, good = json.loads(result.stdout)["results"]
    assert duplicate["pointer"] == "/id" and good["id"] == "ride.home"
    (tmp_path / "a.link.json").symlink_to(RIDE)
    result = cli(tmp_path, "--json")
    assert result.returncode == 2
    rows = json.loads(result.stdout)["results"]
    assert [r["file"] for r in rows] == ["a.link.json", "other.id.json", "ride.home.json"]
    assert [r["ok"] for r in rows] == [False, False, True]
    for i in range(254):
        (tmp_path / f"{i}.json").touch()
    assert cli(tmp_path).returncode == 2


def test_oracle_error_has_priority(monkeypatch, capsys):
    profile = PROFILES["trip.home.v1"]

    def wrong(*args):
        return replace(profile.calculate(*args), derived={})

    monkeypatch.setitem(PROFILES, "trip.home.v1", replace(profile, calculate=wrong))
    assert main(["check", "--json"]) == 2
    assert "E_ORACLE" in capsys.readouterr().out


def test_lexical_errors_keep_nested_json_pointer(tmp_path):
    path = tmp_path / RIDE.name
    for replacement in (b'"outKmh":30.0', b'"outKmh":30,"outKmh":30'):
        path.write_bytes(RIDE.read_bytes().replace(b'"outKmh":30', replacement))
        result = cli(path, "--json")
        assert result.returncode == 1
        (row,) = json.loads(result.stdout)["results"]
        assert row["code"] == "E_JSON" and row["pointer"] == "/facts/outKmh"


def test_cli_rejects_linked_ancestors(tmp_path):
    link = tmp_path / "alias"
    link.symlink_to(PACKS, target_is_directory=True)
    for path in (link, link / "examples", link / "examples" / RIDE.name):
        result = cli(path, "--json")
        assert result.returncode == 2
        assert json.loads(result.stdout)["results"][0]["code"] == "E_IO"


def test_system_temp_alias_only_accepted_as_an_ancestor(tmp_path, monkeypatch, capsys):
    physical = tmp_path / "private" / "var"
    draft = physical / "folders" / "draft"
    draft.mkdir(parents=True)
    (physical / RIDE.name).write_bytes(RIDE.read_bytes())
    (draft / RIDE.name).write_bytes(RIDE.read_bytes())
    alias = tmp_path / "var"
    alias.symlink_to(Path("private/var"), target_is_directory=True)
    monkeypatch.setattr(pack, "_SYSTEM_ALIASES", {alias: physical}, raising=False)
    via_alias = alias / "folders" / "draft"
    assert main(["check", str(via_alias)]) == 0
    assert "1/1 PASS source=path" in capsys.readouterr().out
    assert main(["check", str(via_alias / RIDE.name)]) == 0
    assert main(["check", str(alias)]) == 2
    link = draft / "linked.json"
    link.symlink_to(RIDE)
    assert main(["check", str(via_alias / link.name)]) == 2
    assert main(["check", str(via_alias)]) == 2
    alias.unlink()
    alias.symlink_to(PACKS, target_is_directory=True)
    assert main(["check", str(alias / "examples")]) == 2


def test_draft_directory_does_not_register_a_builtin(tmp_path):
    draft = tmp_path / "ride.ferry.json"
    data = {**json.loads(RIDE.read_bytes()), "id": draft.stem}
    draft.write_text(json.dumps(data), encoding="utf-8")
    result = cli(tmp_path, "--json")
    assert result.returncode == 0 and json.loads(result.stdout)["results"][0]["id"] == draft.stem
    builtins = cli("--json")
    assert builtins.returncode == 0 and draft.stem not in builtins.stdout


def test_directory_rejects_links_even_without_a_json_suffix(tmp_path):
    (tmp_path / RIDE.name).write_bytes(RIDE.read_bytes())
    (tmp_path / "other").symlink_to(PACKS, target_is_directory=True)
    result = cli(tmp_path, "--json")
    assert result.returncode == 2
    assert json.loads(result.stdout)["results"][0]["code"] == "E_IO"


def test_legacy_console_preserves_content_and_io_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    path = tmp_path / RIDE.name
    data = json.loads(RIDE.read_bytes())
    data["未知"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    bad = cli(path)
    assert bad.returncode == 1 and not bad.stderr
    assert r"E_SCHEMA /\u672a\u77e5" in bad.stdout
    missing = cli(tmp_path / "缺失.json")
    assert missing.returncode == 2 and not missing.stderr
    assert r"\u7f3a\u5931.json E_IO" in missing.stdout
