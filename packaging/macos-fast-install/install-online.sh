#!/bin/bash
# Install the verified Apple Silicon application in a new environment, then activate it.
set -euo pipefail
umask 077

version=0.9.0b3
wheel="learner_studio-${version}-py3-none-any.whl"
lock=macos-arm64-py312-core.lock.txt
# Binary and interpreter versions used by the macOS installer.
node_version=22.23.1
uv_version=0.12.4
python_version=3.12.13
node_sha=ef28d8fab2c0e4314522d4bb1b7173270aa3937e93b92cb7de79c112ac1fa953
uv_sha=99a913b606194867b43086404412c1afe079547fee72ecfb6af7e7b0dd54b0c6
index=https://pypi.org/simple
assets="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
script_path="$assets/$(basename -- "${BASH_SOURCE[0]}")"
assets_option=''
mirror=''

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mirror)
      [[ "${2:-}" == tuna ]] || { echo 'Use --mirror tuna for the Tsinghua mirror.' >&2; exit 2; }
      mirror=tuna
      shift 2
      ;;
    --assets)
      [[ -n "${2:-}" ]] || { echo 'Give the verified download directory after --assets.' >&2; exit 2; }
      assets_option="$2"
      shift 2
      ;;
    -h|--help)
      echo 'Usage: bash install-online.sh [--mirror tuna] [--assets downloaded-files-directory]'
      exit 0
      ;;
    *) echo 'Unknown option. Run bash install-online.sh --help.' >&2; exit 2 ;;
  esac
done

# Print the effective options once. Resolve both paths from the original
# invocation so the command can be pasted into a Terminal in any directory.
printf -v retry_command '/bin/bash %q' "$script_path"
if [[ -n "$assets_option" ]]; then
  if ! assets="$(cd -- "$assets_option" 2>/dev/null && pwd -P)"; then
    echo 'Could not open the verified download directory. Check the --assets path and try again.' >&2
    exit 2
  fi
  printf -v retry_command '%s --assets %q' "$retry_command" "$assets"
fi
if [[ "$mirror" == tuna ]]; then
  index=https://pypi.tuna.tsinghua.edu.cn/simple
  retry_command="$retry_command --mirror tuna"
fi

if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo 'This installer supports Apple Silicon Macs in a native arm64 Terminal.' >&2
  exit 2
fi

install_root="${LEARNER_STUDIO_INSTALL_DIR:-$HOME/.learner-studio-install}"
staging=''
scratch="$(mktemp -d "${TMPDIR:-/tmp}/learner-studio-install.XXXXXXXX")"
cleanup() {
  if [[ -n "$staging" && "$(readlink "$install_root/current" 2>/dev/null || true)" != "$staging" ]]; then
    rm -rf -- "$staging"
  fi
  rm -rf -- "$scratch"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

verify_hash() {
  local file="$1" expected="$2" actual
  actual="$(shasum -a 256 < "$file")"
  [[ "${actual%% *}" == "$expected" ]]
}

for asset in "$wheel" "$lock"; do
  if ! cp -- "$assets/$asset" "$scratch/$asset" ||
     ! read -r expected named extra < "$assets/$asset.sha256" ||
     [[ ! "$expected" =~ ^[0-9a-f]{64}$ || "$named" != "$asset" || -n "$extra" ]] ||
     ! verify_hash "$scratch/$asset" "$expected"; then
    echo "SHA-256 verification failed for $asset. Replace it and its sidecar with the trusted candidate files." >&2
    exit 2
  fi
  echo "$asset: SHA-256 OK"
done

echo 'Downloading and verifying dependencies. This usually takes about 4-6 minutes; keep this window open.'

download_failed() {
  printf '%s Check your connection. Copy the next line to retry.\n%s\n' "$1" "$retry_command" >&2
  if [[ "${2:-}" == mirror-advice && -z "$mirror" ]]; then
    printf 'Or copy the next line to use the Tsinghua mirror for Python dependencies.\n%s --mirror tuna\n' \
      "$retry_command" >&2
  fi
  exit 2
}

fetch_binary() {
  local url="$1" expected="$2" member="$3" destination="$4"
  local archive="$scratch/${url##*/}"
  if ! curl -q --fail --silent --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 20 --max-time 300 --output "$archive" "$url" 2>/dev/null; then
    download_failed "Download of ${url##*/} did not finish."
  fi
  if ! verify_hash "$archive" "$expected"; then
    echo "SHA-256 verification failed for ${url##*/}. Try again with a trusted connection." >&2
    exit 2
  fi
  tar -xOf "$archive" "$member" > "$destination"
  chmod 755 "$destination"
}

node_archive="node-v${node_version}-darwin-arm64"
fetch_binary "https://nodejs.org/dist/v${node_version}/$node_archive.tar.gz" \
  "$node_sha" "$node_archive/bin/node" "$scratch/node"
uv_archive=uv-aarch64-apple-darwin
fetch_binary "https://releases.astral.sh/github/uv/releases/download/${uv_version}/$uv_archive.tar.gz" \
  "$uv_sha" "$uv_archive/uv" "$scratch/uv"

mkdir -p -- "$install_root/versions"
install_root="$(cd -- "$install_root" && pwd -P)"
staging="$(mktemp -d "$install_root/versions/$version.XXXXXXXX")"
run_uv() {
  # Use only the chosen index and installation-local cache/interpreter paths.
  /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    UV_CACHE_DIR="$install_root/cache" UV_PYTHON_INSTALL_DIR="$install_root/python" \
    "$scratch/uv" --no-config "$@"
}

uv_download_failed() {
  printf 'uv exited with status %s.\n' "$1" >&2
  # A failed download may include signed URLs, credentials and local paths.
  # Only print recognized causes and package pins from the verified lock.
  tail -n 32 "$scratch/uv-network.log" | LC_ALL=C awk '
    function report(cause) {
      if (!seen[cause]++) print "  " cause
    }
    FILENAME != "-" {
      if ($1 ~ /^[A-Za-z0-9_.-]+==[A-Za-z0-9.+!_-]+$/) pinned[tolower($1)] = 1
      next
    }
    {
      line = tolower($0)
      if (line ~ /failed to (download|install|build)/ && match(line, /[a-z0-9_.-]+==[a-z0-9.+!_-]+/)) {
        package_pin = substr(line, RSTART, RLENGTH)
        if (package_pin in pinned) report(package_pin)
      }
      if (match(line, /(http(\/[0-9.]+)? |http status( (client|server) error)? [(]?|status code[: ]+)[45][0-9][0-9]/))
        report("HTTP " substr(line, RSTART + RLENGTH - 3, 3))
      if (match(line, /operation timed out|connection timed out|timed out|unexpected eof/) ||
          match(line, /dns error|failed to lookup address|connection refused|connection reset|network is unreachable/) ||
          match(line, /invalid peer certificate|certificate verify failed|unknownissuer/) ||
          match(line, /no space left on device|disk quota exceeded|permission denied/) ||
          match(line, /hash mismatch|does not match the expected hash|no matching distribution|no solution found/))
        report(substr(line, RSTART, RLENGTH))
      if (match(line, /os error [0-9][0-9]?[0-9]?|request failed after [0-9][0-9]? retries/))
        report(substr(line, RSTART, RLENGTH))
    }
  ' "$scratch/$lock" - >&2 || true
  download_failed "$2" "${3:-}"
}

run_uv venv --managed-python --python "$python_version" "$staging" >"$scratch/uv-network.log" 2>&1 ||
  uv_download_failed "$?" 'Python runtime download did not finish.'
cat "$scratch/uv-network.log"
python="$staging/bin/python"
run_uv pip install --python "$python" --default-index "$index" --require-hashes --only-binary :all: -r "$scratch/$lock" >"$scratch/uv-network.log" 2>&1 ||
  uv_download_failed "$?" 'Dependency installation did not finish.' mirror-advice
cat "$scratch/uv-network.log"
run_uv pip install --python "$python" --offline --no-deps "$scratch/$wheel"
run_uv pip check --python "$python"
mv -- "$scratch/node" "$staging/bin/node"
mv -- "$scratch/uv" "$staging/bin/uv"
"$staging/bin/node" --version
"$staging/bin/learner-studio" --help >/dev/null

# Activate only after all checks pass. An interrupted or failed retry leaves
# the previous target, environment and user data available.
ln -s "$staging" "$staging/.current"
"$python" -I -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' \
  "$staging/.current" "$install_root/current"
printf 'Learner Studio %s installed. Start it with:\n  "%s/current/bin/learner-studio" start\n' "$version" "$install_root"
