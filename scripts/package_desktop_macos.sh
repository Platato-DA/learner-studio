#!/usr/bin/env bash
# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
VERSION_LABEL="0.9.0b4"
TAURI_VERSION="0.9.0-beta.4"
UPDATER_PUBKEY=""
RELEASES_URL=""
UPDATER_ENDPOINTS=()
RUNTIME_DIR="$ROOT/dist/runtime/macos-arm64"
OUTPUT_DIR="$ROOT/dist/desktop/macos-arm64"
REBUILD_RUNTIME=0

usage() {
  cat <<'USAGE'
Usage: scripts/package_desktop_macos.sh [options]

Options:
  --runtime-dir PATH       Offline runtime tree (default: dist/runtime/macos-arm64)
  --output-dir PATH        Artifact output directory (default: dist/desktop/macos-arm64)
  --version-label LABEL    Artifact version label (default: 0.9.0b4)
  --tauri-version VERSION  Tauri semver version (default: 0.9.0-beta.4)
  --updater-pubkey KEY     Updater Ed25519 public key (requires --updater-endpoint)
  --updater-endpoint URL   Updater manifest endpoint; repeat for fallback order
  --releases-url URL       Manual releases page URL written into the merged updater config
  --rebuild-runtime        Delete and rebuild the runtime before packaging
  --help                Show this help
USAGE
}

while (($#)); do
  case "$1" in
    --runtime-dir)
      RUNTIME_DIR=${2:?missing path}; shift 2 ;;
    --output-dir)
      OUTPUT_DIR=${2:?missing path}; shift 2 ;;
    --version-label)
      VERSION_LABEL=${2:?missing label}; shift 2 ;;
    --tauri-version)
      TAURI_VERSION=${2:?missing version}; shift 2 ;;
    --updater-pubkey)
      UPDATER_PUBKEY=${2:?missing public key}; shift 2 ;;
    --updater-endpoint)
      UPDATER_ENDPOINTS+=("${2:?missing endpoint}"); shift 2 ;;
    --releases-url)
      RELEASES_URL=${2:?missing url}; shift 2 ;;
    --rebuild-runtime)
      REBUILD_RUNTIME=1; shift ;;
    --help)
      usage; exit 0 ;;
    *)
      echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

fail() {
  echo "error: $*" >&2
  exit 1
}

need_command() {
  command -v "$1" >/dev/null 2>&1 || fail "required command not found: $1"
}

need_command python3
need_command cargo
need_command codesign
need_command hdiutil
need_command tar
need_command grep
need_command shasum
cargo tauri --version >/dev/null 2>&1 || fail "cargo-tauri is required (cargo install tauri-cli --locked)"
[[ $(uname -s) == Darwin ]] || fail "macOS packaging must run on macOS"
[[ $(uname -m) == arm64 ]] || fail "macos-arm64 packaging must run on Apple Silicon"

if [[ -n "$UPDATER_PUBKEY" && ${#UPDATER_ENDPOINTS[@]} -eq 0 ]]; then
  fail "--updater-pubkey requires at least one --updater-endpoint"
fi
if [[ -z "$UPDATER_PUBKEY" && ${#UPDATER_ENDPOINTS[@]} -gt 0 ]]; then
  fail "--updater-endpoint requires --updater-pubkey"
fi

RUNTIME_DIR=$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$RUNTIME_DIR")
OUTPUT_DIR=$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$OUTPUT_DIR")

if [[ $REBUILD_RUNTIME -eq 1 || ! -f "$RUNTIME_DIR/runtime.json" ]]; then
  rm -rf -- "$RUNTIME_DIR"
  python3 "$ROOT/scripts/build_desktop_runtime.py" --output "$RUNTIME_DIR"
fi

python3 - "$RUNTIME_DIR" "$VERSION_LABEL" <<'PY'
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
version = sys.argv[2]
manifest_path = root / "runtime.json"
if not manifest_path.is_file():
    raise SystemExit(f"missing runtime manifest: {manifest_path}")
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
if manifest.get("platform") != "macos-arm64":
    raise SystemExit("runtime manifest is not for macos-arm64")
if manifest.get("app_version") != version:
    raise SystemExit(f"runtime version {manifest.get('app_version')} does not match {version}")
for relative in (
    "python/bin/python3.12",
    "venv/bin/python",
    "venv/bin/node",
    "node/bin/node",
    "node/LICENSE",
):
    if not (root / relative).is_file():
        raise SystemExit(f"runtime is incomplete: missing {relative}")
PY

mkdir -p -- "$OUTPUT_DIR"
TMPDIR_PACKAGE=$(mktemp -d "${TMPDIR:-/tmp}/learner-studio-macos-package.XXXXXX")
cleanup() {
  rm -rf -- "$TMPDIR_PACKAGE"
}
trap cleanup EXIT

MERGE_CONFIG="$TMPDIR_PACKAGE/tauri-merge.json"
python3 - "$TAURI_VERSION" "$MERGE_CONFIG" "$UPDATER_PUBKEY" "$RELEASES_URL" ${UPDATER_ENDPOINTS[@]+"${UPDATER_ENDPOINTS[@]}"} <<'PY'
import json
import sys
from urllib.parse import urlparse

version, output, pubkey, releases_url, *endpoints = sys.argv[1:]
payload = {"version": version}
updater = {}
if endpoints:
    invalid = [url for url in endpoints if urlparse(url).scheme != "https"]
    if invalid:
        raise SystemExit(f"updater endpoints must use https: {invalid[0]}")
    updater["endpoints"] = endpoints
    updater["pubkey"] = pubkey
    updater["requireSignedVersion"] = True
if releases_url:
    if urlparse(releases_url).scheme != "https":
        raise SystemExit("releases URL must use https")
    updater["releasesUrl"] = releases_url
if updater:
    payload["plugins"] = {"updater": updater}
with open(output, "w", encoding="utf-8") as stream:
    json.dump(payload, stream)
PY

REMAP_RUSTFLAGS="--remap-path-prefix=$ROOT=/learner-studio --remap-path-prefix=$HOME=/builder --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo --remap-path-prefix=${RUSTUP_HOME:-$HOME/.rustup}=/rustup --remap-path-prefix=${TMPDIR:-/tmp}=/tmp"
export RUSTFLAGS="${RUSTFLAGS:+$RUSTFLAGS }$REMAP_RUSTFLAGS"

(
  cd "$ROOT/apps/desktop/src-tauri"
  CI=1 cargo tauri build \
    --target aarch64-apple-darwin \
    --bundles app \
    --ci \
    --no-sign \
    --config "$MERGE_CONFIG"
)

APP_SOURCE="$ROOT/apps/desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/macos/Learner Studio.app"
[[ -d "$APP_SOURCE" ]] || fail "Tauri did not produce $APP_SOURCE"
WORK_APP="$TMPDIR_PACKAGE/Learner Studio.app"
rm -rf -- "$WORK_APP"
cp -R -- "$APP_SOURCE" "$WORK_APP"
chmod -R u+w "$WORK_APP"
mkdir -p -- "$WORK_APP/Contents/Resources"
ditto "$RUNTIME_DIR" "$WORK_APP/Contents/Resources/runtime"
[[ -f "$WORK_APP/Contents/Resources/runtime/runtime.json" ]] || fail "the offline runtime was not copied into the app"
[[ -L "$WORK_APP/Contents/Resources/runtime/venv/bin/python" ]] || fail "runtime Python must remain a relative symlink in the app"

sign_count=0
while IFS= read -r -d '' binary; do
  if file -b -- "$binary" | grep -q 'Mach-O'; then
    codesign --force --sign - --timestamp=none "$binary"
    sign_count=$((sign_count + 1))
  fi
done < <(find "$WORK_APP" -type f \( -name '*.dylib' -o -name '*.so' -o -perm +111 \) -print0)
codesign --force --sign - --timestamp=none --entitlements "$ROOT/apps/desktop/src-tauri/entitlements.plist" "$WORK_APP"
codesign --verify --deep --strict --verbose=2 "$WORK_APP"
printf 'ad-hoc signed %d nested Mach-O files plus the app bundle\n' "$sign_count"

python3 - "$WORK_APP" "$ROOT" "$TMPDIR_PACKAGE" <<'PYSCAN'
import os
from pathlib import Path
import sys

app, root, scratch = map(Path, sys.argv[1:])
home = Path.home()
tokens = {
    str(home),
    str(home.resolve()),
    str(root),
    str(scratch),
    "file:///private/",
    "file:///var/folders/",
    "file:///tmp/",
}
username = home.name
if username:
    tokens.update(
        {
            f"/Users/{username}",
            f"/home/{username}",
            f"Users/{username}",
            f"Users\\{username}",
        }
    )
GENERIC_TMP_DIRS = {"", "/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp"}
tmpdir = os.environ.get("TMPDIR", "").rstrip("/")
if tmpdir not in GENERIC_TMP_DIRS:
    tokens.add(tmpdir)
tokens.discard("")
OWN_PACKAGE_PREFIXES = ("deeptutor", "learner_studio")
THIRD_PARTY_NATIVE_SUFFIXES = {".so", ".dylib", ".pyd", ".dll"}


def should_scan(path: Path) -> bool:
    parts = path.parts
    if "site-packages" not in parts:
        return True
    relative = parts[parts.index("site-packages") + 1 :]
    if not relative:
        return True
    top_level = relative[0]
    if top_level.startswith(OWN_PACKAGE_PREFIXES):
        return True
    if len(relative) > 1 and top_level.endswith(".dist-info") and relative[1] == "sboms":
        return False
    return path.suffix.lower() not in THIRD_PARTY_NATIVE_SUFFIXES


hits = []
for path in app.rglob("*"):
    if not path.is_file() or path.is_symlink() or not should_scan(path):
        continue
    data = path.read_bytes()
    for token in tokens:
        if token.encode() in data:
            hits.append(f"{path.relative_to(app)} contains {token}")
if hits:
    raise SystemExit("local path leak in packaged app:\n" + "\n".join(hits[:20]))
print("packaged app local-path scan: 0 findings")
PYSCAN

APP_TAR="$OUTPUT_DIR/Learner-Studio-$VERSION_LABEL-macos-arm64.app.tar.gz"
DMG="$OUTPUT_DIR/Learner-Studio-$VERSION_LABEL-macos-arm64.dmg"
INSTALLER="$OUTPUT_DIR/install-desktop-macos.sh"
rm -f -- "$APP_TAR" "$DMG" "$INSTALLER" "$APP_TAR.sha256" "$DMG.sha256" "$INSTALLER.sha256"

COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs -C "$TMPDIR_PACKAGE" -czf "$APP_TAR" "Learner Studio.app"
ARCHIVE_MEMBERS=$(tar -tzf "$APP_TAR") || fail "could not list application archive members"
[[ -n "$ARCHIVE_MEMBERS" ]] || fail "application archive is empty"
if printf '%s\n' "$ARCHIVE_MEMBERS" | grep -Eq '(^|/)[.]_'; then
  fail "application archive contains AppleDouble metadata entries"
fi
if printf '%s\n' "$ARCHIVE_MEMBERS" | grep -Evq '^Learner Studio[.]app(/|$)'; then
  fail "application archive entries must stay inside Learner Studio.app"
fi
TAR_SHA=$(shasum -a 256 "$APP_TAR" | awk '{print $1}')

DMG_STAGE="$TMPDIR_PACKAGE/dmg-stage"
mkdir -p -- "$DMG_STAGE"
cp -R -- "$WORK_APP" "$DMG_STAGE/Learner Studio.app"
ln -s /Applications "$DMG_STAGE/Applications"
DMG_ATTEMPT=1
while ((DMG_ATTEMPT <= 3)); do
  if hdiutil create -volname "Learner Studio" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG" >/dev/null; then
    break
  fi
  rm -f -- "$DMG"
  if ((DMG_ATTEMPT == 3)); then
    fail "hdiutil create failed after 3 attempts"
  fi
  echo "hdiutil create failed (attempt ${DMG_ATTEMPT}/3); retrying in 5 seconds" >&2
  sleep 5
  DMG_ATTEMPT=$((DMG_ATTEMPT + 1))
done

cat > "$INSTALLER" <<INSTALLER_EOF
#!/usr/bin/env bash
set -Eeuo pipefail

VERSION_LABEL="$VERSION_LABEL"
ARCHIVE_NAME="Learner-Studio-\${VERSION_LABEL}-macos-arm64.app.tar.gz"
EXPECTED_SHA256="$TAR_SHA"
APP_NAME="Learner Studio.app"
INSTALL_DIR=""
ARCHIVE=""
OVERWRITE=0

usage() {
  cat <<'USAGE'
Usage: install-desktop-macos.sh [--archive PATH] [--install-dir PATH] [--overwrite]

Installs Learner Studio without sudo. By default the archive is read from the
same directory as this script. The install directory defaults to /Applications
when writable, otherwise ~/Applications. macOS provenance and Gatekeeper
checks are left intact; the installer verifies the archive digest and the
app's code signature before copying it.
USAGE
}

while ((\$#)); do
  case "\$1" in
    --archive)
      ARCHIVE=\${2:?missing path}; shift 2 ;;
    --install-dir)
      INSTALL_DIR=\${2:?missing path}; shift 2 ;;
    --overwrite)
      OVERWRITE=1; shift ;;
    --help)
      usage; exit 0 ;;
    *)
      echo "unknown argument: \$1" >&2; usage >&2; exit 2 ;;
  esac
done

umask 077
SCRIPT_DIR=\$(cd -- "\$(dirname -- "\${BASH_SOURCE[0]}")" && pwd)
ARCHIVE=\${ARCHIVE:-"\$SCRIPT_DIR/\$ARCHIVE_NAME"}
[[ -f "\$ARCHIVE" ]] || { echo "error: archive not found: \$ARCHIVE" >&2; exit 1; }

if [[ -z "\$INSTALL_DIR" ]]; then
  if [[ -w /Applications ]]; then
    INSTALL_DIR=/Applications
  else
    INSTALL_DIR="\$HOME/Applications"
  fi
fi
mkdir -p -- "\$INSTALL_DIR"
[[ -w "\$INSTALL_DIR" ]] || { echo "error: install directory is not writable: \$INSTALL_DIR" >&2; exit 1; }

ACTUAL_SHA=\$(shasum -a 256 "\$ARCHIVE" | awk '{print \$1}')
[[ "\$ACTUAL_SHA" == "\$EXPECTED_SHA256" ]] || {
  echo "error: SHA-256 mismatch for \$ARCHIVE" >&2
  echo "expected: \$EXPECTED_SHA256" >&2
  echo "actual:   \$ACTUAL_SHA" >&2
  exit 1
}

TARGET="\$INSTALL_DIR/\$APP_NAME"
if [[ -e "\$TARGET" && \$OVERWRITE -ne 1 ]]; then
  echo "error: \$TARGET already exists; pass --overwrite to replace it" >&2
  exit 1
fi

STAGE=\$(mktemp -d "\$INSTALL_DIR/.learner-studio-install.XXXXXX")
cleanup() {
  rm -rf -- "\$STAGE"
}
trap cleanup EXIT

tar -xzf "\$ARCHIVE" -C "\$STAGE"
[[ -d "\$STAGE/\$APP_NAME/Contents" ]] || { echo "error: archive does not contain \$APP_NAME" >&2; exit 1; }
if command -v codesign >/dev/null 2>&1; then
  codesign --verify --deep --strict "\$STAGE/\$APP_NAME" || {
    echo "error: extracted app failed code-signature verification" >&2
    exit 1
  }
fi
if [[ -e "\$TARGET" ]]; then
  rm -rf -- "\$TARGET"
fi
mv -- "\$STAGE/\$APP_NAME" "\$TARGET"
echo "Installed Learner Studio at \$TARGET"
echo "SHA-256 verified: \$ACTUAL_SHA"
INSTALLER_EOF
chmod 700 "$INSTALLER"

write_sha() {
  local path=$1
  (cd -- "$(dirname -- "$path")" && shasum -a 256 "$(basename -- "$path")") > "$path.sha256"
}
write_sha "$APP_TAR"
write_sha "$DMG"
write_sha "$INSTALLER"

printf 'artifacts written to %s\n' "$OUTPUT_DIR"
ls -lh -- "$APP_TAR" "$DMG" "$INSTALLER" "$APP_TAR.sha256" "$DMG.sha256" "$INSTALLER.sha256"
