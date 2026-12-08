# Install the Learner Studio desktop app

The offline desktop package is the primary installation path for students. It is published for **Apple Silicon macOS** and **Windows x64** on [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases). Learner Studio `0.9.0b1` bundles Python 3.12, Node.js 22.23.1, the backend, the web interface and third-party license notices, so installation does not require a source checkout or package manager. The app is local-first and contacts no model unless you configure one.

## macOS (Apple Silicon)

Recommended installation:

1. Download `install-desktop-macos.sh`, `Learner-Studio-0.9.0b1-macos-arm64.app.tar.gz`, and their `.sha256` sidecars into the same folder.
2. In that folder, check the sidecar checksums and run the installer:

```sh
shasum -a 256 -c install-desktop-macos.sh.sha256
shasum -a 256 -c Learner-Studio-0.9.0b1-macos-arm64.app.tar.gz.sha256
chmod +x install-desktop-macos.sh
./install-desktop-macos.sh
```

The installer verifies the matching archive SHA-256, checks the ad-hoc signature, and installs `Learner Studio.app` without `sudo`. It uses `/Applications` when writable and otherwise `~/Applications`; use `--install-dir PATH` to choose another location. Because the app is extracted locally from a tar archive rather than downloaded as a quarantined `.app`, it does not receive macOS's `com.apple.quarantine` attribute and normally opens without a Gatekeeper prompt. If you intentionally reinstall over an existing app, pass `--overwrite`; study data is stored outside the app.

Alternative: open `Learner-Studio-0.9.0b1-macos-arm64.dmg` and drag `Learner Studio.app` into `Applications`. If macOS warns because the beta is ad-hoc signed rather than notarized, open **System Settings → Privacy & Security → Open Anyway** once after checking the `.dmg` checksum.

## Windows (x64)

Use `Learner-Studio-0.9.0b1-windows-x64-setup.exe`. Check the published `.sha256` sidecar before running it; in PowerShell, `(Get-FileHash .\Learner-Studio-0.9.0b1-windows-x64-setup.exe).Hash` prints the local digest. The NSIS installer installs for the current user and carries the Microsoft Edge WebView2 evergreen bootstrapper. If WebView2 is absent, that bootstrapper downloads the system component during setup; Learner Studio's own runtime remains bundled in the package.

If the beta artifact is unsigned, SmartScreen may show a publisher warning. Choose **More info → Run anyway** only after checking the checksum.

`Learner-Studio-0.9.0b1-windows-x64-portable.zip` is the no-installer variant. Extract it, then run `Learner Studio\learner-studio.exe`. Keep the adjacent `runtime` directory with the executable.

## Built-in in-place updater

Signed desktop builds include a one-click updater. When an update is offered and you confirm it, the app:

- checks configured HTTPS update endpoints in order, so a mirror can serve as failover;
- accepts only a version newer than the running app and verifies the Ed25519-signed update package and version;
- stops the local Learner Studio runtime before overwriting the same installation, then restarts the app.

Study data is not inside the app bundle or installer directory. The update preserves the existing per-user data home and does not create a duplicate Learner Studio app. If a build reports that no official update source is configured, download the current release manually instead. The terminal installation does not use this desktop updater.

## Validation status

macOS offline installation and in-place upgrade have passed real-machine acceptance on Apple Silicon. Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; this is not Windows real-machine acceptance. Linux is not a supported desktop target in this beta.

## Data location and removal

The desktop app stores study data in the per-user Learner Studio data home (`~/Library/Application Support/Learner Studio` on macOS, `%APPDATA%\Learner Studio` on Windows). Uninstalling or replacing the app does not delete that data. Remove it manually only when you no longer need the study library.

## Advanced alternatives

The terminal fast installer supports only Apple Silicon macOS; see [macOS installation](INSTALL-MACOS.md). Source development is documented in [Contributing](../CONTRIBUTING.md). Neither is the primary student installation path.
