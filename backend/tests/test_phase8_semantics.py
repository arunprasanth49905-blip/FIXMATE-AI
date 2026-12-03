"""Phase 8 regression tests: Python correlated guards/walrus/self.method, JS/TS block scopes, and TS104."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_py014_correlated_guards_and_walrus_operator() -> None:
    svc = StaticAnalysisService()

    clean_src = (
        "def correlated(flag: bool, text: str) -> int:\n"
        "    if flag:\n"
        "        x = 10\n"
        "    if flag:\n"
        "        return x\n"
        "    if (n := len(text)) > 0:\n"
        "        return n\n"
        "    return 0\n"
    )
    findings, parse_failed = svc.analyze_file("Python", clean_src)
    assert parse_failed is False
    assert not any(f.rule_id == "PY014" for f in findings)

    # If the guard variable is mutated between the two ifs, PY014 MUST still fire
    mutated_src = (
        "def invalidated(flag: bool) -> int:\n"
        "    if flag:\n"
        "        x = 10\n"
        "    flag = True\n"
        "    if flag:\n"
        "        return x\n"
        "    return 0\n"
    )
    bad_findings, _ = svc.analyze_file("Python", mutated_src)
    assert any(f.rule_id == "PY014" for f in bad_findings)


def test_py013_self_method_calls() -> None:
    graph_svc = ProjectGraphService()
    pf = ProjectFile(
        id=1, project_id=1, relative_path="worker.py", language="Python", size_bytes=100, status="active"
    )
    src = (
        "class Worker:\n"
        "    def helper(self, a: int, b: int) -> int:\n"
        "        return a + b\n"
        "    def run(self) -> int:\n"
        "        return self.helper(1, 2) + self.helper(1)\n"
    )
    findings_by_id, _ = graph_svc.analyze_dependencies([pf], {1: src}, is_full_project=True)
    py013 = [f for f in findings_by_id.get(1, []) if f.rule_id == "PY013"]
    assert len(py013) == 1
    assert py013[0].line_start == 5


def test_js_ts_block_scope_const_reassignment_and_duplicate_decl() -> None:
    svc = StaticAnalysisService()

    for lang, prefix in (("JavaScript", "JS"), ("TypeScript", "TS")):
        bug_src = (
            "function fnA() {\n"
            "  const x = 1;\n"
            "  x = 2;\n"
            "  const dup = 1;\n"
            "  const dup = 2;\n"
            "  return x + dup;\n"
            "}\n"
        )
        findings, _ = svc.analyze_file(lang, bug_src)
        rules = {f.rule_id for f in findings}
        assert f"{prefix}010" in rules
        assert f"{prefix}011" in rules

        # Inner let shadowing & param shadowing must NOT trigger const reassignment
        clean_src = (
            "const val = 10;\n"
            "function fnB(val) {\n"
            "  val = 20;\n"
            "  if (val > 0) {\n"
            "    let x = 1;\n"
            "    x = 2;\n"
            "    return x;\n"
            "  }\n"
            "  return val;\n"
            "}\n"
        )
        clean_findings, _ = svc.analyze_file(lang, clean_src)
        assert not any(
            f.rule_id in (f"{prefix}010", f"{prefix}011", f"{prefix}012")
            for f in clean_findings
        )


def test_ts104_type_only_import_used_as_runtime_value() -> None:
    svc = StaticAnalysisService()

    bug_src = (
        "import type { UserModel } from './models';\n"
        "import { type Role, activeRole } from './roles';\n"
        "export function make(obj: unknown): unknown {\n"
        "  const u = new UserModel();\n"
        "  if (obj instanceof Role) { return u; }\n"
        "  return activeRole();\n"
        "}\n"
    )
    findings, _ = svc.analyze_file("TypeScript", bug_src)
    ts104 = [f for f in findings if f.rule_id == "TS104"]
    assert len(ts104) == 2

    clean_src = (
        "import type { UserModel } from './models';\n"
        "export function greet(u: UserModel): string {\n"
        "  return String(u);\n"
        "}\n"
    )
    clean_findings, _ = svc.analyze_file("TypeScript", clean_src)
    assert not any(f.rule_id == "TS104" for f in clean_findings)


def test_py007_loop_variable_used_vs_unused() -> None:
    svc = StaticAnalysisService()
    unused_loop = "def g(xs):\n    for x in xs:\n        pass\n"
    used_loop = "def g(xs):\n    total = 0\n    for x in xs:\n        total += x\n    return total\n"
    assert any(f.rule_id == "PY007" for f in svc.analyze_file("Python", unused_loop)[0])
    assert not any(f.rule_id == "PY007" for f in svc.analyze_file("Python", used_loop)[0])


def test_ts104_namespace_type_imports_and_false_positive_guards() -> None:
    svc = StaticAnalysisService()
    ns_bug = (
        "import type * as Models from './models';\n"
        "export function mk() {\n"
        "  return new Models.User();\n"
        "}\n"
        "export const c = Models();\n"
    )
    findings, _ = svc.analyze_file("TypeScript", ns_bug)
    assert len([f for f in findings if f.rule_id == "TS104"]) == 2

    ns_clean = (
        "import type * as Models from './models';\n"
        "import { ModelsExtra } from './extra';\n"
        "// new Models.User()\n"
        "export const txt = 'Models()';\n"
        "export function show(u: Models.User): string {\n"
        "  return String(u) + String(new ModelsExtra());\n"
        "}\n"
    )
    clean_findings, _ = svc.analyze_file("TypeScript", ns_clean)
    assert not any(f.rule_id == "TS104" for f in clean_findings)


def test_js_ts_same_line_declarations_after_brace_and_semicolon() -> None:
    svc = StaticAnalysisService()
    for lang, prefix in (("JavaScript", "JS"), ("TypeScript", "TS")):
        same_line_bug = (
            "function outer() { const a = 1; function inner() {\n"
            "  a = 2;\n"
            "  const dup = 1; const dup = 2;\n"
            "  return a + dup;\n"
            "} return inner(); }\n"
        )
        findings, _ = svc.analyze_file(lang, same_line_bug)
        rules = {f.rule_id for f in findings}
        assert f"{prefix}010" in rules
        assert f"{prefix}011" in rules

        same_line_clean = (
            "const a = 1;\n"
            "function outer(a) { a = 2; if (a > 0) { let b = 1; b = 2; return b; } return a; }\n"
            "var v = 1; var v = 2;\n"
        )
        clean_findings, _ = svc.analyze_file(lang, same_line_clean)
        assert not any(
            f.rule_id in (f"{prefix}010", f"{prefix}011", f"{prefix}012")
            for f in clean_findings
        )
