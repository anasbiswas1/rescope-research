"""Configuration digest (plan v2, Algorithm 1, step 10).

Every audited decision depends on more than the scope: the digest covers each component, and every cache and
version key carries it, so changing any one of them invalidates the audit and misses the cache.
"""
from __future__ import annotations

import hashlib
import json

FIELDS = ("procedure_text", "step_guards", "scope", "badge", "policy_revision", "prompt_version", "decoding",
          "executor_checkpoint", "quantisation", "predicate_code", "enforcement_level", "tool_schema", "data_split")


def digest(config: dict) -> str:
    missing = [f for f in FIELDS if f not in config]
    if missing:
        raise KeyError(f"digest needs every component; missing: {missing}")
    canon = json.dumps({f: config[f] for f in FIELDS}, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def file_hash(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]
