<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->
# Learner Studio

[简体中文](README.zh-CN.md) · [Quick start](docs-for-user/QUICKSTART.md) · [Changelog](CHANGELOG.md)

**Study from your own materials, and know what to study next.** Learner Studio is a local-first, bilingual learning workspace for university students and adult self-learners. Your originals are stored on your computer. Connect a model of your choice to ask course questions, then open the cited page to check each answer.

The current beta also includes a structured paper/report writing workbench, an offline desktop shell with a signed one-click in-place updater, and four consistent whole-app appearances with instant preferences.

Learner Studio is licensed under **AGPL-3.0-only**. It is built on [DeepTutor v1.6.15](https://github.com/HKUDS/DeepTutor/tree/v1.6.15), which remains under the upstream Apache-2.0 license; the upstream license and notices continue to cover the upstream portions. See [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attribution.

![Courses in English, ready to open the sample course or import courseware](docs-for-user/images/beta/courses-en.png)

*The screenshots use fictional course materials and sample model responses.*

## Four entries for one study loop

1. **今日学习 / Today’s learning (`/studio`)** — Capture quick ideas or doubts on the canvas, open the original Probability and fictional Contract Law examples, import courseware, and ask the study chat what is due across the active workspace.
2. **课程 / Courses (`/courses`)** — The unified course entry. Create and manage courses and self-study goals; open one course page for materials, knowledge points, syllabus or roadmap, tasks, notes and conversations; import documents, slides, text files or note photos; ask grounded questions; and start source-scoped practice.
3. **任务 / Tasks (`/tasks`)** — Review, filter and schedule study tasks, switch between list and board-style work, and open due practice.
4. **更多 / More** — Open your study calendar, review exercises, settings and help.


## What you can do in five minutes

After installation and first launch:

1. **Minute 1 — choose a language and a model path.** Connect a cloud or OpenAI-compatible model, detect an experimental local model, or choose **Continue without a model**.
2. **Minute 2 — start safe.** From **今日学习**, open an example space or import a small file you have permission to use.
3. **Minute 3 — check the source.** Open **课程**, wait for the material to finish reading, and compare the first citation with the original passage.
4. **Minute 4 — verify an answer.** With a model connected, ask a course question and click a source card; the popup shows the matched passage highlighted in context. Without a model, inspect the examples and organize your materials first.
5. **Minute 5 — confirm a plan.** Open **更多 → 计划与复盘**, review the unconfirmed proposal, adjust a date if needed, then choose **确认安排** or export `.ics`. Nothing is written to Tasks before confirmation.

![A course answer with its supporting passage highlighted in the original source](docs-for-user/images/beta/citation-popup-en.png)

![The plan calendar with proposed review dates and controls to confirm the schedule or export it to a calendar](docs-for-user/images/beta/plan-confirmation-en.png)

## Install Learner Studio

### 1. Desktop app — recommended for students

Download the offline desktop package for Apple Silicon macOS or Windows x64 from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases), then follow [Desktop installation](docs-for-user/INSTALL-DESKTOP.md). The package embeds Python 3.12, Node.js 22.23.1, the backend and the web interface, so installation does not require a source checkout or package manager. Signed desktop builds include a one-click in-place updater: it verifies Ed25519 update signatures, protects against downgrades, can fail over across configured endpoints, stops local services before replacing the same installation, restarts the app, preserves the separate study-data home, and does not create a duplicate app.

macOS offline installation and in-place upgrade have passed real-machine acceptance. Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; that is not Windows real-machine acceptance. Linux is not a supported end-user target in this Beta.

### 2. Advanced install tracks

Terminal fast install and source development are advanced paths for users who need them. The terminal installer supports only Apple Silicon macOS.

| Requirement | Terminal install — supported public Beta | Source development — contributor workflow |
| --- | --- | --- |
| Computer | Apple Silicon Mac in a native arm64 Terminal. For this terminal-install path, Intel macOS, Windows and Linux are not supported end-user targets. | A contributor machine with Python 3.12 and Node.js 22 LTS. This workflow is for development and does not turn any other OS into a supported end-user install. |
| Runtime | The Release `install-online.sh` downloads and verifies pinned Node 22.23.1, uv 0.12.4 and CPython 3.12.13 in a private installation directory; no `sudo`. | Install the checkout with `uv pip install -e ".[dev]"` and web dependencies with `npm ci --legacy-peer-deps`. |
| Start | `"$HOME/.learner-studio-install/current/bin/learner-studio" start` | `uv run --no-project learner-studio start --dev` for the integrated source run; for frontend iteration, run the backend and `(cd web && npm run dev)` in the source checkout. |
| Network | Required while the installer downloads and verifies dependencies. Cloud model use is optional and uses the provider you configure. | Required to install dependencies. Standard development checks can use fixtures or a local model double; no real model key is required. |
| Model | Optional for examples, imports and manual plans. Cloud presets, custom OpenAI-compatible endpoints, and experimental Ollama / LM Studio are supported in setup; grounded answers need a tool-capable chat model. | Same model surface, plus local test doubles for offline development. |

**Terminal users** should follow the [Apple Silicon macOS one-click fast install](docs-for-user/INSTALL-MACOS.md): download the Release `install-online.sh`, wheel, `macos-arm64-py312-core.lock.txt`, and their `.sha256` sidecars, verify the sidecars, then run the installer. The installer also verifies the wheel and lockfile before installing hash-locked dependencies.

**Source developers** should follow [Contributing](CONTRIBUTING.md). The source workflow is not the public end-user install path and does not change the Apple Silicon macOS terminal-install boundary.

The running build offers its **Corresponding Source** in **Settings → About** or by running `"$HOME/.learner-studio-install/current/bin/learner-studio" source`.

## What you can do

- **Verify course answers against your files.** Import PDFs, slides (`.pptx`), Word documents (`.docx`), Markdown, plain text or note photos (JPEG, PNG, WebP) — up to **25 MiB (26,214,400 B) per file**. Choose a course, ask questions, and click source cards to open the matched page, slide or section with surrounding context.
- **Write papers and reports in a structured workbench.** Six stages and three human gates lock the direction before dependent work proceeds. Writing samples inform personal-style restoration and de-templated polishing. First-hand verification is tracked in a transparent three-state ledger: needs human check, verified against a primary source, or secondary-cited. Review locally and use targeted revision constrained to the original excerpt length, with character deltas shown; real-font layout measurement reports page count and short tail lines; export standards-compliant Word/PDF.
- **Update signed desktop builds in place.** One click checks configured HTTPS endpoints in order, verifies the Ed25519 signature and signed version, does not offer downgrades, stops local services before overwriting the same installation, restarts the app, preserves the separate study-data home, and avoids duplicate app copies.
- **Use four consistent appearances.** Default, Cream, Dark and Glass span app surfaces and the desktop native titlebar; appearance, language and code-block preferences apply immediately.
- **Read conservative citation and numeric results.** Explicitly supported claims can publish with source cards; uncited independent assertions, unreadable scanned pages, outdated versions, and derived probability claims whose condition/event correspondence cannot be verified are flagged as evidence gaps rather than guessed. Sentence-by-sentence inline links are not part of this Beta.
- **Turn reading into practice and notes.** Save cited answers as notes, start practice from a knowledge point or original page, and keep course conversations with the course instead of losing them in a separate desk.
- **Plan without silent writes.** Cross-course scheduling surfaces what is due in the current workspace. Plan proposals stay unconfirmed while you review or move dates; only **Confirm schedule** writes task cards, and **Export .ics** produces a calendar file.
- **Start without a model.** Examples, imports, organization and manual planning work before you connect a key. AI explanations, generated study-page sections and draft feedback need the model you configure.
- **Use one chat model for course libraries.** The installed wheel defaults to original-source reading mode (`DEEPTUTOR_SELECTED_READING=1`), so course and topic libraries do not require a separate embedding model. Legacy semantic knowledge bases still require one if explicitly enabled.

## Models, costs and privacy

Learner Studio runs locally with no built-in telemetry. Originals and model settings are stored locally. Asking a question sends your prompt and selected context to the provider you configured. Reading a note photo with a vision model sends the image after you agree. See [Model setup and costs](docs-for-user/MODEL-COSTS.md) and [Privacy](docs-for-user/PRIVACY.md).

Preset cloud providers include DeepSeek, Qwen, Kimi, Zhipu AI and SiliconFlow. Setup also accepts custom OpenAI-compatible endpoints and experimental local models through Ollama or LM Studio.

Use `learner-studio provider login openai-codex` for OAuth, `learner-studio provider login github-copilot` for GitHub device login, or `learner-studio provider login codebuddy` to validate the optional CodeBuddy SDK session and start sign-in when needed. See the [provider CLI guide](deeptutor_cli/README.md#provider--提供方认证--校验).

## Current Beta limits

- **Terminal install remains Apple Silicon macOS only.** Desktop offline packages are provided for Apple Silicon macOS and Windows x64. macOS offline installation and in-place upgrade have passed real-machine acceptance; Windows x64 evidence is bounded by the first public `windows-latest` CI validation and is not real-machine acceptance. Linux is not a supported end-user target in this Beta.
- **Scanned image-only pages** have no text layer to cite; this Beta marks them honestly as unreadable rather than recognizing them. Use a text-selectable PDF or a permitted text copy where one exists.
- **Local models are experimental** and require tool calling for grounded answers.
- **Sentence-by-sentence inline citations** are not part of this Beta; use the source cards and original-context popup.

[FAQ](docs-for-user/FAQ.md) · [Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md)

*Compatibility: the legacy `deeptutor` command remains available.*
