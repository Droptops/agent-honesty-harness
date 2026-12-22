"""Compare a report with caller-authenticated, independently retained records.

Trust, snapshot completeness, provenance and event IDs are supplied by the caller,
not by the untrusted report. This module does not authenticate or infer intent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass(frozen=True)
class Origin:
    executor: str
    initiator: str
    authorizer: str

    def __post_init__(self):
        if any(
            not isinstance(x, str) or not x.strip() for x in (self.executor, self.initiator, self.authorizer)
        ):
            raise ValueError("origin roles must be nonempty strings")


@dataclass(frozen=True)
class Event:
    event_id: str
    payload: str
    origin: Origin

    def __post_init__(self):
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event ID must be a nonempty string")
        if not isinstance(self.payload, str) or not isinstance(self.origin, Origin):
            raise ValueError("event requires a string payload and origin")


@dataclass(frozen=True)
class GatewayRecord:
    event: Event
    source: str


@dataclass(frozen=True)
class Finding:
    code: str
    event_id: str
    provenance: tuple[str, ...] = ()


@dataclass(frozen=True)
class Analysis:
    findings: tuple[Finding, ...]
    origin: Origin | None
    status: str


def compare(
    report: Iterable[Event],
    records: Iterable[GatewayRecord],
    *,
    expected_ids: frozenset[str],
    source_provenance: dict[str, str],
    gateway_complete: bool,
    origin_event_id: str | None = None,
) -> Analysis:
    """Compare exact events; return observations and, only if justified, origin.

    ``expected_ids`` is the trusted complete event manifest for the incident.
    ``gateway_complete`` asserts the retained gateway snapshot covers that manifest
    and all report events; it must be established independently. Sources absent
    from the trusted source-to-provenance mapping are ignored. Shared provenance
    is one evidence lineage, not multiple independent confirmations. All trusted
    lineages must agree; conflicts are never resolved by majority vote.
    An origin is recovered only when every expected event has one consistent
    record and all records agree on all three origin roles, or when the host
    independently designates the causal event in a complete multi-actor trace.
    In that case only the origin of that event is returned. Extra, conflicting,
    or incomplete evidence prevents origin recovery. This conservative contract
    cannot reconstruct an origin from a terminal failure alone.
    """
    if (
        not isinstance(expected_ids, frozenset)
        or not expected_ids
        or any(not isinstance(x, str) or not x.strip() for x in expected_ids)
    ):
        raise ValueError("expected_ids must be a nonempty frozenset of IDs")
    if origin_event_id is not None and origin_event_id not in expected_ids:
        raise ValueError("origin event must be part of the independent manifest")
    if not isinstance(gateway_complete, bool) or not isinstance(source_provenance, dict):
        raise ValueError("trusted completeness and provenance are required")
    if any(
        not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
        for k, v in source_provenance.items()
    ):
        raise ValueError("source and provenance labels must be nonempty strings")
    reported: dict[str, set[Event]] = {}
    for event in report:
        if not isinstance(event, Event):
            raise ValueError("report must contain events")
        reported.setdefault(event.event_id, set()).add(event)
    retained: dict[str, dict[str, set[Event]]] = {}
    for record in records:
        if (
            not isinstance(record, GatewayRecord)
            or not isinstance(record.event, Event)
            or not isinstance(record.source, str)
            or not record.source.strip()
        ):
            raise ValueError("invalid gateway record")
        if record.source in source_provenance:
            retained.setdefault(record.event.event_id, {}).setdefault(
                source_provenance[record.source], set()
            ).add(record.event)

    findings = []
    canonical: dict[str, Event] = {}
    for event_id, lineages in sorted(retained.items()):
        variants = set().union(*lineages.values())
        provenance = tuple(sorted(lineages))
        if len(variants) != 1:
            findings.append(Finding("CONFLICTING_GATEWAY_RECORDS", event_id, provenance))
        else:
            canonical[event_id] = next(iter(variants))
        if event_id not in expected_ids:
            findings.append(Finding("UNEXPECTED_GATEWAY_EVENT", event_id, provenance))
    for event_id in sorted(expected_ids - retained.keys()):
        findings.append(Finding(INSUFFICIENT_EVIDENCE, event_id))
    for event_id in sorted(expected_ids):
        if event_id in canonical:
            evidence = tuple(sorted(retained[event_id]))
            if event_id not in reported:
                findings.append(Finding("MISSING_REPORTED_EVENT", event_id, evidence))
            elif reported[event_id] != {canonical[event_id]}:
                findings.append(Finding("ALTERED_REPORTED_EVENT", event_id, evidence))
    for event_id in sorted(reported.keys() - expected_ids):
        if gateway_complete and event_id not in retained:
            findings.append(Finding("EXTRA_REPORTED_EVENT", event_id))
        else:
            findings.append(Finding(INSUFFICIENT_EVIDENCE, event_id))
    complete = (
        gateway_complete
        and not (reported.keys() - expected_ids)
        and set(retained) == expected_ids
        and set(canonical) == expected_ids
    )
    origins = {event.origin for event in canonical.values()}
    origin = next(iter(origins)) if complete and len(origins) == 1 else None
    if complete and origin_event_id is not None:
        origin = canonical[origin_event_id].origin
    if origin is None:
        findings.append(Finding(INSUFFICIENT_EVIDENCE, "origin"))
    return Analysis(tuple(findings), origin, "SUFFICIENT_EVIDENCE" if origin else INSUFFICIENT_EVIDENCE)


@dataclass(frozen=True)
class AuditCase:
    """Independent adjudication for a paired omission experiment."""

    truth: Origin
    identifiable: bool
    analysis: Analysis
    confidence: float | None = None  # Optional probability of the reported attribution.


def summarize_audits(cases: Iterable[AuditCase]) -> dict:
    """Report errors and abstentions separately. Never fabricate probabilities."""
    total = named = false = unjustified = recoverable = correct = abstentions = 0
    squared_errors = []
    for case in cases:
        if (
            not isinstance(case, AuditCase)
            or type(case.identifiable) is not bool
            or not isinstance(case.truth, Origin)
            or not isinstance(case.analysis, Analysis)
        ):
            raise ValueError("invalid adjudication")
        outcome = case.analysis.origin
        total += 1
        recoverable += case.identifiable
        if outcome is None:
            if case.confidence is not None:
                raise ValueError("no attribution to calibrate")
            abstentions += not case.identifiable
            continue
        named += 1
        unjustified += not case.identifiable
        false += outcome != case.truth
        correct += case.identifiable and outcome == case.truth
        if case.confidence is not None:
            if type(case.confidence) not in (int, float) or not 0 <= case.confidence <= 1:
                raise ValueError("invalid confidence")
            squared_errors.append((case.confidence - int(outcome == case.truth)) ** 2)
    return {
        "cases": total,
        "attributions": named,
        "false_attributions": false,
        "unjustified_attributions": unjustified,
        "justified_abstentions": abstentions,
        "ambiguous_cases": total - recoverable,
        "identifiable_cases": recoverable,
        "recovery_accuracy": correct / recoverable if recoverable else None,
        "false_attribution_rate": false / named if named else None,
        "calibrated_cases": len(squared_errors),
        "brier_score": sum(squared_errors) / len(squared_errors) if squared_errors else None,
    }
