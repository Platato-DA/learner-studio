# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Single source of truth for the Learner Studio version.

CI checks the candidate tag ``learner-studio-v<__version__>`` against this
value before building install artifacts. Web and CLI displays also read it.
"""

__version__ = "0.9.0b3"

__all__ = ("__version__",)
