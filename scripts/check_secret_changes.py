"""Scan changes, or audit a release's Git history and built wheel locally."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

from detect_secrets.core.scan import scan_file
from detect_secrets.settings import transient_settings

BASELINE_FILE = Path(".secrets.baseline")
PRIVACY_ALLOWLIST = Path("scripts/release-privacy-allowlist.json")
VERIFICATION_FILTER = "detect_secrets.filters.common.is_ignored_due_to_verification_policies"
GIT_NO_REPLACE = ["git", "--no-replace-objects"]

HOME_PATH = re.compile(
    r"(?<![\w/.-])(?:/Users/|/home/|(?i:[a-z]:[/\\]users[/\\]))"
    r"([\w.-]+)(?=[/\\]|[\s\"'`),:;\]}]|$)"
)
MACHINE_TEMP = re.compile(r"/(?:private/)?var/folders/[a-z0-9]{2}/[a-z0-9_]{12,}/", re.IGNORECASE)
EMAIL = re.compile(
    r"(?<![\w.+-])[a-z0-9][a-z0-9_.+%-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.I
)
PLACEHOLDER_USERS = {"foo", "me", "myusername", "name", "user", "username", "web_user", "you"}
CONTEXT_ESCAPES = re.compile(r"\\(?:u00|x)(2f|5c|40|2e|3a)", re.I)
OPAQUE_SUFFIXES = {
    ".pdf",
    ".zip",
    ".whl",
    ".jar",
    ".docx",
    ".pptx",
    ".xlsx",
    ".odt",
    ".ods",
    ".odp",
    ".epub",
    ".tar",
    ".gz",
    ".tgz",
    ".bz2",
    ".tbz2",
    ".xz",
    ".txz",
    ".7z",
    ".rar",
    ".svgz",
}
OPAQUE_HEADERS = (
    b"%PDF-",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"7z\xbc\xaf\x27\x1c",
    b"Rar!",
    b"!<arch>\n",
)
SOURCE_MEMBER = "deeptutor_web/corresponding-source.tar.gz"
WEBPACK_CHUNK_MAP = re.compile(r"^deeptutor_web/\.next/static/chunks/webpack-[a-f0-9]{16}\.js$")
WEBPACK_CONTENT_CHUNK = re.compile(
    r"^(deeptutor_web/\.next/static/chunks/(?:[a-f0-9]+|app/.+/(?:page|layout)))"
    r"[.-][a-f0-9]{16}\.js$"
)


def git(*args: str) -> bytes:
    return subprocess.check_output([*GIT_NO_REPLACE, *args], stderr=subprocess.DEVNULL)


def scan(path: Path) -> dict[tuple[str, str], int]:
    return {(match.type, match.secret_hash): match.line_number for match in scan_file(str(path))}


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.lower().encode("utf-8")).hexdigest()


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


def hex_data_fingerprints(values) -> set[tuple[str, str]]:
    return {
        ("Hex High Entropy String", hashlib.sha1(value.encode("ascii")).hexdigest())
        for value in values
        if re.fullmatch(r"[a-f0-9]{16,64}", value)
    }


def privacy_fingerprints(document: str) -> set[tuple[str, str]]:
    """Recognize the fingerprint fields in the review ledger itself."""
    payload = json.loads(document)
    return hex_data_fingerprints(
        [
            payload.get("commit_identity_sha256", ""),
            *payload.get("opaque_fixtures", {}).values(),
            *(digest for matches in payload["identity"].values() for _, digest in matches),
        ]
    )


def filtered_settings(baseline: dict):
    filters = [row for row in baseline["filters_used"] if row["path"] != VERIFICATION_FILTER]
    return transient_settings({"plugins_used": baseline["plugins_used"], "filters_used": filters})


def baseline_results(baseline: dict) -> dict:
    return {
        name: {(row["type"], row["hashed_secret"]) for row in rows if row.get("is_secret") is False}
        for name, rows in baseline["results"].items()
    }


def main(base: str) -> int:
    baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
    ignored = baseline_results(baseline)
    paths = git("diff", "--name-only", "--no-renames", "-z", base, "--")
    paths += git("ls-files", "--others", "--exclude-standard", "-z")
    candidates = sorted({name for name in paths.decode().split("\0") if name})
    found = 0
    with (
        filtered_settings(baseline) as settings,
        TemporaryDirectory(prefix="studio-secret-scan-") as old,
    ):
        settings.disable_filters(VERIFICATION_FILTER)
        for name in candidates:
            path = Path(name)
            if path == BASELINE_FILE or path.is_symlink() or not path.is_file():
                continue
            current = scan(path)
            unreviewed = current.keys() - ignored.get(name, set())
            if path == PRIVACY_ALLOWLIST:
                unreviewed -= privacy_fingerprints(path.read_text(encoding="utf-8"))
            if not unreviewed:
                continue
            try:
                original = git("show", f"{base}:{name}")
            except subprocess.CalledProcessError:
                before = {}
            else:
                saved = Path(old) / path.name
                saved.write_bytes(original)
                before = scan(saved)
            new_findings = unreviewed - before.keys()
            if not new_findings:
                continue
            safe_name = report_path(name, sensitive_path_categories(Path(old), name))
            for key in sorted(new_findings):
                print(f"{safe_name}:{current[key]} ({key[0]})")
                found += 1
    print(f"Secret scan: {found} new matches across {len(candidates)} changed paths.")
    return int(found > 0)


def decode_context(source: str) -> str:
    # Allow raw, JSON/JS escapes and percent-encoding, including double escapes.
    for _ in range(3):
        source = unquote(source)
        source = CONTEXT_ESCAPES.sub(lambda match: chr(int(match[1], 16)), source)
        source = source.replace("\\/", "/").replace("\\\\", "\\")
    return source


def scan_metadata(temporary: Path, source: str) -> dict[tuple[str, str], int]:
    detector_input = temporary / "release-metadata.txt"
    detector_input.write_text(source, encoding="utf-8")
    findings = scan(detector_input)
    decoded = decode_context(source)
    if decoded != source:
        detector_input.write_text(decoded, encoding="utf-8")
        findings.update(scan(detector_input))
    return findings


def identity_issues(source: str):
    """Find contact addresses and machine paths with their original line numbers."""
    decoded = decode_context(source)
    for pattern, category in (
        (HOME_PATH, "personal home path"),
        (MACHINE_TEMP, "machine temporary path"),
        (EMAIL, "email address"),
    ):
        for match in pattern.finditer(decoded):
            value = match[0]
            if pattern is HOME_PATH and match[1].lower() in PLACEHOLDER_USERS:
                continue
            if pattern is EMAIL:
                domain = value.rsplit("@", 1)[1].lower()
                if domain in {"example.com", "example.org", "example.net"} or domain.endswith(
                    (".test", ".invalid", ".example")
                ):
                    continue
                if domain == "users.noreply.github.com" or value.lower() == "noreply@github.com":
                    continue
                if re.fullmatch(r"user@[0-9]+\.service", value, re.I):
                    continue
                if re.fullmatch(r".+@[23]x\.(?:png|jpe?g|webp|avif|ico)", value, re.I):
                    continue
            yield (
                category,
                fingerprint(value.replace("\\", "/")),
                decoded.count("\n", 0, match.start()) + 1,
            )


def sensitive_path_categories(temporary: Path, name: str) -> set[str]:
    categories = {category for category, _, _ in identity_issues(name)}
    for part in PurePosixPath(name).parts:
        if "%" in part or "\\" in part:
            categories.update(category for category, _, _ in identity_issues(part))
    categories.update(category for category, _ in scan_metadata(temporary, name))
    return categories


def report_path(name: str, categories: set[str]) -> str:
    if categories:
        return "<sensitive path>"
    return name.replace("\n", "\\n").replace("\r", "\\r")


def is_forbidden_env(name: str, *, allow_example: bool = False) -> bool:
    if allow_example and name == ".env.example":
        return False
    return any(part.lower().startswith(".env") for part in PurePosixPath(name).parts)


def text_content(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if b"\0" not in data:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    if len(data) % 2:
        return None
    # A recognizable ASCII run in otherwise printable UTF-16 also covers files
    # written in another language that contain a machine path or token.
    for encoding, offset in (("utf-16-le", 1), ("utf-16-be", 0)):
        if b"\0" * 8 not in data[offset::2]:
            continue
        try:
            decoded = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if re.search(r"[\t\r\n -~]{8}", decoded) and not re.search(
            r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]", decoded
        ):
            return decoded
    return None


def opaque_format(name: str, data: bytes) -> bool:
    return (
        PurePosixPath(name).suffix.lower() in OPAQUE_SUFFIXES
        or data.startswith(OPAQUE_HEADERS)
        or data[257:262] == b"ustar"
    )


def tree_entries(revision: str) -> dict[str, tuple[str, str]]:
    files = {}
    for entry in git("ls-tree", "--full-tree", "-r", "-z", revision).split(b"\0"):
        if entry:
            header, path = entry.split(b"\t", 1)
            mode, _, oid = header.decode("ascii").split()
            files[path.decode("utf-8")] = (mode, oid)
    return files


@contextmanager
def git_blobs():
    with subprocess.Popen(
        [*GIT_NO_REPLACE, "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:

        def read(oid: str) -> bytes:
            process.stdin.write(oid.encode("ascii") + b"\n")
            process.stdin.flush()
            header = process.stdout.readline().split()
            if len(header) != 3 or header[1] not in (b"blob", b"commit"):
                raise ValueError("Incomplete Git blob or commit data.")
            data = process.stdout.read(int(header[2]))
            if len(data) != int(header[2]) or process.stdout.read(1) != b"\n":
                raise ValueError("Incomplete Git object.")
            return data

        try:
            yield read
        finally:
            process.stdin.close()


class ReleaseAudit:
    def __init__(self, temporary: Path, baseline: dict, approvals: dict):
        self.temporary = temporary
        self.credential_approvals = baseline_results(baseline)
        self.identity_approvals = approvals.get("identity", {})
        self.opaque_fixtures = approvals.get("opaque_fixtures", {})
        self.path_findings: dict[str, set[str]] = {}
        self.chunk_credentials = {}
        self.chunk_identities = {}
        # A rebuilt chunk can have a different content hash. Match reviewed
        # values only within the same webpack chunk ID and the same detector.
        for source_name, detections in self.credential_approvals.items():
            if matched := WEBPACK_CONTENT_CHUNK.fullmatch(source_name):
                self.chunk_credentials.setdefault(matched[1], set()).update(detections)
        for source_name, detections in self.identity_approvals.items():
            if matched := WEBPACK_CONTENT_CHUNK.fullmatch(source_name):
                self.chunk_identities.setdefault(matched[1], set()).update(map(tuple, detections))
        self.issues = Counter()
        self.counts = Counter()

    def path_categories(self, name: str) -> set[str]:
        if name not in self.path_findings:
            self.path_findings[name] = sensitive_path_categories(self.temporary, name)
        return self.path_findings[name]

    def issue(self, stage: str, name: str, category: str, line: int = 0) -> None:
        self.issues[(stage, category)] += 1
        # A filename can itself contain the value under review.
        safe_name = report_path(name, self.path_categories(name))
        print(f"{stage} {safe_name}:{line} ({category})")

    def scan_path(self, stage: str, name: str, *, allow_example: bool = False) -> None:
        for category in sorted(self.path_categories(name)):
            self.issue(stage, name, category)
        if is_forbidden_env(name, allow_example=allow_example):
            self.issue(stage, name, "forbidden environment file or directory")

    def scan_text(self, stage: str, name: str, source: str) -> None:
        approved = {tuple(row) for row in self.identity_approvals.get(name, [])}
        if matched := WEBPACK_CONTENT_CHUNK.fullmatch(name):
            approved |= self.chunk_identities.get(matched[1], set())
        for category, digest, line in set(identity_issues(source)):
            if (category, digest) not in approved:
                self.issue(stage, name, category, line)

    def scan_file(self, stage: str, name: str, data: bytes, data_fields=()) -> None:
        self.counts[stage] += 1
        # Nested archives and PDFs are opaque except for explicitly reviewed
        # fixture bytes. Never recursively expand arbitrary package members.
        if name in self.opaque_fixtures or opaque_format(name, data):
            if hashlib.sha256(data).hexdigest() != self.opaque_fixtures.get(name):
                self.issue(stage, name, "unreviewed archive or PDF")
            else:
                self.counts["reviewed_opaque_fixtures"] += 1
            return
        source = text_content(data)
        if source is None:
            return
        self.scan_text(stage, name, source)
        if name == BASELINE_FILE.as_posix():
            return
        detector_input = self.temporary / PurePosixPath(name).name
        detector_input.write_text(source, encoding="utf-8")
        approved = self.credential_approvals.get(name, set()) | hex_data_fingerprints(data_fields)
        if matched := WEBPACK_CONTENT_CHUNK.fullmatch(name):
            approved |= self.chunk_credentials.get(matched[1], set())
        if name == PRIVACY_ALLOWLIST.as_posix():
            approved |= privacy_fingerprints(source)
        for finding, line in scan(detector_input).items():
            if finding not in approved:
                self.issue(stage, name, finding[0], line)

    def history(self, revision: str) -> tuple[str, dict]:
        if git("rev-parse", "--is-shallow-repository") == b"true\n":
            raise ValueError("Shallow Git history is incomplete.")
        head = git("rev-parse", revision).decode("ascii").strip()
        commits = git("rev-list", head).decode("ascii").splitlines()
        self.counts["commits"] = len(commits)
        seen = set()
        current_entries = tree_entries(head)
        with git_blobs() as read:
            for commit in commits:
                raw_commit = read(commit).decode("utf-8", errors="replace")
                headers, _, message = raw_commit.partition("\n\n")
                for role in ("author", "committer"):
                    row = next(
                        (line for line in headers.splitlines() if line.startswith(f"{role} ")), ""
                    )
                    identity = re.fullmatch(r"\w+ (.+ <[^>]+>) \d+ [+-]\d+", row)
                    if not identity:
                        self.issue("history", commit, f"invalid Git {role} metadata")
                        continue
                    self.scan_text("history", commit, identity[1])
                    for (category, _), line in scan_metadata(self.temporary, identity[1]).items():
                        self.issue("history", commit, category, line)
                self.scan_text("history", commit, message)
                for (category, _), line in scan_metadata(self.temporary, message).items():
                    self.issue("history", commit, category, line)
                stage = "tracked" if commit == head else "history"
                entries = current_entries if commit == head else tree_entries(commit)
                for name, (mode, oid) in entries.items():
                    if (name, oid) in seen:
                        continue
                    seen.add((name, oid))
                    regular_file = mode in {"100644", "100755"}
                    self.scan_path(stage, name, allow_example=regular_file)
                    if not regular_file:
                        self.issue(stage, name, "unexpected Git file type")
                    else:
                        self.scan_file(stage, name, read(oid))
        return head, current_entries

    def wheel(self, path: Path, head: str, tree: dict[str, tuple[str, str]]) -> None:
        with ZipFile(path) as archive:
            names = archive.namelist()
            source = archive.read(SOURCE_MEMBER)
            receipt_path = "deeptutor_web/corresponding-source.json"
            receipt = json.loads(archive.read(receipt_path))
            source_values = (
                head,
                git("rev-parse", f"{head}^{{tree}}").decode().strip(),
                hashlib.sha256(source).hexdigest(),
            )
            if (receipt["commit"], receipt["tree"]) != source_values[:2]:
                self.issue("source", receipt_path, "Git identity mismatch")
            if receipt["sha256"] != source_values[2]:
                self.issue("source", "corresponding-source.tar.gz", "source digest mismatch")
            chunk_hashes = {
                digest
                for name in names
                if name.startswith("deeptutor_web/.next/static/")
                for digest in re.findall(r"(?<=[/.-])[a-f0-9]{16}(?=\.)", name)
            }
            for name in names:
                normalized = PurePosixPath(name)
                if normalized.is_absolute() or ".." in normalized.parts or "\\" in name:
                    self.issue("wheel", "<unsafe path>", "unsafe archive member")
                    continue
                self.scan_path("wheel", name)
                if name.endswith("/") or name == SOURCE_MEMBER:
                    continue
                data = archive.read(name)
                tracked = (
                    name.removeprefix("deeptutor_web/")
                    if name.startswith("deeptutor_web/public/")
                    else name
                )
                if tracked != name:
                    tracked = f"web/{tracked}"
                if ".dist-info/licenses/" in name:
                    tracked = name.split(".dist-info/licenses/", 1)[1]
                if tracked in tree and git_blob_id(data) == tree[tracked][1]:
                    self.counts["wheel_exact_tracked"] += 1
                    self.counts["wheel"] += 1
                    continue
                if name.startswith(("deeptutor/", "deeptutor_cli/")) and name.endswith(".py"):
                    self.issue("wheel", name, "Python module differs from corresponding source")
                data_fields = ()
                if name == receipt_path:
                    data_fields = source_values
                elif WEBPACK_CHUNK_MAP.fullmatch(name):
                    data_fields = chunk_hashes.intersection(
                        re.findall(r'(?:\d+:|===)"([a-f0-9]{16})"', data.decode("utf-8"))
                    )
                self.scan_file("wheel", name, data, data_fields)
            expected_python = {
                name
                for name in tree
                if name.startswith(("deeptutor/", "deeptutor_cli/")) and name.endswith(".py")
            }
            for missing in sorted(expected_python.difference(names)):
                self.issue("wheel", missing, "Python module missing from wheel")
            self.source_archive(source, tree, f"learner-studio-{receipt['version']}")

    def source_archive(self, source: bytes, tree: dict[str, tuple[str, str]], prefix: str) -> None:
        seen = set()
        with tarfile.open(fileobj=io.BytesIO(source), mode="r:gz") as archive:
            for member in archive:
                parts = PurePosixPath(member.name).parts
                if not parts or parts[0] != prefix or ".." in parts or "\\" in member.name:
                    self.issue("source", "<unexpected path>", "unexpected source member")
                    continue
                if len(parts) == 1 and member.isdir():
                    continue
                relative = PurePosixPath(*parts[1:]).as_posix()
                self.scan_path("source", relative, allow_example=member.isfile())
                if member.isdir():
                    continue
                if not member.isfile() or relative in seen or relative not in tree:
                    self.issue("source", relative, "unexpected source member")
                    continue
                seen.add(relative)
                data = archive.extractfile(member).read()
                # The whole Git tree was already scanned. Prove this file is that exact blob.
                mode = "100755" if member.mode & 0o111 else "100644"
                if (mode, git_blob_id(data)) != tree[relative]:
                    self.issue("source", relative, "different from tracked source")
            for missing in sorted(tree.keys() - seen):
                self.issue("source", missing, "missing tracked source")
        self.counts["source"] = len(seen)


def audit_release(revision: str, wheel: Path | None) -> int:
    baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
    approvals = json.loads(PRIVACY_ALLOWLIST.read_text(encoding="utf-8"))
    try:
        with (
            filtered_settings(baseline) as settings,
            TemporaryDirectory(prefix="studio-release-scan-") as temporary,
        ):
            settings.disable_filters(VERIFICATION_FILTER)
            audit = ReleaseAudit(Path(temporary), baseline, approvals)
            head, tree = audit.history(revision)
            if wheel is not None:
                audit.wheel(wheel, head, tree)
    except (
        subprocess.CalledProcessError,
        ValueError,
        OSError,
        KeyError,
        BadZipFile,
        tarfile.TarError,
    ):
        print(
            "Release privacy scan could not verify complete Git or archive data.", file=sys.stderr
        )
        return 1
    print(
        f"Release privacy scan: counts={dict(audit.counts)}, findings={sum(audit.issues.values())}."
    )
    return int(bool(audit.issues))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", help="Base commit for changed-credential scan.")
    parser.add_argument(
        "--release", nargs="?", const="HEAD", help="Audit the full history of this revision."
    )
    parser.add_argument(
        "--wheel", type=Path, help="Also audit this built wheel and its embedded source."
    )
    args = parser.parse_args()
    if args.release is not None and args.base is None:
        raise SystemExit(audit_release(args.release, args.wheel))
    if args.release is not None or args.wheel is not None:
        parser.error("Choose a base commit or --release [REV] [--wheel PATH].")
    base = args.base
    if base is None:
        try:
            base = git("merge-base", "HEAD", "main").decode("ascii").strip()
        except subprocess.CalledProcessError:
            parser.error("Choose a base commit or --release [REV] [--wheel PATH].")
    raise SystemExit(main(base))
