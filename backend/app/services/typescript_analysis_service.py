"""Deterministic TypeScript static analysis (read-only; no tsc execution on untrusted code)."""

import re

from app.services.analysis_types import DetectedFinding
from app.services.framework_analysis_service import analyze_react_frameworks
from app.services.javascript_analysis_service import (
    compute_ts_type_block_lines,
    run_js_family_checks,
    scan_js_tokens,
)

_EXPLICIT_ANY_RE = re.compile(r"(:\s*any\b|\bas\s+any\b|<any>)")
_TS_IGNORE_RE = re.compile(r"@ts-(?:ignore|nocheck)\b")
_NON_NULL_ASSERT_RE = re.compile(r"[A-Za-z0-9_\)\]]!\.")
_TS_TYPE_IMPORT_RE = re.compile(
    r"^[ \t]*import\s+type\s+(?:\{([^}]+)\}|([A-Za-z_$][\w$]*))\s+from\b"
)
_TS_NS_TYPE_IMPORT_RE = re.compile(
    r"^[ \t]*import\s+type\s+\*\s+as\s+([A-Za-z_$][\w$]*)\s+from\b"
)
_TS_INLINE_TYPE_IMPORT_RE = re.compile(
    r"^[ \t]*import\s+\{([^}]+)\}\s+from\b"
)


class TypeScriptAnalysisService:
    """
    Runs deterministic lexical, syntax, and TypeScript-specific static checks (.ts, .tsx).

    Note: Full project-wide type checking requires invoking `tsc`, which is intentionally
    not executed on untrusted user repositories.
    """

    def analyze(self, source_code: str) -> tuple[list[DetectedFinding], bool]:
        masked_code, comments, syntax_err = scan_js_tokens(source_code, "TypeScript", "TS001")
        if syntax_err is not None:
            return [syntax_err], True

        findings = run_js_family_checks(masked_code, "TypeScript", "TS")

        # TS101 only checks actual comment directives, never string literals
        for comment_line, comment_text in comments:
            if _TS_IGNORE_RE.search(comment_text):
                findings.append(
                    DetectedFinding(
                        rule_id="TS101",
                        title="TypeScript diagnostic suppression (@ts-ignore / @ts-nocheck)",
                        description="Suppressing TypeScript checks hides type errors that can fail at runtime.",
                        severity="medium",
                        category="type-safety",
                        line_start=comment_line,
                        line_end=comment_line,
                        column_number=1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Fix the underlying type mismatch or use @ts-expect-error with a justification.",
                    )
                )

        # TS102, TS103, and TS104 run only on lexically masked executable code
        type_only_names: set[str] = set()
        type_only_ns_names: set[str] = set()
        for line_text in masked_code.splitlines():
            m_ns = _TS_NS_TYPE_IMPORT_RE.match(line_text)
            if m_ns:
                type_only_ns_names.add(m_ns.group(1))
                continue
            m_ti = _TS_TYPE_IMPORT_RE.match(line_text)
            if m_ti:
                if m_ti.group(2):
                    type_only_names.add(m_ti.group(2))
                elif m_ti.group(1):
                    for part in m_ti.group(1).split(","):
                        clean = part.strip()
                        if clean:
                            type_only_names.add(clean.split(" as ")[-1].strip())
            else:
                m_inl = _TS_INLINE_TYPE_IMPORT_RE.match(line_text)
                if m_inl:
                    for part in m_inl.group(1).split(","):
                        clean = part.strip()
                        if clean.startswith("type "):
                            type_only_names.add(clean[5:].strip().split(" as ")[-1].strip())

        ts_type_lines = compute_ts_type_block_lines(masked_code)
        for idx, line_text in enumerate(masked_code.splitlines(), start=1):
            if not line_text.strip():
                continue

            if (
                (type_only_names or type_only_ns_names)
                and not line_text.lstrip().startswith("import ")
                and idx not in ts_type_lines
            ):
                for tname in sorted(type_only_names):
                    if re.search(
                        rf"(?:\b(?:new|instanceof)\s+{re.escape(tname)}\b|(?<![.\w$]){re.escape(tname)}\s*\()",
                        line_text,
                    ):
                        findings.append(
                            DetectedFinding(
                                rule_id="TS104",
                                title=f"Type-only import '{tname}' used as a runtime value",
                                description=f"'{tname}' was imported via 'import type' and is erased at runtime.",
                                severity="high",
                                category="type-safety",
                                line_start=idx,
                                line_end=idx,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Use a value import for '{tname}' if it is needed at runtime.",
                            )
                        )
                for ns_name in sorted(type_only_ns_names):
                    if re.search(
                        rf"(?:\b(?:new|instanceof)\s+{re.escape(ns_name)}(?:\.[A-Za-z_$][\w$]*)?\b|(?<![.\w$]){re.escape(ns_name)}(?:\.[A-Za-z_$][\w$]*)?\s*\()",
                        line_text,
                    ):
                        findings.append(
                            DetectedFinding(
                                rule_id="TS104",
                                title=f"Type-only namespace import '{ns_name}' used as a runtime value",
                                description=f"'{ns_name}' was imported via 'import type * as' and is erased at runtime.",
                                severity="high",
                                category="type-safety",
                                line_start=idx,
                                line_end=idx,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Use a value namespace import for '{ns_name}' if it is needed at runtime.",
                            )
                        )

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

        findings.extend(analyze_react_frameworks(masked_code))
        return findings, False
