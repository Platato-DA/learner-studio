<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->
# Contributing to learner studio

[简体中文](#贡献指南) · [Quick start](docs-for-user/QUICKSTART.md) · [Security reports](SECURITY.md)

## Contribute a Study Pack

Show two methods that agree until you change one condition. You can describe an original example in the [counterexample form](.github/ISSUE_TEMPLATE/counterexample.yml) without installing anything. Leave private course materials and personal data out of public issues.

From the checkout root with Python 3.12, `python -m deeptutor.packs check` verifies only the reviewed built-ins. Follow the [macOS, Linux and PowerShell instructions](packs/SCHEMA.md) to reproduce `E_EXPECT /expect/after/1` in a separate draft directory. Use `python -m deeptutor.packs check <path>` for each local draft. Only the standard library is required.

Include the original sentence, credit and an independent derivation in your proposal. Keep drafts outside `packs/examples/`. After checking meaning, rights and visibility, maintainers add the approved JSON, update the [`BUILTINS` registry](deeptutor/services/reasoning_labs/registry.py) and adjust the built-in and packaging tests together. A file alone will fail the existing tests.

## Report a problem

Use a repository issue template for installation, learning quality, documentation or feature ideas. Share the app version, operating system and exact step where you got stuck. For a citation issue, include the expected source location and a short example you have permission to share. An original sample or a small invented file makes a good reproduction. Use the [private reporting process](SECURITY.md) for security and privacy problems.

## Set up a source checkout

Install uv, Python 3.12, Node.js 22 LTS (22.13 or later in the 22.x series) and npm. In a checkout of this repository, install the development dependencies and the web dependencies.

```sh
uv venv --python 3.12
uv pip install -e ".[dev]"
cd web
npm ci --legacy-peer-deps
cd ..
uv run --no-project learner-studio start --dev --home "$HOME/learner-studio-dev"
```

Source runs use the checkout as their default data directory. Use `--home` with a separate folder when testing. Use original sample content and a local mock for model calls. A model key is unnecessary for standard tests.

For the packaged application, follow the [Apple Silicon installation guide](docs-for-user/INSTALL-MACOS.md).

## Check your change

- Add a focused regression check for a behavior change. Prefer existing fixtures and the same entry point that a learner uses.
- Run backend tests for the affected service or route with `uv run --no-project pytest -q <test-path>`.
- From `web`, run the affected Vitest files with `npm run test:unit -- <test-file>`. Use `npm run typecheck` for TypeScript and `npm run i18n:parity` for locale changes.
- If you edit an API contract, run `uv run --no-project python scripts/export_frontend_contracts.py` at the repository root, then regenerate the client from `web` with `npm run contracts:generate` and keep the API and generated clients together.
- Run `git diff --check` and the repository's secret scan when preparing a change.

Open a focused pull request. State the learner problem, the behavior you changed, and the checks that ran. Label model-backed examples as mock or real and identify the environment when listing install results. For UI changes, a sanitized desktop or narrow-screen screenshot helps. Keep API keys, personal content, runtime data, private notes and internal acceptance records out of commits.

Learner Studio distributes the project, including contributions, under [AGPL-3.0-only](LICENSE). The upstream portions from DeepTutor 1.6.15 retain their [Apache 2.0 license](LICENSE-APACHE-2.0) and [attribution](NOTICE). Preserve attributions when you reuse material and update the [third-party notices](THIRD_PARTY_NOTICES.md) where applicable.

---

## 贡献指南

- **贡献一条反例。** 写出两种算法原本何时同答，只改一个条件，让它们分开。无需安装即可用[反例表单](.github/ISSUE_TEMPLATE/counterexample.yml)描述原创例子。请勿上传私有讲义或个人信息。
- **离线试算。** 在仓根运行 `python -m deeptutor.packs check` 只核验内置题。按[跨平台指南](packs/SCHEMA.md)将骑行题复制到仓外独立目录，把副本中的 `"15"` 改成 `"20"`。运行 `python -m deeptutor.packs check <path>`，把 `<path>` 换成副本文件或目录。看到 `E_EXPECT /expect/after/1` 后改回重跑。
- **提交反例。** 在表单附上署名、原句和独立推导。草稿放在 `packs/examples/` 外。审校题意、授权和提示后，维护者会把文件、`BUILTINS` 注册项和打包测试一起更新。单独把 JSON 放进内置目录会导致测试失败。
- 安装问题、课内引用、教学反馈或文档问题可用仓库模板。写清版本、系统、复现步骤、期望与实际结果。尽量用原创示例或自编资料，保护私人课件、账号和密钥。[安全问题请私下报告](SECURITY.md#安全问题报告)。
- 源码开发使用 Python 3.12 和 Node.js 22。按上方命令用 uv 和 npm 安装依赖，再从仓根启动，使用 `--home` 指定独立数据目录。
- 提交请求应说明解决的学习者问题、改了什么以及实际通过的检查。说明模型是真实调用还是替身，安装环境是实机还是模拟。界面截图请清除私人信息。
- Learner Studio 以 [AGPL-3.0-only](LICENSE) 发行，涵盖项目贡献。上游 DeepTutor 1.6.15 的部分保留 [Apache 2.0 许可证](LICENSE-APACHE-2.0)及[署名](NOTICE)。复用材料时保留署名。
