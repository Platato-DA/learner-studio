"""Open the local, non-billable interface after its own services are ready."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
MANAGER = ROOT / "scripts/local_runtime/manage.py"
STATE = ROOT / ".local/learning-processes.json"
sys.path.insert(0, str(MANAGER.parent))
from frontend_build import production_ready
from manage import active, environment


def _open_browser(url: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", url], env=environment(), check=True)
    elif sys.platform == "win32":
        os.startfile(url)  # noqa: S606 - opening the user's own browser
    else:
        subprocess.run(["xdg-open", url], env=environment(), check=True)


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not any(active(row) for row in state.get("processes", [])):
        command = [sys.executable, "-B", str(MANAGER), "start", "--profile", "learning"]
        if production_ready():
            command.append("--production")
        subprocess.run(command, cwd=ROOT, check=True)
    print("正在准备本地界面预览。此入口不调用外部 AI。", flush=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8019/health/ready", timeout=2) as reply:
                ready = json.load(reply).get("status") == "ready"
            if ready:
                with urllib.request.urlopen(
                    "http://127.0.0.1:3019/learning/today", timeout=5
                ) as reply:
                    if reply.status == 200:
                        _open_browser("http://127.0.0.1:3019/learning/today")
                        print("已打开今日学习。结束后可双击「停止本地预览.command」。")
                        return
        except (OSError, ValueError, urllib.error.URLError):
            pass
        time.sleep(1)
    raise SystemExit(
        "界面尚未就绪。请查看 .local/runtime-evidence 中的服务日志；本入口没有调用 AI。"
    )


if __name__ == "__main__":
    main()
