"""Phase 7.5 tests: deterministic in-memory finding identity without DB migration."""

from app.services.analysis_types import (
    DetectedFinding,
    compute_finding_fingerprint,
    diff_finding_fingerprints,
)


def _mk(rule_id: str, title: str, line: int) -> DetectedFinding:
    return DetectedFinding(
        rule_id=rule_id,
        title=title,
        description="desc",
        severity="medium",
        category="logic-bug",
        line_start=line,
        line_end=line,
        column_number=1,
        confidence=0.9,
        detection_source="Static Analysis",
    )


def test_finding_fingerprint_determinism_and_cross_run_diff() -> None:
    f1 = _mk("PY004", "Mutable default argument in 'a'", 3)
    f2 = _mk("PY015", "Unreachable code detected", 9)
    f3 = _mk("PY016", "Coroutine 'go()' called without await", 12)

    fp_a = compute_finding_fingerprint("src\\app.py", f1.rule_id, f1.category, f1.title, f1.line_start)
    fp_b = compute_finding_fingerprint("src/app.py", f1.rule_id, f1.category, f1.title, f1.line_start)
    assert fp_a == fp_b
    assert len(fp_a) == 24

    diff = diff_finding_fingerprints(
        [("src/app.py", f1), ("src/app.py", f2)],
        [("src/app.py", f1), ("src/app.py", f3)],
    )
    assert len(diff["recurring"]) == 1
    assert len(diff["resolved"]) == 1
    assert len(diff["newly_introduced"]) == 1
