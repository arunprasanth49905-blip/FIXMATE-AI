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

    django_present = False
    django_mod_aliases: set[str] = set()
    django_model_bases: set[str] = set()
    django_field_names: set[str] = set()
    django_view_imports = False
    django_path_names: set[str] = set()

    flask_present = False
    flask_mod_aliases: set[str] = set()
    flask_app_names: set[str] = set()
    flask_context_names: set[str] = set()

    pydantic_present = False
    pydantic_mod_aliases: set[str] = set()
    pydantic_model_bases: set[str] = set()
    pydantic_field_names: set[str] = set()
    pydantic_validator_names: set[str] = set()
    pydantic_v2_indicators = False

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
                elif alias.name == "django" or alias.name.startswith("django."):
                    django_present = True
                    django_mod_aliases.add(bound)
                    if alias.name.startswith(("django.http", "django.shortcuts", "django.views")):
                        django_view_imports = True
                elif alias.name == "flask" or alias.name.startswith("flask."):
                    flask_present = True
                    flask_mod_aliases.add(bound)
                elif alias.name == "pydantic" or alias.name.startswith("pydantic."):
                    pydantic_present = True
                    pydantic_mod_aliases.add(bound)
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
            elif mod == "django" or mod.startswith("django."):
                django_present = True
                if mod.startswith(("django.http", "django.shortcuts", "django.views", "django.contrib.auth.decorators")):
                    django_view_imports = True
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name == "models":
                        django_mod_aliases.add(bound)
                    elif alias.name == "Model":
                        django_model_bases.add(bound)
                    elif alias.name in ("CharField", "ForeignKey", "OneToOneField", "JSONField"):
                        django_field_names.add(bound)
                    elif alias.name in ("path", "re_path"):
                        django_path_names.add(bound)
            elif mod == "flask" or mod.startswith("flask."):
                flask_present = True
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name in ("Flask", "Blueprint"):
                        flask_app_names.add(bound)
                    elif alias.name in ("request", "g", "session"):
                        flask_context_names.add(bound)
            elif mod == "pydantic" or mod.startswith("pydantic."):
                pydantic_present = True
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if alias.name in ("BaseModel", "BaseSettings"):
                        pydantic_model_bases.add(bound)
                    elif alias.name == "Field":
                        pydantic_field_names.add(bound)
                    elif alias.name in ("field_validator", "validator"):
                        pydantic_validator_names.add(bound)
                    if alias.name in ("ConfigDict", "field_validator", "model_validator", "computed_field"):
                        pydantic_v2_indicators = True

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
        "django_present": django_present,
        "django_mod_aliases": django_mod_aliases,
        "django_model_bases": django_model_bases,
        "django_field_names": django_field_names,
        "django_view_imports": django_view_imports,
        "django_path_names": django_path_names,
        "flask_present": flask_present,
        "flask_mod_aliases": flask_mod_aliases,
        "flask_app_names": flask_app_names,
        "flask_context_names": flask_context_names,
        "pydantic_present": pydantic_present,
        "pydantic_mod_aliases": pydantic_mod_aliases,
        "pydantic_model_bases": pydantic_model_bases,
        "pydantic_field_names": pydantic_field_names,
        "pydantic_validator_names": pydantic_validator_names,
        "pydantic_v2_indicators": pydantic_v2_indicators,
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


def _is_unsafe_sql_expr(expr: ast.AST) -> bool:
    return isinstance(expr, ast.JoinedStr) or (
        isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Mod))
    ) or (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "format"
    )


def _stmts_always_return_or_raise(stmts: list[ast.stmt]) -> bool:
    for stmt in stmts:
        if isinstance(stmt, (ast.Return, ast.Raise)):
            return True
        if isinstance(stmt, ast.If) and stmt.orelse:
            if _stmts_always_return_or_raise(stmt.body) and _stmts_always_return_or_raise(stmt.orelse):
                return True
        elif isinstance(stmt, ast.Try):
            if _stmts_always_return_or_raise(stmt.finalbody):
                return True
            if _stmts_always_return_or_raise(stmt.body) and stmt.handlers and all(
                _stmts_always_return_or_raise(h.body) for h in stmt.handlers
            ):
                return True
    return False


def _has_yield(fn: ast.AST) -> bool:
    return any(isinstance(sub, (ast.Yield, ast.YieldFrom)) for sub in ast.walk(fn))


def _is_mutable_literal_expr(expr: Optional[ast.AST]) -> bool:
    if isinstance(expr, (ast.List, ast.Dict, ast.Set)):
        return True
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id in ("list", "dict", "set"):
        return not expr.args and not expr.keywords
    return False


def _analyze_django(
    tree: ast.Module, imp_info: dict[str, object], findings: list[DetectedFinding]
) -> None:
    if not imp_info["django_present"]:
        return

    django_mods: set[str] = imp_info["django_mod_aliases"]  # type: ignore[assignment]
    model_bases: set[str] = imp_info["django_model_bases"]  # type: ignore[assignment]
    path_names: set[str] = imp_info["django_path_names"]  # type: ignore[assignment]
    view_imports: bool = bool(imp_info["django_view_imports"])

    # DJANGO001: raw SQL interpolation in objects.raw(...) or cursor.execute(...)
    cursor_vars: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            if isinstance(node.value.func, ast.Attribute) and node.value.func.attr == "cursor":
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        cursor_vars.add(t.id)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if (
                    isinstance(item.optional_vars, ast.Name)
                    and isinstance(item.context_expr, ast.Call)
                    and isinstance(item.context_expr.func, ast.Attribute)
                    and item.context_expr.func.attr == "cursor"
                ):
                    cursor_vars.add(item.optional_vars.id)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            chain = _attr_chain(node.func)
            if (
                (len(chain) >= 2 and chain[-2] == "objects" and chain[-1] == "raw")
                or (
                    len(chain) >= 2
                    and ("cursor" in chain[-2].lower() or chain[-2] in cursor_vars)
                    and chain[-1] == "execute"
                )
            ) and _is_unsafe_sql_expr(node.args[0]):
                findings.append(
                    DetectedFinding(
                        rule_id="DJANGO001",
                        title="Unsafe SQL string interpolation in Django query",
                        description="Interpolating variables into raw() or cursor.execute() risks SQL injection.",
                        severity="high",
                        category="django-security",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Pass parameters via the second argument list (e.g. `raw('... %s', [val])`).",
                    )
                )

    # DJANGO002 & DJANGO003: Model field declarations inside subclasses of models.Model / Model
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef):
            is_model = any(
                (isinstance(b, ast.Name) and b.id in model_bases)
                or (isinstance(b, ast.Attribute) and b.attr == "Model")
                for b in stmt.bases
            )
            if not is_model:
                continue
            for item in stmt.body:
                call_node: Optional[ast.Call] = None
                if isinstance(item, ast.Assign) and isinstance(item.value, ast.Call):
                    call_node = item.value
                elif isinstance(item, ast.AnnAssign) and isinstance(item.value, ast.Call):
                    call_node = item.value
                if call_node is None:
                    continue
                fname = (
                    call_node.func.attr
                    if isinstance(call_node.func, ast.Attribute)
                    else (call_node.func.id if isinstance(call_node.func, ast.Name) else "")
                )
                kw_names = {kw.arg for kw in call_node.keywords if kw.arg}
                if fname == "CharField" and "max_length" not in kw_names:
                    findings.append(
                        DetectedFinding(
                            rule_id="DJANGO002",
                            title="Django CharField missing required max_length",
                            description="CharField requires a max_length argument in Django models.",
                            severity="high",
                            category="django-model",
                            line_start=call_node.lineno,
                            line_end=getattr(call_node, "end_lineno", call_node.lineno),
                            column_number=call_node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution="Specify `max_length=<int>` on CharField.",
                        )
                    )
                elif fname in ("ForeignKey", "OneToOneField") and "on_delete" not in kw_names:
                    findings.append(
                        DetectedFinding(
                            rule_id="DJANGO002",
                            title=f"Django {fname} missing required on_delete",
                            description=f"{fname} requires an explicit on_delete handler (e.g. models.CASCADE).",
                            severity="high",
                            category="django-model",
                            line_start=call_node.lineno,
                            line_end=getattr(call_node, "end_lineno", call_node.lineno),
                            column_number=call_node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Specify `on_delete=models.CASCADE` (or appropriate policy) on {fname}.",
                        )
                    )
                for kw in call_node.keywords:
                    if kw.arg == "default" and _is_mutable_literal_expr(kw.value):
                        findings.append(
                            DetectedFinding(
                                rule_id="DJANGO003",
                                title="Mutable literal default in Django model field",
                                description="Using a mutable default ([] or {}) shares state across model instances.",
                                severity="medium",
                                category="django-model",
                                line_start=call_node.lineno,
                                line_end=getattr(call_node, "end_lineno", call_node.lineno),
                                column_number=call_node.col_offset + 1,
                                confidence=0.95,
                                detection_source="Static Analysis",
                                suggested_resolution="Pass a callable such as `default=list` or `default=dict`.",
                            )
                        )

        # DJANGO004: View function missing return on fallthrough path
        if (
            view_imports
            and isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
            and stmt.args.args
            and stmt.args.args[0].arg == "request"
            and not _has_yield(stmt)
            and not _stmts_always_return_or_raise(stmt.body)
        ):
            findings.append(
                DetectedFinding(
                    rule_id="DJANGO004",
                    title=f"Django view '{stmt.name}' may return None",
                    description=f"View '{stmt.name}' does not return an HttpResponse on all control-flow paths.",
                    severity="high",
                    category="django-view",
                    line_start=stmt.lineno,
                    line_end=stmt.lineno,
                    column_number=stmt.col_offset + 1,
                    confidence=0.88,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Ensure '{stmt.name}' returns an HttpResponse (or raises) on every path.",
                )
            )

    # DJANGO005: duplicate route strings in urlpatterns
    seen_url_paths: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_call_to(node, path_names, django_mods, "path"):
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                route_str = node.args[0].value
                if route_str in seen_url_paths:
                    findings.append(
                        DetectedFinding(
                            rule_id="DJANGO005",
                            title=f"Duplicate Django URL pattern '{route_str}'",
                            description=f"URL pattern '{route_str}' duplicates line {seen_url_paths[route_str]} and shadows the later view.",
                            severity="medium",
                            category="django-urls",
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                            column_number=node.col_offset + 1,
                            confidence=0.9,
                            detection_source="Static Analysis",
                            suggested_resolution="Use distinct URL route patterns or consolidate the route.",
                        )
                    )
                else:
                    seen_url_paths[route_str] = node.lineno


def _analyze_flask(
    tree: ast.Module, imp_info: dict[str, object], findings: list[DetectedFinding]
) -> None:
    if not imp_info["flask_present"]:
        return

    ctx_names: set[str] = imp_info["flask_context_names"]  # type: ignore[assignment]
    seen_routes: dict[tuple[str, str, str], int] = {}

    # FLASK004: request/g/session accessed at module top level outside `with` context
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.With, ast.AsyncWith, ast.Import, ast.ImportFrom)):
            continue
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id in ctx_names:
                findings.append(
                    DetectedFinding(
                        rule_id="FLASK004",
                        title=f"Flask '{sub.value.id}' accessed outside request/app context",
                        description=f"Accessing Flask context proxy '{sub.value.id}.{sub.attr}' at module import time raises RuntimeError.",
                        severity="high",
                        category="flask-context",
                        line_start=sub.lineno,
                        line_end=getattr(sub, "end_lineno", sub.lineno),
                        column_number=sub.col_offset + 1,
                        confidence=0.92,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Move '{sub.value.id}.{sub.attr}' inside a route handler or `with app.test_request_context():`.",
                    )
                )
                break

    for node in ast.walk(tree):
        # FLASK002: app.run(debug=True)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run":
            for kw in node.keywords:
                if kw.arg == "debug" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    findings.append(
                        DetectedFinding(
                            rule_id="FLASK002",
                            title="Flask app.run(debug=True) enabled",
                            description="Running Flask with debug=True enables the interactive Werkzeug debugger.",
                            severity="high",
                            category="flask-security",
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                            column_number=node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution="Disable `debug=True` in application code or read it from environment configuration.",
                        )
                    )

        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        for dec in node.decorator_list:
            if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and isinstance(dec.func.value, ast.Name)):
                continue
            target_obj = dec.func.value.id
            dec_attr = dec.func.attr

            # FLASK005: errorhandler missing exception parameter
            if dec_attr == "errorhandler":
                if not node.args.args and not node.args.vararg:
                    findings.append(
                        DetectedFinding(
                            rule_id="FLASK005",
                            title=f"Flask errorhandler '{node.name}' missing error parameter",
                            description="Flask invokes error handlers with the exception/error argument.",
                            severity="high",
                            category="flask-bug",
                            line_start=node.lineno,
                            line_end=node.lineno,
                            column_number=node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Add an `error` parameter to '{node.name}(error)'.",
                        )
                    )
                continue

            if dec_attr not in ({"route"} | _FASTAPI_HTTP_METHODS):
                continue

            # FLASK001: route handler missing return statement
            if not _has_yield(node) and not _stmts_always_return_or_raise(node.body):
                findings.append(
                    DetectedFinding(
                        rule_id="FLASK001",
                        title=f"Flask route '{node.name}' may return None",
                        description=f"Flask route handler '{node.name}' does not return a response on all paths.",
                        severity="high",
                        category="flask-bug",
                        line_start=node.lineno,
                        line_end=node.lineno,
                        column_number=node.col_offset + 1,
                        confidence=0.9,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Return a valid Flask response (or raise/abort) on all paths in '{node.name}'.",
                    )
                )

            # FLASK003: duplicate route path + HTTP method
            if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                rpath = dec.args[0].value
                methods: list[str] = [dec_attr.upper()] if dec_attr != "route" else ["GET"]
                if dec_attr == "route":
                    for kw in dec.keywords:
                        if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                            parsed_m = [
                                elt.value.upper()
                                for elt in kw.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            ]
                            if parsed_m:
                                methods = parsed_m
                for m_name in methods:
                    rkey = (target_obj, m_name, rpath)
                    if rkey in seen_routes:
                        findings.append(
                            DetectedFinding(
                                rule_id="FLASK003",
                                title=f"Duplicate Flask route '{m_name} {rpath}'",
                                description=f"Route '{m_name} {rpath}' on '{target_obj}' duplicates line {seen_routes[rkey]}.",
                                severity="medium",
                                category="flask-config",
                                line_start=node.lineno,
                                line_end=node.lineno,
                                column_number=node.col_offset + 1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution="Use distinct route paths or HTTP methods.",
                            )
                        )
                    else:
                        seen_routes[rkey] = node.lineno


def _analyze_pydantic(
    tree: ast.Module, imp_info: dict[str, object], findings: list[DetectedFinding]
) -> None:
    if not imp_info["pydantic_present"]:
        return

    model_bases: set[str] = imp_info["pydantic_model_bases"]  # type: ignore[assignment]
    field_names: set[str] = imp_info["pydantic_field_names"]  # type: ignore[assignment]
    validator_names: set[str] = imp_info["pydantic_validator_names"]  # type: ignore[assignment]
    pyd_mods: set[str] = imp_info["pydantic_mod_aliases"]  # type: ignore[assignment]
    v2_present: bool = bool(imp_info["pydantic_v2_indicators"])

    # Also detect v2 usage via `model_config =` or `model_dump(` in the file
    if not v2_present:
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "model_config" for t in node.targets
            ):
                v2_present = True
                break
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "model_dump":
                v2_present = True
                break

    # PYDANTIC004: Field(default=..., default_factory=...)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_call_to(node, field_names, pyd_mods, "Field"):
            kw_names = {kw.arg for kw in node.keywords if kw.arg}
            if "default" in kw_names and "default_factory" in kw_names:
                findings.append(
                    DetectedFinding(
                        rule_id="PYDANTIC004",
                        title="Pydantic Field specifies both default and default_factory",
                        description="Specifying both 'default' and 'default_factory' in Field() raises a TypeError.",
                        severity="high",
                        category="pydantic-bug",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.98,
                        detection_source="Static Analysis",
                        suggested_resolution="Remove either `default` or `default_factory` from Field().",
                    )
                )

    model_var_names: set[str] = set()
    for stmt in tree.body:
        if not isinstance(stmt, ast.ClassDef):
            continue
        is_model = any(
            (isinstance(b, ast.Name) and b.id in model_bases)
            or (isinstance(b, ast.Attribute) and b.attr in ("BaseModel", "BaseSettings"))
            for b in stmt.bases
        )
        if not is_model:
            continue

        has_config_class = False
        has_model_config = False
        model_config_line = stmt.lineno

        for item in stmt.body:
            if isinstance(item, ast.ClassDef) and item.name == "Config":
                has_config_class = True
            elif isinstance(item, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "model_config" for t in item.targets
            ):
                has_model_config = True
                model_config_line = item.lineno

            # PYDANTIC001: non-callable literal passed to Field(default_factory=...)
            # Ordinary mutable defaults (e.g. `tags: list = []`) are deep-copied per instance by Pydantic
            # and are intentionally not flagged as shared-state bugs.
            if (
                isinstance(item, ast.AnnAssign)
                and isinstance(item.value, ast.Call)
                and _is_call_to(item.value, field_names, pyd_mods, "Field")
            ):
                for kw in item.value.keywords:
                    if kw.arg == "default_factory" and (
                        isinstance(kw.value, (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.Constant))
                    ):
                        findings.append(
                            DetectedFinding(
                                rule_id="PYDANTIC001",
                                title="Non-callable literal passed to Pydantic Field(default_factory=...)",
                                description="Field(default_factory=...) requires a zero-argument callable (such as list or dict), not a literal value.",
                                severity="high",
                                category="pydantic-model",
                                line_start=item.lineno,
                                line_end=getattr(item, "end_lineno", item.lineno),
                                column_number=item.col_offset + 1,
                                confidence=0.95,
                                detection_source="Static Analysis",
                                suggested_resolution="Pass a callable such as `Field(default_factory=list)` or `Field(default_factory=dict)`.",
                            )
                        )

            # PYDANTIC002: validator method with 0 params or `self` instead of `cls`
            if isinstance(item, ast.FunctionDef):
                is_field_val = any(
                    isinstance(d, ast.Call)
                    and (
                        _is_call_to(d, validator_names, pyd_mods, "field_validator")
                        or _is_call_to(d, validator_names, pyd_mods, "validator")
                    )
                    for d in item.decorator_list
                )
                if is_field_val:
                    first_arg = item.args.args[0].arg if item.args.args else None
                    if first_arg is None or first_arg == "self":
                        findings.append(
                            DetectedFinding(
                                rule_id="PYDANTIC002",
                                title=f"Pydantic validator '{item.name}' has invalid signature",
                                description="Field validators receive `(cls, v, ...)` rather than `self` or zero parameters.",
                                severity="high",
                                category="pydantic-validator",
                                line_start=item.lineno,
                                line_end=item.lineno,
                                column_number=item.col_offset + 1,
                                confidence=0.92,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Use `def {item.name}(cls, v):` on the validator.",
                            )
                        )

        if has_config_class and has_model_config:
            findings.append(
                DetectedFinding(
                    rule_id="PYDANTIC003",
                    title=f"Pydantic model '{stmt.name}' mixes Config and model_config",
                    description="In Pydantic v2, defining both `class Config` and `model_config` raises PydanticUserError.",
                    severity="high",
                    category="pydantic-config",
                    line_start=model_config_line,
                    line_end=model_config_line,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution="Use only `model_config = ConfigDict(...)` in Pydantic v2.",
                )
            )

        # Track instances of this BaseModel class for PYDANTIC005
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == stmt.name:
                    model_var_names.add(node.targets[0].id)
            elif isinstance(node, ast.arg) and node.annotation is not None and stmt.name in ast.dump(node.annotation):
                model_var_names.add(node.arg)

    # PYDANTIC005: deprecated v1 .dict() / .json() on BaseModel when v2 APIs are active
    if v2_present and model_var_names:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in model_var_names
                and node.func.attr in ("dict", "json")
            ):
                replacement = "model_dump()" if node.func.attr == "dict" else "model_dump_json()"
                findings.append(
                    DetectedFinding(
                        rule_id="PYDANTIC005",
                        title=f"Deprecated Pydantic v1 '.{node.func.attr}()' in v2 module",
                        description=f"Method '.{node.func.attr}()' is deprecated in Pydantic v2.",
                        severity="low",
                        category="pydantic-v2",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.9,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Use '.{replacement}' in Pydantic v2.",
                    )
                )


def analyze_python_frameworks(
    tree: ast.Module,
    external_async_session_deps: Optional[set[str]] = None,
) -> list[DetectedFinding]:
    """Run FastAPI, SQLAlchemy, Django, Flask, and Pydantic static checks on a parsed Python AST."""
    imp_info = _collect_python_framework_imports(tree)
    findings: list[DetectedFinding] = []
    _analyze_fastapi(tree, imp_info, findings)
    _analyze_sqlalchemy(tree, imp_info, findings, external_async_session_deps=external_async_session_deps)
    _analyze_django(tree, imp_info, findings)
    _analyze_flask(tree, imp_info, findings)
    _analyze_pydantic(tree, imp_info, findings)
    return findings
