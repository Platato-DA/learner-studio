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

- **No model needed.** From the repository root, run `python3.12 -m deeptutor.packs check` on macOS or Linux, or `py -3.12 -m deeptutor.packs check` in Windows PowerShell. The standard library is enough to verify all 13 built-in counterexample labs, from conditional probability and high-dimensional geometry to computing, game theory and law.
- **Your own notes.** Hide a phrase, recall it, then check the original PDF page, extracted slide text or paragraph. Some files need manual selection. The self-check is ungraded.
- **Optional AI.** Connect a model and choose what to send for wider tutoring. A remote provider may receive the question and included material and may charge for use.

[Inspect the case](packs/examples/ride.home.json) · [Change one answer and reproduce the failure](packs/SCHEMA.md) · [Contribute a counterexample](CONTRIBUTING.md#contribute-a-study-pack)

The command runs on your computer. In the app, the backend processes lab requests on the machine hosting it, which can be a remote server.

The beta also includes a structured writing workbench, offline desktop packages and four app appearances.

Learner Studio is licensed under **AGPL-3.0-only**. It is built on [DeepTutor v1.6.15](https://github.com/HKUDS/DeepTutor/tree/v1.6.15), which remains under the upstream Apache-2.0 license; the upstream license and notices continue to cover the upstream portions. See [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attribution.

## Four entries for one study loop

1. **今日学习 / Today’s learning (`/studio`)** — Capture quick ideas or doubts on the canvas, open the original Probability and fictional Contract Law examples, import courseware, and ask the study chat what is due across the active workspace.
2. **课程 / Courses (`/courses`)** — The unified course entry. Create and manage courses and self-study goals; open one course page for materials, knowledge points, syllabus or roadmap, tasks, notes and conversations; import documents, slides, text files or note photos; ask grounded questions; and start source-scoped practice.
3. **任务 / Tasks (`/tasks`)** — Review, filter and schedule study tasks, switch between list and board-style work, and open due practice.
4. **更多 / More** — Open your study calendar, review exercises, settings and help.


## What you can do in five minutes

Try this route after installation. You can start without a model.

1. **Open the canvas.** The app starts on **Today’s learning** (`/studio`) by default. Try a reasoning card or open an example course.
2. **Bring a source.** Import a small file you have permission to use. In **Courses**, wait for reading to finish and open the original.
3. **Ask when ready.** If a question prompts you to connect a model, choose **Test and connect**. A successful test saves the connection. Review your draft and send it yourself.
4. **Check the answer.** During an active chat, the progress bar (ActivityRail) shows the current turn’s reasoning and tool activity. **Stop** requests cancellation. When an answer has a source card, open it to compare the highlighted passage with the original.
5. **Schedule a review.** Under **More → Plan & review**, adjust a proposal if available and choose **Confirm schedule**. You can then export confirmed, scheduled tasks that are still open as `.ics`.

*These desktop screenshots use fictional materials and sample responses.*

![A course answer with its supporting passage highlighted in the original source](docs-for-user/images/beta/citation-popup-en.png)

![The plan calendar with proposed review dates and separate controls for confirmation and calendar export](docs-for-user/images/beta/plan-confirmation-en.png)

## Install Learner Studio

### 1. Desktop app — recommended for students

Download the offline desktop package for Apple Silicon macOS or Windows x64 from [GitHub Releases](https://github.com/Platato-DA/learner-studio/releases), then follow [Desktop installation](docs-for-user/INSTALL-DESKTOP.md) and the [macOS notes](docs-for-user/INSTALL-MACOS.md). The package embeds Python 3.12, Node.js 22.23.1, the backend and the web interface. Windows setup needs internet access if it has to download WebView2. For the portable ZIP, install WebView2 first and extract the entire package to a writable folder.

macOS offline installation and in-place upgrade have passed real-machine acceptance. Windows x64 support evidence is bounded by the first public `windows-latest` CI validation; that is not Windows real-machine acceptance. Linux is not a supported end-user target in this Beta.

### 2. What the public Release contains

The **0.9.0-beta.8** release is designed to include 13 offline desktop assets for Apple Silicon macOS and Windows x64: `Learner-Studio-0.9.0b8-macos-arm64.dmg`, `Learner-Studio-0.9.0b8-macos-arm64.app.tar.gz`, `Learner-Studio-0.9.0b8-windows-x64-setup.exe`, `Learner-Studio-0.9.0b8-windows-x64-portable.zip`, `install-desktop-macos.sh`, updater signature/manifest files where enabled, and matching `.sha256` sidecars. It does not publish `install-online.sh`, a Python wheel, `macos-arm64-py312-core.lock.txt`, or `RELEASE-COORDINATES.md`; do not download those names from the Release page.

- **Students:** use the actual desktop files listed in [Desktop installation](docs-for-user/INSTALL-DESKTOP.md) and verify the `.sha256` sidecars before opening or installing.
- **Source developers and contributors:** follow [Contributing](CONTRIBUTING.md) on a machine with Python 3.12 and Node.js 22 LTS, install the checkout with `uv pip install -e ".[dev]"`, and install web dependencies with `npm ci --legacy-peer-deps`. The source workflow is a development path, not the public end-user install path.

In a packaged desktop build, open **Settings → About** for the corresponding source. An installed CLI with a matching bundled source archive also supports `learner-studio source`. In a source checkout, use the files in the checkout directly.

## What you can do

- **Verify course answers against your files.** Import PDFs, slides (`.pptx`), Word documents (`.docx`), Markdown, plain text or note photos (JPEG, PNG, WebP) — up to **25 MiB (26,214,400 B) per file**. Choose a course, ask questions, and click source cards to open the matched page, slide or section with surrounding context.
- **Write papers and reports.** Six stages and three human reviews cover planning, source checks, drafting and revision. Track primary and secondary sources, use writing samples to guide revisions and check length changes. Export DOCX directly. For measured pagination and PDF previews, install LibreOffice and the target fonts or supply a PDF exported from Word. Without a rendered PDF, page counts are estimates.
- **Update the desktop app.** Builds with a configured update source can check for a newer signed version. Confirm installation and restart when prompted. Study data stays in a separate folder.
- **Choose an appearance.** Default, Cream, Dark and Glass style the app. The native desktop title bar follows light or dark mode.
- **Read conservative citation and numeric results.** Explicitly supported claims can publish with source cards; uncited independent assertions, unreadable scanned pages, outdated versions, and derived probability claims whose condition/event correspondence cannot be verified are flagged as evidence gaps rather than guessed. Sentence-by-sentence inline links are not part of this Beta.
- **Turn reading into practice and notes.** Save cited answers as notes, start practice from a knowledge point or original page, and keep course conversations with the course instead of losing them in a separate desk.
- **Plan without silent writes.** Review and move proposed dates in the current workspace. **Confirm schedule** creates task cards. **Export .ics** includes only confirmed, scheduled open tasks. An empty calendar is valid.
- **Start without a model.** Examples, imports, organization and manual planning work before you connect a key. AI explanations, generated study-page sections and draft feedback need the model you configure.
- **Use one chat model for course libraries.** The installed wheel defaults to original-source reading mode (`DEEPTUTOR_SELECTED_READING=1`), so course and topic libraries do not require a separate embedding model. Legacy semantic knowledge bases still require one if explicitly enabled.

## Models, costs and privacy

Learner Studio keeps usage statistics locally and has no built-in usage reporting to Learner Studio. Originals and model settings are stored locally. Asking a question sends your prompt and selected context to the provider you configured. Reading a note photo with a vision model sends the image after you agree. See [Model setup and costs](docs-for-user/MODEL-COSTS.md) and [Privacy](docs-for-user/PRIVACY.md).

Preset cloud providers include DeepSeek, Qwen, Kimi, Zhipu AI and SiliconFlow. Setup also accepts custom OpenAI-compatible endpoints and experimental local models through Ollama or LM Studio.

Use `learner-studio provider login openai-codex` for OAuth, `learner-studio provider login github-copilot` for GitHub device login, or `learner-studio provider login codebuddy` to validate the optional CodeBuddy SDK session and start sign-in when needed. See the [provider CLI guide](deeptutor_cli/README.md#provider--提供方认证--校验).

## Current Beta limits

- **The public Beta is distributed as offline desktop packages.** Desktop offline packages are provided for Apple Silicon macOS and Windows x64. macOS offline installation and in-place upgrade have passed real-machine acceptance; Windows x64 evidence is bounded by the first public `windows-latest` CI validation and is not real-machine acceptance. Linux is not a supported end-user target in this Beta.
- **Scanned PDFs** may need local OCR (RapidOCR or configured Tesseract). Without reliable text, a scan can be marked image-only. Use a selectable PDF or a permitted transcription and check recognized text against the original.
- **Local models are experimental** and require tool calling for grounded answers.
- **Sentence-by-sentence inline citations** are not part of this Beta; use the source cards and original-context popup.

[FAQ](docs-for-user/FAQ.md) · [Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md)

*Compatibility: the legacy `deeptutor` command remains available.*
