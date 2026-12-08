# Windows x64 installation note

[简体中文](#windows-说明) · [Desktop installation](INSTALL-DESKTOP.md) · [Quick start](QUICKSTART.md)

Windows x64 is served by the offline desktop package, not by the terminal installer or the macOS wheel.

- Download `Learner-Studio-0.9.0b3-windows-x64-setup.exe` or `Learner-Studio-0.9.0b3-windows-x64-portable.zip` from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases), with the matching `.sha256` sidecar.
- Verify the checksum before running the installer or extracting the portable zip.
- Follow the Windows section of the [desktop installation guide](INSTALL-DESKTOP.md#windows-x64) for WebView2, SmartScreen and portable-mode details.
- Do not run the macOS wheel on Windows or repack it yourself. The terminal fast installer supports only Apple Silicon macOS. Linux is not a supported end-user target in this Beta.

Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; this is not Windows real-machine acceptance.

---

## Windows 说明

Windows x64 由离线桌面包提供，不使用终端安装器或 macOS wheel。

- 从 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) 下载 `Learner-Studio-0.9.0b3-windows-x64-setup.exe` 或 `Learner-Studio-0.9.0b3-windows-x64-portable.zip`，以及对应的 `.sha256` 校验文件。
- 运行安装器或解压免安装 zip 前先核对校验值。
- WebView2、SmartScreen 与免安装方式见[桌面安装指南的 Windows 小节](INSTALL-DESKTOP.md#windows-x64)。
- 不要在 Windows 上运行 macOS wheel，也不要自行重新打包。终端快速安装器仅支持 Apple Silicon macOS。本 Beta 不把 Linux 作为终端用户目标。

Windows x64 的支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表 Windows 实机验收。
