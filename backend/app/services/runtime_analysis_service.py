"""Phase 15: Conservative runtime-aware static analysis (no code execution)."""

import ast
import re
from typing import Optional

from app.services.analysis_types import DetectedFinding
from app.services.symbol_index_service import ModuleIndex

_RESOURCE_FUNCS = frozenset({"open", "NamedTemporaryFile", "TemporaryFile", "socket", "connect"})
_LOCK_TYPES = frozenset({"Lock", "RLock", "Semaphore", "BoundedSemaphore"})
_BLOCKING_CALLS = ("time.sleep", "requests.get", "requests.post", "requests.put", "requests.delete")


def _finding(
    rule_id: str,
    title: str,
    description: str,
    severity: str,
    category: str,
    line: int,
    confidence: float,
    resolution: str,
    column: int = 1,
) -> DetectedFinding:
    return DetectedFinding(
        rule_id=rule_id,
        title=title,
        description=description,
        severity=severity,
        category=category,
        line_start=max(1, line),
        line_end=max(1, line),
        column_number=max(1, column),
        confidence=confidence,
        detection_source="Static Analysis",
        suggested_resolution=resolution,
    )


def _strip_js_comments_and_strings(src: str) -> str:
    """Replace JS/TS comments and string literal bodies with spaces while keeping newlines."""
    out: list[str] = []
    n = len(src)
    i = 0
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
        elif ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n - 1 and not (src[i] == "*" and src[i + 1] == "/"):
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            if i < n - 1:
                out.extend((" ", " "))
                i += 2
        elif ch in ("'", '"', "`"):
            q = ch
            out.append(q)
            i += 1
            while i < n:
                c = src[i]
                if c == "\\":
                    out.append(" ")
                    i += 1
                    if i < n:
                        out.append("\n" if src[i] == "\n" else " ")
                        i += 1
                    continue
                if q == "`" and c == "$" and i + 1 < n and src[i + 1] == "{":
                    out.append("${")
                    i += 2
                    depth = 1
                    while i < n and depth > 0:
                        if src[i] == "{":
                            depth += 1
                        elif src[i] == "}":
                            depth -= 1
                        out.append(src[i])
                        i += 1
                    continue
                if c == q:
                    out.append(q)
                    i += 1
                    break
                out.append("\n" if c == "\n" else " ")
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _collect_assigned_names(target: ast.AST, out: set[str]) -> None:
    if isinstance(target, ast.Name):
        out.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_assigned_names(elt, out)
    elif isinstance(target, ast.Starred):
        _collect_assigned_names(target.value, out)


def _names_used_in_expr(node: ast.AST) -> list[tuple[str, int, int]]:
    used: list[tuple[str, int, int]] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
            used.append((sub.id, getattr(sub, "lineno", 1), getattr(sub, "col_offset", 0) + 1))
    return used


def _stmt_terminates(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
        return True
    if isinstance(stmt, ast.If) and stmt.orelse:
        return bool(stmt.body and _block_terminates(stmt.body) and _block_terminates(stmt.orelse))
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return bool(stmt.body and _block_terminates(stmt.body))
    if isinstance(stmt, ast.Match):
        has_irrefutable = any(
            c.guard is None
            and isinstance(c.pattern, ast.MatchAs)
            and c.pattern.pattern is None
            for c in stmt.cases
        )
        return bool(has_irrefutable and stmt.cases and all(_block_terminates(c.body) for c in stmt.cases))
    if isinstance(stmt, ast.Try):
        if stmt.finalbody and _block_terminates(stmt.finalbody):
            return True
        if stmt.body and _block_terminates(stmt.body) and all(_block_terminates(h.body) for h in stmt.handlers):
            if not stmt.orelse or _block_terminates(stmt.orelse):
                return True
    return False


def _block_terminates(stmts: list[ast.stmt]) -> bool:
    return any(_stmt_terminates(s) for s in stmts)


def _has_yield(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for sub in ast.walk(fn):
        if sub is not fn and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(sub, (ast.Yield, ast.YieldFrom)):
            return True
    return False


def _analyze_python_function_flow(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    module_globals: set[str],
    local_async_fns: set[str],
    is_pydantic_class: bool,
    findings: list[DetectedFinding],
) -> None:
    params: set[str] = {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
    if fn.args.vararg:
        params.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        params.add(fn.args.kwarg.arg)

    non_locals: set[str] = set()
    all_local_assigned: set[str] = set()
    for sub in ast.walk(fn):
        if sub is not fn and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(sub, (ast.Global, ast.Nonlocal)):
            non_locals.update(sub.names)
        elif isinstance(sub, ast.Assign):
            for t in sub.targets:
                _collect_assigned_names(t, all_local_assigned)
        elif isinstance(sub, ast.AnnAssign) and sub.value is not None:
            _collect_assigned_names(sub.target, all_local_assigned)
        elif isinstance(sub, ast.AugAssign):
            _collect_assigned_names(sub.target, all_local_assigned)
        elif isinstance(sub, (ast.For, ast.AsyncFor)):
            _collect_assigned_names(sub.target, all_local_assigned)
        elif isinstance(sub, (ast.With, ast.AsyncWith)):
            for item in sub.items:
                if item.optional_vars is not None:
                    _collect_assigned_names(item.optional_vars, all_local_assigned)
        elif isinstance(sub, ast.ExceptHandler) and sub.name:
            all_local_assigned.add(sub.name)

    known_init = params | module_globals | non_locals

    # PY022: Mutable default argument mutated in function (excluded on Pydantic BaseModel)
    if not is_pydantic_class:
        defaults_start = len(fn.args.args) - len(fn.args.defaults)
        for i, dflt in enumerate(fn.args.defaults):
            if isinstance(dflt, (ast.List, ast.Dict, ast.Set)):
                pname = fn.args.args[defaults_start + i].arg
                mutated = False
                for sub in ast.walk(fn):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        if isinstance(sub.func.value, ast.Name) and sub.func.value.id == pname:
                            if sub.func.attr in ("append", "extend", "insert", "pop", "remove", "clear", "update", "add", "setdefault"):
                                mutated = True
                                break
                    elif isinstance(sub, ast.Assign):
                        for t in sub.targets:
                            if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == pname:
                                mutated = True
                                break
                if mutated:
                    findings.append(
                        _finding(
                            "PY022",
                            f"Mutable default argument '{pname}' is mutated inside '{fn.name}'",
                            f"Default value for '{pname}' is shared across all calls to '{fn.name}' and mutated in-place.",
                            "high",
                            "runtime-state",
                            fn.lineno,
                            0.92,
                            f"Default '{pname}=None' and initialize inside the function body.",
                        )
                    )

    # PY018: Mixed value return and missing return path (non-generator, non-None annotation)
    if not _has_yield(fn) and fn.name != "__init__":
        ann_none = isinstance(fn.returns, ast.Constant) and fn.returns.value is None
        if not ann_none:
            has_val_ret = False
            has_bare_ret = False
            for sub in ast.walk(fn):
                if sub is not fn and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(sub, ast.Return):
                    if sub.value is None:
                        has_bare_ret = True
                    elif not (isinstance(sub.value, ast.Constant) and sub.value.value is None):
                        has_val_ret = True
            if has_val_ret and (has_bare_ret or not _block_terminates(fn.body)):
                findings.append(
                    _finding(
                        "PY018",
                        f"Function '{fn.name}' has path(s) missing an explicit return value",
                        f"'{fn.name}' returns a value on some paths but falls off the end or uses bare 'return' on another.",
                        "medium",
                        "runtime-flow",
                        fn.lineno,
                        0.88,
                        "Ensure every reachable execution path returns an explicit value or raises an exception.",
                    )
                )

    reported_uninit: set[str] = set()
    reported_unreach: set[int] = set()

    def _walk_block(stmts: list[ast.stmt], definite: set[str], const_bool: dict[str, bool | None]) -> tuple[set[str], bool]:
        cur = set(definite)
        cbool = dict(const_bool)
        terminated = False
        for stmt in stmts:
            if terminated:
                if stmt.lineno not in reported_unreach:
                    reported_unreach.add(stmt.lineno)
                    findings.append(
                        _finding(
                            "PY019",
                            f"Unreachable statement in '{fn.name}'",
                            "Statement follows an unconditional return, raise, break, or continue.",
                            "medium",
                            "runtime-flow",
                            stmt.lineno,
                            0.94,
                            "Remove unreachable code or adjust the preceding control-flow branch.",
                        )
                    )
                break

            # PY024: Constant assignment makes branch unreachable
            if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Name):
                tname = stmt.test.id
                if tname in cbool and cbool[tname] is False:
                    findings.append(
                        _finding(
                            "PY024",
                            f"Branch condition '{tname}' is statically False before 'if'",
                            f"'{tname}' was assigned a falsy constant on this path with no intervening reassignment.",
                            "medium",
                            "runtime-flow",
                            stmt.lineno,
                            0.9,
                            "Remove the dead branch or update the preceding assignment.",
                        )
                    )
            elif isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Compare):
                if (
                    isinstance(stmt.test.left, ast.Name)
                    and len(stmt.test.ops) == 1
                    and isinstance(stmt.test.ops[0], ast.IsNot)
                    and len(stmt.test.comparators) == 1
                    and isinstance(stmt.test.comparators[0], ast.Constant)
                    and stmt.test.comparators[0].value is None
                ):
                    tname = stmt.test.left.id
                    if tname in cbool and cbool[tname] is None:
                        findings.append(
                            _finding(
                                "PY024",
                                f"Branch '{tname} is not None' is unreachable after assigning None",
                                f"'{tname}' was unconditionally set to None on this path.",
                                "medium",
                                "runtime-flow",
                                stmt.lineno,
                                0.9,
                                "Ensure the variable can actually be non-None or remove the dead branch.",
                            )
                        )

            # Check reads in statement expressions before updating assignments
            if isinstance(stmt, ast.Assign):
                for uname, uline, ucol in _names_used_in_expr(stmt.value):
                    if uname in all_local_assigned and uname not in cur and uname not in reported_uninit:
                        reported_uninit.add(uname)
                        findings.append(
                            _finding(
                                "PY017",
                                f"Variable '{uname}' may be used before assignment",
                                f"'{uname}' is read on line {uline} without guaranteed assignment on all prior paths.",
                                "high",
                                "runtime-flow",
                                uline,
                                0.9,
                                f"Initialize '{uname}' before conditional branches.",
                                column=ucol,
                            )
                        )
                new_vars: set[str] = set()
                for t in stmt.targets:
                    _collect_assigned_names(t, new_vars)
                cur |= new_vars
                if len(new_vars) == 1:
                    vn = next(iter(new_vars))
                    if isinstance(stmt.value, ast.Constant) and stmt.value.value is False:
                        cbool[vn] = False
                    elif isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                        cbool[vn] = None
                    elif isinstance(stmt.value, ast.Name) and stmt.value.id in cbool:
                        cbool[vn] = cbool[stmt.value.id]
                    else:
                        cbool.pop(vn, None)
            elif isinstance(stmt, ast.AnnAssign):
                if stmt.value is not None:
                    for uname, uline, ucol in _names_used_in_expr(stmt.value):
                        if uname in all_local_assigned and uname not in cur and uname not in reported_uninit:
                            reported_uninit.add(uname)
                            findings.append(
                                _finding(
                                    "PY017",
                                    f"Variable '{uname}' may be used before assignment",
                                    f"'{uname}' is read on line {uline} without guaranteed assignment on all prior paths.",
                                    "high",
                                    "runtime-flow",
                                    uline,
                                    0.9,
                                    f"Initialize '{uname}' before conditional branches.",
                                    column=ucol,
                                )
                            )
                    _collect_assigned_names(stmt.target, cur)
            elif isinstance(stmt, (ast.Return, ast.Expr)):
                expr = stmt.value
                if expr is not None:
                    for uname, uline, ucol in _names_used_in_expr(expr):
                        if uname in all_local_assigned and uname not in cur and uname not in reported_uninit:
                            reported_uninit.add(uname)
                            findings.append(
                                _finding(
                                    "PY017",
                                    f"Variable '{uname}' may be used before assignment",
                                    f"'{uname}' is read on line {uline} without guaranteed assignment on all prior paths.",
                                    "high",
                                    "runtime-flow",
                                    uline,
                                    0.9,
                                    f"Initialize '{uname}' before conditional branches.",
                                    column=ucol,
                                )
                            )
                # PY023: Unawaited local coroutine call as bare expression statement
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    if isinstance(stmt.value.func, ast.Name) and stmt.value.func.id in local_async_fns:
                        findings.append(
                            _finding(
                                "PY023",
                                f"Coroutine call '{stmt.value.func.id}()' is neither awaited nor scheduled",
                                f"Calling async function '{stmt.value.func.id}' without 'await' or task scheduling discards the coroutine.",
                                "high",
                                "async-reliability",
                                stmt.lineno,
                                0.94,
                                f"Add 'await {stmt.value.func.id}(...)' or wrap with 'asyncio.create_task(...)'.",
                            )
                        )
            elif isinstance(stmt, ast.If):
                for uname, uline, ucol in _names_used_in_expr(stmt.test):
                    if uname in all_local_assigned and uname not in cur and uname not in reported_uninit:
                        reported_uninit.add(uname)
                        findings.append(
                            _finding(
                                "PY017",
                                f"Variable '{uname}' may be used before assignment",
                                f"'{uname}' is read on line {uline} without guaranteed assignment on all prior paths.",
                                "high",
                                "runtime-flow",
                                uline,
                                0.9,
                                f"Initialize '{uname}' before conditional branches.",
                                column=ucol,
                            )
                        )
                b_def, b_term = _walk_block(stmt.body, cur, cbool)
                if stmt.orelse:
                    e_def, e_term = _walk_block(stmt.orelse, cur, cbool)
                    if b_term and not e_term:
                        cur = e_def
                    elif e_term and not b_term:
                        cur = b_def
                    elif not b_term and not e_term:
                        cur = b_def & e_def
                    else:
                        terminated = True
                # Without else, if-body termination does not guarantee post-if assignment; if body does not terminate, cur stays cur
                cbool.clear()
            elif isinstance(stmt, ast.Try):
                t_def, t_term = _walk_block(stmt.body, cur, cbool)
                handler_defs: list[set[str]] = []
                all_h_term = True
                for h in stmt.handlers:
                    # PY020: Exception handler suppresses exception without recovery
                    if len(h.body) == 1 and (
                        isinstance(h.body[0], ast.Pass)
                        or (isinstance(h.body[0], ast.Expr) and isinstance(h.body[0].value, ast.Constant) and h.body[0].value.value is Ellipsis)
                    ):
                        findings.append(
                            _finding(
                                "PY020",
                                "Exception handler silently suppresses exception",
                                "Bare 'pass' / '...' in except block swallows exceptions without recovery, logging, or re-raise.",
                                "medium",
                                "runtime-flow",
                                h.lineno,
                                0.9,
                                "Handle, log, return a fallback, or re-raise the caught exception.",
                            )
                        )
                    h_start = set(cur)
                    if h.name:
                        h_start.add(h.name)
                    hd, ht = _walk_block(h.body, h_start, {})
                    if not ht:
                        all_h_term = False
                        handler_defs.append(hd)
                if stmt.orelse and not t_term:
                    o_def, o_term = _walk_block(stmt.orelse, t_def, {})
                    t_def, t_term = o_def, o_term
                live_sets = ([] if t_term else [t_def]) + handler_defs
                if live_sets:
                    inter = set.intersection(*live_sets)
                    cur = cur | inter
                elif t_term and all_h_term:
                    terminated = True
                if stmt.finalbody:
                    f_def, f_term = _walk_block(stmt.finalbody, cur, {})
                    cur = f_def
                    if f_term:
                        terminated = True
                cbool.clear()
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                f_start = set(cur)
                _collect_assigned_names(stmt.target, f_start)
                _walk_block(stmt.body, f_start, {})
                # PY022: Late-binding loop closure
                loop_vars: set[str] = set()
                _collect_assigned_names(stmt.target, loop_vars)
                for sub in ast.walk(stmt):
                    if isinstance(sub, ast.Lambda):
                        l_params = {a.arg for a in sub.args.args + sub.args.kwonlyargs}
                        for uname, uline, _ in _names_used_in_expr(sub.body):
                            if uname in loop_vars and uname not in l_params:
                                findings.append(
                                    _finding(
                                        "PY022",
                                        f"Closure captures loop variable '{uname}' by reference",
                                        f"Lambda inside loop captures '{uname}' late; all closures will see its final value.",
                                        "medium",
                                        "runtime-state",
                                        uline,
                                        0.9,
                                        f"Bind '{uname}' via default argument (e.g. 'lambda {uname}={uname}: ...').",
                                    )
                                )
                                break
                cbool.clear()
            elif isinstance(stmt, ast.Match):
                for uname, uline, ucol in _names_used_in_expr(stmt.subject):
                    if uname in all_local_assigned and uname not in cur and uname not in reported_uninit:
                        reported_uninit.add(uname)
                        findings.append(
                            _finding(
                                "PY017",
                                f"Variable '{uname}' may be used before assignment",
                                f"'{uname}' is read on line {uline} without guaranteed assignment on all prior paths.",
                                "high",
                                "runtime-flow",
                                uline,
                                0.9,
                                f"Initialize '{uname}' before match/case.",
                                column=ucol,
                            )
                        )
                case_defs: list[set[str]] = []
                all_cases_term = True
                for mc in stmt.cases:
                    mc_start = set(cur)
                    for pat in ast.walk(mc.pattern):
                        if isinstance(pat, ast.MatchAs) and pat.name:
                            mc_start.add(pat.name)
                        elif isinstance(pat, ast.MatchStar) and pat.name:
                            mc_start.add(pat.name)
                    cd, ct = _walk_block(mc.body, mc_start, {})
                    if not ct:
                        all_cases_term = False
                        case_defs.append(cd)
                has_irrefutable = any(
                    c.guard is None and isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None
                    for c in stmt.cases
                )
                if has_irrefutable:
                    if all_cases_term and stmt.cases:
                        terminated = True
                    elif case_defs:
                        cur = cur | set.intersection(*case_defs)
                cbool.clear()
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                w_start = set(cur)
                for item in stmt.items:
                    if item.optional_vars is not None:
                        _collect_assigned_names(item.optional_vars, w_start)
                cur, w_term = _walk_block(stmt.body, w_start, cbool)
                if w_term:
                    terminated = True
                cbool.clear()

            if _stmt_terminates(stmt):
                terminated = True

        return cur, terminated

    _walk_block(fn.body, known_init, {})


def _analyze_python_resources_and_async(
    idx: ModuleIndex,
    findings: list[DetectedFinding],
) -> None:
    """Phase 15.2 PY021 + 15.4 ASYNC001-002/004-005 + 15.5 RES001-002/004 + 15.6 FWRT003-006."""
    tree = idx.parsed_tree
    if tree is None:
        return
    src = idx.source_code
    has_fastapi = "fastapi" in src
    has_flask = "flask" in src
    has_django = "django" in src
    has_sqla = "sqlalchemy" in src

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_async = isinstance(node, ast.AsyncFunctionDef)

        # Collect variables opened inside `with` / `async with`
        with_vars: set[str] = set()
        with_call_lines: set[int] = set()
        for sub in ast.walk(node):
            if isinstance(sub, (ast.With, ast.AsyncWith)):
                for item in sub.items:
                    with_call_lines.add(getattr(item.context_expr, "lineno", -1))
                    if item.optional_vars is not None:
                        _collect_assigned_names(item.optional_vars, with_vars)

        # Track resource acquisitions & releases in this function
        acquired_res: dict[str, tuple[int, str]] = {}
        acquired_locks: dict[str, int] = {}
        closed_lines: dict[str, list[int]] = {}
        has_finally_close: set[str] = set()

        for sub in ast.walk(node):
            if isinstance(sub, ast.Try) and sub.finalbody:
                f_dump = ast.dump(ast.Module(body=sub.finalbody, type_ignores=[]))
                for rname in list(acquired_res.keys()) + list(acquired_locks.keys()):
                    if rname in f_dump and ("close" in f_dump or "release" in f_dump or "unlink" in f_dump):
                        has_finally_close.add(rname)

            if isinstance(sub, ast.Assign) and len(sub.targets) == 1 and isinstance(sub.targets[0], ast.Name):
                vname = sub.targets[0].id
                if isinstance(sub.value, ast.Call) and sub.lineno not in with_call_lines:
                    fn_name = (
                        sub.value.func.id
                        if isinstance(sub.value.func, ast.Name)
                        else (sub.value.func.attr if isinstance(sub.value.func, ast.Attribute) else "")
                    )
                    if fn_name in _RESOURCE_FUNCS and vname not in with_vars:
                        acquired_res[vname] = (sub.lineno, fn_name)
                    elif fn_name in ("mkstemp", "mkdtemp"):
                        acquired_res[vname] = (sub.lineno, f"RES:{fn_name}")
                    elif fn_name in _LOCK_TYPES:
                        acquired_locks[vname] = sub.lineno

            if isinstance(sub, ast.Expr) and isinstance(sub.value, ast.Call):
                c = sub.value
                # ASYNC001: detached asyncio.create_task(...)
                if isinstance(c.func, ast.Attribute) and c.func.attr in ("create_task", "ensure_future"):
                    findings.append(
                        _finding(
                            "ASYNC001",
                            "Detached async task reference discarded",
                            "Calling create_task()/ensure_future() without keeping a reference risks premature GC and lost exceptions.",
                            "medium",
                            "async-reliability",
                            sub.lineno,
                            0.9,
                            "Store the returned Task and await it or attach an error-handling done callback.",
                        )
                    )
                if isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name):
                    obj = c.func.value.id
                    if c.func.attr == "close":
                        closed_lines.setdefault(obj, []).append(sub.lineno)
                    elif c.func.attr == "acquire" and obj in acquired_locks:
                        # RES001: manual lock.acquire() without finally release
                        has_rel_fin = False
                        for tnode in ast.walk(node):
                            if isinstance(tnode, ast.Try) and tnode.finalbody:
                                fd = ast.dump(ast.Module(body=tnode.finalbody, type_ignores=[]))
                                if obj in fd and "release" in fd:
                                    has_rel_fin = True
                                    break
                        if not has_rel_fin:
                            findings.append(
                                _finding(
                                    "RES001",
                                    f"Lock '{obj}.acquire()' lacks guaranteed 'finally: {obj}.release()'",
                                    "Acquiring a lock without a 'with' statement or try/finally release risks deadlock on exceptions.",
                                    "high",
                                    "resource-lifecycle",
                                    sub.lineno,
                                    0.92,
                                    f"Use 'with {obj}:' or release '{obj}' inside a 'finally' block.",
                                )
                            )

        # Check closed resources & double-close (skip generator yield dependencies handled by FWRT003)
        for rname, (rline, rkind) in (() if _has_yield(node) else acquired_res.items()):
            # Skip if returned directly (ownership transferred to caller)
            is_returned = any(
                isinstance(s, ast.Return) and isinstance(s.value, ast.Name) and s.value.id == rname
                for s in ast.walk(node)
            )
            if is_returned:
                continue
            closes = closed_lines.get(rname, [])
            if not closes and rname not in has_finally_close:
                if rkind.startswith("RES:"):
                    findings.append(
                        _finding(
                            "RES002",
                            f"Temporary resource '{rname}' ({rkind[4:]}) is never cleaned up",
                            f"Temporary resource '{rname}' lacks cleanup/close on function exit.",
                            "medium",
                            "resource-lifecycle",
                            rline,
                            0.9,
                            "Use TemporaryDirectory/NamedTemporaryFile in a 'with' block or clean up in 'finally'.",
                        )
                    )
                else:
                    findings.append(
                        _finding(
                            "PY021",
                            f"Resource '{rname}' from '{rkind}()' not closed on all paths",
                            f"'{rname}' is acquired outside a context manager and lacks a guaranteed close().",
                            "high",
                            "resource-lifecycle",
                            rline,
                            0.9,
                            f"Use 'with {rkind}(...) as {rname}:' or close it in a 'finally' block.",
                        )
                    )
            elif len(closes) >= 2 and closes[0] < closes[1]:
                # RES004: sequential duplicate close() in top-level straight-line block
                top_closes = [
                    s.lineno
                    for s in node.body
                    if isinstance(s, ast.Expr)
                    and isinstance(s.value, ast.Call)
                    and isinstance(s.value.func, ast.Attribute)
                    and isinstance(s.value.func.value, ast.Name)
                    and s.value.func.value.id == rname
                    and s.value.func.attr == "close"
                ]
                if len(top_closes) >= 2:
                    findings.append(
                        _finding(
                            "RES004",
                            f"Duplicate '.close()' on '{rname}'",
                            f"'{rname}.close()' is called multiple times without re-acquisition.",
                            "low",
                            "resource-lifecycle",
                            top_closes[1],
                            0.88,
                            "Remove the redundant close() call.",
                        )
                    )

        # ASYNC002 & ASYNC005 inside async functions
        if is_async:
            for sub in ast.walk(node):
                if isinstance(sub, ast.ExceptHandler):
                    exc_str = ast.dump(sub.type) if sub.type else ""
                    if (sub.type is None or "Exception" in exc_str or "BaseException" in exc_str) and "CancelledError" not in exc_str:
                        if any(isinstance(b, ast.Pass) for b in sub.body) or (
                            not any(isinstance(b, ast.Raise) for b in sub.body)
                            and "CancelledError" in src
                        ):
                            if any(isinstance(b, ast.Pass) for b in sub.body):
                                findings.append(
                                    _finding(
                                        "ASYNC002",
                                        "Async except handler may swallow CancelledError without re-raising",
                                        "Broad exception suppression in async function can swallow task cancellation.",
                                        "high",
                                        "async-reliability",
                                        sub.lineno,
                                        0.88,
                                        "Catch specific exceptions or re-raise 'asyncio.CancelledError'.",
                                    )
                                )
                elif isinstance(sub, ast.Call):
                    call_txt = ast.unparse(sub) if hasattr(ast, "unparse") else ""
                    if any(call_txt.startswith(b + "(") for b in _BLOCKING_CALLS):
                        findings.append(
                            _finding(
                                "ASYNC005",
                                f"Blocking call inside async function '{node.name}'",
                                f"'{call_txt.split('(', 1)[0]}()' blocks the event loop when called directly inside 'async def'.",
                                "high",
                                "async-reliability",
                                sub.lineno,
                                0.92,
                                "Use an async alternative or offload via 'await asyncio.to_thread(...)'.",
                            )
                        )

            # ASYNC004: Check-then-act across await on attribute state (including inside try/with)
            read_before_await: set[str] = set()
            seen_await = False
            for stmt in ast.walk(node):
                if isinstance(stmt, ast.If):
                    for s in ast.walk(stmt.test):
                        if isinstance(s, ast.Attribute) and isinstance(s.value, ast.Name):
                            read_before_await.add(f"{s.value.id}.{s.attr}")
                    for inner in stmt.body:
                        if any(isinstance(x, ast.Await) for x in ast.walk(inner)):
                            seen_await = True
                        if seen_await and isinstance(inner, ast.Assign):
                            for t in inner.targets:
                                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
                                    key = f"{t.value.id}.{t.attr}"
                                    if key in read_before_await:
                                        findings.append(
                                            _finding(
                                                "ASYNC004",
                                                f"Check-then-act on '{key}' spans an 'await' suspension point",
                                                f"'{key}' is checked before 'await' and mutated after 'await' without an apparent lock.",
                                                "medium",
                                                "async-reliability",
                                                inner.lineno,
                                                0.85,
                                                "Protect the check-then-act sequence with an 'asyncio.Lock'.",
                                            )
                                        )

        # Framework Runtime Lifecycle (FWRT003-FWRT006)
        if has_fastapi and _has_yield(node) and acquired_res:
            has_try_fin = any(isinstance(s, ast.Try) and bool(s.finalbody) for s in ast.walk(node))
            if not has_try_fin and not with_vars:
                findings.append(
                    _finding(
                        "FWRT003",
                        f"FastAPI yield dependency '{node.name}' lacks try/finally cleanup",
                        "Yielding a resource without try/finally prevents cleanup when endpoint handlers raise.",
                        "high",
                        "framework-runtime",
                        node.lineno,
                        0.9,
                        "Wrap 'yield' in 'try ... finally:' to guarantee dependency cleanup.",
                    )
                )

        if has_flask:
            dec_names = [
                d.func.attr if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) else (d.attr if isinstance(d, ast.Attribute) else "")
                for d in node.decorator_list
            ]
            if any("teardown" in dn for dn in dec_names) and ".close(" not in (ast.unparse(node) if hasattr(ast, "unparse") else src):
                if "g." in (ast.unparse(node) if hasattr(ast, "unparse") else ""):
                    findings.append(
                        _finding(
                            "FWRT004",
                            f"Flask teardown handler '{node.name}' does not close request resource",
                            "Teardown handler references 'g.' without calling '.close()'.",
                            "medium",
                            "framework-runtime",
                            node.lineno,
                            0.88,
                            "Close the request-scoped resource (e.g. 'if db is not None: db.close()').",
                        )
                    )

        if has_django:
            for sub in ast.walk(node):
                if isinstance(sub, (ast.With, ast.AsyncWith)):
                    is_atomic = any("atomic" in (ast.unparse(it.context_expr) if hasattr(ast, "unparse") else "") for it in sub.items)
                    if is_atomic:
                        for inner in sub.body:
                            if isinstance(inner, ast.Try):
                                for h in inner.handlers:
                                    if not any(isinstance(b, ast.Raise) for b in h.body):
                                        findings.append(
                                            _finding(
                                                "FWRT005",
                                                "Exception swallowed inside Django transaction.atomic() block",
                                                "Catching exceptions inside transaction.atomic() without re-raising prevents automatic rollback.",
                                                "high",
                                                "framework-runtime",
                                                h.lineno,
                                                0.9,
                                                "Wrap 'try/except' outside transaction.atomic() or re-raise the exception.",
                                            )
                                        )

        if has_sqla:
            for sub in ast.walk(node):
                if isinstance(sub, ast.With):
                    for it in sub.items:
                        ctx_s = ast.unparse(it.context_expr) if hasattr(ast, "unparse") else ""
                        if "AsyncSession" in ctx_s or "async_session" in ctx_s:
                            findings.append(
                                _finding(
                                    "FWRT006",
                                    "SQLAlchemy AsyncSession used with synchronous 'with' instead of 'async with'",
                                    "AsyncSession requires 'async with' for proper async context entry and exit.",
                                    "high",
                                    "framework-runtime",
                                    sub.lineno,
                                    0.94,
                                    "Change 'with' to 'async with'.",
                                )
                            )


def analyze_python_runtime(idx: ModuleIndex) -> list[DetectedFinding]:
    """Run Phase 15.2, 15.4, 15.5, and 15.6 static runtime analysis on a Python ModuleIndex."""
    if idx.language != "Python" or idx.parsed_tree is None or idx.parse_failed:
        return []
    tree = idx.parsed_tree
    findings: list[DetectedFinding] = []

    module_globals: set[str] = set()
    local_async_fns: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.AsyncFunctionDef):
            local_async_fns.add(stmt.name)
            module_globals.add(stmt.name)
        elif isinstance(stmt, (ast.FunctionDef, ast.ClassDef)):
            module_globals.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                _collect_assigned_names(t, module_globals)
        elif isinstance(stmt, ast.AnnAssign):
            _collect_assigned_names(stmt.target, module_globals)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                module_globals.add(alias.asname or alias.name.split(".")[0])

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _analyze_python_function_flow(stmt, module_globals, local_async_fns, False, findings)
        elif isinstance(stmt, ast.ClassDef):
            is_pyd = any(
                (isinstance(b, ast.Name) and b.id in ("BaseModel", "BaseSettings"))
                or (isinstance(b, ast.Attribute) and b.attr in ("BaseModel", "BaseSettings"))
                for b in stmt.bases
            )
            for m in stmt.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _analyze_python_function_flow(m, module_globals, local_async_fns, is_pyd, findings)

    _analyze_python_resources_and_async(idx, findings)
    return findings


_JS_NON_METHOD_KEYWORDS = frozenset({"if", "else", "for", "while", "switch", "catch", "try", "finally", "do", "with", "return"})
_JS_RET_PART = r"(?:[^{\n]|\{[^}\n]*\})+"
_JS_DECL_FN_RE = re.compile(
    rf"(?:export\s+)?(?P<async>\basync\s+)?function\s+(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>{_JS_RET_PART}))?\s*\{{"
)
_JS_ARROW_FN_RE = re.compile(
    rf"(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*=\s*(?P<async>\basync\s+)?\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>{_JS_RET_PART}))?\s*=>\s*\{{"
)
_JS_METHOD_RE = re.compile(
    rf"^[ \t]*(?:(?:public|private|protected|static|readonly)\s+)*(?P<async>\basync\s+)?(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>{_JS_RET_PART}))?\s*\{{",
    re.MULTILINE,
)


def iter_js_function_blocks(masked: str) -> list[tuple[str, bool, str, str, str, int]]:
    """Extract (name, is_async, params_str, ret_ann, body, start_line) for functions, arrows, and methods."""
    seen_starts: set[int] = set()
    extracted: list[tuple[str, bool, str, str, str, int]] = []

    for pat, is_method in ((_JS_DECL_FN_RE, False), (_JS_ARROW_FN_RE, False), (_JS_METHOD_RE, True)):
        for m in pat.finditer(masked):
            name = m.group("name")
            if is_method and name in _JS_NON_METHOD_KEYWORDS:
                continue
            start_pos = m.end() - 1
            if start_pos in seen_starts:
                continue
            seen_starts.add(start_pos)
            depth = 0
            end_pos = start_pos
            for pos in range(start_pos, min(len(masked), start_pos + 6000)):
                if masked[pos] == "{":
                    depth += 1
                elif masked[pos] == "}":
                    depth -= 1
                    if depth == 0:
                        end_pos = pos + 1
                        break
            body = masked[start_pos + 1 : max(start_pos + 1, end_pos - 1)]
            start_line = masked[: m.start()].count("\n") + 1
            extracted.append((name, bool(m.group("async")), m.group("params"), (m.group("ret") or "").strip(), body, start_line))
    return extracted


def analyze_js_ts_runtime(idx: ModuleIndex) -> list[DetectedFinding]:
    """Run Phase 15.3–15.6 static runtime analysis on a JS/TS ModuleIndex."""
    if idx.language not in ("JavaScript", "TypeScript"):
        return []
    src = idx.source_code
    if not src.strip():
        return []

    prefix = "TS-W" if idx.language == "TypeScript" else "JS-W"
    masked = _strip_js_comments_and_strings(src)
    lines = masked.splitlines()
    findings: list[DetectedFinding] = []

    # Collect async functions (declarations, arrows, methods) for W022
    fn_blocks = iter_js_function_blocks(masked)
    async_fns = {name for name, is_a, _p, _r, _b, _l in fn_blocks if is_a}

    # W023: Listener / interval / WebSocket lifecycle in file (skip if inside useEffect, handled by FWRT001)
    if "addEventListener" in masked and "removeEventListener" not in masked and "useEffect" not in masked:
        m = re.search(r"\baddEventListener\s*\(", masked)
        if m:
            ln = masked[: m.start()].count("\n") + 1
            findings.append(
                _finding(
                    f"{prefix}023",
                    "Event listener registered without corresponding removeEventListener",
                    "addEventListener() is used without a matching removeEventListener() cleanup in this module.",
                    "medium",
                    "resource-lifecycle",
                    ln,
                    0.85,
                    "Clean up listeners with removeEventListener() on unmount/dispose.",
                )
            )
    if "setInterval(" in masked and "clearInterval" not in masked:
        m = re.search(r"\bsetInterval\s*\(", masked)
        if m:
            ln = masked[: m.start()].count("\n") + 1
            findings.append(
                _finding(
                    f"{prefix}023",
                    "setInterval() scheduled without corresponding clearInterval()",
                    "Interval timer lacks a matching clearInterval() cleanup call.",
                    "medium",
                    "resource-lifecycle",
                    ln,
                    0.88,
                    "Store the timer ID and clear it via clearInterval().",
                )
            )

    # RES003: AbortController / getReader without abort() / releaseLock()
    for m in re.finditer(r"\bnew\s+AbortController\s*\(", masked):
        if ".abort(" not in masked:
            ln = masked[: m.start()].count("\n") + 1
            findings.append(
                _finding(
                    "RES003",
                    "AbortController created without calling .abort()",
                    "AbortController is instantiated in this module without any .abort() cleanup call.",
                    "low",
                    "resource-lifecycle",
                    ln,
                    0.85,
                    "Call controller.abort() during cleanup or timeout.",
                )
            )
            break

    # W026: `var` loop variable captured in async callback
    for i, line in enumerate(lines, start=1):
        m_for = re.search(r"\bfor\s*\(\s*var\s+([A-Za-z_$][\w$]*)\b", line)
        if m_for:
            vname = m_for.group(1)
            block = "\n".join(lines[i - 1 : min(len(lines), i + 10)])
            if re.search(r"\b(?:setTimeout|setInterval|addEventListener|\.then)\b", block) and re.search(rf"\b{re.escape(vname)}\b", block[len(line) :]):
                findings.append(
                    _finding(
                        f"{prefix}026",
                        f"Async callback captures 'var' loop variable '{vname}'",
                        f"Using 'var {vname}' causes all async callbacks in the loop to share the final value.",
                        "high",
                        "runtime-state",
                        i,
                        0.92,
                        f"Use 'let {vname}' instead of 'var {vname}'.",
                    )
                )

    # FWRT001 & FWRT002: React useEffect cleanup & async unmounted setState
    for m_eff in re.finditer(r"\buseEffect\s*\(\s*(?:async\s*)?\(\s*\)\s*=>\s*\{", masked):
        start_pos = m_eff.end() - 1
        depth = 0
        end_pos = start_pos
        for pos in range(start_pos, min(len(masked), start_pos + 3000)):
            if masked[pos] == "{":
                depth += 1
            elif masked[pos] == "}":
                depth -= 1
                if depth == 0:
                    end_pos = pos + 1
                    break
        body = masked[start_pos:end_pos]
        eff_line = masked[: m_eff.start()].count("\n") + 1
        if ("addEventListener(" in body or "setInterval(" in body) and "return () =>" not in body and "return function" not in body:
            findings.append(
                _finding(
                    "FWRT001",
                    "React useEffect registers listener/timer without cleanup return",
                    "Effect registers an event listener or interval without returning a cleanup function.",
                    "high",
                    "framework-runtime",
                    eff_line,
                    0.92,
                    "Return a cleanup callback `return () => { ... }` from useEffect.",
                )
            )
        if "await " in body and re.search(r"\bset[A-Z]\w*\s*\(", body):
            if not re.search(r"\b(?:cancelled|isMounted|mounted|active|signal\.aborted)\b", body):
                findings.append(
                    _finding(
                        "FWRT002",
                        "React useEffect calls state setter after 'await' without cancellation guard",
                        "Updating state after an async 'await' inside useEffect without a mounted/abort guard can leak updates after unmount.",
                        "medium",
                        "framework-runtime",
                        eff_line,
                        0.88,
                        "Guard state updates with a cleanup boolean flag or AbortController.",
                    )
                )

    # Scan top-level / function / arrow / method blocks for W019-W022, W024-W025, ASYNC003
    for fn_name, _is_a, _params_s, ret_ann, fn_body, fn_start_line in fn_blocks:
        fn_lines = fn_body.splitlines()

        # W019: TDZ `let`/`const` used before declaration inside same function body
        decls: dict[str, int] = {}
        for idx_l, fl in enumerate(fn_lines):
            m_d = re.match(r"^\s*(?:let|const)\s+([A-Za-z_$][\w$]*)\b", fl)
            if m_d:
                decls.setdefault(m_d.group(1), fn_start_line + idx_l)
        for vname, dline in decls.items():
            for idx_l, fl in enumerate(fn_lines):
                cur_line = fn_start_line + idx_l
                if cur_line >= dline:
                    break
                if re.search(rf"\b{re.escape(vname)}\b", fl):
                    findings.append(
                        _finding(
                            f"{prefix}019",
                            f"Variable '{vname}' accessed in Temporal Dead Zone before declaration",
                            f"'{vname}' is referenced on line {cur_line} before its 'let'/'const' declaration on line {dline}.",
                            "high",
                            "runtime-flow",
                            cur_line,
                            0.94,
                            f"Declare '{vname}' before referencing it.",
                        )
                    )
                    break

        # W020: Missing return value across branches (when non-void function returns value on one branch)
        if fn_name != "constructor" and ret_ann != "void" and "=> void" not in ret_ann:
            has_val_ret = bool(re.search(r"\breturn\s+[^;\s}][^;\n]*;", fn_body))
            has_bare_ret = bool(re.search(r"\breturn\s*;", fn_body))
            ends_with_ret = bool(re.search(r"\breturn\b[^;]*;\s*$", fn_body.strip()))
            if has_val_ret and (has_bare_ret or (not ends_with_ret and not re.search(r"\bthrow\b[^;]*;\s*$", fn_body.strip()))):
                findings.append(
                    _finding(
                        f"{prefix}020",
                        f"Function '{fn_name}' may exit without returning a value",
                        f"'{fn_name}' returns a value on one path but has another path with bare or missing return.",
                        "medium",
                        "runtime-flow",
                        fn_start_line,
                        0.88,
                        "Return a consistent value across all reachable branches.",
                    )
                )

        # W021: Unreachable statements after return/throw/break/continue inside same brace block
        for idx_l in range(len(fn_lines) - 1):
            cur_s = fn_lines[idx_l].strip()
            nxt_s = fn_lines[idx_l + 1].strip()
            if re.match(r"^(?:return(?:\s+[^;]+)?|throw\s+[^;]+|break|continue);\s*$", cur_s):
                if nxt_s and not nxt_s.startswith(("}", "case ", "default:", "catch", "finally", "else")):
                    findings.append(
                        _finding(
                            f"{prefix}021",
                            f"Unreachable statement after terminal '{cur_s.split()[0].rstrip(';')}'",
                            "Statement cannot execute after unconditional control-flow termination.",
                            "medium",
                            "runtime-flow",
                            fn_start_line + idx_l + 1,
                            0.94,
                            "Remove the unreachable statement or move it before the terminating statement.",
                        )
                    )

        # W022: Async function called as standalone statement without await/.then/.catch
        for afn in async_fns:
            for idx_l, fl in enumerate(fn_lines):
                if re.match(rf"^\s*{re.escape(afn)}\s*\([^)]*\)\s*;?\s*$", fl):
                    findings.append(
                        _finding(
                            f"{prefix}022",
                            f"Promise returned by '{afn}()' is silently discarded",
                            f"Calling async function '{afn}()' without 'await' or '.catch()' drops rejections.",
                            "medium",
                            "async-reliability",
                            fn_start_line + idx_l,
                            0.9,
                            f"Await '{afn}(...)' or attach '.catch(...)'.",
                        )
                    )

        # ASYNC003: `.then(...)` without `.catch(...)` in function
        if ".then(" in fn_body and ".catch(" not in fn_body and "try {" not in fn_body:
            m_th = re.search(r"\.then\s*\(", fn_body)
            if m_th:
                ln = fn_start_line + fn_body[: m_th.start()].count("\n")
                findings.append(
                    _finding(
                        "ASYNC003",
                        "Promise .then() chain lacks .catch() error handler",
                        "Unhandled Promise rejection risk when .then() has no .catch() or try/catch.",
                        "medium",
                        "async-reliability",
                        ln,
                        0.88,
                        "Append `.catch(...)` or use `async/await` with `try/catch`.",
                    )
                )

        # W024: Constant falsy/null assignment followed by contradictory if condition
        const_false: dict[str, int] = {}
        const_null: dict[str, int] = {}
        for idx_l, fl in enumerate(fn_lines):
            ln = fn_start_line + idx_l
            m_f = re.match(r"^\s*(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*false\s*;", fl)
            if m_f:
                const_false[m_f.group(1)] = ln
                continue
            m_n = re.match(r"^\s*(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*null\s*;", fl)
            if m_n:
                const_null[m_n.group(1)] = ln
                continue
            for vname in list(const_false.keys()):
                if re.search(rf"\bif\s*\(\s*{re.escape(vname)}\s*\)", fl):
                    findings.append(
                        _finding(
                            f"{prefix}024",
                            f"Condition 'if ({vname})' is unreachable after '{vname} = false'",
                            f"'{vname}' was statically assigned 'false' with no reassignment.",
                            "medium",
                            "runtime-flow",
                            ln,
                            0.9,
                            "Remove dead branch or update the condition.",
                        )
                    )
                elif re.search(rf"\b{re.escape(vname)}\s*=", fl):
                    const_false.pop(vname, None)

            # W025: Direct property dereference on variable statically known to be null
            for vname in list(const_null.keys()):
                if re.search(rf"\b{re.escape(vname)}\.[A-Za-z_$][\w$]*", fl) and f"{vname}?." not in fl:
                    findings.append(
                        _finding(
                            f"{prefix}025",
                            f"Nullable '{vname}' dereferenced without guard or optional chaining",
                            f"'{vname}' is null on this path and accessed without '?.' or a null check.",
                            "high",
                            "runtime-flow",
                            ln,
                            0.92,
                            f"Guard '{vname}' or use optional chaining ('{vname}?.prop').",
                        )
                    )
                elif re.search(rf"\bif\s*\(\s*{re.escape(vname)}\b", fl) or re.search(rf"\b{re.escape(vname)}\s*=", fl):
                    const_null.pop(vname, None)

    return findings


def analyze_cross_file_runtime(
    indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]] = None,
) -> dict[int, list[DetectedFinding]]:
    """Phase 15.7: Conservative cross-file runtime flow reusing ModuleIndex."""
    findings_by_file: dict[int, list[DetectedFinding]] = {}
    py_by_mod = {idx.module_name: idx for idx in indices if idx.language == "Python" and idx.parsed_tree is not None}
    if len(py_by_mod) < 2:
        return findings_by_file

    py_by_suffix: dict[str, ModuleIndex] = {}
    for mod_name, idx in py_by_mod.items():
        parts = mod_name.split(".")
        for i in range(len(parts)):
            py_by_suffix.setdefault(".".join(parts[i:]), idx)

    # Collect exported Python function traits: async_fns, optional_returns, resource_factories
    async_exports: dict[tuple[int, str], bool] = {}
    nullable_returns: dict[tuple[int, str], bool] = {}
    resource_factories: dict[tuple[int, str], bool] = {}
    mutable_globals: dict[tuple[int, str], bool] = {}

    for idx in py_by_mod.values():
        assert idx.parsed_tree is not None
        for stmt in idx.parsed_tree.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, (ast.List, ast.Dict, ast.Set)):
                for t in stmt.targets:
                    if isinstance(t, ast.Name) and not t.id.isupper():
                        mutable_globals[(idx.file_id, t.id)] = True
            elif isinstance(stmt, ast.AsyncFunctionDef):
                async_exports[(idx.file_id, stmt.name)] = True
            elif isinstance(stmt, ast.FunctionDef):
                # Returns Optional/None or open()/Session()/connect() in a single walk
                has_none = False
                for s in ast.walk(stmt):
                    if isinstance(s, ast.Return):
                        if (
                            s.value is None
                            or (isinstance(s.value, ast.Constant) and s.value.value is None)
                            or (
                                isinstance(s.value, ast.IfExp)
                                and (
                                    (isinstance(s.value.body, ast.Constant) and s.value.body.value is None)
                                    or (isinstance(s.value.orelse, ast.Constant) and s.value.orelse.value is None)
                                )
                            )
                        ):
                            has_none = True
                        elif isinstance(s.value, ast.Call):
                            cname = (
                                s.value.func.id
                                if isinstance(s.value.func, ast.Name)
                                else (s.value.func.attr if isinstance(s.value.func, ast.Attribute) else "")
                            )
                            if cname in _RESOURCE_FUNCS or cname in ("Session", "SessionLocal"):
                                resource_factories[(idx.file_id, stmt.name)] = True
                if has_none or (stmt.returns and ("Optional" in ast.dump(stmt.returns) or "None" in ast.dump(stmt.returns))):
                    nullable_returns[(idx.file_id, stmt.name)] = True

    def _emit(fid: int, f: DetectedFinding) -> None:
        if target_file_ids is not None and fid not in target_file_ids:
            return
        findings_by_file.setdefault(fid, []).append(f)

    tracked_syms = set(async_exports) | set(nullable_returns) | set(resource_factories) | set(mutable_globals)
    if not tracked_syms:
        return findings_by_file

    for idx in py_by_mod.values():
        if target_file_ids is not None and idx.file_id not in target_file_ids:
            continue
        assert idx.parsed_tree is not None
        imported_map: dict[str, tuple[int, str]] = {}
        for imp in idx.imports:
            target = py_by_mod.get(imp.module_spec) or py_by_suffix.get(imp.module_spec.lstrip("."))
            if target is not None:
                for orig, alias in imp.imported_names:
                    sym_key = (target.file_id, orig)
                    if sym_key in tracked_syms:
                        imported_map[alias] = sym_key
        if not imported_map:
            continue

        for node in ast.walk(idx.parsed_tree):
            # XRT001: Cross-module async def called as bare expression without await
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
                sym = imported_map.get(node.value.func.id)
                if sym and async_exports.get(sym):
                    _emit(
                        idx.file_id,
                        _finding(
                            "XRT001",
                            f"Imported coroutine '{node.value.func.id}()' called without await",
                            f"'{sym[1]}' is an async function in another module; calling it without 'await' drops execution.",
                            "high",
                            "cross-file-runtime",
                            node.lineno,
                            0.93,
                            f"Use 'await {node.value.func.id}(...)' or schedule it as a task.",
                        ),
                    )
            # XRT002: Cross-module nullable return immediately dereferenced (fn(...).attr)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
                sym = imported_map.get(node.value.func.id)
                if sym and nullable_returns.get(sym):
                    _emit(
                        idx.file_id,
                        _finding(
                            "XRT002",
                            f"Nullable return of imported '{node.value.func.id}()' dereferenced without None check",
                            f"'{sym[1]}' can return None; chaining '.{node.attr}' risks AttributeError.",
                            "high",
                            "cross-file-runtime",
                            node.lineno,
                            0.9,
                            "Assign the result to a variable and guard for 'is not None' first.",
                        ),
                    )
            # XRT004: Cross-module mutable global state mutated inside async function
            if isinstance(node, ast.AsyncFunctionDef):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name):
                        sym = imported_map.get(sub.func.value.id)
                        if sym and mutable_globals.get(sym) and sub.func.attr in ("append", "extend", "update", "clear", "add", "pop"):
                            _emit(
                                idx.file_id,
                                _finding(
                                    "XRT004",
                                    f"Imported mutable global '{sub.func.value.id}' mutated inside async '{node.name}'",
                                    f"Mutating imported module-level state '{sym[1]}' inside an async function without synchronization can cause cross-task races.",
                                    "medium",
                                    "cross-file-runtime",
                                    sub.lineno,
                                    0.88,
                                    "Guard shared module state with a lock or pass explicit per-request state.",
                                ),
                            )
            # XRT003: Cross-module resource factory assigned outside `with` and never closed in function
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                with_lines = {
                    getattr(it.context_expr, "lineno", -1)
                    for s in ast.walk(node)
                    if isinstance(s, (ast.With, ast.AsyncWith))
                    for it in s.items
                }
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assign) and len(sub.targets) == 1 and isinstance(sub.targets[0], ast.Name):
                        if sub.lineno not in with_lines and isinstance(sub.value, ast.Call) and isinstance(sub.value.func, ast.Name):
                            sym = imported_map.get(sub.value.func.id)
                            if sym and resource_factories.get(sym):
                                vname = sub.targets[0].id
                                has_close = any(
                                    isinstance(c, ast.Call)
                                    and isinstance(c.func, ast.Attribute)
                                    and isinstance(c.func.value, ast.Name)
                                    and c.func.value.id == vname
                                    and c.func.attr == "close"
                                    for c in ast.walk(node)
                                )
                                if not has_close:
                                    _emit(
                                        idx.file_id,
                                        _finding(
                                            "XRT003",
                                            f"Resource '{vname}' from imported '{sub.value.func.id}()' not closed",
                                            f"'{sym[1]}()' returns an unmanaged resource that is neither wrapped in 'with' nor closed.",
                                            "high",
                                            "cross-file-runtime",
                                            sub.lineno,
                                            0.9,
                                            f"Wrap '{sub.value.func.id}()' in 'with' or call '{vname}.close()' in 'finally'.",
                                        ),
                                    )

    return findings_by_file


def analyze_runtime_behavior(
    indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]] = None,
) -> dict[int, list[DetectedFinding]]:
    """Single-pass entry point wired into ProjectGraphService.analyze_dependencies."""
    findings_by_file: dict[int, list[DetectedFinding]] = {}
    for idx in indices:
        if target_file_ids is not None and idx.file_id not in target_file_ids:
            continue
        items = analyze_python_runtime(idx) if idx.language == "Python" else analyze_js_ts_runtime(idx)
        if items:
            findings_by_file[idx.file_id] = items

    x_findings = analyze_cross_file_runtime(indices, target_file_ids=target_file_ids)
    for fid, items in x_findings.items():
        findings_by_file.setdefault(fid, []).extend(items)
    return findings_by_file
