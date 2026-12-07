"""Hard validation for the packaged Next.js runtime tree.

The full Learner Studio wheel is useless when ``deeptutor_web`` is only its
tracked ``__init__.py`` placeholder.  These checks are shared by the wheel
build hook, release staging, and smoke validation so an empty or machine-local
frontend cannot slip through one layer and fail later for a user.
"""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZipFile

# The exact files are a smokeable contract for the standalone server.  The
# HTML check is deliberately behavioral as well: route output layouts have
# changed across Next.js releases, so at least one prerendered application HTML
# page must exist while the studio route itself must have a server asset.
REQUIRED_PACKAGE_FILES = (
    "server.js",
    "package.json",
    "public/learner-studio-32.png",
    ".next/BUILD_ID",
    ".next/required-server-files.json",
    ".next/routes-manifest.json",
    ".next/prerender-manifest.json",
    ".next/server/server-reference-manifest.json",
)
REQUIRED_PACKAGE_DIRS = (
    ".next/server",
    ".next/static",
    "node_modules/next",
)
STUDIO_SERVER_ASSETS = (
    ".next/server/app/studio.html",
    ".next/server/app/studio/page.js",
    ".next/server/app/studio.js",
)
APP_PATHS_MANIFEST = ".next/server/app-paths-manifest.json"
REQUIRED_APP_ROUTES = frozenset(
    (
        "/studio",
        "/studio/setup",
        "/courses",
        "/courses/[courseId]",
        "/chat",
        "/chat/[sessionId]",
        "/tasks",
        "/tasks/[taskId]",
        "/learning/practice",
        "/learning/today",
        "/study-desk/[libraryId]",
        "/settings",
        "/settings/[section]",
    )
)


def _core_route_errors(manifest: bytes, asset_present: Callable[[str], bool]) -> list[str]:
    try:
        routes = json.loads(manifest)
    except (ValueError, UnicodeDecodeError):
        routes = None
    if not isinstance(routes, dict):
        return [f"{APP_PATHS_MANIFEST}: expected a Next.js route manifest"]

    seen = set()
    errors = []
    for key, module in routes.items():
        if not key.startswith("/") or not key.endswith("/page"):
            continue
        parts = key.strip("/").split("/")[:-1]
        route = "/" + "/".join(p for p in parts if not (p.startswith("(") and p.endswith(")")))
        if route not in REQUIRED_APP_ROUTES:
            continue
        seen.add(route)
        # Next app routes map to the matching file, including any route groups.
        if module != f"app{key}.js" or not asset_present(f".next/server/{module}"):
            errors.append(f"{route}: compiled page module is missing, empty or mismatched")
    errors.extend(
        f"{route}: missing from {APP_PATHS_MANIFEST}"
        for route in sorted(REQUIRED_APP_ROUTES - seen)
    )
    return errors


_ALLOWED_USER_PATH_PLACEHOLDERS = {
    "foo",
    "me",
    "myusername",
    "name",
    "user",
    "username",
    "web_user",
    "you",
}
_LOCAL_HOME_PATH = re.compile(
    rb"(?<![\w/.-])(?:/Users/|/home/|[A-Za-z]:[/\\][Uu]sers[/\\])([A-Za-z0-9._-]+)"
)
_ENCODED_USERS_ROOTS = (
    b"%2FUsers%2F",
    b"%2fUsers%2f",
    b"%252FUsers%252F",
    b"%252fUsers%252f",
)


def _has_files(directory: Path) -> bool:
    return directory.is_dir() and any(path.is_file() for path in directory.rglob("*"))


def local_path_residue(data: bytes) -> bool:
    """Return whether bytes contain a non-placeholder machine-home path."""

    for match in _LOCAL_HOME_PATH.finditer(data):
        username = match.group(1).decode("ascii", errors="ignore").lower()
        if username not in _ALLOWED_USER_PATH_PLACEHOLDERS:
            return True
    lowered = data.lower()
    for encoded in _ENCODED_USERS_ROOTS:
        start = 0
        while (index := lowered.find(encoded.lower(), start)) != -1:
            tail = data[index + len(encoded) : index + len(encoded) + 128]
            user_match = re.match(rb"([A-Za-z0-9._-]+)", tail)
            username = (
                user_match.group(1).decode("ascii", errors="ignore").lower() if user_match else ""
            )
            if username not in _ALLOWED_USER_PATH_PLACEHOLDERS:
                return True
            start = index + 1
    return False


def _scan_tree_local_paths(package_dir: Path) -> list[str]:
    violations: list[str] = []
    for path in package_dir.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(package_dir).as_posix()
        if path.name == ".env" or path.name.startswith(".env."):
            violations.append(f"{relative}: environment files must not be packaged")
        try:
            data = path.read_bytes()
        except OSError:
            violations.append(f"{relative}: unreadable packaged file")
            continue
        if local_path_residue(data):
            violations.append(f"{relative}: local absolute-path residue remains")
    return violations


def validate_web_package_tree(package_dir: Path) -> list[str]:
    """Return structural/privacy violations in a prepared ``deeptutor_web`` tree."""

    violations: list[str] = []
    if not package_dir.is_dir():
        return ["deeptutor_web/: packaged frontend directory is missing"]

    for relative in REQUIRED_PACKAGE_FILES:
        if not (package_dir / relative).is_file():
            violations.append(f"{relative}: required standalone runtime asset is missing")
    for relative in REQUIRED_PACKAGE_DIRS:
        if not _has_files(package_dir / relative):
            violations.append(f"{relative}: required runtime directory is missing or empty")

    manifest = package_dir / APP_PATHS_MANIFEST

    def asset_present(relative: str) -> bool:
        path = package_dir / relative
        return path.is_file() and path.stat().st_size > 0

    violations.extend(
        _core_route_errors(manifest.read_bytes() if manifest.is_file() else b"", asset_present)
    )

    static_root = package_dir / ".next" / "static"
    if static_root.is_dir() and not any(
        path.is_file() and path.suffix == ".js" for path in static_root.rglob("*")
    ):
        violations.append(".next/static: no JavaScript client assets were packaged")

    server_app = package_dir / ".next" / "server" / "app"
    html_pages = (
        sorted(path for path in server_app.rglob("*.html") if path.is_file())
        if server_app.is_dir()
        else []
    )
    if not html_pages:
        violations.append(".next/server/app: no prerendered HTML page assets were packaged")
    if not any((package_dir / relative).is_file() for relative in STUDIO_SERVER_ASSETS):
        violations.append(".next/server/app/studio: Learner Studio route server asset is missing")

    for path in package_dir.rglob("*"):
        if path.is_symlink():
            violations.append(
                f"{path.relative_to(package_dir).as_posix()}: symlink must not be packaged"
            )

    violations.extend(_scan_tree_local_paths(package_dir))
    return violations


def _scan_zip_member(archive: ZipFile, member: str) -> bool:
    """Stream one member, retaining enough overlap for short path tokens."""

    carry = b""
    with archive.open(member) as stream:
        while chunk := stream.read(1024 * 1024):
            data = carry + chunk
            if local_path_residue(data):
                return True
            carry = data[-4096:]
    return False


def validate_web_package_wheel(wheel: Path) -> list[str]:
    """Return violations in the ``deeptutor_web`` payload of a built wheel."""

    try:
        with ZipFile(wheel) as archive:
            names = set(archive.namelist())
            prefix = "deeptutor_web/"
            violations: list[str] = []
            for relative in REQUIRED_PACKAGE_FILES:
                if prefix + relative not in names:
                    violations.append(
                        f"{relative}: required standalone runtime asset is missing from the wheel"
                    )
            for relative in REQUIRED_PACKAGE_DIRS:
                directory = prefix + relative.rstrip("/") + "/"
                if not any(name.startswith(directory) and name != directory for name in names):
                    violations.append(
                        f"{relative}: required runtime directory is missing or empty in the wheel"
                    )

            manifest_name = prefix + APP_PATHS_MANIFEST
            violations.extend(
                _core_route_errors(
                    archive.read(manifest_name) if manifest_name in names else b"",
                    lambda relative: (
                        prefix + relative in names
                        and archive.getinfo(prefix + relative).file_size > 0
                    ),
                )
            )

            static_prefix = prefix + ".next/static/"
            if not any(
                name.startswith(static_prefix) and name.endswith(".js") and not name.endswith("/")
                for name in names
            ):
                violations.append(
                    ".next/static: no JavaScript client assets were packaged in the wheel"
                )
            app_prefix = prefix + ".next/server/app/"
            if not any(
                name.startswith(app_prefix) and name.endswith(".html") and not name.endswith("/")
                for name in names
            ):
                violations.append(
                    ".next/server/app: no prerendered HTML page assets were packaged in the wheel"
                )
            if not any(prefix + relative in names for relative in STUDIO_SERVER_ASSETS):
                violations.append(
                    ".next/server/app/studio: Learner Studio route server asset is missing from the wheel"
                )

            info_by_name = {info.filename: info for info in archive.infolist()}
            for name in sorted(names):
                if not name.startswith(prefix) or name.endswith("/"):
                    continue
                if name == prefix + "corresponding-source.tar.gz":
                    # The AGPL source archive is compressed and is governed by the
                    # source receipt/secret scan; this validator owns the frontend runtime.
                    continue
                info = info_by_name[name]
                relative = name[len(prefix) :]
                if info.create_system == 3 and stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                    violations.append(f"{relative}: symlink must not be packaged")
                    continue
                try:
                    if _scan_zip_member(archive, name):
                        violations.append(
                            f"{relative}: local absolute-path residue remains in the wheel"
                        )
                except (OSError, RuntimeError, BadZipFile):
                    violations.append(f"{relative}: unreadable file in the wheel")
            return violations
    except (OSError, BadZipFile) as exc:
        return [f"wheel: unreadable or invalid archive ({exc})"]


def format_validation_failure(errors: list[str], *, artifact: str) -> str:
    """Build a clear bilingual failure for CLI/build output."""

    details = "\n".join(f"- {error}" for error in errors[:40])
    if len(errors) > 40:
        details += f"\n- ... and {len(errors) - 40} more violation(s)"
    return (
        f"Learner Studio frontend asset validation failed for {artifact}.\n"
        "Learner Studio 前端资源校验失败：打包资源不完整或不安全。\n"
        f"{details}\n"
        "Build the frontend and run `python scripts/prepare_web_package.py` before building the wheel.\n"
        "请先构建前端并运行 `python scripts/prepare_web_package.py`，然后再构建 wheel。"
    )


def assert_valid_web_package_tree(package_dir: Path, *, artifact: str = "deeptutor_web") -> None:
    errors = validate_web_package_tree(package_dir)
    if errors:
        raise SystemExit(format_validation_failure(errors, artifact=artifact))


def assert_valid_web_package_wheel(wheel: Path) -> None:
    errors = validate_web_package_wheel(wheel)
    if errors:
        raise SystemExit(format_validation_failure(errors, artifact=str(wheel)))


__all__ = [
    "REQUIRED_PACKAGE_DIRS",
    "REQUIRED_PACKAGE_FILES",
    "STUDIO_SERVER_ASSETS",
    "assert_valid_web_package_tree",
    "assert_valid_web_package_wheel",
    "format_validation_failure",
    "local_path_residue",
    "validate_web_package_tree",
    "validate_web_package_wheel",
]
