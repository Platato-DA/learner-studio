# Quick start

[简体中文](#快速上手) · [Desktop installation](INSTALL-DESKTOP.md) · [Advanced macOS terminal install](INSTALL-MACOS.md)

Most students should install the offline desktop app for Apple Silicon macOS or Windows x64 from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases), following [Desktop installation](INSTALL-DESKTOP.md). Signed desktop builds include a one-click in-place updater. The Apple Silicon macOS terminal fast install and the source workflow are advanced alternatives; source developers should use [Contributing](../CONTRIBUTING.md).

## Your first five minutes

1. **Choose a language and a model path.** Connect a model, or choose **Continue without a model**.
2. **Open an example or import one small permitted file** from **今日学习 / Today’s learning**.
3. **Open 课程 / Courses (`/courses`)** and wait for the material to finish reading.
4. **Ask a course question** if a model is connected, then click a source card and compare the highlighted original context.
5. **Open 更多 / More → 计划与复盘**, review the unconfirmed proposal, adjust dates if needed, and choose **确认安排 / Confirm schedule** or export `.ics`. Tasks are written only after confirmation.

## 1. Start and choose a model path

Open the installed **Learner Studio** desktop app. If you intentionally use the advanced terminal installation on Apple Silicon macOS, run:

```sh
"$HOME/.learner-studio-install/current/bin/learner-studio" start
```

The first-run guide opens in the desktop window (or in your browser for a terminal install). Pick **English** or **简体中文**, then choose one path:

- **Cloud presets:** DeepSeek, Qwen (Alibaba Cloud Model Studio), Kimi, Zhipu AI, or SiliconFlow.
- **Custom OpenAI-compatible endpoint:** enter **Base URL**, **API key**, and the exact **Model ID**.
- **Local models (experimental):** detect Ollama or LM Studio; grounded answers require tool calling.
- **Continue without a model:** open the original Probability and fictional Contract Law examples, import course materials up to 25 MiB (26,214,400 B) per file, and organize materials, tasks and plans before connecting any key.

Click **Test connection**, then **Save and use this model** if you connect one. The test sends one short sample request and does not upload course materials. [Model setup and pricing](MODEL-COSTS.md)

> Installed Learner Studio wheels default to original-source reading mode (`DEEPTUTOR_SELECTED_READING=1`). Course and topic libraries work with a single tool-capable chat model; no separate embedding model is required unless you explicitly use legacy semantic knowledge bases.

## 2. Start from Today’s learning

**今日学习 / Today’s learning (`/studio`)** is the home canvas. Use it to capture a quick idea or doubt, open an example space, import courseware, or ask the study chat what is due across the active workspace.

The current top navigation is **今日学习 / 课程 / 任务 / 更多** (Today’s learning, Courses, Tasks, More). **课程 (`/courses`)** is the unified course entry.

## 3. Use Courses for materials and verifiable citations

Open **课程 / Courses (`/courses`)**, then open a course or create one. A course page keeps materials, knowledge points, syllabus or roadmap, tasks, notes and conversations together.

1. **Materials:** import PDF, PPTX, DOCX, Markdown or plain-text files — up to **25 MiB (26,214,400 B) per file**. If a file is larger, split it, compress it while keeping the text layer, or use a smaller text version. You can also import a JPEG, PNG or WebP photo. To read handwriting, consent to sending the image to a configured vision model, then compare its transcription with the original. With a text-only model, paste a transcription or import a text version.
2. **Grounded Q&A:** ask about the selected course. Click a source card beneath an answer to open the matched page, slide or excerpt. The popup keeps the supporting passage highlighted in its original context and offers actions such as downloading the original, asking about the page, studying the page, or practising one question.
3. **Conservative evidence:** unsupported or stale claims are marked as evidence gaps rather than silently cited. Sentence-by-sentence inline links are not part of this Beta.
4. **Practice and notes:** save a cited answer as a note, start practice from a knowledge point or original page, and keep the related conversation with the course.

![The Courses page offers a sample course, course creation and courseware import](images/beta/courses-en.png)

![A course answer with its supporting passage highlighted in the original source](images/beta/citation-popup-en.png)

## 4. Confirm plans, then track tasks

Open **更多 / More → 计划与复盘 (`/studio/plan`)** to review proposed review sessions. Proposals remain unconfirmed while you inspect or move dates. Choose **确认安排 / Confirm schedule** to write task cards, or **导出 .ics / Export .ics** to download a calendar file.

Open **任务 / Tasks (`/tasks`)** to filter and manage confirmed work and due practice. **复盘 / Review (`/studio/review`)** and **学法 / Study methods (`/studio/methods`)** are available from the same Plan & review area.

![The plan calendar with proposed review dates and controls to confirm the schedule or export it to a calendar](images/beta/plan-confirmation-en.png)

*The screenshots use fictional course materials and sample model responses.*

---

## 快速上手

大多数学生应从 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) 下载 Apple Silicon macOS 或 Windows x64 离线桌面应用，并按[桌面安装指南](INSTALL-DESKTOP.md)安装。签名桌面版内置一键原地更新器。Apple Silicon macOS 终端快速安装和源码工作流是高级备选路径；源码开发者请使用[贡献指南](../CONTRIBUTING.md)。

### 五分钟路径

1. 选择语言并连接模型，或选择「先不用模型」。
2. 从 **今日学习** 打开示例，或导入一份有权使用的小文件。
3. 打开 **课程（`/courses`）**，等待资料读取完成。
4. 已连接模型时围绕课程提问，点击出处卡，对照原文中高亮的上下文。
5. 打开 **更多 → 计划与复盘**，查看待确认提案，必要时改日期，再点 **确认安排** 或导出 `.ics`。确认前不会写入任务。

### 1. 启动并选择模型路径

打开已安装的 **Learner Studio** 桌面应用。如果你明确使用 Apple Silicon macOS 上的高级终端安装，则运行：

```sh
"$HOME/.learner-studio-install/current/bin/learner-studio" start
```

首次启动向导会在桌面窗口中打开（终端安装则在浏览器中打开）。选择 **简体中文** 或 **English**，然后选择一种路径：

- **云端预设**：DeepSeek、通义千问·百炼、Kimi、智谱 AI 或硅基流动。
- **自定义 OpenAI 兼容端点**：填写 **接口地址（Base URL）**、**API 密钥** 和完整 **模型 ID**。
- **本地模型（实验性）**：检测 Ollama 或 LM Studio；带出处回答需要工具调用能力。
- **先不用模型**：打开原创《概率论入门》与虚构《合同法》示例、导入单文件不超过 25 MiB（26,214,400 B）的资料，并先整理资料、任务和计划。

连接模型时先点「测试连接」，再点「保存并使用此模型」。测试只发送一条简短示例请求，不上传课程资料。[模型接入与费用](MODEL-COSTS.md#模型接入与费用)

> 安装版 Learner Studio 默认启用原文阅读模式（`DEEPTUTOR_SELECTED_READING=1`）。课程与主题资料库只需一个支持工具调用的聊天模型；只有显式使用旧版语义知识库时才需要另配 Embedding 模型。

### 2. 从「今日学习」开始

**今日学习（`/studio`）**是首页画布。可以记录灵感或疑问、打开示例空间、导入课件，或通过学习对话查看当前工作空间的跨课安排。

当前顶部导航是 **今日学习 / 课程 / 任务 / 更多**。**课程（`/courses`）**是统一课程入口。

### 3. 在「课程」管理资料并核验出处

打开 **课程（`/courses`）**，进入或新建一门课程。课程页集中保存资料、知识点、考纲或学习路线、任务、笔记和对话。

1. **资料**：导入 PDF、PPTX、DOCX、Markdown 或纯文本，单文件上限 **25 MiB（26,214,400 B）**。超出时请拆分章节、压缩并保留文字层，或改用更小的文本版。也可以导入 JPEG、PNG 或 WebP 笔记照片。若需识别手写内容，先同意将图片交给已配置的视觉模型，再对照原件核对识别结果。使用纯文本模型时，可粘贴转写文字或导入文字版。
2. **带出处问答**：围绕所选课程提问。点击回答下方的出处卡，打开对应页、幻灯片或摘录。弹层会在原文上下文中高亮支持句，并提供下载原件、就这页提问、学习这一页或练一道等动作。
3. **保守证据**：无出处或过期的说法会标为证据缺口，不会静默伪装成引文。本 Beta 不包含逐句内联链接。
4. **练习与笔记**：将带出处回答保存为笔记，从知识点或原页开始练习，相关对话留在课程中。

![概率论复习课程的资料页，可查看讲义原件、核对第一条引文、继续添加文件。](images/beta/course-materials.png)

![带出处的课程回答已打开原文弹层，支持句在原文上下文中高亮](images/beta/citation-popup.png)

### 4. 先确认计划，再跟踪任务

打开 **更多 → 计划与复盘（`/studio/plan`）**查看复习安排提案。检查或移动日期前，提案保持待确认。点 **确认安排** 才会写入任务卡，点 **导出 .ics** 可下载日历文件。

打开 **任务（`/tasks`）**筛选和管理已确认工作与到期练习。**复盘（`/studio/review`）**和**学法（`/studio/methods`）**可从同一计划与复盘区域进入。

![计划日历显示三条待确认提案、日期输入、「确认安排」和「导出 .ics」](images/beta/plan-confirmation.png)

*截图使用虚构课件和示例回答。*
