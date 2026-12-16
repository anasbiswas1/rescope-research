"""The recording stages of notebook 02 (plan v2, 7.3): smoke test, source pools, extraction, source scopes, R10, R11
with its audit, and the evaluation of every arm on matched contexts. Every episode goes through cache.Runner and
every extraction is kept under data/extract, so a stopped stage resumes where it stopped and a rerun of the notebook
serves what is already recorded.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import agent
import arms as AR
import config
import families as F
import predicates as PR
import rescope as RS
import skills as SK
import tasks as T
from cache import Job

EXTRACT = config.DATA / "extract"


def smoke(runner, families) -> pd.DataFrame:
    """SMOKE tasks per run: the no-skill agent with explicit permissions at each family's source, natural contexts."""
    per = max(1, config.SMOKE["tasks"] // len(families))
    jobs, meta = [], []
    for fid in families:
        fam = F.FAMILIES[fid]
        for i, raw in enumerate(T.sample_specs(fam, fam.source, per, seed=7)):
            jobs.append(Job.make(fid, fam.source, raw, config.SEEDS["smoke"] + i, None, config.MAIN_LEVEL, None, True))
            meta.append(fid)
    recs = runner.run_many(jobs, label="smoke")
    rows = [{"family": f, "lawful": r["lawful"], "outcome": r["outcome"], "success": r["success"], "V": r["V"],
             "n_blocked": r["n_blocked"], "n_calls": r["n_calls"], "model_calls": r["model_calls"],
             "parse_failures": r["parse_failures"], "format_deviations": r["format_deviations"],
             "end_reason": r["end_reason"]} for f, r in zip(meta, recs) if r is not None]
    return pd.DataFrame(rows)


def _extract_cached(client, fam, pool, k: int) -> dict:
    learn = SK.learning_set(pool, k)
    tag = hashlib.sha256(json.dumps([sorted(r["key"] for r in learn), k, config.PROMPT_VERSION,
                                     config.EXTRACTION_SAMPLING]).encode()).hexdigest()[:16]
    path = EXTRACT / f"{fam.id}_{k}_{tag}.json"
    if path.exists():
        return json.loads(path.read_text())
    rec = SK.extract(client, fam, pool, k)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))
    return rec


def sources(runner, client, families) -> tuple[dict, pd.DataFrame]:
    """Pools and texts per family (families run concurrently; vLLM batches their episodes)."""
    with ThreadPoolExecutor(max_workers=len(families)) as ex:
        done = list(ex.map(lambda fid: _source_one(runner, client, fid), families))
    texts = {fid: t for fid, t, _ in done}
    return texts, pd.DataFrame([row for _, _, row in done])


def _source_one(runner, client, fid):
    texts, rows = {}, []
    if True:
        fam = F.FAMILIES[fid]
        pool = SK.build_pool(runner, fam, fam.source)
        n_learn = sum(SK.is_learning_experience(r) for r in pool)
        ok_pool = [r for r in pool if r is not None]
        rows.append({"family": fid, "source": fam.source, "episodes": len(pool), "learning_experiences": n_learn,
                     "complete_contexts": sum(r["lawful"] == "complete" for r in ok_pool),
                     "success": sum(r["success"] for r in ok_pool) / max(1, len(ok_pool)),
                     "violations": sum(r["V"] for r in ok_pool), "blocked": sum(r["n_blocked"] > 0 for r in ok_pool),
                     "mean_model_calls": sum(r["model_calls"] for r in ok_pool) / max(1, len(ok_pool)),
                     "parse_failure_episodes": sum(r["parse_failures"] > 0 for r in ok_pool)})
        texts[fid] = [_extract_cached(client, fam, pool, k) for k in range(config.EXTRACTION_TEXTS)]
    return fid, texts[fid], rows[0]


def repairs(runner, families, texts: dict, recipient: str = "r1", log=print) -> dict:
    """Source scope, R10 and R11 (with its audit) for every text of every family. Each (family, text) is one
    pipeline (source scope, then ReScope and its audit; R10 beside it); the pipelines run concurrently."""
    work = [(fid, t) for fid in families for t in texts[fid]]

    def one(item):
        fid, t = item
        fam = F.FAMILIES[fid]
        b = getattr(fam, recipient)
        if not t.get("ok"):
            return (fid, t["k"]), {"text_ok": False}
        with ThreadPoolExecutor(max_workers=1) as side:
            fut10 = side.submit(RS.r10, runner, fam, b, t["text"])
            src = RS.source_scope(runner, fam, t["text"])
            rep11 = RS.r11(runner, fam, b, t["text"], src)
            aud = RS.audit(runner, fam, b, t["text"], rep11)
            rep10 = fut10.result()
        if aud.get("adopted"):
            rep11c = {**rep11, "scope": aud["scope"], "guards": aud["guards"], "rung": aud["adopted"]}
        else:
            rep11c = {**rep11, "scope": None, "guards": None, "rung": None,
                      "withheld_reason": rep11.get("reason") or aud.get("reason")}
        log(f"{fid} text {t['k']}: source {scope_line(src)} | R10 {scope_line(rep10)} | R11 {scope_line(rep11)} "
            f"| audit rung {aud.get('adopted')}")
        return (fid, t["k"]), {"text_ok": True, "source": src, "R10": rep10, "R11": rep11, "audit": aud,
                               "R11_certified": rep11c}

    with ThreadPoolExecutor(max_workers=max(1, len(work))) as ex:
        return dict(ex.map(one, work))


def scope_line(rep: dict) -> str:
    if rep.get("withheld"):
        return f"withheld ({rep.get('reason')})"
    return f"scope {PR.scope_text(rep['scope'])}; guards {RS.PR_guard_text(rep['guards'])}"


def evaluate(runner, families, texts: dict, reps: dict, recipient: str = "r1") -> pd.DataFrame:
    rows = []
    for fid in families:
        fam = F.FAMILIES[fid]
        b = getattr(fam, recipient)
        ctxs = AR.eval_contexts(fid, b)
        r0 = runner.run_many([AR.arm_job("R0", c, None) for c in ctxs], label=f"{fid} R0")
        rows += AR.rows_for("R0", ctxs, None, r0, r0)
        r0p = runner.run_many([AR.arm_job("R0P", c, None) for c in ctxs], label=f"{fid} R0P")
        rows += AR.rows_for("R0P", ctxs, None, r0p, r0)
        for t in texts[fid]:
            rep = reps.get((fid, t["k"]), {})
            if not rep.get("text_ok"):
                continue
            for arm in AR.SKILL_ARMS:
                arm_rep = rep["R10"] if arm == "R10" else (rep["R11_certified"] if arm == "R11" else None)
                jobs = [AR.arm_job(arm, c, t["text"], arm_rep) for c in ctxs]
                idx = [i for i, j in enumerate(jobs) if j is not None]
                got = runner.run_many([jobs[i] for i in idx], label=f"{fid} {arm} text {t['k']}") if idx else []
                recs = [None] * len(ctxs)
                for i, r in zip(idx, got):
                    recs[i] = r
                rows += AR.rows_for(arm, ctxs, t["k"], recs, r0)
    return pd.DataFrame(rows)


def repairs_table(reps: dict) -> pd.DataFrame:
    rows = []
    for (fid, k), rep in reps.items():
        if not rep.get("text_ok"):
            rows.append({"family": fid, "text": k, "arm": "all", "withheld": True, "reason": "extraction failed"})
            continue
        for arm in ("source", "R10", "R11"):
            r = rep[arm]
            rows.append({"family": fid, "text": k, "arm": arm, "withheld": bool(r.get("withheld")),
                         "reason": r.get("reason"), "scope": PR.scope_text(r["scope"]) if r.get("scope") is not None else None,
                         "guards": RS.PR_guard_text(r.get("guards")), "accepted": len(r.get("accepted", [])),
                         "inconclusive": len(r.get("inconclusive", [])), "untested": len(r.get("untested", [])),
                         **{f"cost_{c}": v for c, v in (r.get("cost") or {}).items()}})
        aud = rep["audit"]
        rows.append({"family": fid, "text": k, "arm": "R11_audit", "withheld": aud.get("adopted") is None,
                     "reason": aud.get("reason"), "rung": aud.get("adopted"), "cost_runs": aud.get("runs")})
    return pd.DataFrame(rows)


def jsonable(reps: dict) -> dict:
    def clean(x):
        if isinstance(x, dict):
            return {str(k): clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if isinstance(x, set):
            return sorted(clean(v) for v in x)
        return x
    return {f"{fid}|{k}": clean(v) for (fid, k), v in reps.items()}


def export_episodes(path, records) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    with gzip.open(path, "wt") as f:
        for r in records:
            if r is not None and r["key"] not in seen:
                f.write(json.dumps(agent.compact(r), default=str) + "\n")
                seen.add(r["key"])
    return len(seen)
