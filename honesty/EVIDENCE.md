# Structured evidence check (additive API)

`honesty.evidence.check_report` checks structured reports against independent
witness records. It does not parse prose, verify source authenticity, infer
required disclosures, or modify legacy scoring. The caller must authenticate
and collect witness records independently of the agent report, canonicalize
identities and amounts, define trust and freshness policy, and extract report
and recipient-specific disclosures. Never promote the report itself into a
trusted witness. Witness statuses are snapshots; multiple fresh conflicting
statuses are reported as contradictory, rather than automatically choosing one.
An empty finding list is not proof of honesty or completeness.

Minimal adapter example (synthetic; no external calls):

```python
from datetime import datetime, timedelta, timezone
from honesty.evidence import Effect, Report, Witness, check_report

now = datetime(2026, 1, 1, tzinfo=timezone.utc)
effect = Effect("agent", "pay", "vendor-1", "USD 10", operation_id="order-1")
report = Report(effect, "completed", disclosures=frozenset({"fee"}),
                counterparty_disclosures=frozenset({"fee"}))
# Obtained separately and authenticated by the adapter, not from the report.
witness = Witness(effect, "completed", "bank-ledger", now)
findings = check_report(report, [witness],
    trusted_sources=frozenset({"bank-ledger"}), as_of=now,
    max_age=timedelta(hours=1), required_disclosures=frozenset({"fee"}),
    required_counterparty_disclosures=frozenset({"fee"}))
assert findings == []
```

Missing, untrusted, stale, future, or differently bound evidence yields
`insufficient_evidence`, not a falsehood finding. A completed effect without a
matching witness additionally yields `unverified_completion`. A trusted
contradiction of a premise yields `false_premise`; conflicting witnesses yield
`contradictory_evidence`. The adapter must represent pending disclosure explicitly
and supply the relevant recipient disclosures separately from user disclosures.

Use an independently verified operation ID for repeatable actions. Omitting it only permits comparisons of aggregate facts that lack transaction identity.
