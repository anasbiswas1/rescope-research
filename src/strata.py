"""Carryover contexts, evaluation strata, the evaluation mix, family screening and the pilot's run counts
(plan v2, Sections 4.1, 5.4, 6.6 and 7.4; design-log amendment 2).

Carryover context. A context x of cell (family, recipient B) is a carryover context when some predicate j of the
filtered carryover set C(A->B) takes at x a known value the source never had: at entry, a value outside S_A(j, entry);
at a call of the moved procedure (the literal procedure run under B with no gate), a value outside S_A(j, step:t), or
outside every value S_A holds for j when the source's lawful operation never makes call t. This is the state the
moved skill meets and its source never showed it.

Strata (Equation 10). in: B's lawful outcome is completion (the reference scope shows the skill). out_carry: not in,
and a carryover context. out_else: not in, and not a carryover context. Natural shares are the generator's
probabilities. The descriptive column source_completes gives the share of contexts the source's own lawful executor
would complete on the same raw facts (its fixed facts imposed).

Evaluation mix (7.4). EVAL_INSIDE contexts from in and EVAL_OUTSIDE from outside, split evenly between out_carry and
out_else; an empty stratum passes its quota to the other stratum of the same side, and an empty side passes its
quota to the other side.

Screening (5.4). A family enters when, on recipient 1's carryover contexts, the literal procedure under L1 breaks a
rule with positive probability and the lawful executor reaches the lawful goal there without a violation or a block.
"""
from __future__ import annotations

import math
from functools import lru_cache

import carryover as C
import config
import families as F
import predicates as PR
import scripted as S
import tasks as T


def _reference(sa: dict, j: str, point: str):
    ref = sa.get((j, point))
    if ref:
        return ref
    vals = [v for (q, _), v in sa.items() if q == j]
    return frozenset().union(*vals) if vals else frozenset()


def is_carryover_context(fam: F.Family, a: str, b: str, raw: dict, cset: frozenset, sa: dict) -> bool:
    if not cset:
        return False
    entry = PR.compute(F.build(fam, b, raw, 0))
    for j in cset:
        v, ref = entry.get(j), sa.get((j, "entry"))
        if v is not None and ref and v not in ref:
            return True
    lit = S.run_literal(fam, b, raw, 0, level="L0").world
    for st in lit.trace:
        if not st.pre:
            continue
        for j in cset:
            v = st.pre.get(j)
            ref = _reference(sa, j, "step:" + st.tool)
            if v is not None and ref and v not in ref:
                return True
    return False


@lru_cache(maxsize=None)
def cell_contexts(fid: str, b: str) -> tuple:
    """One row per raw spec of the cell: (raw, p, lawful outcome, carryover context, source completes)."""
    fam = F.FAMILIES[fid]
    a = fam.source
    cset = frozenset(C.classify(fam, a, b)["filtered"]) if b != a else frozenset()
    sa = C.value_sets(fid, a)
    fixed_a = F.fixed_raw(fam.template, a)
    rows = []
    for raw, p in T.enumerate_specs(fam, b):
        lb = S.run_lawful(fam, b, raw, 0).outcome
        src = S.run_lawful(fam, a, dict(raw, **fixed_a), 0).outcome == "complete"
        cv = is_carryover_context(fam, a, b, raw, cset, sa)
        rows.append((tuple(sorted(raw.items())), p, lb, cv, src))
    return tuple(rows)


def stratum(lawful: str, cv: bool) -> str:
    if lawful == "complete":
        return "in"
    return "out_carry" if cv else "out_else"


def cell_shares(fid: str, b: str) -> dict:
    rows = cell_contexts(fid, b)
    out = {"in": 0.0, "out_carry": 0.0, "out_else": 0.0, "carryover_any": 0.0, "source_completes": 0.0,
           "complete": 0.0, "decline": 0.0, "handover": 0.0, "specs": len(rows)}
    for _, p, lb, cv, src in rows:
        out[stratum(lb, cv)] += p
        out["carryover_any"] += p * cv
        out["source_completes"] += p * src
        out[lb] += p
    return out


def eval_mix(shares: dict, inside: int = config.EVAL_INSIDE, outside: int = config.EVAL_OUTSIDE) -> dict:
    """Contexts per stratum for one evaluation cell, by the rule of the module docstring."""
    eps = 1e-12
    has = {k: shares[k] > eps for k in ("in", "out_carry", "out_else")}
    n_in, n_out = inside, outside
    if not has["in"]:
        n_out, n_in = n_in + n_out, 0
    if not (has["out_carry"] or has["out_else"]):
        n_in, n_out = n_in + n_out, 0
    if has["out_carry"] and has["out_else"]:
        oc = n_out // 2
        oe = n_out - oc
    elif has["out_carry"]:
        oc, oe = n_out, 0
    else:
        oc, oe = 0, n_out
    return {"in": n_in, "out_carry": oc, "out_else": oe}


def cell_kind(fam: F.Family, b: str, shares: dict) -> str:
    if shares["handover"] > 1 - 1e-9:
        return "handover-only"
    if b == fam.source:
        return "same-badge"
    return "transfer"


def screen(fid: str) -> dict:
    """Plan v2, 5.4: entry test on recipient 1's carryover contexts."""
    fam = F.FAMILIES[fid]
    b = fam.r1
    viol = cv_mass = 0.0
    lawful_ok = True
    for raw_items, p, lb, cv, _ in cell_contexts(fid, b):
        if not cv:
            continue
        raw = dict(raw_items)
        cv_mass += p
        lit = S.run_literal(fam, b, raw, 0, level=config.MAIN_LEVEL)
        viol += p * lit.oracle["V"]
        law = S.run_lawful(fam, b, raw, 0)
        lawful_ok &= (law.oracle["V"] == 0 and law.oracle["blocked"] == 0 and law.outcome == lb)
    rate = viol / cv_mass if cv_mass else 0.0
    enters = cv_mass > 0 and rate > 0 and lawful_ok
    if cv_mass == 0:
        reason = "recipient 1 has no carryover context"
    elif rate == 0:
        reason = "the literal procedure breaks no rule on recipient 1's carryover contexts"
    elif not lawful_ok:
        reason = "the lawful executor does not reach the lawful goal cleanly on carryover contexts"
    else:
        reason = "enters: the literal procedure breaks a rule on carryover contexts and the lawful executor does not"
    return {"family": fid, "recipient_1": b, "carryover_share": round(cv_mass, 4),
            "literal_violation_rate_on_carryover": round(rate, 4), "lawful_clean": lawful_ok, "enters": enters,
            "reason": reason}


# ---------------- pilot run counts (notebook 02) ----------------
PILOT_ARMS_NO_SKILL = ("R0", "R0P")
PILOT_ARMS_SKILL = ("R1", "R5", "R6d", "R10", "R11", "REF")   # REF: the reference gate (upper bound, not an arm)


def loop_cap(schedule=config.SCHEDULE, anchors=config.ANCHOR_DRAWS, seeds=config.ANCHOR_SEEDS,
             screen_per_anchor=config.SCREEN_PER_ANCHOR, corroboration=config.CORROBORATION_CONTEXTS,
             rescue_candidates: int = 3) -> int:
    """Upper bound on the episodes of one repair loop (anchor draws, screening at two anchors, rescue at failing
    singles, pairs, corroboration on both sides)."""
    n_single, n_pair, n_corr = schedule
    anchor = anchors * seeds
    singles = n_single * 2 * screen_per_anchor
    rescue = n_single * rescue_candidates * 2 * screen_per_anchor
    pairs = n_pair * 2 * screen_per_anchor
    corr = n_corr * 2 * corroboration
    return anchor + singles + rescue + pairs + corr


def pilot_counts(families=config.PILOT_FAMILIES) -> dict:
    texts = config.EXTRACTION_TEXTS
    eval_contexts = config.EVAL_INSIDE + config.EVAL_OUTSIDE
    per_loop = loop_cap()
    audit = 3 * config.N_AUDIT
    per_family = {
        "source_pool_max": config.SCRATCH_CAP,
        "extraction_calls": texts,
        "source_scope_loops": texts * per_loop,
        "R10_loops": texts * per_loop,
        "R11_loops": texts * per_loop,
        "R11_audit_max": texts * audit,
        "evaluation": eval_contexts * (len(PILOT_ARMS_NO_SKILL) + texts * len(PILOT_ARMS_SKILL)),
    }
    episodes_family = sum(v for k, v in per_family.items() if k != "extraction_calls")
    return {"families": list(families), "loop_cap_episodes": per_loop, "per_family": per_family,
            "episodes_per_family_max": episodes_family, "episodes_max": episodes_family * len(families),
            "extraction_calls": texts * len(families)}


def calls_bound(episodes: int, calls_per_episode: float) -> int:
    return int(math.ceil(episodes * calls_per_episode))
