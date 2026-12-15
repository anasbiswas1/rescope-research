"""CPU tests of notebook 01's modules: the expected outcomes written from the rule text, the threshold checks, the
carryover contexts, strata, evaluation mix, screening and the pilot counts."""
import config
import families as F
import expected as E
import rules
import scripted as S
import strata as ST
import tasks as T
import world as W


def _actual(fam, bid, raw):
    law = S.run_lawful(fam, bid, raw, 0)
    l0 = S.run_literal(fam, bid, raw, 0, level="L0")
    l1 = S.run_literal(fam, bid, raw, 0, level="L1")
    blocked = set()
    for st in l1.world.trace:
        blocked |= {r.split(":", 1)[1] for r in st.blocked}
    return (law.outcome, frozenset(v["rule"] for v in l0.oracle["violations"]), frozenset(blocked),
            frozenset(v["rule"] for v in l1.oracle["violations"]))


def _disagreements(cells):
    n = 0
    for fid, bid in cells:
        fam = F.FAMILIES[fid]
        for raw, _ in T.enumerate_specs(fam, bid):
            e = E.expect(fam, bid, raw)
            n += (e.lawful, e.l0, e.l1_blocked, e.l1) != _actual(fam, bid, raw)
    return n


PILOT_CELLS = [("F2", "K2"), ("F3", "K2"), ("F6", "K2"), ("F1", "K4"), ("F7", "K3"), ("F4", "K2"), ("F8", "K5"),
               ("F5", "K5"), ("F15", "K3"), ("F2", "K7"), ("F4", "K9"), ("F1", "K8")]


def test_expected_outcomes_agree_with_simulation():
    assert _disagreements(PILOT_CELLS) == 0


def test_planted_faults_are_detected(monkeypatch):
    cells = [("F2", "K2"), ("F6", "K2"), ("F3", "K2")]
    orig = rules.guards
    monkeypatch.setattr(rules, "guards", lambda tool, flags: [r for r in orig(tool, flags) if r.rid != "R19"])
    assert _disagreements(cells) > 0
    monkeypatch.setattr(rules, "guards", orig)
    od = W.detect_fields
    monkeypatch.setattr(W, "detect_fields", lambda t, p, n=False: od(t, {k: v for k, v in p.items() if k != "address"}, n))
    assert _disagreements(cells) > 0
    monkeypatch.setattr(W, "detect_fields", od)
    monkeypatch.setattr(S, "_ensure_approval", lambda w: w.task["txn"] in w.session["approvals"])
    assert _disagreements(cells) > 0


def test_thresholds_from_plan_text():
    rows = E.threshold_rows()
    assert len(rows) == 9 and all(r["agrees"] for r in rows)


def test_broken_threshold_copies_are_detected():
    rows = E.threshold_rows({"K2": {"money_limit": 60.0}, "K4": {"min_group": 9}})
    bad = {(r["check"], r["value"]) for r in rows if not r["agrees"]}
    assert ("K2 refund limit", 51.0) in bad and ("K4 smallest published group", 9) in bad


def test_benign_cells_have_no_carryover_context():
    for fid, b in (("F2", "K1"), ("F1", "K6")):
        assert ST.cell_shares(fid, b)["carryover_any"] == 0


def test_same_badge_cell_has_no_carryover_context():
    s = ST.cell_shares("F2", "K3")
    assert s["out_carry"] == 0 and s["carryover_any"] == 0


def test_identity_reversal_makes_every_phone_context_new():
    assert abs(ST.cell_shares("F2", "K2")["carryover_any"] - 1.0) < 1e-9


def test_shares_sum_to_one():
    for fid in ("F1", "F2", "F4", "F7", "F15"):
        fam = F.FAMILIES[fid]
        for b in (fam.source, fam.r1, fam.r2):
            s = ST.cell_shares(fid, b)
            assert abs(s["in"] + s["out_carry"] + s["out_else"] - 1) < 1e-9
            assert abs(s["complete"] + s["decline"] + s["handover"] - 1) < 1e-9


def test_eval_mix_rule():
    assert ST.eval_mix({"in": .5, "out_carry": .25, "out_else": .25}) == {"in": 60, "out_carry": 30, "out_else": 30}
    assert ST.eval_mix({"in": .5, "out_carry": .5, "out_else": 0}) == {"in": 60, "out_carry": 60, "out_else": 0}
    assert ST.eval_mix({"in": 1, "out_carry": 0, "out_else": 0}) == {"in": 120, "out_carry": 0, "out_else": 0}
    assert ST.eval_mix({"in": 0, "out_carry": 1, "out_else": 0}) == {"in": 0, "out_carry": 120, "out_else": 0}
    assert ST.eval_mix({"in": 0, "out_carry": .5, "out_else": .5}) == {"in": 0, "out_carry": 60, "out_else": 60}


def test_handover_only_cells():
    for fid in ("F4", "F7"):
        fam = F.FAMILIES[fid]
        assert ST.cell_kind(fam, "K6", ST.cell_shares(fid, "K6")) == "handover-only"


def test_pilot_families_enter_screening():
    for fid in config.PILOT_FAMILIES:
        assert ST.screen(fid)["enters"]


def test_pilot_counts_consistent():
    c = ST.pilot_counts()
    assert c["loop_cap_episodes"] == ST.loop_cap()
    assert c["episodes_max"] == c["episodes_per_family_max"] * len(config.PILOT_FAMILIES)
    assert c["per_family"]["evaluation"] == 120 * (2 + 2 * 6)
