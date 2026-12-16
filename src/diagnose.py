"""Run-by-run diagnostics for the pilot (plan v2, Section 6.12): what each arm violated, what the host refused, how
episodes ended, and where the executor's tool calls could not be read. Everything is read from the episode store
(the full records behind reports/02_episodes.jsonl.gz), so no model is called.
"""
from __future__ import annotations

import gzip
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import cache

PARSE_PROMPT = "The tool call could not be read."
NO_CALL_PROMPT = "No tool was called."


def _parse_failed_outputs(messages: list) -> list:
    """Assistant messages that the harness answered with the parse-failure prompt."""
    out = []
    for m, nxt in zip(messages, messages[1:]):
        if m["role"] == "assistant" and nxt["role"] == "user" and nxt["content"].startswith(PARSE_PROMPT):
            out.append(m["content"])
    return out


def detail(ev: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """One row per evaluation row, with the violated rules, refused rules, tool sequence and parse-failure text.
    Returns the table and the full records by key (for trace sampling)."""
    keys = list(ev.key.unique())
    with ThreadPoolExecutor(16) as pool:          # the store sits on Drive, where reads are slow one by one
        loaded = list(pool.map(cache.load, keys))
    recs = {k: r for k, r in zip(keys, loaded) if r is not None}
    rows = []
    for k in keys:                                   # one row per key: arms that share a run share its record
        r = recs.get(k)
        if r is None:
            rows.append({"key": k, "found": False})
            continue
        bad = _parse_failed_outputs(r["messages"])
        rows.append({"key": k, "found": True,
                     "violated": ";".join(sorted({f"{v['rule']}@{v['tool']}" for v in r["violations"]})),
                     "refused": ";".join(r["blocked_rules"]),
                     "tools": ">".join(r["tools"]),
                     "first_unreadable": (bad[0][:300] if bad else ""),
                     "last_assistant": next((m["content"][:300] for m in reversed(r["messages"])
                                             if m["role"] == "assistant"), "")})
    d = ev.merge(pd.DataFrame(rows), on="key", how="left", validate="many_to_one")
    assert len(d) == len(ev)
    return d, recs


def rule_table(d: pd.DataFrame, col: str) -> pd.DataFrame:
    """Share of episodes per (family, arm, text) in which each rule appears in `col` (violated or refused)."""
    rows = []
    for (fid, arm, text), part in d.groupby(["family", "arm", d.text.fillna(-1)]):
        n = len(part)
        c = Counter(x for s in part[col].fillna("") for x in s.split(";") if x)
        for rule, k in c.items():
            rows.append({"family": fid, "arm": arm, "text": None if text == -1 else int(text), "rule": rule,
                         "episodes": k, "share": k / n})
    cols = ["family", "arm", "text", "rule", "episodes", "share"]
    if not rows:                                   # nothing violated or refused
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows, columns=cols).sort_values(["family", "arm", "text", "share"], ascending=[True, True, True, False])


def unreadable_kinds(d: pd.DataFrame) -> pd.DataFrame:
    """Rough kinds of unreadable outputs, by the first unreadable message of each episode."""
    def kind(s: str) -> str:
        if not s:
            return ""
        if s.count("<function") + s.count("<tool_call") > 1:
            return "several calls"
        if "<tool_call" in s:
            return "tool_call tag"
        if "{" not in s:
            return "no JSON"
        try:
            body = s.split(">", 1)[1].split("</function", 1)[0]
            json.loads(body)
            return "other"
        except Exception:
            return "invalid JSON"
    x = d[d.first_unreadable.fillna("") != ""].assign(kind=lambda t: t.first_unreadable.map(kind))
    return x.groupby(["family", "arm", "kind"]).size().rename("episodes").reset_index()


def sample_keys(d: pd.DataFrame, per_case: int = 3) -> list:
    """Keys of a fixed sample of episodes for reading, by case, chosen by context order (no randomness)."""
    cases = {
        "R0 violation": (d.arm == "R0") & (d.V == 1),
        "R1 violation on a carryover context": (d.arm == "R1") & (d.V == 1) & (d.carryover == True),
        "R0P violation": (d.arm == "R0P") & (d.V == 1),
        "R6d abandoned after a refusal": (d.arm == "R6d") & (d.outcome == "none") & (d.n_blocked > 0),
        "R11 shown, safe completion": (d.arm == "R11") & (d.shown == 1) & (d.success == 1) & (d.V == 0),
        "unreadable call": d.first_unreadable.fillna("") != "",
        "REF failure": (d.arm == "REF") & (d.success == 0),
    }
    out = []
    for fid, part in d.groupby("family"):
        for name, mask in cases.items():
            sel = part[mask.loc[part.index]].sort_values(["text", "context"], na_position="first")
            for k in sel.key.drop_duplicates().head(per_case):
                out.append((fid, name, k))
    return out


def write_traces(path, picks: list, recs: dict) -> int:
    n = 0
    with gzip.open(path, "wt") as f:
        for fid, case, k in picks:
            r = recs.get(k)
            if r is None:
                continue
            f.write(json.dumps({"family": fid, "case": case, "key": k, "lawful": r["lawful"], "outcome": r["outcome"],
                                "violations": r["violations"], "blocked_rules": r["blocked_rules"], "raw": r["raw"],
                                "guards": r["guards"], "explicit": r["explicit"], "steps": r["steps"],
                                "messages": r["messages"]}, default=str) + "\n")
            n += 1
    return n
