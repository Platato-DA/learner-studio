"""Public result reasons shared by both course-grounded conversation surfaces."""

OUTCOMES = {
    "material_unreadable": (
        "还没有读到可引用的正文。请查看资料状态，再试一次读取。",
        "No readable source text yet. Check the material and try reading it again.",
    ),
    "no_evidence": (
        "已读取所选资料，但没有找到这道题的出处。可以继续通用问答，或补充资料。",
        "I read the selected material and found no source for this question. Try general Q&A or add another source.",
    ),
    "unverified_answer": (
        "模型的回答没能对上原文。可以重试，或直接查看原件。",
        "I could not tie the answer to a passage in the source. Retry or open the original.",
    ),
    "needs_scope": (
        "请选择一门课程，或切换到通用问答。",
        "Choose a course or switch to general Q&A.",
    ),
    "model_error": (
        "这次没有收到可用的模型回答。请检查模型连接后重试。",
        "The model did not return a usable answer. Check its connection and retry.",
    ),
}


def outcome_text(kind: str, chinese: bool) -> str:
    return OUTCOMES[kind][0 if chinese else 1]
