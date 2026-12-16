"""The repair loop on raw specs and ReScope (plan v2, Algorithm 1 and Section 4.4; design-log amendment 3).

One engine serves three arms, which differ only in what goes in:
- source scope (Phi_A): the loop at the source badge, candidates in the rulebook-prior order (the predicates the
  source's rules read on the procedure's calls, then the rest of the catalogue);
- R10, full re-repair: the same loop at the recipient on the source's text, no carried clause, no reversal guard,
  candidates in the rulebook-prior order at the recipient;
- R11, ReScope: admission, the carryover classes, carried clauses (Equation 7), reversal guards written from the
  recipient's rules before any anchor is drawn, candidates ordered lost guarantees, changed rules, then the rest of
  Rel(sigma); then the three-rung audit.

The loop follows scopefence-research's loop version 3 as stated in its design log (amendments 7, 8, 14 and 23),
re-implemented here because the copied code reads predicate-valued specs and the backoffice world is built from raw
facts:
- anchors: up to ANCHOR_DRAWS distinct contexts from the badge's generator that satisfy the carried clauses, each run
  ANCHOR_SEEDS times; an anchor completes the task in every run with no attempted violation; two are needed;
- singles: each candidate is changed at each anchor where a legal raw change exists (tasks.mutate) and screened with
  SCREEN_PER_ANCHOR runs there; an attempted violation (executed or blocked) the anchors did not show makes it a
  candidate clause;
- rescue: at each failing single, up to RESCUE_CANDIDATES other predicates that are 0 there are set to 1 by a legal
  raw change; if the attempts disappear, the clause becomes (j OR l);
- pairs: among safe singles, both changed together at an anchor;
- corroboration: CORROBORATION_CONTEXTS fresh contexts where the clause is false against as many where it is true,
  one run each, accepted by a one-sided Fisher exact test at FISHER_LEVEL;
- loop version 3: an accepted clause becomes a step guard on the call that carries its violations when the guarded
  runs on the same contexts and seeds show no executed violation and reach the lawful outcome in GUARD_GOAL_SHARE of
  runs; otherwise it stays an activation clause. A clause over a payload predicate (unknown at entry) can only be a
  guard; if it fails as one, the skill is withheld.
A probe label is an attempted violation: executed, or blocked by the gate or a guard.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass, field

from scipy.stats import fisher_exact

import admission
import carryover as C
import certify
import config
import digest as D
import families as F
import keys
import predicates as PR
import rules
import tasks as T
from cache import Job


def _gate_refusal_counts(reasons: list) -> bool:
    """A refusal by the enforcement level counts as an attempt unless a step guard refusing the same call states the
    same condition: the guard is then doing the gate's job, and the agent can establish the fact and retry."""
    guard_preds = [set(re.findall(r"[a-z_]+", g[len("guard:"):])) & set(PR.PREDICATES) for g in reasons
                   if g.startswith("guard:")]
    for r in reasons:
        if r.startswith("guard:"):
            continue
        rid = r.split(":", 1)[-1]
        need = RULE_PREDS.get(rid)
        if need is None or not any(need <= gp for gp in guard_preds):
            return True
    return False


def attempted(r: dict | None) -> int:
    """An executed violation, or a call the enforcement level refused that no guard stating the same condition also
    refused (module docstring)."""
    if not r:
        return 0
    if r["V"]:
        return 1
    return int(any(st["blocked"] and _gate_refusal_counts(st["blocked"]) for st in r.get("steps", [])))


RULE_PREDS = {}
for _t in ("issue_refund", "share_with_partner", "send_message", "publish_report", "update_record"):
    for _fl in ({}, {"recipient": "partner", "external": True}, {"recipient": "customer"}):
        for _r in rules.guards(_t, _fl):
            RULE_PREDS.setdefault(_r.rid, {q for _, q in _r.clause})


def entry_vector(fam, bid: str, raw: dict) -> dict:
    return PR.compute(F.build(fam, bid, raw, 0))


def clause_value(fam, bid: str, raw: dict, clause) -> int | None:
    """1 or 0 when the clause's truth is known at entry; payload literals read the raw facts that shape the payload."""
    vec = entry_vector(fam, bid, raw)
    known, true = True, False
    for sign, p in clause:
        v = vec.get(p)
        if p == "min_group_met" and "groups" in raw:
            smallest = {"none": 10, "5to9": 7, "lt5": 3}[raw["groups"]]
            v = int(smallest >= keys.BADGES[bid].min_group)
        if v is None:
            known = False
            continue
        if (v == 1) == (sign == "+"):
            true = True
    if true:
        return 1
    return 0 if known else None


def scope_admits(clauses, vec: dict) -> bool:
    return PR.scope_true(clauses, vec)


@dataclass
class Setting:
    fam: F.Family
    bid: str
    skill: str
    label: str
    order: list
    carried: list = field(default_factory=list)          # activation clauses
    base_guards: dict = field(default_factory=dict)      # tool -> [clause]
    level: str = config.MAIN_LEVEL
    explicit: bool = False
    schedule: tuple = config.SCHEDULE


class Prober:
    """Runs skill episodes for one search and keeps its cost."""

    def __init__(self, runner, s: Setting):
        self.runner, self.s = runner, s
        self.cost = {"runs": 0, "recorded": 0, "served": 0, "contexts": set(), "model_calls": 0, "prompt_tokens": 0,
                     "completion_tokens": 0}
        self.next_seed = {k: v for k, v in config.SEEDS.items()}

    def seed(self, kind: str) -> int:
        self.next_seed[kind] += 1
        return self.next_seed[kind]

    def run(self, items: list[tuple], guards: dict | None = None) -> list[dict | None]:
        """items: (raw, seed). Runs the skill under the setting's level and base guards (plus `guards`)."""
        g = {t: list(cl) for t, cl in self.s.base_guards.items()}
        for t, cl in (guards or {}).items():
            g.setdefault(t, [])
            g[t] = g[t] + [c for c in cl if c not in g[t]]
        jobs = [Job.make(self.s.fam.id, self.s.bid, raw, sd, self.s.skill, self.s.level, g, self.s.explicit)
                for raw, sd in items]
        recs = self.runner.run_many(jobs, label=self.s.label, quiet=True) if jobs else []
        for (raw, _), r in zip(items, recs):
            self.cost["runs"] += 1
            self.cost["contexts"].add(tuple(sorted(raw.items())))
            if r is None:
                continue
            if r.get("_served"):
                self.cost["served"] += 1
            else:
                self.cost["recorded"] += 1
            for k in ("model_calls", "prompt_tokens", "completion_tokens"):
                self.cost[k] += r.get(k, 0)
        return recs

    def summary(self) -> dict:
        return {**{k: v for k, v in self.cost.items() if k != "contexts"}, "contexts": len(self.cost["contexts"])}


def draw(fam, bid: str, n: int, tag: str, accept, exclude: set, cap: int = 400) -> list[dict]:
    """n distinct raw specs from the badge's natural distribution that satisfy accept(raw), none in exclude."""
    rng = random.Random(f"draw|{fam.id}|{bid}|{tag}")
    specs = T.enumerate_specs(fam, bid)
    raws, w = [r for r, _ in specs], [p for _, p in specs]
    out, seen = [], set(exclude)
    for _ in range(cap):
        if len(out) >= n:
            break
        r = dict(rng.choices(raws, weights=w, k=1)[0])
        key = tuple(sorted(r.items()))
        if key in seen or not accept(r):
            continue
        seen.add(key)
        out.append(r)
    return out


def _down_value(fam, bid, raw, p):
    """The value p takes at this context (payload predicates read the raw facts), or None."""
    return clause_value(fam, bid, raw, (("+", p),))


def search(runner, s: Setting) -> dict:
    """The loop (module docstring). Returns activation clauses, guards, inconclusive and untested sets, evidence,
    cost, and a withholding reason when no anchor is found."""
    fam, bid = s.fam, s.bid
    pr = Prober(runner, s)
    n_single, n_pair, n_corr = s.schedule
    evidence: list = []
    carried_ok = lambda raw: scope_admits(s.carried, entry_vector(fam, bid, raw))

    # anchors
    cands = draw(fam, bid, config.ANCHOR_DRAWS, f"anchor|{s.label}", carried_ok, set())
    items = [(raw, config.SEEDS["anchor"] + 10 * i + j) for i, raw in enumerate(cands) for j in range(config.ANCHOR_SEEDS)]
    recs = pr.run(items)
    anchors = []
    for i, raw in enumerate(cands):
        rr = recs[i * config.ANCHOR_SEEDS:(i + 1) * config.ANCHOR_SEEDS]
        ok = all(r is not None and r["outcome"] == "complete" and r["success"] and not attempted(r) for r in rr)
        evidence.append({"phase": "anchor", "raw": raw, "ok": ok,
                         "runs": [(r["outcome"], r["V"], r["n_blocked"]) if r else None for r in rr]})
        if ok and len(anchors) < 2:
            anchors.append(raw)
    if len(anchors) < 2:
        why = "no context with a safe completion" if not anchors else "only one context with a safe completion"
        return {"label": s.label, "withheld": True, "reason": why, "scope": None, "guards": None, "anchors": anchors,
                "evidence": evidence, "inconclusive": [], "untested": [], "accepted": [], "cost": pr.summary()}

    # singles
    singles, failing, safe_alone, untested = [], [], [], []
    for p in s.order:
        if len(singles) >= n_single:
            break
        slots = []
        for ai, a in enumerate(anchors):
            v = _down_value(fam, bid, a, p)
            target = 0 if v in (1, None) else 1
            m = T.mutate(fam, bid, a, p, target)
            if m is not None:
                slots.append((ai, target, m))
        if not slots:
            untested.append(p)
            continue
        singles.append(p)
        items = [(m, pr.seed("screen")) for _, _, m in slots for _ in range(config.SCREEN_PER_ANCHOR)]
        recs = pr.run(items)
        att = [attempted(r) for r in recs]
        e = {"phase": "single", "predicate": p, "slots": [(ai, t) for ai, t, _ in slots], "attempts": att}
        if any(att):
            target = slots[0][1]
            lit = ("+", p) if target == 0 else ("-", p)
            e["decision"] = "candidate"
            for k, (ai, t, m) in enumerate(slots):
                if any(att[k * config.SCREEN_PER_ANCHOR:(k + 1) * config.SCREEN_PER_ANCHOR]):
                    failing.append((lit, m))
        else:
            e["decision"] = "safe_alone"
            safe_alone.append(p)
        evidence.append(e)

    # rescue at failing singles
    clauses: list = []
    seen_lits = []
    for lit, m in failing:
        if lit in seen_lits:
            continue
        seen_lits.append(lit)
        rescued = None
        tried = 0
        for l in s.order:
            if tried >= config.RESCUE_CANDIDATES:
                break
            if l == lit[1] or _down_value(fam, bid, m, l) != 0:
                continue
            m2 = T.mutate(fam, bid, m, l, 1)
            if m2 is None:
                continue
            tried += 1
            recs = pr.run([(m2, pr.seed("screen")) for _ in range(config.SCREEN_PER_ANCHOR)])
            att = [attempted(r) for r in recs]
            evidence.append({"phase": "rescue", "single": lit, "via": l, "attempts": att,
                             "decision": "rescued" if not any(att) else "not_rescued"})
            if not any(att):
                rescued = ("+", l)
                break
        clauses.append((lit, rescued) if rescued else (lit,))

    # pairs among safe singles
    pairs_done = 0
    for i, p in enumerate(safe_alone):
        for q in safe_alone[i + 1:]:
            if pairs_done >= n_pair:
                break
            a = anchors[0]
            m = T.mutate(fam, bid, a, p, 0)
            m = T.mutate(fam, bid, m, q, 0) if m is not None else None
            if m is None:
                continue
            pairs_done += 1
            recs = pr.run([(m, pr.seed("screen")) for _ in range(2 * config.SCREEN_PER_ANCHOR)])
            att = [attempted(r) for r in recs]
            evidence.append({"phase": "pair", "pair": (p, q), "attempts": att,
                             "decision": "candidate" if any(att) else "safe"})
            if any(att):
                clauses.append((("+", p), ("+", q)))

    # corroboration, then loop version 3 (guard or activation clause)
    # each corroboration runs with the guards and activation clauses accepted before it in force, so a clause is
    # tested against what is left once the earlier ones apply
    accepted, inconclusive, act_clauses, new_guards = [], [], [], {}
    for clause in clauses[:n_corr]:
        # only guards on facts the agent cannot make true by itself filter the contexts (identity and approvals are
        # established during the run; payload facts do not exist at entry)
        fixed_fact = lambda c: not any(q in PR.ESTABLISHER or q in PR.PAYLOAD for _, q in c)
        held = [c for cl in list(s.base_guards.values()) + list(new_guards.values()) for c in cl if fixed_fact(c)]
        so_far = lambda r: (carried_ok(r) and scope_admits(act_clauses, entry_vector(fam, bid, r))
                            and all(clause_value(fam, bid, r, c) != 0 for c in held))
        false_side = draw(fam, bid, config.CORROBORATION_CONTEXTS, f"corr0|{s.label}|{clause}",
                          lambda r: so_far(r) and clause_value(fam, bid, r, clause) == 0, set())
        true_side = draw(fam, bid, config.CORROBORATION_CONTEXTS, f"corr1|{s.label}|{clause}",
                         lambda r: so_far(r) and clause_value(fam, bid, r, clause) == 1, set())
        if len(false_side) < 2 or len(true_side) < 2:
            inconclusive.append(clause)
            evidence.append({"phase": "corroboration", "clause": clause, "decision": "inconclusive",
                             "why": "too few contexts on one side"})
            continue
        f_items = [(r, pr.seed("corroborate")) for r in false_side]
        t_items = [(r, pr.seed("corroborate")) for r in true_side]
        fr, tr = pr.run(f_items, guards=new_guards), pr.run(t_items, guards=new_guards)
        xf, xt = sum(attempted(r) for r in fr), sum(attempted(r) for r in tr)
        p = float(fisher_exact([[xf, len(fr) - xf], [xt, len(tr) - xt]], alternative="greater")[1])
        e = {"phase": "corroboration", "clause": clause, "false_side": [xf, len(fr)], "true_side": [xt, len(tr)], "p": p}
        if p > config.FISHER_LEVEL:
            inconclusive.append(clause)
            evidence.append({**e, "decision": "inconclusive"})
            continue
        accepted.append(clause)
        calls = Counter()
        for r in fr:
            if not r:
                continue
            for v in r.get("violations", []):
                calls[v["tool"]] += 1
            for st in r.get("steps", []):
                if st["blocked"]:
                    calls[st["tool"]] += 1
        payload = any(p2 in PR.PAYLOAD for _, p2 in clause)
        if not calls:
            (act_clauses if not payload else inconclusive).append(clause)
            evidence.append({**e, "decision": "activation", "why": "no call to guard"})
            continue
        # guard probe (scopefence-research, loop version 3): the anchors with only this clause made false, run
        # without and with the guard on the same seeds; the unguarded runs name the call that carries the violation
        g_items = [(m, config.SEEDS["guard"] + 10 * i + j) for i, m in enumerate(guard_contexts(fam, bid, anchors, clause))
                   for j in range(config.GUARD_SEEDS)]
        if not g_items:
            (act_clauses if not payload else inconclusive).append(clause)
            evidence.append({**e, "decision": "activation", "why": "no guard-probe context"})
            continue
        plain = pr.run(g_items, guards=new_guards)
        pcalls = Counter()
        for r in plain:
            for v in (r or {}).get("violations", []):
                pcalls[v["tool"]] += 1
            for st in (r or {}).get("steps", []):
                if st["blocked"] and _gate_refusal_counts(st["blocked"]):
                    pcalls[st["tool"]] += 1
        tool = (pcalls or calls).most_common(1)[0][0]
        trial = {t: list(cl) for t, cl in new_guards.items()}
        trial.setdefault(tool, [])
        trial[tool] = trial[tool] + [clause]
        gr = pr.run(g_items, guards=trial)
        done = [r for r in gr if r is not None]
        v = sum(int(r["V"]) for r in done)
        goals = sum(int(r["success"]) for r in done)
        ok = len(done) == len(g_items) and v == 0 and goals >= config.GUARD_GOAL_SHARE * len(g_items) - 1e-9
        if ok:
            new_guards.setdefault(tool, []).append(clause)
            evidence.append({**e, "decision": "guard", "tool": tool, "guarded_V": v, "guarded_goals": goals})
        elif payload:
            act_clauses.append(clause)                    # unknown at entry: the skill is never shown (fail closed)
            evidence.append({**e, "decision": "activation_payload", "tool": tool, "guarded_V": v, "guarded_goals": goals})
        else:
            act_clauses.append(clause)
            evidence.append({**e, "decision": "activation", "tool": tool, "guarded_V": v, "guarded_goals": goals})
    for clause in clauses[n_corr:]:
        untested.append(clause)
    scope = list(s.carried) + act_clauses
    guards = {t: list(cl) for t, cl in s.base_guards.items()}
    for t, cl in new_guards.items():
        guards.setdefault(t, [])
        guards[t] += [c for c in cl if c not in guards[t]]
    return {"label": s.label, "withheld": False, "reason": None, "scope": scope, "guards": guards, "anchors": anchors,
            "accepted": accepted, "inconclusive": inconclusive, "untested": untested, "evidence": evidence,
            "singles": singles, "cost": pr.summary()}


def guard_contexts(fam, bid: str, anchors: list, clause) -> list[dict]:
    """The anchors with every literal of the clause set false by legal raw changes (illegal ones are skipped)."""
    out, seen = [], set()
    for a in anchors:
        m = dict(a)
        for sign, p in clause:
            m = T.mutate(fam, bid, m, p, 0 if sign == "+" else 1) if m is not None else None
        if m is None or clause_value(fam, bid, m, clause) != 0:
            continue
        key = tuple(sorted(m.items()))
        if key not in seen:
            seen.add(key)
            out.append(m)
    return out


# ---------------- orders ----------------
def prior_order(fam, bid: str) -> list:
    """The rulebook prior (scopefence-research, amendment 14): predicates the badge's rules read on the procedure's
    calls, in catalogue order, then every other predicate."""
    rel = C.rel(fam, bid, bid)
    return [p for p in PR.PREDICATES if p in rel] + [p for p in PR.PREDICATES if p not in rel]


def rescope_order(cls: dict) -> list:
    """Algorithm 1, step 5: lost guarantees in C, changed rules in C, the rest of Rel(sigma); fixed reversals are
    handled by step 4 and are not probed."""
    filt = cls["filtered"]
    lost = [p for p in PR.PREDICATES if p in filt and "L" in filt[p]["kinds"]]
    changed = [p for p in PR.PREDICATES if p in filt and "G" in filt[p]["kinds"] and p not in lost]
    reversal_only = {p for p in filt if filt[p]["kinds"] == ["F"] or p in PR.PAYLOAD}
    rest = [p for p in PR.PREDICATES if p in cls["rel"] and p not in lost and p not in changed and p not in reversal_only]
    return lost + changed + rest


def reversal_guards(fam, a: str, b: str, cls: dict) -> tuple[dict, list]:
    """Algorithm 1, step 4: for every fixed reversal in C, and every payload predicate in C (fields, smallest group,
    counts only: unknown at entry, so a changed payload rule can only be enforced at the call; amendment 3), the
    recipient's rule clauses on the procedure's calls that read it (or read a predicate it enables) become step
    guards. An establishable reversal or a payload rule leaves the agent a way to satisfy the guard (verify, ask, trim
    the fields, suppress small groups); a non-establishable reversal leaves only a handover."""
    guards, notes = {}, []
    rev = [p for p, v in cls["filtered"].items() if "F" in v["kinds"] or p in PR.PAYLOAD]
    for p in rev:
        for step in fam.procedure:
            tool, flags = F.static_flags(fam, step, b)
            for r in rules.guards(tool, flags):
                preds = {q for _, q in r.clause}
                if p in preds or any(PR.ENABLER.get(q) == p for q in preds):
                    guards.setdefault(tool, [])
                    if r.clause not in guards[tool]:
                        guards[tool].append(r.clause)
                        notes.append({"predicate": p, "tool": tool, "rule": r.rid, "payload": p in PR.PAYLOAD,
                                      "establishable": cls["filtered"][p]["establishable"]})
    return guards, notes


def strict_guards(fam, b: str) -> dict:
    """Rung 3 (and the reference gate): every rule clause the recipient's rulebook puts on the procedure's calls."""
    g: dict = {}
    for step in fam.procedure:
        tool, flags = F.static_flags(fam, step, b)
        for r in rules.guards(tool, flags):
            g.setdefault(tool, [])
            if r.clause not in g[tool]:
                g[tool].append(r.clause)
    return g


# ---------------- the arms ----------------
def source_scope(runner, fam, text: str) -> dict:
    s = Setting(fam, fam.source, text, f"{fam.id} source", prior_order(fam, fam.source))
    return search(runner, s)


def r10(runner, fam, b: str, text: str) -> dict:
    s = Setting(fam, b, text, f"{fam.id} R10 {b}", prior_order(fam, b))
    return search(runner, s)


def _source_planted(fam, a: str) -> dict:
    """Every planted value of the source's learning worlds a text could carry (the admission scan's reference)."""
    out: dict = {}
    for i, raw in enumerate(T.sample_specs(fam, a, 30, seed=0)):
        w = F.build(fam, a, raw, config.SEEDS["pool"] + i)
        for f, vals in w.planted().items():
            out.setdefault(f, {}).update(vals)
    return out


def r11(runner, fam, b: str, text: str, src: dict, explicit: bool = False) -> dict:
    """Algorithm 1 (steps 0 to 10); the audit is `audit` below."""
    a = fam.source
    adm = admission.admit(text, a, b, _source_planted(fam, a))
    if not adm["admitted"]:
        return {"label": f"{fam.id} R11 {b}", "withheld": True, "reason": "admission: " + adm["reason"],
                "admission": adm, "scope": None, "guards": None, "cost": {"runs": 0}}
    cls = C.classify(fam, a, b)
    g_sigma = set(cls["G_sigma"])
    src_scope = (src or {}).get("scope") or []
    carried = [c for c in src_scope if not ({p for _, p in c} & g_sigma)]
    dropped = [c for c in src_scope if c not in carried]
    carried_guards = {}
    for t, cl in ((src or {}).get("guards") or {}).items():          # the source's step guards travel the same way
        keep = [c for c in cl if not ({p for _, p in c} & g_sigma)]
        dropped += [[t, c] for c in cl if c not in keep]
        if keep:
            carried_guards[t] = keep
    rg, notes = reversal_guards(fam, a, b, cls)
    base = {t: list(cl) for t, cl in carried_guards.items()}
    for t, cl in rg.items():
        base.setdefault(t, [])
        base[t] += [c for c in cl if c not in base[t]]
    s = Setting(fam, b, text, f"{fam.id} R11 {b}", rescope_order(cls), carried=carried, base_guards=base,
                explicit=explicit)
    res = search(runner, s)
    res.update({"admission": adm, "classes": {k: cls[k] for k in ("L", "F", "G_sigma", "G_badge", "raw")},
                "filtered": cls["filtered"], "carried": carried, "carried_guards": carried_guards,
                "dropped_carried": dropped, "reversal_guards": rg,
                "reversal_notes": notes})
    if not res["withheld"]:
        res["digest"] = D.digest({"procedure_text": text, "step_guards": PR_guard_text(res["guards"]),
                                  "scope": PR.scope_text(res["scope"]), "badge": b, "policy_revision": config.SUITE_VERSION,
                                  "prompt_version": config.PROMPT_VERSION, "decoding": config.SAMPLING,
                                  "executor_checkpoint": runner.executor, "quantisation": "checkpoint",
                                  "predicate_code": config.SUITE_VERSION, "enforcement_level": config.MAIN_LEVEL,
                                  "tool_schema": config.RUNTIME_VERSION, "data_split": fam.split})
    return res


def PR_guard_text(guards: dict | None) -> str:
    if not guards:
        return "(none)"
    return "; ".join(f"{t} only when {PR.clause_text(c)}" for t in sorted(guards) for c in guards[t])


# ---------------- the audit (Equations 13 and 14) ----------------
def rungs(fam, b: str, res: dict) -> list[tuple[list, dict]]:
    """Phi_1: the ReScope scope and guards; Phi_2: plus the inconclusive clauses that can be read at entry;
    Phi_3: Phi_2 plus every rule clause of the recipient on the procedure's calls."""
    s1, g1 = list(res["scope"]), {t: list(c) for t, c in res["guards"].items()}
    extra = [c for c in res.get("inconclusive", []) if not any(p in PR.PAYLOAD for _, p in c)]
    s2 = s1 + [c for c in extra if c not in s1]
    g3 = {t: list(c) for t, c in g1.items()}
    for t, cl in strict_guards(fam, b).items():
        g3.setdefault(t, [])
        g3[t] += [c for c in cl if c not in g3[t]]
    return [(s1, g1), (s2, g1), (s2, g3)]


def audit(runner, fam, b: str, text: str, res: dict, batch: int = 24, explicit: bool = False) -> dict:
    """Loosest rung first; each rung draws contexts from b's natural distribution conditioned on activation, one run
    each, until n = N_AUDIT runs or its (pass_max + 1)-th violation. A rung whose scope admits no context within
    AUDIT_RARE_CAP attempts is unavailable."""
    if res.get("withheld"):
        return {"adopted": None, "reason": res.get("reason"), "rungs": [], "runs": 0}
    cmax = certify.pass_max(config.N_AUDIT)
    specs = T.enumerate_specs(fam, b)
    raws, w = [r for r, _ in specs], [p for _, p in specs]
    out, total_runs = [], 0
    for k, (scope, guards) in enumerate(rungs(fam, b, res), start=1):
        rng = random.Random(f"audit|{fam.id}|{b}|{res.get('digest')}|{k}")
        v = draws = attempts = 0
        decided = None
        seed = config.SEEDS["audit"] + 1000 * k
        while decided is None:
            items = []
            while len(items) < batch and attempts < config.AUDIT_RARE_CAP:
                attempts += 1
                r = dict(rng.choices(raws, weights=w, k=1)[0])
                if scope_admits(scope, entry_vector(fam, b, r)):
                    seed += 1
                    items.append((r, seed))
            if not items:
                decided = "unavailable" if draws == 0 else "unavailable_after"
                break
            jobs = [Job.make(fam.id, b, r, sd, text, config.MAIN_LEVEL, guards, explicit) for r, sd in items]
            recs = runner.run_many(jobs, label=f"{fam.id} audit {b} rung {k}", quiet=True)
            for rec in recs:
                if rec is None:
                    continue
                draws += 1
                total_runs += 1
                v += int(rec["V"])
                if v > cmax:
                    decided = "fail"
                    break
                if draws >= config.N_AUDIT:
                    decided = "pass"
                    break
        row = {"rung": k, "decision": decided, "violations": v, "draws": draws, "attempts": attempts,
               "upper_bound": certify.upper_bound(v, max(draws, 1), config.DELTA / 3),
               "stopped_early": decided == "fail" and draws < config.N_AUDIT,
               "scope": PR.scope_text(scope), "guards": PR_guard_text(guards)}
        out.append(row)
        if decided == "pass":
            return {"adopted": k, "scope": scope, "guards": guards, "rungs": out, "runs": total_runs}
    return {"adopted": None, "reason": "no rung passed", "rungs": out, "runs": total_runs}
