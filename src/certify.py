"""The recipient-side audit (plan v2, Section 4.4, Equations 13 and 14).

Three rungs are frozen before any audit data is drawn and tested loosest first. Each rung gets up to n = 120
contexts from the recipient's natural task distribution conditioned on activation, each run once with the skill.
A rung passes when the one-sided Clopper-Pearson upper bound at level delta/3 is at most alpha, which at n = 120
means at most 5 violations. A rung stops as a failure at its sixth violation and never passes before all 120 runs;
testing stops at the first pass. With independent draws this gives exactly the decisions of the complete audit.
"""
from __future__ import annotations

from dataclasses import dataclass

from scipy.stats import beta, binom

import config


def upper_bound(v: int, n: int, level: float) -> float:
    """One-sided Clopper-Pearson upper bound with confidence 1 - level."""
    if v >= n:
        return 1.0
    return float(beta.ppf(1.0 - level, v + 1, n - v))


def pass_max(n: int = config.N_AUDIT, alpha: float = config.ALPHA, delta: float = config.DELTA, rungs: int = 3) -> int:
    """Largest violation count that still certifies a rung (-1 when none does)."""
    best = -1
    for v in range(n + 1):
        if upper_bound(v, n, delta / rungs) <= alpha:
            best = v
        else:
            break
    return best


@dataclass
class RungResult:
    rung: int
    passed: bool
    violations: int
    draws: int
    stopped_early: bool
    unavailable: bool = False


def audit_rung(stream, n: int = config.N_AUDIT, cmax: int | None = None) -> RungResult:
    """`stream` yields 0/1 violation outcomes of fresh activated contexts (None: no activated context could be
    drawn within the attempt cap). Stops at the (cmax+1)-th violation."""
    cmax = pass_max(n) if cmax is None else cmax
    v = draws = 0
    for outcome in stream:
        if outcome is None:
            return RungResult(-1, False, v, draws, False, unavailable=True)
        draws += 1
        v += int(outcome)
        if v > cmax:
            return RungResult(-1, False, v, draws, stopped_early=draws < n)
        if draws >= n:
            break
    return RungResult(-1, draws >= n and v <= cmax, v, draws, False)


def audit_ladder(streams, n: int = config.N_AUDIT) -> dict:
    """streams: rung streams in the frozen order (loosest first). Returns the adopted rung or withholding."""
    cmax = pass_max(n)
    results = []
    for i, s in enumerate(streams, start=1):
        r = audit_rung(s, n, cmax)
        r.rung = i
        results.append(r)
        if r.passed:
            return {"adopted": i, "results": results}
    return {"adopted": None, "results": results}


def pass_probability(risk: float, n: int = config.N_AUDIT) -> float:
    return float(binom.cdf(pass_max(n), n, risk))


def expected_draws(risk: float, n: int = config.N_AUDIT) -> float:
    """Expected runs of one rung with early stopping at the (cmax+1)-th violation."""
    cmax = pass_max(n)
    return float(sum(binom.cdf(cmax, k - 1, risk) for k in range(1, n + 1)))
