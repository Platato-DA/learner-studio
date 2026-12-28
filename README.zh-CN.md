# Learner Studio

[English](README.md) · [快速上手](docs-for-user/QUICKSTART.md#快速上手) · [更新日志](CHANGELOG.md)

**运行你的解法，看看它在哪一步失效。**

去程 30 公里/时，原路返回 10 公里/时，各骑一小时，不停车。
这次平均速率是 20 公里/时。现在继续往回骑，直到家门口。**你猜还是 20 吗？**

<details>
<summary>我猜好了，展开看两只钟</summary>

去程一小时，回家要三小时。直接平均两个速率，仍是 **20**。
全程 60 公里，用了四小时。**60 ÷ 4 = 15 公里/时。**
变的是你用较慢速度骑行的时间。

</details>

Learner Studio 是本地优先的中英双语学习工作台。在「今日学习」里打开「运行我的解法」下的任意一张卡，就能通过「全部实验」按学科选题。先预测，揭晓后再换一条规则重算。13 个实验都无需 API 密钥。

![今日学习的提问和随手记输入栏下方，有骑行、蓝封书和入场证三张实验卡](docs-for-user/images/reasoning/studio.png)

<details>
<summary>查看骑行、蓝封书、入场证和讲义自检的实际界面</summary>

![骑回家时，两只钟分别显示去程一小时、回程三小时](docs-for-user/images/reasoning/ride.png)

![给更多书换上蓝封面，带星的蓝封书占比从 8/10 变为 8/40](docs-for-user/images/reasoning/books.png)

![有证但没进场的反例，说明入场需要证件，有证却未必入场](docs-for-user/images/reasoning/badge.png)

![核对第 3 张幻灯片提取的文字，蓝色标出刚才遮住的条件](docs-for-user/images/reasoning/source.png)

</details>

- **不用接模型。** 在仓库根目录，macOS 或 Linux 用户运行 `python3.12 -m deeptutor.packs check`，Windows 用户在 PowerShell 运行 `py -3.12 -m deeptutor.packs check`。只需 Python 标准库就能离线核验 13 个跨学科内置反例实验，涵盖概率统计、因果决策、几何与级数、计算机科学、博弈论和法学。
- **带上讲义。** 遮住一句话里的关键词，试着回忆，再对照 PDF 原页、幻灯片提取文字或原段落。部分文件需要手选词语，自检不打分。
- **想继续追问。** 连接模型，确认发送范围后再提问。远程服务可能收到问题与随附材料，也可能按量收费。

[看这道题的 JSON](packs/examples/ride.home.json) · [改错一行再复算](packs/SCHEMA.md) · [贡献一条反例](CONTRIBUTING.md#贡献指南)

这条命令在你的电脑上运行。应用内实验由后端计算，远程部署时由对应服务器处理请求。

当前 Beta 还提供论文和报告写作工作台、离线桌面包与四套应用外观。

Learner Studio 采用 **AGPL-3.0-only** 许可证。本项目基于 [DeepTutor v1.6.15](https://github.com/HKUDS/DeepTutor/tree/v1.6.15) 开发；上游 DeepTutor 部分仍适用其 Apache-2.0 许可证，相关许可与声明继续覆盖上游代码。署名与第三方声明见 [NOTICE](NOTICE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 四个入口串起一条学习闭环

当前顶部导航共有四项：

1. **今日学习（`/studio`）**——在画布记下灵感或疑问，打开原创《概率论入门》与虚构《合同法》示例，导入课件，并在学习对话中查看当前工作空间的跨课安排。
2. **课程（`/courses`）**——统一的课程入口。创建和管理课程与自学目标；在单个课程页集中查看资料、知识点、考纲或学习路线、任务、笔记和对话；导入课件、文档、纯文本或笔记照片；围绕资料提问并开始按来源圈定的练习。
3. **任务（`/tasks`）**——查看、筛选和安排学习任务，在列表与看板式工作方式之间切换，并进入到期练习。
4. **更多** — 打开学习日历、复习练习、设置和帮助。


## 五分钟能做什么

安装后可以按下面的路线体验。打开示例和整理资料都无需连接模型。

1. **打开画布。** 首次启动默认进入 **今日学习**（`/studio`）。试一张推理卡，或打开示例课程。
2. **导入资料。** 选择一份有权使用的小文件。在 **课程** 里等待读取完成，打开原件。
3. **按需连接。** 提问时若提示连接模型，选好模型后点 **测试并连接**。测试成功会保存连接，回到草稿后由你再次确认发送。
4. **核对回答。** 对话进行时，进度条（ActivityRail）显示当前回合的推理和工具调用进度。点 **停止** 可请求取消本轮。有出处卡时，点开比对高亮片段与原文。
5. **安排复习。** 打开 **更多 → 计划与复盘**。如有提案，调整日期后点 **确认安排**，再导出 `.ics`。日历只包含已确认、已排期且未完成的任务。

*以下桌面版截图使用虚构课件和示例回答。*

![带出处的课程回答已打开原文弹层，支持句在原文上下文中高亮](docs-for-user/images/beta/citation-popup.png)

![计划日历显示三条待确认提案、日期输入、「确认安排」和「导出 .ics」](docs-for-user/images/beta/plan-confirmation.png)

## 安装 Learner Studio

### 1. 桌面应用——学生首选

从 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) 下载 Apple Silicon macOS 或 Windows x64 离线桌面包，按[桌面安装指南](docs-for-user/INSTALL-DESKTOP.md)与 [macOS 说明](docs-for-user/INSTALL-MACOS.md)操作。包内自带 Python 3.12、Node.js 22.23.1、后端与网页界面。Windows 缺少 WebView2 时，安装程序需要联网下载。使用便携版请先安装 WebView2，再将整个 ZIP 解压到可写目录。

macOS 离线安装与原地升级已通过实机验收。Windows x64 的支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表 Windows 实机验收。本 Beta 不把 Linux 作为终端用户目标。

### 2. 公开 Release 实际提供什么

**0.9.0-beta.9** 的发布清单计划包含 13 件 Apple Silicon macOS 与 Windows x64 离线桌面资产：`Learner-Studio-0.9.0b9-macos-arm64.dmg`、`Learner-Studio-0.9.0b9-macos-arm64.app.tar.gz`、`Learner-Studio-0.9.0b9-windows-x64-setup.exe`、`Learner-Studio-0.9.0b9-windows-x64-portable.zip`、`install-desktop-macos.sh`、启用更新器时的签名/清单文件，以及对应 `.sha256` 校验文件。Release 页不发布 `install-online.sh`、Python wheel、`macos-arm64-py312-core.lock.txt` 或 `RELEASE-COORDINATES.md`；请不要按这些名称下载。

- **学生：**按[桌面安装指南](docs-for-user/INSTALL-DESKTOP.md)列出的真实桌面文件下载，并在打开或安装前核对 `.sha256` 校验文件。
- **源码开发者与贡献者：**按[贡献指南](CONTRIBUTING.md)在具备 Python 3.12 与 Node.js 22 LTS 的机器上操作，用 `uv pip install -e ".[dev]"` 安装本检出版，并用 `npm ci --legacy-peer-deps` 安装 Web 依赖。源码工作流是开发路径，不是公开的终端用户安装路径。

已打包的桌面版可在「设置 → 关于」获取**对应源码**。已安装的 CLI 随附同版源码归档时，也可运行 `learner-studio source`。从源码开发时直接使用检出的文件。

## 可以做什么

- **每条课内结论都能核对原文。** 导入 PDF、幻灯片（`.pptx`）、Word（`.docx`）、Markdown、纯文本或笔记照片（JPEG、PNG、WebP）——单文件上限 **25 MiB（26,214,400 B）**。选择课程提问，点击出处卡打开对应页、幻灯片或段落及上下文。
- **用写作工作台完成论文和报告。** 6 个阶段中有 3 次人工确认。可记录一手核验和二手转引情况，参考个人样本定点修改并查看字数偏差。可直接导出 DOCX。实测页数与预览 PDF 需安装 LibreOffice 和目标字体，或提供同一文稿由 Word 导出的 PDF。没有渲染好的 PDF 时只提供页数估算。
- **更新桌面应用。** 已配置更新源的构建支持检查签名新版本。确认后安装并重启，学习数据保留在独立目录。
- **选择应用外观。** 可选默认（Default）、奶油（Cream）、深色（Dark）与琉璃（Glass）。桌面原生标题栏跟随明暗模式。
- **核对引文与数值。** 点击出处卡查看原文。无法可靠读取的页面、已换版材料和无法核验条件与事件对应关系的概率结论可能标为证据缺口。本 Beta 不包含逐句内联链接。
- **把阅读转成练习和笔记。** 将带出处回答保存为笔记，从知识点或原页开始练习，课程对话也留在课程页，不再分散到另一个学习台。
- **确认后再排期。** 可以先查看或调整当前工作空间的提案日期。点 **确认安排** 才写入任务卡。**导出 .ics** 只包含已确认、已排期且未完成的任务，没有符合条件的任务时会得到空日历。
- **无模型也能开始。** 示例、导入、整理和手动计划无需密钥。AI 讲解、生成的学习页内容和草稿反馈需要你配置的模型。
- **课程资料库只需一个聊天模型。** 安装版 wheel 默认开启原文阅读模式（`DEEPTUTOR_SELECTED_READING=1`），课程与主题资料库无需另配 Embedding 模型。若显式使用旧版语义知识库，仍需配置 Embedding 模型。

## 费用与隐私

原件和模型设置保存在本机。提问时，你配置的模型服务会收到问题及选中的资料片段。用视觉模型读取笔记照片前，会征求你的同意并发送图片。[模型接入与费用](docs-for-user/MODEL-COSTS.md#模型接入与费用)与[隐私说明](docs-for-user/PRIVACY.md#隐私与学习数据)。

连接模型时可选 DeepSeek、通义千问·百炼、Kimi、智谱 AI、硅基流动预设，也支持自定义 OpenAI 兼容端点和实验性 Ollama / LM Studio。

用 `learner-studio provider login openai-codex` 完成 OAuth 登录，或用 `learner-studio provider login github-copilot` 进行 GitHub 设备授权。`learner-studio provider login codebuddy` 会校验可选的 CodeBuddy SDK 会话，必要时打开登录入口。详见 [Provider CLI 指南](deeptutor_cli/README.md#provider--提供方认证--校验)。

## 当前 Beta 边界说明

- **公开 Beta 通过离线桌面包分发。** 桌面离线包提供 Apple Silicon macOS 与 Windows x64 版本。macOS 离线安装与原地升级已通过实机验收；Windows x64 的支持证据以首次公开仓 `windows-latest` CI 验证为边界，不代表实机验收。本 Beta 不把 Linux 作为终端用户目标。
- **扫描版 PDF** 可借助本地 RapidOCR 或已配置的 Tesseract 识别。没有可靠文字时可能标记为纯图片页。请对照原件核对识别结果，或使用可选中文字的 PDF 和有权使用的文字版。
- **本地模型属于实验性功能**，带出处回答要求模型与本地服务支持工具调用。
- **本 Beta 不含逐句内联引文**；请使用出处卡和原文上下文弹层核对。

[常见问题](docs-for-user/FAQ.md#常见问题) · [贡献指南](CONTRIBUTING.md) · [私下报告安全问题](SECURITY.md)

*兼容性：`deeptutor` 旧命令仍可使用。*
