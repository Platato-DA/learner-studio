# Install Learner Studio on macOS

[简体中文](#macos-安装指南) · [Quick start](QUICKSTART.md)

The Beta supports Apple Silicon Macs using a native arm64 Terminal. The installer fetches and verifies Node 22 LTS (tested at 22.23.1) and uv 0.12.4, then uses CPython 3.12.13 in a private installation directory. Use Terminal to install and start the app without `sudo`. This terminal install has no Finder launcher; students who want the desktop shell should use the [offline desktop package](INSTALL-DESKTOP.md).

## System requirements and install tracks

| Requirement | This Terminal install | Source development |
| --- | --- | --- |
| Computer | Apple Silicon Mac in a native arm64 Terminal. For this terminal-install path, Intel macOS, Windows and Linux are not supported end-user targets. | Contributor workflow for machines with Python 3.12 and Node.js 22 LTS; it does not turn another OS into a supported end-user install. |
| Runtime | The Release installer downloads and verifies pinned Node 22.23.1, uv 0.12.4 and CPython 3.12.13 in a private directory; no `sudo`. | Install the checkout with `uv pip install -e ".[dev]"` and `npm ci --legacy-peer-deps`; run `learner-studio start --dev`, or the backend plus `(cd web && npm run dev)`. |
| Network | Required while downloading and verifying the runtime, wheel and hash-locked dependencies. | Required to install dependencies; no real model key is required for standard offline tests. |

Terminal users: use the Release **Apple Silicon one-click fast install** below (`install-online.sh`, wheel, `macos-arm64-py312-core.lock.txt` and `.sha256` sidecars). Source developers: follow [Contributing](../CONTRIBUTING.md); do not treat the source workflow as public end-user support.

## Install or upgrade

Save these files and each file's matching `.sha256` sidecar from your trusted candidate download location to Downloads:

- `install-online.sh`
- The `learner_studio-*-py3-none-any.whl` file listed in this release’s `RELEASE-COORDINATES.md`
- `macos-arm64-py312-core.lock.txt`

Check the sidecar digests against the trusted values in the candidate's `RELEASE-COORDINATES.md`. Then run either command. Both verify the installer, wheel and lock before installing the app and its hash-locked dependencies.

**PyPI**

```sh
(cd "$HOME/Downloads" && shasum -a 256 -c install-online.sh.sha256 && /bin/bash ./install-online.sh)
```

**Tsinghua HTTPS mirror**

```sh
(cd "$HOME/Downloads" && shasum -a 256 -c install-online.sh.sha256 && /bin/bash ./install-online.sh --mirror tuna)
```

The `--mirror tuna` option switches the Python dependency index to the Tsinghua HTTPS mirror. The installer still downloads Node.js and uv from their official HTTPS sources and verifies their hashes. Downloading and installing dependencies usually takes about 4–6 minutes. If a download fails, copy the full command line beginning with `/bin/bash` into Terminal and run it from any folder. If the PyPI dependency install fails, the installer also prints a separate command for the Tsinghua mirror. Choose one command to run.

If a checksum fails, replace the affected download and its sidecar from the trusted candidate. An upgrade switches to the new environment only after installation and checks succeed.

GraphRAG and LightRAG extend legacy semantic knowledge bases. If you use GraphRAG, run this from the directory containing the verified wheel from your installed release. For LightRAG, use `rag-lightrag` in the brackets.

```sh
studio_bin="${LEARNER_STUDIO_INSTALL_DIR:-$HOME/.learner-studio-install}/current/bin"
studio_version="$("$studio_bin/python" -I -c 'from importlib.metadata import version; print(version("learner-studio"))')"
"$studio_bin/uv" pip install --python "$studio_bin/python" \
  "./learner_studio-${studio_version}-py3-none-any.whl[graphrag]"
```

## Start and stop

```sh
"$HOME/.learner-studio-install/current/bin/learner-studio" start
```

Keep Terminal open while you study. If the browser stays closed, open the local address printed in Terminal. Press Control+C in Terminal to stop. [Quick start](QUICKSTART.md)

To use shorter commands in the current Terminal window, add the installed tools to your path. Use the same `--home` directory for each command when keeping study data in a separate folder.

```sh
export PATH="${LEARNER_STUDIO_INSTALL_DIR:-$HOME/.learner-studio-install}/current/bin:$PATH"
learner-studio start --home "$HOME/Study" --detach
learner-studio status --home "$HOME/Study"
learner-studio doctor --home "$HOME/Study"
learner-studio stop --home "$HOME/Study"
```

## Before upgrading or uninstalling

1. Export your learning archive in **Settings → Data** while the app runs and check that it opens.
2. Save your original files and any open browser drafts.
3. Stop with Control+C. Copy the entire data directory as a snapshot. The default is `~/Library/Application Support/Learner Studio/data`.
4. To go back to a version predating encrypted credentials, copy the stopped data folder. In that copy, replace the entire `data/user/settings` directory with the pre-upgrade snapshot **before starting the old program**. This restores model, document parser and other service credentials in the format it understands. Re-enter credentials added after the snapshot as needed. Keep your current data folder intact.
5. For an upgrade, repeat the install command with the new candidate files. To uninstall, remove `~/.learner-studio-install` in Terminal with `rm -r "$HOME/.learner-studio-install"`. The learning data directory is preserved.

The terminal installer does not support Windows or Linux. A Windows x64 offline desktop package is available with the validation boundary in the [desktop guide](INSTALL-DESKTOP.md); Linux is not a supported end-user target in this Beta.

---

## macOS 安装指南

本 Beta 支持 Apple Silicon Mac，请使用原生 arm64「终端」。安装器会下载并验证 Node 22 LTS（已测版本 22.23.1）和 uv 0.12.4，随后在独立安装目录使用 CPython 3.12.13。统一在终端安装与启动，无需 `sudo`。终端安装路径不提供 Finder 启动器；需要桌面壳的学生请使用[离线桌面包](INSTALL-DESKTOP.md)。

## 系统要求与两条路径

| 要求 | 本终端安装 | 源码开发 |
| --- | --- | --- |
| 电脑 | 使用原生 arm64「终端」的 Apple Silicon Mac。就终端安装路径而言，Intel macOS、Windows 或 Linux 不是受支持的终端用户目标。 | 面向能运行 Python 3.12 与 Node.js 22 LTS 的贡献者；该流程不会把其他操作系统变成受支持的终端用户安装目标。 |
| 运行时 | Release 安装器在独立目录下载并验证锁定的 Node 22.23.1、uv 0.12.4 与 CPython 3.12.13；无需 `sudo`。 | 用 `uv pip install -e ".[dev]"` 与 `npm ci --legacy-peer-deps` 安装检出；运行 `learner-studio start --dev`，或运行后端后执行 `(cd web && npm run dev)`。 |
| 网络 | 下载并验证运行时、wheel 与哈希锁定依赖时需要联网。 | 安装依赖需要联网；常规离线测试不需要真实模型密钥。 |

终端用户：使用下面的 Release **Apple Silicon 一键快速安装**（`install-online.sh`、wheel、`macos-arm64-py312-core.lock.txt` 与 `.sha256` 校验文件）。源码开发者：请按[贡献指南](../CONTRIBUTING.md)操作；不要把源码工作流当作公开的终端用户支持。

### 安装或升级

从可信的候选制品下载位置将以下文件及各自的 `.sha256` 校验文件保存到「下载」目录：

- `install-online.sh`
- 本次发行的 `RELEASE-COORDINATES.md` 中列出的 `learner_studio-*-py3-none-any.whl` 文件
- `macos-arm64-py312-core.lock.txt`

将校验文件中的哈希与候选附件 `RELEASE-COORDINATES.md` 的可信值核对。然后选一条命令复制到终端。两条命令均先校验安装器、wheel 与锁文件，再安装正式应用和哈希锁定的依赖。

**PyPI 官方源**

```sh
(cd "$HOME/Downloads" && shasum -a 256 -c install-online.sh.sha256 && /bin/bash ./install-online.sh)
```

**清华 HTTPS 镜像**

```sh
(cd "$HOME/Downloads" && shasum -a 256 -c install-online.sh.sha256 && /bin/bash ./install-online.sh --mirror tuna)
```

`--mirror tuna` 把 Python 依赖索引切换到清华 HTTPS 镜像。安装器仍从各自的官方 HTTPS 来源下载 Node.js 和 uv，并校验哈希。下载并安装依赖通常需要约 4–6 分钟。下载失败时，把以 `/bin/bash` 开头的整行命令复制到终端，在任意目录下运行。若 PyPI 依赖安装失败，安装器还会另起一行给出清华镜像命令。任选一条执行即可。

校验失败时，从可信候选来源重新获取对应制品和校验文件。升级在新环境安装并通过检查后才切换。

GraphRAG 和 LightRAG 用于旧版语义知识库。需要 GraphRAG 时，请在与当前安装同版、已校验的 wheel 所在目录运行下列命令。安装 LightRAG 时，将方括号内改为 `rag-lightrag`。

```sh
studio_bin="${LEARNER_STUDIO_INSTALL_DIR:-$HOME/.learner-studio-install}/current/bin"
studio_version="$("$studio_bin/python" -I -c 'from importlib.metadata import version; print(version("learner-studio"))')"
"$studio_bin/uv" pip install --python "$studio_bin/python" \
  "./learner_studio-${studio_version}-py3-none-any.whl[graphrag]"
```

### 启动与停止

```sh
"$HOME/.learner-studio-install/current/bin/learner-studio" start
```

使用时保持终端开启。浏览器未自动打开时，手动打开终端显示的本机地址。在终端按 Control+C 停止。 [快速上手](QUICKSTART.md#快速上手)

在当前终端中加入安装目录后，可以直接使用短命令。要把学习数据放在单独的目录，请在每条命令中传入相同的 `--home`。

```sh
export PATH="${LEARNER_STUDIO_INSTALL_DIR:-$HOME/.learner-studio-install}/current/bin:$PATH"
learner-studio start --home "$HOME/Study" --detach
learner-studio status --home "$HOME/Study"
learner-studio doctor --home "$HOME/Study"
learner-studio stop --home "$HOME/Study"
```

### 升级或卸载前

1. 应用运行时在「设置 → 数据」导出学习归档，并确认能打开。
2. 另存原始资料和浏览器里尚未提交的草稿。
3. 按 Control+C 停机，完整复制数据目录作为快照，默认目录为 `~/Library/Application Support/Learner Studio/data`。
4. 回退至不能读取加密凭据的版本时，先复制停机后的数据目录。在副本中用升级前的快照替换**整个 `data/user/settings` 目录，然后再启动旧程序**。这样模型、文档解析器及其他服务使用旧版能读取的设置。升级后新增的凭据按需重新填写。保留当前学习目录。
5. 升级时用新候选制品重复安装。卸载时在终端运行 `rm -r "$HOME/.learner-studio-install"` 移除安装目录。学习数据保留在数据目录。

终端安装器不支持 Windows 或 Linux。Windows x64 可使用离线桌面包，验证边界见[桌面指南](INSTALL-DESKTOP.md)；本 Beta 不把 Linux 作为终端用户目标。
