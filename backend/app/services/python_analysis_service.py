"""Deterministic, scope-aware Python static analysis using Python's ast module (read-only)."""

import ast
import builtins
from dataclasses import dataclass, field
from typing import Optional

from app.services.analysis_types import DetectedFinding
from app.services.framework_analysis_service import analyze_python_frameworks

_PYTHON_BUILTINS: frozenset[str] = frozenset(dir(builtins)) | {
    "__name__",
    "__file__",
    "__package__",
    "__doc__",
    "__spec__",
    "__loader__",
    "__cached__",
    "__builtins__",
}
_SUBPROCESS_CALLS: frozenset[str] = frozenset(
    {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"}
)
_TERMINAL_STMTS = (ast.Return, ast.Raise, ast.Break, ast.Continue)


@dataclass
class _Scope:
    kind: str  # 'module' | 'function' | 'class' | 'comprehension'
    name: str
    defined: dict[str, ast.AST] = field(default_factory=dict)
    params: set[str] = field(default_factory=set)
    globals_decl: set[str] = field(default_factory=set)
    nonlocals_decl: set[str] = field(default_factory=set)
    loaded: set[str] = field(default_factory=set)
    load_nodes: list[tuple[str, ast.Name]] = field(default_factory=list)


def _extract_names_from_annotation_str(expr_str: str) -> set[str]:
    """Safely extract identifier names from a string type annotation."""
    try:
        parsed = ast.parse(expr_str, mode="eval")
    except SyntaxError:
        return set()
    return {node.id for node in ast.walk(parsed) if isinstance(node, ast.Name)}


class _PythonASTVisitor(ast.NodeVisitor):
    """Scope-aware AST visitor for Python security, correctness, and hygiene checks."""

    def __init__(self, tree: ast.Module) -> None:
        self.findings: list[DetectedFinding] = []
        self.imported_names: dict[str, int] = {}
        self.all_used_names: set[str] = set()
        self.has_star_import: bool = False

        # Import alias tracking
        self._pickle_modules: set[str] = set()
        self._pickle_loads_funcs: set[str] = set()
        self._subprocess_modules: set[str] = set()
        self._subprocess_funcs: set[str] = set()

        # Resource management tracking
        self._managed_open_ids: set[int] = set()

        # Scope stack
        self._scopes: list[_Scope] = [_Scope(kind="module", name="<module>")]
        self._precollect_module_bindings(tree)

    def _precollect_module_bindings(self, tree: ast.Module) -> None:
        """Pre-collect module-level definitions so forward-referenced functions/classes resolve."""
        mod_scope = self._scopes[0]
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                mod_scope.defined.setdefault(node.name, node)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    if bound != "*":
                        mod_scope.defined.setdefault(bound, node)
            elif isinstance(node, ast.ImportFrom):
                if node.module == "__future__":
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        self.has_star_import = True
                    else:
                        bound = alias.asname or alias.name
                        mod_scope.defined.setdefault(bound, node)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    self._collect_target_names(target, mod_scope)
                if (
                    len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "__all__"
                    and isinstance(node.value, (ast.List, ast.Tuple, ast.Set))
                ):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            self.all_used_names.add(elt.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                mod_scope.defined.setdefault(node.target.id, node.target)

    def _collect_target_names(self, target: ast.AST, scope: _Scope) -> None:
        if isinstance(target, ast.Name):
            scope.defined.setdefault(target.id, target)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._collect_target_names(elt, scope)
        elif isinstance(target, ast.Starred):
            self._collect_target_names(target.value, scope)

    def _add(
        self,
        rule_id: str,
        title: str,
        description: str,
        severity: str,
        category: str,
        node: ast.AST,
        confidence: float = 0.85,
        suggested_resolution: Optional[str] = None,
    ) -> None:
        lineno = getattr(node, "lineno", None)
        col = getattr(node, "col_offset", None)
        self.findings.append(
            DetectedFinding(
                rule_id=rule_id,
                title=title,
                description=description,
                severity=severity,
                category=category,
                line_start=lineno,
                line_end=getattr(node, "end_lineno", lineno),
                column_number=(col + 1) if col is not None else None,
                confidence=confidence,
                detection_source="Static Analysis",
                suggested_resolution=suggested_resolution,
            )
        )

    def _check_unreachable_in_block(self, stmts: list[ast.stmt]) -> None:
        for idx, stmt in enumerate(stmts[:-1]):
            if isinstance(stmt, _TERMINAL_STMTS):
                next_stmt = stmts[idx + 1]
                self._add(
                    rule_id="PY011",
                    title="Unreachable code after terminal statement",
                    description="Statements following return, raise, break, or continue will never execute.",
                    severity="low",
                    category="dead-code",
                    node=next_stmt,
                    confidence=0.95,
                    suggested_resolution="Remove the unreachable statement or restructure control flow.",
                )
                break

    def generic_visit(self, node: ast.AST) -> None:
        for field_name in ("body", "orelse", "finalbody"):
            val = getattr(node, field_name, None)
            if isinstance(val, list) and val and all(isinstance(x, ast.stmt) for x in val):
                self._check_unreachable_in_block(val)
        super().generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        cur = self._scopes[-1]
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            if bound != "*":
                if cur.kind == "module":
                    self.imported_names.setdefault(bound, node.lineno)
                cur.defined.setdefault(bound, node)
                if alias.name == "pickle":
                    self._pickle_modules.add(bound)
                elif alias.name == "subprocess":
                    self._subprocess_modules.add(bound)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "__future__":
            return
        cur = self._scopes[-1]
        for alias in node.names:
            if alias.name == "*":
                self.has_star_import = True
                continue
            bound = alias.asname or alias.name
            if cur.kind == "module":
                self.imported_names.setdefault(bound, node.lineno)
            cur.defined.setdefault(bound, node)
            if node.module == "pickle" and alias.name == "loads":
                self._pickle_loads_funcs.add(bound)
            elif node.module == "subprocess" and alias.name in _SUBPROCESS_CALLS:
                self._subprocess_funcs.add(bound)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self._scopes[-1].globals_decl.update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self._scopes[-1].nonlocals_decl.update(node.names)

    def visit_Name(self, node: ast.Name) -> None:
        cur = self._scopes[-1]
        if isinstance(node.ctx, ast.Store):
            if node.id not in cur.globals_decl and node.id not in cur.nonlocals_decl:
                cur.defined.setdefault(node.id, node)
        elif isinstance(node.ctx, (ast.Load, ast.Del)):
            cur.loaded.add(node.id)
            self.all_used_names.add(node.id)
            if isinstance(node.ctx, ast.Load):
                cur.load_nodes.append((node.id, node))

    def _visit_annotation(self, ann: Optional[ast.AST]) -> None:
        if ann is None:
            return
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            self.all_used_names.update(_extract_names_from_annotation_str(ann.value))
        else:
            for sub in ast.walk(ann):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    self.all_used_names.update(_extract_names_from_annotation_str(sub.value))
            self.visit(ann)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._visit_annotation(node.annotation)
        if node.value is not None:
            self.visit(node.value)
            self.visit(node.target)
        elif isinstance(node.target, ast.Name):
            self._scopes[-1].defined.setdefault(node.target.id, node.target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            cur = self._scopes[-1]
            cur.loaded.add(node.target.id)
            self.all_used_names.add(node.target.id)
            if (
                node.target.id not in cur.globals_decl
                and node.target.id not in cur.nonlocals_decl
            ):
                cur.defined.setdefault(node.target.id, node.target)
        else:
            self.visit(node.target)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        target_scope = self._scopes[-1]
        for s in reversed(self._scopes):
            if s.kind != "comprehension":
                target_scope = s
                break
        target_scope.defined.setdefault(node.target.id, node.target)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._scopes[-1].defined.setdefault(node.name, node)
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)

        cls_scope = _Scope(kind="class", name=node.name)
        self._scopes.append(cls_scope)
        self._check_unreachable_in_block(node.body)
        for stmt in node.body:
            self.visit(stmt)
        self._scopes.pop()
        self._scopes[-1].loaded.update(cls_scope.loaded)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._handle_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._handle_function(node)

    def _handle_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._scopes[-1].defined.setdefault(node.name, node)
        self._check_function_defaults(node)
        for dec in node.decorator_list:
            self.visit(dec)
        for d in node.args.defaults:
            self.visit(d)
        for kd in node.args.kw_defaults:
            if kd is not None:
                self.visit(kd)
        self._visit_annotation(node.returns)

        fn_scope = _Scope(kind="function", name=node.name)
        for arg in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        ):
            fn_scope.params.add(arg.arg)
            fn_scope.defined.setdefault(arg.arg, arg)
            self._visit_annotation(arg.annotation)
        if node.args.vararg:
            fn_scope.params.add(node.args.vararg.arg)
            fn_scope.defined.setdefault(node.args.vararg.arg, node.args.vararg)
            self._visit_annotation(node.args.vararg.annotation)
        if node.args.kwarg:
            fn_scope.params.add(node.args.kwarg.arg)
            fn_scope.defined.setdefault(node.args.kwarg.arg, node.args.kwarg)
            self._visit_annotation(node.args.kwarg.annotation)

        self._scopes.append(fn_scope)
        self._check_unreachable_in_block(node.body)
        for stmt in node.body:
            self.visit(stmt)
        self._scopes.pop()

        self._scopes[-1].loaded.update(fn_scope.loaded)

        for name, target_node in fn_scope.defined.items():
            if (
                name.startswith("_")
                or name in fn_scope.params
                or name in fn_scope.globals_decl
                or name in fn_scope.nonlocals_decl
            ):
                continue
            if name not in fn_scope.loaded:
                self._add(
                    rule_id="PY007",
                    title=f"Unused local variable '{name}'",
                    description=f"Local variable '{name}' in '{node.name}' is assigned but never read.",
                    severity="low",
                    category="dead-code",
                    node=target_node,
                    confidence=0.85,
                    suggested_resolution=f"Remove unused variable '{name}' or prefix with '_' if intentional.",
                )

        if not self.has_star_import:
            enclosing_bound: set[str] = set()
            for s in self._scopes:
                if s.kind != "class":
                    enclosing_bound.update(s.defined.keys())
                    enclosing_bound.update(s.params)
            reported_undef: set[str] = set()
            for name, load_node in fn_scope.load_nodes:
                if (
                    name in reported_undef
                    or name in fn_scope.defined
                    or name in fn_scope.params
                    or name in enclosing_bound
                    or name in _PYTHON_BUILTINS
                ):
                    continue
                reported_undef.add(name)
                self._add(
                    rule_id="PY009",
                    title=f"Undefined variable '{name}'",
                    description=f"Identifier '{name}' in '{node.name}' is referenced without being defined or imported.",
                    severity="high",
                    category="name-error",
                    node=load_node,
                    confidence=0.9,
                    suggested_resolution=f"Define '{name}' or import it before referencing it.",
                )

        self._check_read_before_assignment(node, fn_scope)

    def _check_read_before_assignment(
        self, fn_node: ast.FunctionDef | ast.AsyncFunctionDef, fn_scope: _Scope
    ) -> None:
        """Detect local variables confidently read before their first assignment in a function."""
        local_vars = (
            set(fn_scope.defined.keys())
            - fn_scope.params
            - fn_scope.globals_decl
            - fn_scope.nonlocals_decl
        )
        if not local_vars:
            return

        reported: set[str] = set()

        def _expr_reads(expr: Optional[ast.AST], assigned: set[str]) -> None:
            if expr is None:
                return
            if isinstance(expr, ast.Lambda):
                for d in expr.args.defaults:
                    _expr_reads(d, assigned)
                for kd in expr.args.kw_defaults:
                    _expr_reads(kd, assigned)
                return
            if isinstance(expr, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in expr.decorator_list:
                    _expr_reads(dec, assigned)
                for d in expr.args.defaults:
                    _expr_reads(d, assigned)
                for kd in expr.args.kw_defaults:
                    _expr_reads(kd, assigned)
                return
            if isinstance(expr, ast.ClassDef):
                for dec in expr.decorator_list:
                    _expr_reads(dec, assigned)
                for base in expr.bases:
                    _expr_reads(base, assigned)
                for kw in expr.keywords:
                    _expr_reads(kw.value, assigned)
                return
            if isinstance(expr, ast.NamedExpr):
                _expr_reads(expr.value, assigned)
                assigned.add(expr.target.id)
                return
            if isinstance(expr, ast.Name) and isinstance(expr.ctx, ast.Load):
                if (
                    expr.id in local_vars
                    and expr.id not in assigned
                    and expr.id not in reported
                ):
                    reported.add(expr.id)
                    self._add(
                        rule_id="PY014",
                        title=f"Local variable '{expr.id}' read before assignment",
                        description=f"Local variable '{expr.id}' in '{fn_node.name}' is referenced before it is assigned, which may raise UnboundLocalError.",
                        severity="medium",
                        category="logic-bug",
                        node=expr,
                        confidence=0.9,
                        suggested_resolution=f"Assign '{expr.id}' before reading it or pass it as a parameter.",
                    )
                return
            for child in ast.iter_child_nodes(expr):
                _expr_reads(child, assigned)

        def _bind_target(target: Optional[ast.AST], assigned: set[str]) -> None:
            if target is None:
                return
            for sub in ast.walk(target):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    assigned.add(sub.id)

        def _pure_test_key(test: ast.AST) -> Optional[tuple[str, frozenset[str]]]:
            names: set[str] = set()
            for sub in ast.walk(test):
                if isinstance(sub, ast.Call):
                    return None
                if isinstance(sub, ast.Name):
                    names.add(sub.id)
            return ast.dump(test, include_attributes=False), frozenset(names)

        def _walk_block(
            stmts: list[ast.stmt],
            assigned: set[str],
            guarded: Optional[dict[str, tuple[str, frozenset[str]]]] = None,
        ) -> tuple[set[str], bool]:
            cur = set(assigned)
            cur_guarded: dict[str, tuple[str, frozenset[str]]] = dict(guarded or {})

            def _invalidate_guarded(bound_names: set[str]) -> None:
                if not cur_guarded or not bound_names:
                    return
                for gvar in [
                    k for k, (_tk, deps) in cur_guarded.items() if k in bound_names or (deps & bound_names)
                ]:
                    cur_guarded.pop(gvar, None)

            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    cur.add(stmt.name)
                    continue
                if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                    if isinstance(stmt, ast.Return):
                        _expr_reads(stmt.value, cur)
                    elif isinstance(stmt, ast.Raise):
                        _expr_reads(stmt.exc, cur)
                        _expr_reads(stmt.cause, cur)
                    return cur, True
                if isinstance(stmt, ast.Assign):
                    _expr_reads(stmt.value, cur)
                    before = set(cur)
                    for t in stmt.targets:
                        _bind_target(t, cur)
                    _invalidate_guarded(cur - before | {t.id for t in stmt.targets if isinstance(t, ast.Name)})
                elif isinstance(stmt, ast.AnnAssign):
                    _expr_reads(stmt.value, cur)
                    if stmt.value is not None:
                        _bind_target(stmt.target, cur)
                        if isinstance(stmt.target, ast.Name):
                            _invalidate_guarded({stmt.target.id})
                elif isinstance(stmt, ast.AugAssign):
                    _expr_reads(stmt.value, cur)
                    if isinstance(stmt.target, ast.Name) and stmt.target.id in local_vars and stmt.target.id not in cur and stmt.target.id not in reported:
                        reported.add(stmt.target.id)
                        self._add(
                            rule_id="PY014",
                            title=f"Local variable '{stmt.target.id}' read before assignment",
                            description=f"Local variable '{stmt.target.id}' in '{fn_node.name}' is referenced before it is assigned.",
                            severity="medium",
                            category="logic-bug",
                            node=stmt.target,
                            confidence=0.9,
                            suggested_resolution=f"Initialize '{stmt.target.id}' before augmented assignment.",
                        )
                    _bind_target(stmt.target, cur)
                    if isinstance(stmt.target, ast.Name):
                        _invalidate_guarded({stmt.target.id})
                elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                    _expr_reads(stmt.iter, cur)
                    loop_cur = set(cur)
                    _bind_target(stmt.target, loop_cur)
                    body_set, _ = _walk_block(stmt.body, loop_cur)
                    else_set, else_term = _walk_block(stmt.orelse, cur)
                    if not else_term and stmt.orelse:
                        cur = cur & else_set | cur
                    _ = body_set
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    for item in stmt.items:
                        _expr_reads(item.context_expr, cur)
                        _bind_target(item.optional_vars, cur)
                    cur, body_term = _walk_block(stmt.body, cur, cur_guarded)
                    if body_term:
                        return cur, True
                elif isinstance(stmt, ast.If):
                    _expr_reads(stmt.test, cur)
                    test_info = _pure_test_key(stmt.test)
                    then_seed = set(cur)
                    if test_info is not None:
                        t_dump, _ = test_info
                        then_seed |= {gv for gv, (gdk, _) in cur_guarded.items() if gdk == t_dump}
                    then_set, then_term = _walk_block(stmt.body, then_seed, cur_guarded)
                    else_set, else_term = _walk_block(stmt.orelse, cur, cur_guarded)
                    if then_term and else_term:
                        return cur, True
                    if then_term:
                        cur = else_set
                    elif else_term:
                        cur = then_set
                    else:
                        if not stmt.orelse and test_info is not None:
                            for new_var in then_set - cur:
                                cur_guarded[new_var] = test_info
                        cur = then_set & else_set
                elif isinstance(stmt, ast.While):
                    _expr_reads(stmt.test, cur)
                    _walk_block(stmt.body, cur, cur_guarded)
                    _walk_block(stmt.orelse, cur, cur_guarded)
                elif isinstance(stmt, ast.Try):
                    body_set, body_term = _walk_block(stmt.body, cur, cur_guarded)
                    surviving: list[set[str]] = []
                    if not body_term:
                        if stmt.orelse:
                            or_set, or_term = _walk_block(stmt.orelse, body_set, cur_guarded)
                            if not or_term:
                                surviving.append(or_set)
                        else:
                            surviving.append(body_set)
                    for h in stmt.handlers:
                        h_assigned = set(cur)
                        if h.name:
                            h_assigned.add(h.name)
                        h_set, h_term = _walk_block(h.body, h_assigned, cur_guarded)
                        if not h_term:
                            surviving.append(h_set)
                    if surviving:
                        merged = set(surviving[0])
                        for s in surviving[1:]:
                            merged &= s
                        cur = merged
                    cur, fin_term = _walk_block(stmt.finalbody, cur, cur_guarded)
                    if (not surviving and not stmt.finalbody) or fin_term:
                        return cur, True
                elif isinstance(stmt, ast.Import):
                    for alias in stmt.names:
                        cur.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(stmt, ast.ImportFrom):
                    for alias in stmt.names:
                        if alias.name != "*":
                            cur.add(alias.asname or alias.name)
                elif isinstance(stmt, ast.Match):
                    _expr_reads(stmt.subject, cur)
                    case_sets: list[set[str]] = []
                    all_term = bool(stmt.cases)
                    for case in stmt.cases:
                        case_assigned = set(cur)
                        for sub in ast.walk(case.pattern):
                            if isinstance(sub, (ast.MatchAs, ast.MatchStar)) and sub.name:
                                case_assigned.add(sub.name)
                            elif isinstance(sub, ast.MatchMapping) and sub.rest:
                                case_assigned.add(sub.rest)
                        if case.guard is not None:
                            _expr_reads(case.guard, case_assigned)
                        c_set, c_term = _walk_block(case.body, case_assigned)
                        if not c_term:
                            all_term = False
                            case_sets.append(c_set)
                    if all_term and stmt.cases:
                        return cur, True
                    if case_sets:
                        merged = set(case_sets[0])
                        for s in case_sets[1:]:
                            merged &= s
                        cur |= merged
                else:
                    _expr_reads(stmt, cur)
            return cur, False

        _walk_block(fn_node.body, set(fn_scope.params) | fn_scope.globals_decl | fn_scope.nonlocals_decl)

    def _visit_comprehension(
        self, generators: list[ast.comprehension], element_nodes: list[ast.AST]
    ) -> None:
        comp_scope = _Scope(kind="comprehension", name="<comp>")
        self._scopes.append(comp_scope)
        for gen in generators:
            self.visit(gen.iter)
            self._collect_target_names(gen.target, comp_scope)
            for cond in gen.ifs:
                self.visit(cond)
        for elt in element_nodes:
            self.visit(elt)
        self._scopes.pop()
        self._scopes[-1].loaded.update(comp_scope.loaded)
        self._scopes[-1].load_nodes.extend(
            (name, n) for name, n in comp_scope.load_nodes if name not in comp_scope.defined
        )

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node.generators, [node.key, node.value])

    def visit_Lambda(self, node: ast.Lambda) -> None:
        lam_scope = _Scope(kind="function", name="<lambda>")
        for arg in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        ):
            lam_scope.params.add(arg.arg)
            lam_scope.defined.setdefault(arg.arg, arg)
        if node.args.vararg:
            lam_scope.params.add(node.args.vararg.arg)
        if node.args.kwarg:
            lam_scope.params.add(node.args.kwarg.arg)
        self._scopes.append(lam_scope)
        self.visit(node.body)
        self._scopes.pop()
        self._scopes[-1].loaded.update(lam_scope.loaded)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        cur = self._scopes[-1]
        if node.name:
            cur.defined.setdefault(node.name, node)
        if node.type is None:
            self._add(
                rule_id="PY002",
                title="Bare except clause catches system-exiting exceptions",
                description="Using bare 'except:' catches KeyboardInterrupt and SystemExit, masking failures.",
                severity="medium",
                category="error-handling",
                node=node,
                confidence=0.95,
                suggested_resolution="Catch a specific exception class such as 'except ValueError:' or 'except Exception:'.",
            )
        elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            self._add(
                rule_id="PY002B",
                title="Silent exception handler with pass",
                description="Exception is caught and silently ignored with 'pass', hiding runtime errors.",
                severity="medium",
                category="error-handling",
                node=node,
                confidence=0.9,
                suggested_resolution="Log the exception or handle/re-raise it explicitly.",
            )
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self._scopes[-1].defined.setdefault(node.name, node)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self._scopes[-1].defined.setdefault(node.name, node)
        self.generic_visit(node)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self._scopes[-1].defined.setdefault(node.rest, node)
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        for stmt in node.finalbody:
            for sub in ast.walk(stmt):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    break
                if isinstance(sub, (ast.Return, ast.Break, ast.Continue)):
                    self._add(
                        rule_id="PY012",
                        title="Jump statement inside 'finally' block",
                        description="Using return/break/continue inside 'finally' silently discards active exceptions.",
                        severity="high",
                        category="error-handling",
                        node=sub,
                        confidence=0.95,
                        suggested_resolution="Move return/break/continue outside the finally block.",
                    )
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        seen_keys: set[object] = set()
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(
                key.value, (str, int, float, bool, type(None))
            ):
                typed_key = (type(key.value), key.value)
                if typed_key in seen_keys:
                    self._add(
                        rule_id="PY010",
                        title=f"Duplicate dictionary key '{key.value}'",
                        description="Duplicate key in dictionary literal overwrites the earlier entry.",
                        severity="medium",
                        category="logic-bug",
                        node=key,
                        confidence=0.95,
                        suggested_resolution="Remove or rename the duplicate dictionary key.",
                    )
                else:
                    seen_keys.add(typed_key)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Name)
            and node.targets[0].id == node.value.id
        ):
            name = node.targets[0].id
            self._add(
                rule_id="PY016",
                title=f"Redundant self-assignment '{name} = {name}'",
                description=f"Assigning '{name}' to itself has no effect and often indicates a typo or missing attribute/parameter.",
                severity="low",
                category="logic-bug",
                node=node,
                confidence=0.95,
                suggested_resolution=f"Assign the intended source expression to '{name}' or remove the redundant statement.",
            )
        self.generic_visit(node)

    def _check_function_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        all_defaults = list(node.args.defaults) + [
            d for d in node.args.kw_defaults if d is not None
        ]
        for default in all_defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    rule_id="PY004",
                    title="Mutable default argument in function definition",
                    description=f"Function '{node.name}' uses a mutable default argument that persists across calls.",
                    severity="high",
                    category="logic-bug",
                    node=default,
                    confidence=0.95,
                    suggested_resolution="Default to None and initialize the mutable container inside the function body.",
                )

    def visit_Compare(self, node: ast.Compare) -> None:
        left = node.left
        prev_comparator_was_none = False
        for op, comparator in zip(node.ops, node.comparators):
            is_eq_op = isinstance(op, (ast.Eq, ast.NotEq))
            comp_is_none = isinstance(comparator, ast.Constant) and comparator.value is None
            left_is_none = (
                isinstance(left, ast.Constant)
                and left.value is None
                and not prev_comparator_was_none
            )
            if is_eq_op and (comp_is_none or left_is_none):
                self._add(
                    rule_id="PY005",
                    title="Equality comparison to None instead of identity check",
                    description="Use 'is None' or 'is not None' instead of '==' / '!='.",
                    severity="low",
                    category="comparison",
                    node=node,
                    confidence=0.95,
                    suggested_resolution="Replace '== None' with 'is None' (or 'is not None').",
                )
            elif (
                isinstance(op, (ast.Is, ast.IsNot))
                and isinstance(comparator, ast.Constant)
                and isinstance(comparator.value, (int, str, float, bytes))
                and not isinstance(comparator.value, bool)
            ):
                self._add(
                    rule_id="PY005B",
                    title="Identity check ('is') used with literal value",
                    description="Using 'is' with a string/number literal checks object identity rather than equality.",
                    severity="high",
                    category="comparison",
                    node=node,
                    confidence=0.95,
                    suggested_resolution="Use '==' or '!=' for value comparison with literals.",
                )
            left = comparator
            prev_comparator_was_none = is_eq_op and comp_is_none
        self.generic_visit(node)

    def _mark_with_items(self, items: list[ast.withitem]) -> None:
        for item in items:
            if isinstance(item.context_expr, ast.Call):
                func = item.context_expr.func
                if isinstance(func, ast.Name) and func.id == "open":
                    self._managed_open_ids.add(id(item.context_expr))

    def visit_With(self, node: ast.With) -> None:
        self._mark_with_items(node.items)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._mark_with_items(node.items)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in ("eval", "exec"):
                self._add(
                    rule_id="PY003",
                    title=f"Dangerous dynamic code execution via '{func.id}()'",
                    description=f"Calling '{func.id}()' on untrusted input enables arbitrary code execution.",
                    severity="critical",
                    category="security",
                    node=node,
                    confidence=0.95,
                    suggested_resolution=f"Avoid '{func.id}()'; use ast.literal_eval() or explicit parsing.",
                )
            elif func.id == "open" and id(node) not in self._managed_open_ids:
                self._add(
                    rule_id="PY008",
                    title="File opened without context manager ('with')",
                    description="Calling open() outside a 'with' statement can leak file descriptors on exceptions.",
                    severity="medium",
                    category="resource-leak",
                    node=node,
                    confidence=0.8,
                    suggested_resolution="Wrap open() in a 'with open(...) as f:' block.",
                )
            elif func.id in self._pickle_loads_funcs:
                self._add(
                    rule_id="PY003B",
                    title="Unsafe deserialization via pickle.loads()",
                    description="pickle.loads() can execute arbitrary code when given untrusted data.",
                    severity="critical",
                    category="security",
                    node=node,
                    confidence=0.95,
                    suggested_resolution="Use JSON or another safe serialization format for untrusted inputs.",
                )
            elif func.id in self._subprocess_funcs:
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        self._add(
                            rule_id="PY003C",
                            title="Subprocess invocation with shell=True",
                            description="shell=True exposes the command to shell-injection vulnerabilities.",
                            severity="high",
                            category="security",
                            node=node,
                            confidence=0.9,
                            suggested_resolution="Pass argument lists with shell=False.",
                        )
        elif isinstance(func, ast.Attribute):
            if func.attr in ("enter_context", "enter_async_context") and node.args:
                arg0 = node.args[0]
                if (
                    isinstance(arg0, ast.Call)
                    and isinstance(arg0.func, ast.Name)
                    and arg0.func.id == "open"
                ):
                    self._managed_open_ids.add(id(arg0))

            if (
                func.attr == "loads"
                and isinstance(func.value, ast.Name)
                and func.value.id in self._pickle_modules
            ):
                self._add(
                    rule_id="PY003B",
                    title="Unsafe deserialization via pickle.loads()",
                    description="pickle.loads() can execute arbitrary code when given untrusted data.",
                    severity="critical",
                    category="security",
                    node=node,
                    confidence=0.95,
                    suggested_resolution="Use JSON or another safe serialization format for untrusted inputs.",
                )
            elif (
                isinstance(func.value, ast.Name)
                and func.value.id in self._subprocess_modules
                and func.attr in _SUBPROCESS_CALLS
            ):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        self._add(
                            rule_id="PY003C",
                            title="Subprocess invocation with shell=True",
                            description="shell=True exposes the command to shell-injection vulnerabilities.",
                            severity="high",
                            category="security",
                            node=node,
                            confidence=0.9,
                            suggested_resolution="Pass argument lists with shell=False.",
                        )
        self.generic_visit(node)


def _stmt_always_terminates(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
        return True
    if isinstance(stmt, ast.If):
        return (
            bool(stmt.orelse)
            and any(_stmt_always_terminates(s) for s in stmt.body)
            and any(_stmt_always_terminates(s) for s in stmt.orelse)
        )
    if isinstance(stmt, ast.Try):
        if stmt.finalbody and any(_stmt_always_terminates(s) for s in stmt.finalbody):
            return True
        body_term = any(_stmt_always_terminates(s) for s in stmt.body)
        handlers_term = bool(stmt.handlers) and all(
            any(_stmt_always_terminates(s) for s in h.body) for h in stmt.handlers
        )
        return body_term and handlers_term
    return False


def _check_unreachable_statements(stmts: list[ast.stmt], findings: list[DetectedFinding]) -> None:
    """Detect unreachable statements after exhaustive if/try termination (PY011 supplement)."""
    terminated_non_simple = False
    for stmt in stmts:
        if terminated_non_simple:
            findings.append(
                DetectedFinding(
                    rule_id="PY011",
                    title="Unreachable code after terminal statement",
                    description="Statement follows an exhaustive terminating branch and will never execute.",
                    severity="low",
                    category="dead-code",
                    line_start=stmt.lineno,
                    line_end=getattr(stmt, "end_lineno", stmt.lineno),
                    column_number=stmt.col_offset + 1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution="Remove the unreachable statement or restructure the control flow.",
                )
            )
            break

        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _check_unreachable_statements(stmt.body, findings)
        elif isinstance(stmt, ast.If):
            _check_unreachable_statements(stmt.body, findings)
            _check_unreachable_statements(stmt.orelse, findings)
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            _check_unreachable_statements(stmt.body, findings)
            _check_unreachable_statements(stmt.orelse, findings)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            _check_unreachable_statements(stmt.body, findings)
        elif isinstance(stmt, ast.Try):
            _check_unreachable_statements(stmt.body, findings)
            for h in stmt.handlers:
                _check_unreachable_statements(h.body, findings)
            _check_unreachable_statements(stmt.orelse, findings)
            _check_unreachable_statements(stmt.finalbody, findings)
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                _check_unreachable_statements(case.body, findings)

        # Simple terminal statements (return/raise/break/continue) are already handled by _check_unreachable_in_block
        if not isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)) and _stmt_always_terminates(stmt):
            terminated_non_simple = True


def _check_unawaited_coroutines(tree: ast.Module, findings: list[DetectedFinding]) -> None:
    """Detect standalone calls to known local async functions without await (PY016)."""
    async_funcs: set[str] = set()
    class_async_methods: dict[str, set[str]] = {}

    for stmt in tree.body:
        if isinstance(stmt, ast.AsyncFunctionDef) and not stmt.decorator_list:
            async_funcs.add(stmt.name)
        elif isinstance(stmt, ast.ClassDef):
            mset: set[str] = set()
            for item in stmt.body:
                if isinstance(item, ast.AsyncFunctionDef) and not item.decorator_list:
                    mset.add(item.name)
            if mset:
                class_async_methods[stmt.name] = mset

    if not async_funcs and not class_async_methods:
        return

    def _coro_target_name(call: ast.Call, current_class: Optional[str]) -> Optional[str]:
        if isinstance(call.func, ast.Name) and call.func.id in async_funcs:
            return call.func.id
        if (
            current_class
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "self"
            and call.func.attr in class_async_methods.get(current_class, ())
        ):
            return call.func.attr
        return None

    def _emit_unawaited(call: ast.Call, target_name: str, context_note: str) -> None:
        findings.append(
            DetectedFinding(
                rule_id="PY015",
                title=f"Coroutine '{target_name}()' called without await",
                description=f"Async function '{target_name}()' {context_note}, so the coroutine never executes.",
                severity="high",
                category="async-bug",
                line_start=call.lineno,
                line_end=getattr(call, "end_lineno", call.lineno),
                column_number=call.col_offset + 1,
                confidence=0.9,
                detection_source="Static Analysis",
                suggested_resolution=f"Await the call ('await {target_name}(...)') or schedule it explicitly as a task.",
            )
        )

    def _extract_cond_calls(expr: ast.expr) -> list[ast.Call]:
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            return _extract_cond_calls(expr.operand)
        if isinstance(expr, ast.BoolOp):
            calls: list[ast.Call] = []
            for val in expr.values:
                calls.extend(_extract_cond_calls(val))
            return calls
        return [expr] if isinstance(expr, ast.Call) else []

    def _scan_stmts(stmts: list[ast.stmt], *, current_class: Optional[str] = None) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _scan_stmts(stmt.body, current_class=current_class)
            elif isinstance(stmt, ast.ClassDef):
                _scan_stmts(stmt.body, current_class=stmt.name)
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                target_name = _coro_target_name(call, current_class)
                if target_name:
                    _emit_unawaited(call, target_name, "is called as a standalone statement without 'await'")
            elif isinstance(stmt, ast.If):
                for cond_call in _extract_cond_calls(stmt.test):
                    target_name = _coro_target_name(cond_call, current_class)
                    if target_name:
                        _emit_unawaited(cond_call, target_name, "is tested directly in an 'if' condition without 'await'")
                _scan_stmts(stmt.body, current_class=current_class)
                _scan_stmts(stmt.orelse, current_class=current_class)
            elif isinstance(stmt, ast.While):
                for cond_call in _extract_cond_calls(stmt.test):
                    target_name = _coro_target_name(cond_call, current_class)
                    if target_name:
                        _emit_unawaited(cond_call, target_name, "is tested directly in a 'while' condition without 'await'")
                _scan_stmts(stmt.body, current_class=current_class)
                _scan_stmts(stmt.orelse, current_class=current_class)
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                _scan_stmts(stmt.body, current_class=current_class)
                _scan_stmts(stmt.orelse, current_class=current_class)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                _scan_stmts(stmt.body, current_class=current_class)
            elif isinstance(stmt, ast.Try):
                _scan_stmts(stmt.body, current_class=current_class)
                for h in stmt.handlers:
                    _scan_stmts(h.body, current_class=current_class)
                _scan_stmts(stmt.orelse, current_class=current_class)
                _scan_stmts(stmt.finalbody, current_class=current_class)

    _scan_stmts(tree.body)


class PythonAnalysisService:
    """Runs safe, scope-aware AST static analysis on Python source code."""

    def analyze(self, source_code: str) -> tuple[list[DetectedFinding], bool]:
        """Return (findings, parse_failed)."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError as exc:
            return (
                [
                    DetectedFinding(
                        rule_id="PY001",
                        title="Python syntax error",
                        description=f"SyntaxError: {exc.msg}",
                        severity="critical",
                        category="syntax",
                        line_start=exc.lineno,
                        line_end=exc.lineno,
                        column_number=exc.offset,
                        confidence=1.0,
                        detection_source="Static Analysis",
                        suggested_resolution="Fix the Python syntax error so the module can parse cleanly.",
                    )
                ],
                True,
            )

        visitor = _PythonASTVisitor(tree)
        visitor.visit(tree)
        _check_unreachable_statements(tree.body, visitor.findings)
        _check_unawaited_coroutines(tree, visitor.findings)
        visitor.findings.extend(analyze_python_frameworks(tree))

        for name, lineno in visitor.imported_names.items():
            if name not in visitor.all_used_names and not name.startswith("_"):
                visitor.findings.append(
                    DetectedFinding(
                        rule_id="PY006",
                        title=f"Unused import '{name}'",
                        description=f"Imported symbol '{name}' is not referenced in this module.",
                        severity="informational",
                        category="dead-code",
                        line_start=lineno,
                        line_end=lineno,
                        column_number=1,
                        confidence=0.85,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Remove unused import '{name}' if not re-exported.",
                    )
                )

        return visitor.findings, False
