"""Fail closed for KB tools outside the local selected-reading pilot.

The pilot reads explicitly selected FILE materials through ``read_source``.
Ordinary KB search (including exact visual lookup) has no equivalent trusted
file allow-list and must not silently fall back to an embedding provider.
"""

from __future__ import annotations

import os
from typing import Any


def selected_reading_enabled() -> bool:
    return os.environ.get("DEEPTUTOR_SELECTED_READING") == "1"


def unavailable_kb_result(query: str = "") -> dict[str, Any]:
    message = (
        "当前原文学习模式不使用知识库检索或图片检索。"
        "请在学习主题中明确选择 PDF、Markdown 或文本文件，使用所选原文继续；"
        "扫描件和图片理解暂不可用。"
    )
    return {
        "query": query,
        "answer": message,
        "content": "",
        "sources": [],
        "error_type": "selected_reading_requires_explicit_files",
        "embedding_used": False,
        "image_understanding": False,
    }
