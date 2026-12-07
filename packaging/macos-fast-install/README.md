# macOS 安装器开发说明

学生安装、升级和卸载请使用 [macOS 安装指南](../../docs-for-user/INSTALL-MACOS.md#macos-安装指南)。

候选构建将 `install-online.sh`、应用 wheel、Apple Silicon 的 Python 依赖锁和对应 `.sha256` 文件放在一起，并生成 `RELEASE-COORDINATES.md`。在权限受限的目录核对制品后，可以用同一安装器做隔离测试。

```sh
candidate_dir="/path/to/verified-candidate-assets"
test_install_dir="$(mktemp -d)"
(cd "$candidate_dir" && shasum -a 256 -c install-online.sh.sha256 &&
  LEARNER_STUDIO_INSTALL_DIR="$test_install_dir" /bin/bash ./install-online.sh)
```

隔离目录同时存放程序、uv 缓存与托管 Python。空目录测冷装，重复使用同一目录测升级或失败重试。加 `--mirror tuna` 测清华 HTTPS 源，仍使用同一已校验的正式应用 wheel。启动测试时，给 CLI 另传独立的 `--home` 来隔离学习数据。
