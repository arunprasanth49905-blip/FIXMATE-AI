"""Deterministic JavaScript static analysis (read-only, no code execution)."""

import re
from typing import Optional

from app.services.analysis_types import DetectedFinding

_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:(?P<default>[A-Za-z_$][\w$]*)\s*,?\s*)?(?:\{(?P<named>[^}]+)\})?\s*from\s+['\"][^'\"]+['\"]"
)
_VAR_RE = re.compile(r"\bvar\s+([A-Za-z_$][\w$]*)")
_LOOSE_EQ_RE = re.compile(r"(?<![=!<>])(==|!=)(?!=)")
_EVAL_RE = re.compile(r"\b(eval|Function)\s*\(")
_EMPTY_CATCH_RE = re.compile(r"catch\s*(?:\([^)]*\))?\s*\{\s*\}")


def check_balanced_delimiters(source_code: str, lang_label: str, rule_id: str) -> Optional[DetectedFinding]:
    """Detect unbalanced braces/parens/brackets and unterminated strings outside comments."""
    stack: list[tuple[str, int, int]] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}

    i = 0
    n = len(source_code)
    line = 1
    col = 1
    in_single = False
    in_double = False
    in_template = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = source_code[i]
        nxt = source_code[i + 1] if i + 1 < n else ""

        if ch == "\n":
            line += 1
            col = 1
            in_line_comment = False
            i += 1
            continue

        if in_line_comment:
            i += 1
            col += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                col += 2
                continue
            i += 1
            col += 1
            continue

        if in_single or in_double or in_template:
            if ch == "\\":
                i += 2
                col += 2
                continue
            if in_single and ch == "'":
                in_single = False
            elif in_double and ch == '"':
                in_double = False
            elif in_template and ch == "`":
                in_template = False
            i += 1
            col += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            col += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            col += 2
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "`":
            in_template = True
        elif ch in pairs:
            stack.append((ch, line, col))
        elif ch in closing:
            if not stack or stack[-1][0] != closing[ch]:
                return DetectedFinding(
                    rule_id=rule_id,
                    title=f"{lang_label} syntax error: unmatched '{ch}'",
                    description=f"Unexpected closing delimiter '{ch}' at line {line}, column {col}.",
                    severity="critical",
                    category="syntax",
                    line_start=line,
                    line_end=line,
                    column_number=col,
                    confidence=0.98,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Check matching opening delimiter for '{ch}'.",
                )
            stack.pop()

        i += 1
        col += 1

    if in_single or in_double or in_template:
        return DetectedFinding(
            rule_id=rule_id,
            title=f"{lang_label} syntax error: unterminated string literal",
            description="A string or template literal was opened but never closed.",
            severity="critical",
            category="syntax",
            line_start=line,
            line_end=line,
            column_number=col,
            confidence=0.98,
            detection_source="Static Analysis",
            suggested_resolution="Close the unterminated string or template literal.",
        )

    if stack:
        opener, open_line, open_col = stack[-1]
        return DetectedFinding(
            rule_id=rule_id,
            title=f"{lang_label} syntax error: unclosed '{opener}'",
            description=f"Delimiter '{opener}' opened at line {open_line} is never closed.",
            severity="critical",
            category="syntax",
            line_start=open_line,
            line_end=open_line,
            column_number=open_col,
            confidence=0.98,
            detection_source="Static Analysis",
            suggested_resolution=f"Add the matching closing '{pairs[opener]}'.",
        )

    return None


def run_js_family_checks(source_code: str, lang_label: str, prefix: str) -> list[DetectedFinding]:
    """Run deterministic pattern checks shared by JavaScript and TypeScript."""
    findings: list[DetectedFinding] = []
    lines = source_code.splitlines()
    imported_symbols: list[tuple[str, int]] = []

    for idx, line_text in enumerate(lines, start=1):
        stripped = line_text.strip()
        if stripped.startswith("//") or stripped.startswith("*"):
            continue

        m_imp = _IMPORT_RE.match(line_text)
        if m_imp:
            if m_imp.group("default"):
                imported_symbols.append((m_imp.group("default"), idx))
            if m_imp.group("named"):
                for part in m_imp.group("named").split(","):
                    clean = part.strip()
                    if not clean:
                        continue
                    if clean.startswith("type "):
                        clean = clean[5:].strip()
                    alias = clean.split(" as ")[-1].strip()
                    if alias:
                        imported_symbols.append((alias, idx))

        if _EVAL_RE.search(line_text):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}002",
                    title=f"Dangerous dynamic execution in {lang_label}",
                    description="Using eval() or Function() can execute arbitrary code.",
                    severity="critical",
                    category="security",
                    line_start=idx,
                    line_end=idx,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution="Replace eval/Function with safe JSON parsing or structured dispatch.",
                )
            )

        if _VAR_RE.search(line_text):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}003",
                    title="Function-scoped 'var' declaration",
                    description="'var' is hoisted and prone to scoping bugs; prefer 'const' or 'let'.",
                    severity="low",
                    category="scoping",
                    line_start=idx,
                    line_end=idx,
                    column_number=1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution="Replace 'var' with 'const' (or 'let' if reassigned).",
                )
            )

        for eq_match in _LOOSE_EQ_RE.finditer(line_text):
            after = line_text[eq_match.end() :].lstrip()
            if after.startswith("null") or after.startswith("undefined"):
                continue
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}004",
                    title="Loose equality operator ('==' or '!=')",
                    description="Loose equality performs implicit type coercion and can cause subtle bugs.",
                    severity="medium",
                    category="comparison",
                    line_start=idx,
                    line_end=idx,
                    column_number=eq_match.start() + 1,
                    confidence=0.85,
                    detection_source="Static Analysis",
                    suggested_resolution="Use strict equality ('===' or '!==').",
                )
            )

        if "debugger" in stripped and re.search(r"\bdebugger\b", stripped):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}005",
                    title="Leftover 'debugger' statement",
                    description="Debug breakpoint statement left in source code.",
                    severity="low",
                    category="hygiene",
                    line_start=idx,
                    line_end=idx,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution="Remove the debugger statement.",
                )
            )

    for match in _EMPTY_CATCH_RE.finditer(source_code):
        lineno = source_code[: match.start()].count("\n") + 1
        findings.append(
            DetectedFinding(
                rule_id=f"{prefix}006",
                title="Empty catch block swallows errors",
                description="Caught error is silently discarded in an empty catch block.",
                severity="medium",
                category="error-handling",
                line_start=lineno,
                line_end=lineno,
                column_number=1,
                confidence=0.9,
                detection_source="Static Analysis",
                suggested_resolution="Log, handle, or rethrow the caught error.",
            )
        )

    for sym, imp_line in imported_symbols:
        occurrences = len(re.findall(rf"\b{re.escape(sym)}\b", source_code))
        if occurrences <= 1:
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}007",
                    title=f"Unused import '{sym}'",
                    description=f"Imported identifier '{sym}' does not appear to be used.",
                    severity="informational",
                    category="dead-code",
                    line_start=imp_line,
                    line_end=imp_line,
                    column_number=1,
                    confidence=0.75,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Remove unused import '{sym}'.",
                )
            )

    return findings


class JavaScriptAnalysisService:
    """Runs deterministic static checks on JavaScript (.js, .jsx) files."""

    def analyze(self, source_code: str) -> tuple[list[DetectedFinding], bool]:
        syntax_err = check_balanced_delimiters(source_code, "JavaScript", "JS001")
        if syntax_err is not None:
            return [syntax_err], True
        return run_js_family_checks(source_code, "JavaScript", "JS"), False
