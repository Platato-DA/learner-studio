# Install Learner Studio on macOS

[简体中文](#macos-安装指南) · [Desktop installation](INSTALL-DESKTOP.md) · [Quick start](QUICKSTART.md)

This public Beta is distributed to macOS students as an **Apple Silicon offline desktop package**, not as a Release-published terminal installer. The Release page does not provide `install-online.sh`, a Python wheel, `macos-arm64-py312-core.lock.txt`, or `RELEASE-COORDINATES.md`; links using those names are outdated.

## Install the desktop app

1. Open [the latest Learner Studio Release](https://github.com/Platato-DA/learner-studio/releases/latest).
2. For normal installation, download `Learner-Studio-0.9.0b2-macos-arm64.dmg` and `Learner-Studio-0.9.0b2-macos-arm64.dmg.sha256`. For a verified terminal installation instead, download `install-desktop-macos.sh`, `Learner-Studio-0.9.0b2-macos-arm64.app.tar.gz`, and both `.sha256` sidecars.
3. Verify the digest before opening or installing, for example `shasum -a 256 -c Learner-Studio-0.9.0b2-macos-arm64.dmg.sha256` in the download folder.
4. Follow the platform-specific signature and first-open instructions in [Desktop installation](INSTALL-DESKTOP.md). The current beta uses an ad-hoc macOS signature and is not Apple-notarized; use the normal Gatekeeper / Privacy & Security approval path after verifying the digest. Do not remove quarantine attributes manually.

Intel macOS is not a supported target for this beta. Source developers who intentionally run from a checkout should follow [Contributing](../CONTRIBUTING.md); that workflow is not the public end-user installation path.

---

## macOS 安装指南

本公开 Beta 面向 macOS 学生以 **Apple Silicon 离线桌面包**分发，而不是以 Release 发布的终端安装器分发。Release 页不提供 `install-online.sh`、Python wheel、`macos-arm64-py312-core.lock.txt` 或 `RELEASE-COORDINATES.md`；使用这些名称的链接已经过时。

### 安装桌面应用

1. 打开[最新 Learner Studio Release](https://github.com/Platato-DA/learner-studio/releases/latest)。
2. 常规安装请下载 `Learner-Studio-0.9.0b2-macos-arm64.dmg` 和 `Learner-Studio-0.9.0b2-macos-arm64.dmg.sha256`。若改用终端校验安装，请下载 `install-desktop-macos.sh`、`Learner-Studio-0.9.0b2-macos-arm64.app.tar.gz` 以及两个 `.sha256` 校验文件。
3. 打开或安装前，在下载目录核对摘要，例如 `shasum -a 256 -c Learner-Studio-0.9.0b2-macos-arm64.dmg.sha256`。
4. 按[桌面安装指南](INSTALL-DESKTOP.md)中的签名与首次打开说明操作。当前 Beta 的 macOS 应用为 ad-hoc 签名、尚未 Apple 公证；核对摘要后请使用系统正常的 Gatekeeper /「隐私与安全性」放行流程，不要手动删除隔离属性。

本 Beta 不支持 Intel macOS。明确需要从源码运行的开发者请按[贡献指南](../CONTRIBUTING.md)操作；该工作流不是公开的终端用户安装路径。
