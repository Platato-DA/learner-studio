# Install the Learner Studio desktop app

[简体中文](#安装-learner-studio-桌面应用)

The offline desktop package is the primary installation path for students. It is published for **Apple Silicon macOS** and **Windows x64** on [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases/latest). Learner Studio `0.9.0b3` bundles Python 3.12, Node.js 22.23.1, the backend, the web interface and third-party license notices, so installation does not require a source checkout or package manager. The app is local-first and contacts no model unless you configure one.

## Signature status in this beta

Transparency first: the macOS app is currently **ad-hoc signed**; Learner Studio has not yet purchased an Apple Developer ID certificate or notarized the beta. Windows installers and portable packages currently do **not** carry an Authenticode publisher signature; after the open-source launch the project plans to apply for the free SignPath Foundation program. Always verify the SHA-256 sidecar before approving the operating-system warning.

## macOS (Apple Silicon)

Choose one installation route:

- **Finder:** download `Learner-Studio-0.9.0b3-macos-arm64.dmg` and `Learner-Studio-0.9.0b3-macos-arm64.dmg.sha256`, then open the DMG and drag `Learner Studio.app` into `Applications`.
- **Terminal installer:** download `install-desktop-macos.sh`, `Learner-Studio-0.9.0b3-macos-arm64.app.tar.gz`, and both `.sha256` sidecars into the same folder.

Verify the files before opening or installing:

```sh
shasum -a 256 -c Learner-Studio-0.9.0b3-macos-arm64.dmg.sha256
# or, for the terminal route:
shasum -a 256 -c install-desktop-macos.sh.sha256
shasum -a 256 -c Learner-Studio-0.9.0b3-macos-arm64.app.tar.gz.sha256
chmod +x install-desktop-macos.sh
./install-desktop-macos.sh
```

The terminal installer verifies the embedded archive SHA-256, runs `codesign --verify --deep --strict`, and installs without `sudo`. It uses `/Applications` when writable and otherwise `~/Applications`; use `--install-dir PATH` for another location and `--overwrite` only when intentionally replacing an existing app. It does not remove macOS quarantine or provenance attributes.

Because the beta is not notarized, macOS may warn on first open. After the digest matches, use the normal **System Settings → Privacy & Security → Open Anyway** flow. Do not run `xattr` commands to strip quarantine.

## Windows (x64)

Download `Learner-Studio-0.9.0b3-windows-x64-setup.exe` and its `.sha256` sidecar. In PowerShell, run `(Get-FileHash .\Learner-Studio-0.9.0b3-windows-x64-setup.exe).Hash` and compare it with the published sidecar before setup. The NSIS installer installs for the current user and carries the Microsoft Edge WebView2 evergreen bootstrapper. If WebView2 is absent, that bootstrapper downloads the system component during setup; Learner Studio's own runtime remains bundled.

Because the beta artifact is not Authenticode-signed, SmartScreen may show a publisher warning. Choose **More info → Run anyway** only after the checksum matches.

`Learner-Studio-0.9.0b3-windows-x64-portable.zip` is the no-installer variant. Verify it, extract it, then run `Learner Studio\learner-studio.exe`. Keep the adjacent `runtime` directory with the executable.

## Built-in in-place updater

Signed desktop builds include a one-click updater. It checks configured HTTPS update endpoints in order, accepts only a newer version, verifies the Ed25519-signed update package and version, stops the local runtime before replacing the same installation, then restarts. Study data is outside the app bundle and is preserved. If a build reports that no official update source is configured, download the current release manually instead.

## Validation status and data location

macOS offline installation and in-place upgrade have passed real-machine acceptance on Apple Silicon. Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; this is not Windows real-machine acceptance. Linux is not a supported desktop target in this beta.

The desktop app stores study data in the per-user Learner Studio data home (`~/Library/Application Support/Learner Studio` on macOS, `%APPDATA%\Learner Studio` on Windows). Uninstalling or replacing the app does not delete that data. Remove it manually only when you no longer need the study library.

Source development is documented in [Contributing](../CONTRIBUTING.md) and is not the primary student installation path.

---

## 安装 Learner Studio 桌面应用

离线桌面包是学生的主要安装路径，已在 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases/latest) 为 **Apple Silicon macOS** 与 **Windows x64** 发布。Learner Studio `0.9.0b3` 自带 Python 3.12、Node.js 22.23.1、后端、网页界面和第三方许可声明，安装不需要源码仓或包管理器。应用默认本地优先；只有你主动配置模型时才会连接模型服务。

### 当前 Beta 签名状态

先透明说明：macOS 应用当前采用 **ad-hoc 签名**；本项目尚未购买 Apple Developer ID 证书，也未对 Beta 进行 Apple 公证。Windows 安装器与便携包当前**未**附加 Authenticode 发布者签名；公开开源后计划申请免费的 SignPath Foundation 项目。批准系统警告前，请务必核对 SHA-256 校验文件。

### macOS（Apple Silicon）

任选一种安装方式：

- **访达：**下载 `Learner-Studio-0.9.0b3-macos-arm64.dmg` 与 `Learner-Studio-0.9.0b3-macos-arm64.dmg.sha256`，打开 DMG 并把 `Learner Studio.app` 拖入「应用程序」。
- **终端安装器：**把 `install-desktop-macos.sh`、`Learner-Studio-0.9.0b3-macos-arm64.app.tar.gz` 以及两个 `.sha256` 校验文件下载到同一目录。

打开或安装前先核验：

```sh
shasum -a 256 -c Learner-Studio-0.9.0b3-macos-arm64.dmg.sha256
# 终端安装方式：
shasum -a 256 -c install-desktop-macos.sh.sha256
shasum -a 256 -c Learner-Studio-0.9.0b3-macos-arm64.app.tar.gz.sha256
chmod +x install-desktop-macos.sh
./install-desktop-macos.sh
```

终端安装器会核验内嵌归档 SHA-256、执行 `codesign --verify --deep --strict`，无需 `sudo`。`/Applications` 可写时安装到该目录，否则安装到 `~/Applications`；可用 `--install-dir PATH` 指定位置，只有明确替换现有应用时才使用 `--overwrite`。安装器不会删除 macOS 隔离或来源属性。

由于 Beta 尚未公证，首次打开时 macOS 可能提示。核对摘要一致后，请使用系统正常的「系统设置 → 隐私与安全性 → 仍要打开」流程。不要运行 `xattr` 命令删除隔离属性。

### Windows（x64）

下载 `Learner-Studio-0.9.0b3-windows-x64-setup.exe` 及对应 `.sha256` 校验文件。在 PowerShell 中执行 `(Get-FileHash .\Learner-Studio-0.9.0b3-windows-x64-setup.exe).Hash`，并与发布的校验值核对后再安装。NSIS 安装器为当前用户安装，并携带 Microsoft Edge WebView2 evergreen bootstrapper；缺少 WebView2 时，该引导程序会在安装期间下载系统组件，Learner Studio 自身运行时仍已随包内置。

由于 Beta 制品未附加 Authenticode 签名，SmartScreen 可能显示发布者警告。只有校验值一致后，才选择「更多信息 → 仍要运行」。

`Learner-Studio-0.9.0b3-windows-x64-portable.zip` 是免安装便携版。校验后解压，运行 `Learner Studio\learner-studio.exe`；请保持相邻的 `runtime` 目录与可执行文件在一起。

### 内置原地更新器

签名桌面版包含一键更新器。它会按顺序检查配置的 HTTPS 更新端点，只接受更新版本，验证 Ed25519 签名更新包与签名版本，替换同一安装位置前停止本地运行时，完成后重启。学习数据不在应用包内，会被保留。如果某个构建报告未配置官方更新源，请改为手动下载当前 Release。

### 验证状态与数据位置

macOS 离线安装与原地升级已在 Apple Silicon 实机验收。Windows x64 支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表 Windows 实机验收。本 Beta 不支持 Linux 桌面目标。

桌面应用把学习数据保存在每用户 Learner Studio 数据目录（macOS 为 `~/Library/Application Support/Learner Studio`，Windows 为 `%APPDATA%\Learner Studio`）。卸载或替换应用不会删除这些数据；只有不再需要学习资料库时才手动删除。

源码开发见[贡献指南](../CONTRIBUTING.md)，它不是学生的主要安装路径。
