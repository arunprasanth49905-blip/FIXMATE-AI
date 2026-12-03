"""Phase 7.4 tests: JS/TS arrow-function exports (SEM001) and scope/declaration rules (010-012)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_ts_and_js_exported_arrow_functions_sem001() -> None:
    graph_svc = ProjectGraphService()
    pf_u = ProjectFile(
        id=1, project_id=1, relative_path="src/math.ts", language="TypeScript", size_bytes=100, status="active"
    )
    pf_c = ProjectFile(
        id=2, project_id=1, relative_path="src/app.ts", language="TypeScript", size_bytes=100, status="active"
    )
    u_src = (
        "export const addPair = (a: number, b: number): number => a + b;\n"
        "export const optArrow = (a: number, b?: number): number => a + (b ?? 0);\n"
    )
    c_src = (
        "import { addPair, optArrow } from './math';\n"
        "export function run(): number {\n"
        "  const ok = addPair(1, 2) + optArrow(1);\n"
        "  return ok + addPair(1);\n"
        "}\n"
    )
    findings_by_id, _ = graph_svc.analyze_dependencies([pf_u, pf_c], {1: u_src, 2: c_src}, is_full_project=True)
    sem = [f for f in findings_by_id.get(2, []) if f.rule_id == "SEM001"]
    assert len(sem) == 1
    assert sem[0].line_start == 4


def test_js_ts_const_reassign_duplicate_decl_and_top_level_return() -> None:
    svc = StaticAnalysisService()

    for lang, prefix in (("JavaScript", "JS"), ("TypeScript", "TS")):
        bug_src = (
            "const limit = 10;\n"
            "const limit = 20;\n"
            "limit = 30;\n"
            "return limit;\n"
        )
        findings, parse_failed = svc.analyze_file(lang, bug_src)
        assert parse_failed is False
        rules = {f.rule_id for f in findings}
        assert {f"{prefix}010", f"{prefix}011", f"{prefix}012"} <= rules

        clean_src = (
            "const cfg = { limit: 10 };\n"
            "function a() {\n"
            "  const local = 1;\n"
            "  return local;\n"
            "}\n"
            "function b() {\n"
            "  const local = 2;\n"
            "  if (cfg.limit === 10) { return local; }\n"
            "  return 0;\n"
            "}\n"
        )
        clean_findings, parse_failed2 = svc.analyze_file(lang, clean_src)
        assert parse_failed2 is False
        assert not any(f.rule_id in (f"{prefix}010", f"{prefix}011", f"{prefix}012") for f in clean_findings)

    # TypeScript function overloads must not trigger TS011
    ts_overload = (
        "export function fmt(x: string): string;\n"
        "export function fmt(x: number): string;\n"
        "export function fmt(x: string | number): string { return String(x); }\n"
    )
    ts_findings, _ = svc.analyze_file("TypeScript", ts_overload)
    assert not any(f.rule_id == "TS011" for f in ts_findings)
