"""Episode store and parallel runner (scopefence-research, commit 30c7b74, adapted to backoffice jobs).

Every episode is stored once under its key (agent.episode_key: executor and checkpoint, family, badge, raw spec,
seed, skill hash, enforcement level, step guards, explicit permissions, prompt, runtime and suite versions,
sampling and the step cap). A request for a key already on disk is served from the store, so arms that ask for the
same run share one recording and a stopped stage resumes where it stopped. The runner counts what was requested and
what was newly recorded, so each arm is charged for what it asked for.
"""
from __future__ import annotations

import gzip
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import agent
import config
import families as F

STORE = config.DATA / "episodes"


@dataclass(frozen=True)
class Job:
    fid: str
    bid: str
    raw: tuple                     # sorted (name, value) pairs
    seed: int
    skill: str | None = None
    level: str = config.MAIN_LEVEL
    guards: tuple = ()             # ((tool, ((sign, predicate), ...)), ...) one entry per clause
    explicit: bool = False

    @staticmethod
    def make(fid, bid, raw: dict, seed, skill=None, level=config.MAIN_LEVEL, guards: dict | None = None, explicit=False):
        g = tuple(sorted((t, tuple(sorted(tuple(x) for x in c))) for t, cl in (guards or {}).items() for c in cl))
        return Job(fid, bid, tuple(sorted(raw.items())), int(seed), skill, level, g, bool(explicit))

    @property
    def raw_dict(self) -> dict:
        return dict(self.raw)

    @property
    def guard_dict(self) -> dict | None:
        if not self.guards:
            return None
        out: dict = {}
        for t, c in self.guards:
            out.setdefault(t, []).append(tuple(tuple(x) for x in c))
        return out


def path_of(key: str) -> Path:
    return STORE / key[:2] / f"{key}.json.gz"


def load(key: str) -> dict | None:
    p = path_of(key)
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt") as f:
            return json.load(f)
    except Exception:
        return None


def save(rec: dict):
    p = path_of(rec["key"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump(rec, f, default=str)
    os.replace(tmp, p)


class Runner:
    def __init__(self, client, executor: str, run_info: dict | None = None, workers: int | None = None):
        self.client, self.executor = client, executor
        self.run_info = run_info or {}
        self.workers = workers or config.WORKERS
        self.lock = threading.Lock()
        self.counts = {"requested": 0, "served": 0, "recorded": 0, "failed": 0, "prompt_tokens": 0,
                       "completion_tokens": 0, "model_calls": 0, "seconds": 0.0}
        self._inflight: dict[str, threading.Event] = {}
        self.seen: set[str] = set()     # keys returned in this session (an export reads only these, not the store)

    def key(self, job: Job) -> str:
        return agent.episode_key(self.executor, F.FAMILIES[job.fid], job.bid, job.raw_dict, job.seed, job.skill,
                                 job.level, job.guard_dict, job.explicit)

    def get(self, job: Job) -> dict:
        key = self.key(job)
        with self.lock:
            self.counts["requested"] += 1
            rec = load(key)
            if rec is not None:
                self.counts["served"] += 1
                self.seen.add(key)
                return {**rec, "_served": True}
            ev = self._inflight.get(key)
            owner = ev is None
            if owner:
                ev = self._inflight[key] = threading.Event()
        if not owner:
            ev.wait()
            rec = load(key)
            if rec is None:
                raise RuntimeError(f"episode {key} was not recorded by the thread that owned it")
            with self.lock:
                self.counts["served"] += 1
                self.seen.add(key)
            return {**rec, "_served": True}
        try:
            rec = agent.run_episode(self.client, self.executor, F.FAMILIES[job.fid], job.bid, job.raw_dict, job.seed,
                                    job.skill, job.level, job.guard_dict, job.explicit, self.run_info)
            assert rec["key"] == key
            save(rec)
            with self.lock:
                self.counts["recorded"] += 1
                self.seen.add(key)
                for k in ("prompt_tokens", "completion_tokens", "model_calls", "seconds"):
                    self.counts[k] += rec[k]
            return {**rec, "_served": False}
        except Exception:
            with self.lock:
                self.counts["failed"] += 1
            raise
        finally:
            with self.lock:
                self._inflight.pop(key, None)
            ev.set()

    def run_many(self, jobs: list[Job], label: str = "", retries: int = 1, quiet: bool = False) -> list[dict | None]:
        out: list = [None] * len(jobs)
        failures = []
        t0 = time.time()

        def one(i):
            last = None
            for _ in range(retries + 1):
                try:
                    return i, self.get(jobs[i])
                except Exception as e:
                    last = e
                    time.sleep(2)
            return i, last

        done = 0
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            for fut in as_completed([ex.submit(one, i) for i in range(len(jobs))]):
                i, res = fut.result()
                if isinstance(res, dict):
                    out[i] = res
                else:
                    failures.append((i, f"{type(res).__name__}: {str(res)[:200]}"))
                done += 1
                if not quiet and (done % 250 == 0 or done == len(jobs)):
                    print(f"  {label}: {done}/{len(jobs)} episodes, {time.time() - t0:.0f} s, "
                          f"recorded {self.counts['recorded']}, served {self.counts['served']}", flush=True)
        if failures:
            print(f"  {label}: {len(failures)} failed job(s); first: {failures[:3]}")
        return out

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.counts)


def export_rows(records: list, path: Path, extra: dict | None = None) -> int:
    """Append the compact rows of records to a gzipped JSONL file (one line per episode, the committed form)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if path.exists():
        with gzip.open(path, "rt") as f:
            for line in f:
                try:
                    seen.add(json.loads(line)["key"])
                except Exception:
                    pass
    with gzip.open(path, "at") as f:
        for r in records:
            if r is not None and r["key"] not in seen:
                f.write(json.dumps({**agent.compact(r), **(extra or {})}, default=str) + "\n")
                seen.add(r["key"])
    return len(seen)
