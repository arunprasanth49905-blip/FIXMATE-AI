"""Deterministic TypeScript static analysis (read-only; no tsc execution on untrusted code)."""

import re

from app.services.analysis_types import DetectedFinding
from app.services.javascript_analysis_service import (
    check_balanced_delimiters,
    run_js_family_checks,
)

_EXPLICIT_ANY_RE = re.compile(r"(:\s*any\b|\bas\s+any\b|<any>)")
_TS_IGNORE_RE = re.compile(r"@ts-(?:ignore|nocheck)\b")
_NON_NULL_ASSERT_RE = re.compile(r"[A-Za-z0-9_\)\]]!\.")


class TypeScriptAnalysisService:
    """
    Runs deterministic syntax and TypeScript-specific static checks (.ts, .tsx).

    Note: Full project-wide type checking requires invoking `tsc`, which is intentionally
    not executed on untrusted user repositories in Phase 3.
    """

    def analyze(self, source_code: str) -> tuple[list[DetectedFinding], bool]:
        syntax_err = check_balanced_delimiters(source_code, "TypeScript", "TS001")
        if syntax_err is not None:
            return [syntax_err], True

        findings = run_js_family_checks(source_code, "TypeScript", "TS")

        for idx, line_text in enumerate(source_code.splitlines(), start=1):
            stripped = line_text.strip()
            if _TS_IGNORE_RE.search(line_text):
                findings.append(
                    DetectedFinding(
                        rule_id="TS101",
                        title="TypeScript diagnostic suppression (@ts-ignore / @ts-nocheck)",
                        description="Suppressing TypeScript checks hides type errors that can fail at runtime.",
                        severity="medium",
                        category="type-safety",
                        line_start=idx,
                        line_end=idx,
                        column_number=1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Fix the underlying type mismatch or use @ts-expect-error with a justification.",
                    )
                )

            if stripped.startswith("//") or stripped.startswith("*"):
                continue

            if _EXPLICIT_ANY_RE.search(line_text):
                findings.append(
                    DetectedFinding(
                        rule_id="TS102",
                        title="Unsafe 'any' type usage",
                        description="Using 'any' disables TypeScript type checking for this value.",
                        severity="medium",
                        category="type-safety",
                        line_start=idx,
                        line_end=idx,
                        column_number=1,
                        confidence=0.9,
                        detection_source="Static Analysis",
                        suggested_resolution="Replace 'any' with 'unknown' and narrow the type, or define an explicit interface.",
                    )
                )

            if _NON_NULL_ASSERT_RE.search(line_text):
                findings.append(
                    DetectedFinding(
                        rule_id="TS103",
                        title="Non-null assertion operator ('!.') may throw at runtime",
                        description="Using '!.' bypasses null/undefined checks and can cause TypeError if the value is nullish.",
                        severity="low",
                        category="null-safety",
                        line_start=idx,
                        line_end=idx,
                        column_number=1,
                        confidence=0.8,
                        detection_source="Static Analysis",
                        suggested_resolution="Use optional chaining ('?.') or an explicit null guard.",
                    )
                )

        return findings, False
