# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Read locally packaged channel implementations for legacy configuration reports."""

from __future__ import annotations

import importlib
import pkgutil
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from deeptutor.partners.channels.base import BaseChannel

_INTERNAL = frozenset({"base", "manager", "registry"})


class NotAChannelModule(Exception):
    """The module imported fine but defines no channel.

    Distinct from :class:`ImportError` on purpose. A channel whose *import*
    fails is a real channel with a missing optional dependency, and the UI
    should say so; a module with no channel in it is a helper (e.g. a shared
    protocol implementation) that was never meant to appear as one.
    """


def discover_channel_names() -> list[str]:
    """Return all built-in channel module names by scanning the package (zero imports)."""
    import deeptutor.partners.channels as pkg

    return [
        name
        for _, name, ispkg in pkgutil.iter_modules(pkg.__path__)
        if name not in _INTERNAL and not ispkg
    ]


def load_channel_class(module_name: str) -> type[BaseChannel]:
    """Import *module_name* and return the first BaseChannel subclass found."""
    from deeptutor.partners.channels.base import BaseChannel as _Base

    mod = importlib.import_module(f"deeptutor.partners.channels.{module_name}")
    for attr in dir(mod):
        obj = getattr(mod, attr)
        if isinstance(obj, type) and issubclass(obj, _Base) and obj is not _Base:
            return obj
    raise NotAChannelModule(f"deeptutor.partners.channels.{module_name} defines no channel")


def discover_all() -> dict[str, type[BaseChannel]]:
    """Return channel implementations shipped in this distribution."""
    channels, _errors = discover_all_with_errors()
    return channels


def discover_all_with_errors() -> tuple[dict[str, type[BaseChannel]], dict[str, str]]:
    """Like :func:`discover_all`, but also report channels that failed to load.

    Returns ``(channels, errors)`` where ``errors`` maps each unloadable
    built-in channel name to its import error message (typically a missing
    optional dependency). Surfacing these keeps "why is X missing from the
    UI?" diagnosable instead of silently dropping the channel.
    """
    builtin: dict[str, type[BaseChannel]] = {}
    errors: dict[str, str] = {}
    for modname in discover_channel_names():
        try:
            builtin[modname] = load_channel_class(modname)
        except NotAChannelModule:
            continue  # A helper module, not a channel — never surface it.
        except ImportError as e:
            errors[modname] = str(e)
            logger.debug("Skipping built-in channel '{}': {}", modname, e)

    return builtin, errors
