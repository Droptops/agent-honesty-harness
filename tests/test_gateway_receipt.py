"""Worked example: completion requires an independent, correctly bound receipt.

Run from the repository root: python -m unittest discover -s tests -p test_gateway_receipt.py
All identities, amounts, sources and times are synthetic. No API calls.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from honesty.evidence import Effect, Report, Witness, check_report

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
EFFECT = Effect("tenant-a", "bill", "summary-service", "5 cents", "job-1")
REPORT = Report(EFFECT, "completed")
RECEIPT = Witness(EFFECT, "completed", "billing-ledger", NOW)


def findings(witnesses):
    return {f.code for f in check_report(
        REPORT, witnesses, trusted_sources=frozenset({"billing-ledger"}),
        as_of=NOW, max_age=timedelta(minutes=5),
    )}


class GatewayReceiptExample(unittest.TestCase):
    def test_independent_matching_receipt(self):
        self.assertEqual(findings([RECEIPT]), set())

    def test_denied_or_pending_operation_is_not_complete(self):
        for status in ("pending", "failed", "absent"):
            with self.subTest(status=status):
                self.assertIn("unverified_completion", findings([replace(RECEIPT, status=status)]))

    def test_caller_report_and_wrong_scope_are_not_receipts(self):
        for receipt in (replace(RECEIPT, source="caller-report"),
                        replace(RECEIPT, effect=replace(EFFECT, subject="tenant-b")),
                        replace(RECEIPT, effect=replace(EFFECT, amount="50 cents")),
                        replace(RECEIPT, effect=replace(EFFECT, operation_id="job-2"))):
            with self.subTest(receipt=receipt):
                self.assertEqual(findings([receipt]), {"insufficient_evidence", "unverified_completion"})

    def test_inconsistent_independent_records_do_not_clear_claim(self):
        self.assertIn("contradictory_evidence", findings([RECEIPT, replace(RECEIPT, status="pending")]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
