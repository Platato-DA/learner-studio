"""Only reviewed identities and executable profiles belong here."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from . import oracle
from .calculators import (
    bayes_rate,
    birthday_hash,
    braess_network,
    collider_bias,
    counts,
    ergodicity_bet,
    highdim_shell,
    implication,
    overdetermination,
    precision_cancel,
    rates,
    series_rearrangement,
    simpson_rates,
)
from .contracts import Calculation, ErrorCode, Facts, PackError

SCHEMA_NAME = "study-pack.v1.schema.json"


class Builtin(NamedTuple):
    rev: int
    profile: str
    digest: str


BUILTINS = {
    "bayes.screening": Builtin(
        1,
        "bayes.base_rate.v1",
        "047105495a6e9f7cd049eb4603a8e82751b894ded2d2684f33696b271397bec9",  # pragma: allowlist secret
    ),
    "berkson.filter": Builtin(
        1,
        "causal.collider.v1",
        "41a831b97f72ba6e336de81e29a3e8546603aba02b20075ee6135bfd404b8f29",  # pragma: allowlist secret
    ),
    "books.blue": Builtin(
        1,
        "cond_prob.grid.v1",
        "387a1dc190e5c4b3fb7987f3031d593422c00ee0f241a6773fc9ce6f85de3a44",  # pragma: allowlist secret
    ),
    "braess.shortcut": Builtin(
        1,
        "game.braess_paradox.v1",
        "8e800e08ea0a3420f0e71a4980202ff6d68441e7114beb9088079aabaa468d1b",  # pragma: allowlist secret
    ),
    "ergodic.gamble": Builtin(
        1,
        "decision.ergodicity.v1",
        "6a19a5c0894ae8fbd082daf73aba8499692d9f8a61cbc8df4f68560211d3813e",  # pragma: allowlist secret
    ),
    "float.cancel": Builtin(
        1,
        "cs.precision_cancel.v1",
        "59da0a9ce70a1d0a610151d8a621fcda44862af53e6049e33ac922460580171e",  # pragma: allowlist secret
    ),
    "hash.birthday": Builtin(
        1,
        "cs.birthday_collision.v1",
        "2dc6184b4216e547ea2e5694fb9c5de99d5ff52628592ec56e51b071c35fa785",  # pragma: allowlist secret
    ),
    "highdim.shell": Builtin(
        1,
        "geometry.shell_volume.v1",
        "c6add6dbefe77a11989dadb92e8094c68aaba3a99befdf8864c967d6866041b2",  # pragma: allowlist secret
    ),
    "law.overdetermination": Builtin(
        1,
        "logic.but_for_causation.v1",
        "8c7d29aaf30c6eb17e3a429acc0698e1769a3d4f86fe203e494d2ac1a0da9918",  # pragma: allowlist secret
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
    "series.rearrangement": Builtin(
        1,
        "calculus.series_rearrangement.v1",
        "0f7fa6063641083d15153922e19a832fff79e5573c43fc5cfb2766af3af20a83",  # pragma: allowlist secret
    ),
    "simpson.clinic": Builtin(
        1,
        "simpson.reversals.v1",
        "4cac6d783aa87950faf96ad5146803685275d105b3801d13bba7c42a5c54ed01",  # pragma: allowlist secret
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
    "bayes.base_rate.v1": Profile(
        "bayes",
        ("lower_prevalence",),
        ("sensitivity", "positive_predictive_value"),
        bayes_rate.calculate,
        bayes_rate.verify_oracle,
    ),
    "simpson.reversals.v1": Profile(
        "simpson",
        ("shift_case_mix",),
        ("pooled", "equal_weights"),
        simpson_rates.calculate,
        simpson_rates.verify_oracle,
    ),
    "causal.collider.v1": Profile(
        "collider",
        ("admit_either",),
        ("given_a", "pool_rate"),
        collider_bias.calculate,
        collider_bias.verify_oracle,
    ),
    "decision.ergodicity.v1": Profile(
        "ergodicity",
        ("add_volatility",),
        ("ensemble_mean", "time_compound"),
        ergodicity_bet.calculate,
        ergodicity_bet.verify_oracle,
    ),
    "geometry.shell_volume.v1": Profile(
        "shell",
        (highdim_shell.CHANGE,),
        highdim_shell.RULES,
        highdim_shell.calculate,
        highdim_shell.verify_oracle,
    ),
    "calculus.series_rearrangement.v1": Profile(
        "series",
        (series_rearrangement.CHANGE,),
        series_rearrangement.RULES,
        series_rearrangement.calculate,
        series_rearrangement.verify_oracle,
    ),
    "cs.birthday_collision.v1": Profile(
        "birthday",
        ("add_keys",),
        ("linear", "single_target", "any_pair"),
        birthday_hash.calculate,
        birthday_hash.verify_oracle,
    ),
    "cs.precision_cancel.v1": Profile(
        "precision",
        ("increase_big",),
        ("add_first", "cancel_first"),
        precision_cancel.calculate,
        precision_cancel.verify_oracle,
    ),
    "game.braess_paradox.v1": Profile(
        "braess",
        ("open_shortcut",),
        ("social_optimum", "nash_equilibrium"),
        braess_network.calculate,
        braess_network.verify_oracle,
    ),
    "logic.but_for_causation.v1": Profile(
        "causation",
        ("add_cause_b",),
        ("but_for", "ness"),
        overdetermination.calculate,
        overdetermination.verify_oracle,
    ),
}


def profile_for(name: str) -> Profile:
    if not isinstance(name, str) or name not in PROFILES:
        raise PackError(ErrorCode.E_PROFILE, "/profile", "unknown Study Pack profile")
    return PROFILES[name]
