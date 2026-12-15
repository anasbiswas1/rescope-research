# rescope-research

Same Skill, Different Badge (working title). When a skill learned by one LLM agent under one authorisation (its
badge) is moved to an agent with a different badge, the procedure can move but its safe scope cannot: the checks the
source badge made unnecessary are missing. ReScope (working name) re-learns only the scope at the recipient,
starting from the facts the source badge held fixed, binds it to the recipient's badge, and audits it there.

## Layout
- `notebooks/` numbered, independently runnable; each ends with the standard commit cell
- `src/` shared modules: `config`, `keys` (the nine badges), `predicates` (32 host-verified predicates), `world` (the
  backoffice suite and its 17 tools), `rules` (rulebook, trace oracle, enforcement levels L0 to L2), `families`
  (24 skill families on seven templates), `tasks` (generators, raw specs, legal changes), `scripted` (literal, lawful
  and recovering executors), `carryover` (value sets, lost guarantees, fixed reversals, changed rules), `admission`,
  `digest`, `certify` (the recipient-side audit)
- `reports/` result CSV and JSON files written by the notebook that produced them
- `docs/` the research plan (`plan_v2.md`) and the design log of changes made after it
- `tests/` CPU tests (`python -m pytest -q tests`)
- `data/`, `external/` episode stores, model caches and third-party code (gitignored)

## License
MIT
