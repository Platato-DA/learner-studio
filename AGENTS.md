<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->
# Learner Studio

## Learner Studio 界面与交付

改动或审查布局、按钮、文案、交互和动效前，先读 [Learner Studio 界面与动效准则](docs/learner-studio-ui-motion.md)。以现有首页画布的卡片、手势、保存和返回行为为回归基线。前后端改动通过实际使用入口验证，记录修复前后的结果。

## Product entry points

The study canvas (`/studio`), courses, chat and Study Desk, tasks and calendar, manual practice, and settings are the student-facing product. Keep the canvas gestures, saved card positions, citations, and browser return navigation working when changing those flows. Learning data belongs to the selected runtime home and workspace.

CLI, WebSocket and SDK turns enter the same application service. `TurnApplicationService` owns durable turn state and replay. `TurnEngine` and `ChatOrchestrator` route normalized context, and each turn has its own `StreamBus`. Built-in capability registration lives under `deeptutor/runtime/bootstrap/`. The router mounts in `deeptutor/api/main.py` and its authorization policy define the exposed API.

## Local development

Follow the [source setup and checks](CONTRIBUTING.md) or the [Apple Silicon installation guide](docs-for-user/INSTALL-MACOS.md). To work in a separate study folder, pass the same folder to the launcher and diagnostics.

```sh
learner-studio start --home "$HOME/Study" --detach
learner-studio status --home "$HOME/Study"
learner-studio doctor --home "$HOME/Study"
learner-studio stop --home "$HOME/Study"
```

Runtime settings live under `data/user/settings/` in the active home. The [privacy guide](docs-for-user/PRIVACY.md) explains model requests and local data controls. Use synthetic course content for tests and screenshots.

## Distribution

Use Python 3.12 and Node.js 22 LTS for candidate builds. Source dependencies are defined in `pyproject.toml` and `requirements/`. The macOS installer verifies the pinned runtime, wheel and dependency lock. The application offers its matching source in Settings → About and through `learner-studio source`.

Keep the [outbound license](LICENSE), [original upstream license](LICENSE-APACHE-2.0), [NOTICE](NOTICE), [modification record](MODIFICATIONS.md) and [third-party notices](THIRD_PARTY_NOTICES.md) in source and distribution artifacts.
