<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->
# Learner Studio

[简体中文](README.zh-CN.md) · [Quick start](docs-for-user/QUICKSTART.md) · [Changelog](CHANGELOG.md)

**Run your reasoning. Find where it breaks.**

Ride out at 30 km/h for one hour, then back at 10 km/h for one hour. No stops.
Your average speed is 20 km/h. Now keep riding until you get home. **Still 20?**

<details>
<summary>Make a guess, then check the two clocks</summary>

It takes three hours to ride back. Averaging the two speeds still gives **20**.
The whole trip covers 60 km in four hours. **60 ÷ 4 = 15 km/h.**
You spent more time at the slower speed.

</details>

Learner Studio is a local-first, bilingual study workbench. Open **Today’s learning → Run your reasoning** and pick any of the three cards. Use **All experiments** inside the workbench to explore 13 counterexamples across disciplines. Predict an outcome, reveal the comparison and try another rule. No API key is needed.

![Which books count? Giving 30 more books blue covers changes the fraction with a star from 8/10 to 8/40.](docs-for-user/images/reasoning/books.png)

<details>
<summary>See the three cards, the ride home, the badge counterexample and a slide self-check</summary>

![The home canvas with the Ask and Note bar above the three experiment cards](docs-for-user/images/reasoning/studio.png)

![The two clocks show one hour out and three hours back when the rider returns home](docs-for-user/images/reasoning/ride.png)

![A badge holder stays outside. Entry requires a badge, but a badge does not imply entry.](docs-for-user/images/reasoning/badge.png)

![The missing condition highlighted in the text extracted from slide 3](docs-for-user/images/reasoning/source.png)

</details>

- **No model needed.** Run `python -m deeptutor.packs check` from the repository root to verify all 13 built-in counterexample labs, from conditional probability and high-dimensional geometry to computing, game theory and law.
- **Your own notes.** Hide a phrase, recall it, then check the original PDF page, extracted slide text or paragraph. Some files need manual selection. The self-check is ungraded.
- **Optional AI.** Connect a model and choose what to send for wider tutoring. A remote provider may receive the question and included material and may charge for use.

[Inspect the case](packs/examples/ride.home.json) · [Change one answer and reproduce the failure](packs/SCHEMA.md) · [Contribute a counterexample](CONTRIBUTING.md#contribute-a-study-pack)

The command runs on your computer. In the app, the backend processes lab requests on the machine hosting it, which can be a remote server.

The current beta also includes a structured paper/report writing workbench, an offline desktop shell with a signed one-click in-place updater, and four consistent whole-app appearances with instant preferences.

Learner Studio is licensed under **AGPL-3.0-only**. It is built on [DeepTutor v1.6.15](https://github.com/HKUDS/DeepTutor/tree/v1.6.15), which remains under the upstream Apache-2.0 license; the upstream license and notices continue to cover the upstream portions. See [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attribution.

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

*These desktop screenshots use fictional materials and sample responses.*

![A course answer with its supporting passage highlighted in the original source](docs-for-user/images/beta/citation-popup-en.png)

![The plan calendar with proposed review dates and controls to confirm the schedule or export it to a calendar](docs-for-user/images/beta/plan-confirmation-en.png)

## Install Learner Studio

### 1. Desktop app — recommended for students

Download the offline desktop package for Apple Silicon macOS or Windows x64 from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases), then follow [Desktop installation](docs-for-user/INSTALL-DESKTOP.md) and the [macOS notes](docs-for-user/INSTALL-MACOS.md). The package embeds Python 3.12, Node.js 22.23.1, the backend and the web interface, so installation does not require a source checkout or package manager. Signed desktop builds include a one-click in-place updater: it verifies Ed25519 update signatures, protects against downgrades, can fail over across configured endpoints, stops local services before replacing the same installation, restarts the app, preserves the separate study-data home, and does not create a duplicate app.

macOS offline installation and in-place upgrade have passed real-machine acceptance. Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; that is not Windows real-machine acceptance. Linux is not a supported end-user target in this Beta.

### 2. What the public Release contains

The **0.9.0-beta.8** release is designed to include 13 offline desktop assets for Apple Silicon macOS and Windows x64: `Learner-Studio-0.9.0b8-macos-arm64.dmg`, `Learner-Studio-0.9.0b8-macos-arm64.app.tar.gz`, `Learner-Studio-0.9.0b8-windows-x64-setup.exe`, `Learner-Studio-0.9.0b8-windows-x64-portable.zip`, `install-desktop-macos.sh`, updater signature/manifest files where enabled, and matching `.sha256` sidecars. It does not publish `install-online.sh`, a Python wheel, `macos-arm64-py312-core.lock.txt`, or `RELEASE-COORDINATES.md`; do not download those names from the Release page.

- **Students:** use the actual desktop files listed in [Desktop installation](docs-for-user/INSTALL-DESKTOP.md) and verify the `.sha256` sidecars before opening or installing.
- **Source developers and contributors:** follow [Contributing](CONTRIBUTING.md) on a machine with Python 3.12 and Node.js 22 LTS, install the checkout with `uv pip install -e ".[dev]"`, and install web dependencies with `npm ci --legacy-peer-deps`. The source workflow is a development path, not the public end-user install path.

The running build offers its **Corresponding Source** in **Settings → About** or through the `learner-studio source` command in a source/terminal installation.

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

- **The public Beta is distributed as offline desktop packages.** Desktop offline packages are provided for Apple Silicon macOS and Windows x64. macOS offline installation and in-place upgrade have passed real-machine acceptance; Windows x64 evidence is bounded by the first public `windows-latest` CI validation and is not real-machine acceptance. Linux is not a supported end-user target in this Beta.
- **Scanned image-only pages** have no text layer to cite; this Beta marks them honestly as unreadable rather than recognizing them. Use a text-selectable PDF or a permitted text copy where one exists.
- **Local models are experimental** and require tool calling for grounded answers.
- **Sentence-by-sentence inline citations** are not part of this Beta; use the source cards and original-context popup.

[FAQ](docs-for-user/FAQ.md) · [Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md)

*Compatibility: the legacy `deeptutor` command remains available.*
