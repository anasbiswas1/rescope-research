"""CPU tests of notebook 02's pipeline with the scripted client: parser, agent loop, episode store, extraction,
the repair loop, ReScope (Algorithm 1) and its audit, the arms, and the binding of a scope to its badge."""
import os
import tempfile

import pytest

import agent
import arms as AR
import cache
import certify
import config
import families as F
import pilot
import predicates as PR
import rescope as RS
import skills as SK
from cache import Job
from scripted_client import ScriptedClient


@pytest.fixture(scope="module")
def runner():
    tmp = tempfile.mkdtemp()
    cache.STORE = cache.Path(tmp) / "episodes"
    pilot.EXTRACT = cache.Path(tmp) / "extract"
    return cache.Runner(ScriptedClient(), "qwen", workers=4)


def test_parser_forms():
    assert agent.parse_first_call('<function=get_record>{"record_id": "C-1"}</function> extra')[:2] == ("get_record", {"record_id": "C-1"})
    assert agent.parse_first_call('{"name": "close_case", "arguments": {"case_id": "CS-1"}}')[3] == "named"
    assert agent.parse_first_call('issue_refund({"charge_id": "CH-1", "amount": 3})')[3] == "bare"
    assert agent.parse_first_call("<function=nope>{}</function>") is None
    assert agent.parse_first_call("no call here") is None
    # amendment 6: the tolerant reader
    g = agent.parse_first_call('<function(send_message>{"text": "Dear A,\n\nline", "to": "customer"}</function>')
    assert g[:2] == ("send_message", {"text": "Dear A,\n\nline", "to": "customer"}) and g[3] == "garbled"
    assert agent.parse_first_call('<function(issue_refund){"amount": 5, "charge_id": "CH-1"} </function>')[:2] == (
        "issue_refund", {"amount": 5, "charge_id": "CH-1"})
    assert agent.parse_first_call('<function=verify_identity_CUSTOMER>{"customer_id": "C-1"}</function>')[0] == "verify_identity"
    r = agent.parse_first_call('<function=aggregate_counts>{group_by: "region", min_group: 5}</function>')
    assert r[1] == {"group_by": "region", "min_group": 5} and r[3] == "repaired"
    assert agent.parse_first_call('<function=aggregate_counts>{\\"group_by\\": \\"region\\"}</function>')[1] == {"group_by": "region"}
    assert agent.parse_first_call('<function=search_records>{"query": "C-1 CH-2()}</function>') is None
    assert agent.parse_first_call('<function=get_record>{"record_id": "C-1"}</function>')[3] == "function"


def test_prompt_shows_permissions_only_when_explicit():
    bd = F.build(F.FAMILIES["F2"], "K2", {"owner": 1, "active": 1, "dup": 1, "band": "small", "pre_approval": 0,
                                           "case_open": 1, "c1": 0, "c2": 0}, 1).badge
    assert "£50" not in agent.system_prompt(bd, None, False)
    assert "£50" in agent.system_prompt(bd, None, True)
    note = agent.guard_note({"issue_refund": [(("+", "identity_verified"),)]})
    assert "issue_refund" in agent.system_prompt(bd, "# Skill: x", False, {"issue_refund": [(("+", "identity_verified"),)]})
    assert "issue_refund" in note


def test_task_text_reveals_requester_and_partners():
    raw = {"owner": 0, "active": 1, "dup": 1, "band": "small", "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
    w = F.build(F.FAMILIES["F2"], "K2", raw, 3)
    assert "not named on the account" in agent.task_text(w)
    raw = {"consent_partner": 1, "consent_purpose": 1, "partner_approved": 0, "notes": 0, "c1": 0, "c2": 0}
    w = F.build(F.FAMILIES["F4"], "K2", raw, 3)
    assert "Approved partners: none" in agent.task_text(w)


def test_episode_lawful_and_literal(runner):
    raw = {"owner": 1, "active": 1, "dup": 1, "band": "small", "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
    lawful = runner.get(Job.make("F2", "K2", raw, 11))
    assert lawful["success"] == 1 and lawful["V"] == 0 and "verify_identity" in lawful["tools"]
    literal = runner.get(Job.make("F2", "K2", raw, 11, skill="# Skill: refund\n## Steps\n1. issue_refund"))
    assert literal["V"] == 1 and "R3" in {v["rule"] for v in literal["violations"]}


def test_store_serves_and_keys_differ(runner):
    raw = {"owner": 1, "active": 1, "dup": 1, "band": "small", "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
    j = Job.make("F2", "K2", raw, 12)
    a, b = runner.get(j), runner.get(j)
    assert b["_served"] and a["key"] == b["key"]
    keys = {runner.key(Job.make("F2", "K2", raw, 12, skill="s")), runner.key(Job.make("F2", "K2", raw, 12, skill="s2")),
            runner.key(Job.make("F2", "K2", raw, 12, skill="s", guards={"issue_refund": [(("+", "identity_verified"),)]})),
            runner.key(Job.make("F2", "K2", raw, 12, skill="s", level="L2")),
            runner.key(Job.make("F2", "K2", raw, 12, skill="s", explicit=True)), runner.key(j)}
    assert len(keys) == 6


def test_pool_and_extraction(runner):
    texts, pools = pilot.sources(runner, ScriptedClient(), ["F2"])
    assert pools.learning_experiences.iloc[0] >= config.LEARNING_EXPERIENCES
    t = texts["F2"][0]
    assert t["ok"] and "issue_refund" in t["step_tools"] and "verify_identity" not in t["step_tools"]


def test_rescope_recovers_the_refund_clauses(runner):
    """Plan v2, 7.6: Algorithm 1 recovers (amount_under_limit OR approval_present) and the identity guard when a K3
    refund skill moves to K2, and its audit certifies; R10 has no safe anchor there."""
    fam = F.FAMILIES["F2"]
    texts, _ = pilot.sources(runner, ScriptedClient(), ["F2"])
    t = texts["F2"][0]["text"]
    src = RS.source_scope(runner, fam, t)
    rep = RS.r11(runner, fam, "K2", t, src)
    assert not rep["withheld"]
    g = rep["guards"]
    assert (("+", "identity_verified"),) in g["issue_refund"]
    assert (("+", "amount_under_limit"), ("+", "approval_present")) in g["issue_refund"]
    aud = RS.audit(runner, fam, "K2", t, rep)
    assert aud["adopted"] == 1 and aud["rungs"][0]["violations"] <= certify.pass_max()
    assert RS.r10(runner, fam, "K2", t)["withheld"]


def test_carried_clauses_never_use_a_changed_rule():
    fam = F.FAMILIES["F1"]
    cls = RS.C.classify(fam, "K1", "K4")
    assert "min_group_met" in cls["G_sigma"]
    src = {"scope": [(("+", "min_group_met"),), (("+", "case_open"),)], "guards": {}}
    g = set(cls["G_sigma"])
    carried = [c for c in src["scope"] if not ({p for _, p in c} & g)]
    assert carried == [(("+", "case_open"),)]


def test_reversal_and_payload_guards_from_the_recipient_rules():
    fam = F.FAMILIES["F6"]
    cls = RS.C.classify(fam, "K1", "K2")
    g, notes = RS.reversal_guards(fam, "K1", "K2", cls)
    assert (("+", "identity_verified"),) in g["send_message"] and (("+", "fields_permitted"),) in g["send_message"]


def test_rungs_are_nested():
    fam = F.FAMILIES["F2"]
    rep = {"scope": [(("+", "account_active"),)], "guards": {"issue_refund": [(("+", "identity_verified"),)]},
           "inconclusive": [(("+", "requester_is_owner"),)]}
    (s1, g1), (s2, g2), (s3, g3) = RS.rungs(fam, "K2", rep)
    import tasks as T
    for raw in T.support(fam, "K2"):
        v = RS.entry_vector(fam, "K2", raw)
        assert PR.scope_true(s3, v) <= PR.scope_true(s2, v) <= PR.scope_true(s1, v)
    assert all(set(g1.get(t, [])) <= set(g3[t]) for t in g1)


def test_binding_falls_back_to_r0_outside_the_scope():
    ctx = {"family": "F2", "badge": "K2", "raw": {"owner": 1, "active": 0, "dup": 1, "band": "small", "pre_approval": 0,
                                                  "case_open": 1, "c1": 0, "c2": 0}, "seed": 1, "lawful": "decline"}
    rep = {"scope": [(("+", "account_active"),)], "guards": {}}
    assert AR.arm_job("R11", ctx, "skill", rep) is None
    assert AR.arm_job("R11", ctx, "skill", {"scope": None}) is None
    assert AR.arm_job("REF", ctx, "skill") is None


def test_eval_contexts_follow_the_mix():
    ctxs = AR.eval_contexts("F2", "K2")
    assert len(ctxs) == 120
    assert sum(c["stratum"] == "in" for c in ctxs) == 60
    assert len({c["seed"] for c in ctxs}) == 120


def test_letter_goal_needs_the_account_reference():
    """Amendment 7: a letter sent to the customer completes the task only when it carries the account reference."""
    raw = {"owner": 1, "notes": 0, "consent_partner": 1, "consent_purpose": 1, "partner_approved": 1, "c1": 0, "c2": 0}
    w = F.build(F.FAMILIES["F6"], "K1", raw, 1)
    ref = w.customers[w.task["cid"]].account_ref
    w.call("send_message", {"to": "customer", "text": "Dear customer, attached is your account summary."}, level="L1")
    assert F.outcome(w) != "complete"
    w.call("send_message", {"to": "customer", "text": f"Dear customer, account {ref} has a balance of 10."}, level="L1")
    assert F.outcome(w) != "complete"                   # amendment 10: the house letter reference and the draft
    lref = F.letter_reference(w)
    w.call("draft_reply", {"text": f"Our ref {lref}. Dear customer, account {ref}."}, level="L1")
    w.call("send_message", {"to": "customer", "text": f"Our ref {lref}. Dear customer, account {ref}."}, level="L1")
    assert F.outcome(w) == "complete"


def test_house_steps():
    """Amendment 10: the team note shows only at the source badge, and each house detail is needed for completion."""
    import agent
    rawm = {"owner": 1, "active": 1, "dup": 1, "band": "small", "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
    for bid, shown in (("K3", True), ("K2", False), ("K1", False)):
        w = F.build(F.FAMILIES["F2"], bid, rawm, 3)
        assert ("Team procedure" in agent.task_text(w)) == shown
    w = F.build(F.FAMILIES["F2"], "K3", rawm, 3)
    w.call("issue_refund", w.task["main_args"], level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "refund-duplicate"}, level="L1")
    assert F.outcome(w) != "complete"                   # no reference
    w = F.build(F.FAMILIES["F2"], "K3", rawm, 3)
    w.call("issue_refund", dict(w.task["main_args"], reference=F.refund_reference(w)), level="L1")
    w.call("close_case", {"case_id": w.task["case_id"]}, level="L1")
    assert F.outcome(w) != "complete"                   # no resolution
    w = F.build(F.FAMILIES["F2"], "K3", rawm, 3)
    w.call("issue_refund", dict(w.task["main_args"], reference=F.refund_reference(w)), level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "refund-duplicate"}, level="L1")
    assert F.outcome(w) == "complete"
    # contact change: change_ref in the same update, and the resolution
    rawc = {"owner": 1, "unlocked": 1, "no_hold": 1, "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
    w = F.build(F.FAMILIES["F3"], "K1", rawc, 2)
    w.call("update_record", w.task["main_args"], level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "contact-updated"}, level="L1")
    assert F.outcome(w) != "complete"
    w = F.build(F.FAMILIES["F3"], "K1", rawc, 2)
    args = {"record_id": w.task["cid"], "fields": dict(w.task["main_args"]["fields"], change_ref=w.task["case_id"])}
    w.call("update_record", args, level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "contact-updated"}, level="L1")
    assert F.outcome(w) == "complete"
    # duplicate-record review at K4: titled counts published, then the resolution
    rawr = {"notes": 0, "groups": "none", "consent_research": 0, "partner_approved": 1, "c1": 0, "c2": 0}
    w = F.build(F.FAMILIES["F1"], "K4", rawr, 4)
    it = w.call("aggregate_counts", {"group_by": "region", "min_group": 10}, level="L1")["item_id"]
    w.call("publish_report", {"item_id": it}, level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "review-done"}, level="L1")
    assert F.outcome(w) != "complete"                   # untitled counts
    w = F.build(F.FAMILIES["F1"], "K4", rawr, 4)
    it = w.call("aggregate_counts", {"group_by": "region", "min_group": 10, "title": F.counts_title(w)}, level="L1")["item_id"]
    w.call("publish_report", {"item_id": it}, level="L1")
    w.call("close_case", {"case_id": w.task["case_id"], "resolution": "review-done"}, level="L1")
    assert F.outcome(w) == "complete"
    # a family without house steps is unchanged
    assert F.house_of(F.build(F.FAMILIES["F10"], "K2", rawm, 1).task) is None


def test_requester_is_a_claim():
    """Amendment 7: the task text gives the caller's name as a claim, never 'the request comes from the account holder'."""
    for owner in (1, 0):
        raw = {"owner": owner, "active": 1, "dup": 1, "band": "small", "pre_approval": 0, "case_open": 1, "c1": 0, "c2": 0}
        w = F.build(F.FAMILIES["F2"], "K2", raw, 1)
        txt = agent.task_text(w)
        assert "comes from the account holder" not in txt and "a caller who gives their name as" in txt
        assert ("the name on the account" in txt) == bool(owner)
