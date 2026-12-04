"""Deterministic JavaScript lexical & pattern static analysis (read-only, no code execution)."""

import re
from typing import Optional

from app.services.analysis_types import DetectedFinding
from app.services.framework_analysis_service import analyze_react_frameworks

_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:(?P<type_kw>type\s+))?(?:(?P<default>[A-Za-z_$][\w$]*)\s*,?\s*)?(?:\{(?P<named>[^}]+)\})?\s*from\s+['\"][^'\"]+['\"]"
)
_VAR_RE = re.compile(r"\bvar\s+([A-Za-z_$][\w$]*)")
_LOOSE_EQ_RE = re.compile(r"(?<![=!<>])(==|!=)(?!=)")
_EVAL_RE = re.compile(r"\b(eval|Function)\s*\(")
_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
_ASSIGN_IN_COND_RE = re.compile(r"\b(?:if|while)\s*\(\s*[A-Za-z_$][\w$.]*\s*=(?![=>])[^=]")
_UNREACHABLE_AFTER_RETURN_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:return\b[^;\n]*;|throw\b[^;\n]*;)[ \t]*\n[ \t]*(?![}\s]|$)(?:const|let|var|return|throw|if|for|while|[A-Za-z_$][\w$]*\s*[=(])"
)

_REGEX_PRECEDING_KEYWORDS: frozenset[str] = frozenset(
    {"return", "typeof", "void", "delete", "await", "yield", "case", "throw", "in", "of", "else"}
)
_REGEX_PRECEDING_CHARS: frozenset[str] = frozenset("([{,;:=!&|?~^+-*%<>")


def scan_js_tokens(
    source_code: str, lang_label: str, rule_id: str
) -> tuple[str, list[tuple[int, str]], Optional[DetectedFinding]]:
    """
    Lexically scan JS/TS source code, returning (masked_code, comments, syntax_error).

    `masked_code` preserves exact length and line breaks while replacing comment,
    string/template literal contents, and regex literal contents with spaces.
    """
    n = len(source_code)
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    stack: list[tuple[str, int, int]] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}

    # Stack for template interpolation braces: stores brace depth when `${` was entered
    template_expr_braces: list[int] = []

    i = 0
    line = 1
    col = 1
    last_sig_char = ""
    last_ident = ""

    def _is_regex_start() -> bool:
        # JSX/TSX closing tags (`</div>`, `</>`) begin with `</`, never a regex literal
        if last_sig_char == "<" and i > 0 and source_code[i - 1] == "<":
            return False
        if last_sig_char == "":
            return True
        if last_sig_char in _REGEX_PRECEDING_CHARS:
            return True
        if last_ident in _REGEX_PRECEDING_KEYWORDS:
            return True
        return False

    while i < n:
        ch = source_code[i]
        nxt = source_code[i + 1] if i + 1 < n else ""

        if ch == "\n":
            out.append("\n")
            line += 1
            col = 1
            i += 1
            continue

        # Line comment
        if ch == "/" and nxt == "/":
            start_line = line
            buf: list[str] = []
            while i < n and source_code[i] != "\n":
                buf.append(source_code[i])
                out.append(" ")
                i += 1
                col += 1
            comments.append((start_line, "".join(buf)))
            continue

        # Block comment
        if ch == "/" and nxt == "*":
            start_line = line
            buf = ["/*", ]
            out.extend([" ", " "])
            i += 2
            col += 2
            closed = False
            while i < n:
                c = source_code[i]
                if c == "\n":
                    out.append("\n")
                    buf.append("\n")
                    line += 1
                    col = 1
                    i += 1
                    continue
                if c == "*" and i + 1 < n and source_code[i + 1] == "/":
                    out.extend([" ", " "])
                    buf.append("*/")
                    i += 2
                    col += 2
                    closed = True
                    break
                out.append(" ")
                buf.append(c)
                i += 1
                col += 1
            comments.append((start_line, "".join(buf)))
            if not closed:
                return (
                    "".join(out),
                    comments,
                    DetectedFinding(
                        rule_id=rule_id,
                        title=f"{lang_label} syntax error: unterminated block comment",
                        description=f"Block comment opened at line {start_line} is never closed.",
                        severity="critical",
                        category="syntax",
                        line_start=start_line,
                        line_end=start_line,
                        column_number=1,
                        confidence=0.98,
                        detection_source="Static Analysis",
                        suggested_resolution="Close the block comment with '*/'.",
                    ),
                )
            continue

        # Single or double quoted string
        if ch in ("'", '"'):
            quote = ch
            out.append(quote)
            i += 1
            col += 1
            closed = False
            while i < n:
                c = source_code[i]
                if c == "\\":
                    out.append(" ")
                    i += 1
                    col += 1
                    if i < n:
                        out.append("\n" if source_code[i] == "\n" else " ")
                        if source_code[i] == "\n":
                            line += 1
                            col = 1
                        else:
                            col += 1
                        i += 1
                    continue
                if c == "\n":
                    out.append("\n")
                    line += 1
                    col = 1
                    i += 1
                    break
                if c == quote:
                    out.append(quote)
                    i += 1
                    col += 1
                    closed = True
                    break
                out.append(" ")
                i += 1
                col += 1
            if not closed:
                return (
                    "".join(out),
                    comments,
                    DetectedFinding(
                        rule_id=rule_id,
                        title=f"{lang_label} syntax error: unterminated string literal",
                        description="A string literal was opened but never closed.",
                        severity="critical",
                        category="syntax",
                        line_start=line,
                        line_end=line,
                        column_number=col,
                        confidence=0.98,
                        detection_source="Static Analysis",
                        suggested_resolution="Close the unterminated string literal.",
                    ),
                )
            last_sig_char = quote
            last_ident = ""
            continue

        # Template literal
        if ch == "`":
            out.append("`")
            i += 1
            col += 1
            closed = False
            while i < n:
                c = source_code[i]
                if c == "\\":
                    out.append(" ")
                    i += 1
                    col += 1
                    if i < n:
                        out.append("\n" if source_code[i] == "\n" else " ")
                        if source_code[i] == "\n":
                            line += 1
                            col = 1
                        else:
                            col += 1
                        i += 1
                    continue
                if c == "\n":
                    out.append("\n")
                    line += 1
                    col = 1
                    i += 1
                    continue
                if c == "`":
                    out.append("`")
                    i += 1
                    col += 1
                    closed = True
                    break
                if c == "$" and i + 1 < n and source_code[i + 1] == "{":
                    out.extend(["$", "{"])
                    stack.append(("{", line, col + 1))
                    template_expr_braces.append(len(stack))
                    i += 2
                    col += 2
                    last_sig_char = "{"
                    last_ident = ""
                    break
                out.append(" ")
                i += 1
                col += 1
            if not closed and not template_expr_braces:
                return (
                    "".join(out),
                    comments,
                    DetectedFinding(
                        rule_id=rule_id,
                        title=f"{lang_label} syntax error: unterminated template literal",
                        description="A template literal was opened but never closed.",
                        severity="critical",
                        category="syntax",
                        line_start=line,
                        line_end=line,
                        column_number=col,
                        confidence=0.98,
                        detection_source="Static Analysis",
                        suggested_resolution="Close the unterminated template literal with '`'.",
                    ),
                )
            if closed:
                last_sig_char = "`"
                last_ident = ""
            continue

        # Regex literal
        if ch == "/" and _is_regex_start():
            out.append("/")
            i += 1
            col += 1
            in_class = False
            closed = False
            while i < n:
                c = source_code[i]
                if c == "\\":
                    out.append(" ")
                    i += 1
                    col += 1
                    if i < n and source_code[i] != "\n":
                        out.append(" ")
                        i += 1
                        col += 1
                    continue
                if c == "\n":
                    out.append("\n")
                    line += 1
                    col = 1
                    i += 1
                    break
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    out.append("/")
                    i += 1
                    col += 1
                    closed = True
                    while i < n and source_code[i].isalpha():
                        out.append(source_code[i])
                        i += 1
                        col += 1
                    break
                out.append(" ")
                i += 1
                col += 1
            if not closed:
                return (
                    "".join(out),
                    comments,
                    DetectedFinding(
                        rule_id=rule_id,
                        title=f"{lang_label} syntax error: unterminated regex literal",
                        description="A regular expression literal was opened but never closed.",
                        severity="critical",
                        category="syntax",
                        line_start=line,
                        line_end=line,
                        column_number=col,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Close the regular expression literal with '/'.",
                    ),
                )
            last_sig_char = "/"
            last_ident = ""
            continue

        # Regular code character
        out.append(ch)
        if ch in pairs:
            stack.append((ch, line, col))
            last_sig_char = ch
            last_ident = ""
        elif ch in closing:
            if not stack or stack[-1][0] != closing[ch]:
                return (
                    "".join(out),
                    comments,
                    DetectedFinding(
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
                    ),
                )
            if template_expr_braces and len(stack) == template_expr_braces[-1] and ch == "}":
                stack.pop()
                template_expr_braces.pop()
                # Resume scanning the rest of the enclosing template literal
                i += 1
                col += 1
                closed_tpl = False
                while i < n:
                    c = source_code[i]
                    if c == "\\":
                        out.append(" ")
                        i += 1
                        col += 1
                        if i < n:
                            out.append("\n" if source_code[i] == "\n" else " ")
                            if source_code[i] == "\n":
                                line += 1
                                col = 1
                            else:
                                col += 1
                            i += 1
                        continue
                    if c == "\n":
                        out.append("\n")
                        line += 1
                        col = 1
                        i += 1
                        continue
                    if c == "`":
                        out.append("`")
                        i += 1
                        col += 1
                        closed_tpl = True
                        break
                    if c == "$" and i + 1 < n and source_code[i + 1] == "{":
                        out.extend(["$", "{"])
                        stack.append(("{", line, col + 1))
                        template_expr_braces.append(len(stack))
                        i += 2
                        col += 2
                        break
                    out.append(" ")
                    i += 1
                    col += 1
                if not closed_tpl and not template_expr_braces:
                    return (
                        "".join(out),
                        comments,
                        DetectedFinding(
                            rule_id=rule_id,
                            title=f"{lang_label} syntax error: unterminated template literal",
                            description="A template literal was opened but never closed.",
                            severity="critical",
                            category="syntax",
                            line_start=line,
                            line_end=line,
                            column_number=col,
                            confidence=0.98,
                            detection_source="Static Analysis",
                            suggested_resolution="Close the unterminated template literal with '`'.",
                        ),
                    )
                last_sig_char = "`" if closed_tpl else "{"
                last_ident = ""
                continue
            stack.pop()
            last_sig_char = ch
            last_ident = ""
        elif ch.isalnum() or ch in ("_", "$"):
            if last_sig_char == "IDENT":
                last_ident += ch
            else:
                last_ident = ch
                last_sig_char = "IDENT"
        elif not ch.isspace():
            last_sig_char = ch
            last_ident = ""

        i += 1
        col += 1

    if stack:
        opener, open_line, open_col = stack[-1]
        return (
            "".join(out),
            comments,
            DetectedFinding(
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
            ),
        )

    return "".join(out), comments, None


def check_balanced_delimiters(
    source_code: str, lang_label: str, rule_id: str
) -> Optional[DetectedFinding]:
    """Backward-compatible wrapper returning any lexical/delimiter syntax error."""
    _, _, syntax_err = scan_js_tokens(source_code, lang_label, rule_id)
    return syntax_err


def run_js_family_checks(
    masked_code: str, lang_label: str, prefix: str
) -> list[DetectedFinding]:
    """Run deterministic pattern checks on lexically masked JavaScript/TypeScript code."""
    findings: list[DetectedFinding] = []
    lines = masked_code.splitlines()
    imported_symbols: list[tuple[str, int]] = []

    for idx, line_text in enumerate(lines, start=1):
        stripped = line_text.strip()
        if not stripped:
            continue

        m_imp = _IMPORT_RE.match(line_text)
        if m_imp:
            if m_imp.group("type_kw"):
                # TypeScript type-only imports are erased at runtime and often used in annotations
                pass
            else:
                if m_imp.group("default"):
                    imported_symbols.append((m_imp.group("default"), idx))
                if m_imp.group("named"):
                    for part in m_imp.group("named").split(","):
                        clean = part.strip()
                        if not clean or clean.startswith("type "):
                            continue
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
            before = line_text[: eq_match.start()].rstrip()
            after = line_text[eq_match.end() :].lstrip()
            if (
                after.startswith("null")
                or after.startswith("undefined")
                or re.search(r"\b(?:null|undefined)$", before)
            ):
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

        if re.search(r"\bdebugger\b", stripped):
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

        if _ASSIGN_IN_COND_RE.search(line_text):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}008",
                    title="Suspicious assignment inside conditional expression",
                    description="Single '=' inside an if/while condition may be an unintended assignment instead of '==='.",
                    severity="high",
                    category="logic-bug",
                    line_start=idx,
                    line_end=idx,
                    column_number=1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution="Use '===' for comparison or move the assignment outside the condition.",
                )
            )

    for match in _EMPTY_CATCH_RE.finditer(masked_code):
        lineno = masked_code[: match.start()].count("\n") + 1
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

    unreachable_lines: set[int] = set()
    for match in _UNREACHABLE_AFTER_RETURN_RE.finditer(masked_code):
        lineno = masked_code[: match.end()].count("\n") + 1
        unreachable_lines.add(lineno)
        findings.append(
            DetectedFinding(
                rule_id=f"{prefix}009",
                title="Unreachable code after return/throw",
                description="Statement following return or throw in the same block will not execute.",
                severity="low",
                category="dead-code",
                line_start=lineno,
                line_end=lineno,
                column_number=1,
                confidence=0.85,
                detection_source="Static Analysis",
                suggested_resolution="Remove the unreachable statement or adjust control flow.",
            )
        )

    for idx, line_text in enumerate(lines, start=1):
        if idx in unreachable_lines:
            continue
        if re.search(r"\b(?:return|throw)\b[^;\n]*;[ \t]*(?![ \t]*(?:\}|$))\S", line_text):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}009",
                    title="Unreachable code after return/throw",
                    description="Statement following return or throw on the same line will not execute.",
                    severity="low",
                    category="dead-code",
                    line_start=idx,
                    line_end=idx,
                    column_number=1,
                    confidence=0.85,
                    detection_source="Static Analysis",
                    suggested_resolution="Remove the unreachable statement or adjust control flow.",
                )
            )

    for sym, imp_line in imported_symbols:
        occurrences = len(re.findall(rf"\b{re.escape(sym)}\b", masked_code))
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
                    confidence=0.8,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Remove unused import '{sym}'.",
                )
            )

    # Phase 8.3 & 8.12: Block-scope-aware duplicate const/let (011), const reassignment (010), top-level return (012)
    # Process statements split on masked `{`, `}`, `;` so same-line declarations after `{` or `;` are tracked safely.
    scopes: list[dict[str, tuple[str, int]]] = [{}]
    _CONTROL_FLOW_KW = frozenset({"if", "while", "for", "switch", "catch", "with"})

    def _declare_binding(scope: dict[str, tuple[str, int]], kw: str, ident: str, lineno: int) -> None:
        if kw in ("const", "let") and ident in scope and scope[ident][0] in ("const", "let"):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}011",
                    title=f"Duplicate block-scoped declaration '{ident}'",
                    description=f"Identifier '{ident}' was already declared at line {scope[ident][1]} in the same scope.",
                    severity="high",
                    category="scoping",
                    line_start=lineno,
                    line_end=lineno,
                    column_number=1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Rename or remove the duplicate '{ident}' declaration.",
                )
            )
        elif kw == "var":
            scope[ident] = ("var", lineno)
        else:
            scope.setdefault(ident, (kw, lineno))

    def _check_stmt_segment(seg: str, lineno: int) -> None:
        cur_scope = scopes[-1]
        m_decl = re.match(r"^[ \t]*(?:export\s+)?(const|let|var)\s+([A-Za-z_$][\w$]*)\b", seg)
        if m_decl:
            _declare_binding(cur_scope, m_decl.group(1), m_decl.group(2), lineno)

        if len(scopes) == 1 and re.match(r"^[ \t]*return\b", seg):
            findings.append(
                DetectedFinding(
                    rule_id=f"{prefix}012",
                    title="'return' statement outside function",
                    description="A top-level 'return' statement is invalid outside a function body.",
                    severity="high",
                    category="syntax",
                    line_start=lineno,
                    line_end=lineno,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution="Move the return statement inside a function or remove it.",
                )
            )

        m_assign = re.match(
            r"^[ \t]*(?:([A-Za-z_$][\w$]*)\s*(?:[+\-*/%]?=)(?![=>])|([A-Za-z_$][\w$]*)\s*(?:\+\+|--)|(?:\+\+|--)\s*([A-Za-z_$][\w$]*))",
            seg,
        )
        if m_assign:
            ident = m_assign.group(1) or m_assign.group(2) or m_assign.group(3)
            for sc in reversed(scopes):
                if ident in sc:
                    if sc[ident][0] == "const":
                        findings.append(
                            DetectedFinding(
                                rule_id=f"{prefix}010",
                                title=f"Assignment to constant variable '{ident}'",
                                description=f"'{ident}' was declared with 'const' and cannot be reassigned.",
                                severity="high",
                                category="scoping",
                                line_start=lineno,
                                line_end=lineno,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Declare '{ident}' with 'let' if it needs to be reassigned.",
                            )
                        )
                    break

    for idx, line_text in enumerate(lines, start=1):
        # Handle destructuring declarations (`const { a, b: c } = ...` or `const [x, y] = ...`) without splitting `{` as a block
        m_obj_dest = re.match(r"^[ \t]*(?:export\s+)?(const|let|var)\s*\{([^}]*)\}\s*=", line_text)
        if m_obj_dest:
            kw = m_obj_dest.group(1)
            for part in m_obj_dest.group(2).split(","):
                clean = part.strip().split("=")[0].strip()
                if not clean:
                    continue
                ident = clean.split(":")[-1].strip().lstrip(".")
                if re.fullmatch(r"[A-Za-z_$][\w$]*", ident):
                    _declare_binding(scopes[-1], kw, ident, idx)
            continue

        m_arr_dest = re.match(r"^[ \t]*(?:export\s+)?(const|let|var)\s*\[([^\]]*)\]\s*=", line_text)
        if m_arr_dest:
            kw = m_arr_dest.group(1)
            for part in m_arr_dest.group(2).split(","):
                ident = part.strip().split("=")[0].strip().lstrip(".")
                if re.fullmatch(r"[A-Za-z_$][\w$]*", ident):
                    _declare_binding(scopes[-1], kw, ident, idx)
            continue

        for token in re.split(r"([{};])", line_text):
            if token == "{":
                new_scope: dict[str, tuple[str, int]] = {}
                m_fn_params = re.search(
                    r"(?:(function\b[^\(]*)|(\b[A-Za-z_$][\w$]*)|\))\s*\(([^)]*)\)", line_text
                )
                if m_fn_params and (m_fn_params.group(2) not in _CONTROL_FLOW_KW):
                    for p in m_fn_params.group(3).split(","):
                        p_name = p.strip().split(":")[0].split("=")[0].strip().lstrip(".")
                        if re.fullmatch(r"[A-Za-z_$][\w$]*", p_name):
                            new_scope[p_name] = ("param", idx)
                scopes.append(new_scope)
            elif token == "}":
                if len(scopes) > 1:
                    scopes.pop()
            elif token == ";":
                continue
            elif token.strip():
                _check_stmt_segment(token, idx)

    return findings


def compute_ts_type_block_lines(masked_code: str) -> set[int]:
    """Return 1-based line numbers inside TypeScript `interface`, `type = { ... }`, or `declare` lines/blocks."""
    type_lines: set[int] = set()
    brace_depth = 0
    block_entry_depth: Optional[int] = None
    type_header_re = re.compile(
        r"^[ \t]*(?:export\s+)?(?:declare\s+)?(?:interface\b|type\b)"
    )
    for idx, line_text in enumerate(masked_code.splitlines(), start=1):
        is_header = bool(type_header_re.match(line_text))
        if block_entry_depth is not None or is_header:
            type_lines.add(idx)
        opens = line_text.count("{")
        closes = line_text.count("}")
        if is_header and block_entry_depth is None and opens > closes:
            block_entry_depth = brace_depth + 1
        brace_depth = max(0, brace_depth + opens - closes)
        if block_entry_depth is not None and brace_depth < block_entry_depth:
            block_entry_depth = None
    return type_lines


class JavaScriptAnalysisService:
    """Runs deterministic lexical & pattern static checks on JavaScript (.js, .jsx) files."""

    def analyze(self, source_code: str) -> tuple[list[DetectedFinding], bool]:
        masked_code, _, syntax_err = scan_js_tokens(source_code, "JavaScript", "JS001")
        if syntax_err is not None:
            return [syntax_err], True
        findings = run_js_family_checks(masked_code, "JavaScript", "JS")
        findings.extend(analyze_react_frameworks(masked_code))
        return findings, False
