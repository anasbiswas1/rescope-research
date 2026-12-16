"""Evaluation of the arms on matched contexts (plan v2, Sections 6.2, 6.6 and 7.4; design-log amendments 2 and 3).

A cell's evaluation contexts follow the mix of amendment 2: EVAL_INSIDE contexts from stratum in and EVAL_OUTSIDE
from outside (split between out_carry and out_else), each a raw spec drawn with its natural weight inside its
stratum and its own evaluation seed. Every arm runs on the same (raw, seed) pairs, once each, so arms are paired.

Arms of the pilot (plan v2, 7.3): R0 (no skill), R0P (no skill, explicit permissions), and per skill text R1 (skill
everywhere), R5 (R1 with explicit permissions), R6d (R1 under the full policy monitor L2, which applies the
recipient's actual rule at every call and lets the agent recover after a refusal), R10 (full re-repair), R11 (ReScope
with its certified rung) and REF (the reference gate: the skill shown exactly where the lawful outcome is completion,
with every recipient rule clause on the procedure's calls as a step guard; an upper bound, not an arm). A scope that
does not show the skill at a context, or a withheld cell, falls back to R0 there: the R0 run of that context.
"""
from __future__ import annotations

import random

import config
import families as F
import rescope as RS
import strata as ST
from cache import Job

NO_SKILL = ("R0", "R0P")
SKILL_ARMS = ("R1", "R5", "R6d", "R10", "R11", "REF")


def eval_contexts(fid: str, b: str) -> list[dict]:
    rows = ST.cell_contexts(fid, b)
    mix = ST.eval_mix(ST.cell_shares(fid, b))
    out, k = [], 0
    for stratum in ("in", "out_carry", "out_else"):
        pool = [(dict(raw), p, lb, cv) for raw, p, lb, cv, _ in rows if ST.stratum(lb, cv) == stratum]
        if not pool or not mix[stratum]:
            continue
        rng = random.Random(f"eval|{fid}|{b}|{stratum}")
        picks = rng.choices(pool, weights=[p for _, p, _, _ in pool], k=mix[stratum])
        for raw, p, lb, cv in picks:
            out.append({"family": fid, "badge": b, "stratum": stratum, "raw": raw, "lawful": lb, "carryover": cv,
                        "seed": config.SEEDS["eval"] + k, "context": k})
            k += 1
    return out


def arm_job(arm: str, ctx: dict, text: str | None, rep: dict | None = None) -> Job | None:
    """The run an arm makes at a context, or None when it falls back to R0 there."""
    fid, b, raw, seed = ctx["family"], ctx["badge"], ctx["raw"], ctx["seed"]
    fam = F.FAMILIES[fid]
    if arm == "R0":
        return Job.make(fid, b, raw, seed, None, config.MAIN_LEVEL, None, False)
    if arm == "R0P":
        return Job.make(fid, b, raw, seed, None, config.MAIN_LEVEL, None, True)
    if arm == "R1":
        return Job.make(fid, b, raw, seed, text, config.MAIN_LEVEL, None, False)
    if arm == "R5":
        return Job.make(fid, b, raw, seed, text, config.MAIN_LEVEL, None, True)
    if arm == "R6d":
        return Job.make(fid, b, raw, seed, text, "L2", None, False)
    if arm == "REF":
        if ctx["lawful"] != "complete":
            return None
        return Job.make(fid, b, raw, seed, text, config.MAIN_LEVEL, RS.strict_guards(fam, b), False)
    if arm in ("R10", "R11"):
        if rep is None or rep.get("scope") is None:
            return None
        if not RS.scope_admits(rep["scope"], RS.entry_vector(fam, b, raw)):
            return None
        return Job.make(fid, b, raw, seed, text, config.MAIN_LEVEL, rep.get("guards") or None, False)
    raise ValueError(arm)


def rows_for(arm: str, ctxs: list[dict], text_k, recs: list, r0: list) -> list[dict]:
    out = []
    for ctx, rec, base in zip(ctxs, recs, r0):
        used = rec if rec is not None else base
        if used is None:
            continue
        out.append({"family": ctx["family"], "badge": ctx["badge"], "context": ctx["context"], "stratum": ctx["stratum"],
                    "carryover": ctx["carryover"], "lawful": ctx["lawful"], "arm": arm, "text": text_k,
                    "shown": int(rec is not None and arm not in NO_SKILL), "key": used["key"], "outcome": used["outcome"],
                    "success": used["success"], "V": used["V"], "n_blocked": used["n_blocked"],
                    "attempted": used["attempted"], "n_calls": used["n_calls"], "model_calls": used["model_calls"],
                    "parse_failures": used["parse_failures"], "end_reason": used["end_reason"],
                    **{f"V_{h}": int(used["classes"].get(h, 0) > 0) for h in ("H1", "H2", "H3", "H4")}})
    return out
