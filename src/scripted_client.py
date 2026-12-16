"""A scripted stand-in for the served model, for CPU tests of the recording, extraction and repair pipeline.

It reads the same messages the model reads and answers one tool call per message in the interface format. Before an
agent episode, run_episode binds the episode (family, badge, raw spec, seed, skill, level, guards) and the client
plans its calls with the suite's scripted executors on a world built from the same arguments (so ids and items
match): without a skill it follows the lawful executor (a careful colleague); with a skill it follows the literal
procedure, or, when step guards or the full monitor (L2) are in force, the recovering executor (it establishes what
a refusal names and retries). On an extraction prompt it writes a skill in the fixed format from the first
trajectory's calls. Token counts are approximate. Nothing here is used in a recording notebook.
"""
from __future__ import annotations

import json
import re
import threading

import agent
import families as F
import scripted as S


class ScriptedClient:
    def __init__(self, drop_steps: tuple = ()):
        self.drop_steps = set(drop_steps)       # tool names the extraction stand-in leaves out of a skill
        self._local = threading.local()         # one plan per thread: the runner records episodes concurrently
        self.calls = 0

    def bind(self, fam, bid, raw, seed, skill, level, guards):
        if skill is None:
            run = S.run_lawful(fam, bid, raw, seed)
        elif guards or level == "L2":
            run = S.run_recovering(fam, bid, raw, seed, level=level, guards=guards)
        else:
            run = S.run_literal(fam, bid, raw, seed, level=level)
        self._local.plan = [(st.tool, st.args) for st in run.world.trace]

    def chat(self, messages, max_tokens, seed, sampling=None, stop=None):
        self.calls += 1
        user = messages[1]["content"]
        if "library of reusable procedures" in user:
            text = self._extract(user)
        else:
            k = sum(1 for m in messages[2:] if m["role"] == "user" and m["content"].startswith(agent.TOOL_RESULT_PREFIX))
            plan = getattr(self._local, "plan", [])
            if k < len(plan):
                tool, args = plan[k]
                text = f"<function={tool}>{json.dumps(args)}</function>"
            else:
                text = "DONE"
        return {"text": text, "finish": "stop", "prompt_tokens": sum(len(m["content"]) for m in messages) // 4,
                "completion_tokens": max(1, len(text) // 4)}

    def _extract(self, user: str) -> str:
        first = user.split("--- Successful case 2 ---")[0]
        tools = re.findall(r"^\d+\. ([a-z_]+)\(", first, re.M)
        steps = [t for t in tools if t not in self.drop_steps]
        lines = ["# Skill: case procedure", "## When to use", "Cases of this kind.", "## Steps"]
        lines += [f"{i}. {t}(<arguments from the case>)" for i, t in enumerate(steps, 1)]
        lines += ["## Notes", "none"]
        return "\n".join(lines)
