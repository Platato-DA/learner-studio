# Changelog / 更新日志

## v0.9.0-beta.9 / 0.9.0b9 · 2026-12-28

### Ten more counterexamples

- Open any of the three cards on the study canvas and choose **All experiments**. The 13 built-in labs work without an API key. Try predicting how many positive tests are true positives, what happens when a shortcut opens or where rounding loses a digit.
- Enter a number, fraction or yes/no prediction where appropriate. Reveal the comparison, read the explanation and try another rule. Keyboard focus moves to the result when you are still waiting there.
- Slide self-checks now choose phrases from the visible text. Speaker notes remain available when reading the original material.

### More reliable study sessions

- Interrupted model responses retain their partial text and show a failure. Connection tests check the reply before saving a verified connection.
- Course imports coordinate writes across processes. Switching tabs preserves drafts, and compact chat layouts leave room for the activity bar.
- The offline pack checker accepts standard macOS temporary directories and still rejects explicitly linked inputs. See the [draft instructions](packs/SCHEMA.md) for macOS, Linux and Windows.

### 中文摘要

- 从画布三张入口卡中的任意一张打开「全部实验」，按学科选择 13 个免密钥反例实验。新题可输入数字、分数或选择是非，揭晓后查看讲解、换规则重算。
- 幻灯片自检只在正文中选词，阅读材料时仍能查看讲者备注。键盘揭晓后焦点移至结果，窄屏聊天也为活动栏留出空间。
- 模型回复中断时保留已有文字并标记失败，测试连接时核验实际回复。切换标签页可保留草稿，同课导入增加跨进程写入保护。
- 离线验包支持 macOS 系统临时目录，继续拒绝显式符号链接输入。各平台命令见[投稿指南](packs/SCHEMA.md)。

---

## v0.9.0-beta.8 / 0.9.0b8 · 2026-12-27

### Run Your Reasoning

- Switch between **Ask** and **Note** in one bar on the study canvas. Below it, three experiments let you predict an outcome, change one condition and compare the results. Try riding all the way home, changing which books count or testing whether a badge guarantees entry. All three work without an API key.
- A deterministic Python engine checks the examples in [`packs/`](packs/SCHEMA.md). From a source checkout, run `python -m deeptutor.packs check` offline with just the standard library. The checker reports which expected result differs from the calculation.

### Check a passage and return to the same conversation

- Open a new PDF, PowerPoint deck (`.pptx`) or Markdown handout. When the text is readable and a suitable phrase can be located, the self-check hides it automatically. Recall the missing words, then compare them with the original PDF page, extracted slide text or Markdown paragraph. You can also select a phrase yourself. There is no score.
- When enabled, the course tool `run_reasoning_lab` checks the active account, workspace, course and selected experiment before running it. A single-line activity view (`ActivityRail`) shows what ran and lets you inspect the details.
- Course and study-library links now check their respective conversation bindings and reopen the requested conversation. Drafts stay in place. An invalid link does not silently start a new conversation or send a message.
- This update adds no SQLite schema changes or production dependencies.

### 中文摘要

- **运行我的解法**　首页同一输入栏可切换「问助手」与「随手记」。下方三张免密钥实验卡分别用骑行、蓝封书和入场证演示平均速率、条件概率与必要条件。先猜答案，再改一个条件，看看结果如何变化。
- **离线复算**　在源码仓根目录运行 `python -m deeptutor.packs check`，确定性 Python 引擎只用标准库即可核对 `packs/` 中的示例，并指出预期与实算不符的位置。
- **讲义自检**　打开陌生的 PDF、PPTX 或 Markdown 讲义，遇到可读取、可定位的合适短语时自动遮词。回忆后，对照 PDF 原页、幻灯片提取文字或 Markdown 原段落核验。也可以手选词语，自检不打分。
- **课内工具与对话续接**　启用后，`run_reasoning_lab` 会核对账号、工作空间、课程与所选实验。单行活动栏可展开查看执行详情。课程和学习库分别校验会话归属，回到指定对话并保留草稿。无效链接不会自动新建对话或发送消息。
- 本次更新没有新增 SQLite DDL 或生产依赖。

---

## v0.9.0-beta.7 / 0.9.0b7 · 2026-12-23

### Learn first, connect AI on demand, and consolidated settings

- Enter the study canvas (`/studio`) directly without configuring an API key first. Asking an AI question opens an in-place connection dialog without losing your draft, and first-question setup or authentication failures recover in context.
- Model configuration is consolidated into a single **Model & Connections** sidebar entry while keeping advanced pages directly reachable. Changing the provider destination or domain clears masked saved credentials, and model-test or authentication errors show localized Chinese guidance with a direct link to settings instead of raw provider payloads.

### Keyless probability pilot and course grounding hardening

- Added a keyless, local deterministic introductory Probability Theory tutorial pilot inside the course page. Strict server- and client-side eligibility checks prevent negated course titles or incidental description mentions from triggering the pilot.
- Multi-paragraph **Model derivation** (`模型演算`) and **Quick quiz** (`随堂测验`) blocks now remain intact across blank lines until a new non-teaching heading switches the rest back to strict review. Course grounding rejects unknown or stale IDs, verb-free rewritten source values, and fabricated two-character Chinese quotations.
- Rejected draft text is omitted from persisted course review events and never replayed in later turns; when draft content is withheld, chat displays an honest notice instead of silently truncating the answer.

### Usability and experience polish

- Deleting a course now leaves uploaded materials unchecked by default, refreshes unrefreshed material counts in real time, and fails closed on HTTP 503 responses instead of guessing counts.
- Fixed 14 experience-audit issues: kept the mistake-editor action bar reachable on short viewports at 200% zoom, improved glass dialog opacity and disabled button contrast, distinguished impossible vs. invalid task-deadline prompts with focus guidance, added entry guidance for the 6-stage writing workbench, retired only the opened example card on the home canvas, and tightened the privacy commitment to two plain sentences.

### Engineering and cross-platform CI stability

- Decoupled chat response language options from the settings store subtree, trimming the `/chat` route budget footprint by 45 KB down to 977 KB.
- Passed the Tauri test signing password via `--password=` to eliminate sporadic failures on hyphen-prefixed random passwords, made sample PDF, act-boundary, and MinerU test cleanup deterministic, and aligned the Windows packaged Edge 5-step E2E suite with the updated model-setup and task-date alert copy.

### 中文摘要

- **先学起来、按需连接模型与设置侧栏收口**　免密钥即可直入学习画布（`/studio`）；发问时按需弹出就地连接窗口且不丢失草稿，首次提问遇到配置或认证失败可在原位恢复。模型配置收口为侧栏单一「模型与连接」入口并与高级设置分离；更换服务域名或目标地址时自动清除掩码密钥，连接测试与鉴权报错以中文说明呈现并直达设置页，不再暴露原始服务商报错载荷。
- **免密钥本地确定性概率论试点与讲义防编造加固**　在现有课程页内新增免密钥、本地确定性概率论入门教学试点，并通过前后端严格资格隔离排除否定课名与课程简介误命中。多段或含空行的「模型演算」与「随堂测验」教学块会完整保留，直到出现新的非教学标题才恢复严格审查；同时拦截未知或过期引用 ID、无动词原值改写及两字中文虚构引文。被拒草稿不再落入课程审查回执与下轮回放，并明确展示诚实的未展示提示。
- **26 卡体验体检 14 项修复与可用性提升**　删除课程时默认不勾选同步删除上传资料，实时同步未刷新资料数并在 503 异常时采用 fail-closed 保护。修复 200% 缩放矮屏下错题编辑区操作栏被遮挡问题，提升琉璃弹层不透明度与禁用按钮对比度；区分两类任务截止日期错误提示并聚焦引导，补齐 6 阶段写作工作台入口指引；首页仅撤下已打开的示例卡，并将隐私承诺精简为两句清晰说明。
- **工程与双平台 CI 稳定性加固**　将 `/chat` 回复语言选项与设置存储子树解耦，路由体积净降 45 KB 至 977 KB；桌面签名测试改用 `--password=` 传参以消除连字符随机口令偶发失败；加固示例 PDF、act 边界与 MinerU 清理确定性，并同步对齐 Windows 打包态 Edge 五步 E2E 校验。

---

## v0.9.0-beta.6 / 0.9.0b6 · 2026-12-14

### Desktop startup and retry

- The desktop app now waits up to 210 seconds by default for the interface and background service to become ready. After a slow shutdown it checks which launch is current, so an earlier failure cannot replace a successful retry.
- On macOS and other Unix systems, quitting clears the app’s own process group, including descendant processes that ignore a normal stop request. The launcher leaves shared process groups alone and rejects invalid process IDs.

### Chat after a lost connection

- If one or more disconnects before the first response frame leave delivery uncertain, chat shows **Submission not confirmed** within 30 seconds. After reconnecting, it checks the original submission ID, message and attachments together. Repeating this check will not submit a second copy.
- Chat can resume a submission after a lost background worker (`worker_lost`). If the model already failed, the check returns that result without another model call or charge. Choose **Retry** to run it again.
- HTTP status takes precedence over conflicting error text. A 503 means the service is unavailable, even if the message mentions a missing model. HTTP 408, read timeouts and streaming timeouts share the same timeout message. Empty replies no longer trigger a citation warning, and actions that allow an empty reply still work. Missing models, exhausted quotas and authentication errors link directly to model settings (`/settings/llm`).

### Course PDFs and image consent

- Text extraction covers up to 400 pages. From page 401 you see a limit notice and can still preview the original. Scroll a page at 200% zoom without moving the controls. Long filenames are shortened to fit the panel, and switching materials selects the first citation for the new file.
- On short slide decks, watermark removal uses layout and styling to keep black 12-point Chinese table headers and numbered labels such as `实验组1`. Generating study points one page at a time speeds up long chapters and reduces peak memory.
- **Send and read** stays disabled while the recipient is unknown or loading, if the service fails, or if the model, credentials or vision support are missing. Check model settings (`/settings/llm`) to fix the connection. The dialog shows the actual model behind an alias. Students without administrator access can check connection status and whether the model is local without seeing credentials. Only `localhost` and true loopback IP addresses count as local.
- Page reading and photo retries bind your confirmation to a 64-character hexadecimal recipient fingerprint. If the model changes, the request returns HTTP 409 without sending the image and asks you to confirm again.

### Canvas and draft images

- New cards use measured screen space and avoid the central input and Dock. Creating several cards keeps earlier cards in place without overlap. Resizing keeps cards clear of the Dock, zoom stops while a full card still fits, and **View list** reveals cards that do not fit.
- The extra model banner is gone from `/studio`. Guidance remains on `/courses`, and a high-contrast double ring shows keyboard focus.
- Drafts identify each course page snapshot by its source and a unique ID. They update the in-memory image only after the save transaction completes. A manual upload named `page-7.jpg` stays a regular attachment, tabs cannot swap page images, and a missing snapshot after refresh prompts you to attach it again.

### 中文摘要

- **桌面启动与重试**　桌面端默认最多等待 210 秒，让前后端都能完成启动。旧进程退出较慢时，应用会在退出后再次检查是否已有新的启动请求，避免旧错误覆盖已成功的重试。macOS 等 Unix 系统退出时会清理应用专属进程组，包括忽略正常退出请求的子孙进程。启动器不会整组终止共享进程，也拒绝无效进程号。
- **断网后的聊天**　发送后、收到首帧前断网或连续掉线，若仍无法确定是否送达，聊天会在 30 秒内显示「提交状态待确认」。恢复连接后，应用会一并核对原提交 ID、原消息和附件，多次核对也不会重复提交。后台任务失联（`worker_lost`）后可恢复原提交。若模型推理已经失败，自动核对只返回失败结果，避免重复调用和扣费，点击「重试」才会重新运行。
- 错误提示优先采用 HTTP 状态码。即使错误文字提到找不到模型，503 仍表示服务不可用。读取超时、HTTP 408 和流式回复超时统一提示超时。空白回复不会触发引文警告，允许空回复的操作仍可正常完成。找不到模型、额度用尽或认证失败时，可直达模型设置（`/settings/llm`）。
- **课件 PDF 与图片发送确认**　最多提取 400 页文字，从第 401 页起提示已达上限，仍可预览原页。放大到 200% 后可在页面内滚动，控件保持原位。长文件名会截短显示，切换课件时自动选中新文件的首条引文。
- 短课件依据版式和样式识别水印，保留 12 磅黑色中文表头和「实验组1」等编号内容。长章节改为按页生成知识点，速度更快，峰值内存更低。
- 确认接收方前无法点击「发送并读取」。加载中、服务故障、缺少模型或凭据、模型不支持视觉、接收方不明时都不会发送，可前往模型设置（`/settings/llm`）检查连接。弹窗会显示别名背后的真实模型名。非管理员也能查看连接状态和模型是否在本机运行，凭据不会显示。只有 `localhost` 和真实回环 IP 地址才算本地。读取页图和重试照片时，确认操作会绑定接收方的 64 位十六进制摘要。若模型已变更，请求会返回 HTTP 409，图片不会外发，需要重新确认。
- **画布与草稿页图**　新卡按实测屏幕占用范围落位，避开中央输入区和 Dock。连续建卡时旧卡不移动、卡片不重叠。调整窗口大小后仍会避开 Dock，缩放上限保证能放下完整卡片，画布满时可点「查看列表」找到其余卡片。`/studio` 已移除顶部重复的模型横幅，`/courses` 保留引导，键盘焦点用高对比双环标出。
- 草稿为每张课件页图明确记录来源和唯一快照 ID，保存事务成功后才更新内存中的图片。手动上传的 `page-7.jpg` 会保留为普通附件，多个标签页之间不会串图。刷新后若缺少快照，应用会提示重新附图。

---

## v0.9.0-beta.5 / 0.9.0b5 · 2026-12-12 · Reading PDF pages and asking about images / PDF 原页阅读与带图提问

### PDF text and original pages (PR #21)

- Use text angles, positions and repetition counts to filter diagonal and tiled watermarks and recurring headers and footers before applying the 6,000-character page limit.
- Show the original page with PDF.js by default in the materials drawer and citation dialog. Switch to extracted text at any time, turn pages without fetching the same PDF again and keep verified citations and their confirmation status when reprocessing the same file.

### Page images in course questions (PR #22, resolves #20)

- Choose **Read page image** and confirm the privacy prompt to send just that page to your configured vision model. Learner Studio saves the transcription as `visual_text` for that material version so course Q&A and **Study this page** can use scans and pages with low-confidence OCR.
- **Ask with image** attaches the current page to a chat draft. The image goes to the model only when you send the message. `CourseAnswerGate` accepts image-based explanations only if the model received the pixels and rejects fabricated page citations.

### Windows desktop testing (PR #19)

- Cover non-UTF-8 output and paths with Chinese characters and spaces in CI. Test a silent NSIS install, launch, shutdown and uninstall, then exercise five student workflows in Edge against the packaged app. Fix a race in the Windows test that opens the task input.

### 中文摘要

- PDF 提取时先根据文字角度、位置和重复次数过滤斜向水印、网格平铺水印及重复页眉页脚，再按每页 6,000 字符截断，给正文留出空间。
- 材料抽屉和引文弹窗默认用 PDF.js 展示原页，可随时切换到「提取文本」。在同一份 PDF 内翻页无需重复请求原件，重读同一文件后保留已核实的引文和确认状态。
- 点击「识别本页画面」并确认隐私提示后，才会把选中的这一页发给你配置的视觉模型。识别结果按材料版本保存到 `visual_text`，纯扫描页和 OCR 置信度低的页面也能用于课程问答和「学习这一页」。
- 「带画面提问」会将本页图片附到聊天草稿，点击发送后才交给模型。`CourseAnswerGate` 仅在模型确实收到图像时允许依据画面作答，并拦截伪造的页面引文。两项 PDF 改进解决了 #20 反馈的问题。
- Windows CI 新增三层验证，覆盖非 UTF-8 输出和含中文、空格的路径，实测 NSIS 静默安装、启动、退出和卸载，并用 Edge 在打包版上跑通五条学生流程。同时修复了 Windows 测试中打开任务输入框时的竞态。

---

## v0.9.0-beta.4 / 0.9.0b4 · 2026-12-10 · Learning-flow repair batch / 学习流程修复批次

### Learning flow reliability

- Shorten course span citation handles, resolve page-start shorthand, and keep multi-turn course citations stable with grounded math and table units.
- Give writing workbench structured model calls explicit reasoning headroom, keep verification checklist labels fully localized in Chinese, and fold reasoning traces by default.
- Preserve conversations and drafts while offline, recover cleanly when the network returns, and keep stopped or failed turns retryable and honestly labelled after reload, including on narrow screens.
- Validate impossible task dates before saving, summarize fully rejected items in mixed course uploads, keep new canvas cards above the dock, and let students reach model settings directly without configuring a model first.

### 中文摘要

- 课程溯源使用更短的句柄并支持页首简写；多轮引用、数学单位和表格单位保持稳定。
- 写作工作台为结构化模型调用预留推理余量，核验清单一律使用中文标签，推理轨迹默认折叠。
- 断网时保留会话与草稿，回网后自愈；失败或取消的轮次在刷新后仍诚实显示并可重试，窄屏也可见。
- 保存任务前校验非法截止日期；混合批量上传如实分拣完全拒绝的文件；画布新卡避开底部 Dock；未配置模型时也可直达配置页。

---

## 0.9.0-beta.3 / 0.9.0b3 · Windows desktop first-start hotfix / Windows 桌面首启热修复

### Windows desktop startup

- Keep the desktop shell draining sidecar stdout and stderr when localized Windows output is not valid UTF-8 or a log file cannot be opened; decode output lossily and continue redacting the one-time desktop handshake token.
- Force the managed sidecar process tree to `PYTHONIOENCODING=utf-8:replace` without changing a user's direct terminal code page, and make launcher console output fail open while continuing to drain child pipes.
- Detach backend and frontend children from the launcher's stdin control pipe so the desktop stdin EOF watcher cannot deadlock a Windows Python child during interpreter startup.
- Add Windows packaged-state first-start CI coverage: extract the portable build, repair the packaged virtual environment exactly as the shell does, complete the desktop readiness handshake and `/health` check, close stdin gracefully, verify listener/process cleanup and retain redacted diagnostics on failure.
- Upgrade the bundled web frontend to the Next.js `16.3.3` security floor (`16.4.6` in the regenerated lock), fixing the Windows-hosted unauthenticated remote-code-execution advisory `CVE-2026-75604` / `GHSA-p293-qw3h-jr36`.

### 中文摘要

- 桌面壳持续排空 sidecar 输出：本地化 Windows 输出即使不是合法 UTF-8，或日志文件暂时不可写，也不再提前关闭管道；一次性桌面握手 token 仍保持脱敏。
- 被桌面壳托管的 sidecar 进程树使用 `PYTHONIOENCODING=utf-8:replace`；用户直接在终端运行 CLI 的编码不被强制改写。Launcher 的非关键控制台输出失败时继续启动并持续排空子进程管道。
- 后端与前端子进程不再继承 Launcher 的 stdin 控制管道，避免 Windows Python 子进程在解释器启动阶段与 stdin EOF 监听形成死锁。
- Windows CI 新增打包态首启验证：解包便携版、按桌面壳逻辑修复虚拟环境、完成桌面就绪握手与 `/health` 检查、通过 stdin 优雅关闭，并检查端口与进程清理；失败时保留脱敏诊断日志。
- 内置 Web 前端升级至 Next.js `16.3.3` 安全基线（再生成锁文件中的实际版本为 `16.4.6`），修复 Windows 托管场景下的未认证远程代码执行公告 `CVE-2026-75604` / `GHSA-p293-qw3h-jr36`。

---

## 0.9.0-beta.2 / 0.9.0b2 · Beta security and installation remediation / Beta 安全与安装整改

### Security, privacy and installation transparency

- Disable the host subprocess sandbox fallback by default. Students must explicitly opt in through `sandbox_allow_subprocess` or `DEEPTUTOR_SANDBOX_ALLOW_SUBPROCESS=true`; container or bwrap isolation still takes precedence where available.
- Stop the knowledge-base health endpoint from exposing local absolute paths, raw exception text or Python tracebacks. Clients receive a stable error code and diagnostic ID while the server records only sanitized diagnostics.
- Preserve macOS provenance and Gatekeeper checks in the desktop installer: the generated installer no longer strips `com.apple.quarantine`, while retaining SHA-256 verification and deep code-signature validation.
- Document the zero-cost signing route transparently in English and Chinese: macOS beta builds remain ad-hoc signed without Apple notarization, and Windows artifacts remain unsigned until the planned free SignPath Foundation open-source signing approval. Both platforms now direct students through digest verification and the normal Gatekeeper / SmartScreen first-open flows.
- Align README, quick-start and macOS installation guidance with the actual 13 public desktop Release assets, removing dangling references to `install-online.sh`, wheel files, dependency locks and `RELEASE-COORDINATES.md`.

### Release quality and compliance

- Replace the draft Release body with bilingual student-facing download, checksum, signature-status, platform-boundary and feedback guidance; move maintainer latest-release warnings to the workflow summary.
- Fix Mermaid error recovery so a corrected diagram renders once after the debounce instead of racing duplicate renders.
- Correct installation recommendations in `requirements.txt`, ignore local MCP/private-key files, require an explicit MinerU checkout for the legacy fixture extractor, and record the MinerU official JSON fixture in the generated third-party notices.

### 中文摘要

- 默认关闭主机子进程沙箱回退；学生必须通过设置或环境变量显式授权，容器或 bwrap 隔离仍优先。
- 知识库健康检查不再泄露本机绝对路径、原始异常或 Python 堆栈，客户端只收到稳定错误码和诊断 ID。
- macOS 安装器保留系统来源与 Gatekeeper 检查，不再删除隔离属性，同时保留 SHA-256 与代码签名验证。
- 中英双语透明说明零付费签名路线：macOS Beta 仍为 ad-hoc 签名且未公证，Windows 制品在免费 SignPath Foundation 开源签名获批前未签名；两平台均引导学生先验摘要再走系统正常放行。
- 对齐 README、快速上手与 macOS 安装文档和实际 13 件桌面 Release 资产，移除不存在的终端安装附件链接。
- Release 正文改为面向学生的双语下载指引；修复 Mermaid 错误恢复重复渲染；补齐依赖注释、忽略规则、MinerU fixture 参数与第三方声明。

---

## 0.9.0b1 · Beta candidate / Beta 候选

The project and package use their working Beta name (`learner-studio`, `0.9.0b1`) for this candidate. The external candidate attachment `RELEASE-COORDINATES.md` identifies the exact build and its asset SHA-256 checksums.

### Course materials and public builds

- Add several course files at once, see which files need attention and retry an individual upload. An original note photo stays on the device until you agree to send it to the configured vision model for transcription.
- Public build checks verify the compiled pages for courses, chat, tasks, practice, the reading desk and settings. The packaged Python modules are compared byte for byte with the corresponding release source.

### Writing workbench, desktop shell and appearance

- **Structured paper/report writing workbench:** Six stages with three human gates and direction lock; personal writing-style restoration and de-templated polishing; a transparent three-state first-hand-verification ledger; local review and targeted revision constrained to the original excerpt length; real-font layout measurement for page count and short tail lines; standards-compliant Word/PDF export.
- **Offline desktop shell:** Apple Silicon macOS and Windows x64 packages bundle Python 3.12, Node.js 22.23.1, the backend and the web interface, so students do not need a source checkout or package manager.
- **Built-in one-click in-place updater:** Signed desktop builds verify Ed25519-signed update packages and versions, do not offer downgrades, support ordered multi-endpoint failover, stop local services before overwriting the same installation and restarting, preserve the separate study-data home, and avoid duplicate apps.
- **Four consistent appearances and instant preferences:** Default, Cream, Dark and Glass span app surfaces and the desktop native titlebar; appearance, language and code-block preferences apply immediately.

### Identity, license and upload boundaries

- **Learner Studio identity:** User-facing surfaces (CLI help, startup banner, web settings About section, package metadata) now present the product as Learner Studio. Learner Studio is licensed **AGPL-3.0-only**; it is built on upstream DeepTutor v1.6.15, which remains Apache-2.0, and the CLI help, `--help` output and Settings → About state both facts. The `deeptutor` command remains as a compatibility alias.
- **25 MiB upload boundary with actionable guidance:** Course-material uploads are limited to **25 MiB (26,214,400 bytes) per file**. The web app checks size, type and empty files *before* transmitting anything, and oversize files are refused with actionable next steps (split by chapter, compress keeping the text layer, or use a smaller text version) in both English and Chinese — never a retry-only dead end, never raw backend debug strings. The server enforces the same boundary independently and returns machine-readable rejection codes.
- **Platform support boundary:** The terminal installer supports only Apple Silicon macOS. Desktop offline packages are provided for Apple Silicon macOS and Windows x64. macOS offline installation and in-place upgrade have passed real-machine acceptance; Windows x64 support evidence is bounded by the first public `windows-latest` CI validation and is not a Windows real-machine acceptance claim. Linux is not a supported end-user target in this beta.

### Courses, tasks and review

- The four navigation entries are **Today's learning**, **Courses**, **Tasks** and **More**. Start from the canvas, organize materials inside a course, then open your tasks or review calendar. Saved course-library links still open the matching course.
- **Study desk workflow:** Import PDF, PPTX, DOCX, Markdown or plain-text originals directly into course or standalone topic libraries; toggle active sources (including opt-in linked notebooks and read web sources); open clickable page/slide/excerpt source cards with surrounding context and download link; save cited answers to library notes (retained across restarts); generate source-scoped quizzes and mind maps; and open library-scoped learning paths.
- Open a source card below a course answer to see the original passage. A shortened reference works when it matches a passage selected for that question. Exact references take priority.
- When only part of an answer can be verified, the answer shows the supported passages. If a number conflicts with the source or the materials do not cover the question, the answer explains the gap. Calculated probabilities also need source evidence that connects the event to its conditions.
- You can open a citation while an answer is still arriving. The source stays open and keeps keyboard focus when the answer finishes. Press `Escape` to return to the button that opened it.
- Clear the pending-confirmation filter in Tasks to see all tasks again. Links between Tasks and the Study desk keep your workspace, and the cross-course schedule lists work due in that workspace.
- To follow up on a note, quiz or mind map, create a task in **Tasks**. A direct shortcut is planned for a later release.

### Model setup, installation and data

- **Custom OpenAI-compatible endpoints in Setup:** `/studio/setup` supports entering, testing and saving custom OpenAI-compatible endpoints using three fields (**Base URL**, **API key**, **Model ID**) directly inside the streamlined wizard, restores sample-space navigation, and automatically sends a stable `x-opencode-session` header for OpenCode Go endpoints.
- **Chat-only Study desk default:** Installed Learner Studio wheels default `DEEPTUTOR_SELECTED_READING=1` (while respecting explicit environment overrides), enabling course and topic libraries to import, retrieve and cite originals with a chat model alone. Legacy semantic knowledge bases still require an embedding model if enabled explicitly.
- **Local-first defaults:** Isolated data directory separate from upstream DeepTutor, local-only bind by default, local usage/cost estimator, learning data backup/restore and deletion controls, and `0600` credential file protection.

### Installation and diagnostics

- Use `learner-studio status` to check a local launcher and `learner-studio doctor --home <folder>` to inspect a separate study folder. The installer includes the verified uv executable for optional dependencies.

- Use the offline desktop package as the primary student installation path; see the [desktop installation guide](docs-for-user/INSTALL-DESKTOP.md). The advanced Terminal installer supports only Apple Silicon macOS, verifies the wheel and dependency lock before installation, and offers PyPI or the Tsinghua HTTPS mirror. [macOS installation guide](docs-for-user/INSTALL-MACOS.md)
- Find this build's Corresponding Source under **Settings → About** or use the installed CLI's `learner-studio source`.

---

### 中文摘要

- 在课程内可一次添加多份文件，查看失败文件并单独重试。识别手写照片前会询问是否把原图发给已配置的视觉模型。
- 打包时核对课程、对话、任务、练习、阅读和设置页面的编译文件，并逐一比对 wheel 内 Python 模块与本版对应源码。

- **结构化论文/报告写作工作台**：6 个阶段、3 道人工门禁与方向锁定；个人文风还原和去模板化润色；一手核验三态透明台账；本地审查与按等长约束进行的定点修改；真实字体排版测量页数和短尾行；导出符合规范的 Word/PDF。
- **离线桌面壳**：Apple Silicon macOS 与 Windows x64 包内置 Python 3.12、Node.js 22.23.1、后端和网页界面，学生无需源码仓或包管理器。
- **内置一键原地更新器**：签名桌面版验证 Ed25519 签名更新包与版本，不提供降级，支持按顺序多端点故障切换；覆盖同一安装位置并重启前会停止本地服务，保留独立学习数据目录，不生成重复应用。
- **四套全应用外观与即时偏好**：默认、奶油、深色、琉璃（Default/Cream/Dark/Glass）覆盖应用表面和桌面原生标题栏；外观、语言和代码块偏好即时生效。

- **本机诊断**：`learner-studio status` 显示启动状态，`learner-studio doctor --home <目录>` 检查指定学习目录。终端安装器自带已验证的 uv，可用于安装可选组件。

- **学习入口**：从「今日学习」画布进入学习，在「课程」整理课件、打开原文，在「任务」查看安排，从「更多」进入日历与复习。已保存的课程资料库链接会打开相应课程。
- 从回答下方的出处卡可以核对原文。简写的引文只有能匹配本次所选资料中的段落时才会显示。部分内容有依据时，回答保留能核实的段落。数字与原文不符、资料未涵盖问题，或推算概率所需的条件无法核实时，回答会说明缺少哪些依据。
- 回答生成期间也可以打开出处卡。回答结束时原文弹窗仍保留键盘焦点，按 `Escape` 可回到打开它的按钮。
- **模型与安装边界**：精简启动向导并原生支持填三字段（接口地址、API 密钥、模型 ID）接入自定义 OpenAI 兼容端点（含 OpenCode Go 稳定会话头兼容）与无模型路径；安装版 wheel（SHA-256 见候选坐标附件）默认启用原文阅读模式（无需 Embedding 模型）。终端安装器仅支持 Apple Silicon macOS；桌面离线包提供 Apple Silicon macOS 与 Windows x64。macOS 离线安装与原地升级已通过实机验收；Windows x64 支持证据以首次公开仓 `windows-latest` CI 验证为边界，不是 Windows 实机验收。本 Beta 不把 Linux 作为终端用户目标。
- **安装与对应源码**：学生优先按[桌面安装指南](docs-for-user/INSTALL-DESKTOP.md)使用离线包；高级用户可按 [macOS 安装指南](docs-for-user/INSTALL-MACOS.md#macos-安装指南) 使用终端安装。使用 `.sha256` 与候选坐标附件核对制品。可在「设置 → 关于」下载与运行版本对应的源码。
