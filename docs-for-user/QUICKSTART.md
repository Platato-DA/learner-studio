# Quick start

[简体中文](#快速上手) · [Desktop installation](INSTALL-DESKTOP.md) · [Advanced macOS terminal install](INSTALL-MACOS.md)

Download the Apple Silicon macOS or Windows x64 package from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) and follow [Desktop installation](INSTALL-DESKTOP.md). Windows setup may need internet access to install WebView2. For a portable ZIP, install WebView2 first and extract the entire package into a writable folder. For source development, see [Contributing](../CONTRIBUTING.md).

## Your first five minutes

1. **Open Today’s learning** (`/studio`). The default first screen is the canvas. Try a reasoning card without a key.
2. **Open an example or import one small file** you have permission to use.
3. **Open Courses** (`/courses`). Wait for reading to finish, then check the source.
4. **Ask a course question** if you want AI help. Connect on demand, send your draft and open a source card to compare an answer with the original.
5. **Open More → Plan & review.** If a proposal is available, edit dates and choose **Confirm schedule**. You can then export scheduled open tasks as `.ics`.

## 1. Connect when you need AI

The Probability and fictional Contract Law examples, imports and manual planning work without a model. When you try to send a question without a connection, the app keeps your draft and offers model setup.

- **Cloud presets** include DeepSeek, Qwen (Alibaba Cloud Model Studio), Kimi, Zhipu AI and SiliconFlow.
- **Custom OpenAI-compatible endpoints** need a base URL, API key and exact model ID.
- **Local models** through Ollama or LM Studio are experimental. Grounded answers require tool calling.

Choose **Test and connect**. The test sends one short sample request without course materials and may incur a charge. A successful test saves the connection. Return to your draft and choose **Send** to ask the question. [Model setup and pricing](MODEL-COSTS.md)

> Installed Learner Studio wheels default to original-source reading mode (`DEEPTUTOR_SELECTED_READING=1`). Course and topic libraries work with a single tool-capable chat model; no separate embedding model is required unless you explicitly use legacy semantic knowledge bases.

## 2. Start from Today’s learning

**今日学习 / Today’s learning (`/studio`)** is the home canvas. Use it to capture a quick idea or doubt, open an example space, import courseware, or ask the study chat what is due across the active workspace.

During an active chat, the progress bar (ActivityRail) shows reasoning and tool activity for the current turn. **Stop** requests cancellation.

The current top navigation is **今日学习 / 课程 / 任务 / 更多** (Today’s learning, Courses, Tasks, More). **课程 (`/courses`)** is the unified course entry.

## 3. Use Courses for materials and verifiable citations

Open **课程 / Courses (`/courses`)**, then open a course or create one. A course page keeps materials, knowledge points, syllabus or roadmap, tasks, notes and conversations together.

1. **Materials:** import PDF, PPTX, DOCX, Markdown or plain-text files — up to **25 MiB (26,214,400 B) per file**. If a file is larger, split it, compress it while keeping the text layer, or use a smaller text version. A scanned PDF may need local OCR (RapidOCR or configured Tesseract). Without reliable text, use a selectable PDF or transcription. You can also import a JPEG, PNG or WebP photo. To read handwriting, consent to sending the image to a configured vision model, then compare its transcription with the original. With a text-only model, paste a transcription or import a text version.
2. **Grounded Q&A:** ask about the selected course. Click a source card beneath an answer to open the matched page, slide or excerpt. The popup keeps the supporting passage highlighted in its original context and offers actions such as downloading the original, asking about the page, studying the page, or practising one question.
3. **Conservative evidence:** unsupported or stale claims are marked as evidence gaps rather than silently cited. Sentence-by-sentence inline links are not part of this Beta.
4. **Practice and notes:** save a cited answer as a note, start practice from a knowledge point or original page, and keep the related conversation with the course.

![The Courses page offers a sample course, course creation and courseware import](images/beta/courses-en.png)

![A course answer with its supporting passage highlighted in the original source](images/beta/citation-popup-en.png)

## 4. Confirm plans, then track tasks

Open **更多 / More → 计划与复盘 (`/studio/plan`)** to review proposed review sessions. Proposals remain unconfirmed while you inspect or move dates. Choose **确认安排 / Confirm schedule** to create task cards. **导出 .ics / Export .ics** includes only confirmed, scheduled tasks that are still open. If none qualify, the file contains an empty calendar.

Open **任务 / Tasks (`/tasks`)** to filter and manage confirmed work and due practice. **复盘 / Review (`/studio/review`)** and **学法 / Study methods (`/studio/methods`)** are available from the same Plan & review area.

![The plan calendar with proposed review dates and separate controls for confirmation and calendar export](images/beta/plan-confirmation-en.png)

*The screenshots use fictional course materials and sample model responses.*

---

## 快速上手

从 [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases) 下载 Apple Silicon macOS 或 Windows x64 桌面包，按[桌面安装指南](INSTALL-DESKTOP.md)安装。Windows 缺少 WebView2 时需要联网下载。使用便携版请先安装 WebView2，再把整个 ZIP 解压到可写目录。源码开发请看[贡献指南](../CONTRIBUTING.md)。

### 五分钟路径

1. 首次打开默认进入 **今日学习**（`/studio`）画布。无需密钥即可试一张推理卡。
2. 打开示例，或导入一份有权使用的小文件。
3. 进入 **课程**（`/courses`），等待读取完成后查看原件。
4. 需要 AI 帮忙时，按提示连接模型，确认发送问题。收到带出处的回答后，点开出处卡对照原文。
5. 打开 **更多 → 计划与复盘**。如有提案，调整日期后点 **确认安排**，再导出 `.ics`。

### 1. 按需连接模型

查看原创《概率论入门》和虚构《合同法》示例、导入资料、手动规划任务都无需模型。尚未连接时，尝试发送问题会打开连接卡，草稿会保留。

- **云端预设**包括 DeepSeek、通义千问·百炼、Kimi、智谱 AI 和硅基流动。
- **自定义 OpenAI 兼容端点**需要填写接口地址、API 密钥和完整模型 ID。
- **本地模型**可使用实验性的 Ollama 或 LM Studio 接入。带出处回答要求支持工具调用。

点 **测试并连接** 会发送一条简短示例请求，不含课程资料，供应商可能计费。成功后连接会自动保存。回到草稿，点 **发送** 才会发出问题。[模型接入与费用](MODEL-COSTS.md#模型接入与费用)

> 安装版 Learner Studio 默认启用原文阅读模式（`DEEPTUTOR_SELECTED_READING=1`）。课程与主题资料库只需一个支持工具调用的聊天模型；只有显式使用旧版语义知识库时才需要另配 Embedding 模型。

### 2. 从「今日学习」开始

**今日学习（`/studio`）**是首页画布。可以记录灵感或疑问、打开示例空间、导入课件，或通过学习对话查看当前工作空间的跨课安排。

对话进行时，进度条（ActivityRail）显示当前回合的推理和工具调用进度。点 **停止** 可请求取消本轮。

当前顶部导航是 **今日学习 / 课程 / 任务 / 更多**。**课程（`/courses`）**是统一课程入口。

### 3. 在「课程」管理资料并核验出处

打开 **课程（`/courses`）**，进入或新建一门课程。课程页集中保存资料、知识点、考纲或学习路线、任务、笔记和对话。

1. **资料**：导入 PDF、PPTX、DOCX、Markdown 或纯文本，单文件上限 **25 MiB（26,214,400 B）**。超出时请拆分章节、压缩并保留文字层，或改用更小的文本版。扫描版 PDF 可能需要本地 RapidOCR 或已配置的 Tesseract。无法可靠识别时，请使用可选中文字的 PDF 或转写稿。也可以导入 JPEG、PNG 或 WebP 笔记照片。若需识别手写内容，先同意将图片交给已配置的视觉模型，再对照原件核对识别结果。使用纯文本模型时，可粘贴转写文字或导入文字版。
2. **带出处问答**：围绕所选课程提问。点击回答下方的出处卡，打开对应页、幻灯片或摘录。弹层会在原文上下文中高亮支持句，并提供下载原件、就这页提问、学习这一页或练一道等动作。
3. **保守证据**：无出处或过期的说法会标为证据缺口，不会静默伪装成引文。本 Beta 不包含逐句内联链接。
4. **练习与笔记**：将带出处回答保存为笔记，从知识点或原页开始练习，相关对话留在课程中。

![概率论复习课程的资料页，可查看讲义原件、核对第一条引文、继续添加文件。](images/beta/course-materials.png)

![带出处的课程回答已打开原文弹层，支持句在原文上下文中高亮](images/beta/citation-popup.png)

### 4. 先确认计划，再跟踪任务

打开 **更多 → 计划与复盘（`/studio/plan`）**查看复习安排提案。查看或调整日期时，提案保持待确认。点 **确认安排** 才会写入任务卡。**导出 .ics** 只包含已确认、已排期且未完成的任务。没有符合条件的任务时会得到空日历。

打开 **任务（`/tasks`）**筛选和管理已确认工作与到期练习。**复盘（`/studio/review`）**和**学法（`/studio/methods`）**可从同一计划与复盘区域进入。

![计划日历显示三条待确认提案、日期输入、「确认安排」和「导出 .ics」](images/beta/plan-confirmation.png)

*截图使用虚构课件和示例回答。*
