# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from importlib import import_module

_MODEL_EXPORTS = {
    "Block",
    "BlockStatus",
    "BlockType",
    "Book",
    "BookInputs",
    "BookProposal",
    "BookStatus",
    "Chapter",
    "Page",
    "PageStatus",
    "Progress",
    "Spine",
}


def __getattr__(name: str):
    if name in _MODEL_EXPORTS:
        value = getattr(import_module(f"{__name__}.models"), name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


__all__ = [
    "Book",
    "BookInputs",
    "BookProposal",
    "BookStatus",
    "Spine",
    "Chapter",
    "Page",
    "PageStatus",
    "Block",
    "BlockType",
    "BlockStatus",
    "Progress",
]
