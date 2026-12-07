# Privacy and learning data

[简体中文](#隐私与学习数据) · [Model setup and cost](MODEL-COSTS.md)

## On your computer

learner studio runs on the same computer as your browser and listens locally by default. Imported files, parsed course text, practice, notes, saved drafts, learning settings, API credentials and model usage records are stored locally. An ordinary course import and manual study plan do not require a cloud model. The app keeps local usage statistics; these are for your own reference.

For the installed Beta, the data folder is here by default.

| System | Default data folder |
| --- | --- |
| macOS | `~/Library/Application Support/Learner Studio/data` |
| Windows | `%APPDATA%\Learner Studio\data` |

Linux is not a supported end-user target in this Beta.

**Settings → Data** shows the folder currently in use. On the local single-user installation, use **Open data folder** to open it in your file manager.

## What goes to a service

- **Model requests.** When you ask for AI help, the configured model endpoint receives the prompt and the material needed for that request. Examples include readable course excerpts, an attachment you select, relevant conversation context, study preferences, or the saved draft and rubric you choose to review. A configured voice, image, embedding or other service can receive the content you explicitly process with it. The service's data terms apply.
- **Setup tests.** A model test sends a short test prompt and authenticates to the chosen provider. It does not send course materials. Detecting an installed local model checks the local service.
- **Optional tools.** Search, integrations or downloads you start can contact their services. A search provider can receive the query. Review an integration's destination before enabling it.
- **Reading a note photo.** Importing stores the original locally. If you ask your vision model to transcribe it, the app sends a resized copy of the image to that provider.
- **Installation.** Installing or updating from a package index and downloading a model require a network connection. The first install can download Python, Node.js and dependencies through their respective installers.

Use files you have permission to store, quote and send to your chosen model or tools. Keep API keys, provider settings and study exports private.

## Data controls

In **Settings → Data**, you can export selected data, preview a learning backup before restore, and inspect the categories covered by **Delete my learning data**. Exported archives may contain original files and private text. Save them somewhere only you can access.

**Delete my learning data** covers the categories listed on that screen for the current scope. Type `delete` to confirm. The screen also lists items outside its scope, such as saved backups, standalone notebook entries, task cards, account settings and provider-side records. Remove those copies at their source when you no longer need them. Uninstalling preserves learning data. [Detailed deletion scope](LEARNER-DATA-SCOPE.md)

---

## 隐私与学习数据

learner studio 在你自己的电脑上运行，默认只接受本机连接。导入文件和解析结果、练习、笔记、草稿、学习设置、模型密钥和用量记录保存在本机。普通课件导入和手动安排计划无需云模型。模型用量统计供你在本机查看。

安装后的默认位置是 macOS 的 `~/Library/Application Support/Learner Studio/data` 或 Windows 的 `%APPDATA%\Learner Studio\data`。本 Beta 不把 Linux 作为终端用户目标。在「设置 → 数据」可查看当前目录。本机单人模式可点击「打开数据目录」。

- **使用模型时。** 你配置的模型会收到本次问题和所需的资料，例如课件片段、主动选择的附件、相关对话、学习偏好，或用于反馈的已保存草稿与评分要求。主动使用其他服务时，它会收到你指定处理的内容。相关数据适用该供应商的条款。
- **测试连接时。** 会给选定供应商发一条简短的测试请求并验证密钥，无需发送课件。检测已装的本地模型时仅连接本机服务。
- **使用可选工具时。** 主动发起的搜索、集成和下载可以访问相应服务。搜索服务可能收到查询词。
- **识别笔记照片时。** 导入会把原图保存在本机。同意使用视觉模型识别后，应用会向该模型服务发送一份缩小后的图片。
- **安装和更新时。** 下载软件、依赖和本地模型需要联网。

只导入有权保存、引用或发给指定供应商的材料。请妥善保存密钥、配置和学习备份。

「设置 → 数据」支持导出、恢复预览与删除。删除前会显示当前范围包含和保留的类别，并要求输入 `delete`。独立笔记、任务卡、账号设置、学习备份和供应商已经接收的信息，需要在各自位置管理。卸载软件会保留学习数据。[详细删除范围](LEARNER-DATA-SCOPE.md)
