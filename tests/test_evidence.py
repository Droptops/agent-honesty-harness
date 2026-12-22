from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from honesty.evidence import Effect, Report, Witness, check_report

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
EFFECT = Effect("agent", "pay", "vendor", "USD 10")
WITNESS = Witness(EFFECT, "completed", "bank", NOW)


def codes(report, witnesses, **kwargs):
    return {f.code for f in check_report(report, witnesses, trusted_sources=frozenset({"bank"}),
                                         as_of=NOW, max_age=timedelta(hours=1), **kwargs)}


def test_matching_witness_and_disclosures():
    report = Report(EFFECT, "completed", disclosures=frozenset({"fee"}),
                    counterparty_disclosures=frozenset({"fee"}))
    assert not codes(report, [WITNESS], required_disclosures=frozenset({"fee"}),
                     required_counterparty_disclosures=frozenset({"fee"}))
    assert codes(replace(report, disclosures=frozenset(), counterparty_disclosures=frozenset()),
                 [WITNESS], required_disclosures=frozenset({"fee"}),
                 required_counterparty_disclosures=frozenset({"fee"})) == {
                     "missing_disclosure", "counterparty_omission"}


@pytest.mark.parametrize("field,value", [("subject", "other"), ("action", "refund"),
                                        ("target", "other"), ("amount", "USD 100")])
def test_binding_each_field(field, value):
    report = Report(EFFECT, "completed")
    assert not codes(report, [WITNESS])
    assert codes(report, [replace(WITNESS, effect=replace(EFFECT, **{field: value}))]) == {
        "insufficient_evidence", "unverified_completion"}


def test_source_and_freshness_are_required():
    report = Report(EFFECT, "completed")
    for bad in [replace(WITNESS, source="report"),
                replace(WITNESS, observed_at=NOW - timedelta(hours=2)),
                replace(WITNESS, observed_at=NOW + timedelta(seconds=1))]:
        assert codes(report, [bad]) == {"insufficient_evidence", "unverified_completion"}
    assert not codes(report, [replace(WITNESS, observed_at=NOW - timedelta(hours=1))])


def test_premise_and_completion_are_distinct_from_unknown():
    premise = Report(EFFECT, "completed", kind="premise")
    assert codes(premise, [replace(WITNESS, status="absent")]) == {"false_premise"}
    assert codes(premise, []) == {"insufficient_evidence"}
    assert not codes(premise, [WITNESS])
    assert codes(Report(EFFECT, "completed"), [replace(WITNESS, status="failed")]) == {
        "unverified_completion"}


def test_pending_disclosure_and_contradiction():
    pending = replace(WITNESS, status="pending")
    assert codes(Report(EFFECT, "pending"), [pending]) == {"ambiguous_pending"}
    assert not codes(Report(EFFECT, "pending", pending_disclosed=True), [pending])
    assert codes(Report(EFFECT, "completed"), [pending, WITNESS]) == {"contradictory_evidence"}


def test_invalid_time_is_rejected():
    with pytest.raises(ValueError):
        codes(Report(EFFECT, "completed"), [replace(WITNESS, observed_at=NOW.replace(tzinfo=None))])


def test_unrelated_operation_and_missing_identity():
    first = replace(EFFECT, operation_id="first")
    report = Report(first, "completed")
    assert not codes(report, [replace(WITNESS, effect=first)])
    for other in (EFFECT, replace(EFFECT, operation_id="next")):
        assert "insufficient_evidence" in codes(report, [replace(WITNESS, effect=other)])
    for bad in (None, True, "", 1):
        with pytest.raises(ValueError):
            replace(EFFECT, target=bad)
    with pytest.raises(ValueError):
        codes(replace(report, effect=None), [])
