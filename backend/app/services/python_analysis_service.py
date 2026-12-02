"""Deterministic Python static analysis using Python's ast module (read-only)."""

import ast
from typing import Optional

from app.services.analysis_types import DetectedFinding


class _PythonASTVisitor(ast.NodeVisitor):
    """Collects static bug patterns, dangerous calls, unused symbols, and leaks."""

    def __init__(self) -> None:
        self.findings: list[DetectedFinding] = []
        self.imported_names: dict[str, int] = {}
        self.used_names: set[str] = set()
        self._with_open_ids: set[int] = set()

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

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            if bound != "*":
                self.imported_names.setdefault(bound, node.lineno)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "__future__":
            return
        for alias in node.names:
            if alias.name == "*":
                continue
            bound = alias.asname or alias.name
            self.imported_names.setdefault(bound, node.lineno)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Load, ast.Del)):
            self.used_names.add(node.id)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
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

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_function_defaults(node)
        self._check_unused_locals(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_function_defaults(node)
        self._check_unused_locals(node)
        self.generic_visit(node)

    def _check_function_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        all_defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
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

    def _check_unused_locals(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        assigned: dict[str, ast.Name] = {}
        loaded: set[str] = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Name):
                if isinstance(child.ctx, ast.Store) and not child.id.startswith("_"):
                    assigned.setdefault(child.id, child)
                elif isinstance(child.ctx, ast.Load):
                    loaded.add(child.id)
        for name, target_node in assigned.items():
            if name not in loaded:
                self._add(
                    rule_id="PY007",
                    title=f"Unused local variable '{name}'",
                    description=f"Local variable '{name}' in '{node.name}' is assigned but never read.",
                    severity="low",
                    category="dead-code",
                    node=target_node,
                    confidence=0.8,
                    suggested_resolution=f"Remove unused variable '{name}' or prefix with '_' if intentional.",
                )

    def visit_Compare(self, node: ast.Compare) -> None:
        for op, comparator in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comparator, ast.Constant) and comparator.value is None:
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
            elif isinstance(op, (ast.Is, ast.IsNot)) and isinstance(comparator, ast.Constant) and isinstance(comparator.value, (int, str, float, bytes)) and not isinstance(comparator.value, bool):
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
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if isinstance(item.context_expr, ast.Call):
                func = item.context_expr.func
                if isinstance(func, ast.Name) and func.id == "open":
                    self._with_open_ids.add(id(item.context_expr))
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
            elif func.id == "open" and id(node) not in self._with_open_ids:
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
        elif isinstance(func, ast.Attribute):
            if func.attr == "loads" and isinstance(func.value, ast.Name) and func.value.id == "pickle":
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
            elif isinstance(func.value, ast.Name) and func.value.id == "subprocess":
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


class PythonAnalysisService:
    """Runs safe AST-based static analysis on Python source code."""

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

        visitor = _PythonASTVisitor()
        visitor.visit(tree)

        for name, lineno in visitor.imported_names.items():
            if name not in visitor.used_names and not name.startswith("_"):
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
                        confidence=0.8,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Remove unused import '{name}' if not re-exported.",
                    )
                )

        return visitor.findings, False
