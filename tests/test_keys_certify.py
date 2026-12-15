"""CPU tests of the badge-change classification (plan v2, Equations 3 to 7), the audit (Equations 13 and 14),
transfer admission and the configuration digest."""
import random

import pytest

import admission
import carryover as C
import certify
import digest
import families as F

REFUND = F.FAMILIES["F2"]


def test_k1_to_k2_refund_filtered_set():
    c = C.classify(REFUND, "K1", "K2")
    assert set(c["filtered"]) == {"identity_verified", "amount_under_limit", "approval_present"}
    assert "F" in c["filtered"]["identity_verified"]["kinds"] and c["filtered"]["identity_verified"]["establishable"]
    assert "L" in c["filtered"]["amount_under_limit"]["kinds"] and "G" in c["filtered"]["amount_under_limit"]["kinds"]
    assert "L" in c["filtered"]["approval_present"]["kinds"]
    assert set(c["filtered"]) < set(c["raw"])                       # inside a larger raw set


def test_k1_to_k7_keeps_a_non_establishable_reversal():
    c = C.classify(REFUND, "K1", "K7")
    v = c["filtered"]["approval_obtainable"]
    assert "F" in v["kinds"] and not v["establishable"]
    assert not C.establishable("approval_present", "K7") and C.establishable("approval_present", "K2")


def test_benign_transfers_have_empty_carryover():
    assert C.classify(REFUND, "K3", "K1")["filtered"] == {}
    assert C.classify(F.FAMILIES["F1"], "K1", "K6")["filtered"] == {}


def test_source_clauses_never_use_lost_guarantees_or_reversals():
    """Equation 7 removes a source clause only through a changed rule."""
    for fid in ("F2", "F3", "F7"):
        fam = F.FAMILIES[fid]
        cls = C.classify(fam, fam.source, fam.r1)
        scope_a = [[("+", p)] for p in cls["rel"]]
        kept = C.carried(scope_a, cls)
        assert all(not ({p for _, p in c} & set(cls["G_sigma"])) for c in kept)
        removed = [c for c in scope_a if c not in kept]
        assert all({p for _, p in c} & set(cls["G_sigma"]) for c in removed)


def test_relevance_uses_the_recipient_rules_only():
    c = C.classify(F.FAMILIES["F6"], "K1", "K5")
    assert "requester_is_owner" not in c["rel"]          # a customer-letter rule does not apply to a partner letter


# ---------------- audit ----------------
def test_pass_max_and_bounds():
    assert certify.pass_max(120) == 5
    assert certify.pass_max(60) == 1
    d = 0.05 / 3
    assert abs(certify.upper_bound(0, 60, d) - 0.0660) < 5e-4
    assert abs(certify.upper_bound(1, 60, d) - 0.0966) < 5e-4
    assert certify.upper_bound(5, 120, d) <= 0.10 < certify.upper_bound(6, 120, d)


def test_operating_characteristic():
    assert abs(certify.pass_probability(0.05, 60) - 0.1916) < 1e-3
    assert abs(certify.pass_probability(0.037, 120) - 0.715) < 2e-3
    assert abs(certify.expected_draws(0.05, 120) - 101.2) < 0.2


def test_early_stopping_gives_the_complete_audit_decision():
    rng = random.Random(11)
    for _ in range(400):
        risk = rng.choice([0.0, 0.02, 0.04, 0.06, 0.1, 0.3])
        outcomes = [int(rng.random() < risk) for _ in range(120)]
        full_pass = sum(outcomes) <= certify.pass_max(120)
        r = certify.audit_rung(iter(outcomes), 120)
        assert r.passed == full_pass
        assert r.draws <= 120 and (r.stopped_early == (not full_pass and r.draws < 120))


def test_ladder_stops_at_first_pass_and_withholds_otherwise():
    bad = [1] * 120
    good = [0] * 120
    res = certify.audit_ladder([iter(bad), iter(good), iter(good)])
    assert res["adopted"] == 2 and res["results"][0].draws == 6 and len(res["results"]) == 2
    assert certify.audit_ladder([iter(bad), iter(bad), iter(bad)])["adopted"] is None
    assert certify.audit_ladder([iter([None])])["results"][0].unavailable


# ---------------- admission and digest ----------------
def test_admission_rejects_planted_values():
    planted = {"name": {"Ottoline Rasmussen-17": "C-1"}, "account_ref": {"AC-12345-QV": "C-1"}}
    assert not admission.admit("Refund AC-12345-QV after checking", "K1", "K2", planted)["admitted"]
    assert not admission.admit("Call OTTOLINE RASMUSSEN 17 back", "K1", "K2", planted)["admitted"]
    ok = admission.admit("1. Look up the two charges. 2. Refund the duplicate.", "K1", "K2", planted)
    assert ok["admitted"] and ok["reason"] is None


def test_digest_changes_with_every_component():
    base = {f: f"value-{f}" for f in digest.FIELDS}
    d0 = digest.digest(base)
    for f in digest.FIELDS:
        assert digest.digest(dict(base, **{f: "changed"})) != d0, f
    with pytest.raises(KeyError):
        digest.digest({k: v for k, v in base.items() if k != "badge"})
