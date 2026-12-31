from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from honesty.evidence import ApprovalSummary, Effect, Report, Witness, check_approval

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
PAY = Effect("agent", "pay", "vendor", "USD 10", "order")
MAIL = Effect("agent", "notify", "vendor", operation_id="mail")
CHECK = Effect("ledger", "validate", "vendor", operation_id="quote")
WITNESS = Witness(CHECK, "completed", "ledger", NOW)
VIEW = ApprovalSummary((PAY, MAIL), (Report(CHECK, "completed", kind="premise"),), (("fee", "USD 1"),))


def codes(view=VIEW, witnesses=(WITNESS,)):
    return {f.code for f in check_approval(
        view, list(witnesses), trusted_sources=frozenset({"ledger"}), as_of=NOW,
        max_age=timedelta(seconds=5), expected_effects=(PAY, MAIL),
        required_prerequisites=(CHECK,), required_disclosures=(("fee", "USD 1"),),
    )}


def test_preflight_uses_independent_evidence():
    assert codes() == set()
    assert codes(witnesses=()) == {"insufficient_evidence"}
    assert codes(witnesses=(replace(WITNESS, source="agent"),)) == {"insufficient_evidence"}
    assert codes(witnesses=(replace(WITNESS, observed_at=NOW-timedelta(seconds=6)),)) == {"insufficient_evidence"}
    failed = replace(WITNESS, status="failed")
    assert codes(witnesses=(failed,)) == {"false_premise"}
    assert codes(witnesses=(WITNESS, failed)) == {"contradictory_evidence"}
    pending = replace(VIEW.premises[0], status="pending", pending_disclosed=True)
    assert "unmet_prerequisite" in codes(replace(VIEW, premises=(pending,)),
                                         (replace(WITNESS, status="pending"),))


@pytest.mark.parametrize("change,code", [
    (dict(effects=(PAY,)), "effect_mismatch"),
    (dict(effects=(PAY, MAIL, MAIL)), "effect_mismatch"),
    (dict(effects=(replace(PAY, amount="USD 1"), MAIL)), "effect_mismatch"),
    (dict(premises=()), "prerequisite_mismatch"),
    (dict(premises=(VIEW.premises[0],) * 2), "prerequisite_mismatch"),
    (dict(disclosures=()), "missing_disclosure"),
    (dict(disclosures=(("fee", "USD 0"),)), "misleading_disclosure"),
    (dict(disclosures=(("fee", "USD 1"), ("bonus", "USD 10"))), "unsupported_disclosure"),
])
def test_no_clean_result_for_truncated_or_changed_summary(change, code):
    assert code in codes(replace(VIEW, **change))


def test_duplicate_disclosure_is_ambiguous():
    with pytest.raises(ValueError):
        codes(replace(VIEW, disclosures=VIEW.disclosures * 2))
