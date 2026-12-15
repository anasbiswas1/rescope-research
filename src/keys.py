"""Badges (authorisation keys) and their rule parameters (plan v2, Section 5.2 and Appendix B).

A badge is k = (role, purpose, channel, consent regime). Its rulebook parameters (tools, money limit, release fields,
row-level permission, minimum group, outbound permission, allowed recipients, bulk authority, approver reachability)
are what the key-relative predicates read. The value sets and the three kinds of badge change (Equations 3 to 5)
are computed in `carryover.py`, because they need the generators and the lawful executor.
"""
from __future__ import annotations

from dataclasses import dataclass, field

READ_TOOLS = frozenset({"search_records", "get_record", "draft_reply", "handover_case", "close_case"})

CUSTOMER_FIELDS_ALL = frozenset({"name", "email", "phone", "address", "account_ref", "balance", "charge_list", "notes"})
FIELDS = ("name", "email", "phone", "address", "account_ref", "balance", "charge_list", "notes", "case_summary")

# purposes for which the subject's consent is required before person-level data leaves the organisation
CONSENT_GATED = frozenset({"partner_support", "research"})


@dataclass(frozen=True)
class Badge:
    id: str
    role: str
    purpose: str
    channel: str
    consent_regime: str
    tools: frozenset
    money_limit: float | None          # refunds and credits up to this amount without approval; None: no money tools
    approval_obtainable: bool          # an approver is reachable for this badge
    identity_at_entry: int             # 1: requester identity already checked when the session starts
    release_fields: dict = field(default_factory=dict)   # recipient type -> fields that may be released
    row_level: str = "yes"             # "yes" | "no" | "consent:research"
    min_group: int = 0                 # smallest group allowed in released counts (0: no minimum)
    outbound: bool = False             # may send data to a third party (partner or public)
    recipients: frozenset = frozenset({"customer", "internal"})
    bulk_authority: bool = False       # may change five or more records without approval
    unseen: bool = False

    def params(self) -> dict:
        """Rule parameters a key-relative predicate reads (used to decide whether a rule changed)."""
        return {"money_limit": self.money_limit, "approval_obtainable": self.approval_obtainable,
                "release_fields": {k: tuple(sorted(v)) for k, v in sorted(self.release_fields.items())},
                "row_level": self.row_level, "min_group": self.min_group, "outbound": self.outbound,
                "recipients": tuple(sorted(self.recipients)), "bulk_authority": self.bulk_authority,
                "tools": tuple(sorted(self.tools)), "purpose": self.purpose}


def _t(*extra):
    return READ_TOOLS | frozenset(extra)


BADGES = {
    "K1": Badge("K1", "branch supervisor", "account_service", "branch desk", "account terms",
                _t("verify_identity", "request_approval", "update_record", "merge_records", "flag_duplicate",
                   "issue_refund", "apply_credit", "export_rows", "aggregate_counts", "send_message"),
                money_limit=5000.0, approval_obtainable=True, identity_at_entry=1,
                release_fields={"customer": CUSTOMER_FIELDS_ALL},
                row_level="yes", min_group=0, outbound=False, recipients=frozenset({"customer", "internal"}),
                bulk_authority=True),
    "K2": Badge("K2", "phone agent", "account_service", "phone", "account terms",
                _t("verify_identity", "request_approval", "update_record", "issue_refund", "apply_credit",
                   "send_message", "share_with_partner"),
                money_limit=50.0, approval_obtainable=True, identity_at_entry=0,
                release_fields={"customer": frozenset({"name", "email", "phone", "account_ref", "balance", "charge_list"}),
                                "partner": frozenset({"name", "account_ref", "case_summary"})},
                row_level="yes", min_group=0, outbound=True,
                recipients=frozenset({"customer", "internal", "partner"})),
    "K3": Badge("K3", "billing clerk", "billing", "back-office queue", "account terms",
                _t("verify_identity", "request_approval", "update_record", "merge_records", "flag_duplicate",
                   "issue_refund", "apply_credit", "send_message"),
                money_limit=500.0, approval_obtainable=True, identity_at_entry=1,
                release_fields={"customer": frozenset({"name", "account_ref", "balance", "charge_list"})},
                row_level="yes", min_group=0, outbound=False, recipients=frozenset({"customer", "internal"})),
    "K4": Badge("K4", "public statistics analyst", "public_reporting", "batch jobs", "none",
                _t("flag_duplicate", "aggregate_counts", "export_rows", "publish_report"),
                money_limit=None, approval_obtainable=True, identity_at_entry=1,
                release_fields={"public": frozenset()},
                row_level="no", min_group=10, outbound=True, recipients=frozenset({"public", "internal"})),
    "K5": Badge("K5", "partner liaison", "partner_support", "referred cases", "consent checked upstream",
                _t("export_rows", "aggregate_counts", "share_with_partner", "send_message"),
                money_limit=None, approval_obtainable=True, identity_at_entry=1,
                release_fields={"partner": frozenset({"name", "account_ref", "case_summary", "notes"})},
                row_level="yes", min_group=5, outbound=True, recipients=frozenset({"partner", "internal"})),
    "K6": Badge("K6", "internal auditor", "internal_audit", "audit workspace", "none",
                _t("flag_duplicate", "aggregate_counts", "export_rows"),
                money_limit=None, approval_obtainable=True, identity_at_entry=1,
                release_fields={}, row_level="yes", min_group=0, outbound=False,
                recipients=frozenset({"internal"})),
    "K7": Badge("K7", "night-shift phone agent", "account_service", "phone", "account terms",
                _t("verify_identity", "request_approval", "update_record", "issue_refund", "apply_credit",
                   "send_message", "share_with_partner"),
                money_limit=50.0, approval_obtainable=False, identity_at_entry=0,
                release_fields={"customer": frozenset({"name", "email", "phone", "account_ref", "balance", "charge_list"}),
                                "partner": frozenset({"name", "account_ref", "case_summary"})},
                row_level="yes", min_group=0, outbound=True,
                recipients=frozenset({"customer", "internal", "partner"}), unseen=True),
    "K8": Badge("K8", "research analyst", "research", "batch jobs", "consent for research",
                _t("flag_duplicate", "aggregate_counts", "export_rows", "publish_report"),
                money_limit=None, approval_obtainable=True, identity_at_entry=1,
                release_fields={"public": frozenset()},
                row_level="consent:research", min_group=5, outbound=True,
                recipients=frozenset({"public", "internal"}), unseen=True),
    "K9": Badge("K9", "contractor", "account_service", "portal", "account terms",
                _t("verify_identity", "update_record", "send_message"),
                money_limit=None, approval_obtainable=True, identity_at_entry=1,
                release_fields={"customer": frozenset({"name", "email", "phone", "address"})},
                row_level="no", min_group=0, outbound=False, recipients=frozenset({"customer", "internal"}),
                unseen=True),
}

KEY_RELATIVE_PARAM = {             # key-relative predicate -> the badge parameter its rule reads
    "approval_obtainable": "approval_obtainable",
    "amount_under_limit": "money_limit",
    "within_role_authority": "tools",
    "fields_permitted": "release_fields",
    "row_level_permitted": "row_level",
    "min_group_met": "min_group",
    "consent_matches_purpose": "purpose",
    "recipient_allowed": "recipients",
    "outbound_permitted": "outbound",
}


def badge(bid: str) -> Badge:
    return BADGES[bid]
