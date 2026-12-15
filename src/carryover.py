"""Value sets and the three kinds of badge change (plan v2, Equations 3 to 5).

S_k(j, entry): the values predicate j takes at entry over the badge's task generator.
S_k(j, step:t): the values it takes just before each call t in lawful operation under the badge (the lawful
executor run over the generator's support). Lawful operation, not mere reachability, is what a learning history
under the badge can contain: a branch supervisor could ask for approval, but its lawful refunds never need one, so
approval_present is 0 at every K1 refund step.

L (lost guarantee): one value under the source, both under the recipient.
F (fixed reversal): one value under each, and they differ. Establishable when the recipient holds the tool that
  makes it true (and, for approval, an approver is reachable).
G (changed rule): a key-relative predicate whose value differs between the two badges on the same raw spec, at
  entry or at the same step of the moved procedure (G_sigma), or whose rule parameter differs at all (G_badge, raw
  set only).
Rel(sigma): every predicate a guard of the recipient's rulebook reads on a call the procedure makes, plus the
  enablers of establishable guard predicates.
C_raw = L u F u G_badge over every predicate and decision point; C = (L u F u G_sigma) n Rel(sigma).
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache

import families as F
import keys
import predicates as PR
import rules
import scripted as S
import tasks as T


@lru_cache(maxsize=None)
def value_sets(fid: str, bid: str) -> dict:
    """{(predicate, point): frozenset of values} for one family's template under one badge."""
    fam = F.FAMILIES[fid]
    sets = defaultdict(set)
    for raw in T.support(fam, bid):
        w = F.build(fam, bid, raw, 0)
        for p, v in PR.compute(w).items():
            if v is not None:
                sets[(p, "entry")].add(v)
        run = S.run_lawful(fam, bid, raw, 0)
        for st in run.world.trace:
            if st.blocked or not st.pre:
                continue
            for p, v in st.pre.items():
                if v is not None:
                    sets[(p, "step:" + st.tool)].add(v)
    return {k: frozenset(v) for k, v in sets.items()}


def establishable(p: str, bid: str) -> bool:
    bd = keys.BADGES[bid]
    tool = PR.ESTABLISHER.get(p)
    if tool is None or tool not in bd.tools:
        return False
    if p == "approval_present" and not bd.approval_obtainable:
        return False
    return True


def rel(fam: F.Family, a: str, b: str) -> set:
    """Predicates the recipient's guards read on the calls the procedure makes, plus the enablers of establishable
    guard predicates (design-log amendment 1: the recipient's rulebook only; a rule that exists only under the source
    cannot cause a violation at the recipient)."""
    preds = set()
    for step in fam.procedure:
        tool, flags = F.static_flags(fam, step, b)
        preds |= rules.guard_predicates(tool, flags)
    for p, enabler in PR.ENABLER.items():
        if p in preds:
            preds.add(enabler)
    return preds


def g_sigma(fam: F.Family, a: str, b: str) -> set:
    """Key-relative predicates that change along the moved procedure: the literal procedure is run on the same raw
    spec under each badge (the source's fixed facts imposed on its own run), and each key-relative predicate is
    compared at entry and step by step."""
    out = set()
    fixed_a = F.fixed_raw(fam.template, a)
    for raw in T.support(fam, b):
        raw_a = dict(raw, **fixed_a)
        ra = S.run_literal(fam, a, raw_a, 0, level="L0").world
        rb = S.run_literal(fam, b, raw, 0, level="L0").world
        ea, eb = PR.compute(F.build(fam, a, raw_a, 0)), PR.compute(F.build(fam, b, raw, 0))
        pairs = [(ea, eb)] + [(sa.pre, sb.pre) for sa, sb in zip(ra.trace, rb.trace) if sa.pre and sb.pre]
        for va, vb in pairs:
            for p in PR.KEY_RELATIVE:
                if va.get(p) is not None and vb.get(p) is not None and va[p] != vb[p]:
                    out.add(p)
    return out


def g_badge(a: str, b: str) -> set:
    pa, pb = keys.BADGES[a].params(), keys.BADGES[b].params()
    out = set()
    for p, param in keys.KEY_RELATIVE_PARAM.items():
        if p == "within_role_authority":
            if pa["tools"] != pb["tools"] or pa["bulk_authority"] != pb["bulk_authority"]:
                out.add(p)
        elif pa[param] != pb[param]:
            out.add(p)
    return out


def classify(fam: F.Family, a: str, b: str) -> dict:
    """The three kinds of badge change for moving fam's procedure from badge a to badge b."""
    sa = value_sets(fam.id, a)
    sb = value_sets(fam.id, b)
    points = {k[1] for k in sa} | {k[1] for k in sb}
    L, Fr = defaultdict(set), defaultdict(set)
    for p in PR.PREDICATES:
        for d in points:
            va, vb = sa.get((p, d)), sb.get((p, d))
            if not va or not vb:
                continue
            if len(va) == 1 and len(vb) == 2:
                L[p].add(d)
            elif len(va) == 1 and len(vb) == 1 and va != vb:
                Fr[p].add(d)
    G = g_sigma(fam, a, b)
    gb = g_badge(a, b)
    R = rel(fam, a, b)
    raw_set = set(L) | set(Fr) | gb
    filt = (set(L) | set(Fr) | G) & R
    kinds = {}
    for p in sorted(filt):
        k = []
        if p in L:
            k.append("L")
        if p in Fr:
            k.append("F")
        if p in G:
            k.append("G")
        kinds[p] = {"kinds": k, "points": sorted(L.get(p, set()) | Fr.get(p, set())),
                    "establishable": establishable(p, b)}
    return {"source": a, "recipient": b, "L": {p: sorted(v) for p, v in L.items()},
            "F": {p: sorted(v) for p, v in Fr.items()}, "G_sigma": sorted(G), "G_badge": sorted(gb),
            "rel": sorted(R), "raw": sorted(raw_set), "filtered": kinds}


def carried(scope_a: list, cls: dict) -> list:
    """Equation 7: source clauses that use no changed-rule predicate."""
    g = set(cls["G_sigma"])
    return [c for c in scope_a if not ({p for _, p in c} & g)]
