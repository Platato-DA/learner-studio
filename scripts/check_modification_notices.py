#!/usr/bin/env python3
"""Validate the Apache-2.0 modification index and actual per-file notices."""

import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "MODIFICATIONS.md"
NOTICE = (
    "Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md."
)
STYLES = {
    "hash comment": f"# {NOTICE}",
    "slash comment": f"// {NOTICE}",
    "markdown/html comment": f"<!-- {NOTICE} -->",
    "CSS block comment": f"/* {NOTICE} */",
    "generated TypeScript notice is made reproducible by the generator": f"// {NOTICE}",
}


def git(*arguments: str) -> list[str]:
    return subprocess.check_output(["git", *arguments], cwd=ROOT).decode().split("\0")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upstream",
        help="Also recompute the complete modified set from the named upstream commit.",
    )
    arguments = parser.parse_args()
    report = INDEX.read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([^`]+)` \| ([^|]+) \| ([^|]+) \|$", report, flags=re.MULTILINE)
    errors = []
    indexed = set()
    for path, location, reason in rows:
        if path in indexed:
            errors.append(f"{path}: duplicate index row")
        indexed.add(path)
        relative = Path(path)
        source = ROOT / relative
        if relative.is_absolute() or ".." in relative.parts or not source.is_file():
            errors.append(f"{path}: missing or unsafe source path")
            continue
        if location == "inline source comment":
            lines = source.read_text(encoding="utf-8-sig").splitlines()
            line = 1 if lines and lines[0].startswith("#!") else 0
            if source.suffix == ".md" and lines and lines[0] == "---":
                if "---" in lines[1:]:
                    line = lines.index("---", 1) + 1
            expected = STYLES.get(reason)
            if not expected or len(lines) <= line or lines[line] != expected:
                errors.append(f"{path}: missing actual notice on line {line + 1}")
        else:
            notice = relative.with_name(relative.name + ".modification.md")
            if relative.is_relative_to("web/public"):
                notice = Path("docs/legal/web-public") / notice.relative_to("web/public")
            adjacent = ROOT / notice
            if location != f"`{notice.as_posix()}`" or not adjacent.is_file():
                errors.append(f"{path}: missing modification notice at {notice}")
                continue
            body = adjacent.read_text(encoding="utf-8").splitlines()
            if body[:3] != [f"# Modification notice for `{path}`", "", NOTICE]:
                errors.append(f"{path}: adjacent notice does not identify this file")

    if arguments.upstream:
        modified = set(
            filter(
                None,
                git(
                    "diff",
                    "--no-renames",
                    "--name-only",
                    "--diff-filter=M",
                    "-z",
                    arguments.upstream,
                    "--",
                ),
            )
        )
        errors.extend(f"{path}: missing from the index" for path in sorted(modified - indexed))
        errors.extend(
            f"{path}: not modified relative to upstream" for path in sorted(indexed - modified)
        )

    json_count = shebang_count = 0
    for path in filter(None, git("ls-files", "--cached", "--others", "--exclude-standard", "-z")):
        source = ROOT / path
        if not source.is_file():
            continue  # A tracked deletion awaiting its commit.
        if path.startswith("web/public/") and path.endswith(".modification.md"):
            errors.append(f"{path}: an internal notice would be served by the web app")
        if source.suffix == ".json" or path == ".secrets.baseline":
            json_count += 1
            try:
                json.loads(source.read_bytes())
            except ValueError:
                errors.append(f"{path}: invalid JSON")
        with source.open("rb") as file:
            first, second = file.readline(), file.readline()
        if first.startswith(b"#!"):
            shebang_count += 1
        elif second.startswith(b"#!"):
            errors.append(f"{path}: shebang moved from first line")

    if errors:
        print("\n".join(errors))
    print(
        f"Modification notices: {len(rows)} indexed, {json_count} JSON files, {shebang_count} shebangs, {len(errors)} findings."
    )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
