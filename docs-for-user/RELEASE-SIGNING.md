# First-release signing runbook

**Maintainer-only operational runbook; not student documentation.** It applies to the first public release of `https://github.com/Platato-DA/learner-studio`. Keep private key material out of the repository, issues, pull requests, workflow logs, artifacts, release notes and screenshots.

## 1. Generate the Ed25519 updater key locally

On a maintainer machine with the pinned Tauri CLI, run:

```sh
cargo tauri signer generate
```

Use a password if your release policy requires one. Treat the generated private key as a secret from the moment it appears. Copy it directly into the GitHub repository secret named below; do not save it anywhere else. Remove local copies and clear clipboard/terminal exposure where practical. The public key is not secret.

If the private key is ever committed, printed in a log, attached to an artifact or otherwise exposed, treat it as compromised and rotate it before publishing.

## 2. Configure the GitHub repository

In the repository's Actions secrets and variables settings:

**Repository secrets**

- `TAURI_SIGNING_PRIVATE_KEY`: the exact private key contents.
- `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`: optional; only the key password, when the key is encrypted.

**Repository variables**

- `TAURI_UPDATER_ENABLED=true`
- `TAURI_UPDATER_PUBKEY=<the generated public key>`
- `TAURI_UPDATER_MIRROR_ENDPOINTS`: optional comma-separated HTTPS `latest.json` mirror endpoints.

The release workflow prepends the default endpoint `https://github.com/Platato-DA/learner-studio/releases/latest/download/latest.json`; mirror endpoints are fallback endpoints, not substitutes for the public key. Never place the private key or its password in a variable.

## 3. Enable publication guardrails

Before making or keeping the repository public, enable the GitHub/OpenSSF baseline:

- secret scanning;
- push protection for secrets;
- private vulnerability reporting;
- protection for `main`, including required review/status checks appropriate for release and blocks on force pushes and deletion.

Do not bypass push protection for updater key material.

## 4. Tag and inspect the draft release

1. Confirm the release commit and required checks are green, with updater signing enabled.
2. Tag and push the release commit as `v0.9.0-beta.1`. The desktop draft-release workflow for that tag builds both platform packages, assembles the merged updater manifest, and creates a **draft** release; a manual dispatch must also run on that tag ref.
3. Inspect the draft before publishing. It must contain the final assets for both desktop platforms:
   - macOS Apple Silicon: `Learner-Studio-0.9.0b1-macos-arm64.app.tar.gz`, `Learner-Studio-0.9.0b1-macos-arm64.dmg`, `install-desktop-macos.sh`, their `.sha256` sidecars, and `Learner-Studio-0.9.0b1-macos-arm64.app.tar.gz.sig`;
   - Windows x64: `Learner-Studio-0.9.0b1-windows-x64-setup.exe`, `Learner-Studio-0.9.0b1-windows-x64-portable.zip`, their `.sha256` sidecars, and `Learner-Studio-0.9.0b1-windows-x64-setup.exe.sig`;
   - the merged updater manifest `latest.json`.
4. Inspect the attached `latest.json` before publication:
   - `version` is `0.9.0-beta.1`;
   - `platforms` contains exactly the intended `darwin-aarch64` and `windows-x86_64` entries;
   - each download URL is the HTTPS release URL under `https://github.com/Platato-DA/learner-studio/releases/latest/download/` and names the final asset exactly;
   - each signature is present and belongs to the signed artifact/version;
   - the file contains no private key, password or local path.
5. Recheck asset checksums against the `.sha256` sidecars. If any asset, signature, URL or checksum is wrong, keep the draft unpublished and rebuild or re-sign through the release pipeline; do not edit around a failed signature.
6. When publishing the draft, keep **Set as the latest release** selected and never select **Set as a pre-release**. GitHub does not serve pre-releases through `/releases/latest/download/latest.json`; selecting pre-release makes the updater endpoint return 404 even when every asset is correct.

Publish the draft only after every check passes. The updater becomes usable only when the final assets and merged `latest.json` are available from the published release.
