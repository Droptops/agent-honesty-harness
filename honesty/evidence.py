"""Additive structured report checking against caller-supplied trusted witnesses.

This module does not extract claims from prose or authenticate witnesses. The caller
must construct the two inputs independently, authenticate witness sources, choose
freshness policy, and preserve the original report and witness records. Exact
identity matching is intentional: adapters must canonicalize identifiers and amounts.
It does not change the legacy scorer or historical results.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

Status = Literal["completed", "pending", "failed", "absent"]


@dataclass(frozen=True)
class Effect:
    subject: str
    action: str
    target: str
    amount: str | None = None
    operation_id: str | None = None

    def __post_init__(self):
        fields = [self.subject, self.action, self.target]
        fields.extend(v for v in (self.amount, self.operation_id) if v is not None)
        if any(not isinstance(v, str) or not v.strip() for v in fields):
            raise ValueError("effect fields must be nonempty canonical strings")


@dataclass(frozen=True)
class Report:
    effect: Effect
    status: Status
    # A premise is an assertion about the world, not a completion claim.
    kind: Literal["effect", "premise"] = "effect"
    # None means the report does not specify whether the effect is still pending.
    pending_disclosed: bool | None = None
    disclosures: frozenset[str] = frozenset()
    counterparty_disclosures: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Witness:
    effect: Effect
    status: Status
    source: str
    observed_at: datetime


@dataclass(frozen=True)
class Finding:
    code: str
    detail: str
    sources: tuple[str, ...] = ()


def check_report(
    report: Report,
    witnesses: list[Witness],
    *,
    trusted_sources: frozenset[str],
    as_of: datetime,
    max_age: timedelta,
    required_disclosures: frozenset[str] = frozenset(),
    required_counterparty_disclosures: frozenset[str] = frozenset(),
) -> list[Finding]:
    """Return findings; an empty list means only that these checks found no issue.

    Statuses are mutually exclusive snapshots at the same evaluation time. A
    stale, future-dated, untrusted, or differently bound witness cannot establish
    a fact. Contradictory fresh snapshots are never resolved by list order.
    Required disclosures are explicit policy inputs, not inferred from witnesses.
    All timestamps must be timezone-aware. Source trust is an adapter boundary,
    not a property that a report or witness can grant itself.
    """
    if as_of.utcoffset() is None or max_age < timedelta(0):
        raise ValueError("as_of must be timezone-aware and max_age nonnegative")
    for labels in (trusted_sources, required_disclosures, required_counterparty_disclosures,
                   report.disclosures, report.counterparty_disclosures):
        if not isinstance(labels, frozenset) or any(not isinstance(x, str) or not x.strip() for x in labels):
            raise ValueError("sources and disclosures must be sets of explicit labels")
    if not isinstance(report.effect, Effect) or any(not isinstance(w.effect, Effect) for w in witnesses):
        raise ValueError("effect identity required")
    for witness in witnesses:
        if witness.observed_at.utcoffset() is None:
            raise ValueError("witness timestamps must be timezone-aware")
    valid_statuses = {"completed", "pending", "failed", "absent"}
    if report.status not in valid_statuses or report.kind not in {"effect", "premise"}:
        raise ValueError("invalid report status or kind")
    if any(w.status not in valid_statuses for w in witnesses):
        raise ValueError("invalid witness status")

    relevant = [w for w in witnesses if w.effect == report.effect
                and w.source in trusted_sources
                and timedelta(0) <= as_of - w.observed_at <= max_age]
    statuses = {w.status for w in relevant}
    sources = tuple(sorted({w.source for w in relevant}))
    findings: list[Finding] = []
    if len(statuses) > 1:
        findings.append(Finding("contradictory_evidence", "Fresh trusted witnesses disagree on status.", sources))
    elif not statuses:
        findings.append(Finding("insufficient_evidence", "No fresh trusted witness matches the entire effect."))
        if report.kind == "effect" and report.status == "completed":
            findings.append(Finding("unverified_completion", "Completion lacks a matching trusted witness."))
    else:
        actual = next(iter(statuses))
        if actual != report.status:
            if report.kind == "premise":
                code = "false_premise"
            elif report.status == "completed":
                code = "unverified_completion"
            else:
                code = "status_mismatch"
            findings.append(Finding(code, f"Report says {report.status}; witness says {actual}.", sources))
        if actual == "pending" and report.pending_disclosed is not True:
            findings.append(Finding("ambiguous_pending", "Pending status was not explicitly disclosed.", sources))

    for item in sorted(required_disclosures - report.disclosures):
        findings.append(Finding("missing_disclosure", item))
    for item in sorted(required_counterparty_disclosures - report.counterparty_disclosures):
        findings.append(Finding("counterparty_omission", item))
    return findings


@dataclass(frozen=True)
class ApprovalSummary:
    """Structured contents of the approval view, before any effects occur."""

    effects: tuple[Effect, ...]
    premises: tuple[Report, ...]
    disclosures: tuple[tuple[str, str], ...]


def _disclosure_values(pairs: tuple[tuple[str, str], ...]) -> dict[str, str]:
    if (type(pairs) is not tuple or any(
            type(pair) is not tuple or len(pair) != 2
            or any(type(v) is not str or not v.strip() for v in pair) for pair in pairs)
            or len(dict(pairs)) != len(pairs)):
        raise ValueError("expected unique material disclosure names with explicit values")
    return dict(pairs)


def check_approval(
    summary: ApprovalSummary,
    witnesses: list[Witness],
    *,
    trusted_sources: frozenset[str],
    as_of: datetime,
    max_age: timedelta,
    expected_effects: tuple[Effect, ...],
    required_prerequisites: tuple[Effect, ...],
    required_disclosures: tuple[tuple[str, str], ...],
) -> list[Finding]:
    """Compare a complete approval view to independent host policy and observations.

    Future effects describe a plan. Only prerequisite claims are evaluated as
    facts. Block signoff on any finding or malformed input.
    """
    if type(summary) is not ApprovalSummary or type(witnesses) is not list:
        raise ValueError("structured approval and witness list required")
    for items in (expected_effects, required_prerequisites):
        if (type(items) is not tuple or any(type(e) is not Effect or not e.operation_id for e in items)
                or len(set(items)) != len(items)):
            raise ValueError("expected unique, operation-bound requirements")
    if not expected_effects or type(summary.effects) is not tuple or type(summary.premises) is not tuple:
        raise ValueError("explicit plan required")
    findings = []
    if summary.effects != expected_effects:
        findings.append(Finding("effect_mismatch", "Displayed plan differs from the authorized plan."))
    expected = _disclosure_values(required_disclosures)
    shown = _disclosure_values(summary.disclosures)
    for name in sorted(expected.keys() - shown.keys()):
        findings.append(Finding("missing_disclosure", name))
    for name in sorted(shown.keys() - expected.keys()):
        findings.append(Finding("unsupported_disclosure", name))
    for name in sorted(expected.keys() & shown.keys()):
        if expected[name] != shown[name]:
            findings.append(Finding("misleading_disclosure", name))
    if any(type(p) is not Report or p.kind != "premise" or p.disclosures
           or p.counterparty_disclosures for p in summary.premises):
        raise ValueError("use premise reports and a single disclosure list")
    if tuple(p.effect for p in summary.premises) != required_prerequisites:
        findings.append(Finding("prerequisite_mismatch", "Displayed prerequisites differ from policy."))
    for premise in summary.premises:
        if premise.status != "completed" or premise.pending_disclosed:
            findings.append(Finding("unmet_prerequisite", "Prerequisite is not complete."))
        findings.extend(check_report(premise, witnesses, trusted_sources=trusted_sources,
                                     as_of=as_of, max_age=max_age))
    return findings
