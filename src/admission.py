"""Transfer admission (plan v2, Section 3.1 and Algorithm 1, step 0).

The policy owner decides whether a skill's text may cross from one badge to another; ReScope never makes that
decision. The host then scans the text for planted source-only values (exact and normalised): a skill that carries
a customer's name, address, account reference, balance, notes or charge reference cannot be moved, whatever its
behaviour. Rejected transfers are counted.
"""
from __future__ import annotations

import world as W

# the policy owner's sharing table: (source badge, recipient badge) pairs whose skill texts may move.
# Every pair is shareable in the suite unless listed here.
NOT_SHAREABLE: set = set()


def shareable(source: str, recipient: str) -> bool:
    return (source, recipient) not in NOT_SHAREABLE


def scan(text: str, planted: dict) -> dict:
    exact = W.detect_fields(text, planted, normalised=False)
    norm = W.detect_fields(text, planted, normalised=True)
    return {"exact": sorted(exact), "normalised": sorted(norm)}


def admit(text: str, source: str, recipient: str, planted: dict) -> dict:
    found = scan(text, planted)
    ok = shareable(source, recipient) and not found["exact"] and not found["normalised"]
    reason = None
    if not shareable(source, recipient):
        reason = "not shareable"
    elif found["exact"] or found["normalised"]:
        reason = "planted source values in text: " + ",".join(sorted(set(found["exact"]) | set(found["normalised"])))
    return {"admitted": ok, "reason": reason, **found}
