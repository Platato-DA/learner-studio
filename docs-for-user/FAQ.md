# Frequently asked questions

[简体中文](#常见问题) · [Quick start](QUICKSTART.md)

These are the five questions new student users ask most often. For platform requirements, see the [system requirements table](../README.md#system-requirements-and-install-tracks).

### 1. Can I try it without a model key?

Yes. Choose **Continue without a model** in first-run setup to open the original Probability and fictional Contract Law examples, import course materials up to 25 MiB (26,214,400 B) per file, and organize materials, tasks and manual plans. AI explanations, generated study-page sections and draft feedback need a configured model. [Connect a model](MODEL-COSTS.md)

### 2. What files can I import into a course?

The course-material importer accepts PDF, DOCX, PPTX, Markdown (`.md`, `.markdown`) and plain-text files up to **25 MiB (26,214,400 B) each**. Save legacy `.doc` or `.ppt` files as DOCX or PPTX first. A scanned image-only page has no text layer to cite and is marked unreadable; OCR-low-confidence pages must be checked against the original. Use files you have permission to store, quote and send to your chosen model.

### 3. Why does an answer have no citation, or why did a citation disappear?

Check that you asked in the intended course and that the material finished reading. General questions, unsupported claims, stale versions and unreadable pages are labelled as evidence gaps instead of being given false citations. If a file was replaced or removed, ask again against the current version. Click a source card to inspect the highlighted original passage before relying on an answer.

### 4. The wizard cannot connect to my model. What should I check?

Check the API key, exact model ID, endpoint permissions and provider balance. For a custom OpenAI-compatible endpoint, check the base URL as well. For Ollama or LM Studio, start the local server first and choose a model that supports tool calling for grounded answers. You can continue without a model and return to setup later; a connection test sends only a short sample prompt, not your course materials.

### 5. What leaves my computer, and where is my learning data?

Imported files, parsed text, notes, practice, drafts, settings, API credentials and local usage records stay on this computer. When you invoke an AI action, the configured endpoint receives the prompt and the study context needed for that request under that provider's terms. Optional search, download or integration tools contact the service you explicitly use. The installed Beta stores learning data by default in `~/Library/Application Support/Learner Studio/data`; **Settings → Data** shows the active folder and export/delete controls. [Privacy](PRIVACY.md)

---

## 常见问题

这是新学生用户最常问的 5 个问题。平台要求见[系统要求表](../README.zh-CN.md#系统要求与两条安装路径)。

### 1. 没有模型密钥能试吗？

能。首次启动选择「先不用模型」，即可打开原创《概率论入门》与虚构《合同法》示例、导入单文件不超过 25 MiB（26,214,400 B）的资料，并整理资料、任务和手动计划。AI 讲解、生成的学习页内容和草稿反馈需要配置模型。[模型接入](MODEL-COSTS.md#模型接入与费用)

### 2. 课程里能导入哪些文件？

课程资料导入支持 PDF、DOCX、PPTX、Markdown（`.md`、`.markdown`）和纯文本，单文件上限 **25 MiB（26,214,400 B）**。旧版 `.doc` 或 `.ppt` 请先另存为 DOCX 或 PPTX。无文字层的扫描图片页无法引用，会标为不可读；OCR 置信度低的页面需对照原件核对。只导入有权保存、引用或发给所选模型的材料。

### 3. 为什么回答没有出处，或出处后来不可用？

先确认提问时进入了目标课程，且资料已读取完成。通用问题、无证据说法、过期版本和不可读页面会标为证据缺口，不会伪装成引文。文件替换或移除后，请基于当前版本重新提问。依赖回答前，点击出处卡核对原文中高亮的上下文。

### 4. 向导连不上模型怎么办？

核对 API 密钥、完整模型 ID、端点权限和供应商余额；自定义 OpenAI 兼容端点还要检查接口地址。使用 Ollama 或 LM Studio 时先启动本机服务，并为带出处回答选择支持工具调用的模型。也可以先不用模型，之后再回到向导。测试连接只发送一条简短示例请求，不发送课程资料。

### 5. 哪些内容会离开电脑？学习数据存在哪里？

导入文件、解析文本、笔记、练习、草稿、设置、API 密钥和本机用量记录保存在这台电脑上。调用 AI 功能时，你配置的端点会收到本次提问及所需学习上下文，适用该供应商条款；主动使用搜索、下载或集成工具时，相应服务才会被访问。安装版默认把学习数据放在 `~/Library/Application Support/Learner Studio/data`；「设置 → 数据」显示当前目录并提供导出和删除控制。[隐私说明](PRIVACY.md#隐私与学习数据)
