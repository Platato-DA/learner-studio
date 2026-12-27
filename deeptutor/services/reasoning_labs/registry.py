"""Only reviewed identities and executable profiles belong here."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from . import oracle
from .calculators import counts, implication, rates
from .contracts import Calculation, ErrorCode, Facts, PackError

SCHEMA_NAME = "study-pack.v1.schema.json"


class Builtin(NamedTuple):
    rev: int
    profile: str
    digest: str


BUILTINS = {
    "books.blue": Builtin(
        1,
        "cond_prob.grid.v1",
        "387a1dc190e5c4b3fb7987f3031d593422c00ee0f241a6773fc9ce6f85de3a44",  # pragma: allowlist secret
    ),
    "logic.badge": Builtin(
        1,
        "logic.necessity.v1",
        "a0a1e0c9580b67925e440d271fbee39e65f57ebbedbf7d25a3f1cc8dba73438e",  # pragma: allowlist secret
    ),
    "ride.home": Builtin(
        1,
        "trip.home.v1",
        "7512a697d284a8e2b9d7a0936b5e61a18bb65275a02f7e2a2ac227d977c125d2",  # pragma: allowlist secret
    ),
}


@dataclass(frozen=True)
class Profile:
    kind: str
    changes: tuple[str, ...]
    rules: tuple[str, ...]
    calculate: Callable[[Facts, str, str], Calculation]
    verify: Callable[[Facts, str, str, Calculation], str]


# The first change and first rule define the author's witness.
PROFILES = {
    "trip.home.v1": Profile(
        "trip",
        ("home", "equal_time"),
        ("simple_mean", "fixed_time", "total_rate"),
        rates.calculate,
        oracle.trip,
    ),
    "cond_prob.grid.v1": Profile(
        "grid",
        ("grow_blue", "swap_given"),
        ("reverse", "given"),
        counts.calculate,
        oracle.grid,
    ),
    "logic.necessity.v1": Profile(
        "logic",
        ("stay_out", "enter_without_badge"),
        ("converse", "necessary", "iff"),
        implication.calculate,
        oracle.logic,
    ),
}


def profile_for(name: str) -> Profile:
    if not isinstance(name, str) or name not in PROFILES:
        raise PackError(ErrorCode.E_PROFILE, "/profile", "unknown Study Pack profile")
    return PROFILES[name]
