"""Framework-aware static analysis for React, FastAPI, and SQLAlchemy (read-only, no code execution)."""

import ast
import re
from typing import Optional

from app.services.analysis_types import DetectedFinding

# ---------------------------------------------------------------------------
# React static analysis (JS/TS/JSX/TSX)
# ---------------------------------------------------------------------------

_REACT_IMPORT_RE = re.compile(
    r"(?:from\s+['\"]react['\"]|\bReact\.(?:use[A-Z]\w*)|^[ \t]*import\s+[^;\n]*\buse(?:State|Effect|Ref|Memo|Callback|Context|Reducer)\b)",
    re.MULTILINE,
)
_REACT_STD_HOOK_RE = re.compile(
    r"\b(use(?:State|Effect|Ref|Memo|Callback|Context|Reducer|LayoutEffect))\s*\("
)
_REACT_ANY_HOOK_RE = re.compile(r"(?<![.\w$])(use[A-Z][A-Za-z0-9_]*)\s*\(")
_REACT_STATE_TUPLE_RE = re.compile(
    r"\bconst\s*\[\s*([A-Za-z_$][\w$]*)\s*(?:,\s*[A-Za-z_$][\w$]*)?\s*\]\s*=\s*(?:React\.)?useState\b"
)
_REACT_ASYNC_EFFECT_RE = re.compile(
    r"\b(?:React\.)?useEffect\s*\(\s*async\s*(?:\([^)]*\)\s*=>|function\b)"
)
_CONTROL_BLOCK_RE = re.compile(r"\b(?:if|else\s+if|else|for|while|switch)\b")


def _extract_balanced_call(text: str, open_paren_idx: int) -> Optional[str]:
    depth = 0
    for idx in range(open_paren_idx, len(text)):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren_idx : idx + 1]
    return None


def analyze_react_frameworks(masked_code: str) -> list[DetectedFinding]:
    """Run React-specific static checks on lexically masked JS/TS/JSX/TSX code."""
    if not _REACT_IMPORT_RE.search(masked_code):
        return []

    findings: list[DetectedFinding] = []
    lines = masked_code.splitlines()

    # Track brace depth, control-flow block depths, and enclosing function names
    brace_depth = 0
    control_depths: list[int] = []
    fn_stack: list[tuple[str, int]] = []
    state_vars: set[str] = set()
    reported_lines: set[tuple[str, int]] = set()

    def _emit(
        rule_id: str,
        title: str,
        description: str,
        severity: str,
        category: str,
        lineno: int,
        confidence: float,
        resolution: str,
    ) -> None:
        key = (rule_id, lineno)
        if key in reported_lines:
            return
        reported_lines.add(key)
        findings.append(
            DetectedFinding(
                rule_id=rule_id,
                title=title,
                description=description,
                severity=severity,
                category=category,
                line_start=lineno,
                line_end=lineno,
                column_number=1,
                confidence=confidence,
                detection_source="Static Analysis",
                suggested_resolution=resolution,
            )
        )

    for idx, line_text in enumerate(lines, start=1):
        stripped = line_text.strip()
        if not stripped:
            continue

        # Track useState tuple bindings: `const [items, setItems] = useState(...)`
        for m_st in _REACT_STATE_TUPLE_RE.finditer(line_text):
            state_vars.add(m_st.group(1))

        # REACT004: async callback passed directly to useEffect
        if _REACT_ASYNC_EFFECT_RE.search(line_text):
            _emit(
                "REACT004",
                "Async function passed directly to useEffect",
                "useEffect expects a synchronous function returning either nothing or a cleanup callback, not a Promise.",
                "high",
                "react-async",
                idx,
                0.95,
                "Define an inner async function inside useEffect and invoke it synchronously.",
            )

        # REACT003: direct mutation of React state variable
        for sv in state_vars:
            if re.search(
                rf"\b{re.escape(sv)}\.(?:push|pop|shift|unshift|splice|sort|reverse)\s*\(",
                line_text,
            ) or re.search(rf"\b{re.escape(sv)}\.[A-Za-z_$][\w$]*\s*=(?![=>])", line_text):
                _emit(
                    "REACT003",
                    f"Direct mutation of React state '{sv}'",
                    f"Mutating '{sv}' directly does not trigger a re-render and breaks React state immutability.",
                    "high",
                    "react-state",
                    idx,
                    0.9,
                    f"Create a new copy and update '{sv}' via its state setter function.",
                )

        # Detect function header entering a `{` block on this line
        pending_fn_name: Optional[str] = None
        m_fn = re.search(
            r"\b(?:function\s+([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>)",
            line_text,
        )
        if m_fn and "{" in line_text:
            pending_fn_name = m_fn.group(1) or m_fn.group(2)
        elif re.search(r"=>\s*\{", line_text) and "{" in line_text:
            pending_fn_name = "<arrow>"

        is_ctrl_line = bool(_CONTROL_BLOCK_RE.search(line_text)) and "{" in line_text

        # Check hook calls on this line before updating closing braces
        for m_hook in _REACT_ANY_HOOK_RE.finditer(line_text):
            hook_name = m_hook.group(1)
            # Ignore `import { useState }` lines
            if stripped.startswith("import ") or stripped.startswith("export "):
                if not re.search(r"=\s*", line_text) and "function " not in line_text:
                    continue
            if control_depths or is_ctrl_line:
                _emit(
                    "REACT001",
                    f"React Hook '{hook_name}' called conditionally or inside a loop",
                    f"Calling '{hook_name}' inside a conditional or loop violates the Rules of Hooks.",
                    "high",
                    "react-hooks",
                    idx,
                    0.92,
                    f"Move '{hook_name}' to the top level of your React component or custom hook.",
                )
            elif _REACT_STD_HOOK_RE.match(line_text[m_hook.start() :]):
                enclosing = fn_stack[-1][0] if fn_stack else None
                if enclosing is None:
                    _emit(
                        "REACT002",
                        f"React Hook '{hook_name}' called at module top level",
                        f"'{hook_name}' must be called inside a React function component or custom hook.",
                        "high",
                        "react-hooks",
                        idx,
                        0.92,
                        f"Call '{hook_name}' inside a PascalCase React component or a 'use*' custom hook.",
                    )
                elif not (enclosing[0].isupper() or enclosing.startswith("use")):
                    _emit(
                        "REACT002",
                        f"React Hook '{hook_name}' called outside component or custom hook",
                        f"'{hook_name}' is called inside '{enclosing}()', which is neither a PascalCase component nor a 'use*' custom hook.",
                        "high",
                        "react-hooks",
                        idx,
                        0.88,
                        f"Rename '{enclosing}' to a 'use*' custom hook or move '{hook_name}' into a React component.",
                    )

        opens = line_text.count("{")
        closes = line_text.count("}")
        if opens > 0:
            if pending_fn_name is not None:
                fn_stack.append((pending_fn_name, brace_depth + 1))
            if is_ctrl_line:
                control_depths.append(brace_depth + 1)
        brace_depth = max(0, brace_depth + opens - closes)
        while control_depths and brace_depth < control_depths[-1]:
            control_depths.pop()
        while fn_stack and brace_depth < fn_stack[-1][1]:
            fn_stack.pop()

    # REACT005: useEffect registering addEventListener / setInterval without cleanup return
    for m_eff in re.finditer(r"\b(?:React\.)?useEffect\s*\(", masked_code):
        call_body = _extract_balanced_call(masked_code, m_eff.end() - 1)
        if not call_body:
            continue
        if re.search(r"\b(?:addEventListener|setInterval)\s*\(", call_body) and not re.search(
            r"\breturn\s+(?:\([^)]*\)\s*=>|function\b|[A-Za-z_$][\w$]*\s*;)", call_body
        ):
            lineno = masked_code[: m_eff.start()].count("\n") + 1
            _emit(
                "REACT005",
                "useEffect subscription or timer missing cleanup function",
                "Effect registers an event listener or interval without returning a cleanup function.",
                "medium",
                "react-lifecycle",
                lineno,
                0.85,
                "Return a cleanup callback from useEffect (e.g. `return () => clearInterval(id)`).",
            )

    return findings


# ---------------------------------------------------------------------------
# FastAPI & SQLAlchemy static analysis (Python AST)
# ---------------------------------------------------------------------------

_FASTAPI_HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch", "options", "head"})
_BODY_LESS_METHODS = frozenset({"get", "head", "delete"})
_BLOCKING_REQUESTS_CALLS = frozenset({"get", "post", "put", "delete", "patch", "head", "request"})
_SQLA_ASYNC_METHODS = frozenset(
    {"execute", "scalars", "scalar", "commit", "flush", "rollback", "refresh", "close"}
)
_SQLA_SESSION_USE_METHODS = frozenset(
    {"query", "execute", "scalars", "scalar", "commit", "flush", "add", "delete", "refresh"}
)


def _attr_chain(node: ast.AST) -> list[str]:
    parts: list[str] = []
    cur: Optional[ast.AST] = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    parts.reverse()
    return parts


def _collect_python_framework_imports(tree: ast.Module) -> dict[str, object]:
    """Collect FastAPI and SQLAlchemy import aliases from a parsed Python AST."""
    fastapi_aliases: set[str] = set()
    depends_names: set[str] = set()
    body_names: set[str] = set()
    http_exc_names: set[str] = set()
    fastapi_mod_aliases: set[str] = set()

    sqla_present = False
    sqla_async_session_names: set[str] = set()
    sqla_async_maker_names: set[str] = set()
    sqla_sync_session_names: set[str] = set()
    sqla_text_names: set[str] = set()
    sqla_mod_aliases: set[str] = set()

    time_aliases: set[str] = set()
    requests_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if alias.name == "fastapi" or alias.name.startswith("fastapi."):
                    fastapi_mod_aliases.add(bound)
                elif alias.name == "sqlalchemy" or alias.name.startswith("sqlalchemy."):
                    sqla_present = True
                    sqla_mod_aliases.add(bound)
                elif alias.name == "time":
                    time_aliases.add(bound)
                elif alias.name == "requests":
                    requests_aliases.add(bound)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module
            if mod == "fastapi" or mod.startswith("fastapi."):
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name in ("FastAPI", "APIRouter"):
                        fastapi_aliases.add(bound)
                    elif alias.name == "Depends":
                        depends_names.add(bound)
                    elif alias.name == "Body":
                        body_names.add(bound)
                    elif alias.name == "HTTPException":
                        http_exc_names.add(bound)
            elif mod == "sqlalchemy" or mod.startswith("sqlalchemy."):
                sqla_present = True
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name == "AsyncSession":
                        sqla_async_session_names.add(bound)
                    elif alias.name == "async_sessionmaker":
                        sqla_async_maker_names.add(bound)
                    elif alias.name in ("Session", "sessionmaker"):
                        sqla_sync_session_names.add(bound)
                    elif alias.name == "text":
                        sqla_text_names.add(bound)

    return {
        "fastapi_present": bool(
            fastapi_aliases or depends_names or body_names or http_exc_names or fastapi_mod_aliases
        ),
        "fastapi_mod_aliases": fastapi_mod_aliases,
        "depends_names": depends_names,
        "body_names": body_names,
        "http_exc_names": http_exc_names,
        "sqla_present": sqla_present,
        "sqla_async_session_names": sqla_async_session_names,
        "sqla_async_maker_names": sqla_async_maker_names,
        "sqla_sync_session_names": sqla_sync_session_names,
        "sqla_text_names": sqla_text_names,
        "sqla_mod_aliases": sqla_mod_aliases,
        "time_aliases": time_aliases,
        "requests_aliases": requests_aliases,
    }


def _extract_route_info(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> Optional[tuple[str, str, str]]:
    """Return (router_name, http_method, route_path) if fn has a FastAPI route decorator."""
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
            method = dec.func.attr.lower()
            if method in _FASTAPI_HTTP_METHODS and isinstance(dec.func.value, ast.Name):
                route_path = ""
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    route_path = dec.args[0].value
                else:
                    for kw in dec.keywords:
                        if kw.arg == "path" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            route_path = kw.value.value
                return dec.func.value.id, method, route_path
    return None


def _is_call_to(call: ast.Call, names: set[str], mod_aliases: set[str], attr_name: str) -> bool:
    if isinstance(call.func, ast.Name) and call.func.id in names:
        return True
    if (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id in mod_aliases
        and call.func.attr == attr_name
    ):
        return True
    return False


def _analyze_fastapi(
    tree: ast.Module, imp_info: dict[str, object], findings: list[DetectedFinding]
) -> None:
    if not imp_info["fastapi_present"]:
        return

    depends_names: set[str] = imp_info["depends_names"]  # type: ignore[assignment]
    body_names: set[str] = imp_info["body_names"]  # type: ignore[assignment]
    http_exc_names: set[str] = imp_info["http_exc_names"]  # type: ignore[assignment]
    mod_aliases: set[str] = imp_info["fastapi_mod_aliases"]  # type: ignore[assignment]
    time_aliases: set[str] = imp_info["time_aliases"]  # type: ignore[assignment]
    requests_aliases: set[str] = imp_info["requests_aliases"]  # type: ignore[assignment]

    seen_routes: dict[tuple[str, str, str], int] = {}

    for node in ast.walk(tree):
        # FASTAPI003: HTTPException(...) returned or bare-expressed without `raise`
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
            if _is_call_to(node.value, http_exc_names, mod_aliases, "HTTPException"):
                findings.append(
                    DetectedFinding(
                        rule_id="FASTAPI003",
                        title="HTTPException returned instead of raised",
                        description="Returning HTTPException serializes the exception object instead of triggering a FastAPI error response.",
                        severity="high",
                        category="fastapi-bug",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Use `raise HTTPException(...)` instead of `return HTTPException(...)`.",
                    )
                )
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            if _is_call_to(node.value, http_exc_names, mod_aliases, "HTTPException"):
                findings.append(
                    DetectedFinding(
                        rule_id="FASTAPI003",
                        title="HTTPException instantiated without raise",
                        description="Creating HTTPException as a standalone expression has no effect.",
                        severity="high",
                        category="fastapi-bug",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Use `raise HTTPException(...)`.",
                    )
                )

        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        # FASTAPI004: Depends(...) called inside function body rather than signature
        for stmt in node.body:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call) and _is_call_to(sub, depends_names, mod_aliases, "Depends"):
                    findings.append(
                        DetectedFinding(
                            rule_id="FASTAPI004",
                            title="Depends() called inside function body",
                            description="FastAPI Depends() is a parameter marker and does not resolve dependencies when called inside a function body.",
                            severity="high",
                            category="fastapi-bug",
                            line_start=sub.lineno,
                            line_end=getattr(sub, "end_lineno", sub.lineno),
                            column_number=sub.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution="Move `Depends(...)` into the function parameter signature.",
                        )
                    )

        route_info = _extract_route_info(node)
        if route_info is None:
            continue
        router_name, method, route_path = route_info

        # FASTAPI005: duplicate route path + method on same app/router
        if route_path:
            rkey = (router_name, method, route_path)
            if rkey in seen_routes:
                findings.append(
                    DetectedFinding(
                        rule_id="FASTAPI005",
                        title=f"Duplicate FastAPI route '{method.upper()} {route_path}'",
                        description=f"Route '{method.upper()} {route_path}' on '{router_name}' duplicates line {seen_routes[rkey]} and shadows the handler.",
                        severity="medium",
                        category="fastapi-config",
                        line_start=node.lineno,
                        line_end=node.lineno,
                        column_number=node.col_offset + 1,
                        confidence=0.9,
                        detection_source="Static Analysis",
                        suggested_resolution="Use a distinct path or HTTP method for each endpoint.",
                    )
                )
            else:
                seen_routes[rkey] = node.lineno

        # FASTAPI002: Body(...) on GET/HEAD/DELETE endpoint
        if method in _BODY_LESS_METHODS:
            sig_nodes: list[ast.AST] = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None
            ]
            for arg in node.args.args + node.args.kwonlyargs:
                if arg.annotation is not None:
                    sig_nodes.append(arg.annotation)
            for snode in sig_nodes:
                for sub in ast.walk(snode):
                    if isinstance(sub, ast.Call) and _is_call_to(sub, body_names, mod_aliases, "Body"):
                        findings.append(
                            DetectedFinding(
                                rule_id="FASTAPI002",
                                title=f"Request Body() used on {method.upper()} route",
                                description=f"HTTP {method.upper()} endpoints should not require a request Body() parameter.",
                                severity="medium",
                                category="fastapi-bug",
                                line_start=sub.lineno,
                                line_end=getattr(sub, "end_lineno", sub.lineno),
                                column_number=sub.col_offset + 1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution="Use Query()/Path() parameters or change the HTTP method to POST/PUT/PATCH.",
                            )
                        )

        # FASTAPI001: blocking time.sleep / requests.* in async def route handler
        if isinstance(node, ast.AsyncFunctionDef):
            for stmt in node.body:
                for sub in ast.walk(stmt):
                    if not isinstance(sub, ast.Call):
                        continue
                    chain = _attr_chain(sub.func)
                    if len(chain) == 2 and (
                        (chain[0] in time_aliases and chain[1] == "sleep")
                        or (chain[0] in requests_aliases and chain[1] in _BLOCKING_REQUESTS_CALLS)
                    ):
                        findings.append(
                            DetectedFinding(
                                rule_id="FASTAPI001",
                                title=f"Blocking call '{chain[0]}.{chain[1]}()' inside async route",
                                description=f"Calling synchronous '{chain[0]}.{chain[1]}()' inside async endpoint '{node.name}' blocks the event loop.",
                                severity="medium",
                                category="fastapi-async",
                                line_start=sub.lineno,
                                line_end=getattr(sub, "end_lineno", sub.lineno),
                                column_number=sub.col_offset + 1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution="Use `await asyncio.sleep(...)` / `httpx.AsyncClient`, or declare the endpoint with `def`.",
                            )
                        )


def _analyze_sqlalchemy(
    tree: ast.Module,
    imp_info: dict[str, object],
    findings: list[DetectedFinding],
    external_async_session_deps: Optional[set[str]] = None,
) -> None:
    async_dep_fns = external_async_session_deps or set()
    if not imp_info["sqla_present"] and not async_dep_fns:
        return

    async_sess_names: set[str] = imp_info["sqla_async_session_names"]  # type: ignore[assignment]
    async_maker_names: set[str] = imp_info["sqla_async_maker_names"]  # type: ignore[assignment]
    sync_sess_names: set[str] = imp_info["sqla_sync_session_names"]  # type: ignore[assignment]
    text_names: set[str] = imp_info["sqla_text_names"]  # type: ignore[assignment]
    sqla_mods: set[str] = imp_info["sqla_mod_aliases"]  # type: ignore[assignment]
    depends_names: set[str] = imp_info["depends_names"]  # type: ignore[assignment]
    fastapi_mods: set[str] = imp_info["fastapi_mod_aliases"]  # type: ignore[assignment]

    # Collect module-level async_sessionmaker aliases (`AsyncSessionLocal = async_sessionmaker(...)`)
    async_maker_vars: set[str] = set()
    sync_maker_vars: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
            if _is_call_to(stmt.value, async_maker_names, sqla_mods, "async_sessionmaker"):
                for t in stmt.targets:
                    if isinstance(t, ast.Name):
                        async_maker_vars.add(t.id)
            elif _is_call_to(stmt.value, sync_sess_names, sqla_mods, "sessionmaker"):
                if isinstance(stmt.value.func, ast.Name) and stmt.value.func.id in sync_sess_names:
                    for t in stmt.targets:
                        if isinstance(t, ast.Name):
                            sync_maker_vars.add(t.id)
        elif isinstance(stmt, ast.AsyncFunctionDef):
            # Local async generator dependency returning/yielding AsyncSession
            if stmt.returns and any(n in ast.dump(stmt.returns) for n in async_sess_names | {"AsyncSession"}):
                async_dep_fns = set(async_dep_fns) | {stmt.name}

    # SQLA002: unsafe string interpolation inside sqlalchemy.text(...)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_call_to(node, text_names, sqla_mods, "text") and node.args:
            arg0 = node.args[0]
            is_unsafe = isinstance(arg0, ast.JoinedStr) or (
                isinstance(arg0, ast.BinOp) and isinstance(arg0.op, (ast.Add, ast.Mod))
            ) or (
                isinstance(arg0, ast.Call)
                and isinstance(arg0.func, ast.Attribute)
                and arg0.func.attr == "format"
            )
            if is_unsafe:
                findings.append(
                    DetectedFinding(
                        rule_id="SQLA002",
                        title="Unsafe SQL interpolation in sqlalchemy.text()",
                        description="Interpolating variables directly into text() risks SQL injection.",
                        severity="high",
                        category="sqlalchemy-security",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Use parameterized bind variables like `text('... WHERE id = :id')`.",
                    )
                )

    # Function-scoped SQLAlchemy session checks (SQLA001, SQLA003, SQLA004, SQLA005)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        async_vars: set[str] = set()
        # Check parameter annotations & Depends(async_db_fn)
        all_args = list(fn.args.posonlyargs) + list(fn.args.args) + list(fn.args.kwonlyargs)
        defaults_pad = [None] * (len(fn.args.posonlyargs) + len(fn.args.args) - len(fn.args.defaults)) + list(
            fn.args.defaults
        )
        param_defaults = defaults_pad + list(fn.args.kw_defaults)
        for arg, dflt in zip(all_args, param_defaults):
            if arg.annotation is not None and any(
                n in ast.dump(arg.annotation) for n in async_sess_names | {"AsyncSession"}
            ):
                async_vars.add(arg.arg)
            if isinstance(dflt, ast.Call) and _is_call_to(dflt, depends_names, fastapi_mods, "Depends"):
                if dflt.args and isinstance(dflt.args[0], ast.Name) and dflt.args[0].id in async_dep_fns:
                    async_vars.add(arg.arg)

        # Track async with / local assignments to AsyncSession
        manual_sync_sessions: dict[str, int] = {}
        closed_sync_sessions: set[str] = set()
        added_objs: dict[str, set[str]] = {}  # sess_var -> set of added var names not yet flushed/committed
        has_yield_or_return_var: set[str] = set()
        sync_close_called: set[str] = set()

        for sub in ast.walk(fn):
            if isinstance(sub, ast.AsyncWith):
                for item in sub.items:
                    if isinstance(item.optional_vars, ast.Name) and isinstance(item.context_expr, ast.Call):
                        c = item.context_expr
                        if (
                            _is_call_to(c, async_sess_names | async_maker_vars, sqla_mods, "AsyncSession")
                        ):
                            async_vars.add(item.optional_vars.id)
            elif isinstance(sub, ast.Yield) and isinstance(sub.value, ast.Name):
                has_yield_or_return_var.add(sub.value.id)
            elif isinstance(sub, ast.Return) and isinstance(sub.value, ast.Name):
                has_yield_or_return_var.add(sub.value.id)

        # Walk top-level statements linearly for SQLA001, SQLA003, SQLA004, SQLA005
        def _scan_body(stmts: list[ast.stmt]) -> None:
            for stmt in stmts:
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    vname = stmt.targets[0].id
                    if isinstance(stmt.value, ast.Call):
                        c = stmt.value
                        if _is_call_to(c, async_sess_names | async_maker_vars, sqla_mods, "AsyncSession"):
                            async_vars.add(vname)
                        elif _is_call_to(c, sync_sess_names | sync_maker_vars, sqla_mods, "Session"):
                            manual_sync_sessions.setdefault(vname, stmt.lineno)

                # SQLA001: unawaited AsyncSession method call
                unawaited_call: Optional[ast.Call] = None
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    unawaited_call = stmt.value
                elif isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                    unawaited_call = stmt.value
                if (
                    unawaited_call is not None
                    and isinstance(unawaited_call.func, ast.Attribute)
                    and isinstance(unawaited_call.func.value, ast.Name)
                    and unawaited_call.func.value.id in async_vars
                    and unawaited_call.func.attr in _SQLA_ASYNC_METHODS
                ):
                    findings.append(
                        DetectedFinding(
                            rule_id="SQLA001",
                            title=f"AsyncSession.{unawaited_call.func.attr}() called without await",
                            description=f"'{unawaited_call.func.value.id}.{unawaited_call.func.attr}()' is an asynchronous SQLAlchemy coroutine and must be awaited.",
                            severity="high",
                            category="sqlalchemy-async",
                            line_start=unawaited_call.lineno,
                            line_end=getattr(unawaited_call, "end_lineno", unawaited_call.lineno),
                            column_number=unawaited_call.col_offset + 1,
                            confidence=0.92,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Add `await {unawaited_call.func.value.id}.{unawaited_call.func.attr}(...)`.",
                        )
                    )

                # Check session lifecycle calls on any call in stmt (including awaited calls)
                for sub in ast.walk(stmt):
                    if not isinstance(sub, ast.Call) or not isinstance(sub.func, ast.Attribute):
                        continue
                    if not isinstance(sub.func.value, ast.Name):
                        continue
                    sname = sub.func.value.id
                    mname = sub.func.attr

                    if mname == "close":
                        sync_close_called.add(sname)
                        closed_sync_sessions.add(sname)
                    elif sname in closed_sync_sessions and mname in _SQLA_SESSION_USE_METHODS:
                        # SQLA004: session used after close()
                        findings.append(
                            DetectedFinding(
                                rule_id="SQLA004",
                                title=f"SQLAlchemy session '{sname}' used after close()",
                                description=f"Calling '{sname}.{mname}()' after '{sname}.close()' operates on a closed session.",
                                severity="high",
                                category="sqlalchemy-lifecycle",
                                line_start=sub.lineno,
                                line_end=getattr(sub, "end_lineno", sub.lineno),
                                column_number=sub.col_offset + 1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Perform database operations before calling '{sname}.close()' or use a context manager.",
                            )
                        )

                    if mname == "add" and sub.args and isinstance(sub.args[0], ast.Name):
                        added_objs.setdefault(sname, set()).add(sub.args[0].id)
                    elif mname in ("flush", "commit", "rollback"):
                        added_objs.pop(sname, None)
                    elif mname == "refresh" and sub.args and isinstance(sub.args[0], ast.Name):
                        obj_name = sub.args[0].id
                        if obj_name in added_objs.get(sname, ()):
                            # SQLA005: refresh(obj) immediately after add(obj) without flush/commit
                            findings.append(
                                DetectedFinding(
                                    rule_id="SQLA005",
                                    title=f"session.refresh({obj_name}) called before flush() or commit()",
                                    description=f"'{obj_name}' was added to '{sname}' without an intervening flush() or commit(), so refresh() fails.",
                                    severity="high",
                                    category="sqlalchemy-lifecycle",
                                    line_start=sub.lineno,
                                    line_end=getattr(sub, "end_lineno", sub.lineno),
                                    column_number=sub.col_offset + 1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Call `{sname}.flush()` or `{sname}.commit()` before `{sname}.refresh({obj_name})`.",
                                )
                            )

                if isinstance(stmt, ast.Try):
                    _scan_body(stmt.body)
                    for h in stmt.handlers:
                        _scan_body(h.body)
                    _scan_body(stmt.orelse)
                    _scan_body(stmt.finalbody)
                elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While)):
                    _scan_body(stmt.body)
                    _scan_body(stmt.orelse)

        _scan_body(fn.body)

        # SQLA003: manual Session() created outside `with` without close()/yield/return
        for sname, slineno in manual_sync_sessions.items():
            if (
                sname not in sync_close_called
                and sname not in has_yield_or_return_var
            ):
                findings.append(
                    DetectedFinding(
                        rule_id="SQLA003",
                        title=f"SQLAlchemy session '{sname}' created without context manager or close()",
                        description=f"Manually created session '{sname}' may leak database connections if not closed or managed with `with`.",
                        severity="medium",
                        category="sqlalchemy-lifecycle",
                        line_start=slineno,
                        line_end=slineno,
                        column_number=1,
                        confidence=0.85,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Use `with Session(...) as {sname}:` or ensure `{sname}.close()` in a `finally` block.",
                    )
                )


def analyze_python_frameworks(
    tree: ast.Module,
    external_async_session_deps: Optional[set[str]] = None,
) -> list[DetectedFinding]:
    """Run FastAPI and SQLAlchemy static checks on a parsed Python AST."""
    imp_info = _collect_python_framework_imports(tree)
    findings: list[DetectedFinding] = []
    _analyze_fastapi(tree, imp_info, findings)
    _analyze_sqlalchemy(tree, imp_info, findings, external_async_session_deps=external_async_session_deps)
    return findings
