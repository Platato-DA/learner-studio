"""Check public Study Packs without loading the application or a model."""

import argparse
import json
from pathlib import Path
import stat

from deeptutor.services.reasoning_labs.contracts import ErrorCode, PackError
from deeptutor.services.reasoning_labs.pack import (
    check_builtin_pack,
    check_pack,
    checked_mode,
    list_builtin_packs,
    read_pack_file,
    resource_root,
)


def _inputs(path: Path) -> list[Path]:
    if not stat.S_ISDIR(checked_mode(path)):
        return [path]
    files = []
    for entry in path.iterdir():
        if entry.suffix.lower() == ".json":
            files.append(entry)
            if len(files) > 256:
                raise OSError("more than 256 JSON files")
        elif entry.is_symlink():
            raise OSError("symbolic links are not accepted")
    if not files:
        raise OSError("no JSON files in directory")
    return sorted(files, key=lambda p: p.name)


def _check(path: Path | None) -> tuple[dict, int]:
    results = []
    status = 0
    inputs: list[tuple[str, int | Path]]
    if path is None:
        try:
            source = resource_root().name
        except OSError:
            source = "unavailable"  # Per-file checks report the resource error below.
        inputs = [(name + ".json", rev) for name, rev in list_builtin_packs()]
    else:
        source = "path"
        try:
            inputs = [(item.name, item) for item in _inputs(path)]
        except OSError as exc:
            inputs = []
            status = 2
            results.append(
                {
                    "file": path.name,
                    "ok": False,
                    "code": "E_IO",
                    "message": exc.strerror or str(exc),
                }
            )

    for name, item in inputs:
        try:
            if isinstance(item, Path):
                run = check_pack(read_pack_file(item), filename=name)
            else:
                run = check_builtin_pack(name.removesuffix(".json"), item)
            case = run.case
            results.append(
                {
                    "file": name,
                    "ok": True,
                    "id": case.id,
                    "rev": case.rev,
                    "profile": case.profile,
                    "digest": case.digest,
                    "before": run.before,
                    "after": run.after,
                    "oracle": run.oracle,
                    "visibility": "question-only",
                }
            )
        except PackError as exc:
            status = max(status, 2 if exc.code == ErrorCode.E_ORACLE else 1)
            results.append(
                {
                    "file": name,
                    "ok": False,
                    "code": exc.code,
                    "pointer": exc.pointer,
                    "message": exc.message,
                    **exc.details,
                }
            )
        except OSError as exc:
            status = 2
            results.append(
                {"file": name, "ok": False, "code": "E_IO", "message": exc.strerror or str(exc)}
            )
    return {"source": source, "results": results, "passed": sum(r["ok"] for r in results)}, status


def _print_line(line: str) -> None:
    try:
        print(line)
    except UnicodeEncodeError as exc:
        # Preserve filenames and JSON pointers even on legacy Windows pipes.
        print(line.encode(exc.encoding, errors="backslashreplace").decode(exc.encoding))


def _print_report(report: dict) -> None:
    for row in report["results"]:
        label = f"{row['id']}@{row['rev']}" if "id" in row else row["file"]
        if row["ok"]:
            before, after = (json.dumps(row[k], separators=(",", ":")) for k in ("before", "after"))
            _print_line(
                f"PASS {label} before={before} after={after} check={row['oracle']} "
                f"visibility={row['visibility']} sha256={row['digest']}"
            )
        else:
            details = " ".join(
                f"{k}={json.dumps(row[k])}" for k in ("declared", "computed") if k in row
            )
            _print_line(
                f"FAIL {label} {row['code']} {row.get('pointer', '')} {row['message']} {details}".rstrip()
            )
    print(f"{report['passed']}/{len(report['results'])} PASS source={report['source']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deeptutor.packs", description=__doc__)
    parser.add_argument("command", choices=["check"])
    parser.add_argument("path", nargs="?", type=Path, metavar="file-or-dir")
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    report, status = _check(args.path)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        _print_report(report)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
