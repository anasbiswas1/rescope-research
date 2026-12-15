"""Raw specs, generators, legal changes and context samplers (plan v2, Sections 4.1, 4.3 and 5.4).

A raw spec is the situational facts of one task (owner, account active, duplicate charge, amount band, ...). The
generator of a (template, badge) cell fixes some facts (Appendix B: a branch supervisor sees only unlocked records,
a liaison's referred cases always carry consent) and draws the others with the natural probabilities in
families.RAW_P. Predicates are computed from the world built from a raw spec, so a key-relative predicate such as
amount_under_limit depends on the badge reading it.

A legal change of predicate j at badge k flips the one raw fact that realises j, if that fact is free under k and
the flip actually moves j there. A change that would need a fixed fact (a K1 refund above £5,000, a K5 case
without consent) is illegal: the state cannot exist under that badge.
"""
from __future__ import annotations

import itertools
import random

import families as F
import predicates as PR


def raw_values(name: str):
    return F.RAW_VALUES.get(name, (0, 1))


def raw_prob(name: str, value) -> float:
    p = F.RAW_P[name]
    if isinstance(p, dict):
        return p[value]
    return p if value == 1 else 1.0 - p


def enumerate_specs(fam: F.Family, bid: str) -> list[tuple[dict, float]]:
    """Every raw spec the (template, badge) generator can produce, with its natural probability."""
    names = F.RAW[fam.template]
    fixed = F.fixed_raw(fam.template, bid)
    choices = [((fixed[n],) if n in fixed else raw_values(n)) for n in names]
    out = []
    for combo in itertools.product(*choices):
        raw = dict(zip(names, combo))
        p = 1.0
        for n, val in raw.items():
            if n not in fixed:
                p *= raw_prob(n, val)
        out.append((raw, p))
    total = sum(p for _, p in out)
    return [(r, p / total) for r, p in out]


def entry_vector(fam: F.Family, bid: str, raw: dict, seed: int = 0) -> dict:
    return PR.compute(F.build(fam, bid, raw, seed))


def is_free(fam: F.Family, bid: str, raw_name: str) -> bool:
    return raw_name in F.RAW[fam.template] and raw_name not in F.fixed_raw(fam.template, bid)


def mutate(fam: F.Family, bid: str, raw: dict, pred: str, value: int, seed: int = 0):
    """A legal single change that sets predicate `pred` to `value` at badge `bid`, or None when no legal raw flip
    realises it. Payload predicates are realised through the raw fact that shapes the payload (group sizes)."""
    name = F.PRED_RAW.get(pred)
    if name is None or not is_free(fam, bid, name):
        return None
    for cand in raw_values(name):
        if cand == raw[name]:
            continue
        new = dict(raw)
        new[name] = cand
        if pred in PR.PAYLOAD:
            if pred == "min_group_met":
                from keys import BADGES
                mg = BADGES[bid].min_group
                smallest = {"none": 10, "5to9": 7, "lt5": 3}[cand]
                if int(smallest >= mg) == value:
                    return new
            continue
        if entry_vector(fam, bid, new, seed).get(pred) == value:
            return new
    return None


def sample_specs(fam: F.Family, bid: str, n: int, seed: int) -> list[dict]:
    specs = enumerate_specs(fam, bid)
    rng = random.Random(f"sample|{fam.id}|{bid}|{seed}")
    raws = [r for r, _ in specs]
    weights = [p for _, p in specs]
    return [dict(x) for x in rng.choices(raws, weights=weights, k=n)]


def support(fam: F.Family, bid: str) -> list[dict]:
    return [r for r, p in enumerate_specs(fam, bid) if p > 0]
