# Learner Studio

[English](README.md) · [快速上手](docs-for-user/QUICKSTART.md#快速上手) · [更新日志](CHANGELOG.md)

**用自己的资料学懂课程，也清楚今天先学什么。** Learner Studio 是面向大学生和成人自学者的本地优先中英双语学习工作台。资料保存在自己的电脑上，模型由你自己选择，课内回答通过出处卡链接回原文核对。

当前 Beta 还包括结构化论文/报告写作工作台、带签名一键原地更新的离线桌面壳，以及四套全应用一致外观和即时生效的偏好设置。

Learner Studio 采用 **AGPL-3.0-only** 许可证。本项目基于 [DeepTutor v1.6.15](https://github.com/HKUDS/DeepTutor/tree/v1.6.15) 开发；上游 DeepTutor 部分仍适用其 Apache-2.0 许可证，相关许可与声明继续覆盖上游代码。署名与第三方声明见 [NOTICE](NOTICE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

![概率论复习课程中，讲义已读取 3 页。点击第一条出处可打开原页，也可继续添加文件。](docs-for-user/images/beta/course-materials.png)

*截图使用虚构课件和示例回答。*

## 四个入口串起一条学习闭环

当前顶部导航共有四项：

1. **今日学习（`/studio`）**——在画布记下灵感或疑问，打开原创《概率论入门》与虚构《合同法》示例，导入课件，并在学习对话中查看当前工作空间的跨课安排。
2. **课程（`/courses`）**——统一的课程入口。创建和管理课程与自学目标；在单个课程页集中查看资料、知识点、考纲或学习路线、任务、笔记和对话；导入课件、文档、纯文本或笔记照片；围绕资料提问并开始按来源圈定的练习。
3. **任务（`/tasks`）**——查看、筛选和安排学习任务，在列表与看板式工作方式之间切换，并进入到期练习。
4. **更多** — 打开学习日历、复习练习、设置和帮助。


## 五分钟能做什么

安装并首次启动后：

1. **第 1 分钟——选择语言和模型路径。** 连接云端或 OpenAI 兼容模型，检测实验性本地模型，或选择「先不用模型」。
2. **第 2 分钟——从安全内容开始。** 在 **今日学习** 打开示例空间，或导入一份你有权使用的小文件。
3. **第 3 分钟——核对来源。** 打开 **课程**，等待资料读取完成，对照首条引文与原文。
4. **第 4 分钟——核验一条回答。** 已连接模型时围绕课程提问并点击出处卡；弹层会在原文上下文中高亮匹配句。未连接模型时，先查看示例并整理资料。
5. **第 5 分钟——确认学习计划。** 打开 **更多 → 计划与复盘**，查看待确认提案，必要时调整日期，再点 **确认安排** 或导出 `.ics`。确认前不会写入任务。

![带出处的课程回答已打开原文弹层，支持句在原文上下文中高亮](docs-for-user/images/beta/citation-popup.png)

![计划日历显示三条待确认提案、日期输入、「确认安排」和「导出 .ics」](docs-for-user/images/beta/plan-confirmation.png)

## 安装 Learner Studio

### 1. 桌面应用——学生首选

从 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) 下载 Apple Silicon macOS 或 Windows x64 离线桌面包，然后按[桌面安装指南](docs-for-user/INSTALL-DESKTOP.md)操作。包内自带 Python 3.12、Node.js 22.23.1、后端与网页界面，安装时不需要源码仓或包管理器。签名桌面版内置一键原地更新器：验证 Ed25519 更新签名、防止降级、可按配置端点故障切换，先停止本地服务再替换同一安装位置并重启；学习数据保留在独立数据目录，不会生成重复应用。

macOS 离线安装与原地升级已通过实机验收。Windows x64 的支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表 Windows 实机验收。本 Beta 不把 Linux 作为终端用户目标。

### 2. 高级安装路径

终端快速安装与源码开发是面向有需要用户的高级路径。终端安装器仅支持 Apple Silicon macOS。

| 要求 | 终端安装——受支持的公开 Beta | 源码开发——贡献者工作流 |
| --- | --- | --- |
| 电脑 | 使用原生 arm64「终端」的 Apple Silicon Mac。就终端安装路径而言，Intel macOS、Windows 或 Linux 不是受支持的终端用户目标。 | 能运行 Python 3.12 与 Node.js 22 LTS 的贡献者电脑。该工作流用于开发，不会把其他操作系统变成受支持的终端用户安装目标。 |
| 运行时 | Release 的 `install-online.sh` 会在独立安装目录下载并验证锁定的 Node 22.23.1、uv 0.12.4 与 CPython 3.12.13；无需 `sudo`。 | 用 `uv pip install -e ".[dev]"` 安装本检出版，用 `npm ci --legacy-peer-deps` 安装 Web 依赖。 |
| 启动 | `"$HOME/.learner-studio-install/current/bin/learner-studio" start` | 集成源码运行用 `uv run --no-project learner-studio start --dev`；前端迭代时在源码检出中运行后端并执行 `(cd web && npm run dev)`。 |
| 网络 | 安装器下载并验证依赖时需要联网。云模型可按需配置，是否使用由你决定。 | 安装依赖需要联网。常规开发检查可使用夹具或本地模型替身，不需要真实模型密钥。 |
| 模型 | 示例、导入和手动计划不强制要求模型。向导支持云端预设、自定义 OpenAI 兼容端点，以及实验性 Ollama / LM Studio；带出处回答需要支持工具调用的聊天模型。 | 模型入口相同，也可使用本地测试替身离线开发。 |

**终端用户**请按 [Apple Silicon macOS 一键快速安装](docs-for-user/INSTALL-MACOS.md#macos-安装指南)：下载 Release 的 `install-online.sh`、wheel、`macos-arm64-py312-core.lock.txt` 及对应 `.sha256` 校验文件，核对校验值后运行安装器。安装器还会先验证 wheel 与锁文件，再安装哈希锁定的依赖。

**源码开发者**请按[贡献指南](CONTRIBUTING.md)操作。源码工作流不是公开的终端用户安装路径，也不改变 Apple Silicon macOS 终端安装边界。

运行版的**对应源码**可在「设置 → 关于」下载，也可运行 `"$HOME/.learner-studio-install/current/bin/learner-studio" source`。

## 可以做什么

- **每条课内结论都能核对原文。** 导入 PDF、幻灯片（`.pptx`）、Word（`.docx`）、Markdown、纯文本或笔记照片（JPEG、PNG、WebP）——单文件上限 **25 MiB（26,214,400 B）**。选择课程提问，点击出处卡打开对应页、幻灯片或段落及上下文。
- **用结构化写作工作台完成论文和报告。** 6 个阶段与 3 道人工门禁先锁定方向，再推进依赖它的后续工作。个人样本用于还原文风并去除模板化表达。一手核验用透明三态台账记录：待人工核验、已对照一手来源核验或二手转引。本地审查后按等长约束定点修改，并明确显示字数偏差；真实字体排版测量给出页数并标出短尾行；导出符合规范的 Word/PDF。
- **签名桌面版可原地更新。** 一键按顺序检查配置的 HTTPS 端点，验证 Ed25519 签名与签名版本，不提供降级；覆盖同一安装位置前停止本地服务，完成后重启；独立学习数据目录保持不变，也不会复制出第二个应用。
- **四套外观全应用一致。** 默认（Default）、奶油（Cream）、深色（Dark）与琉璃（Glass）覆盖应用表面和桌面原生标题栏；外观、语言与代码块偏好即时生效。
- **保守呈现引文与数值结果。** 有明确原文支持的结论可随出处卡发布；无出处独立断言、无文字层扫描页、已换版材料，以及无法核验条件与事件对应关系的概率派生结论，会标为证据缺口而不是猜测。本 Beta 不包含逐句内联链接。
- **把阅读转成练习和笔记。** 将带出处回答保存为笔记，从知识点或原页开始练习，课程对话也留在课程页，不再分散到另一个学习台。
- **计划不静默写入。** 跨课安排只显示当前工作空间的到期事项。计划提案在查看或移动日期前保持待确认；只有点 **确认安排** 才写入任务卡，**导出 .ics** 会生成日历文件。
- **无模型也能开始。** 示例、导入、整理和手动计划无需密钥。AI 讲解、生成的学习页内容和草稿反馈需要你配置的模型。
- **课程资料库只需一个聊天模型。** 安装版 wheel 默认开启原文阅读模式（`DEEPTUTOR_SELECTED_READING=1`），课程与主题资料库无需另配 Embedding 模型。若显式使用旧版语义知识库，仍需配置 Embedding 模型。

## 费用与隐私

原件和模型设置保存在本机。提问时，你配置的模型服务会收到问题及选中的资料片段。用视觉模型读取笔记照片前，会征求你的同意并发送图片。[模型接入与费用](docs-for-user/MODEL-COSTS.md#模型接入与费用)与[隐私说明](docs-for-user/PRIVACY.md#隐私与学习数据)。

向导内置 DeepSeek、通义千问·百炼、Kimi、智谱 AI、硅基流动预设，也支持自定义 OpenAI 兼容端点和实验性 Ollama / LM Studio。

用 `learner-studio provider login openai-codex` 完成 OAuth 登录，或用 `learner-studio provider login github-copilot` 进行 GitHub 设备授权。`learner-studio provider login codebuddy` 会校验可选的 CodeBuddy SDK 会话，必要时打开登录入口。详见 [Provider CLI 指南](deeptutor_cli/README.md#provider--提供方认证--校验)。

## 当前 Beta 边界说明

- **终端安装仍仅支持 Apple Silicon macOS。** 桌面离线包提供 Apple Silicon macOS 与 Windows x64 版本。macOS 离线安装与原地升级已通过实机验收；Windows x64 的支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表实机验收。本 Beta 不把 Linux 作为终端用户目标。
- **纯图片扫描页**没有可引用的文字层，本版会诚实标为不可读而不做识别。请改用可选中文字的 PDF 或有权使用的文字版。
- **本地模型属于实验性功能**，带出处回答要求模型与本地服务支持工具调用。
- **本 Beta 不含逐句内联引文**；请使用出处卡和原文上下文弹层核对。

[常见问题](docs-for-user/FAQ.md#常见问题) · [贡献指南](CONTRIBUTING.md) · [私下报告安全问题](SECURITY.md)

*兼容性：`deeptutor` 旧命令仍可使用。*
